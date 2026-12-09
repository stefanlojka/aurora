"""Download a pinned third-party dataset into data/external/<name>/ and verify it.

    python scripts/fetch_datasets.py cuad

The archive is written to a temporary file and only moved into place once its SHA-256
matches the pinned value, so a changed or truncated download never looks valid.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets.sources import SOURCES, Source  # noqa: E402

DEFAULT_DIR = ROOT / "data" / "external"


class ChecksumMismatch(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(source: Source, out_dir: Path, opener=urllib.request.urlopen) -> Path:  # noqa: S310
    """Return the verified archive path, downloading it only if needed."""
    if not source.url.startswith("https://"):
        # Only HTTPS: no file:, ftp: or custom schemes, even from the pinned registry.
        raise ValueError(f"refusing to download {source.url!r}: only https:// URLs are allowed")
    target_dir = out_dir / source.name
    target = target_dir / source.archive
    if target.exists():
        actual = sha256_of(target)
        if actual == source.sha256:
            return target
        raise ChecksumMismatch(
            f"{target} exists but has SHA-256 {actual}, expected {source.sha256}; "
            "delete it to download again"
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target_dir, delete=False, suffix=".part") as tmp:
        tmp_path = Path(tmp.name)
        try:
            with opener(source.url) as response:
                for chunk in iter(lambda: response.read(1 << 20), b""):
                    tmp.write(chunk)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    actual = sha256_of(tmp_path)
    if actual != source.sha256:
        tmp_path.unlink(missing_ok=True)
        raise ChecksumMismatch(
            f"{source.url} has SHA-256 {actual}, expected {source.sha256}; not used"
        )
    tmp_path.replace(target)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=sorted(SOURCES))
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args(argv)
    source = SOURCES[args.name]
    path = fetch(source, args.out_dir)
    print(f"{source.title}: {path} (sha256 verified)")
    print(f"License: {source.license} ({source.license_url}). Cite: {source.citation}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
