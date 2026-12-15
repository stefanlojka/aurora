# Plan: PostgreSQL instead of Celery and Redis

**Status: done (2026-12-15).** All six steps: the [baseline](#baseline-celery-on-redis-step-0-2026-12-15), the queue in the database, the workers taking from it, the maintenance timetable in the database, Celery and Redis removed, the docs ([ADR 0015](../adr/0015-postgresql-job-queue.md)), and the [check](#result-postgresql-step-6-2026-12-15). Left: moving the project's deployment, when its owner asks. Asked for by the project owner on 2026-12-15, after the [todo](../todo.md) had called Celery on Redis "the most debatable choice". Earlier the decision was to leave it as it is. It changes [ADR 0002](../adr/0002-asynchronous-processing-and-job-lifecycle.md) and [ADR 0014](../adr/0014-scheduled-retention-and-maintenance-worker.md), so a new ADR (0015) records it.

## Why

PostgreSQL already decides everything about a job: `stage_executions` holds its status, attempts, lease and last error, and `begin_stage` claims it under a lock. Redis carries only a message saying "look at run X", and Celery adds the process pool, the time limits and the schedule. That costs:

- **two services:** `redis` and `scheduler` (Celery beat);
- **six secrets:** `REDIS_PASSWORD` and one Redis password for each of five services, with their own Redis users and `scripts/check-redis-users.sh`;
- **11 packages in the lock** that nothing else needs: celery, kombu, redis, billiard, vine, amqp, click-didyoumean, click-plugins, click-repl, prompt-toolkit, wcwidth;
- **a gap:** a message is sent after the commit, so a crash between the two loses it. The reconciler finds such runs after 10 minutes.
- **a risk that needed hardening:** Celery's remote control obeys anyone who can sign in to Redis (now switched off).

## What Celery and Redis do today, and what replaces each

| Today | Replacement |
|---|---|
| Message "run X, stage S" in a Redis list, sent after the commit | `stage_executions.available_at`: the stage may be taken from then on. It is set **in the same transaction** that makes the stage ready, plus a `NOTIFY` that Postgres delivers only on commit. Nothing can be lost between the two. |
| Worker takes a message (`acks_late`, prefetch 1) | Worker takes the oldest ready stage with `SELECT … FOR UPDATE SKIP LOCKED`, then the existing `begin_stage` checks and lease. Two workers can't take the same stage. |
| Waking up | `LISTEN` on one connection per worker, plus a poll every few seconds in case a notification is missed (a restart, a dropped connection). |
| `countdown` for retries (5 s · 2^(n−1)) | `available_at = now + delay`, set by `fail_stage`. |
| Queues `ocr`, `inference`, `maintenance` | The stage name. Maintenance jobs aren't queued: the maintenance worker's scheduler runs them. |
| Prefork pool with soft and hard time limits | A small supervisor in each worker (`workers/runner.py`): N child processes. The soft limit raises a retryable exception in the child, as `SoftTimeLimitExceeded` does today. A child past its hard limit is killed and replaced. The kill-before-lease-lapses validation stays. |
| Celery beat in the `scheduler` container | A scheduler loop in the maintenance worker: the reconciler every 60 s, the three daily cleanups at 03:00, 03:30 and 03:45 UTC. A `scheduled_jobs` table records each job's last run, so a restart doesn't repeat it and a run missed by more than 23 h is skipped, as now. |
| Reconciler: expired leases, and pending stages whose message was lost | Expired leases stay. Lost messages can't happen any more; that half now only puts back a waiting stage that is out of the queue, which nothing should leave behind. |
| `aurora_queue_depth{queue}` from Redis list lengths; Redis in the API's health | Counted in `stage_executions`: the stages ready for a worker (`processing.ready_counts`). The metric and the AuroraQueueBacklog alert keep their names; the `maintenance` value goes, because those jobs aren't queued. Redis leaves the health check in step 4. |
| Redis users per service | Each service's database role, which already limits it (`app/core/db_roles.py`). Taking work needs only the `SELECT, UPDATE` on `stage_executions` the workers already have. Anyone who can `NOTIFY` can only wake a worker, which then finds nothing. |

**Unchanged:** the state machine, leases and fencing, attempts, backoff, waiting for storage, dead-lettering to `FAILED`, Tesseract's own timeouts and its parent-death kill, per-child resource resets, Prometheus multiprocess metrics, the heartbeat and its alert, the UI's polling, and the import-linter boundary (the business code still doesn't import worker code).

## Steps

0. **Baseline on today's code.** Measure on a disposable stack:
   - a burst of 20 documents, from upload to `IN_REVIEW` (median and slowest);
   - the time from upload until OCR starts;
   - idle CPU of the workers;
   - recovery after killing `worker-ocr` during a document.

   These numbers are what step 6 compares with.

1. **The queue in the database.**
   - Migration `0010`: `stage_executions.available_at` and a partial index for ready stages. (The `scheduled_jobs` table comes with step 3, which uses it.)
   - The migration makes stages that are pending today ready.
   - `processing` gets `enqueue` (in the caller's transaction) and `claim_next(stage)`. The API, `complete_ocr`, `fail_stage`, reprocess and the reconciler enqueue instead of dispatching after the commit.
   - Integration tests:
     - two workers claiming at once get different stages;
     - a retry isn't taken before its delay;
     - inference isn't taken before OCR succeeded;
     - a deleted document is skipped;
     - a rolled-back upload leaves nothing to take.
2. **The worker runner.**
   - `workers/runner.py` replaces `start-prefork.sh` and the Celery entry points for OCR and inference. The maintenance worker keeps them until step 3.
   - The `Dispatcher` goes everywhere in the same step, so no messages pile up in Redis that nothing reads.
   - New settings: `AURORA_QUEUE_POLL_SECONDS` (5), and `AURORA_OCR_CONCURRENCY` and `AURORA_INFERENCE_CONCURRENCY` (2 each), which compose already passed to the start script.
   - Its tests (`tests/unit/test_runner.py`) cover what `tests/unit/test_worker_pools.py` checked for Celery:
     - the soft limit;
     - the hard kill and a replacement child;
     - a crashed child;
     - a stop (SIGTERM) that lets the current document finish within the grace period;
     - metrics from the children.
3. **The scheduler** in the maintenance worker, with the `scheduled_jobs` table, and the `scheduler` container goes. Tests:
   - the timetable;
   - no double run after a restart;
   - the 23 h skip.

   As built (`app/core/schedule.py`, `workers/maintenance/tasks.py`, migration 0011): the maintenance worker runs under `workers/runner.py` like the others, with two processes and a 30 min limit per job. A process takes a due job with `SKIP LOCKED`, moves its next run on and commits before running it. So a run that ends early (a crash, a kill) isn't repeated; the next one catches up, as each job resumes where the last stopped. The worker adds missing rows itself, and starts a job afresh when its schedule changes in the code. `make up` now removes containers of services that are gone (`--remove-orphans`), so the old `scheduler` doesn't keep running.
4. **Remove Redis:**
   - the compose service and its users, the six secrets in `init-env.sh` and the settings checks, `check-redis-users.sh` and `tests/failures/test_redis_access.py`;
   - the packages, from the lock;
   - the Redis outage tests become database-outage tests where they aren't already.

   On the project's deployment the `redis-data` volume and the old `.env` lines stay until the owner says to remove them.

   As built: also gone are the API's `broker` readiness check and the `queue` value of `aurora_dependency_up` (the queue is the database, which both already report), the `AURORA_REDIS_URL` setting, and 11 packages from the locks (Celery, Redis and the 9 only they needed; `wcwidth` moved from `constraints.txt` to `constraints-experiments.txt`, which still needs it). `make up` removes the old `redis` container (`--remove-orphans`); old Redis lines in `.env` are ignored. The Redis outage test went; the database outage test already covers the queue. The settings check for the Redis password had hidden that production accepted the development storage key; it is now refused too.
5. **Docs:**
   - ADR 0015, with 0002 and 0014 marked as partly replaced;
   - `02-architecture.md`: the spec's "Redis-backed task queue such as Celery or RQ" becomes a recorded deviation;
   - `06-infrastructure-operations.md`, the runbook, the threat model, the diagrams, `failure-tests.md`, `redis-accounts.md` (superseded) and the todo.

   As built: also the README, `04-security-governance.md`, `05-testing-quality.md`, the case study, ADRs 0001, 0004, 0008, 0009 and 0013 where they described the current system, `api-database-role.md`, `connected-model.md` and the Kubernetes note. History (what was measured or decided with Celery) is kept and marked as such.
6. **Check:**
   - the full suite, failure tests and end-to-end tests;
   - the step 0 measurements again, with the results recorded here.

   The project's deployment moves only when asked: a backup, then `make up`.

Each step is its own commit, and the system works after each one: Celery keeps running until step 2 switches the workers.

## Baseline: Celery on Redis (step 0, 2026-12-15)

Measured with `scripts/measure_queue.py` on the disposable stack (`AURORA_STAGE_LEASE_SECONDS=15`, `AURORA_STUCK_RUN_MINUTES=1`), on this Mac (M1 Pro, Colima), twice. Times come from the database's own timestamps.

| | Run 1 | Run 2 |
|---|---|---|
| 20 digital documents: wait until OCR starts, median / slowest | 0.014 / 0.574 s | 0.012 / 0.811 s |
| … wait between OCR and inference, median / slowest | 0.011 / 0.389 s | 0.011 / 0.169 s |
| … upload to end of inference, median / slowest | 0.366 / 2.577 s | 0.275 / 1.536 s |
| 6 two-page scans: upload to end, median / slowest | 14.5 / 20.6 s | 15.3 / 23.6 s |
| … wait between OCR and inference, median | 0.070 s | 0.073 s |
| OCR worker killed during a 12-page scan: processed after | 87.0 s (2 attempts) | 72.3 s (2 attempts) |
| CPU in 60 s idle: `redis` + `scheduler` | 0.46 + 1.16 s | 0.71 + 1.15 s |
| CPU in 60 s idle: the three workers | 3.62 s | 4.03 s |
| Database connections when idle | 5 | 7 |

The scans wait for each other: two OCR processes read six documents. The recovery is the 15 s lease plus the reconciler's next tick (60 s).

## Result: PostgreSQL (step 6, 2026-12-15)

The same script, settings and machine, on a fresh disposable stack built from commit `738ceff`, twice (`artifacts/queue-postgres-{1,2}.json`; the baseline is in `artifacts/queue-celery-{1,2}.json`).

| | Celery, run 1 / 2 | PostgreSQL, run 1 / 2 |
|---|---|---|
| 20 digital documents: wait until OCR starts, median | 0.014 / 0.012 s | 0.005 / 0.005 s |
| … slowest | 0.574 / 0.811 s | 0.035 / 0.023 s |
| … wait between OCR and inference, median / slowest | 0.011 / 0.389 s, 0.011 / 0.169 s | 0.007 / 0.046 s, 0.008 / 0.018 s |
| … upload to end of inference, median / slowest | 0.366 / 2.577 s, 0.275 / 1.536 s | 0.216 / 1.614 s, 0.207 / 0.328 s |
| 6 two-page scans: upload to end, median / slowest | 14.5 / 20.6 s, 15.3 / 23.6 s | 13.9 / 21.8 s, 13.1 / 19.5 s |
| … wait between OCR and inference, median | 0.070 / 0.073 s | 0.017 / 0.017 s |
| OCR worker killed during a 12-page scan: processed after | 87.0 / 72.3 s | 36.8 / 84.8 s |
| CPU in 60 s idle: the three workers | 3.62 / 4.03 s | 4.87 / 5.05 s |
| … `redis` + `scheduler` | 1.62 / 1.85 s | gone |
| … all containers | 7.90 / 8.88 s | 7.50 / 7.62 s |
| Database connections when idle | 5 / 7 | 12 / 13 |

- **Not slower:** every pipeline time is the same or shorter; the waits between stages are shorter and vary less. Two runs each, on one machine, so small differences say little.
- **Recovery** still takes the lease plus the reconciler's next tick (up to 60 s), so it varies with when the kill falls: 36.8 and 84.8 s now, 87.0 and 72.3 s before.
- **The workers use more CPU when idle** (about 1.0 to 1.3 s more a minute together): each child process polls every 5 s and holds a `LISTEN` connection. Without `redis` and `scheduler`, the whole stack uses less.
- **6 or 7 more idle database connections** (12 and 13 instead of 5 and 7). The plan expected about 8, one `LISTEN` connection per worker process; which connection belongs to which process wasn't checked.
- **Also on this stack:** the browser tests (`npx playwright test` with `AURORA_E2E_BASE_URL=http://localhost:18080`), 8 passed, and `scripts/check-storage-users.sh`, all checks passed. On the commits themselves: the full suite (1375 passed, 3 skipped) and `make failure-test` (15 passed).

### Afterwards: one thread per Tesseract (2026-12-15)

In the public repository's first CI run with these commits, `test_a_worker_that_wakes_up_too_late_is_ignored` failed: after the frozen worker woke up, its old reading and the new attempt read the same 12 pages side by side, and neither finished within 180 s, where one reading alone had taken 32 s in the same run. Each Tesseract used a thread per CPU, so the OCR worker's two processes slowed each other down. This was older than the queue: with Celery the same test took 166 to 175 s in CI. The OCR worker's image now sets `OMP_THREAD_LIMIT=1` ([ADR 0004](../adr/0004-ocr-engine.md#evidence-measured)). The same measurement again, on a fresh disposable stack with the limit (`artifacts/queue-postgres-omp-{1,2}.json`):

| | Without the limit, run 1 / 2 | With it, run 1 / 2 |
|---|---|---|
| 6 two-page scans: upload to end, median / slowest | 13.9 / 21.8 s, 13.1 / 19.5 s | 7.4 / 10.5 s, 6.1 / 8.8 s |
| … all six done after | 23.2 / 21.1 s | 12.8 / 10.2 s |
| … wait until OCR starts, median | 7.1 / 6.8 s | 3.5 / 2.8 s |
| 20 digital documents: upload to end, median | 0.22 / 0.21 s | 0.25 / 0.21 s |
| OCR worker killed during a 12-page scan: processed after | 36.8 / 84.8 s | 44.0 / 35.5 s |

`make failure-test` passed (15), the failing test in 62 s instead of 87 s on this machine.

## Costs and risks

- **Code we own instead of Celery's:** the runner and scheduler, perhaps 300 lines. Celery's pool has years of use; ours has our tests. The failure tests (a frozen process, a killed worker, outages) are the check that it behaves the same.
- **Database load:** each worker process polls every few seconds with an indexed query and holds one `LISTEN` connection. That's about 8 connections more, so step 0 also records the connection count.
- **The database becomes the only way work moves:** if it is down, nothing moves. That is already true, because `begin_stage` needs it.
- **The runner starts its children with `spawn`, not `fork`** (decided in step 2). The plan was `fork`, to keep the parent's loaded code as Celery's prefork pool does. But the parent runs threads (the metrics endpoint, the heartbeat), and forking a process that has threads can deadlock a child on a lock another thread held. With `spawn` a child imports the code itself: a replacement takes a second or two longer to start, and each child holds its own copy of the code.
- **Not a gain in speed by design:** the goal is fewer moving parts. If step 6 shows the pipeline slower by more than 10% than step 0, that is reported before anything is committed.

## Affected files (expected)

- **Removed:** `backend/app/core/queue.py`, `workers/start-prefork.sh`, `workers/{ocr,inference,maintenance}/app.py`, `workers/maintenance/beat.py`, `scripts/check-redis-users.sh`, `tests/failures/test_redis_access.py`.
- **New:** `workers/runner.py`, `app/core/schedule.py`, migrations `0010` (the queue) and `0011` (the schedule), `scripts/measure_queue.py`, ADR 0015, and tests.
- **Changed:**
  - backend: `config.py`, `db_roles.py` (if a grant is missing), `app/workflows/processing/*`, `app/api/deps.py`, `app/api/routers/{documents,system}.py`, `app/cli.py`;
  - workers: `workers/common.py`, `workers/*/tasks.py`, `workers/healthcheck.py`;
  - setup: `docker-compose.yml`, `scripts/init-env.sh`, `.env.example`, `pyproject.toml`, `constraints.txt`, `.github/workflows/ci.yml`, the Prometheus alerts and Grafana dashboard where they name Redis;
  - tests and docs as listed above.
