"""A vendor without a label on the invoice isn't flagged once people have approved two earlier
invoices with the same name and the same account, or when the name stands at the top of the page
and isn't known with another account. A known supplier's new account is flagged (docs/ai-ml.md).

The inference stage runs here as the worker's restricted role, which can't read those approvals.
"""

from __future__ import annotations

import io
import itertools
import uuid
from datetime import timedelta

import pytest
from reportlab.pdfgen import canvas
from sqlalchemy import select, text, update
from sqlalchemy.exc import ProgrammingError

from app.audit.models import AuditEvent
from app.core import db_roles
from app.core.config import Settings, get_settings
from app.core.db import get_engine, get_session_factory, utcnow
from app.core.storage import get_storage
from app.documents.models import Document
from app.workflows import processing, retention
from app.workflows.models import ApprovedResult
from scripts.evaluate_regular_suppliers import Memory
from tests.integration.helpers import connected_as, run_ocr, upload
from tests.integration.test_result_changes import decide, decide_fields
from workers.inference import engine
from workers.inference import tasks as inference_tasks

pytestmark = pytest.mark.integration

IBAN = "SE4550000000058398257466"
OTHER_IBAN = "GB82WEST12345698765432"
INVALID_IBAN = "SE4650000000058398257466"
ACCOUNT, OTHER_ACCOUNT = "10-20-30 12345678", "10-20-30 12345679"
CALL = "SELECT aurora_supplier_approvals(gen_random_uuid(), 'a', 'b', 'c')"
CALL_ACCOUNT = "SELECT aurora_supplier_account_is_new(gen_random_uuid(), 'a', 'b', 'c')"


@pytest.fixture
def worker(database, monkeypatch):
    grants = {name: g for name, _, g in db_roles.service_roles(
        Settings(_env_file=None, profile="test"))}["aurora_inference"]
    with connected_as(database, "aurora_inference_test", grants) as factory:
        monkeypatch.setattr(inference_tasks, "new_session", factory)
        yield factory


@pytest.fixture
def receive(client, auth, production_model, worker):
    """Upload and process an invoice; returns the document's id. Its vendor stands below the dates, or
    at the top."""
    numbers = itertools.count(1001)

    def make(vendor="Nordvik Bygg AB", iban=IBAN, group="finance", labelled=False, top=False,
             signs=False, account=None) -> str:
        pdf = io.BytesIO()
        page = canvas.Canvas(pdf)
        name = f"Vendor: {vendor}" if labelled else vendor
        for i, line in enumerate((
                "INVOICE", *([name] if top else []), f"Invoice number: INV-{next(numbers)}",
                "Invoice date: 2026-12-01", "Due date: 2026-12-31", *([] if top else [name]),
                "Bill to: Lakeside County",
                "Description Quantity Price", "Subtotal: 800.00 EUR", "Total amount due: 870.74 EUR",
                f"IBAN: {iban}" if iban else "Payment by card",
                *([f"Sort code: {account[:8]} Account number: {account[9:]}"] if account else []),
                *([f"Payable to {vendor}", "office@nordvikbygg.co.uk"] if signs else []))):
            page.drawString(60, 780 - 22 * i, line)
        page.save()
        r = upload(client, auth("reviewer"), "invoice.pdf", group, pdf.getvalue())
        assert r.status_code == 202, r.text
        run_ocr(r.json()["run_id"])
        infer(worker, r.json()["run_id"])
        return r.json()["document"]["id"]
    return make


def infer(worker, run_id: str) -> None:
    with worker() as s:
        ticket = processing.begin_stage(s, uuid.UUID(run_id), "inference", get_settings())
    output = inference_tasks.predict(ticket)
    with worker() as s:
        assert processing.complete_inference(s, get_settings(), ticket, output)


@pytest.fixture
def reprocess(client, auth, worker):
    def make(doc_id: str) -> None:
        r = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=auth("admin"))
        assert r.status_code == 202, r.text
        run_ocr(r.json()["id"])
        infer(worker, r.json()["id"])
    return make


@pytest.fixture
def approve(client, auth):
    def make(doc_id: str) -> str:
        decide_fields(client, auth, doc_id, "reviewer")
        decide(client, auth, doc_id, "approve", "reviewer")
        return doc_id
    return make


@pytest.fixture
def vendor(client, auth):
    """(asks about the vendor, the approvals because of which it doesn't)"""
    def look(doc_id: str) -> tuple[bool, int]:
        r = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer")).json()
        field = next(f for f in r["fields"] if f["name"] == "vendor_name")
        assert field["value"]
        asks = any("isn't the customer" in reason["message"] for reason in field["review_reasons"])
        return asks, r["run"]["routing"]["known_supplier_invoices"]
    return look


