"""Word boxes of a PDF's text layer lie where the rendered page shows the words.

A page can be turned by its /Rotate setting or start away from the corner (/CropBox). Boxes are
relative to the page as it is shown, because the review screen draws them on its image.
"""

import io

import numpy as np
import pypdfium2 as pdfium
import pytest
from PIL import Image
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


def _page_of(width: float, height: float) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height), invariant=True)
    c.setFont("Helvetica", 14)
    c.drawString(60, 60, "A page with enough characters for its text layer to be used")
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.mark.parametrize(("size", "limit"), [((14_400, 14_400), 1_000_000), ((14_400, 100), 40_000_000)])
def test_a_huge_page_is_rendered_smaller(size, limit):
    """At 200 dpi the first would take 40,000 x 40,000 pixels, over 6 GB."""
    (page,) = ocr.extract_pdf(_page_of(*size), max_pixels=limit)
    assert page.width * page.height <= limit * 1.01 and max(page.width, page.height) <= 32_001
    assert page.width / page.height == pytest.approx(size[0] / size[1], rel=0.01)
    assert page.tokens[0].text == "A" and page.tokens[0].bbox[0] == pytest.approx(60 / size[0], abs=0.001)


def test_a_normal_page_is_rendered_at_the_set_resolution():
    (page,) = ocr.extract_pdf(_page_of(612, 792))
    assert (page.width, page.height) == (1700, 2200)


def test_a_word_keeps_its_box_when_its_first_letter_has_none(monkeypatch):
    charbox = pdfium.PdfTextPage.get_charbox

    def without_first(self, index, *args, **kwargs):
        if index == 2:  # "page"
            raise pdfium.PdfiumError("no box")
        return charbox(self, index, *args, **kwargs)

    monkeypatch.setattr(pdfium.PdfTextPage, "get_charbox", without_first)
    (page,) = ocr.extract_pdf(_page_of(612, 792), render_previews=False)
    assert [t.text for t in page.tokens[:3]] == ["A", "page", "with"]


def _without_shapes(text: str) -> bytes:
    """A page with hidden text in a font whose characters have a width but no shape."""
    chars = sorted(set(text))
    low, high = ord(chars[0]), ord(chars[-1])
    names = " ".join(f"{ord(c)} /g{ord(c)}" for c in chars)
    shapes = " ".join(f"/g{ord(c)} 5 0 R" for c in chars)
    widths = " ".join("500" if chr(i) in chars else "0" for i in range(low, high + 1))
    unicode = " ".join(f"<{ord(c):02X}> <{ord(c):04X}>" for c in chars)

    def stream(content: str) -> str:
        return f"<< /Length {len(content)} >> stream\n{content}\nendstream"

    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F 6 0 R >> >> >>",
        stream(f"BT 3 Tr /F 12 Tf 60 700 Td ({text}) Tj ET"),
        stream("500 0 0 0 0 0 d1"),
        "<< /Type /Font /Subtype /Type3 /FontBBox [0 -200 500 800] /FontMatrix [0.001 0 0 0.001 0 0] "
        f"/CharProcs << {shapes} >> /Encoding << /Type /Encoding /Differences [{names}] >> "
        f"/FirstChar {low} /LastChar {high} /Widths [{widths}] /ToUnicode 7 0 R >>",
        stream("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /X def "
               f"1 begincodespacerange <00> <FF> endcodespacerange {len(chars)} beginbfchar {unicode} "
               "endbfchar endcmap end end"),
    ]
    out, starts = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        starts.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n".encode()
    table = "".join(f"{s:010} 00000 n \n" for s in starts)
    return out + (f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
                  f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF").encode()


def test_words_in_a_font_without_shapes_have_a_height():
    """Some scanning software hides its text in such a font (docs/evaluation/hidden-text-warning.md)."""
    data = _without_shapes("Hidden words of a scan, long enough to be a layer")
    textpage = pdfium.PdfDocument(data)[0].get_textpage()
    _, bottom, _, top = textpage.get_charbox(0)
    assert top - bottom < 0.05  # what pdfium says about the shape
    (page,) = ocr.extract_pdf(data, render_previews=False)
    assert page.tokens[0].text == "Hidden" and page.tokens[0].start == 0
    x0, y0, x1, y1 = page.tokens[0].bbox
    assert (x0 * 612, x1 * 612) == pytest.approx((60, 96), abs=0.1)
    assert (y0 * 792, y1 * 792) == pytest.approx((792 - 709.6, 792 - 697.6), abs=0.1)


def test_a_printed_hyphen_keeps_the_box_of_its_shape():
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    c.setFont("Helvetica", 6)
    c.drawString(60, 700, "- _ . a page with enough characters for its text layer to be used")
    c.save()
    (page,) = ocr.extract_pdf(buf.getvalue(), render_previews=False)
    heights = [(t.bbox[3] - t.bbox[1]) * 792 for t in page.tokens[:3]]
    assert all(0.1 < h < 1 for h in heights), heights  # not the 6 points of the font


def _tiff(*sizes: tuple[int, int]) -> bytes:
    buf = io.BytesIO()
    first, *rest = [Image.new("1", size, 1) for size in sizes]
    first.save(buf, format="TIFF", save_all=True, append_images=rest, compression="group4")
    return buf.getvalue()


def test_a_page_of_an_image_that_cannot_be_read_fails_for_good(monkeypatch):
    monkeypatch.setattr(ocr, "read_image", lambda *_args, **_kw: ocr.Reading("text", [], 0.9))
    assert len(ocr.extract_image(_tiff((400, 300), (300, 400)))) == 2
    with pytest.raises(ocr.OcrError, match="page 2 of the image is too large") as info:
        ocr.extract_image(_tiff((400, 300), (2000, 2000)), max_pixels=1_000_000)
    assert info.value.retryable is False
    data = _tiff((400, 300), (2000, 2000))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 500_000)  # an error from twice as many on
    with pytest.raises(ocr.OcrError, match="cannot read page 2") as info:
        ocr.extract_image(data)
    assert info.value.retryable is False
