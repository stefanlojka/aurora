"""Build the extractor's word list from the OCR's own English and Swedish dictionaries.

    make word-list     # in the worker-ocr image, which has the pinned language data

Tesseract's language data (tessdata_fast, Apache License 2.0, by Google) carries a dictionary
for each language. This unpacks them with Tesseract's own tools, keeps the words made of
letters only, folds their case and writes them sorted, one a line, gzipped without a
timestamp, so the same language data always gives the same file. The extractor uses the list
to notice words that a scan likely misread (ml/extraction/spelling.py).
"""

from __future__ import annotations

import argparse
import gzip
import re
import subprocess
import tempfile
from pathlib import Path

TESSDATA = Path("/usr/share/tesseract-ocr/5/tessdata")
LANGUAGES = ("eng", "swe")
WORD = re.compile(r"[^\W\d_]+")


def words(language: str, tessdata: Path) -> set[str]:
    with tempfile.TemporaryDirectory() as tmp:
        prefix = f"{tmp}/{language}."
        # Tesseract's own tools, with arguments this script builds.
        subprocess.run(  # noqa: S603
            ["combine_tessdata", "-u", str(tessdata / f"{language}.traineddata"), prefix],  # noqa: S607
            check=True, capture_output=True)
        listed = Path(tmp) / "words.txt"
        subprocess.run(  # noqa: S603
            ["dawg2wordlist", f"{prefix}lstm-unicharset", f"{prefix}lstm-word-dawg", str(listed)],  # noqa: S607
            check=True, capture_output=True)
        lines = listed.read_text(encoding="utf-8").splitlines()
    return {w.casefold() for w in (line.strip() for line in lines) if WORD.fullmatch(w)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tessdata", type=Path, default=TESSDATA)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    found: set[str] = set()
    for language in LANGUAGES:
        found |= words(language, args.tessdata)
    data = ("\n".join(sorted(found)) + "\n").encode("utf-8")
    args.out.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    print(f"wrote {args.out}: {len(found)} words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
