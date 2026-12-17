"""Safely decrypt and extract an encrypted AURORA backup archive.

Runs inside the hardened `backup` container during `scripts/restore.sh` so an archive
crafted by a compromised backup container (or anyone with the public key) is validated
before any member touches the filesystem:

- Only regular files (`SHA256SUMS`, `postgres.dump*`, `objects/*`) and directories
  (`objects`, `objects/*`) with clean relative paths are accepted.
- Symlinks, hardlinks, device nodes, FIFOs, absolute paths, `..` traversal, and
  duplicate members are rejected before writing.
- Files are written with mode 0600 and directories with mode 0700 so cleanup always works
  and decrypted data stays owner-only.
- `age`'s exit status is checked after reading the full tar stream so a wrong key,
  truncated archive, or tampered byte always fails loudly.

Usage: python -m workers.backup.extract <archive> <target-dir>
"""

from __future__ import annotations

import os
import posixpath
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

DECRYPT = ("age", "--decrypt", "--identity", "-")
ALLOWED_TOP_FILES = frozenset({"SHA256SUMS"})


class ExtractError(RuntimeError):
    """The archive could not be safely decrypted or extracted."""


def _validate_member_path(name: str, *, is_dir: bool) -> PurePosixPath:
    if not name or "\x00" in name or name.startswith("/") or "\\" in name:
        raise ExtractError(f"unsafe archive path: {name!r}")
    # Strip trailing slash for directory entries, then reject any non-canonical segment.
    cleaned = name.rstrip("/") if is_dir else name
    if not cleaned or cleaned in {".", ".."}:
        raise ExtractError(f"unsafe archive path: {name!r}")
    parts = PurePosixPath(cleaned).parts
    if any(p in {"", ".", ".."} for p in parts) or posixpath.normpath(cleaned) != cleaned:
        raise ExtractError(f"unsafe archive path: {name!r}")
    if is_dir:
        if parts[0] != "objects":
            raise ExtractError(f"unexpected directory in archive: {name!r}")
    else:
        if len(parts) == 1:
            if parts[0] not in ALLOWED_TOP_FILES and not parts[0].startswith("postgres.dump"):
                raise ExtractError(f"unexpected file in archive: {name!r}")
        elif parts[0] != "objects" or len(parts) < 3:
            raise ExtractError(f"unexpected file in archive: {name!r}")
    return PurePosixPath(*parts)


def extract_stream(stream, target: Path) -> list[str]:
    """Validate and extract a tar stream into `target`. Returns extracted file paths."""
    root = target.resolve()
    seen: set[str] = set()
    files: list[str] = []
    try:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                if member.issym() or member.islnk():
                    raise ExtractError(f"links are forbidden in backup archives: {member.name!r}")
                if not (member.isreg() or member.isdir()):
                    raise ExtractError(f"unsupported archive entry type for {member.name!r}")
                rel = _validate_member_path(member.name, is_dir=member.isdir())
                key = rel.as_posix()
                if key in seen:
                    raise ExtractError(f"duplicate archive entry: {key!r}")
                seen.add(key)

                dest = (root / Path(*rel.parts)).resolve()
                if dest == root or not dest.is_relative_to(root):
                    raise ExtractError(f"archive path escapes target: {member.name!r}")

                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    os.chmod(dest, 0o700)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.chmod(dest.parent, 0o700)
                    src = tar.extractfile(member)
                    if src is None:
                        raise ExtractError(f"could not read archive member: {member.name!r}")
                    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(src, out)
                    files.append(key)
    except tarfile.TarError as exc:
        raise ExtractError(f"invalid tar archive: {exc}") from exc
    if "SHA256SUMS" not in seen:
        raise ExtractError("archive is missing SHA256SUMS")
    if not any(f.startswith("postgres.dump") for f in files):
        raise ExtractError("archive is missing postgres.dump")
    return files


def decrypt_and_extract(
    archive: Path,
    target: Path,
    *,
    decrypt: Sequence[str] = DECRYPT,
    stdin=None,
) -> list[str]:
    """Decrypt `archive` using `age` (identity on stdin) and safely extract into `target`."""
    proc = subprocess.Popen(  # noqa: S603 - fixed command
        [*decrypt, str(archive)],
        stdin=stdin,
        stdout=subprocess.PIPE,
    )
    assert proc.stdout is not None
    try:
        files = extract_stream(proc.stdout, target)
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    else:
        # Drain any trailing bytes before checking exit status so `age` does not see SIGPIPE.
        with open(os.devnull, "wb") as sink:
            shutil.copyfileobj(proc.stdout, sink)
        proc.stdout.close()
        proc.wait()
    if proc.returncode:
        raise ExtractError(f"{decrypt[0]} failed (exit code {proc.returncode})")
    return files


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m workers.backup.extract <archive> <target-dir>", file=sys.stderr)
        return 64
    try:
        decrypt_and_extract(Path(args[0]), Path(args[1]))
    except (ExtractError, OSError) as exc:
        print(f"extract error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
