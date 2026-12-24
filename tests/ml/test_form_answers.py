"""What somebody typed into a PDF's form fields (docs/adr/0004-ocr-engine.md): it lies on top of the
page, so without printing it into the page both the text and the picture show an empty form."""

from __future__ import annotations

import io
import re

import pypdfium2 as pdfium
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from ml.extraction.extractor import RuleBasedExtractor
from ml.preprocessing import ocr

ANSWERS = {"Application number:": "APP-2026-00417", "Applicant name:": "Fatima Strand",
           "Service requested:": "Housing allowance", "Application date:": "2026-11-03"}
LAST_LINE = "I declare that the information given above is complete and correct."


def blank(draw) -> bytes:
    buf = io.BytesIO()
    page = canvas.Canvas(buf, pagesize=(595, 842))
    page.drawString(60, 780, "APPLICATION FORM of Riverton Social Services")
    draw(page)
    page.drawString(60, 80, LAST_LINE)
    page.save()
    return buf.getvalue()


def field(page, name: str, value: str, x: float, y: float, width: float = 260) -> None:
    page.acroForm.textfield(name=name, value=value, x=x, y=y, width=width, height=16, fontSize=10,
                            borderWidth=0)


def form(below: bool = False) -> bytes:
    def draw(page) -> None:
        for i, (label, value) in enumerate(ANSWERS.items()):
            y = 700 - 48 * i
            page.drawString(60, y, label)
            field(page, f"f{i}", value, 60 if below else 220, y - (22 if below else 4))
    return blank(draw)


def read(data: bytes) -> ocr.Page:
    [page] = ocr.extract_pdf(data)
    assert all(page.text[t.start:t.end] == t.text for t in page.tokens)
    assert [t.start for t in page.tokens] == sorted(t.start for t in page.tokens)
    return page


@pytest.mark.parametrize("below", [False, True])
def test_answers_stand_beside_their_labels_and_are_extracted(below):
    page = read(form(below))
    for label, value in ANSWERS.items():
        assert f"\n{label} {value}\n" in page.text
    assert page.text.endswith(LAST_LINE)
    found = {e.name: e.value for e in RuleBasedExtractor().extract("application", [page.text])}
    assert found == {"application_number": "APP-2026-00417", "applicant_name": "Fatima Strand",
                     "service_requested": "Housing allowance", "application_date": "2026-11-03"}


def test_the_page_picture_shows_the_answers_where_their_boxes_are():
    page = read(form())
    picture = Image.open(io.BytesIO(page.image_png)).convert("L")
    token = next(t for t in page.tokens if t.text == "Strand")
    x0, y0, x1, y1 = token.bbox
    word = picture.crop((round(x0 * picture.width), round(y0 * picture.height),
                         round(x1 * picture.width), round(y1 * picture.height)))
    assert word.getextrema()[0] < 100


def test_a_line_without_a_label_goes_on_with_the_field_above():
    def draw(page) -> None:
        page.drawString(60, 700, "Address")
        field(page, "a1", "4 Hill Street", 220, 696)
        field(page, "a2", "", 220, 673)
        field(page, "a3", "Riverton", 220, 650)
        page.drawString(60, 631, "Postcode")
        field(page, "p", "83408", 220, 627)
    assert "\nAddress 4 Hill Street\nRiverton\nPostcode 83408\n" in read(blank(draw)).text


def test_two_fields_on_a_line_keep_their_own_labels():
    def draw(page) -> None:
        page.drawString(60, 700, "First name")
        field(page, "b", "Fatima", 130, 696, 100)
        page.drawString(250, 700, "Last name")
        field(page, "a", "Strand", 320, 696, 100)
    assert "\nFirst name Fatima\nLast name Strand\n" in read(blank(draw)).text


def test_an_answer_without_any_label_comes_last():
    text = read(blank(lambda page: field(page, "x", "Unlabelled", 300, 400))).text
    assert text.endswith(f"{LAST_LINE}\nUnlabelled")


def test_a_field_the_reader_does_not_see_stays_out():
    hidden = re.sub(rb"/F 4\b", b"/F 2", form())
    assert "Strand" not in read(hidden).text


def test_a_tick_is_only_in_the_picture():
    def draw(page) -> None:
        page.drawString(60, 700, "I agree")
        page.acroForm.checkbox(name="c", checked=True, x=220, y=696, size=16)
    page = read(blank(draw))
    assert page.text == f"APPLICATION FORM of Riverton Social Services\nI agree\n{LAST_LINE}"


def test_an_empty_form_reads_like_the_page_without_it():
    def draw(page) -> None:
        page.drawString(60, 700, "Name")
    def with_field(page) -> None:
        draw(page)
        field(page, "n", "", 220, 696)
    plain, empty = read(blank(draw)), read(blank(with_field))
    assert (plain.text, plain.tokens) == (empty.text, empty.tokens)


def test_too_many_fields_to_place_leave_the_answers_at_the_end(monkeypatch):
    monkeypatch.setattr(ocr, "MAX_PLACING_WORK", 1)
    text = read(form()).text
    assert text.index(LAST_LINE) < text.index("Fatima Strand")


def test_a_form_that_cannot_be_printed_is_read_without_its_answers(monkeypatch, caplog):
    def fail(self, flag=0):
        raise pdfium.PdfiumError("broken")
    monkeypatch.setattr(pdfium.PdfPage, "flatten", fail)
    text = read(form()).text
    assert "Applicant name:" in text and "Strand" not in text
    assert "the form's answers are not read" in caplog.text