def test_the_third_invoice_of_a_supplier_raises_no_question(receive, approve, vendor, session):
    first = receive()
    assert vendor(first) == (True, 0)
    approve(first)
    second = receive()
    assert vendor(second) == (True, 0)  # one person may have overlooked it once
    assert vendor(receive()) == (True, 0)  # the second isn't approved yet
    approve(second)
    third = receive(vendor="NORDVIK  Bygg AB")
    assert vendor(third) == (False, 2)
    event = session.scalar(select(AuditEvent).where(
        AuditEvent.action == "routing.decided", AuditEvent.resource_id == third))
    assert event.details["known_supplier_invoices"] == 2
    assert "Nordvik" not in str(event.details) and IBAN not in str(event.details)


@pytest.mark.parametrize("changed", [
    {"iban": OTHER_IBAN},  # how invoice fraud looks
    {"iban": INVALID_IBAN},
    {"iban": None},
    {"vendor": "Nordvik Media AB"},
    {"group": "social-services"},  # says nothing about another department's suppliers
])
def test_anything_else_is_still_asked_about(receive, approve, vendor, changed):
    approve(receive())
    approve(receive())
    assert vendor(receive()) == (False, 2)
    assert vendor(receive(**changed)) == (True, 0)


def test_a_labelled_vendor_counts_but_is_not_explained(receive, approve, vendor):
    approve(receive(labelled=True))
    approve(receive(labelled=True))
    assert vendor(receive(labelled=True)) == (False, 0)  # no question to settle
    assert vendor(receive()) == (False, 2)


def test_the_approved_name_counts_not_the_one_that_was_read(client, auth, receive, approve, vendor):
    for _ in range(2):
        doc_id = receive(vendor="Nordvik Byg AB")
        fields = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer")).json()["fields"]
        field = next(f for f in fields if f["name"] == "vendor_name")
        r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{field['id']}", headers=auth("reviewer"),
                        json={"action": "correct", "value": "Nordvik Bygg AB"})
        assert r.status_code == 200, r.text
        approve(doc_id)
    assert vendor(receive(vendor="Nordvik Byg AB")) == (True, 0)
    assert vendor(receive()) == (False, 2)


@pytest.mark.parametrize("lost", ["automatic", "rejected", "deleted", "expired", "reclassified"])
def test_an_approval_that_no_longer_counts(client, auth, receive, reprocess, approve, vendor, session, lost):
    approve(receive())
    doc_id = approve(receive())
    assert vendor(receive()) == (False, 2)
    of_document = ApprovedResult.document_id == uuid.UUID(doc_id)
    if lost == "automatic":
        session.execute(update(ApprovedResult).where(of_document).values(approval_mode="auto"))
        session.commit()
    elif lost == "reclassified":
        session.execute(update(ApprovedResult).where(of_document).values(document_type="contract"))
        session.commit()
    elif lost == "rejected":
        reprocess(doc_id)  # an approved document can be rejected only after that
        decide(client, auth, doc_id, "reject", "reviewer", reason="not our invoice")
    elif lost == "deleted":
        r = client.post(f"/api/v1/documents/{doc_id}/delete", headers=auth("admin"), json={"reason": "test"})
        assert r.status_code < 300, r.text
    else:
        session.execute(update(Document).where(Document.id == uuid.UUID(doc_id)).values(
            created_at=utcnow() - timedelta(days=400)))
        session.commit()
        assert retention.purge_expired(get_session_factory(), get_storage(), 365).deleted == 1
    assert vendor(receive()) == (True, 0)


def settled_by(what: str, session, doc_id: str) -> bool:
    event = session.scalar(select(AuditEvent).where(
        AuditEvent.action == "routing.decided", AuditEvent.resource_id == doc_id))
    return event.details[f"vendor_settled_by_{what}"]


@pytest.fixture
def new_account(client, auth):
    """The fields that ask about an account nobody approved for this supplier."""
    def look(doc_id: str) -> set[str]:
        r = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer")).json()
        return {f["name"] for f in r["fields"]
                if any(reason["code"] == "supplier_account_new" for reason in f["review_reasons"])}
    return look


def test_a_british_account_makes_a_supplier_known(receive, approve, vendor, new_account, session):
    for _ in range(2):
        doc_id = receive(iban=None, account=ACCOUNT)
        assert vendor(doc_id) == (True, 0)
        approve(doc_id)
    third = receive(iban=None, account=ACCOUNT)
    assert vendor(third) == (False, 2) and new_account(third) == set()
    event = session.scalar(select(AuditEvent).where(
        AuditEvent.action == "routing.decided", AuditEvent.resource_id == third))
    assert "12345678" not in str(event.details)
    changed = receive(iban=None, account=OTHER_ACCOUNT)
    assert vendor(changed) == (True, 0) and new_account(changed) == {"account_number"}
    nothing = receive(iban=None)
    assert vendor(nothing) == (True, 0) and new_account(nothing) == set()


