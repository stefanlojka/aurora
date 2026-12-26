"""Suggestions from a connected language model (ADR 0018), with the real worker code and its
restricted database role. The model is a fake service."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import ProgrammingError

from app.api.deps import settings_dep
from app.audit.models import AuditEvent
from app.core import db_roles
from app.core.config import get_settings
from app.core.db import utcnow
from app.workflows import retention, suggestions
from app.workflows.models import (
    ApprovedResult,
    ClassificationPrediction,
    DocumentPage,
    ExtractedField,
    ProcessingRun,
    ReviewDecision,
    SuggestionRequest,
)
from tests.integration.helpers import connected_as, process, upload
from tests.unit.test_connected_model import service
from workers.suggestions import tasks

TYPED = {"date": "2026-03-04", "money": "10.00", "currency": "EUR", "iban": "DE89370400440532013000",
         "reference": "REF-1", "text": "Typed by hand"}


@pytest.fixture
def connected(client, database, monkeypatch):
    """connected(url) -> AURORA with this language model, allowed for finance only."""
    with connected_as(database, "aurora_suggestions_test", db_roles.SUGGESTIONS_GRANTS) as factory:
        monkeypatch.setattr(tasks, "new_session", factory)

        def connect(url="http://127.0.0.1:9/v1", **changes):
            configured = get_settings().model_copy(update={
                "llm_url": url, "llm_model": "test-model", "llm_groups": "finance", **changes})
            configured.check_language_model()
            client.app.dependency_overrides[settings_dep] = lambda: configured
            monkeypatch.setattr(tasks, "get_settings", lambda: configured)
        connect.sessions = factory
        yield connect


@pytest.fixture
def document(client, auth, production_model, session):
    """An invoice in review whose number the rules didn't find."""
    r = upload(client, auth("reviewer"), "invoice-digital.pdf").json()
    process(r["run_id"])
    number = session.scalar(select(ExtractedField).where(ExtractedField.name == "invoice_number"))
    found = number.value
    number.value, number.review_reasons = None, [{"code": "field_missing", "message": "not found"}]
    session.commit()
    return r["document"]["id"], found


def path(doc_id: str) -> str:
    return f"/api/v1/documents/{doc_id}/review/suggestions"


def fields(client, auth, doc_id) -> dict:
    r = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer")).json()
    return {f["name"]: f for f in r["fields"]}


def decide(client, auth, doc_id, field, action, value=None):
    return client.post(f"/api/v1/documents/{doc_id}/review/fields/{field['id']}",
                       headers=auth("reviewer"), json={"action": action, "value": value})


def work() -> str | None:
    ticket = tasks.take()
    return tasks.run(ticket) if ticket else None


def test_from_the_question_to_the_approved_value(client, auth, connected, document, session):
    doc_id, number = document
    headers = auth("reviewer")
    with service({"invoice_number": number, "vendor_name": "Somebody else"}) as (url, seen):
        connected(url)
        before = client.get(path(doc_id), headers=headers).json()
        assert (before["available"], before["status"], before["items"]) == (True, "none", [])
        assert "invoice_number" in before["asked"]
        assert tasks.take() is None and not seen  # nothing is sent before somebody asks

        asked = client.post(path(doc_id), headers=headers)
        assert asked.status_code == 202 and asked.json()["status"] == "waiting"
        assert client.post(path(doc_id), headers=headers).json()["status"] == "waiting"
        assert work() == "succeeded" and work() is None
        assert len(seen) == 1

    state = client.get(path(doc_id), headers=headers).json()
    assert state["status"] == "ready" and state["model"] == "test-model" and state["external"] is False
    assert state["items"] == [{"field": "invoice_number", "value": number, "page": 1,
                               "other": None, "doubt": None, "printed": None}]
    # The suggestion isn't the field's value, and approval waits for a decision about it.
    current = fields(client, auth, doc_id)
    assert current["invoice_number"]["value"] is None
    for f in current.values():
        if f["review_reasons"] and f["name"] != "invoice_number" and f["status"] == "pending":
            assert decide(client, auth, doc_id, f, "confirm" if f["value"] else "correct",
                          TYPED[f["data_type"]]).status_code == 200
    assert client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=headers, json={}).status_code == 409

    assert decide(client, auth, doc_id, current["invoice_number"], "correct", number).status_code == 200
    assert client.get(path(doc_id), headers=headers).json()["items"] == []
    approved = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=headers, json={})
    assert approved.status_code == 200, approved.text

    session.expire_all()
    result = session.scalar(select(ApprovedResult))
    assert result.fields["invoice_number"] == number
    assert result.provenance["fields"]["invoice_number"]["suggested_by"] == "test-model"
    assert "suggested_by" not in result.provenance["fields"]["total_amount"]
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "invoice_number"))
    assert decision.after["suggested_by"] == "test-model"
    assert session.scalar(select(func.count()).select_from(SuggestionRequest)) == 0  # decided
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "suggestions.request"))
    assert event.actor_label and event.resource_id == doc_id
    assert event.details["service"] == "127.0.0.1" and event.details["model"] == "test-model"
    assert number not in str(event.details)


