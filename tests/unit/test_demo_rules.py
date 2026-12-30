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


def test_every_sample_is_recorded_as_every_other_type():
    for document in RECORDING["documents"]:
        assert set(document["readings"]) == set(DOCUMENT_TYPES) - {document["results"]["prediction"]["label"]}
        for document_type, reading in document["readings"].items():
            assert [f["name"] for f in reading["fields"]] == [f.name for f in DOCUMENT_TYPES[document_type]]
            assert {f["status"] for f in reading["fields"]} == {"pending"}
            # Read by the rules, not left for the visitor to fill in.
            assert "reclassified" not in str(reading)


class FakeApi:
    """Gives each type a value of its own."""

    def __init__(self, forgets: bool = False):
        self.type, self.changes, self.forgets = "invoice", 0, forgets

    def read(self, path, body):
        assert path == "/documents/1/review/classification"
        self.type, self.changes = json.loads(body)["document_type"], self.changes + 1

    def get(self, path):
        assert path == "/documents/1/results"
        value = None if self.forgets and self.changes else self.type
        return {"document": {"id": "1", "filename": "a.pdf"}, "prediction": {"label": "invoice"},
                "fields": [{"id": str(self.changes), "value": value}], "validation": [],
                "run": {"routing": {"review_required": self.changes > 0}}}


def test_a_sample_is_read_as_every_other_type_and_changed_back():
    api = FakeApi()
    readings, answers = record_demo.read_as_other_types(api, api.get("/documents/1/results"),
                                                        ["contract", "invoice", "receipt"], set())
    assert answers == {}
    assert {t: r["fields"][0]["value"] for t, r in readings.items()} == {"contract": "contract",
                                                                         "receipt": "receipt"}
    assert api.type == "invoice"
    api = FakeApi(forgets=True)
    with pytest.raises(SystemExit, match="not the same after changing the type back"):
        record_demo.read_as_other_types(api, api.get("/documents/1/results"), ["contract", "invoice"], set())


def test_only_untouched_samples_are_recorded():
    expected = {"a.pdf": "1", "b.pdf": "2"}
    a = {"filename": "a.pdf", "sha256": "1", "status": "IN_REVIEW", "document_type": None}
    b = {"filename": "b.pdf", "sha256": "2", "status": "IN_REVIEW", "document_type": None}
    assert record_demo.problems([a, b], expected) == []
    assert record_demo.problems([a], expected) == ["b.pdf is missing"]
    assert record_demo.problems([a, b, {**b, "filename": "real.pdf"}], expected) == ["real.pdf is not a sample"]
    assert record_demo.problems([a, b, b], expected) == ["a file name appears twice"]
    assert record_demo.problems([a, {**b, "sha256": "3"}], expected) == ["b.pdf differs from the sample"]
    assert record_demo.problems([a, {**b, "status": "APPROVED"}], expected) == ["b.pdf is APPROVED, not IN_REVIEW"]
    assert record_demo.problems([a, {**b, "document_type": "receipt"}], expected) == [
        "b.pdf has a type set by a person"]


class AskedApi:
    """A document AURORA takes for an invoice. The model names `named`, and gives the value of each type."""

    def __init__(self, named):
        self.type, self.named, self.decided, self.answers = "invoice", named, False, {}

    def read(self, path, body):
        if path.endswith("/suggestions"):
            self.answers.setdefault(self.type, None if self.decided else self.named)
            return
        new = json.loads(body)["document_type"]
        if new == self.type:
            assert self.answers.pop(new) not in (None, new), "refused: it already has this type"
        self.type, self.decided = new, True

    def get(self, path):
        if path.endswith("/suggestions"):
            done = self.type in self.answers
            named = self.answers.get(self.type)
            values = done and named in (None, self.type)
            return {"asked": [self.type], "status": "ready" if done else "none", "document_type": named,
                    "items": [self.type] if values else []}
        return {"fields": [], "validation": [], "run": {"routing": {}}}


