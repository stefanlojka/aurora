"""Human review, approval, export to integrations, and the audit trail."""

from __future__ import annotations

import io
import uuid

import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditEvent
from app.documents.models import Document
from app.workflows.models import ApprovedResult, ReviewDecision
from app.workflows.validation import iban_is_valid
from tests.integration.helpers import process, sample, upload

pytestmark = pytest.mark.integration


@pytest.fixture
def invoice_in_review(client, auth, production_model):
    r = upload(client, auth("finance"), "invoice-invalid-iban.pdf").json()
    process(r["run_id"])
    return r["document"]["id"]


def _results(client, auth, doc_id, who="finance"):
    return client.get(f"/api/v1/documents/{doc_id}/results", headers=auth(who)).json()


def _field(results, name):
    return next(f for f in results["fields"] if f["name"] == name)


def _review(client, auth, doc_id, field_id, who="finance", **body):
    return client.post(f"/api/v1/documents/{doc_id}/review/fields/{field_id}", headers=auth(who), json=body)


def _resolve_flags(client, auth, doc_id, corrections: dict[str, str]):
    for f in _results(client, auth, doc_id)["fields"]:
        if f["status"] != "pending" or not f["review_reasons"]:
            continue
        if f["name"] in corrections:
            r = _review(client, auth, doc_id, f["id"], action="correct", value=corrections[f["name"]])
        elif f["value"]:
            r = _review(client, auth, doc_id, f["id"], action="confirm")
        elif not f["required"]:
            r = _review(client, auth, doc_id, f["id"], action="reject")
        else:
            r = _review(client, auth, doc_id, f["id"], action="correct", value="placeholder")
        assert r.status_code == 200, (f["name"], r.text)


def test_review_queue_lists_flagged_documents(client, auth, invoice_in_review):
    queue = client.get("/api/v1/review/queue", headers=auth("finance")).json()
    assert queue["total"] == 1
    assert [item["document"]["id"] for item in queue["items"]] == [invoice_in_review]
    assert client.get("/api/v1/review/queue", headers=auth("social")).json() == {
        "items": [],
        "total": 0,
    }
    assert client.get("/api/v1/review/queue", headers=auth("reader")).status_code == 403


def _pending(session, doc_id, *, review_required: bool, created_at=None):
    """Make a document's routing and age explicit so queue ordering can be asserted."""
    from sqlalchemy import update

    from app.documents.models import Document
    from app.workflows.models import ProcessingRun

    run_id = session.scalar(select(Document.current_run_id).where(Document.id == doc_id))
    session.execute(
        update(ProcessingRun)
        .where(ProcessingRun.id == run_id)
        .values(routing={"review_required": review_required, "document_reasons": [], "field_reasons": {}})
    )
    if created_at is not None:
        session.execute(update(Document).where(Document.id == doc_id).values(created_at=created_at))
    session.commit()


def test_review_queue_pages_cover_every_pending_document_in_order(
    client, auth, production_model, session
):
    """Past one page nothing is hidden: the total is reported and the pages tile the queue."""
    from datetime import timedelta

    from app.core.db import utcnow

    base = utcnow() - timedelta(days=1)
    ids = []
    for n in range(5):
        r = upload(client, auth("finance"), "invoice-invalid-iban.pdf",
                   data=sample("invoice-invalid-iban.pdf") + f"\n% {n}".encode()).json()
        process(r["run_id"])
        doc_id = r["document"]["id"]
        ids.append(doc_id)
        # documents 1 and 3 are unflagged ("confirm and approve") and must sort last
        _pending(session, uuid.UUID(doc_id), review_required=n not in (1, 3),
                 created_at=base + timedelta(minutes=n))
    expected = [ids[0], ids[2], ids[4], ids[1], ids[3]]

    def page(limit, offset):
        r = client.get(f"/api/v1/review/queue?limit={limit}&offset={offset}", headers=auth("finance"))
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 5
        return [i["document"]["id"] for i in body["items"]]

    assert page(5, 0) == expected
    assert page(2, 0) + page(2, 2) + page(2, 4) == expected
    assert page(2, 6) == []
    assert client.get("/api/v1/review/queue?limit=0", headers=auth("finance")).status_code == 422
    assert client.get("/api/v1/review/queue?limit=201", headers=auth("finance")).status_code == 422
    assert client.get("/api/v1/review/queue?offset=-1", headers=auth("finance")).status_code == 422


