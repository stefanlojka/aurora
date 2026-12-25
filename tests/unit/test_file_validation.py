import io
import json
import struct
import subprocess
import sys
import textwrap

import pytest
from PIL import Image, TiffImagePlugin
from reportlab.pdfgen import canvas

from app.core.errors import FileTooLarge, UnsupportedFile, ValidationFailed
from app.documents import file_parser, file_validation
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


def test_uploads_can_be_checked_at_the_same_time():
    from concurrent.futures import ThreadPoolExecutor

    data = pdf(3)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: validate_upload(data, "a.pdf", **LIMITS).page_count, range(12)))
    assert set(results) == {3}


def tiff(*sizes: tuple[int, int]) -> bytes:
    buf = io.BytesIO()
    first, *rest = [Image.new("1", size, 1) for size in sizes]
    first.save(buf, format="TIFF", save_all=True, append_images=rest, compression="group4")
    return buf.getvalue()


def test_every_page_of_an_image_is_checked():
    assert validate_upload(tiff((400, 300), (300, 400)), "a.tiff", **LIMITS).page_count == 2
    bomb = tiff((400, 300), (9000, 9000))
    assert len(bomb) < 20_000
    for data, reason in ((bomb, "too_large"), (tiff((400, 300), (10, 10)), "too_small"),
                         (tiff(*[(400, 300)] * 4), "too_many_pages")):
        with pytest.raises(ValidationFailed) as info:
            validate_upload(data, "a.tiff", **LIMITS)
        assert info.value.details["reason"] == reason


def test_a_damaged_later_page_is_malformed(monkeypatch):
    load = TiffImagePlugin.TiffImageFile.load

    def damaged(self):
        if self.tell() == 1:
            raise struct.error("unpack requires a buffer of 4 bytes")
        return load(self)

    monkeypatch.setattr(TiffImagePlugin.TiffImageFile, "load", damaged)
    with pytest.raises(file_parser.Refused) as info:
        file_parser.image_pages(tiff((400, 300), (400, 300)), "TIFF", 3, 20_000_000)
    assert info.value.reason == "malformed_image"


def test_a_picture_that_mentions_a_pdf_is_a_picture():
    from app.documents.file_validation import sniff_content_type

    assert sniff_content_type(b"\x89PNG\r\n\x1a\n" + b"tEXt%PDF-1.7") == "image/png"
    assert sniff_content_type(b"junk\n%PDF-1.7") == "application/pdf"


def test_cumulative_multi_frame_tiff_and_extreme_dimensions_are_rejected():
    # Three frames each within max_image_pixels=1_000_000 (900k px each), but total 2.7M > 2 * 1M.
    multi = tiff((1000, 900), (1000, 900), (1000, 900))
    with pytest.raises(ValidationFailed) as info:
        validate_upload(multi, "multi.tiff", **{**LIMITS, "max_image_pixels": 1_000_000})
    assert info.value.details["reason"] == "too_large"

    # Long thin strip under total pixel cap but over MAX_PAGE_SIDE (32_000).
    strip = png(32_001, 60)
    with pytest.raises(ValidationFailed) as info:
        validate_upload(strip, "strip.png", **LIMITS)
    assert info.value.details["reason"] == "too_large"

    # Oversized PDF page (> 14_400 pt).
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(15_000, 1000), invariant=1)
    c.drawString(72, 72, "Huge")
    c.showPage()
    c.save()
    with pytest.raises(ValidationFailed) as info:
        validate_upload(buf.getvalue(), "huge-page.pdf", **LIMITS)
    assert info.value.details["reason"] == "too_large"


# --- the parser's own process ------------------------------------------------------------------


def _parser(monkeypatch, tmp_path, code: str) -> None:
    script = tmp_path / "parser.py"
    script.write_text(textwrap.dedent(code))
    monkeypatch.setattr(file_validation, "_PARSER", script)


def test_the_parser_gets_no_secret(monkeypatch, tmp_path):
    monkeypatch.setenv("AURORA_JWT_SECRET", "for-the-api-only")
    # Answers with as many "pages" as it has variables, and at least one.
    _parser(monkeypatch, tmp_path, """
        import json, os
        print(json.dumps({"pages": 1 + sum(k.startswith("AURORA") or v == "for-the-api-only"
                                           for k, v in os.environ.items())}))
    """)
    assert validate_upload(pdf(), "a.pdf", **LIMITS).page_count == 1


def test_the_locked_down_parser_can_open_and_start_nothing():
    code = f"""
        import json, os, resource, socket, sys
        sys.path.insert(0, {str(file_validation._PARSER.parent)!r})
        import file_parser
        file_parser._lock_down()
        def works(f):
            try:
                f()
                return True
            except (OSError, ValueError):
                return False
        print(json.dumps({{
            "file": works(lambda: open("/etc/hosts")),
            "connection": works(lambda: socket.socket()),
            "process": works(lambda: os.fork()),
            "raise": works(lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))),
        }}))
    """
    done = subprocess.run([sys.executable, "-I", "-c", textwrap.dedent(code)],  # noqa: S603
                          capture_output=True, check=True, env={})
    assert json.loads(done.stdout) == {"file": False, "connection": False, "process": False,
                                       "raise": False}


@pytest.mark.parametrize(("code", "reason"), [
    ("import os; os.abort()", "malformed_pdf"),  # a crash ends the parser, not the API
    ("import time; time.sleep(30)", "too_slow"),
    ("print('{\"pages\": 4}')", "malformed_pdf"),  # more than it may accept
    ("print('{\"pages\": true}')", "malformed_pdf"),
    ("print('{\"refused\": \"<b>made up</b>\"}')", "malformed_pdf"),
])
def test_the_parsers_answer_is_not_trusted(monkeypatch, tmp_path, code, reason):
    monkeypatch.setattr(file_validation, "PARSER_SECONDS", 1 if "sleep" in code else 20)
    _parser(monkeypatch, tmp_path, code)
    with pytest.raises(ValidationFailed) as info:
        validate_upload(pdf(), "a.pdf", **LIMITS)
    assert info.value.details["reason"] == reason


def test_a_broken_parser_is_not_the_files_fault(monkeypatch, tmp_path):
    _parser(monkeypatch, tmp_path, "import a_missing_library")
    with pytest.raises(RuntimeError, match="a_missing_library"):
        validate_upload(pdf(), "a.pdf", **LIMITS)
