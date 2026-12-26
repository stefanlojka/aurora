"""The comparison of scans' hidden text with AURORA's own reading, with made-up documents
(docs/ai-ml.md)."""

import io

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from ml.preprocessing import ocr
from scripts import evaluate_hidden_layers as H

LAYER = "\n".join(["Text of a page that is long enough to be a usable layer"] * 6)  # not only a footer


def _pdf(*modes: tuple[int, ...], size=(612, 792), text=LAYER) -> bytes:
    """A page per entry: an image of `size` and text in each of the render modes (3 is hidden)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), invariant=True)
    for page in modes:
        c.drawImage(ImageReader(Image.new("L", (170, 220), 255)), 0, 0, *size)
        for i, mode in enumerate(page):
            block = c.beginText(40, 700 - 200 * i)
            block.setTextRenderMode(mode)
            block.textLines(text)
            c.drawText(block)
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def reads(monkeypatch):
    calls = []

    def read(image, **kwargs):
        calls.append(image.size)
        return ocr.Reading("our own reading", [ocr.Token("our", 0, 3, (0, 0, 1, 1), 0.9)], 0.9)

    monkeypatch.setattr(ocr, "read_image", read)
    monkeypatch.setattr(ocr, "_looks_turned", lambda *a: False)
    return calls


def test_only_hidden_text_on_a_scan_is_read_again(reads):
    record = H.read_both(("scan.pdf", _pdf((3,), (0,), (0, 3))))
    assert list(record["own"]) == ["0"] and len(reads) == 1  # not visible, not mixed
    assert [p["method"] for p in record["pages"]] == ["text_layer"] * 3
    assert record["own"]["0"]["text"] == "our own reading"
    assert H.read_both(("a.pdf", _pdf((0,)))) is None
    assert H.read_both(("b.pdf", _pdf((3,), size=(200, 200)))) is None  # not a scan
    assert H.read_both(("c.pdf", _pdf((3,), text="too short"))) is None


def test_a_failed_reading_leaves_the_layer(monkeypatch, reads):
    def fail(image, **kwargs):
        raise ocr.OcrError("timed out", retryable=True)

    monkeypatch.setattr(ocr, "read_image", fail)
    record = H.apply(H.read_both(("scan.pdf", _pdf((3,)))), lambda today, own: True)
    assert record["after"] == record["before"]
    assert H.outcomes([record])["failed_readings"] == 1


def _page(text: str, confidence: float | None = None) -> dict:
    return {"text": text, "confidence": confidence}


def test_the_candidates():
    layer = _page("Scrvice agreemcnt between companies")
    assert H.confident(layer, _page("Service", 0.6)) and not H.confident(layer, _page("Service", 0.59))
    assert not H.confident(layer, _page(" ", 0.9)) and not H.confident(layer, _page("Service"))
    assert H.dictionary_share("the Service agreement xqzzy 2026") == pytest.approx(2 / 3)
    assert H.dictionary_share("a 12") == 0.0
    assert H.more_words(layer, _page("Service agreement between companies"))
    assert not H.more_words(_page("Service agreement"), _page("Scrvice agreement"))
    assert H.more_words(_page("Service"), _page("agreement"))  # ours on a tie
    assert not H.more_words(_page("x"), _page(""))


def test_a_rule_replaces_only_pages_it_chooses():
    record = {"doc": "a", "pages": [_page("one"), _page("two"), _page("three")],
              "own": {"0": _page("ONE"), "2": _page("THREE")}, "seconds": 1.0, "own_seconds": 4.0}
    out = H.apply(record, lambda today, own: today["text"] == "one")
    assert [p["text"] for p in out["after"]] == ["ONE", "two", "three"]
    counts = H.outcomes([out])
    assert (counts["pages_with_hidden_layer"], counts["replaced"]) == (2, 1)


def _values(before: int, after: int, n: int = 100, field: str = "a") -> list[dict]:
    return [{"doc": f"{field}{i}", "field": field, "before": i < before, "after": i < after} for i in range(n)]


def test_the_verdict_needs_a_gain_and_no_field_much_worse():
    good = H.difference(_values(50, 75))
    assert (good["n"], good["before"], good["after"], good["gain"]) == (100, 50, 75, 0.25)
    assert good["gain_interval"][0] > 0.1 and H.verdict(good)["passes"]
    assert not H.verdict(H.difference(_values(50, 59)))["passes"]
    mixed = H.verdict(H.difference(_values(10, 90) + _values(20, 18, n=20, field="b")))
    assert mixed["fields_more_than_5_points_worse"] == ["b"] and not mixed["passes"]


def test_values_count_only_on_pages_with_hidden_text():
    from tests.ml.test_ocr_real_scans import _row

    record = {"doc": "a", "own": {"0": {}}, "before": [_page("4711"), _page("")],
              "after": [_page("zorbla kvindel-åhs 4711"), _page("")]}
    values = {v["field"]: (v["before"], v["after"]) for v in H.registration_values([record], {"a": _row("a")})}
    assert values == {"registrant_name": (False, True), "registration_num": (True, True)}
    assert H.registration_values([{**record, "own": {"1": {}}}], {"a": _row("a")}) == []


def test_an_unknown_set_is_refused():
    with pytest.raises(SystemExit):
        H.main(["read", "elsewhere"])