def test_an_unflagged_value_waits_for_a_decision_too(client, auth, connected, document, session):
    """A suggestion that contradicts the rules' value blocks approval until a person decides."""
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    session.execute(update(SuggestionRequest).values(
        status="succeeded", answers=[{"field": "total_amount", "value": "1.00", "page": 1}]))
    session.commit()
    for f in fields(client, auth, doc_id).values():
        if f["review_reasons"] and f["status"] == "pending":
            decide(client, auth, doc_id, f, "confirm" if f["value"] else "correct", TYPED[f["data_type"]])
    current = fields(client, auth, doc_id)
    assert current["total_amount"]["status"] == "pending" and not current["total_amount"]["review_reasons"]
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("reviewer"), json={})
    assert r.status_code == 409 and "language model" in r.text
    assert decide(client, auth, doc_id, current["total_amount"], "confirm").status_code == 200
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["items"] == []


def test_a_value_typed_by_hand_isnt_credited_to_the_model(client, auth, connected, document, session):
    doc_id, number = document
    with service({"invoice_number": number}) as (url, _):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        assert work() == "succeeded"
    decide(client, auth, doc_id, fields(client, auth, doc_id)["invoice_number"], "correct", "OTHER-1")
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "invoice_number"))
    assert decision.after == {"value": "OTHER-1", "status": "corrected"}


def answered(session, *answers):
    session.execute(update(SuggestionRequest).values(status="succeeded", answers=list(answers)))
    session.commit()


@pytest.mark.parametrize("chosen", ["2026-04-03", "2026-03-04"])
def test_a_date_of_unclear_order_is_the_reviewers_choice(client, auth, connected, document, session, chosen):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    offer = {"field": "invoice_date", "value": "2026-04-03", "page": 1, "other": "2026-03-04",
             "doubt": "date_order", "printed": "03/04/2026"}
    answered(session, offer)
    # Also if the rules read it in one of the two ways: that is no answer to the question.
    session.execute(update(ExtractedField).where(ExtractedField.name == "invoice_date").values(
        value="2026-04-03", review_reasons=[{"code": "date_order_unknown", "message": "unclear"}]))
    session.commit()
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["items"] == [offer]
    field = fields(client, auth, doc_id)["invoice_date"]
    assert decide(client, auth, doc_id, field, "correct", chosen).status_code == 200
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["items"] == []
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "invoice_date"))
    assert decision.after["value"] == chosen and decision.after["suggested_by"] == "test-model"


def test_a_suggested_amount_above_the_limit_doesnt_stop_the_reviewer(client, auth, connected, document, session):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    answered(session, {"field": "total_amount", "value": "9999999999999.00", "page": 1})
    session.execute(update(ExtractedField).where(ExtractedField.name == "total_amount").values(
        review_reasons=[{"code": "low_confidence", "message": "unsure"}]))
    session.commit()
    field = fields(client, auth, doc_id)["total_amount"]
    taken = decide(client, auth, doc_id, field, "correct", "9999999999999.00")
    assert taken.status_code == 422 and "below" in taken.json()["message"]
    assert decide(client, auth, doc_id, field, "correct", "1154.00").status_code == 200
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["items"] == []
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "total_amount"))
    assert decision.after == {"value": "1154.00", "status": "corrected"}


