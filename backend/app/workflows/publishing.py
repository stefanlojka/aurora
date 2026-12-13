"""What connected systems are told about approved results (docs/api/withdrawn-results.md).

`result_changes` holds each document's latest change: approved, or withdrawn with the reason.
It is written in the transaction of the approval, rejection or deletion itself. The changes
are numbered in the order they are committed, so a client that asks for what came after a
number can't miss one.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.db import utcnow
from app.workflows.models import ResultChange

# Any fixed number, as long as nothing else in the database locks the same one.
_LOCK = 7_001


def _number(session: Session, entry: ResultChange) -> ResultChange:
    """Give the entry the next number and time. Every other change waits from here until this
    transaction ends, so call it late and do nothing slow afterwards."""
    session.execute(select(func.pg_advisory_xact_lock(_LOCK)))
    last = session.execute(
        select(ResultChange.change, ResultChange.changed_at).order_by(ResultChange.change.desc()).limit(1)
    ).first()
    entry.change = last.change + 1 if last else 1
    # Times follow the numbers even if two containers' clocks differ.
    entry.changed_at = max(utcnow(), last.changed_at + timedelta(microseconds=1)) if last else utcnow()
    return entry


def record_approval(session: Session, document_id: uuid.UUID) -> ResultChange:
    entry = session.get(ResultChange, document_id, populate_existing=True)
    if entry is None:
        entry = ResultChange(document_id=document_id)
    entry.kind, entry.reason = "approved", None
    _number(session, entry)
    session.add(entry)
    session.flush()
    return entry


def record_withdrawal(
    session: Session, actor: Actor, document_id: uuid.UUID, reason: str, **details: str
) -> ResultChange | None:
    """Announce that the document's approved result no longer counts: `rejected`, `deleted` or
    `retention`. Does nothing if none is published."""
    entry = session.get(ResultChange, document_id, populate_existing=True)
    if entry is None or entry.kind != "approved":
        return None
    entry.kind, entry.reason = "withdrawn", reason
    _number(session, entry)
    session.flush()
    audit.record(
        session, actor, "results.withdraw", "document", document_id,
        details={"reason": reason, "change": entry.change, **details},
    )
    return entry
