"""Audit trail recording and querying.

Audit events are written in the *same transaction* as the business change they
describe, so an event is never recorded for a change that was rolled back and a
committed change never lacks its event.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.models import AuditEvent
from app.core.logging import request_id_var


@dataclass(frozen=True)
class Actor:
    """Who performed an action. Kept free of identity-module types on purpose."""

    id: uuid.UUID | None
    type: str  # user | integration | system
    label: str


SYSTEM = Actor(id=None, type="system", label="system")


def record(
    session: Session,
    actor: Actor,
    action: str,
    resource_type: str,
    resource_id: object | None = None,
    *,
    outcome: str = "success",
    details: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor_id=actor.id,
        actor_type=actor.type,
        actor_label=actor.label,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        outcome=outcome,
        details=details or {},
        request_id=request_id_var.get(),
    )
    session.add(event)
    return event


def query(
    session: Session,
    *,
    resource_type: str | None = None,
    resource_id: str | None = None,
    action: str | None = None,
    actor_id: uuid.UUID | None = None,
    since: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[AuditEvent]:
    stmt = select(AuditEvent)
    if resource_type:
        stmt = stmt.where(AuditEvent.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditEvent.resource_id == resource_id)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if actor_id:
        stmt = stmt.where(AuditEvent.actor_id == actor_id)
    if since:
        stmt = stmt.where(AuditEvent.occurred_at >= since)
    stmt = stmt.order_by(AuditEvent.id.desc()).limit(min(limit, 500)).offset(offset)
    return list(session.scalars(stmt))
