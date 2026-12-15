"""Processing-pipeline orchestration.

Reliability model (see ADR 0002):

* Runs consist of stages (ocr, inference). Each stage row is the unit of
  idempotency and retry accounting.
* Workers call `begin_stage` which takes a *lease* under a row lock. Duplicate
  deliveries of a message for a stage that is finished, failed or leased by
  another worker are skipped.
* Each attempt increments `attempts`, which also acts as a fencing token: a
  worker whose lease expired (e.g. it hung) cannot commit results after another
  worker has taken over, because its attempt number no longer matches.
* Results are written by deleting and re-inserting run-scoped rows in a single
  transaction, so repeating a stage never duplicates data.
* Retries are bounded (`max_attempts`) with exponential backoff; exhaustion
  moves the document to FAILED with a recorded reason (dead-letter state).
  Attempts that can't reach object storage don't use them up: the stage waits for
  it, for a limited time.
* The job queue is the stage table: `enqueue` makes a stage ready in the caller's
  transaction (`available_at`, plus a NOTIFY delivered on commit), and `claim_next`
  takes the oldest ready one with SKIP LOCKED.
* Messages are also dispatched after commit, while the workers still run on Celery.
  A lost message or crashed worker is recovered by `reconcile`, which runs periodically.
"""

from app.workflows.processing.recovery import reconcile
from app.workflows.processing.results import complete_inference, complete_ocr
from app.workflows.processing.stages import (
    StageTicket,
    begin_stage,
    claim_next,
    enqueue,
    fail_stage,
    renew_lease,
    safe_dispatch,
)
from app.workflows.processing.submission import reprocess, submit_document

__all__ = [
    "StageTicket",
    "begin_stage",
    "claim_next",
    "complete_inference",
    "complete_ocr",
    "enqueue",
    "fail_stage",
    "reconcile",
    "renew_lease",
    "reprocess",
    "safe_dispatch",
    "submit_document",
]
