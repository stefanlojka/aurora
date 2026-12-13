# ADR 0014: Scheduled retention on a separate maintenance worker

- **Status:** accepted (2026-12-11)

## Context

The security requirements ask for configurable retention and deletion policies ([04](../04-security-governance.md)). `python -m app.cli purge-expired` applied `AURORA_RETENTION_DAYS`, but nothing ran it: documents stayed past their retention period unless an operator remembered.

The obvious home for a daily job was the existing beat `scheduler` and the `maintenance` queue, which the inference worker consumed. But a purge deletes originals and derived files, and since [ADR 0013](0013-deployment-hardening-and-supply-chain.md) the inference worker's object-storage user can only read derived files and models. Giving it delete rights would let a compromised inference worker delete every stored document.

## Decision

1. **Retention runs daily at 03:00 UTC, on by default.** A beat entry sends `aurora.maintenance.purge_expired`. It deletes documents created more than `AURORA_RETENTION_DAYS` (default 365) days ago, the same way as an admin deletion: originals, derived files and personal data go; a tombstone and the audit trail stay, with the reason `retention policy (N days)`. `AURORA_RETENTION_DAYS=0` turns it off; a negative value is refused at startup.
2. **One shared implementation** (`app/workflows/retention.py`) for the task and the CLI. Each document is locked and deleted in its own transaction, skipped if it was deleted meanwhile, and a failure is logged without stopping the rest. A later run finishes what an interrupted one left.
3. **A `worker-maintenance` service** consumes the `maintenance` queue alone: the reconciler (every 60 s) and the purge. It runs from the inference worker's image with its own entrypoint (`workers/maintenance/app.py`) and two prefork processes, so a long purge doesn't hold up the reconciler. The inference worker now consumes only `inference`; the scheduler runs beat from the maintenance entrypoint.
4. **Its object-storage user, `aurora-maintenance`, may list and delete in originals and derived, and nothing else**: it can't read, write or touch models. It deletes by prefix (list, then bulk delete), which needs no read permission.
5. **The task stops after 30 minutes** (soft limit, killed 60 s later), under the broker's one-hour visibility timeout, so a slow purge is never delivered twice at once. A run missed by more than a day expires; the next one catches up.

## Consequences

- Retention is enforced without operator action. A deployment that must keep documents longer sets `AURORA_RETENTION_DAYS`; one that must not delete automatically sets it to 0.
- One more container (0.5 CPU, 512 MB limit) and one more secret in `.env` (`AURORA_MAINTENANCE_S3_SECRET_KEY`).
- The maintenance worker has its own database role, `aurora_maintenance`, and only its own credentials (since 2026-12-13, [ADR 0013](0013-deployment-hardening-and-supply-chain.md)). It can delete page text, predictions, fields and approved results, and redact review decisions. Before that it connected as the database owner.
- Objects deleted before a failed commit are gone while the document row remains; the next run deletes the row and records the deletion then.
- Restoring a backup brings back documents purged after it was taken; the next run deletes them again if they are still past retention.

Verified on a separate compose project on 2026-12-11: a document aged to 400 days was purged by the scheduled task with the maintenance user (its objects removed from both buckets, the other document's kept); `scripts/check-storage-users.sh` passes for the new user.
