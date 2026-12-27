"""The upright lines of tables and boxes are erased before a page is read (ml/preprocessing/ocr.py)."""

import io
import shutil

import numpy as np
import pytest
from PIL import Image, ImageDraw

from ml.evaluation import ocr_eval
from ml.preprocessing import ocr

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
A4 = (1654, 2339)  # at 200 dpi
BLACK, WHITE = 0, 255


def _page() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("L", A4, WHITE)
    return image, ImageDraw.Draw(image)


def _dark(image: Image.Image) -> int:
    return sum(image.histogram()[:128])


def test_the_lines_of_a_box_are_erased_and_its_words_stay():
    words, draw = _page()
    font = ocr_eval.load_font().font_variant(size=30)
    draw.text((820, 420), "QL-20731", fill=BLACK, font=font)
    boxed = words.copy()
    for x in (800, 1200):
        ImageDraw.Draw(boxed).line((x, 400, x, 480), fill=BLACK, width=3)
    assert ocr._without_rules(boxed).tobytes() == words.tobytes()


def test_a_page_without_lines_is_not_touched():
    page = ocr_eval.render_page("Invoice number INV-2041\nTotal 1 250.00", ocr_eval.PRESETS[0],
                                ocr_eval.load_font(), seed=7, key="page").convert("L")
    assert ocr._without_rules(page) is page


@pytest.mark.parametrize("shape", [
    (300, 300, 340, 302),     # a dash
    (300, 300, 304, 350),     # the stroke of a letter in a heading
    (300, 300, 330, 900),     # a bar
    (300, 300, 900, 303),     # a line across
], ids=["dash", "letter", "bar", "across"])
def test_what_is_no_line_stays(shape):
    image, draw = _page()
    draw.rectangle(shape, fill=BLACK)
    assert ocr._without_rules(image).tobytes() == image.tobytes()


def test_white_words_in_a_dark_cell_stay():
    image, draw = _page()
    draw.rectangle((200, 300, 1400, 360), fill=BLACK)
    draw.text((220, 312), "UNIT PRICE   VAT   AMOUNT", fill=WHITE, font=ocr_eval.load_font().font_variant(size=30))
    cell = image.crop((190, 290, 1410, 370)).tobytes()
    draw.line((700, 900, 700, 1400), fill=BLACK, width=3)
    erased = ocr._without_rules(image)
    assert erased.crop((190, 290, 1410, 370)).tobytes() == cell
    assert _dark(erased.crop((190, 850, 1410, 1450))) == 0


def test_the_paper_of_a_dim_noisy_photo_is_no_line_and_its_lines_are_found():
    noise = np.random.default_rng(1).normal(0, 12, (A4[1], A4[0]))
    photo = Image.fromarray(np.clip(135 + noise, 0, 255).astype(np.uint8), mode="L")
    assert ocr._without_rules(photo) is photo
    ImageDraw.Draw(photo).line((700, 900, 700, 1400), fill=20, width=3)
    before, after = (_dark(p.crop((690, 950, 711, 1350)).point(lambda v: 0 if v < 60 else 255))
                     for p in (photo, ocr._without_rules(photo)))
    assert (before, after) == (3 * 400, 0)


def test_the_second_reading_sees_the_page_without_lines_too(monkeypatch):
    image, draw = _page()
    draw.line((700, 900, 700, 1400), fill=BLACK, width=3)
    seen = []

    def tesseract(exe, prepared, *, language, **_):
        seen.append((language, _dark(prepared)))
        return "word", [ocr.Token("word", 0, 4, (0, 0, 1, 1), 0.9)], 0.9

    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", tesseract)
    ocr.read_image(image, second_language="swe")
    assert seen == [(ocr.DEFAULT_LANGUAGE, 0), ("swe", 0)]


@needs_tesseract
def test_the_number_and_the_date_in_an_invoices_box_are_read():
    image, draw = _page()
    font = ocr_eval.load_font().font_variant(size=26)
    draw.text((100, 100), "Quarry Lane Works\n12 Quarry Lane\nMillbrook", fill=BLACK, font=font, spacing=12)
    for row, (label, value) in enumerate((("Invoice No", "QL20731-1"), ("Invoice Date", "22/01/2026"),
                                          ("Reference", "Mill Hall"))):
        y = 440 + row * 70
        for x0, x1, words in ((1010, 1290, label), (1290, 1590, value)):
            draw.rectangle((x0, y, x1, y + 70), outline=BLACK, width=4)
            draw.text((x0 + 18, y + 18), words, fill=BLACK, font=font)
    data = io.BytesIO()
    image.save(data, format="PNG")
    text = ocr.extract_image(data.getvalue())[0].text
    assert "QL20731-1" in text and "22/01/2026" in text
