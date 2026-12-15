"""The limits of the OCR language comparison (ml/evaluation/language_comparison.py), on invented
documents."""

import copy

import numpy as np
import pytest

from ml.datasets.cuad import ExternalDocument
from ml.evaluation import language_comparison as lc
from ml.extraction.extractor import RuleBasedExtractor


def contract(number, start, gold, excluded=None):
    text = f"Contract number: {number}\nStart date: {start}\nEnd date: 2027-01-31\n"
    return ExternalDocument("d", "s", "contract", [text], gold, excluded=excluded or {})


def test_fields_are_counted_right_or_wrong_without_a_warning():
    docs = [contract("AB-2026-17", "2026-01-15", {"contract_number": "AB-2026-17", "start_date": "2026-01-15"}),
            contract("AB-2026-18", "2026-01-15", {"contract_number": "AB-2026-81"},
                     excluded={"start_date": "no_annotation"}),
            contract("AB-2026-19", "05/06/2026", {"start_date": "2026-05-06"},      # wrong, but with a warning
                     excluded={"contract_number": "conflicting_values"})]
    counts = lc.field_counts(docs, RuleBasedExtractor(), 0.475)
    # The second document's start date isn't annotated, and the end date never is.
    assert counts == {"contract_number": {"annotated": 2, "right": 1, "wrong_unflagged": 1},
                      "start_date": {"annotated": 2, "right": 1, "wrong_unflagged": 1}}


def test_a_document_of_no_known_type_is_wrong_only_if_it_is_accepted():
    class Classifier:
        labels = ["contract", "invoice"]

        def predict_proba(self, texts):
            return np.array([[0.99, 0.01], [0.4, 0.6], [0.02, 0.98], [0.6, 0.4]])

    docs = [ExternalDocument("d", "s", label, ["x"], {}) for label in ("contract", "contract", "order", "order")]
    assert lc.type_counts(docs, Classifier(), 0.971) == {"documents": 2, "right": 1, "accepted_wrong": 1}


def result(**changes):
    """200 documents, with every count at a round number."""
    name = {"annotated": 200, "right": 150, "wrong_unflagged": 20}
    other = {"annotated": 200, "right": 100, "wrong_unflagged": 4}
    kind = {"documents": 200, "right": 180, "accepted_wrong": 1}
    out = {"sets": {"us-medical-forms": {"documents": 200, "type": dict(kind), "fields": {
                        "patient_name": dict(name), "issue_date": dict(other)}},
                    "fatura": {"documents": 200, "type": dict(kind), "fields": {"total_amount": dict(other)}}},
           "pages": {"clean": {"cer": 0.005, "plain_words_found": 0.98, "non_ascii_words_found": 0.1}}}
    for path, value in changes.items():
        *keys, last = path.split("__")
        at = out
        for key in keys:
            at = at[key.replace("_forms", "-forms").replace("us_", "us-")]
        at[last] = value
    return out


NAME, TOTAL = "sets__us_medical_forms__fields__patient_name__", "sets__fatura__fields__total_amount__"


@pytest.mark.parametrize(("path", "allowed", "broken", "limit"), [
    (NAME + "wrong_unflagged", 10, 11, "1. names, wrong_unflagged"),
    (NAME + "right", 150, 149, "1. names, right"),
    (TOTAL + "right", 99, 98, "2. fatura, other fields, right"),
    (TOTAL + "wrong_unflagged", 5, 6, "2. fatura, other fields, wrong"),
    ("sets__fatura__type__right", 178, 177, "3. fatura, type right"),
    ("sets__fatura__type__accepted_wrong", 1, 2, "3. fatura, accepted"),
    ("pages__clean__cer", 0.006, 0.0061, "4. clean, wrong characters"),
    ("pages__clean__plain_words_found", 0.975, 0.9749, "4. clean, words found"),
])
def test_each_limit(path, allowed, broken, limit):
    today = result()
    good = {NAME + "wrong_unflagged": 10}
    assert lc.problems(today, result(**{**good, path: allowed})) == []
    (found,) = lc.problems(today, result(**{**good, path: broken}))
    assert found.startswith(limit)


def test_the_same_reading_does_not_pass():
    assert lc.problems(result(), copy.deepcopy(result())) == ["1. names, wrong_unflagged: 20 -> 20"]
