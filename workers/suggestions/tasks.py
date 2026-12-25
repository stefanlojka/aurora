"""Suggestions worker: asks the connected language model about a document a reviewer chose (ADR 0018).

Run by workers/runner.py (`python -m workers.runner suggestions`), and only while a model is
connected. It is the only worker with a way out of the internal network and the only service with
the model's key. Its database role reads page texts and answers requests, nothing else, and it has
no access to the object storage.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy import select

from app.core import metrics
from app.core.config import TASK_KILL_GRACE_SECONDS, Settings, get_settings
from app.core.logging import configure_logging
from app.workflows import suggestions
from app.workflows.models import DocumentPage
from app.workflows.suggestions import SuggestionTicket
from ml.extraction import connected_model
from ml.extraction.suggestions import SuggestionError
from workers.common import Notifications, new_session
from workers.runner import Job, StageTimeLimit

SERVICE = "aurora-worker-suggestions"
log = logging.getLogger("aurora.worker.suggestions")


def connection(settings: Settings, timeout: float) -> connected_model.Connection:
    return connected_model.Connection(
        url=settings.llm_url, model=settings.llm_model, api_key=settings.llm_api_key,
        style=settings.llm_style, options=settings.llm_option_values, timeout=timeout)


def take() -> SuggestionTicket | None:
    session = new_session()
    try:
        return suggestions.claim(session, get_settings())
    finally:
        session.close()


def _pages(ticket: SuggestionTicket) -> tuple[list[str], list[dict | None]]:
    """The texts, which are sent, and the words that may have lost marks, which stay here."""
    session = new_session()
    try:
        rows = session.execute(
            select(DocumentPage.text, DocumentPage.lost_marks).where(DocumentPage.run_id == ticket.run_id)
            .order_by(DocumentPage.page_number)).all()
        return [r.text for r in rows], [r.lost_marks for r in rows]
    finally:
        session.close()


def _ask(ticket: SuggestionTicket) -> tuple[list[dict], int]:
    """The answers and how many were dropped. The type comes first: if the model names another one,
    the fields of this one aren't asked about. Both questions share the time limit."""
    settings = get_settings()
    pages, lost_marks = _pages(ticket)
    ends = time.monotonic() + settings.llm_timeout_seconds
    answers: list[dict] = []
    if suggestions.TYPE in ticket.asked:
        kind = connected_model.suggest_type(connection(settings, settings.llm_timeout_seconds), pages)
        if kind:
            answers.append({"field": suggestions.TYPE, "value": kind, "page": None})
            if kind != ticket.document_type:
                return answers, 0
    fields = [f for f in ticket.asked if f != suggestions.TYPE]
    if not fields:
        return answers, 0
    left = ends - time.monotonic()
    if left < 1:
        raise SuggestionError("the language model took too long")
    accepted = connected_model.suggest(connection(settings, left), pages, fields, lost_marks,
                                       day_first=settings.date_order == "day-first")
    answers += [{"field": s.field, "value": s.value, "page": s.page}
                | ({"other": s.other, "doubt": s.doubt, "printed": s.printed} if s.doubt else {})
                for s in accepted.suggestions.values()]
    return answers, len(accepted.rejected)


def run(ticket: SuggestionTicket) -> str:
    started = time.perf_counter()
    answers, error, dropped = None, None, 0
    try:
        answers, dropped = _ask(ticket)
    except SuggestionError as exc:
        error = str(exc)  # holds nothing of the document or the answer
    except StageTimeLimit:
        error = "the language model took too long"
    except Exception:
        log.exception("asking the language model failed", extra={"run_id": str(ticket.run_id)})
        error = "something went wrong while asking"
    session = new_session()
    try:
        kept = suggestions.finish(session, ticket, answers, error)
    finally:
        session.close()
    outcome = "failed" if error else "succeeded"
    metrics.SUGGESTIONS.labels(outcome=outcome).inc()
    log.info("suggestions finished",
             extra={"run_id": str(ticket.run_id), "outcome": outcome, "error": error, "committed": kept,
                    "suggested": len(answers or []), "dropped": dropped,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
    return outcome


def _start() -> Callable[[float], bool]:
    settings = get_settings()
    configure_logging(SERVICE, settings.log_level)
    settings.check_language_model()
    return Notifications(suggestions.CHANNEL).wait


# The connection has its own time limit for each wait; the soft limit is for an answer that
# arrives very slowly.
_SOFT_LIMIT = get_settings().llm_timeout_seconds + 30
JOB = Job(service=SERVICE, processes=1, soft_limit=_SOFT_LIMIT,
          hard_limit=_SOFT_LIMIT + TASK_KILL_GRACE_SECONDS, take=take, run=run,
          poll_seconds=get_settings().queue_poll_seconds, start=_start)
