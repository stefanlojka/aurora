"""Pages scanned upside down or sideways are read and shown upright (ADR 0004)."""

import io
import shutil

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from ml.evaluation import ocr_eval
from ml.preprocessing import ocr

LINES = [
    "Service agreement between Example Supplies and Sample Services",
    "The supplier delivers office furniture to the customer every month",
    "Contract number SA-2026-0417 starts on the first day of March",
    "Payment is due within thirty days after the invoice was received",
    "Either party may end this agreement with three months written notice",
    "Changes to this agreement are valid only when made in writing",
]
NOISE = "~saiyddns ajdwexy pue ssausng uaamyaq jusawaaide adjAJaS\n!!' ,, yyuow AJaAa Jawojsno ay} 0}"

needs_tesseract = pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract is not installed")


@pytest.fixture(scope="module")
def page_image() -> Image.Image:
    return ocr_eval.render_clean("\n".join(LINES * 4), ocr_eval.load_font())


def _turned(image: Image.Image, degrees: int = 180) -> Image.Image:
    """The scan that is upright again after a clockwise turn of `degrees`."""
    return image.rotate(degrees, expand=True)


def _png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def _scan_pdf(image: Image.Image, layer: str) -> bytes:
    """A page that is one image with an invisible text layer, as scanners write them."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    c.drawImage(ImageReader(image), 0, 0, 612, 792)
    text = c.beginText(40, 700)
    text.setTextRenderMode(3)
    for line in layer.splitlines():
        text.textLine(line)
    c.drawText(text)
    c.showPage()
    c.save()
    return buf.getvalue()


def _assert_upright(page: ocr.Page, upright: Image.Image) -> None:
    """The preview looks like the upright page, and a box of the first line is at its top."""
    preview = Image.open(io.BytesIO(page.image_png)).convert("L")
    same = np.asarray(upright.convert("L").resize(preview.size), dtype=float)
    shown = np.asarray(preview, dtype=float)
    assert np.abs(shown - same).mean() < np.abs(shown - same[::-1, ::-1]).mean() / 2
    first = next(t for t in page.tokens if t.text == "Service")
    assert first.bbox[1] < 0.15 and first.bbox[0] < 0.2


@needs_tesseract
@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_a_turned_scan_is_made_upright(page_image, degrees):
    (page,) = ocr.extract_image(_png(_turned(page_image, degrees)))
    assert page.turned == degrees and page.to_artifact()["turned"] == degrees
    assert (page.width, page.height) == page_image.size
    assert LINES[2] in page.text and page.confidence > 0.8
    _assert_upright(page, page_image)


@needs_tesseract
def test_a_small_upside_down_scan_is_turned(page_image):
    """Small images are read at two scales, each way up."""
    small = page_image.resize((page_image.width // 2, page_image.height // 2), Image.Resampling.LANCZOS)
    (page,) = ocr.extract_image(_png(_turned(small)))
    assert page.turned == 180 and "SA-2026-0417" in page.text


@needs_tesseract
@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_a_turned_scan_is_read_exactly_like_the_upright_one(page_image, degrees):
    """Tesseract can read sideways lines, but less well: a date was lost that way."""
    (upright,) = ocr.extract_image(_png(page_image), render_previews=False)
    (page,) = ocr.extract_image(_png(_turned(page_image, degrees)), render_previews=False)
    assert (page.text, page.tokens, page.confidence) == (upright.text, upright.tokens, upright.confidence)


@needs_tesseract
def test_an_upright_scan_is_left_alone(page_image):
    (page,) = ocr.extract_image(_png(page_image))
    assert page.turned == 0 and LINES[2] in page.text
    _assert_upright(page, page_image)


@needs_tesseract
def test_a_noise_text_layer_of_an_upside_down_scan_is_replaced(page_image):
    (page,) = ocr.extract_pdf(_scan_pdf(_turned(page_image), NOISE))
    assert (page.method, page.turned) == ("ocr", 180)
    assert LINES[2] in page.text
    _assert_upright(page, page_image)


@needs_tesseract
def test_a_correct_text_layer_of_an_upside_down_scan_is_kept(page_image):
    """Some scanners read the page the right way up but store it as scanned."""
    (page,) = ocr.extract_pdf(_scan_pdf(_turned(page_image), "\n".join(LINES)))
    assert (page.method, page.turned, page.confidence) == ("text_layer", 0, None)
    assert LINES[2] in page.text


@needs_tesseract
@pytest.mark.parametrize(("layer", "read_twice"), [(NOISE, True), ("\n".join(LINES), False)])
def test_a_turned_scan_is_read_a_second_time_only_when_its_reading_is_kept(
    page_image, layer, read_twice, monkeypatch
):
    languages, tesseract = [], ocr._tesseract
    monkeypatch.setattr(ocr, "_tesseract", lambda *a, language, **k: languages.append(language)
                        or tesseract(*a, language=language, **k))
    (page,) = ocr.extract_pdf(_scan_pdf(_turned(page_image), layer), second_language="swe")
    assert (page.second is not None) == read_twice
    assert languages.count("swe") == read_twice  # a kept layer costs no second reading
    if read_twice:  # read upright, as the kept reading was
        assert LINES[2].split()[0] in [t.text for t in page.second.tokens]


def test_pages_that_are_not_scans_are_never_checked(monkeypatch):
    """A born-digital page's text is exact, whatever else is on the page."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    for i, line in enumerate(LINES):
        c.drawString(40, 700 - 20 * i, line)
    c.drawImage(ImageReader(Image.new("RGB", (50, 50), "red")), 400, 600, 100, 100)  # a logo
    c.showPage()
    c.save()
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: pytest.fail("checked a born-digital page"))
    (page,) = ocr.extract_pdf(buf.getvalue(), render_previews=False)
    assert page.method == "text_layer"


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_scan_is_recognised_at_every_page_rotation(rotation):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(792, 400), invariant=True)
    c.drawImage(ImageReader(Image.new("RGB", (80, 40), "white")), 0, 0, 792, 400)
    c.showPage()
    c.save()
    pdf = pdfium.PdfDocument(buf.getvalue())
    pdf[0].set_rotation(rotation)
    assert ocr._is_scan(pdf[0])
    pdf.close()


