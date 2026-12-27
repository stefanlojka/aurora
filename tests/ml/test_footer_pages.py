"""A picture on a page that has only a footer of its own is read (ADR 0004)."""

import io
import shutil

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from ml.evaluation import ocr_eval
from ml.preprocessing import ocr

FOOTER = "17 Quarry Lane Parish Council Agenda 19/11/26"
INVOICE = ["INVOICE", "Hedlund Heating Ltd", "Invoice number INV-4711", "Service of the boiler in the village hall",
           "Replacement of two valves and the pump", "Payment within thirty days please"]
needs_tesseract = pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract is not installed")


def _pdf(image: Image.Image, share: float, layer: str = FOOTER) -> bytes:
    """A page with a picture on the upper `share` of it, and visible text at its foot."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    c.drawImage(ImageReader(image), 0, 792 * (1 - share), 612, 792 * share)
    text = c.beginText(40, 60)
    text.textLines(layer)
    c.drawText(text)
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(scope="module")
def invoice() -> Image.Image:
    return ocr_eval.render_clean("\n".join(INVOICE), ocr_eval.load_font())


@needs_tesseract
@pytest.mark.parametrize("share", [0.4, 0.6, 1.0])  # beside the footer, and under it
def test_the_picture_is_read_with_its_footer(invoice, share):
    (page,) = ocr.extract_pdf(_pdf(invoice, share), render_previews=False, check_text_layers=True)
    assert (page.method, page.picture) == ("ocr", None) and page.confidence > 0.6
    assert "INV-4711" in page.text and "Agenda" in page.text


def _reads(monkeypatch, text: str) -> list:
    calls = []

    def read(image, **kwargs):
        calls.append(kwargs)
        return ocr.Reading(text, [ocr.Token("word", 0, 4, (0, 0, 1, 1), 0.9)], 0.9)

    monkeypatch.setattr(ocr, "read_image", read)
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: False)
    return calls


@pytest.mark.parametrize("share", [0.4, 1.0])
def test_the_text_is_kept_if_the_picture_says_little_more(monkeypatch, share):
    """A photograph, or a short scan whose text came with it. A scan isn't read a second time to check it."""
    calls = _reads(monkeypatch, "Quarry Lane Parish Council Agenda and a stray mark")
    (page,) = ocr.extract_pdf(_pdf(Image.new("L", (300, 300), 200), share), render_previews=False,
                              check_text_layers=True)
    assert (page.method, page.text.strip(), len(calls)) == ("text_layer", FOOTER, 1)
    assert (page.picture is not None) == (share == 1.0)


@pytest.mark.parametrize("share, layer", [(0.2, FOOTER), (0.4, "\n".join([FOOTER] * 8))])
def test_a_small_picture_or_a_longer_text_needs_no_reading(monkeypatch, share, layer):
    calls = _reads(monkeypatch, "far more words " * 50)
    (page,) = ocr.extract_pdf(_pdf(Image.new("L", (300, 300), 200), share, layer), render_previews=False)
    assert page.method == "text_layer" and not calls


def test_a_picture_that_cannot_be_read_in_time_fails_the_document(monkeypatch):
    """As for a scan without text: a footer alone would look like a page that was read. A scan with text of
    its own keeps it, if the check of that text then says that nothing was compared."""
    def fail(image, **kwargs):
        raise ocr.OcrError("timed out", retryable=True)

    monkeypatch.setattr(ocr, "read_image", fail)
    with pytest.raises(ocr.OcrError, match="timed out"):
        ocr.extract_pdf(_pdf(Image.new("L", (300, 300), 200), 0.4), render_previews=False,
                        check_text_layers=True)
    scan = _pdf(Image.new("L", (300, 300), 200), 1.0)
    with pytest.raises(ocr.OcrError, match="timed out"):
        ocr.extract_pdf(scan, render_previews=False, check_text_layers=False)
    (page,) = ocr.extract_pdf(scan, render_previews=False, check_text_layers=True)
    assert (page.method, page.text.strip()) == ("text_layer", FOOTER) and "timed out" in page.picture.error
