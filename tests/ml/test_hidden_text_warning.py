"""The warning for a scan's text that differs from its picture, on made-up values
(docs/evaluation/hidden-text-warning.md)."""

import random
from types import SimpleNamespace

from scripts import evaluate_hidden_text_warning as W


def test_the_candidates():
    assert not W.any_difference("SEK 1 200,50", "sek 1200.50") and W.any_difference("Zorbla", "Zorb1a")
    assert W.digits_or_much("1 200,50", "9 200,50") and W.digits_or_much("2026-01-02", "")
    assert not W.digits_or_much("Zorbla Kvindel", "Zorbia Kvindel")  # a misread letter
    assert W.digits_or_much("Zorbla Kvindel", "Umptex Fyrby")


def _record(own: str | None):
    box = [[0.1, 0.1, 0.2, 0.12], [0.3, 0.1, 0.4, 0.12]]
    page = {"text": "Total 1200", "words": [[0, 5, None], [6, 10, None]], "boxes": box}
    if own is None:
        return {"pages": [page], "own": {"0": {"error": "timed out"}}}
    return {"pages": [page], "own": {"0": {"text": f"Total {own}", "words": [[0, 5, 0.9], [6, 6 + len(own), 0.9]],
                                           "boxes": box}}}


def test_a_value_is_compared_at_its_place():
    value = SimpleNamespace(page_number=1, spans=((6, 10),))
    assert W.both_texts(value, _record("9200")) == ("1200", "9200")
    assert W.both_texts(value, _record(None)) == ("1200", "")  # a failed reading counts as a difference
    assert W.both_texts(value, {**_record("1"), "own": {}}) is None
    assert W.both_texts(SimpleNamespace(page_number=1, spans=()), _record("1")) is None


def test_one_digit_is_changed():
    changed = W.one_digit_changed("A-1200", random.Random(1))
    assert sum(a != b for a, b in zip("A-1200", changed, strict=True)) == 1 and changed.startswith("A-")
    assert W.one_digit_changed("Zorbla", random.Random(1)) is None


def test_development_takes_right_values_and_the_check_takes_all(monkeypatch):
    def value(v, confidence=0.9, hints=()):
        return SimpleNamespace(value=v, confidence=confidence, review_hints=hints, page_number=1,
                               spans=((6, 10),))

    found = {"a": value("1200"), "b": value("1200"), "c": value("1200", 0.1), "d": value(None),
             "e": value("1200", hints=("word_misread",))}
    monkeypatch.setattr(W, "_found", lambda docs, extractor: [found])
    doc = SimpleNamespace(fields={"a": "1200", "b": "7", "c": "1200", "d": "1"})
    names = [[v["field"] for v in W.unflagged([doc], [_record("1200")], None, 0.475, labelled)]
             for labelled in (True, False)]
    assert names == [["a"], ["a", "b"]]


def _values(n: int, misread: int) -> list[dict]:
    return [{"field": "number", "layer": f"44{i:03}", "page": "x" if i < misread else f"44{i:03}"}
            for i in range(n)]


def test_the_criteria():
    good = W.judge(_values(50, 5), W.any_difference)
    assert (good["flagged"], good["replaced_noticed"], good["digit_noticed"]) == (5, 50, 50)
    assert good["passes"]
    assert not W.judge(_values(50, 6), W.any_difference)["passes"]  # too many extra reviews
    assert not W.judge(_values(50, 0), lambda layer, page: False)["passes"]  # notices nothing
    missing = W.judge([*_values(9, 0), {"field": "number", "layer": None, "page": None}], W.any_difference)
    assert (missing["unflagged_values"], missing["not_compared"], missing["values"]) == (10, 1, 9)