@pytest.mark.parametrize(("named", "first", "later"), [
    ("receipt", [], {"invoice": ["invoice"], "receipt": ["receipt"]}),
    ("contract", [], {"invoice": ["invoice"], "receipt": ["receipt"], "contract": ["contract"]}),
    ("invoice", ["invoice"], {"invoice": ["invoice"], "receipt": ["receipt"]}),
])
def test_the_model_is_asked_wherever_a_visitor_can_ask(named, first, later):
    results = {"document": {"id": "1", "filename": "a.pdf"}, "prediction": {"label": "invoice"},
               "fields": [], "validation": [], "run": {"routing": {}}}
    readings, found = record_demo.asked_and_read(AskedApi(named), results, ["contract", "invoice", "receipt"], "receipt")
    assert set(readings) == {"contract", "receipt"}
    assert found["first"]["document_type"] == named and found["first"]["items"] == first
    assert {t: a["items"] for t, a in found["later"].items()} == later


ANSWER = {"asked": ["vendor_name"], "document_type": None, "items": []}


@pytest.mark.parametrize(("first", "later", "expected"), [
    (ANSWER, {}, {"invoice": ANSWER}),                                       # also if the type is changed back
    (ANSWER | {"document_type": "invoice"}, {"receipt": None}, {"invoice": ANSWER | {"document_type": "invoice"}}),
    (ANSWER | {"document_type": "receipt"}, {"receipt": ANSWER, "invoice": ANSWER},
     {"receipt": ANSWER, "invoice": ANSWER}),                                # each is asked again after the decision
    (None, {}, {}),
])
def test_an_answer_counts_later_unless_it_named_another_type(first, later, expected):
    assert record_demo.suggestions(first, "invoice", later) == {"first": first, "later": expected}


def test_without_a_language_model_answers_are_kept_for_the_same_text_only():
    def recorded(name, text, **more):
        return {"detail": {"document": {"filename": name}}, "results": {"prediction": {"label": "invoice"}},
                "pages": [{"text": text}]} | more
    kept = {"first": ANSWER, "later": {}}
    before = {"documents": [recorded("a.pdf", "same", suggestions=kept), recorded("b.pdf", "old", suggestions=kept)]}
    now = [recorded("a.pdf", "same"), recorded("b.pdf", "new")]
    assert record_demo.kept_suggestions(before, now) == 1
    assert [d["suggestions"] for d in now] == [kept, {"first": None, "later": {}}]
    assert record_demo.kept_suggestions({}, now) == 0


def test_only_the_samples_without_an_answer_are_asked_about_and_only_the_same_model():
    def recorded(name, **more):
        return {"detail": {"document": {"filename": name}}, "results": {"prediction": {"label": "invoice"}},
                "pages": [{"text": "same"}]} | more
    model = {"model": "m", "service": "s", "external": True}
    none = {"first": None, "later": {}}
    before = {"language_model": model | {"recorded_on": "2026-12-26"}, "documents": [
        recorded("a.pdf", suggestions={"first": ANSWER, "later": {}}), recorded("b.pdf", suggestions=none)]}
    now = [recorded("a.pdf"), recorded("b.pdf"), recorded("c.pdf")]
    asked = record_demo.keep_and_ask_the_rest(before, now, model)
    assert [d["detail"]["document"]["filename"] for d in asked] == ["b.pdf", "c.pdf"]
    assert now[0]["suggestions"]["first"] == ANSWER
    with pytest.raises(SystemExit, match="needs the model"):
        record_demo.keep_and_ask_the_rest(before, now, model | {"model": "other"})


def test_the_recorded_answers_are_a_real_models_and_stand_on_the_page():
    """The demo names the model, so no simulated answer may be published."""
    model = RECORDING["language_model"]
    assert model["model"].startswith("claude-") and model["service"] == "api.anthropic.com" and model["external"]
    form = next(d for d in RECORDING["documents"]
                if d["detail"]["document"]["filename"] == "medical-form-scan.png")
    items = {i["field"]: i for a in [form["suggestions"]["first"], *form["suggestions"]["later"].values()]
             for i in a["items"]}
    assert items["issue_date"]["doubt"] == "date_order" and items["patient_name"]["doubt"] == "lost_marks"
    for document in RECORDING["documents"]:
        for answer in document["suggestions"]["later"].values():
            assert {i["field"] for i in answer["items"]} <= set(answer["asked"])
            assert all(1 <= i["page"] <= len(document["pages"]) for i in answer["items"])