def test_approval_is_blocked_until_flags_and_validation_errors_are_resolved(
    client, auth, invoice_in_review
):
    doc_id = invoice_in_review
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 409
    assert "iban" in r.json()["details"]["fields"]

    # Confirming a value that fails validation is possible, but approval stays blocked.
    _resolve_flags(client, auth, doc_id, corrections={})
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 409
    [error] = [e for e in r.json()["details"]["errors"] if e["field"] == "iban"]
    assert "reject this field" in error["message"] and "reject" in r.json()["message"]

    # The way out that the message names: approve without an IBAN.
    iban = _field(_results(client, auth, doc_id), "iban")
    assert _review(client, auth, doc_id, iban["id"], action="reject").status_code == 200
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 200, r.text
    assert r.json()["fields"]["iban"] is None


def test_correct_approve_and_export(client, auth, invoice_in_review, session):
    doc_id = invoice_in_review
    iban = _field(_results(client, auth, doc_id), "iban")
    assert not iban_is_valid(iban["value"])
    corrected = "SE45 5000 0000 0583 9825 7466"
    _resolve_flags(client, auth, doc_id, corrections={"iban": corrected})

    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"),
                    json={"comment": "IBAN corrected from supplier master data"})
    assert r.status_code == 200, r.text
    approved = r.json()
    assert approved["fields"]["iban"] == "SE4550000000058398257466"
    prov = approved["provenance"]
    assert prov["model_version"] and prov["run_id"] and prov["fields"]["iban"]["status"] == "corrected"

    # The integration client receives the approved, corrected result.
    listing = client.get("/api/v1/integration/v1/results", headers=auth("integration")).json()
    assert [item["document_id"] for item in listing["items"]] == [doc_id]
    single = client.get(f"/api/v1/integration/v1/documents/{doc_id}/result", headers=auth("integration"))
    assert single.status_code == 200 and single.json()["fields"]["iban"] == "SE4550000000058398257466"
    assert session.scalar(select(AuditEvent).where(AuditEvent.action == "results.export"))

    # Every human decision is recorded with before/after state.
    decisions = session.scalars(select(ReviewDecision)).all()
    correct = next(d for d in decisions if d.target == "iban")
    assert correct.action == "correct_field"
    assert correct.after == {"value": "SE4550000000058398257466", "status": "corrected"}
    assert any(d.action == "approve" for d in decisions)

    # Approved documents can be reprocessed; the earlier result stays until superseded.
    assert client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"),
                       json={}).status_code == 409


def test_integration_only_sees_its_groups_and_approved_results(client, auth, production_model):
    r = upload(client, auth("reviewer"), "correspondence-letter.pdf", access_group="social-services").json()
    process(r["run_id"])
    single = client.get(f"/api/v1/integration/v1/documents/{r['document']['id']}/result",
                        headers=auth("integration"))
    assert single.status_code == 404  # wrong group, and not approved


def test_reject_requires_reason(client, auth, invoice_in_review):
    url = f"/api/v1/documents/{invoice_in_review}/review/reject"
    assert client.post(url, headers=auth("finance"), json={"reason": ""}).status_code == 422
    r = client.post(url, headers=auth("finance"), json={"reason": "Not addressed to us"})
    assert r.status_code == 200 and r.json()["status"] == "REJECTED"


def test_rejection_withdraws_an_earlier_approval(client, auth, invoice_in_review, session):
    doc_id = invoice_in_review
    _resolve_flags(client, auth, doc_id, corrections={"iban": "SE45 5000 0000 0583 9825 7466"})
    assert client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"),
                       json={}).status_code == 200
    run_id = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("finance")).json()["id"]
    process(run_id)

    def published():
        single = client.get(f"/api/v1/integration/v1/documents/{doc_id}/result", headers=auth("integration"))
        listing = client.get("/api/v1/integration/v1/results", headers=auth("integration")).json()
        return single.status_code, [item["document_id"] for item in listing["items"]]

    # Back in review, the earlier approval is still published, and recognisable as an earlier run's.
    assert published() == (200, [doc_id])
    results = _results(client, auth, doc_id)
    assert results["document"]["status"] == "IN_REVIEW"
    assert results["approved"]["provenance"]["run_id"] != results["run"]["id"] == run_id

    r = client.post(f"/api/v1/documents/{doc_id}/review/reject", headers=auth("finance"),
                    json={"reason": "Not a genuine invoice"})
    assert r.status_code == 200
    assert published() == (404, [])
    assert _results(client, auth, doc_id)["approved"] is None
    withdrawn = session.scalars(select(AuditEvent).where(AuditEvent.action == "results.withdraw")).all()
    assert [e.resource_id for e in withdrawn] == [doc_id]
    assert withdrawn[0].details["approved_result_id"] == str(session.scalar(select(ApprovedResult.id)))


def test_document_list_shows_the_predicted_type(client, auth, invoice_in_review):
    item = client.get("/api/v1/documents", headers=auth("finance")).json()["items"][0]
    assert item["id"] == invoice_in_review
    assert item["document_type"] is None and item["predicted_type"] == "invoice"


