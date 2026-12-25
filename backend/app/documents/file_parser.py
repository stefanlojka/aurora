"""Opens an uploaded file with PDFium or Pillow, in a process of its own.

    python -I -B file_parser.py <pdf|PNG|JPEG|TIFF> <max pages> <max pixels>    # the file on stdin

`file_validation.py` starts one for each upload. Both libraries are native parsers of untrusted
input, and the API holds the signing secret, so they never run inside the API. This process gets
an empty environment, and gives up its rights before it touches the file (`_lock_down`): from then
on it can't open a file or a connection, or start a program. It answers with one line of JSON, a
page count or the reason for refusing the file, and the API doesn't trust more than that.

It runs as a script and imports nothing of AURORA.
"""

from __future__ import annotations

import io
import json
import resource
import sys

MAX_PAGE_SIDE = 32_000  # Tesseract rejects longer sides (see ml.preprocessing.ocr)
MAX_PDF_PAGE_POINTS = 14_400.0  # 200 inches at 72 pt/in
MAX_PNG_TEXT_MEMORY = 2 * 1024 * 1024  # cap Pillow PNG compressed text chunk inflation
MAX_MEMORY = 640 * 1024 * 1024  # one decoded image has at most 160 MB
MAX_CPU_SECONDS = 20
_MODE_BYTES_PER_PIXEL = {
    "1": 1, "L": 1, "P": 1, "LA": 2, "PA": 2, "I;16": 2, "I;16B": 2, "I;16L": 2, "I;16N": 2,
    "RGB": 3, "YCbCr": 3, "LAB": 3, "HSV": 3, "RGBA": 4, "RGBX": 4, "CMYK": 4, "I": 4, "F": 4,
}


class Refused(Exception):
    """The file isn't accepted. The reason is a key of `file_validation.REFUSALS`."""

    def __init__(self, reason: str, count: int | None = None) -> None:
        super().__init__(reason)
        self.reason, self.count = reason, count


def pdf_pages(data: bytes, max_pages: int) -> int:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise Refused("encrypted_pdf" if "password" in str(exc).lower() else "malformed_pdf") from exc
    try:
        pages = len(pdf)
        if pages == 0:
            raise Refused("empty_pdf")
        if pages > max_pages:
            raise Refused("too_many_pages", pages)
        for index in range(pages):
            page = pdf[index]
            try:
                width, height = page.get_size()
            finally:
                page.close()
            if width <= 0 or height <= 0:
                raise Refused("malformed_pdf")
            if max(width, height) > MAX_PDF_PAGE_POINTS:
                raise Refused("too_large")
        return pages
    except pdfium.PdfiumError as exc:
        raise Refused("malformed_pdf") from exc
    finally:
        pdf.close()


def image_pages(data: bytes, image_format: str, max_pages: int, max_pixels: int) -> int:
    from PIL import Image, PngImagePlugin

    PngImagePlugin.MAX_TEXT_MEMORY = MAX_PNG_TEXT_MEMORY
    max_frame_bytes = max_pixels * 4
    try:
        with Image.open(io.BytesIO(data), formats=[image_format]) as img:
            frames = int(getattr(img, "n_frames", 1))
            if frames > max_pages:
                raise Refused("too_many_pages", frames)
            _check_size(img, max_pixels, max_frame_bytes)
            img.verify()
        # verify() leaves the image unusable; reopen and decode every page fully to catch
        # truncated files that pass the header checks. Each page of a TIFF has its own size.
        total_pixels = 0
        with Image.open(io.BytesIO(data), formats=[image_format]) as img:
            for frame in range(frames):
                img.seek(frame)
                total_pixels += _check_size(img, max_pixels, max_frame_bytes)
                if total_pixels > max_pixels * 2:
                    raise Refused("too_large")
                img.load()
        return frames
    except Refused:
        raise
    except (Image.DecompressionBombError, MemoryError) as exc:
        raise Refused("too_large") from exc
    except Exception as exc:  # Pillow's readers raise many kinds for a damaged file
        raise Refused("malformed_image") from exc


def _check_size(img, max_pixels: int, max_frame_bytes: int) -> int:
    """Before decoding: the size is in the header."""
    width, height = img.size
    pixels = width * height
    bpp = _MODE_BYTES_PER_PIXEL.get(img.mode, 4)
    if pixels > max_pixels or max(width, height) > MAX_PAGE_SIDE or pixels * bpp > max_frame_bytes:
        raise Refused("too_large")
    if width < 50 or height < 50:
        raise Refused("too_small")
    return pixels


def _load_libraries(kind: str) -> None:
    """Everything the parsing needs from the disk, before the rights are given up."""
    if kind == "pdf":
        import pypdfium2  # noqa: F401
    else:
        from PIL import Image

        Image.init()  # every reader, and what those import


def _lock_down() -> None:
    """For good: a process without privileges can't raise its hard limits again."""
    if sys.platform == "linux":  # macOS doesn't take this one
        resource.setrlimit(resource.RLIMIT_DATA, (MAX_MEMORY, MAX_MEMORY))
    for limit, value in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_CPU, MAX_CPU_SECONDS),
        (resource.RLIMIT_NPROC, 0),  # no other process or thread
        (resource.RLIMIT_NOFILE, 0),  # no new file and no connection; stdin and stdout stay open
    ):
        resource.setrlimit(limit, (value, value))


def main(argv: list[str]) -> int:
    kind, max_pages, max_pixels = argv[0], int(argv[1]), int(argv[2])
    _load_libraries(kind)
    data = sys.stdin.buffer.read()
    _lock_down()
    try:
        pages = (pdf_pages(data, max_pages) if kind == "pdf"
                 else image_pages(data, kind, max_pages, max_pixels))
        answer = {"pages": pages}
    except Refused as exc:
        answer = {"refused": exc.reason, "count": exc.count}
    sys.stdout.write(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
