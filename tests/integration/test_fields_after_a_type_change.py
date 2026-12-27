"""A reviewer changes the type, and the fields the worker read for that type are there
(docs/architecture.md). The API and the worker run as their database
roles (conftest.py, helpers.py)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, func, select, update

from app.audit.models import AuditEvent
from app.core.config import get_settings
from app.core.db import get_session_factory
from app.workflows import processing
from app.workflows.models import ExtractedField, TypeReading, ValidationResult
from app.workflows.schemas import DOCUMENT_TYPES
from tests.integration.helpers import process, run_ocr, upload
from workers.inference import tasks as inference_tasks

pytestmark = pytest.mark.integration

OWN = {"id", "created_at", "reviewed_by", "reviewed_at"}  # differ between two rows of the same content


def _results(client, auth, document_id):
    r = client.get(f"/api/v1/documents/{document_id}/results", headers=auth("finance"))
    assert r.status_code == 200, r.text
    return r.json()


def _content(results) -> tuple:
    """What a reviewer sees of a document whose type is known."""
    def rows(name):
        return sorted(({k: v for k, v in x.items() if k not in OWN} for x in results[name]), key=str)

    routing = results["run"]["routing"]
    reasons = [r for r in routing["document_reasons"] if r["code"] != "classification_low_confidence"]
    return rows("fields"), rows("validation"), routing["field_reasons"], reasons


def _retype(client, auth, document_id, document_type):
    r = client.post(f"/api/v1/documents/{document_id}/review/classification", headers=auth("finance"),
                    json={"document_type": document_type})
    assert r.status_code == 200, r.text


def _field(client, auth, document_id, name):
    return next(f for f in _results(client, auth, document_id)["fields"] if f["name"] == name)


def _review(client, auth, document_id, field_id, **body):
    r = client.post(f"/api/v1/documents/{document_id}/review/fields/{field_id}",
                    headers=auth("finance"), json=body)
    assert r.status_code == 200, r.text


def _readings(session, document_id) -> set[str]:
    session.rollback()
    return set(session.scalars(select(TypeReading.document_type).where(
        TypeReading.document_id == uuid.UUID(document_id))))


@pytest.fixture
def uploaded(client, auth, production_model):
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    process(r["run_id"])
    return r["document"]["id"]


class Says:
    """The production model's classifier, but sure of one type, or not."""

    def __init__(self, label: str, confidence: float = 0.99):
        self.label, self.confidence = label, confidence

    def predict(self, text):
        return self.label, self.confidence, {self.label: self.confidence}, 1.0


@pytest.mark.parametrize("name", ["invoice-digital.pdf", "contract-service-agreement.pdf"])
def test_the_fields_are_those_of_a_model_that_chose_the_type(client, auth, production_model, monkeypatch, name):
    r = upload(client, auth("reviewer"), name).json()
    process(r["run_id"])
    document_id = r["document"]["id"]
    predicted = _results(client, auth, document_id)["prediction"]["label"]
    after_change = {}
    for document_type in [*sorted(set(DOCUMENT_TYPES) - {predicted}), predicted]:  # and back again
        _retype(client, auth, document_id, document_type)
        after_change[document_type] = _content(_results(client, auth, document_id))

    real = inference_tasks.MODELS.get
    for document_type, seen in after_change.items():
        def sure(*args, label=document_type):
            model = real(*args)
            return type(model)(**{**vars(model), "classifier": Says(label)})

        monkeypatch.setattr(inference_tasks.MODELS, "get", sure)
        r = client.post(f"/api/v1/documents/{document_id}/reprocess", headers=auth("reviewer"))
        assert r.status_code == 202, r.text
        process(r.json()["id"])
        results = _results(client, auth, document_id)
        assert results["prediction"]["label"] == document_type
        assert seen == _content(results), document_type


@pytest.mark.parametrize(("name", "said", "asks"), [
    ("invoice-digital.pdf", "invoice", False),  # it says invoice, and its total adds up
    ("invoice-digital.pdf", "correspondence", True),  # the evidence never changes the type
    ("contract-service-agreement.pdf", "invoice", True),
])
def test_an_unsure_type_isnt_asked_about_if_the_page_shows_it(client, auth, production_model, monkeypatch, session,
                                                             name, said, asks):
    real = inference_tasks.MODELS.get

    def unsure(*args):
        model = real(*args)
        return type(model)(**{**vars(model), "classifier": Says(said, 0.5)})

    monkeypatch.setattr(inference_tasks.MODELS, "get", unsure)
    r = upload(client, auth("reviewer"), name).json()
    process(r["run_id"])
    document_id = r["document"]["id"]
    results = _results(client, auth, document_id)
    routing = results["run"]["routing"]
    assert results["prediction"]["label"] == said and results["prediction"]["confidence"] == 0.5
    assert ("classification_low_confidence" in [x["code"] for x in routing["document_reasons"]]) is asks
    assert routing["type_settled_by_evidence"] is not asks
    event = session.scalar(select(AuditEvent).where(
        AuditEvent.action == "routing.decided", AuditEvent.resource_id == document_id))
    assert event.details["type_settled_by_evidence"] is not asks
    _retype(client, auth, document_id, "receipt")
    assert _results(client, auth, document_id)["run"]["routing"]["type_settled_by_evidence"] is False


