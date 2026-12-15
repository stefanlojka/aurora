# ADR 0015: PostgreSQL as the job queue, without Celery and Redis

- **Status:** accepted (2026-12-15). Replaces the parts of [ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md) about Redis, Celery, its prefork pool and dispatching, and the parts of [ADR 0014](0014-scheduled-retention-and-maintenance-worker.md) about Celery beat and the `maintenance` queue.
- **Related:** [plan and measurements](../architecture/postgres-job-queue.md), [runbook](../operations/runbook.md), [ADR 0013](0013-deployment-hardening-and-supply-chain.md) (database roles)

## Context

[ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md) already made PostgreSQL the source of truth for every job. `stage_executions` holds each stage's status, attempts, lease and last error, and `begin_stage` claims a stage under a lock. Redis carried only a wake-up message ("look at run X"). Celery added the process pool, the time limits and, through beat, the schedule.

For that, AURORA ran two more services (`redis`, `scheduler`) and six more secrets, with a Redis user per service and a script to check their rights. It also carried 11 packages that nothing else needs. A message was sent after the commit, so a crash between the two lost it; the reconciler found such runs after 10 minutes. And Celery's remote control obeyed anyone who could sign in to Redis, which had to be switched off.

The project's [specification](../02-architecture.md) suggests "a Redis-backed task queue such as Celery or RQ". The [todo](../todo.md) had called that the most debatable choice. The project owner asked for the change on 2026-12-15.

## Decision

1. **The queue is the stage table.** `stage_executions.available_at` says from when a stage may be taken (migration 0010, with a partial index of ready stages). `enqueue` sets it in the same transaction that makes the stage ready, so work can't be lost between a commit and a message. Retries set it to now plus the backoff.
2. **Workers take work with `SELECT … FOR UPDATE SKIP LOCKED`** (`claim_next`), then the existing `begin_stage` checks, lease and fencing. Two workers can't take the same stage.
3. **Waking up:** `enqueue` also sends `pg_notify` on `aurora_ocr` or `aurora_inference`, which PostgreSQL delivers only on commit. Each worker process listens on its own connection, and polls every `AURORA_QUEUE_POLL_SECONDS` (5) in case it missed one.
4. **`workers/runner.py` replaces Celery's prefork pool** for all three workers: a parent and N child processes (`AURORA_OCR_CONCURRENCY`, `AURORA_INFERENCE_CONCURRENCY`, 2 each; maintenance 2), one job per child at a time.
   - The soft limit raises `StageTimeLimit` inside the work, a retryable failure, as `SoftTimeLimitExceeded` did.
   - A child still busy `TASK_KILL_GRACE_SECONDS` (60) later is killed and replaced. The settings check that the kill comes before `stage_max_runtime_seconds` stays.
   - On SIGTERM each child finishes its job and takes no new one.
   - Children start with `spawn`, not `fork`, because the parent runs threads (metrics, heartbeat).
5. **The maintenance worker runs its own timetable** (`app/core/schedule.py`, table `scheduled_jobs`, migration 0011): the reconciler every 60 s, and the three cleanups at 03:00, 03:30 and 03:45 UTC.
   - A process takes a due job with `SKIP LOCKED`, moves its next run on and commits **before** running it. So two processes never run the same occurrence, and a restart doesn't repeat one.
   - A daily job more than 23 h late is skipped and recorded as `skipped`, as Celery's expiry did.
   - The worker adds missing rows itself, and starts a job afresh when its schedule changes in the code.
6. **Access** stays with each service's database role ([ADR 0013](0013-deployment-hardening-and-supply-chain.md)). Taking work needs only the rights on `stage_executions` the workers already had; the maintenance role also gets `SELECT, INSERT, UPDATE` on `scheduled_jobs`, the API none. Anyone who can `NOTIFY` can only wake a worker, which then finds nothing.
7. **Monitoring:** `aurora_queue_depth{queue}` counts the ready stages in the database (`ocr`, `inference`); the AuroraQueueBacklog alert keeps its name. The API's readiness check and `aurora_dependency_up` lose `broker`/`queue`: the database they already report is the queue.

## Alternatives considered

- **Keep Celery on Redis** (the earlier decision, [ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md)). It works and has years of use. But PostgreSQL already did the part that matters, and Redis added a service, secrets, users and a gap between commit and message.
- **A queue library on PostgreSQL** (for example Procrastinate or PGQueuer). It would bring its own tables and job model beside `stage_executions`, which already holds the state, and new packages. The part we need is a few queries on the existing table.
- **A transactional outbox in front of Redis.** Closes the gap between commit and message, but adds a relay and keeps Redis.
- **Keeping only beat**, with Celery or another scheduler for the four maintenance jobs. A dependency and a container for four timetable entries; a table and 130 lines (`app/core/schedule.py`) do it.
- **`fork` for the children,** as Celery's prefork pool did: faster to replace a child, but it can deadlock in a parent that runs threads.

## Consequences

- **Fewer parts:** two containers, six secrets, `scripts/check-redis-users.sh` and 11 packages are gone. `make up` removes the old `redis` and `scheduler` containers (`--remove-orphans`); old Redis lines in `.env` are ignored.
- **No work is lost between commit and dispatch.** The reconciler's second half now only puts back a waiting stage that is out of the queue, which nothing in AURORA leaves behind any more.
- **The database is the only way work moves.** That was already true: `begin_stage` needed it. A database outage is now also a queue outage; the database outage failure test covers it.
- **We own the runner and the scheduler,** 378 lines (`workers/runner.py`, `app/core/schedule.py`) plus the claiming and listening in `workers/common.py`, instead of Celery's pool and beat. The unit tests (`tests/unit/test_runner.py`), the integration tests (`test_job_queue.py`, `test_schedule.py`) and the failure tests (frozen and killed workers, outages, restore) are the check that they behave as before.
- **A failure while saving a result counts as a failed attempt** (2026-12-15): it is recorded on the stage and retried at once. Before, the stage waited for its lease to expire, and the cause was only in the log. The reconciler saves each stage it recovers on its own, so one that fails doesn't hold up the others.
- **A maintenance job cut short isn't repeated** until its next time (Celery delivered a killed purge again after its visibility timeout). Each job resumes where the last run stopped, so the next one catches up.
- **A replacement child takes a second or two longer to start** (`spawn`), and each child holds its own copy of the code.
- **More database connections:** each worker process holds one for `LISTEN`. The step 0 baseline and the step 6 measurements in the [plan](../architecture/postgres-job-queue.md) record the counts and the timings.
