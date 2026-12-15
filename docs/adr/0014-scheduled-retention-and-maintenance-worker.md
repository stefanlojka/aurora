# ADR 0014: Scheduled retention on a separate maintenance worker

- **Status:** accepted (2026-12-11). **Partly replaced on 2026-12-15 by [ADR 0015](0015-postgresql-job-queue.md):** the maintenance worker runs the timetable itself (`scheduled_jobs`) under `workers/runner.py`; the `scheduler` container, Celery beat and the `maintenance` queue are gone. The jobs, their times, the 30-minute limit, the skip after 23 h and the storage and database rights below still hold.

## Context

The security requirements ask for configurable retention and deletion policies ([04](../04-security-governance.md)). `python -m app.cli purge-expired` applied `AURORA_RETENTION_DAYS`, but nothing ran it: documents stayed past their retention period unless an operator remembered.

The obvious home for a daily job was the existing beat `scheduler` and the `maintenance` queue, which the inference worker consumed. But a purge deletes originals and derived files, and since [ADR 0013](0013-deployment-hardening-and-supply-chain.md) the inference worker's object-storage user can only read derived files and models. Giving it delete rights would let a compromised inference worker delete every stored document.

## Decision

As decided on 2026-12-11. Since [ADR 0015](0015-postgresql-job-queue.md), where this says beat entry, queue or prefork: the maintenance worker takes due jobs from `scheduled_jobs`, two processes under `workers/runner.py`. A job cut short is no longer delivered again after the broker's visibility timeout; the next scheduled run catches up.

1. **Retention runs daily at 03:00 UTC, on by default.** A beat entry sends `aurora.maintenance.purge_expired`. It deletes documents created more than `AURORA_RETENTION_DAYS` (default 365) days ago, the same way as an admin deletion: originals, derived files and personal data go; a tombstone and the audit trail stay, with the reason `retention policy (N days)`. `AURORA_RETENTION_DAYS=0` turns it off; a negative value is refused at startup.
2. **One shared implementation** (`app/workflows/retention.py`) for the task and the CLI. Each document is locked and deleted in its own transaction, skipped if it was deleted meanwhile, and a failure is logged without stopping the rest. A later run finishes what an interrupted one left.
3. **A `worker-maintenance` service** consumes the `maintenance` queue alone: the reconciler (every 60 s) and the purge. It runs from the inference worker's image with its own entrypoint (`workers/maintenance/app.py`) and two prefork processes, so a long purge doesn't hold up the reconciler. The inference worker now consumes only `inference`; the scheduler runs beat from the maintenance entrypoint.
4. **Its object-storage user, `aurora-maintenance`, may list and delete in originals and derived, and nothing else**: it can't read, write or touch models. It deletes by prefix (list, then bulk delete), which needs no read permission.
5. **The task stops after 30 minutes** (soft limit, killed 60 s later), under the broker's one-hour visibility timeout, so a slow purge is never delivered twice at once. A run missed by more than a day expires; the next one catches up.
6. **Files of replaced runs are deleted too** (added 2026-12-13), daily at 03:30 UTC, `AURORA_OLD_RUN_FILES_DAYS` (default 30, 0 keeps them) after a newer run started. Before, every reprocessing kept another set of page images and OCR files for as long as the document.
   - Only files go, because they can be made again from the original. The run's database records stay, so every past prediction and decision remains traceable to its run, page text and model version.
   - The current run's files stay, and so do those of the run behind a published result ([ADR 0007](0007-human-review-and-confidence-routing.md)).
   - The job starts from the stored files, not from the database, so it also removes what a worker stored after its document was deleted (the OCR worker may only write, not delete). Files the database doesn't know are counted but never deleted: otherwise a lost or wrongly restored database would make the job delete everything.
7. **Files of failed uploads are deleted** (added 2026-12-14), daily at 03:45 UTC ([plan](../operations/stray-uploads.md)). An upload announces its file in `pending_uploads` before storing it, and saving the document removes the announcement. The job takes every announcement older than one hour, deletes that file and the announcement, and records `upload.abandoned` in the audit trail.
   - There is no setting: the job never touches a document, so nobody has a reason to turn it off.
   - Deleting the announcement also locks it. If the job and a very slow upload meet, only one of them gets it: either the document is saved and the file stays, or the upload fails and the file goes.
   - As in 6, originals that the database doesn't know are counted but never deleted.

## Consequences

- Retention is enforced without operator action. A deployment that must keep documents longer sets `AURORA_RETENTION_DAYS`; one that must not delete automatically sets it to 0.
- One more container (0.5 CPU, 512 MB limit) and one more secret in `.env` (`AURORA_MAINTENANCE_S3_SECRET_KEY`).
- The maintenance worker has its own database role, `aurora_maintenance`, and only its own credentials (since 2026-12-13, [ADR 0013](0013-deployment-hardening-and-supply-chain.md)). It can delete page text, predictions, fields and approved results, and redact review decisions, and read and delete the announcements of uploads. Before that it connected as the database owner.
- Objects deleted before a failed commit are gone while the document row remains; the next run deletes the row and records the deletion then. The other order was considered again on 2026-12-15 and rejected: with the database first, a storage failure would leave personal data behind a document that counts as deleted. A document without its file is visible and is deleted at the next try.
- **A deletion counts only when everything is gone** (2026-12-15). The storage can answer "done" and name files it couldn't delete; that is now an error, and the next run tries again. The texts in a run's routing and validation results, which can hold names and amounts, are deleted too.
- **A run that couldn't delete something is recorded as `failed`** in `scheduled_jobs` (2026-12-15), not as `succeeded`.
- Restoring a backup brings back documents purged after it was taken; the next run deletes them again if they are still past retention.

- A result that arrives after its document was deleted is refused (since 2026-12-13). Before, a worker that was busy during the deletion stored the document's text or values again; a test now covers both stages.

Verified on a separate compose project on 2026-12-11: a document aged to 400 days was purged by the scheduled task with the maintenance user (its objects removed from both buckets, the other document's kept); `scripts/check-storage-users.sh` passes for the new user.
