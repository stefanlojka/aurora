"""The public demo checks a reviewer's values in the browser (ADR 0016). These cases tie that
copy of the rules to the server's: frontend/web-app/tests/demo-rules.spec.ts runs the same ones."""

from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from app.core.errors import ValidationFailed
from app.workflows import validation
from app.workflows.review import normalize_input
from app.workflows.schemas import DOCUMENT_TYPES, SCHEMA_VERSION

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "frontend" / "web-app" / "demo"
CASES = json.loads((DEMO / "rules-cases.json").read_text())
RECORDING = json.loads((DEMO / "recording" / "recording.json").read_text())

_spec = importlib.util.spec_from_file_location("record_demo", ROOT / "scripts" / "record_demo.py")
record_demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(record_demo)


@pytest.mark.parametrize("case", CASES["inputs"], ids=lambda c: f"{c['type']} {c['typed']!r}")
def test_typed_values(case):
    if "refused" in case:
        with pytest.raises(ValidationFailed) as refused:
            normalize_input(case["type"], case["typed"])
        assert refused.value.message == case["refused"]
    else:
        assert normalize_input(case["type"], case["typed"]) == case["value"]


@pytest.mark.parametrize("case", CASES["documents"], ids=lambda c: c["type"])
def test_a_documents_values(case):
    outcomes = validation.validate(case["type"], case["values"], date.fromisoformat(CASES["today"]))
    assert [[o.rule_id, o.field_name, o.passed, o.severity, o.message] for o in outcomes] == case["outcomes"]


def test_the_cases_cover_every_rule_both_ways():
    seen = {(rule, passed) for c in CASES["documents"] for rule, _, passed, _, _ in c["outcomes"]}
    rules = {rule for rule, _ in seen}
    assert {r for r in rules if (r, False) not in seen} == set()
    # A failed date_plausible has no passed twin: a good date passes date_format.
    assert {r for r in rules if (r, True) not in seen} == {"date_plausible"}
    assert len(rules) == 14


def test_the_recording_fits_the_code_and_the_samples():
    """When this fails: `make demo-record`."""
    assert RECORDING["schema_version"] == SCHEMA_VERSION
    assert RECORDING["ruleset_version"] == validation.RULESET_VERSION
    assert RECORDING["document_types"] == {k: [f.__dict__ for f in v] for k, v in DOCUMENT_TYPES.items()}
    documents = [d["detail"]["document"] for d in RECORDING["documents"]]
    assert record_demo.problems(documents, record_demo.samples()) == []
    pictures = {f"{d['detail']['document']['filename']}-{p['page_number']}.png"
                for d in RECORDING["documents"] for p in d["pages"]}
    assert {p.name for p in (DEMO / "recording" / "pages").glob("*.png")} == pictures


def test_only_untouched_samples_are_recorded():
    expected = {"a.pdf": "1", "b.pdf": "2"}
    a = {"filename": "a.pdf", "sha256": "1", "status": "IN_REVIEW"}
    b = {"filename": "b.pdf", "sha256": "2", "status": "IN_REVIEW"}
    assert record_demo.problems([a, b], expected) == []
    assert record_demo.problems([a], expected) == ["b.pdf is missing"]
    assert record_demo.problems([a, b, {**b, "filename": "real.pdf"}], expected) == ["real.pdf is not a sample"]
    assert record_demo.problems([a, b, b], expected) == ["a file name appears twice"]
    assert record_demo.problems([a, {**b, "sha256": "3"}], expected) == ["b.pdf differs from the sample"]
    assert record_demo.problems([a, {**b, "status": "APPROVED"}], expected) == ["b.pdf is APPROVED, not IN_REVIEW"]