def test_reclassification_realigns_fields(client, auth, invoice_in_review):
    r = client.post(f"/api/v1/documents/{invoice_in_review}/review/classification", headers=auth("finance"),
                    json={"document_type": "correspondence", "comment": "Reminder letter"})
    assert r.status_code == 200, r.text
    after = _results(client, auth, invoice_in_review)
    names = {f["name"] for f in after["fields"]}
    assert {"letter_date", "sender"} <= names and "iban" not in names
    # The invoice's checks are gone, the letter's are there.
    assert not any("iban" in (v["field_name"] or "") for v in after["validation"])
    bad = client.post(f"/api/v1/documents/{invoice_in_review}/review/classification",
                      headers=auth("finance"), json={"document_type": "spaceship"})
    assert bad.status_code == 422


def test_an_invoice_can_become_a_receipt(client, auth, invoice_in_review, session):
    r = client.post(f"/api/v1/documents/{invoice_in_review}/review/classification", headers=auth("finance"),
                    json={"document_type": "receipt"})
    assert r.status_code == 200, r.text
    after = _results(client, auth, invoice_in_review)
    assert {f["name"] for f in after["fields"]} == {"vendor_name", "receipt_date", "total_amount", "currency"}
    currency, total = _field(after, "currency"), _field(after, "total_amount")
    assert currency["required"] is False  # an invoice's is required
    assert _review(client, auth, invoice_in_review, currency["id"], action="reject").status_code == 200
    assert _field(after, "receipt_date")["value"] == "2024-12-01"  # read by the receipt's rules
    _resolve_flags(client, auth, invoice_in_review, corrections={})
    r = client.post(f"/api/v1/documents/{invoice_in_review}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 200, r.text
    approved = session.scalar(select(ApprovedResult))
    assert (approved.document_type, approved.schema_version) == ("receipt", "1.1")
    assert approved.fields["currency"] is None and approved.fields["receipt_date"] == "2024-12-01"
    assert str(approved.amount_total) == approved.fields["total_amount"] == total["value"]


def test_optimistic_concurrency_rejects_stale_review_signoff(client, auth, invoice_in_review):
    before = _results(client, auth, invoice_in_review)
    stale_updated = before["document"]["updated_at"]
    _resolve_flags(client, auth, invoice_in_review, corrections={"iban": "SE4550000000058398257466"})
    conflict = client.post(
        f"/api/v1/documents/{invoice_in_review}/review/approve",
        headers=auth("finance"),
        json={"expected_updated_at": stale_updated},
    )
    assert conflict.status_code == 409
    fresh = _results(client, auth, invoice_in_review)
    ok = client.post(
        f"/api/v1/documents/{invoice_in_review}/review/approve",
        headers=auth("finance"),
        json={
            "expected_run_id": fresh["run"]["id"],
            "expected_updated_at": fresh["document"]["updated_at"],
        },
    )
    assert ok.status_code == 200, ok.text


def test_review_audit_events_do_not_contain_values(client, auth, invoice_in_review, session):
    _resolve_flags(client, auth, invoice_in_review, corrections={"iban": "SE4550000000058398257466"})
    events = session.scalars(select(AuditEvent).where(AuditEvent.action.like("review.%"))).all()
    assert events
    for e in events:
        assert "SE4550000000058398257466" not in str(e.details)
    upload_event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.upload"))
    assert upload_event is not None and "filename" not in upload_event.details
    r = client.post(
        f"/api/v1/documents/{invoice_in_review}/review/reject",
        headers=auth("finance"),
        json={"reason": "Contains patient name Jane Doe"},
    )
    assert r.status_code == 200, r.text
    status_events = session.scalars(
        select(AuditEvent).where(AuditEvent.action == "document.status_changed")
    ).all()
    assert all("Jane Doe" not in str(e.details) for e in status_events)
    rejected = [e for e in status_events if e.details.get("to") == "REJECTED"]
    assert len(rejected) == 1 and "reason" not in rejected[0].details


def test_audit_log_is_append_only(client, auth, session, users):
    assert session.scalar(select(AuditEvent))
    for statement in ("UPDATE audit_events SET action = 'tampered'", "DELETE FROM audit_events",
                      "TRUNCATE audit_events"):
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text(statement))
        session.rollback()