@pytest.mark.parametrize("labelled, top", [(True, False), (False, True)])
def test_a_changed_account_is_questioned_whoever_names_the_vendor(
        receive, approve, new_account, labelled, top):
    first = receive(iban=None, account=ACCOUNT, labelled=labelled, top=top)
    assert new_account(first) == set()  # nobody knows this supplier yet
    approve(first)
    assert new_account(receive(iban=None, account=ACCOUNT, labelled=labelled, top=top)) == set()
    assert new_account(receive(iban=None, account=OTHER_ACCOUNT, labelled=labelled, top=top,
                               vendor="NORDVIK  Bygg AB")) == {"account_number"}
    assert new_account(receive(iban=OTHER_IBAN, labelled=labelled, top=top)) == {"iban"}
    assert new_account(receive(iban=None, account=OTHER_ACCOUNT, labelled=labelled, top=top,
                               vendor="Nordvik Media AB")) == set()


@pytest.mark.parametrize("approved, now, same", [
    ((IBAN, ACCOUNT), (IBAN, ACCOUNT), True),
    ((IBAN, None), (IBAN, ACCOUNT), True),  # approved before AURORA read sort codes
    ((IBAN, ACCOUNT), (IBAN, None), True),
    ((IBAN, ACCOUNT), (None, ACCOUNT), True),
    ((None, ACCOUNT), (IBAN, ACCOUNT), False),  # nobody approved this IBAN
    ((IBAN, ACCOUNT), (IBAN, OTHER_ACCOUNT), False),
    ((IBAN, ACCOUNT), (OTHER_IBAN, ACCOUNT), False),
    ((IBAN, None), (None, ACCOUNT), False),
    ((None, None), (None, ACCOUNT), False),
])
def test_what_counts_as_the_same_account(receive, approve, vendor, new_account, approved, now, same):
    for _ in range(2):
        approve(receive(iban=approved[0], account=approved[1]))
    doc_id = receive(iban=now[0], account=now[1])
    assert vendor(doc_id) == ((False, 2) if same else (True, 0))
    printed = {name for name, value in zip(("iban", "account_number"), now, strict=True) if value}
    assert new_account(doc_id) == (set() if same else printed)
    # scripts/evaluate_regular_suppliers.py compares accounts by itself, and has to do it like the database.
    memory = Memory()
    for _ in range(2):
        memory.approve("Nordvik Bygg AB", *(value or "" for value in approved))
    assert memory.look_up("NORDVIK  Bygg AB", *(value or "" for value in now)) == (2 if same else 0, not same)


def test_a_changed_account_is_known_once_approved(receive, approve, new_account):
    approve(receive(iban=None, account=ACCOUNT))
    changed = receive(iban=None, account=OTHER_ACCOUNT)
    assert new_account(changed) == {"account_number"}
    approve(changed)
    assert new_account(receive(iban=None, account=OTHER_ACCOUNT)) == set()
    assert new_account(receive(iban=None, account=ACCOUNT)) == set()


def test_a_name_at_the_top_is_not_questioned(receive, approve, vendor, session):
    first = receive(top=True)
    assert vendor(first) == (False, 0) and settled_by("letterhead", session, first)
    approve(first)
    again = receive(top=True)
    assert vendor(again) == (False, 0) and settled_by("letterhead", session, again)
    approve(again)
    known = receive(top=True)
    assert vendor(known) == (False, 2) and not settled_by("letterhead", session, known)  # the stronger reason is given


@pytest.mark.parametrize("iban", [OTHER_IBAN, INVALID_IBAN, None])
def test_a_known_supplier_with_a_new_iban_is_questioned_at_the_top_too(receive, approve, vendor, session, iban):
    approve(receive())  # one approved invoice is enough to know the name
    changed = receive(top=True, iban=iban, vendor="NORDVIK  Bygg AB")
    assert vendor(changed) == (True, 0) and not settled_by("letterhead", session, changed)


def test_a_new_iban_is_known_once_approved(receive, approve, vendor):
    approve(receive())
    changed = receive(top=True, iban=OTHER_IBAN)
    assert vendor(changed) == (True, 0)
    approve(changed)
    assert vendor(receive(top=True, iban=OTHER_IBAN)) == (False, 0)
    assert vendor(receive(top=True)) == (False, 0)


