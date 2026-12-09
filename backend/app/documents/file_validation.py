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
import warnings
from dataclasses import dataclass

from app.core.errors import FileTooLarge, UnsupportedFile, ValidationFailed

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
TIFF = "image/tiff"

SUPPORTED_TYPES = (PDF, PNG, JPEG, TIFF)

_SIGNATURES: list[tuple[bytes, str]] = [
    (b"%PDF-", PDF),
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
        if content_type == PDF:
            # PDF headers may be preceded by a few junk bytes; the spec allows 1024.
            if signature in head:
                return PDF
        elif head.startswith(signature):
            return content_type
    return None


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
            return pages
        finally:
            pdf.close()


def _validate_image(data: bytes, max_pixels: int) -> int:
    # Imported lazily (like pypdfium2): upload validation runs only in the API, and
    # workers import the pipeline module without needing imaging libraries.
    from PIL import Image, UnidentifiedImageError

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                width, height = img.size
                if width * height > max_pixels:
                    raise ValidationFailed("The image resolution is too large", reason="too_large")
                if width < 50 or height < 50:
                    raise ValidationFailed("The image is too small to process", reason="too_small")
                frames = getattr(img, "n_frames", 1)
                img.verify()
            # verify() leaves the image unusable; reopen and decode fully to catch
            # truncated files that pass the header checks.
            with Image.open(io.BytesIO(data)) as img:
                img.load()
            return int(frames)
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValidationFailed("The image is malformed or corrupted", reason="malformed_image") from exc
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise ValidationFailed("The image resolution is too large", reason="too_large") from exc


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
        pages = _validate_image(data, max_image_pixels)
        if pages > max_pdf_pages:
            raise ValidationFailed("Too many image frames", reason="too_many_pages")
    return ValidatedFile(
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=pages,
        filename=sanitize_filename(filename),
    )
