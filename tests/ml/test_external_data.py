"""External datasets: pinned download, CUAD gold derivation and external evaluation.

All inputs are synthetic: no third-party data is stored in the repository.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import replace

import numpy as np
import pytest

from ml.datasets import cuad
from ml.datasets.sources import SOURCES
from ml.evaluation import external_eval, external_report
from ml.extraction.extractor import RuleBasedExtractor
from scripts import fetch_datasets

# --- gold derivation -------------------------------------------------------------


@pytest.mark.parametrize(("span", "expected"), [
    ("September 7, 1999.", ("1999-09-07", None)),
    ("Sept. 7 1999", ("1999-09-07", None)),
    ("7th day of September, 1999", ("1999-09-07", None)),
    ("this 6th day of April, 1999", ("1999-04-06", None)),
    ("1 August 2011", ("2011-08-01", None)),
    ("2020-03-27", ("2020-03-27", None)),
    ("13/02/2020", ("2020-02-13", None)),
    ("02/13/2020", ("2020-02-13", None)),
    ("05/05/2020", ("2020-05-05", None)),
    ("02/03/2020", (None, "ambiguous_numeric_date")),
    ("February 30, 2020", (None, "invalid_date")),
    ("The term of this Agreement shall be ten (10) years", (None, "not_a_date")),
    ("effective as of January 1, 2020", (None, "not_a_date")),  # a clause, not a bare date
    ("  ", (None, "empty")),
])
def test_gold_dates_only_from_spans_that_are_one_unambiguous_date(span, expected):
    assert cuad.parse_gold_date(span) == expected


def _qas(**answers):
    categories = ["Document Name", "Parties", "Agreement Date", "Effective Date", "Expiration Date"]
    return [
        {"id": f"T__{c}", "question": c, "is_impossible": not answers.get(c),
         "answers": [{"text": t, "answer_start": 0} for t in answers.get(c, [])]}
        for c in categories
    ]


def test_document_gold_is_derived_conservatively_and_exclusions_are_recorded():
    doc = cuad.to_document("T", "text", _qas(**{
        "Parties": ['Alpha AB', 'the "Customer"', "  Beta Ltd. "],
        "Effective Date": ["March 1, 2024", "1 March 2024"],  # same date twice: usable
        "Expiration Date": ["The Agreement expires five years after the Effective Date"],
    }))
    assert doc.label == "contract"
    assert doc.fields == {"start_date": "2024-03-01"}
    assert doc.excluded == {"end_date": "not_a_date"}
    assert doc.parties == ["alpha ab", "beta ltd", "customer"]

    conflicting = cuad.to_document("U", "text", _qas(**{"Effective Date": ["March 1, 2024", "April 1, 2024"]}))
    assert conflicting.excluded == {"start_date": "conflicting_dates", "end_date": "no_annotation",
                                    "parties": "no_annotation"}
    mixed = cuad.to_document("V", "text", _qas(**{"Effective Date": ["March 1, 2024", "upon signature"]}))
    assert mixed.excluded["start_date"] == "not_a_date"


def _archive(tmp_path, titles, test_titles):
    def record(t):
        return {"title": t, "paragraphs": [{"context": f"Contract {t}", "qas": _qas(Parties=[t])}]}
    path = tmp_path / "data.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("CUADv1.json", json.dumps({"version": "test", "data": [record(t) for t in titles]}))
        z.writestr("test.json", json.dumps({"version": "test", "data": [record(t) for t in test_titles]}))
    return path


def test_load_uses_cuads_own_test_split_and_is_deterministic(tmp_path):
    split = cuad.load(_archive(tmp_path, ["A", "B", "C", "D"], ["B", "D"]))
    assert sorted(d.parties[0] for d in split.test) == ["b", "d"]
    assert sorted(d.parties[0] for d in split.train) == ["a", "c"]
    assert [d.doc_id for d in split.test] == sorted(d.doc_id for d in split.test)
    assert split.manifest["test"]["n"] == 2
    assert split.manifest["test"]["excluded"] == {"end_date:no_annotation": 2,
                                                  "start_date:no_annotation": 2}
    again = cuad.load(_archive(tmp_path, ["D", "C", "B", "A"], ["D", "B"]))
    assert again.manifest == split.manifest


def test_load_refuses_a_test_split_that_is_not_part_of_the_data(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        cuad.load(_archive(tmp_path, ["A", "B"], ["B", "Z"]))


# --- pinned download ---------------------------------------------------------------


def _source(payload: bytes):
    return replace(SOURCES["cuad"], sha256=hashlib.sha256(payload).hexdigest())


def _opener(payload: bytes, calls: list):
    def opener(url):
        calls.append(url)
        return io.BytesIO(payload)
    return opener


def test_fetch_keeps_a_download_only_when_its_checksum_matches(tmp_path):
    calls = []
    path = fetch_datasets.fetch(_source(b"archive"), tmp_path, opener=_opener(b"archive", calls))
    assert path.read_bytes() == b"archive"
    assert calls == [SOURCES["cuad"].url]
    # Present and valid: no second download.
    assert fetch_datasets.fetch(_source(b"archive"), tmp_path, opener=_opener(b"x", calls)) == path
    assert len(calls) == 1


def test_fetch_rejects_changed_upstream_data_and_leaves_nothing_behind(tmp_path):
    with pytest.raises(fetch_datasets.ChecksumMismatch):
        fetch_datasets.fetch(_source(b"expected"), tmp_path, opener=_opener(b"changed", []))
    assert list((tmp_path / "cuad").iterdir()) == []


def test_fetch_rejects_a_corrupted_local_copy(tmp_path):
    (tmp_path / "cuad").mkdir()
    (tmp_path / "cuad" / "data.zip").write_bytes(b"corrupted")
    with pytest.raises(fetch_datasets.ChecksumMismatch, match="delete it"):
        fetch_datasets.fetch(_source(b"expected"), tmp_path, opener=_opener(b"expected", []))


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://example.org/data.zip", "ftp://x/y"])
def test_fetch_only_downloads_over_https(tmp_path, url):
    calls = []
    with pytest.raises(ValueError, match="only https"):
        fetch_datasets.fetch(replace(SOURCES["cuad"], url=url), tmp_path, opener=_opener(b"x", calls))
    assert calls == []


def test_every_source_is_pinned_to_an_immutable_url():
    for source in SOURCES.values():
        assert len(source.sha256) == 64
        assert "/main/" not in source.url and "/master/" not in source.url
        assert source.license and source.license_url and source.citation


# --- external evaluation -----------------------------------------------------------


class FakeClassifier:
    labels = ["contract", "correspondence"]

    def __init__(self, contract_probs):
        self.p = contract_probs

    def predict_proba(self, texts):
        return np.array([[p, 1 - p] for p in self.p[: len(texts)]])


def _doc(text, fields=None, parties=()):
    return cuad.ExternalDocument("d", "cuad", "contract", [text], dict(fields or {}),
                                 sorted(parties), {})


def test_classification_counts_auto_acceptance_against_the_threshold():
    docs = [_doc("a"), _doc("b"), _doc("c")]
    out = external_eval.classify(docs, FakeClassifier([0.99, 0.80, 0.30]), threshold=0.95)
    assert out["accuracy"] == pytest.approx(2 / 3, abs=1e-4)
    assert out["predicted"] == {"contract": 2, "correspondence": 1}
    assert (out["auto_accepted"], out["auto_accepted_correct"], out["sent_to_review"]) == (1, 1, 2)
    assert out["auto_accepted_wrong"] == 0


CONTRACT = ('This Agreement is made between Alpha AB (the "Supplier") and Beta Ltd (the '
            '"Customer").\nThe agreement takes effect on {start}.\n')


def test_date_scores_and_day_month_swaps_are_measured():
    docs = [
        _doc(CONTRACT.format(start="1 March 2024"), {"start_date": "2024-03-01"}),
        _doc(CONTRACT.format(start="1 March 2024"), {"start_date": "2024-01-03"}),  # swapped
        _doc(CONTRACT.format(start="1 March 2024")),  # no gold: not scored
    ]
    out = external_eval.extract(docs, RuleBasedExtractor(), threshold=0.5,
                                fields=["start_date"])["fields"]["start_date"]
    assert out["gold"] == 2
    assert out["scores"]["precision"] == 0.5 and out["scores"]["recall"] == 0.5
    assert out["wrong_day_month_swapped"] == 1
    assert out["wrong_unflagged"] == 1
    assert out["predicted_on_docs_without_gold"] == 1


def test_parties_match_any_annotated_party_and_wrong_confident_values_are_counted():
    text = CONTRACT.format(start="1 March 2024")
    docs = [
        _doc(text, parties=["alpha ab", "beta ltd"]),
        _doc(text, parties=["alpha", "gamma oy"]),   # predicted Alpha AB: a near miss
    ]
    fields = external_eval.extract(docs, RuleBasedExtractor(), threshold=0.5, fields=[],
                                   party_fields=external_eval.PARTY_FIELDS)["fields"]
    a, b = fields["party_a"], fields["party_b"]
    assert (a["predicted"], a["matches_an_annotated_party"], a["near_misses"]) == (2, 1, 1)
    assert a["wrong_unflagged"] == 1
    assert (b["matches_an_annotated_party"], b["wrong_unflagged"]) == (1, 1)
    # Above the threshold nothing is flagged; below it the same wrong values would be.
    high = external_eval.extract(docs, RuleBasedExtractor(), threshold=1.01, fields=[],
                                 party_fields=external_eval.PARTY_FIELDS)
    assert high["fields"]["party_a"]["wrong_unflagged"] == 0


def test_warnings_about_likely_missed_values_are_counted_with_and_without_gold():
    end = "Signed in Lund.\nExpiration date\nweekly service\n{}\n"
    docs = [
        _doc(end.format("05/03/26"), {"end_date": "2026-05-03"}),    # missed, warned
        _doc("Signed in Lund.\n", {"end_date": "2026-05-03"}),      # missed, not warned
        _doc(end.format("05/03/26")),                                # no gold, warned
        _doc(end.format("every year")),
        _doc("End date: 2026-05-03\n", {"end_date": "2026-05-03"}),  # found: counts nowhere
    ]
    counts = external_eval.likely_missed(docs, RuleBasedExtractor())
    assert set(counts) == {"end_date", "contract_value"}  # a contract has no due date
    assert counts["end_date"] == {"missed": 2, "missed_with_warning": 1, "no_gold_and_empty": 2,
                                  "no_gold_with_warning": 1}
    lines = external_report._likely_missed(counts, len(docs))
    assert "| `end_date` | 2 | 1 (50.0%) | 2 | 1 (50.0%) | 2 (40.0%) |" in lines
    assert "| `contract_value` | 0 | – | 5 | 0 (0.0%) | 0 (0.0%) |" in lines


def test_report_renders_every_section():
    docs = [_doc(CONTRACT.format(start="1 March 2024"), {"start_date": "2024-03-01"},
                 ["alpha ab", "beta ltd"])]
    results = external_eval.evaluate(docs, FakeClassifier([0.9]), RuleBasedExtractor(),
                                     {"classification": 0.95, "field": 0.5},
                                     ["start_date", "end_date"], external_eval.PARTY_FIELDS)
    report = {
        "source": {k: getattr(SOURCES["cuad"], k) for k in
                   ("title", "homepage", "license", "license_url", "sha256", "citation")},
        "model": {"name": "m", "version": "1", "dataset_version": "synthetic",
                  "extractor_version": "rules-9.9.9"},
        "split": {"description": "test", "n": 1, "excluded": {"end_date:not_a_date": 1}},
        "synthetic_reference": {"class_recall": 1.0, "fields": {"start_date": 0.95}},
        "results": results,
    }
    md = external_report.render(report)
    for heading in ("## Classification", "### Dates", "### Parties", "## What could not be scored",
                    "## Warnings about likely missed values",
                    "## Limits", "CC BY 4.0", "`rules-9.9.9`"):
        assert heading in md
    assert "not scorable" in md  # end_date has no gold here
    assert "false positives" not in md  # missing gold isn't evidence the field is absent
    assert "Results per layout" not in md  # CUAD documents have no layout groups


def test_swapped_days_and_months_count_for_every_date_field():
    text = "MEDICAL CERTIFICATE\nUnfit for work from 1 March 2024 to 5 March 2024\n"
    doc = cuad.ExternalDocument("m-1", "x", "medical_certificate", [text], {"incapacity_from": "2024-01-03"})
    out = external_eval.extract([doc], RuleBasedExtractor(), 0.5, ["incapacity_from"])
    assert out["fields"]["incapacity_from"]["wrong_day_month_swapped"] == 1