def test_a_decided_field_stays_as_decided_and_the_others_are_replaced(client, auth, uploaded):
    total = _field(client, auth, uploaded, "total_amount")
    _review(client, auth, uploaded, total["id"], action="correct", value="12.50")
    number = _field(client, auth, uploaded, "invoice_number")
    _review(client, auth, uploaded, number["id"], action="confirm")
    _retype(client, auth, uploaded, "receipt")
    results = _results(client, auth, uploaded)
    after = {f["name"]: f for f in results["fields"]}
    assert results["run"]["routing"]["field_reasons"] == {
        name: f["review_reasons"] for name, f in after.items() if f["review_reasons"]}
    assert set(after) == {"vendor_name", "receipt_date", "total_amount", "currency"}
    assert (after["total_amount"]["status"], after["total_amount"]["final_value"]) == ("corrected", "12.50")
    assert after["receipt_date"]["value"] and after["receipt_date"]["status"] == "pending"
    assert after["receipt_date"]["bboxes"] and after["receipt_date"]["page_number"] == 1


def test_fields_and_checks_stand_in_the_types_order(client, auth, uploaded, session):
    """Also if they were written in the same microsecond, and after a change of the type and back."""
    _retype(client, auth, uploaded, "receipt")
    _retype(client, auth, uploaded, "invoice")
    same = func.now()
    for model in (ExtractedField, ValidationResult):
        session.execute(update(model).values(created_at=same))
    session.commit()
    results = _results(client, auth, uploaded)
    names = [f.name for f in DOCUMENT_TYPES["invoice"]]
    assert [f["name"] for f in results["fields"]] == names
    present = [c["field_name"] for c in results["validation"] if c["rule_id"] == "required_field_present"]
    assert present == [f.name for f in DOCUMENT_TYPES["invoice"] if f.required]


def test_a_receipt_says_why_a_person_checks_it_and_the_first_decision_is_kept(client, auth, uploaded):
    before = _results(client, auth, uploaded)["run"]["routing"]
    _retype(client, auth, uploaded, "receipt")
    routing = _results(client, auth, uploaded)["run"]["routing"]
    assert "type_always_reviewed" in [r["code"] for r in routing["document_reasons"]]
    assert routing["review_required"] is True and routing["decision"] == before["decision"]
    _retype(client, auth, uploaded, "invoice")
    routing = _results(client, auth, uploaded)["run"]["routing"]
    assert "type_always_reviewed" not in [r["code"] for r in routing["document_reasons"]]


def test_without_a_reading_the_new_fields_are_empty_as_before(client, auth, uploaded, session):
    session.execute(delete(TypeReading))
    session.commit()
    _retype(client, auth, uploaded, "receipt")
    results = _results(client, auth, uploaded)
    day = next(f for f in results["fields"] if f["name"] == "receipt_date")
    assert day["value"] is None and [r["code"] for r in day["review_reasons"]] == ["reclassified"]
    assert results["validation"] == []


def test_a_type_whose_rules_failed_costs_only_its_reading(client, auth, production_model, session, monkeypatch):
    from app.workflows.processing import results as stored

    real = stored.validation.validate

    def broken(document_type, *args):
        if document_type == "contract":
            raise ValueError("broken rule")
        return real(document_type, *args)

    monkeypatch.setattr(stored.validation, "validate", broken)
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    process(r["run_id"])
    assert _readings(session, r["document"]["id"]) == set(DOCUMENT_TYPES) - {"contract"}


def test_readings_are_kept_until_the_document_is_decided(client, auth, uploaded, session):
    assert _readings(session, uploaded) == set(DOCUMENT_TYPES)
    # A new run replaces them.
    r = client.post(f"/api/v1/documents/{uploaded}/reprocess", headers=auth("reviewer"))
    assert _readings(session, uploaded) == set()
    process(r.json()["id"])
    assert _readings(session, uploaded) == set(DOCUMENT_TYPES)
    r = client.post(f"/api/v1/documents/{uploaded}/review/reject", headers=auth("finance"),
                    json={"reason": "duplicate"})
    assert r.status_code == 200, r.text
    assert _readings(session, uploaded) == set()

    r = client.post(f"/api/v1/documents/{uploaded}/reprocess", headers=auth("reviewer"))
    process(r.json()["id"])
    for f in _results(client, auth, uploaded)["fields"]:
        if f["review_reasons"]:
            _review(client, auth, uploaded, f["id"], action="correct",
                    value=f["value"] or "SE4550000000058398257466")
    r = client.post(f"/api/v1/documents/{uploaded}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 200, r.text
    assert _readings(session, uploaded) == set()


def test_deleting_a_document_deletes_its_readings(client, auth, uploaded, session):
    r = client.post(f"/api/v1/documents/{uploaded}/delete", headers=auth("admin"), json={"reason": "test"})
    assert r.status_code == 200, r.text
    assert session.scalar(select(func.count()).select_from(TypeReading)) == 0


def test_a_repeated_attempt_replaces_the_readings(client, auth, production_model, session):
    """An attempt that lost its lease after storing: the next one starts from nothing."""
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    run_ocr(r["run_id"])
    with get_session_factory()() as s:
        ticket = processing.begin_stage(s, uuid.UUID(r["run_id"]), "inference", get_settings())
        s.add(TypeReading(run_id=ticket.run_id, document_id=ticket.document_id, document_type="receipt",
                          fields=[], checks=[], routing={}))
        s.commit()
    output = inference_tasks.predict(ticket)
    with get_session_factory()() as s:
        assert processing.complete_inference(s, get_settings(), ticket, output)
    session.rollback()
    receipt = session.scalar(select(TypeReading).where(TypeReading.document_type == "receipt"))
    assert {f["name"] for f in receipt.fields} == {"vendor_name", "receipt_date", "total_amount", "currency"}


def test_unused_readings_are_in_no_answer(client, auth, uploaded):
    shown = _results(client, auth, uploaded)
    assert "receipt_date" not in str(shown) and "readings" not in str(shown)
    history = client.get(f"/api/v1/documents/{uploaded}/history", headers=auth("finance"))
    assert history.status_code == 200 and "receipt_date" not in history.text
