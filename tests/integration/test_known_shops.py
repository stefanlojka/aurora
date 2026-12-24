"""A reviewer says that a document is a receipt, and a shop the scan misread gets its name from the
receipts approved before (docs/architecture/receipt-shop-names.md). The API runs as its database role."""

from __future__ import annotations

import io
import uuid

import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import select, update

from app.workflows.models import ApprovedResult, TypeReading
from tests.integration.helpers import process, upload
from tests.integration.test_result_changes import decide

pytestmark = pytest.mark.integration

KIOSK = "Hittepa Kiosken"
MISREAD = "Hittepa Kiosxen"
CODE = "shop_from_earlier_receipt"


@pytest.fixture
def receive(client, auth, production_model):
    """Upload and process a receipt; returns the document's id. No model says "receipt" by itself."""
    def make(shop=MISREAD, group="finance", address=True) -> str:
        pdf = io.BytesIO()
        page = canvas.Canvas(pdf)
        for i, line in enumerate((
                shop, "Exempelgatan 1, 123 45 Exempelstad" if address else "Bakat varje dag",
                "RECEIPT", "Date: 2026-11-14", "Cinnamon bun 64.00", "Filter coffee 90.00",
                "Total SEK 154.00", "Paid by card 154.00")):
            page.drawString(60, 780 - 22 * i, line)
        page.save()
        r = upload(client, auth("reviewer"), "receipt.pdf", group, pdf.getvalue())
        assert r.status_code == 202, r.text
        process(r.json()["run_id"])
        return r.json()["document"]["id"]
    return make


@pytest.fixture
def results(client, auth):
    def look(doc_id: str) -> dict:
        r = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer"))
        assert r.status_code == 200, r.text
        return r.json()
    return look


@pytest.fixture
def retype(client, auth):
    def make(doc_id: str, document_type="receipt") -> str:
        r = client.post(f"/api/v1/documents/{doc_id}/review/classification", headers=auth("reviewer"),
                        json={"document_type": document_type})
        assert r.status_code == 200, r.text
        return doc_id
    return make


@pytest.fixture
def correct(client, auth, results):
    def make(doc_id: str, name: str, value: str) -> None:
        field = next(f for f in results(doc_id)["fields"] if f["name"] == name)
        r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{field['id']}", headers=auth("reviewer"),
                        json={"action": "correct", "value": value})
        assert r.status_code == 200, r.text
    return make


@pytest.fixture
def approved(client, auth, receive, retype, correct):
    """A receipt approved with this shop."""
    def make(name=KIOSK, **more) -> str:
        doc_id = retype(receive(name, **more))
        for field, value in {"vendor_name": name, "receipt_date": "2026-11-14", "total_amount": "154.00",
                             "currency": "SEK"}.items():
            correct(doc_id, field, value)
        decide(client, auth, doc_id, "approve", "reviewer")
        return doc_id
    return make


@pytest.fixture
def shop(receive, retype, results):
    """The shop of a new receipt after the type change, and why it is asked about."""
    def look(*args, **more) -> tuple[str | None, list[str]]:
        found = results(retype(receive(*args, **more)))
        field = next(f for f in found["fields"] if f["name"] == "vendor_name")
        reasons = field["review_reasons"]
        assert found["run"]["routing"]["field_reasons"].get("vendor_name", []) == reasons
        return field["value"], [r["code"] for r in reasons]
    return look


def test_a_misread_shop_gets_the_approved_name_and_a_warning(receive, retype, results, approved, shop):
    assert shop() == (MISREAD, ["extraction_uncertain"])
    approved()
    doc_id = retype(receive())
    field = next(f for f in results(doc_id)["fields"] if f["name"] == "vendor_name")
    assert (field["value"], field["raw_value"], field["status"]) == (KIOSK, MISREAD, "pending")
    assert field["confidence"] is None and field["page_number"] == 1 and field["bboxes"]
    assert [r["code"] for r in field["review_reasons"]] == [CODE]
    assert f'this page reads "{MISREAD}"' in field["review_reasons"][0]["message"]


def test_a_shop_the_rules_did_not_find_is_filled_in(receive, retype, results, approved):
    approved()
    found = results(retype(receive(address=False)))
    field = next(f for f in found["fields"] if f["name"] == "vendor_name")
    assert (field["value"], field["bboxes"], [r["code"] for r in field["review_reasons"]]) == (KIOSK, [], [CODE])
    check = next(c for c in found["validation"] if c["field_name"] == "vendor_name")
    assert check["passed"]


def test_the_stored_reading_stays_as_the_worker_read_it(receive, retype, results, approved, session):
    approved()
    doc_id = retype(receive())
    reading = session.scalar(select(TypeReading).where(
        TypeReading.document_id == uuid.UUID(doc_id), TypeReading.document_type == "receipt"))
    assert next(f for f in reading.fields if f["name"] == "vendor_name")["value"] == MISREAD
    retype(retype(doc_id, "invoice"))
    assert next(f for f in results(doc_id)["fields"] if f["name"] == "vendor_name")["value"] == KIOSK


def test_other_types_are_not_compared(receive, retype, results, approved):
    approved()
    assert CODE not in str(results(retype(receive(), "contract")))


def test_a_decided_shop_stays(receive, retype, results, approved, correct):
    approved()
    doc_id = receive()
    if results(doc_id)["prediction"]["label"] != "invoice":
        retype(doc_id, "invoice")
    correct(doc_id, "vendor_name", "Helt Annan Butik")
    field = next(f for f in results(retype(doc_id))["fields"] if f["name"] == "vendor_name")
    assert (field["final_value"], field["status"]) == ("Helt Annan Butik", "corrected")
    assert CODE not in str(field)


@pytest.mark.parametrize("lost", ["group", "automatic", "withdrawn", "deleted", "type"])
def test_a_name_that_does_not_count(client, auth, approved, shop, session, lost):
    doc_id = approved(group="social-services" if lost == "group" else "finance")
    of_document = ApprovedResult.document_id == uuid.UUID(doc_id)
    if lost == "automatic":
        session.execute(update(ApprovedResult).where(of_document).values(approval_mode="auto"))
    elif lost == "type":
        session.execute(update(ApprovedResult).where(of_document).values(document_type="invoice"))
    elif lost == "withdrawn":
        r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
        process(r.json()["id"])
        decide(client, auth, doc_id, "reject", "reviewer", reason="not ours")
    elif lost == "deleted":
        r = client.post(f"/api/v1/documents/{doc_id}/delete", headers=auth("admin"), json={"reason": "test"})
        assert r.status_code == 200, r.text
    session.commit()
    assert shop() == (MISREAD, ["extraction_uncertain"])


def test_a_receipt_does_not_name_itself(client, auth, approved, retype, results, session):
    doc_id = approved(MISREAD)
    session.execute(update(ApprovedResult).values(fields={"vendor_name": KIOSK}))
    session.commit()
    r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
    process(r.json()["id"])
    field = next(f for f in results(retype(doc_id))["fields"] if f["name"] == "vendor_name")
    assert field["value"] == MISREAD
