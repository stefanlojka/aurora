"""Upload validation.

The declared content type and file extension are *not* trusted: the type is
detected from the file signature and the content is then parsed defensively
(page/pixel limits, encryption, corruption) before anything is stored. The parsing
happens in a process of its own without any secret (`file_parser.py`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AuroraError, FileTooLarge, UnsupportedFile, ValidationFailed

log = logging.getLogger(__name__)

PDF = "application/pdf"
PNG = "image/png"
JPEG = "image/jpeg"
TIFF = "image/tiff"

SUPPORTED_TYPES = (PDF, PNG, JPEG, TIFF)
_PARSER = Path(__file__).with_name("file_parser.py")
_PARSER_KIND = {PDF: "pdf", PNG: "PNG", JPEG: "JPEG", TIFF: "TIFF"}
PARSER_SECONDS = 20  # nginx gives up on a request after 60
# Files parsed at the same time: a decoded image can take 160 MB of the container's memory.
_PARSER_TURNS = threading.BoundedSemaphore(2)

# Why the parser refuses a file -> what the user is told. `{count}` and `{limit}` are pages.
REFUSALS: dict[str, tuple[type[AuroraError], str]] = {
    "encrypted_pdf": (UnsupportedFile, "Encrypted PDFs are not supported"),
    "malformed_pdf": (ValidationFailed, "The PDF is malformed or corrupted"),
    "empty_pdf": (ValidationFailed, "The PDF has no pages"),
    "malformed_image": (ValidationFailed, "The image is malformed or corrupted"),
    "too_many_pages": (ValidationFailed, "The file has {count} pages; the limit is {limit}"),
    "too_large": (ValidationFailed, "The pages are too large"),
    "too_small": (ValidationFailed, "The image is too small to process"),
    "too_slow": (ValidationFailed, "The file took too long to open"),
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


def _refuse(reason: str, count: int | None = None, limit: int = 0) -> AuroraError:
    error, message = REFUSALS[reason]
    return error(message.format(count=count, limit=limit), reason=reason)


def _count_pages(data: bytes, content_type: str, max_pages: int, max_pixels: int) -> int:
    """The number of pages, from a parser process that sees nothing but the file."""
    broken = "malformed_pdf" if content_type == PDF else "malformed_image"
    with _PARSER_TURNS:
        try:
            done = subprocess.run(  # noqa: S603  our own script, fixed arguments
                [sys.executable, "-I", "-B", str(_PARSER), _PARSER_KIND[content_type],
                 str(max_pages), str(max_pixels)],
                input=data, capture_output=True, timeout=PARSER_SECONDS, env={}, cwd="/", check=False)
        except subprocess.TimeoutExpired:
            raise _refuse("too_slow") from None
    if done.returncode < 0:  # ended by a signal: the file crashed it, or used up its limits
        log.warning("the file parser was ended", extra={"signal": -done.returncode,
                                                        "content_type": content_type})
        raise _refuse(broken)
    try:
        answer = json.loads(done.stdout)
        pages, refused, count = answer.get("pages"), answer.get("refused"), answer.get("count")
    except (ValueError, AttributeError):
        # Not the file's fault, for example a missing library.
        raise RuntimeError(f"the file parser failed with exit code {done.returncode}: "
                           f"{done.stderr[-500:].decode(errors='replace')}") from None
    if type(pages) is int and 1 <= pages <= max_pages:
        return pages
    raise _refuse(refused if refused in REFUSALS else broken,
                  count if type(count) is int else None, max_pages)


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
    pages = _count_pages(data, content_type, max_pdf_pages, max_image_pixels)
    return ValidatedFile(
        content_type=content_type,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        page_count=pages,
        filename=sanitize_filename(filename),
    )
