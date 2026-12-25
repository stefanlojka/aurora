"""Questions to a language model the operator has connected, and its answers (ADR 0018).

Off by default. A reviewer asks for one document (app/workflows/review.py), the suggestions worker
takes the question, asks the model and stores the answer here. Nothing is sent before a person asks,
and an answer never becomes a field's value by itself: a person takes it over or decides otherwise.

The question isn't a processing stage: it can fail without any effect on the document.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import CursorResult, and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.db import utcnow
from app.documents.models import Document
from app.documents.models import DocumentStatus as S
from app.workflows.models import ExtractedField, SuggestionRequest

CHANNEL = "aurora_suggestions"  # the worker LISTENs here
# A worker that dies while it waits for the model gets one more try. Every other failure is shown to
# the reviewer, who can ask again: a hosted service costs money.
MAX_ATTEMPTS = 2
# Nobody waits longer. A question that old isn't sent any more, for example after an outage.
GIVE_UP_AFTER = timedelta(minutes=15)
NO_ANSWER = "no answer came"
TYPE = "document_type"  # stands among the names of the fields in a question and its answer


@dataclass(frozen=True)
class SuggestionTicket:
    id: uuid.UUID
    run_id: uuid.UUID
    document_type: str
    asked: tuple[str, ...]
    attempt: int


def current(session: Session, run_id: uuid.UUID, document_type: str) -> SuggestionRequest | None:
    return session.scalar(select(SuggestionRequest).where(
        SuggestionRequest.run_id == run_id, SuggestionRequest.document_type == document_type))


def shown_status(request: SuggestionRequest | None) -> str:
    """none | waiting | ready | failed, for the reviewer."""
    if request is None:
        return "none"
    if request.status in {"pending", "running"}:
        return "failed" if request.created_at < utcnow() - GIVE_UP_AFTER else "waiting"
    return "ready" if request.status == "succeeded" else "failed"


def worth_asking(fields: Iterable[ExtractedField]) -> list[str]:
    """Undecided fields without a value or with a doubt. A value nothing speaks against isn't
    asked about: a wrong suggestion would only add work."""
    return [f.name for f in fields if f.status == "pending" and (not f.value or f.review_reasons)]


def type_answer(request: SuggestionRequest | None) -> str | None:
    """The document type the model named."""
    if request is None or request.status != "succeeded":
        return None
    return next((a["value"] for a in request.answers or [] if a["field"] == TYPE), None)


def type_is_open(request: SuggestionRequest | None, document: Document) -> bool:
    """The model named another type, and nobody has decided about the type yet."""
    answer = type_answer(request)
    return bool(request and answer and answer != request.document_type and document.document_type is None)


def _adds_nothing(answer: dict, value: str | None) -> bool:
    """The answer is the field's value. With a doubt about the date's order it never is: the person
    still has to choose. A name that has its marks already needs no warning about them."""
    if answer.get("doubt") == "date_order":
        return False
    return value == (answer.get("other") or answer["value"])


def undecided(request: SuggestionRequest | None, fields: Iterable[ExtractedField]) -> list[dict]:
    """The suggestions a person still has to decide about: the field is undecided, and the
    suggestion says something else than its value, or leaves a choice."""
    if request is None or request.status != "succeeded":
        return []
    values = {f.name: f.value for f in fields if f.status == "pending"}
    return [a for a in request.answers or []
            if a["field"] in values and not _adds_nothing(a, values[a["field"]])]


def add(session: Session, settings: Settings, document: Document, document_type: str,
        asked: list[str], requested_by: uuid.UUID | None) -> SuggestionRequest:
    """Replaces an earlier question about this type. The caller commits."""
    session.execute(delete(SuggestionRequest).where(
        SuggestionRequest.run_id == document.current_run_id,
        SuggestionRequest.document_type == document_type))
    request = SuggestionRequest(
        run_id=document.current_run_id, document_id=document.id, document_type=document_type, asked=asked,
        model=settings.llm_model, service=settings.llm_service, requested_by=requested_by)
    session.add(request)
    session.flush()
    session.execute(select(func.pg_notify(CHANNEL, "")))
    return request


def drop(session: Session, document_id: uuid.UUID) -> None:
    session.execute(delete(SuggestionRequest).where(SuggestionRequest.document_id == document_id))


# --- the worker's side: it may only read page texts and answer requests (app/core/db_roles.py) ---


def _not_to_send(session: Session, settings: Settings, request: SuggestionRequest) -> str | None:
    """Why the document must not be sent, looked up right before it is."""
    document = session.execute(
        select(Document.status, Document.access_group, Document.current_run_id, Document.deleted_at)
        .where(Document.id == request.document_id)).first()
    if document is None or document.deleted_at is not None or document.status != S.IN_REVIEW \
            or document.current_run_id != request.run_id:
        return "the document isn't in review any more"
    if request.created_at < utcnow() - GIVE_UP_AFTER or request.attempts >= MAX_ATTEMPTS:
        return NO_ANSWER
    if (request.model, request.service) != (settings.llm_model, settings.llm_service):
        return "another language model is connected now"
    if not settings.llm_allows(document.access_group):
        return "documents of this group may not be sent"
    return None


def claim(session: Session, settings: Settings) -> SuggestionTicket | None:
    """The question that has waited longest, or None."""
    if not settings.llm_url:
        return None
    while True:
        now = utcnow()
        request = session.scalar(
            select(SuggestionRequest)
            .where(or_(SuggestionRequest.status == "pending",
                       and_(SuggestionRequest.status == "running", SuggestionRequest.locked_until < now)))
            .order_by(SuggestionRequest.created_at).limit(1).with_for_update(skip_locked=True))
        if request is None:
            session.rollback()
            return None
        if why := _not_to_send(session, settings, request):
            request.status, request.error, request.finished_at = "failed", why, now
            session.commit()
            continue
        request.status = "running"
        request.attempts += 1
        # Longer than the worker's own limits allow (workers/suggestions/tasks.py).
        request.locked_until = now + timedelta(seconds=settings.llm_timeout_seconds + 180)
        ticket = SuggestionTicket(
            request.id, request.run_id, request.document_type, tuple(request.asked), request.attempts)
        session.commit()
        return ticket


def finish(session: Session, ticket: SuggestionTicket, answers: list[dict] | None,
           error: str | None = None) -> bool:
    """Store the answer or the failure. False if nobody waits for it any more: the document was
    decided, deleted or reprocessed, or another attempt took over."""
    result: CursorResult = session.execute(
        update(SuggestionRequest)
        .where(SuggestionRequest.id == ticket.id, SuggestionRequest.status == "running",
               SuggestionRequest.attempts == ticket.attempt)
        .values(status="failed" if error else "succeeded", error=error[:200] if error else None,
                answers=answers, locked_until=None, finished_at=utcnow()))
    session.commit()
    return result.rowcount == 1
