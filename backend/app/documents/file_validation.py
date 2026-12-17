"""Upload validation.

The declared content type and file extension are *not* trusted: the type is
detected from the file signature and the content is then parsed defensively
(page/pixel limits, encryption, corruption) before anything is stored.
"""

from __future__ import annotations

import hashlib
import io
import re
import threading
import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.core.errors import FileTooLarge, UnsupportedFile, ValidationFailed

if TYPE_CHECKING:
    from PIL.Image import Image

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
TIFF = "image/tiff"

SUPPORTED_TYPES = (PDF, PNG, JPEG, TIFF)
MAX_PAGE_SIDE = 32_000  # Tesseract rejects longer sides (see ml.preprocessing.ocr)
MAX_PDF_PAGE_POINTS = 14_400.0  # 200 inches at 72 pt/in
MAX_PNG_TEXT_MEMORY = 2 * 1024 * 1024  # cap Pillow PNG compressed text chunk inflation
_PIL_FORMAT = {PNG: "PNG", JPEG: "JPEG", TIFF: "TIFF"}
_MODE_BYTES_PER_PIXEL = {
    "1": 1, "L": 1, "P": 1, "LA": 2, "PA": 2, "I;16": 2, "I;16B": 2, "I;16L": 2, "I;16N": 2,
    "RGB": 3, "YCbCr": 3, "LAB": 3, "HSV": 3, "RGBA": 4, "RGBX": 4, "CMYK": 4, "I": 4, "F": 4,
}

_SIGNATURES: list[tuple[bytes, str]] = [
    (b"\x89PNG\r\n\x1a\n", PNG),
    (b"\xff\xd8\xff", JPEG),
    (b"II*\x00", TIFF),
    (b"MM\x00*", TIFF),
]


@dataclass(frozen=True)
class ValidatedFile:
    content_type: str
    size_bytes: int
    sha256: str
    page_count: int
    filename: str


def sniff_content_type(data: bytes) -> str | None:
    head = data[:1024]
    for signature, content_type in _SIGNATURES:
        if head.startswith(signature):
            return content_type
    # After the images, whose own data may contain it: a PDF's header may follow some junk bytes.
    return PDF if b"%PDF-" in head else None


def sanitize_filename(name: str | None) -> str:
    name = (name or "document").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFKC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    return (name or "document")[:200]


# PDFium is not thread-safe and FastAPI runs synchronous work in a thread pool, so
# concurrent uploads must not call into it at the same time (see ml.preprocessing.ocr,
# which guards the OCR worker's own pdfium use the same way).
_PDFIUM_LOCK = threading.Lock()


def _validate_pdf(data: bytes, max_pages: int) -> int:
    import pypdfium2 as pdfium

    with _PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            message = str(exc).lower()
            if "password" in message:
                raise UnsupportedFile("Encrypted PDFs are not supported", reason="encrypted_pdf") from exc
            raise ValidationFailed("The PDF is malformed or corrupted", reason="malformed_pdf") from exc
        try:
            pages = len(pdf)
            if pages == 0:
                raise ValidationFailed("The PDF has no pages", reason="empty_pdf")
            if pages > max_pages:
                raise ValidationFailed(
                    f"The PDF has {pages} pages; the limit is {max_pages}", reason="too_many_pages"
                )
            for index in range(pages):
                page = pdf[index]
                try:
                    width, height = page.get_size()
                finally:
                    page.close()
                if width <= 0 or height <= 0:
                    raise ValidationFailed("The PDF has invalid page dimensions", reason="malformed_pdf")
                if max(width, height) > MAX_PDF_PAGE_POINTS:
                    raise ValidationFailed("The PDF page dimensions are too large", reason="too_large")
            return pages
        except pdfium.PdfiumError as exc:
            raise ValidationFailed("The PDF is malformed or corrupted", reason="malformed_pdf") from exc
        finally:
            pdf.close()


def _validate_image(data: bytes, content_type: str, max_pixels: int, max_pages: int) -> int:
    # Imported lazily (like pypdfium2): upload validation runs only in the API, and
    # workers import the pipeline module without needing imaging libraries.
    from PIL import Image, PngImagePlugin

    PngImagePlugin.MAX_TEXT_MEMORY = MAX_PNG_TEXT_MEMORY
    formats = [_PIL_FORMAT[content_type]]
    max_total_pixels = max_pixels * 2
    max_frame_bytes = max_pixels * 4
    try:
        with Image.open(io.BytesIO(data), formats=formats) as img:
            frames = int(getattr(img, "n_frames", 1))
            if frames > max_pages:
                raise ValidationFailed(f"The image has {frames} pages; the limit is {max_pages}",
                                       reason="too_many_pages")
            _check_size(img, max_pixels, max_frame_bytes)
            img.verify()
        # verify() leaves the image unusable; reopen and decode every page fully to catch
        # truncated files that pass the header checks. Each page of a TIFF has its own size.
        total_pixels = 0
        with Image.open(io.BytesIO(data), formats=formats) as img:
            for frame in range(frames):
                img.seek(frame)
                total_pixels += _check_size(img, max_pixels, max_frame_bytes)
                if total_pixels > max_total_pixels:
                    raise ValidationFailed("The image resolution is too large", reason="too_large")
                img.load()
        return frames
    except ValidationFailed:
        raise
    except Image.DecompressionBombError as exc:
        raise ValidationFailed("The image resolution is too large", reason="too_large") from exc
    except Exception as exc:  # Pillow's readers raise many kinds for a damaged file
        raise ValidationFailed("The image is malformed or corrupted", reason="malformed_image") from exc


def _check_size(img: Image, max_pixels: int, max_frame_bytes: int) -> int:
    """Before decoding: the size is in the header."""
    width, height = img.size
    pixels = width * height
    bpp = _MODE_BYTES_PER_PIXEL.get(img.mode, 4)
    if pixels > max_pixels or max(width, height) > MAX_PAGE_SIDE or pixels * bpp > max_frame_bytes:
        raise ValidationFailed("The image resolution is too large", reason="too_large")
    if width < 50 or height < 50:
        raise ValidationFailed("The image is too small to process", reason="too_small")
    return pixels


def validate_upload(
    data: bytes,
    filename: str | None,
    *,
    max_bytes: int,
    max_pdf_pages: int,
    max_image_pixels: int,
) -> ValidatedFile:
    if not data:
        raise ValidationFailed("The file is empty", reason="empty")
    if len(data) > max_bytes:
        raise FileTooLarge(f"The file exceeds the {max_bytes // (1024 * 1024)} MiB limit", reason="too_large")
    content_type = sniff_content_type(data)
    if content_type is None:
        raise UnsupportedFile(
            "Unsupported file type. Supported: PDF, PNG, JPEG, TIFF", reason="unsupported_type"
        )
    if content_type == PDF:
        pages = _validate_pdf(data, max_pdf_pages)
    else:
        pages = _validate_image(data, content_type, max_image_pixels, max_pdf_pages)
    return ValidatedFile(
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=pages,
        filename=sanitize_filename(filename),
    )
