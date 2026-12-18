"""Warnings for letters a scan misread (rules-1.20.0, docs/evaluation/misread-words.md)."""

import gzip
import re

import pytest

from ml.extraction import spelling
from ml.extraction.extractor import (
    DIGIT_MISREAD,
    LIKELY_MISSED,
    NUMBER_CUT_OFF,
    WORD_MISREAD,
    RuleBasedExtractor,
)


def _field(doc_type, name, *pages):
    return next(e for e in RuleBasedExtractor().extract(doc_type, list(pages), [None] * len(pages))
                if e.name == name)


LETTER = """From: {sender}
Date: 2026-03-04
Our reference: {reference}
Subject: {subject}

Dear Sir or Madam,
Your application has been received.

Kind regards,
Anna Berg
"""


def _letter(sender="Lakeside County Administrative Board", reference="REF-2026-12000",
            subject="Decision on your application"):
    return LETTER.format(sender=sender, reference=reference, subject=subject)


def test_the_word_list_is_the_ocrs_dictionary_of_letters_only():
    with gzip.open(spelling.WORD_LIST, "rt", encoding="utf-8") as f:
        words = f.read().split()
    assert len(words) > 200_000 and words == sorted(set(words))
    assert {"administrative", "committee", "kommun", "ansökan"} <= set(words)
    assert all(re.fullmatch(r"[^\W\d_]+", w) and w == w.casefold() for w in words[::997])


@pytest.mark.parametrize("word", [
    "Adrninistrative", "Rcsponse", "Buildíng", "Cornmittee", "Notíce", "invoicc", "renewa1",
    "Adrnínistrative", "rnecting", "yourapplication", "Kvamby", "Graniund",
])
def test_a_word_one_typical_misreading_from_the_dictionary_is_misread(word):
    assert spelling.misread(word)


@pytest.mark.parametrize("word", [
    "Administrative", "Committee", "Anna", "Lindqvist", "Hagström", "Sjöberg", "Västerholm",
    "VerticalNet", "PhaseBio", "CURO", "Cerus", "GmbH", "AB", "Oy", "of", "REF12000", "2026",
])
def test_known_words_names_and_names_written_as_one_are_not_misread(word):
    assert not spelling.misread(word)


def test_two_misread_letters_count_only_in_a_long_word():
    assert spelling.misread("Dccísion") and spelling.misread("Rcview")
    assert not spelling.misread("Rcvíew")


def test_the_first_misread_word_of_a_value_is_named():
    assert spelling.misread_word("Lakeside County Adrninistrative Board") == "Adrninistrative"
    assert spelling.misread_word("Lakeside County Administrative Board") is None


@pytest.mark.parametrize(("name", "kwargs"), [
    ("sender", {"sender": "Lakeside County Adrninistrative Board"}),
    ("subject", {"subject": "Rcsponse to your enquiry"}),
])
def test_a_misread_word_in_a_letter_is_questioned(name, kwargs):
    e = _field("correspondence", name, _letter(**kwargs))
    assert WORD_MISREAD in e.review_hints


def test_a_clean_letter_gets_no_new_warning():
    got = RuleBasedExtractor().extract("correspondence", [_letter()], [None])
    assert all(not e.review_hints for e in got), [(e.name, e.review_hints) for e in got]


@pytest.mark.parametrize(("reference", "warned"), [
    ("REF1200O", True), ("REF-2026-3668l", True), ("REF-2026-366S", True),
    ("REF12000", False), ("REF-2026-36681", False), ("REF-2026-ABC", False), ("REF-12O", False),
    # Between two digits the validation rules warn (number_characters); not repeated here.
    ("REF-2O26-36681", False), ("INV12S45678", False),
])
def test_a_digit_like_letter_at_the_end_of_a_number_is_questioned(reference, warned):
    e = _field("correspondence", "reference_number", _letter(reference=reference))
    assert (DIGIT_MISREAD in e.review_hints) is warned, (e.value, e.review_hints)


@pytest.mark.parametrize(("printed", "warned"), [
    ("SEK 139 0S7,40", True), ("SEK 1l4174.38", True), ("EUR 78,279.S1", True),
    ("SEK 139,057.40", False), ("139,057.40 SEK", False), ("SEK 139 057,40", False),
])
def test_an_amount_with_a_digit_like_letter_behind_it_is_questioned(printed, warned):
    text = f"INVOICE\nInvoice number: INV-2024-1001\nDate: 2024-03-23\nTotal amount due: {printed}\n"
    e = _field("invoice", "total_amount", text)
    assert (NUMBER_CUT_OFF in e.review_hints) is warned, (e.value, e.review_hints)


@pytest.mark.parametrize(("doc_type", "name", "text"), [
    ("invoice", "due_date", "INVOICE\nDate: 2024-03-23\nPayment due: April 22, 2O24\n"),
    ("invoice", "iban", "INVOICE\nTotal: SEK 100.00\nPlease pay to IBAN: 5E80 9528 1899 9798 9354 7190\n"),
    ("invoice", "iban", "INVOICE\nTotal: SEK 100.00\nPlease pay to IBAN: SEB2 3855 0487 1324 9418 3193\n"),
    ("correspondence", "subject", "From: City of Norrby\nDate: 2026-03-04\nSubjcct: Change of address\n"),
    ("correspondence", "subject", "From: City of Norrby\nDate: 2026-03-04\n5ubject: Change of address\n"),
])
def test_a_damaged_label_or_value_of_an_empty_field_is_a_likely_miss(doc_type, name, text):
    e = _field(doc_type, name, text)
    assert (e.value, e.review_hints) == (None, (LIKELY_MISSED,))


def test_subject_to_the_terms_is_no_label():
    text = "From: City of Norrby\nDate: 2026-03-04\n\nThe permit is subject to the terms below.\n"
    assert _field("correspondence", "subject", text).review_hints == ()


def test_the_word_list_comes_from_the_language_data_the_ocr_image_pins():
    """When the OCR image takes new language data, `make word-list` has to run again."""
    dockerfile = (spelling.WORD_LIST.parents[3] / "infrastructure" / "docker" / "worker-ocr.Dockerfile").read_text()
    notice = (spelling.WORD_LIST.parent / "NOTICE").read_text()
    for language in ("eng", "swe"):
        pinned = re.search(rf"tesseract-ocr-{language}=(\S+)", dockerfile)
        assert pinned and f"tesseract-ocr-{language}" in notice and pinned[1] in notice


@pytest.mark.parametrize("reference", ["REF-2O26-36681", "INV12S45678", "INV5S8636856"])
def test_the_validation_rules_warn_where_the_number_hint_leaves_off(reference):
    """digit_misread leaves a letter between two digits to number_characters."""
    from app.workflows.validation import _LETTER_FOR_DIGIT

    assert _LETTER_FOR_DIGIT.search(reference)