def test_a_supplier_without_an_iban_stays_the_same_supplier(receive, approve, vendor):
    approve(receive(iban=None))
    assert vendor(receive(top=True, iban=None)) == (False, 0)
    assert vendor(receive(top=True)) == (True, 0)  # now it has one


@pytest.mark.parametrize("other", [{"group": "social-services"}, {"vendor": "Nordvik Media AB"}])
def test_other_suppliers_and_departments_do_not_make_an_iban_new(receive, approve, vendor, other):
    approve(receive())
    assert vendor(receive(top=True, iban=OTHER_IBAN, **other)) == (False, 0)


@pytest.fixture
def signs_count(monkeypatch):
    monkeypatch.setattr(engine, "SIGNS_CONFIRM_SUPPLIER", True)


def test_signs_answer_nothing_until_the_rule_is_in_use(receive, vendor, session):
    agreed = receive(signs=True)
    assert (vendor(agreed)[0], settled_by("signs", session, agreed)) == (True, False)


def test_signs_that_agree_answer_the_question(receive, vendor, session, signs_count):
    agreed, plain = receive(signs=True), receive()
    assert (vendor(agreed)[0], settled_by("signs", session, agreed)) == (False, True)
    assert (vendor(plain)[0], settled_by("signs", session, plain)) == (True, False)


@pytest.mark.parametrize("iban", [OTHER_IBAN, None])
def test_signs_do_not_answer_for_a_known_supplier_with_a_new_iban(
        receive, approve, vendor, session, signs_count, iban):
    approve(receive(signs=True))
    changed = receive(signs=True, iban=iban)
    assert (vendor(changed)[0], settled_by("signs", session, changed)) == (True, False)


def test_a_document_does_not_vouch_for_itself(receive, reprocess, approve, vendor):
    approve(receive())
    doc_id = approve(receive())
    reprocess(doc_id)
    assert vendor(doc_id) == (True, 0)  # its own approval and one other


def test_the_worker_learns_a_number_and_nothing_else(receive, approve, worker):
    approve(receive())
    with worker() as s:
        assert s.scalar(text(CALL)) == 0
        assert s.scalar(text(CALL_ACCOUNT)) is False
    with worker() as s, pytest.raises(ProgrammingError, match="permission denied"):
        s.execute(text("SELECT fields FROM approved_results"))


def test_nobody_else_may_ask_also_after_a_restore(database):
    """A restored function is open to everyone until `init` has set the rights."""
    functions = {db_roles.SUPPLIER_APPROVALS: CALL, db_roles.SUPPLIER_ACCOUNT_IS_NEW: CALL_ACCOUNT}
    with get_engine().begin() as conn:
        for function in functions:
            conn.execute(text(f"GRANT EXECUTE ON FUNCTION {function} TO PUBLIC"))
    for grants in (db_roles.OCR_GRANTS, db_roles.MAINTENANCE_GRANTS, db_roles.API_GRANTS, {}):
        with connected_as(database, "aurora_ocr_test", grants) as factory:
            for call in functions.values():
                with factory() as s, pytest.raises(ProgrammingError, match="permission denied"):
                    s.execute(text(call))


def test_the_function_cannot_be_led_to_other_tables(database):
    """It runs with its owner's rights, so a caller's own tables and operators must not count."""
    with get_engine().connect() as conn:
        rows = conn.execute(text("SELECT prosecdef, proconfig FROM pg_proc "
                                 "WHERE proname LIKE 'aurora_supplier_%'")).all()
    assert len(rows) == 2
    assert all(r.prosecdef and r.proconfig == ["search_path=pg_catalog, pg_temp"] for r in rows)


def test_the_own_organisation_as_the_supplier_is_questioned(client, auth, receive, approve, monkeypatch):
    def reasons(doc_id: str) -> tuple[str, list[str]]:
        r = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("reviewer")).json()
        field = next(f for f in r["fields"] if f["name"] == "vendor_name")
        return field["value"], [reason["code"] for reason in field["review_reasons"]]

    approve(receive())
    approve(receive())
    assert reasons(receive()) == ("Nordvik Bygg AB", [])  # a known supplier
    monkeypatch.setattr(get_settings(), "own_names", "Lakeside County;Nordvik Bygg")
    assert reasons(receive()) == ("Nordvik Bygg AB", ["own_organisation"])  # the name stays
    assert reasons(receive(vendor="Nordvik Media AB", labelled=True)) == ("Nordvik Media AB", [])
    config = client.get("/api/v1/admin/config", headers=auth("admin")).json()
    assert config["own_names"] == ["Lakeside County", "Nordvik Bygg"]