def test_a_name_that_may_have_lost_a_letter_comes_with_both_spellings(
        client, auth, connected, document, session):
    """From the page's stored words, through the worker's own database role, to the reviewer."""
    doc_id, _ = document
    vendor = fields(client, auth, doc_id)["vendor_name"]["value"]
    page = session.scalar(select(DocumentPage).where(DocumentPage.document_id == uuid.UUID(doc_id)))
    page.text, page.lost_marks = f"{page.text}\nPatient: Ida Oberg", {"oberg": "öberg"}
    session.execute(update(SuggestionRequest).values(status="failed"))
    session.commit()
    with service({"patient_name": "Ida Oberg", "vendor_name": vendor}) as (url, seen):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        session.execute(update(SuggestionRequest).values(
            document_type="medical_certificate", asked=["patient_name"]))
        session.commit()
        assert work() == "succeeded"
        assert "berg" in str(seen[0]["body"]) and "öberg" not in str(seen[0]["body"]).lower()
    session.expire_all()
    assert session.scalar(select(SuggestionRequest.answers)) == [
        {"field": "patient_name", "value": "Ida Oberg", "page": 1, "other": "Ida Öberg",
         "doubt": "lost_marks", "printed": None}]


def test_off_or_not_for_this_group(client, auth, connected, document, session):
    doc_id, _ = document
    headers = auth("reviewer")
    assert client.get(path(doc_id), headers=headers).json()["available"] is False
    assert client.post(path(doc_id), headers=headers).status_code == 409
    connected(llm_groups="social-services")
    assert client.get(path(doc_id), headers=headers).json()["available"] is False
    assert client.post(path(doc_id), headers=headers).status_code == 409
    assert session.scalar(select(func.count()).select_from(SuggestionRequest)) == 0


def test_only_a_reviewer_of_the_group_may_ask(client, auth, connected, document):
    doc_id, _ = document
    connected()
    for call in (client.get, client.post):
        assert call(path(doc_id), headers=auth("reader")).status_code == 403
        assert call(path(doc_id), headers=auth("social")).status_code == 404
        assert call(path(doc_id)).status_code == 401


@pytest.mark.parametrize(("change", "why"), [
    ({"llm_groups": "legal"}, "group"),
    ({"llm_model": "another"}, "another language model"),
    ({"llm_url": "https://llm.example/v1", "llm_external": True}, "another language model"),
])
def test_the_worker_checks_again_before_it_sends(client, auth, connected, document, session, change, why):
    doc_id, _ = document
    with service({}) as (url, seen):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        connected(**{"url": change.get("llm_url", url), **{k: v for k, v in change.items() if k != "llm_url"}})
        assert work() is None and not seen
    assert why in session.scalar(select(SuggestionRequest.error))


def test_a_failure_is_shown_and_can_be_asked_again(client, auth, connected, document):
    doc_id, number = document
    headers = auth("reviewer")
    with service({}, status=500) as (url, _):
        connected(url)
        client.post(path(doc_id), headers=headers)
        assert work() == "failed"
    state = client.get(path(doc_id), headers=headers).json()
    assert state["status"] == "failed" and "status 500" in state["error"]
    with service({"invoice_number": number}) as (url, _):
        connected(url)
        assert client.post(path(doc_id), headers=headers).json()["status"] == "waiting"
        assert work() == "succeeded"
    assert client.get(path(doc_id), headers=headers).json()["items"][0]["value"] == number