def test_document_deletion_removes_content_but_keeps_audit(client, auth, invoice_in_review, session, storage):
    doc_id = invoice_in_review
    key = client.get(f"/api/v1/documents/{doc_id}", headers=auth("admin")).json()["document"]["sha256"]
    reason = "request from Jane Doe"  # typed text can name a person
    r = client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": reason}, headers=auth("admin"))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/v1/documents/{doc_id}", headers=auth("admin")).status_code == 404
    assert not storage.exists(storage.buckets.originals, f"documents/{doc_id}/original/{key}")
    assert session.scalar(select(ApprovedResult)) is None
    deleted = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.deleted",
                                                      AuditEvent.resource_id == str(uuid.UUID(doc_id))))
    assert deleted is not None and deleted.details["by"] == "request"
    # The audit trail can't be changed, so the reason is kept where it can be cleared.
    assert "Jane Doe" not in str(deleted.details)
    session.expire_all()
    assert session.get(Document, uuid.UUID(doc_id)).deletion_reason == reason


def test_deleting_needs_a_reason_in_the_request_body(client, auth, invoice_in_review):
    """In the address, the reason would end up in the web server's logs."""
    path = f"/api/v1/documents/{invoice_in_review}"
    for body in (None, {}, {"reason": "no"}, {"reason": "x" * 501}):
        r = client.post(f"{path}/delete?reason=data+subject+request", json=body, headers=auth("admin"))
        assert r.status_code == 422, r.text
    assert client.delete(f"{path}?reason=data+subject+request", headers=auth("admin")).status_code == 405
    assert client.get(path, headers=auth("admin")).status_code == 200


def test_deleting_a_reviewed_document_keeps_who_decided_but_not_what(client, auth, invoice_in_review, session):
    doc_id = invoice_in_review
    _resolve_flags(client, auth, doc_id, corrections={"iban": "SE45 5000 0000 0583 9825 7466"})
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"),
                    json={"comment": "checked with Someone"})
    assert r.status_code == 200, r.text
    before = {d.id: (d.action, d.target, d.reviewer_label)
              for d in session.scalars(select(ReviewDecision)).all()}
    assert session.scalar(select(func.count()).select_from(ApprovedResult)) == 1
    session.rollback()

    r = client.post(f"/api/v1/documents/{doc_id}/delete", json={"reason": "data subject request"}, headers=auth("admin"))
    assert r.status_code == 200, r.text
    decisions = session.scalars(select(ReviewDecision)).all()
    assert {d.id: (d.action, d.target, d.reviewer_label) for d in decisions} == before
    assert {"correct_field", "approve"} <= {d.action for d in decisions}
    assert all(d.comment is None and d.before in (None, {"redacted": True})
               and d.after in (None, {"redacted": True}) for d in decisions)
    assert session.scalar(select(func.count()).select_from(ApprovedResult)) == 0
    assert client.get("/api/v1/integration/v1/results", headers=auth("integration")).json()["items"] == []


def _order_contract() -> bytes:
    """Two pages; the second prints its period in a form the rules can't read."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, invariant=1)
    for lines in (
        ["SERVICE AGREEMENT", "Contract number: C-20417",
         "This agreement is made between Lakeside County and Rosendal Bygg AB.",
         "Start date: 2026-04-06", "The supplier provides maintenance services to the customer.",
         "Either party may terminate the agreement in writing.", "Governing law: Sweden"],
        ["SCHEDULE", "Expiration date", "weekly service", "on 05/03/26", "Signed by both parties"],
    ):
        for n, line in enumerate(lines):
            pdf.drawString(72, 760 - 22 * n, line)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


@pytest.mark.parametrize("decision", ["correct", "reject"])
def test_a_likely_missed_value_blocks_approval_and_its_label_is_not_published_as_a_source(
    client, auth, production_model, decision
):
    r = upload(client, auth("finance"), "contract.pdf", data=_order_contract()).json()
    process(r["run_id"])
    doc_id = r["document"]["id"]
    results = _results(client, auth, doc_id)
    assert results["prediction"]["label"] == "contract"
    end = _field(results, "end_date")
    assert end["value"] is None and end["confidence"] is None
    assert [reason["code"] for reason in end["review_reasons"]] == ["field_likely_missed"]
    # The label's place, for the reviewer.
    assert end["page_number"] == 2 and len(end["bboxes"]) == 2

    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 409 and "end_date" in r.json()["details"]["fields"]

    _resolve_flags(client, auth, doc_id, {"end_date": "2027-04-05"} if decision == "correct" else {})
    r = client.post(f"/api/v1/documents/{doc_id}/review/approve", headers=auth("finance"), json={})
    assert r.status_code == 200, r.text
    approved = r.json()
    assert approved["fields"]["end_date"] == ("2027-04-05" if decision == "correct" else None)
    sources = approved["provenance"]["fields"]
    assert sources["end_date"]["page"] is None and sources["end_date"]["span"] is None
    assert sources["end_date"]["status"] == ("corrected" if decision == "correct" else "rejected")
    # A value that was read keeps its source.
    assert sources["start_date"]["page"] == 1 and sources["start_date"]["span"]
