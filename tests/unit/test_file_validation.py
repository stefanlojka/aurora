import io

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from app.core.errors import FileTooLarge, UnsupportedFile, ValidationFailed
from app.documents.file_validation import sanitize_filename, validate_upload

LIMITS = {"max_bytes": 2_000_000, "max_pdf_pages": 3, "max_image_pixels": 20_000_000}


def pdf(pages: int = 1, encrypt: str | None = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1, encrypt=encrypt)
    for i in range(pages):
        c.drawString(72, 720, f"Page {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def png(w: int = 400, h: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("L", (w, h), 255).save(buf, format="PNG")
    return buf.getvalue()


def test_valid_pdf_is_accepted_and_hashed():
    v = validate_upload(pdf(2), "Invoice.pdf", **LIMITS)
    assert v.content_type == "application/pdf"
    assert v.page_count == 2
    assert len(v.sha256) == 64


def test_content_type_comes_from_bytes_not_extension():
    v = validate_upload(png(), "looks-like.pdf", **LIMITS)
    assert v.content_type == "image/png"


@pytest.mark.parametrize(("data", "exc"), [
    (b"", ValidationFailed),
    (b"plain text", UnsupportedFile),
    (b"%PDF-1.7\n garbage", ValidationFailed),
    (b"\x89PNG\r\n\x1a\n" + b"0" * 40, ValidationFailed),
])
def test_invalid_content_is_rejected(data, exc):
    with pytest.raises(exc):
        validate_upload(data, "x", **LIMITS)


def test_encrypted_pdf_is_rejected():
    with pytest.raises(UnsupportedFile) as info:
        validate_upload(pdf(encrypt="pw"), "secret.pdf", **LIMITS)
    assert info.value.details["reason"] == "encrypted_pdf"


def test_page_and_size_limits():
    with pytest.raises(ValidationFailed):
        validate_upload(pdf(4), "long.pdf", **LIMITS)
    with pytest.raises(FileTooLarge):
        validate_upload(pdf(1), "big.pdf", **{**LIMITS, "max_bytes": 100})


def test_decompression_bomb_is_rejected():
    with pytest.raises(ValidationFailed):
        validate_upload(png(6000, 6000), "huge.png", **{**LIMITS, "max_image_pixels": 1_000_000})


@pytest.mark.parametrize(("raw", "expected"), [
    ("../../etc/passwd", "passwd"),
    ("C:\\Users\\x\\scan.pdf", "scan.pdf"),
    ("<script>.pdf", "_script_.pdf"),
    ("bad\x00name\n.pdf", "badname.pdf"),
    (None, "document"),
    ("..", "document"),
])
def test_filenames_are_sanitized(raw, expected):
    assert sanitize_filename(raw) == expected


def test_pdf_validation_is_safe_under_concurrency():
    """PDFium is not thread-safe; the API validates uploads from a thread pool."""
    from concurrent.futures import ThreadPoolExecutor

    data = pdf(3)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: validate_upload(data, "a.pdf", **LIMITS).page_count, range(64)))
    assert set(results) == {3}
