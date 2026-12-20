"""Download a pinned pretrained model package and unpack it for registration.

    python scripts/fetch_model.py 1.2.1        # or: make fetch-model

Downloads the release asset pinned in ml/releases.py (with `gh` when it is installed, which
also works for a private repository; otherwise over HTTPS), refuses it unless its SHA-256
and its model file's SHA-256 match the pins, unpacks only the expected files into
artifacts/models/<name>/<version>/ and prints the command that registers it. Registration
still checks the package's quality gates.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.releases import PACKAGE_FILES, RELEASES, REPOSITORY, ModelRelease  # noqa: E402


class FetchError(Exception):
    pass


def download(release: ModelRelease) -> bytes:
    gh = shutil.which("gh")
    if gh:
        with tempfile.TemporaryDirectory() as tmp:
            # Fixed arguments from ml/releases.py; the bytes are verified afterwards.
            subprocess.run([gh, "release", "download", release.tag,  # noqa: S603
                            "--repo", REPOSITORY, "--pattern", release.asset, "--dir", tmp],
                           check=True)
            return (Path(tmp) / release.asset).read_bytes()
    with urllib.request.urlopen(release.url, timeout=120) as response:  # noqa: S310 (fixed https URL)
        return response.read()


def unpack(release: ModelRelease, archive: bytes, out_dir: Path) -> Path:
    """Verify the archive against the pins and write its files; nothing is written on failure."""
    actual = hashlib.sha256(archive).hexdigest()
    if actual != release.sha256:
        raise FetchError(f"{release.asset} has SHA-256 {actual}, expected {release.sha256}")
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile() or member.name not in PACKAGE_FILES or member.name in files:
                raise FetchError(f"unexpected archive member {member.name!r}")
            files[member.name] = tar.extractfile(member).read()
    if set(files) != set(PACKAGE_FILES):
        raise FetchError(f"archive is missing {sorted(set(PACKAGE_FILES) - set(files))}")
    model_sha = hashlib.sha256(files["model.joblib"]).hexdigest()
    if model_sha != release.model_sha256:
        raise FetchError(f"model.joblib has SHA-256 {model_sha}, expected {release.model_sha256}")
    target = out_dir / release.name / release.version
    target.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (target / name).write_bytes(data)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", choices=sorted(RELEASES) or None)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "models")
    args = parser.parse_args(argv)
    if not RELEASES:
        print("no pretrained package is published (ADR 0006); train one with make train-external")
        return 1
    if args.version is None:
        parser.error(f"name a version: {', '.join(sorted(RELEASES))}")
    release = RELEASES[args.version]
    try:
        target = unpack(release, download(release), args.out)
    except FetchError as exc:
        print(f"refused: {exc}")
        return 1
    print(f"{release.name} {release.version}: {target} (SHA-256 verified)")
    rel = target.relative_to(args.out)
    print("register and promote it (see the runbook):")
    print(f'  docker compose run --rm -v "{args.out}:/models:ro" init '
          f"python -m app.cli register-model /models/{rel} --promote")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
