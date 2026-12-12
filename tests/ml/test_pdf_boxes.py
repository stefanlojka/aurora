"""Word boxes of a PDF's text layer lie where the rendered page shows the words.

A page can be turned by its /Rotate setting or start away from the corner (/CropBox). Boxes are
relative to the page as it is shown, because the review screen draws them on its image.
"""

import io

import numpy as np
import pypdfium2 as pdfium
import pytest
from reportlab.pdfgen import canvas

from ml.preprocessing import ocr

# Word -> where it is drawn, in points from the sheet's lower left corner.
WORDS = {"Contract": (120, 700), "1234567": (300, 700), "Middle": (250, 420), "Bottom": (420, 160)}


def _pdf(rotation: int, crop: tuple[int, int, int, int] | None, words=WORDS) -> bytes:
    """A 612 x 792 page. The last word is long enough to keep the page above the text minimum."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    c.setFont("Helvetica", 14)
    for word, (x, y) in words.items():
        c.drawString(x, y, word)
    c.drawString(120, 300, "a-word-that-fills-the-page-with-enough-characters")
    c.showPage()
    c.save()
    pdf = pdfium.PdfDocument(buf.getvalue())
    page = pdf[0]
    page.set_rotation(rotation)
    if crop:
        page.set_cropbox(*crop)
    out = io.BytesIO()
    pdf.save(out)
    pdf.close()
    return out.getvalue()


def _ink(data: bytes) -> np.ndarray:
    """The rendered page's dark pixels."""
    pdf = pdfium.PdfDocument(data)
    image = pdf[0].render(scale=200 / 72).to_pil().convert("L")
    pdf.close()
    return np.asarray(image) < 128


@pytest.mark.parametrize("crop", [None, (60, 100, 580, 760)])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_boxes_enclose_the_words_as_the_page_shows_them(rotation, crop):
    (page,) = ocr.extract_pdf(_pdf(rotation, crop), render_previews=False)
    assert page.method == "text_layer"
    boxes = {t.text: t.bbox for t in page.tokens}
    for word, position in WORDS.items():
        # A page with only this word (and the filler): its ink outside the filler's box.
        ink = _ink(_pdf(rotation, crop, {word: position}))
        height, width = ink.shape
        assert (width, height) == (page.width, page.height)
        fx0, fy0, fx1, fy1 = boxes["a-word-that-fills-the-page-with-enough-characters"]
        ink = ink.copy()
        ink[int(fy0 * height) - 3:int(fy1 * height) + 4, int(fx0 * width) - 3:int(fx1 * width) + 4] = False
        ys, xs = np.nonzero(ink)
        drawn = (xs.min() / width, ys.min() / height, (xs.max() + 1) / width, (ys.max() + 1) / height)
        assert boxes[word] == pytest.approx(drawn, abs=0.005), word