def test_a_worker_that_died_gets_one_more_try_and_its_late_answer_doesnt_count(
        client, auth, connected, document, session):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    first = tasks.take()
    assert first.attempt == 1 and tasks.take() is None  # still leased

    def lapse():
        session.execute(update(SuggestionRequest).values(locked_until=utcnow() - timedelta(seconds=1)))
        session.commit()
    lapse()
    second = tasks.take()
    assert second.attempt == 2
    with connected.sessions() as s:
        assert not suggestions.finish(s, first, [], None)
    lapse()
    assert tasks.take() is None
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["status"] == "failed"


def test_an_old_question_isnt_sent(client, auth, connected, document, session):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    session.execute(update(SuggestionRequest).values(created_at=utcnow() - timedelta(hours=1)))
    session.commit()
    assert client.get(path(doc_id), headers=auth("reviewer")).json()["status"] == "failed"
    assert tasks.take() is None


@pytest.mark.parametrize("end", ["reject", "reprocess", "delete"])
def test_the_answers_go_with_the_document(client, auth, connected, document, session, storage, end):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    ticket = tasks.take()
    if end == "reject":
        r = client.post(f"/api/v1/documents/{doc_id}/review/reject", headers=auth("reviewer"),
                        json={"reason": "not needed"})
    elif end == "reprocess":
        r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
    else:
        r = client.post(f"/api/v1/documents/{doc_id}/delete", headers=auth("admin"),
                        json={"reason": "not needed"})
    assert r.status_code < 300, r.text
    assert session.scalar(select(func.count()).select_from(SuggestionRequest)) == 0
    with connected.sessions() as s:
        assert not suggestions.finish(s, ticket, [{"field": "iban", "value": "x", "page": 1}], None)


def test_retention_deletes_them_as_the_maintenance_role(
        client, auth, connected, document, session, storage, maintenance_sessions):
    doc_id, _ = document
    connected()
    client.post(path(doc_id), headers=auth("reviewer"))
    session.execute(text("UPDATE documents SET created_at = now() - interval '400 days' WHERE id = :id"),
                    {"id": uuid.UUID(doc_id)})
    session.commit()
    result = retention.purge_expired(maintenance_sessions, storage, 365)
    assert result.as_dict()["failed"] == 0
    assert session.scalar(select(func.count()).select_from(SuggestionRequest)) == 0


def _type_is_shown(session, shown: bool) -> None:
    for run in session.scalars(select(ProcessingRun)):
        run.routing = {**(run.routing or {}), "type_settled_by_evidence": shown}


@pytest.fixture
def unsure(document, session):
    """The same invoice, but AURORA isn't sure about its type, and the page doesn't show it."""
    session.execute(update(ClassificationPrediction).values(confidence=0.4, threshold=0.9))
    _type_is_shown(session, False)
    session.commit()
    return document


def settle(client, auth, doc_id):
    for f in fields(client, auth, doc_id).values():
        if f["review_reasons"] and f["status"] == "pending":
            r = decide(client, auth, doc_id, f, "confirm" if f["value"] else "correct", TYPED[f["data_type"]])
            assert r.status_code == 200, r.text


def approve(client, auth, doc_id):
    return client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("reviewer"), json={})


def set_type(client, auth, doc_id, kind):
    return client.post(f"/api/v1/documents/{doc_id}/review/classification", headers=auth("reviewer"),
                       json={"document_type": kind})


def test_a_suggested_type_is_taken_over(client, auth, connected, unsure, session):
    doc_id, _ = unsure
    headers = auth("reviewer")
    with service({"document_type": "correspondence"}) as (url, seen):
        connected(url)
        assert client.get(path(doc_id), headers=headers).json()["asked"][0] == "document_type"
        client.post(path(doc_id), headers=headers)
        assert work() == "succeeded"
        assert len(seen) == 1  # another type: the fields of this one aren't asked about
    state = client.get(path(doc_id), headers=headers).json()
    assert (state["document_type"], state["type_open"], state["items"]) == ("correspondence", True, [])
    # Nothing has changed yet, and approval waits.
    assert "invoice_number" in fields(client, auth, doc_id)
    settle(client, auth, doc_id)
    refused = approve(client, auth, doc_id)
    assert refused.status_code == 409 and "document type" in refused.text

    assert set_type(client, auth, doc_id, "correspondence").status_code == 200
    state = client.get(path(doc_id), headers=headers).json()
    # The values of the new type can be asked for now. The type is decided.
    assert state["status"] == "none" and "document_type" not in state["asked"] and "sender" in state["asked"]
    settle(client, auth, doc_id)
    approved = approve(client, auth, doc_id)
    assert approved.status_code == 200, approved.text
    session.expire_all()
    result = session.scalar(select(ApprovedResult))
    assert result.document_type == "correspondence"
    assert result.provenance["type_suggested_by"] == "test-model" and result.provenance["type_corrected"]
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "suggestions.request"))
    assert event.details["type"] is True


