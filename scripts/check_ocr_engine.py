"""Check that the OCR image has the Tesseract and language data the OCR measurements used.

Every OCR number in docs/evaluation was measured with Tesseract 5.5.0 and these language
files. worker-ocr.Dockerfile pins their Debian packages; this checks what actually got
installed, so that a changed package can't change the readings unnoticed. CI runs it in the
OCR image:

    docker run --rm -v "$PWD/scripts:/check:ro" --entrypoint python aurora/worker-ocr:ci \
        -I /check/check_ocr_engine.py
"""

from __future__ import annotations

import sys

from ml.preprocessing import ocr

VERSION = "tesseract 5.5.0"
# SHA-256 of each language file. eng and swe are the ones recorded with the OCR evaluation
# (docs/evaluation/ocr-tesseract.json, "language_data"); osd finds turned pages (ADR 0004).
LANGUAGE_DATA = {
    "eng": "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2",
    "swe": "f7304988d41f833efebcc2d529df54b1903ecebbc3da1faabd19a0fddd4fe586",
    "osd": "9cf5d576fcc47564f11265841e5ca839001e7e6f38ff7f7aacf46d15a96b00ff",
}


def differences() -> list[str]:
    found = []
    version = ocr.tesseract_version()
    if version != VERSION:
        found.append(f"engine: {version!r}, expected {VERSION!r}")
    for lang, digest in ocr.language_data("+".join(LANGUAGE_DATA)).items():
        if digest != LANGUAGE_DATA[lang]:
            found.append(f"{lang}.traineddata: {digest}, expected {LANGUAGE_DATA[lang]}")
    return found


def main() -> int:
    found = differences()
    for line in found:
        print(line)
    print(f"{len(found)} difference(s) from the Tesseract the OCR measurements used")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
