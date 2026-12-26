"""A scan with a text of its own is also read from its picture, to check that text
(docs/ai-ml.md)."""

import io
import time

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from ml.extraction.extractor import RuleBasedExtractor
from ml.extraction.readings import Picture
from ml.preprocessing import ocr

LAYER = "Text that came with the scan, long enough to be used"
LINES = 6  # together longer than a footer (ocr.SHORT_LAYER_CHARS)


def _pdf(*pages: str) -> bytes:
    """Pages: `hidden` or `visible` text on a scan, a `scan` without text, or a `digital` page."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    for i, kind in enumerate(pages):
        if kind != "digital":
            c.drawImage(ImageReader(Image.new("L", (170 + i, 220), 255)), 0, 0, 612, 792)
        if kind != "scan":
            text = c.beginText(40, 700)
            text.setTextRenderMode(3 if kind == "hidden" else 0)
            text.textLines([LAYER] * LINES)
            c.drawText(text)
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def reads(monkeypatch):
    calls = []

    def read(image, **kwargs):
        calls.append(kwargs)
        return ocr.Reading("what the picture shows", [ocr.Token("what", 0, 4, (0, 0, 1, 1), 0.9)], 0.9)

    monkeypatch.setattr(ocr, "read_image", read)
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: False)
    return calls


def test_scans_with_a_text_are_read_and_keep_their_text(reads):
    data = _pdf("hidden", "digital", "visible", "scan")
    before = ocr.extract_pdf(data, render_previews=False)
    assert len(reads) == 1 and all(p.picture is None for p in before)  # off: only the page without text
    pages = ocr.extract_pdf(data, render_previews=False, check_text_layers=True)
    assert [p.picture is not None for p in pages] == [True, False, True, False]
    assert [(p.text, p.tokens, p.confidence, p.method) for p in pages] == [
        (p.text, p.tokens, p.confidence, p.method) for p in before]
    assert "picture" not in pages[1].to_artifact()
    assert pages[0].to_artifact()["picture"] == {
        "language": ocr.DEFAULT_LANGUAGE, "tokens": [{"t": "what", "b": [0, 0, 1, 1]}]}


def test_a_failed_check_is_recorded_and_the_document_goes_on(monkeypatch):
    def fail(image, **kwargs):
        raise ocr.OcrError("timed out", retryable=True)

    monkeypatch.setattr(ocr, "read_image", fail)
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: False)
    (page,) = ocr.extract_pdf(_pdf("hidden"), render_previews=False, check_text_layers=True)
    assert page.text.startswith("Text that came") and page.method == "text_layer"
    assert page.to_artifact()["picture"] == {"language": ocr.DEFAULT_LANGUAGE, "error": "timed out"}


def test_the_checks_come_last_and_stop_at_the_time_limit(monkeypatch):
    """Pages without a text need the time more. What isn't read by then goes to review."""
    order = []

    def read(image, *, deadline, **kwargs):
        order.append(image.size)
        time.sleep(max(0.0, deadline - time.monotonic()))
        return ocr.Reading("read", [], 0.9)

    monkeypatch.setattr(ocr, "read_image", read)
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: False)
    hidden, scan = ocr.extract_pdf(_pdf("hidden", "scan"), render_previews=False, total_timeout=1.0,
                                   check_text_layers=True)
    assert scan.text == "read" and len(order) == 1
    assert hidden.method == "text_layer" and "time budget" in hidden.picture.error


def test_a_page_already_read_because_it_looked_turned_is_not_read_twice(monkeypatch, reads):
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: True)
    monkeypatch.setattr(ocr, "_contradicts", lambda reading, text: False)
    (page,) = ocr.extract_pdf(_pdf("hidden"), render_previews=False, check_text_layers=True)
    assert len(reads) == 1 and page.picture.tokens[0].text == "what"


def test_every_kind_of_value_is_checked():
    text = "INVOICE\nInvoice number: INV-4711\nInvoice date: 2026-03-14\nTotal: 1200.00 SEK\n"
    boxes, words, y = [], [], 0.1
    start = 0
    for line in text.splitlines():
        x = 0.1
        for word in line.split(" "):
            boxes.append((start, start + len(word), (x, y, x + 0.09, y + 0.02)))
            words.append((word, (x, y, x + 0.09, y + 0.02)))
            start, x = start + len(word) + 1, x + 0.1
        y += 0.1

    def hints(changes, picture=True):
        shown = [(changes.get(w, w), b) for w, b in words]
        found = RuleBasedExtractor().extract("invoice", [text], None, None, [boxes], None,
                                             [Picture(shown)] if picture else [None])
        return {e.name for e in found if "text_differs_from_page" in e.review_hints}

    assert hints({}) == set() and hints({"INV-4711": "X"}, picture=False) == set()
    assert hints({"INV-4711": "INV-4712"}) == {"invoice_number"}
    assert hints({"2026-03-14": "2026-08-14"}) == {"invoice_date"}
    assert "total_amount" in hints({"1200.00": "9200.00"})