def _readings(monkeypatch, *confidences):
    """Tesseract's successive readings of a large page, by confidence (None: no text)."""
    calls = iter(confidences)

    def read(exe, prepared, **kwargs):
        conf = next(calls)
        return ("", [], None) if conf is None else (f"read at {conf}", [], conf)

    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", read)
    return ocr.read_image(Image.new("L", (1700, 2200), 255))


def test_a_confident_reading_is_not_repeated(monkeypatch):
    assert _readings(monkeypatch, ocr.TURN_BELOW).turned == 0  # a second call would fail


def test_a_bad_scan_is_turned_only_for_a_clearly_better_reading(monkeypatch):
    assert _readings(monkeypatch, 0.45, 0.45 + ocr.TURN_GAIN - 0.01).turned == 0
    assert _readings(monkeypatch, 0.45, 0.45 + ocr.TURN_GAIN + 0.01).turned == 180


def test_a_page_without_text_is_not_turned(monkeypatch):
    """It must fail loudly, not come back as noise read the other way up."""
    assert _readings(monkeypatch, None).text == ""


@needs_tesseract
def test_a_photo_with_a_rotation_tag_is_shown_as_it_was_read(page_image):
    """The boxes were right for the upright page, but the preview showed the photo sideways."""
    exif = Image.Exif()
    exif[0x0112] = 6  # "turn 90 degrees clockwise to view"
    buf = io.BytesIO()
    page_image.rotate(90, expand=True).save(buf, "JPEG", exif=exif)
    (page,) = ocr.extract_image(buf.getvalue())
    assert (page.width, page.height) == page_image.size and page.turned == 0
    _assert_upright(page, page_image)
