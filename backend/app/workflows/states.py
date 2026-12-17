"""Explicit document state machine.

All status changes go through `transition`, which rejects transitions that are
not listed here and records every change in the audit trail.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.errors import InvalidState
from app.documents.models import Document
from app.documents.models import DocumentStatus as S

ALLOWED: dict[S, frozenset[S]] = {
    S.RECEIVED: frozenset({S.QUEUED, S.FAILED}),
    S.QUEUED: frozenset({S.OCR_RUNNING, S.FAILED}),
    S.OCR_RUNNING: frozenset({S.OCR_COMPLETED, S.QUEUED, S.FAILED}),
    S.OCR_COMPLETED: frozenset({S.INFERENCE_RUNNING, S.FAILED}),
    S.INFERENCE_RUNNING: frozenset({S.IN_REVIEW, S.APPROVED, S.OCR_COMPLETED, S.FAILED}),
    S.IN_REVIEW: frozenset({S.APPROVED, S.REJECTED, S.QUEUED}),
    S.APPROVED: frozenset({S.QUEUED}),
    S.REJECTED: frozenset({S.QUEUED}),
    S.FAILED: frozenset({S.QUEUED}),
}

REPROCESSABLE = frozenset({S.IN_REVIEW, S.REJECTED, S.FAILED, S.APPROVED})


def can_transition(current: S, target: S) -> bool:
    return target in ALLOWED.get(current, frozenset())


def transition(
    session: Session,
    document: Document,
    target: S,
    actor: Actor,
    *,
    reason: str | None = None,
    details: dict | None = None,
) -> None:
    current = S(document.status)
    if current == target:
        return
    if not can_transition(current, target):
        raise InvalidState(
            f"Cannot move document from {current} to {target}",
            current=current.value,
            target=target.value,
        )
    document.status = target.value
    if target == S.FAILED:
        document.failure_reason = reason
    elif target == S.QUEUED:
        document.failure_reason = None
    event_details = {"from": current.value, "to": target.value, **(details or {})}
    if reason is not None:
        event_details["reason"] = reason
    audit.record(
        session,
        actor,
        "document.status_changed",
        "document",
        document.id,
        details=event_details,
    )
