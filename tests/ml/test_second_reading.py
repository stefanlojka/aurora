"""The rules of the second-reading experiment (ml/evaluation/second_reading.py), on invented names."""

import pytest

from ml.datasets import forms
from ml.evaluation import second_reading as sr

#          0      1     2       3
CONTROL = [("Name:", (0.10, 0.10, 0.18, 0.12)), ("Wrenna", (0.20, 0.10, 0.28, 0.12)),
           ("Osk", (0.30, 0.10, 0.36, 0.12)), ("Date", (0.50, 0.10, 0.55, 0.12))]


def name(gold="Wrenna Ösk", value="Wrenna Osk", words=("Wrenna", "Osk"), first=1):
    return sr.Name("set/doc", "set:a", 1, first, words, gold, value)


def moved(words, at=CONTROL):
    """The same places with other words."""
    return [(w, b) for w, (_, b) in zip(words, at, strict=True)]


@pytest.mark.parametrize(("gold", "value", "kind"), [
    ("Wrenna Ösk", "wrenna ösk ", "right"),
    ("Wrenna Ösk", "Wrenna Osk", "accent"),
    ("Wrenna Osk", "Wrenna Ösk", "accent"),
    ("Wrenna Ösk", "Wrenma Osk", "other"),
    ("Wrenna Ösk", "Wrenna", "other"),
])
def test_the_kinds_of_names(gold, value, kind):
    assert name(gold, value).kind == kind


def test_the_words_of_a_span_and_their_place():
    text = "Name: Wrenna Osk Date"
    spans = [(0, 5, 0.9), (6, 12, 0.9), (13, 16, 0.9), (17, 21, 0.9)]
    assert sr.words_of(text, spans, 6, 16) == (1, ("Wrenna", "Osk"))
    assert sr.words_of(text, spans, 8, 14) == (1, ("Wrenna", "Osk"))  # cut words count whole
    assert sr.words_of(text, spans, 12, 13) is None
    box, slack = sr.place(name(), CONTROL)
    assert box == (0.20, 0.10, 0.36, 0.12) and slack == pytest.approx(0.005)


def test_a_control_that_read_something_else_is_refused():
    with pytest.raises(ValueError, match="the control read something else"):
        sr.place(name(), moved(["Name:", "Wrenna", "Ösk", "Date"]))


def test_only_words_at_the_place_of_the_name_are_compared():
    box, slack = sr.place(name(), CONTROL)
    below = ("Other", (0.21, 0.13, 0.28, 0.15))
    assert sr.read_at(box, slack, [*moved(["Nome:", "Wrenna", "Osk", "Dale"]), below]) == "Wrenna Osk"
    # A little higher or lower is the same line, and one long word is found by its middle.
    assert sr.read_at(box, slack, [("WrennaOsk", (0.19, 0.103, 0.37, 0.124))]) == "WrennaOsk"


def test_a_name_on_several_lines_does_not_take_the_label_above():
    control = [("FIRST", (0.20, 0.10, 0.28, 0.11)), ("Wrenna", (0.20, 0.13, 0.28, 0.14)),
               ("LAST", (0.20, 0.20, 0.28, 0.21)), ("Osk", (0.20, 0.26, 0.28, 0.27))]
    lines = name(words=("Wrenna", "LAST", "Osk"))
    assert sr.read_at(*sr.place(lines, control), control) == "Wrenna LAST Osk"


@pytest.mark.parametrize(("second", "differs"), [
    ("Wrenna Osk", False), ("WRENNA OSK.", False), ("Wrenna_Osk", False), ("WrennaOsk", False),
    ("Wrenna Ösk", True), ("Wrenna 0sk", True), ("Wrenna", True), ("", True),
])
def test_what_counts_as_a_difference(second, differs):
    assert sr.differs(name(), second) == differs


def test_families_are_dealt_in_alphabetical_order_and_never_split():
    first, second = sr.halves({"x": ["x:c", "x:a", "x:b", "x:a"], "y": ["y:b", "y:a"]})
    assert first == {"x:a", "x:c", "y:a"} and second == {"x:b", "y:b"}
    families = {s.name: [f"{s.name}:{f.family}" for f in s.split_forms("train")]
                for s in forms.FORM_SETS.values()}
    first, second = sr.halves(families)
    assert first and second and not first & second
    assert first | second == {f for names in families.values() for f in names}


def test_the_counts():
    control = {("set/doc", 1): CONTROL}
    second = {("set/doc", 1): moved(["Name:", "Wrenna", "Ösk", "Date"])}
    names = [name(), name(gold="Wrenna Osk"), name(gold="Wrenma Osk"),
             name("Date", "Date", ("Date",), 3)]
    assert sr.tally(names, control, second) == {
        "right": {"names": 2, "warned": 1}, "accent": {"names": 1, "warned": 1},
        "other": {"names": 1, "warned": 1}, "second_reading_has_the_right_name": 1,
        "wrong_caught_share": 1.0, "right_warned_share": 0.5}
    # The same reading again never warns.
    again = sr.tally(names, control, control)
    assert again["wrong_caught_share"] == again["right_warned_share"] == 0.0


def result(caught, warned):
    return {"wrong_caught_share": caught, "right_warned_share": warned}


def test_the_variant_that_catches_most_within_the_limit_is_chosen():
    assert sr.choose({sr.CONTROL: result(1.0, 0.0), "a": result(0.9, 0.0501), "b": result(0.6, 0.05),
                      "c": result(0.6, 0.02), "d": result(0.1, 0.0)}) == "c"
    assert sr.choose({sr.CONTROL: result(0.0, 0.0), "a": result(0.9, 0.2), "b": result(0.0, 0.0)}) is None


@pytest.mark.parametrize(("caught", "warned", "ok"), [
    (0.5, 0.05, True), (0.49, 0.0, False), (1.0, 0.051, False)])
def test_the_criterion(caught, warned, ok):
    assert sr.passes(result(caught, warned)) == ok


def test_nothing_to_judge_by_is_no_pass():
    for shares in ((None, 0.0), (1.0, None)):
        assert not sr.passes(dict(zip(("wrong_caught_share", "right_warned_share"), shares, strict=True)))
