"""A second OCR reading of a scanned page, and the warning for a person's name it reads
differently (docs/ai-ml.md)."""

import pytest
from PIL import Image

from ml.extraction import readings
from ml.extraction.extractor import OCR_READINGS_DIFFER, RuleBasedExtractor
from ml.preprocessing import ocr

TEXT = "MEDICAL CERTIFICATE\nPatient: Tomas Oberg\nDate of issue: 2026-03-02\n"
PLACES = {"MEDICAL": (0.1, 0.10, 0.3, 0.13), "CERTIFICATE": (0.32, 0.10, 0.6, 0.13),
          "Patient:": (0.1, 0.20, 0.22, 0.23), "Tomas": (0.24, 0.20, 0.33, 0.23),
          "Oberg": (0.35, 0.20, 0.45, 0.23), "Date": (0.1, 0.30, 0.16, 0.33),
          "of": (0.17, 0.30, 0.2, 0.33), "issue:": (0.21, 0.30, 0.3, 0.33),
          "2026-03-02": (0.31, 0.30, 0.48, 0.33)}


def _boxes():
    out, pos = [], 0
    for word in TEXT.split():
        start = TEXT.index(word, pos)
        pos = start + len(word)
        out.append((start, pos, PLACES[word]))
    return out


def _second(**changed):
    return [(changed.get(w, w), box) for w, box in PLACES.items()]


def _patient(second, doc_type="medical_certificate"):
    fields = RuleBasedExtractor().extract(doc_type, [TEXT], [0.9], None, [_boxes()], [second])
    return {f.name: f for f in fields}


def test_a_name_the_second_reading_reads_with_other_letters_is_flagged():
    patient = _patient(_second(Oberg="Öberg"))["patient_name"]
    assert patient.value == "Tomas Oberg"  # the first reading stays the value
    assert patient.review_hints == (OCR_READINGS_DIFFER,)
    assert patient.second_reading == "Tomas Öberg"


@pytest.mark.parametrize("second", [
    _second(),                              # the same
    _second(Tomas="TOMAS", Oberg="Oberg,"),  # case and punctuation don't count
])
def test_the_same_letters_are_no_warning(second):
    patient = _patient(second)["patient_name"]
    assert patient.review_hints == () and patient.second_reading is None


def test_nothing_at_the_names_place_is_a_difference():
    second = [(w, b) for w, b in _second() if w not in ("Tomas", "Oberg")]
    patient = _patient(second)["patient_name"]
    assert patient.review_hints == (OCR_READINGS_DIFFER,) and patient.second_reading == ""


def test_only_names_of_people_are_compared():
    """Dates and other kinds weren't measured, and Swedish data reads digits worse."""
    fields = _patient(_second(**{"2026-03-02": "2026-08-02"}))
    assert fields["issue_date"].review_hints == ()


@pytest.mark.parametrize("second_readings", [None, [None]])
def test_without_a_second_reading_nothing_is_compared(second_readings):
    """Text-layer pages, a failed second reading and results from before it existed."""
    fields = RuleBasedExtractor().extract("medical_certificate", [TEXT], [0.9], None, [_boxes()],
                                          second_readings)
    assert {f.name: f for f in fields}["patient_name"].review_hints == ()


def test_the_comparison_is_the_one_measured():
    assert readings.LINE_SLACK == 0.25
    assert readings.differs("Oberg", "Öberg") and not readings.differs("O'Neil", "ONEIL")
    box, slack = readings.place([(0.1, 0.2, 0.2, 0.24), (0.22, 0.2, 0.3, 0.22)])
    assert box == (0.1, 0.2, 0.3, 0.24) and slack == pytest.approx(0.0075)


# -- the OCR -------------------------------------------------------------------

def _fake_tesseract(calls, *, fail=None, confidences=None):
    def run(exe, prepared, *, language, **kwargs):
        calls.append((language, prepared.size))
        if language == fail:
            raise ocr.OcrError("tesseract timed out after 120s", retryable=True)
        conf = (confidences or {}).get(prepared.width, 0.9)
        word = "Öberg" if language == "swe" else "Oberg"
        return word, [ocr.Token(word, 0, 5, (0.1, 0.2, 0.3, 0.25), conf)], conf
    return run


def test_the_second_reading_reads_the_image_the_kept_reading_read(monkeypatch):
    """Enlarged as the kept reading was, so the places of the words match."""
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract(calls, confidences={595: 0.6, 1190: 0.9}))
    reading = ocr.read_image(Image.new("RGB", (595, 841), "white"), language="eng+swe",
                             second_language="swe")
    assert reading.text == "Oberg" and reading.scale == 2
    assert calls == [("eng+swe", (595, 841)), ("eng+swe", (1190, 1682)), ("swe", (1190, 1682))]
    assert reading.second == ocr.SecondReading("swe", reading.second.tokens)
    assert [t.text for t in reading.second.tokens] == ["Öberg"]


def test_a_turned_page_is_read_again_turned(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract(calls))
    kept = ocr.Reading("Oberg", [], 0.9, turned=90, scale=2)
    ocr._second_reading(Image.new("RGB", (800, 600), "white"), kept, "swe", 120, ocr.DEFAULT_PSM)
    assert calls == [("swe", (1200, 1600))]


def test_a_failed_second_reading_leaves_the_first(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract(calls, fail="swe"))
    pages = ocr.extract_image(_png(), language="eng+swe", second_language="swe")
    assert pages[0].text == "Oberg"
    assert pages[0].to_artifact()["second"] == {"language": "swe",
                                                "error": "tesseract timed out after 120s"}


def test_without_a_second_language_the_page_is_read_once(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract(calls))
    [page] = ocr.extract_image(_png(), language="eng+swe")
    assert [language for language, _ in calls] == ["eng+swe"]
    assert "second" not in page.to_artifact()


def test_the_artifact_keeps_the_second_readings_words_and_places(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract([]))
    [page] = ocr.extract_image(_png(), language="eng+swe", second_language="swe")
    assert page.to_artifact()["second"] == {"language": "swe",
                                            "tokens": [{"t": "Öberg", "b": [0.1, 0.2, 0.3, 0.25]}]}


def _png():
    import io

    out = io.BytesIO()
    Image.new("RGB", (1700, 2200), "white").save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize(("first", "second", "lost"), [
    ("Ida Oberg, Malmo", ["Ida", "Öberg,", "Malmö"], {"malmo": "malmö", "oberg": "öberg"}),
    ("IDA OBERG", ["IDA", "ÖBERG"], {"oberg": "öberg"}),
    ("Ida Oberg", ["Ida", "Öberg", "Oberg"], {}),        # the second reading has both
    ("Ida Oberg", ["Öberg", "Obérg"], {}),               # it isn't sure where the mark is
    ("Ida Öberg", ["Ida", "Oberg"], {}),                 # nothing is lost
    ("Ida Oberg", ["Ida", "Öbergs"], {}),
    ("Ida Oberg", [], {}),
])
def test_the_words_of_a_page_that_lost_their_marks(first, second, lost):
    assert readings.lost_marks(first, second) == lost


@pytest.mark.parametrize(("name", "expected"), [
    ("Ida Oberg", "Ida Öberg"), ("IDA OBERG", "IDA ÖBERG"), ("Ida Oberg-Lind", "Ida Oberg-Lind"), ("Ida", "Ida")])
def test_marks_are_put_back_in_the_names_own_case(name, expected):
    assert readings.restored(name, {"oberg": "öberg"}) == expected