def test_the_reviewer_keeps_the_type(client, auth, connected, unsure, session):
    doc_id, _ = unsure
    assert set_type(client, auth, doc_id, "invoice").status_code == 422  # nothing to decide about yet
    with service({"document_type": "contract"}) as (url, _):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        assert work() == "succeeded"
    before = fields(client, auth, doc_id)
    assert set_type(client, auth, doc_id, "invoice").status_code == 200
    assert fields(client, auth, doc_id) == before
    state = client.get(path(doc_id), headers=auth("reviewer")).json()
    assert state["type_open"] is False and state["status"] == "none"  # the values can be asked for now
    assert "invoice_number" in state["asked"] and "document_type" not in state["asked"]
    assert client.post(path(doc_id), headers=auth("reviewer")).json()["status"] == "waiting"
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "document_type"))
    assert (decision.action, decision.after) == ("confirm_type", {"document_type": "invoice"})
    settle(client, auth, doc_id)
    assert approve(client, auth, doc_id).status_code == 200
    session.expire_all()
    assert "type_suggested_by" not in session.scalar(select(ApprovedResult)).provenance


def test_a_type_chosen_by_hand_isnt_credited_to_the_model(client, auth, connected, unsure, session):
    doc_id, _ = unsure
    with service({"document_type": "contract"}) as (url, _):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        assert work() == "succeeded"
    assert set_type(client, auth, doc_id, "correspondence").status_code == 200
    decision = session.scalar(select(ReviewDecision).where(ReviewDecision.target == "document_type"))
    assert decision.after == {"document_type": "correspondence"}


def test_with_the_same_type_the_values_come_too(client, auth, connected, unsure):
    doc_id, number = unsure
    with service({"document_type": "invoice", "invoice_number": number}) as (url, seen):
        connected(url)
        client.post(path(doc_id), headers=auth("reviewer"))
        assert work() == "succeeded"
        assert len(seen) == 2
    state = client.get(path(doc_id), headers=auth("reviewer")).json()
    assert (state["document_type"], state["type_open"]) == ("invoice", False)
    assert [i["field"] for i in state["items"]] == ["invoice_number"]


def test_a_type_the_page_shows_isnt_asked_about(client, auth, connected, unsure, session):
    doc_id, _ = unsure
    _type_is_shown(session, True)
    session.commit()
    connected()
    assert "document_type" not in client.get(path(doc_id), headers=auth("reviewer")).json()["asked"]


def test_a_type_aurora_is_sure_of_isnt_asked_about(client, auth, connected, document, session):
    doc_id, _ = document
    session.execute(update(ClassificationPrediction).values(confidence=0.99, threshold=0.9))
    session.commit()
    connected()
    assert "document_type" not in client.get(path(doc_id), headers=auth("reviewer")).json()["asked"]


@pytest.mark.parametrize("statement", [
    "SELECT filename FROM documents", "SELECT value FROM extracted_fields", "SELECT email FROM users",
    "SELECT id FROM audit_events", "UPDATE documents SET status = 'APPROVED'",
    "UPDATE suggestion_requests SET document_id = gen_random_uuid()", "DELETE FROM suggestion_requests",
    "UPDATE extracted_fields SET value = 'x'"])
def test_the_worker_can_do_nothing_else(connected, statement):
    with connected.sessions() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text(statement))
