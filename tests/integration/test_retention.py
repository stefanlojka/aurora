"""Scheduled retention (app/workflows/retention.py): expired documents are deleted like an
admin deletion, others are kept, and 0 days turns it off."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.audit.models import AuditEvent
from app.core.db import get_session_factory, utcnow
from app.documents.models import Document
from app.workflows import retention
from tests.integration.helpers import upload

pytestmark = pytest.mark.integration


def _age(session, doc_id: str, days: int) -> None:
    session.execute(update(Document).where(Document.id == uuid.UUID(doc_id))
                    .values(created_at=utcnow() - timedelta(days=days)))
    session.commit()


def test_purge_deletes_only_expired_documents(client, auth, session, storage):
    old = upload(client, auth("admin"), "invoice-digital.pdf").json()["document"]["id"]
    new = upload(client, auth("admin"), "contract-service-agreement.pdf").json()["document"]["id"]
    _age(session, old, 40)

    assert retention.purge_expired(get_session_factory(), storage, 30, dry_run=True).expired == 1
    result = retention.purge_expired(get_session_factory(), storage, 30)
    assert (result.expired, result.deleted, result.failed) == (1, 1, 0)

    session.expire_all()
    assert session.get(Document, uuid.UUID(old)).deleted_at is not None
    assert session.get(Document, uuid.UUID(new)).deleted_at is None
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "document.deleted",
                                                    AuditEvent.resource_id == old))
    assert event is not None and event.details["reason"] == "retention policy (30 days)"
    # Idempotent: a second run finds nothing.
    assert retention.purge_expired(get_session_factory(), storage, 30).expired == 0


def test_zero_days_turns_retention_off(client, auth, session, storage):
    old = upload(client, auth("admin"), "invoice-digital.pdf").json()["document"]["id"]
    _age(session, old, 4000)
    assert retention.purge_expired(get_session_factory(), storage, 0).deleted == 0
    session.expire_all()
    assert session.get(Document, uuid.UUID(old)).deleted_at is None
