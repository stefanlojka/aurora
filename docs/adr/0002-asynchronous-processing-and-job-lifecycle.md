# ADR 0002: Asynchronous processing with database-owned job state

- **Status:** accepted (2026-12-09); revised the same day: the OCR worker moved from the threads pool to prefork (see Alternatives and Consequences). **Partly replaced on 2026-12-15 by [ADR 0015](0015-postgresql-job-queue.md):** the queue is now the stage table, so Redis, Celery, its prefork pool and dispatching after commit are gone. The job state, leases, fencing, retries, waiting for storage, dead-lettering and the reconciler's lease recovery below still hold. Read the Celery parts as history.
- **Related:** [ADR 0001](0001-modular-monolith-and-workers.md), [runbook: failure handling](../operations/runbook.md#failure-handling-how-the-pipeline-recovers-by-itself)

## Context

Processing has two stages (OCR, then inference). Each takes from milliseconds to minutes. Workers can crash, messages can be lost or delivered twice, and a document must never be processed into an inconsistent state or stay stuck invisibly. Every transition must be auditable.

## Decision

As decided on 2026-12-09. Since [ADR 0015](0015-postgresql-job-queue.md): stages are enqueued in the same transaction instead of dispatched after the commit; `workers/runner.py` enforces the soft and hard time limits (`StageTimeLimit` instead of `SoftTimeLimitExceeded`); there is no Redis to sign in to.

- **PostgreSQL is the source of truth.** Each `processing_run` has one `stage_executions` row per stage, holding status, attempt count, lease (`locked_until`) and last error. **Redis/Celery is only a wake-up signal.** Messages carry nothing but a run id.
- **Dispatch after commit.** The API and workers commit state first, then publish. A failed publish is logged, not raised.
- **Reconciler** (Celery beat, every 60 s; run by the maintenance worker since [ADR 0014](0014-scheduled-retention-and-maintenance-worker.md)) recovers lost work:
  - stages with expired leases are re-dispatched;
  - stages left `pending` for too long are re-sent;
  - expired leases on the final attempt go to `FAILED`.
- **Lease plus fencing.** `begin_stage` locks the row, increments `attempts` and sets a 300 s lease. `complete_*` and `fail_stage` apply only if the attempt number still matches, so a late result from an abandoned attempt is discarded. While work runs, a background thread renews the lease every 100 s. Renewal stops after `stage_max_runtime_seconds` (900 s), so hung work eventually loses its lease.
- **Heavy work outside transactions.** Workers hold short transactions only: begin, complete and fail.
- **Bounded retries.** Errors are classified as retryable (storage, timeouts, model temporarily unavailable) or permanent (no text, corrupt input, model integrity failure). Retries use a backoff of 5 s · 2^(n−1), capped at 300 s, for at most 3 attempts. After that the document goes to `FAILED`, the **dead-letter state**, visible under *Admin → Failed runs* and reprocessable.
- **Waiting for object storage** (added 2026-12-13). Three attempts take about 15 s, so a short storage outage used to fail every document a worker picked up. A stage that can't reach storage now keeps trying with the same backoff, for up to `AURORA_STORAGE_OUTAGE_WAIT_MINUTES` (60) after storage first failed it, and then fails.
  - Only a refused or lost connection, a timeout or a temporary server error (500, 502, 503, 504) counts. A missing object or a refused login still fails after three attempts, because waiting doesn't help.
  - Each waiting attempt raises the stage's `max_attempts` by one instead of not being counted, because `attempts` is the fencing token and must keep rising. `stage_executions.waiting_since` holds the start of the outage.
  - Inference waits too. Before, it went on without the OCR artifact when storage was down, so the result had no boxes and the checks on uncertain words and positions were skipped. It still does that when the artifact is really missing.
- Celery runs with `acks_late`, `reject_on_worker_lost` and prefetch 1. The **OCR and inference workers both use the prefork pool** (`workers/start-prefork.sh`): each task runs in a child process under enforced time limits. Each task type has a whole-task budget (`AURORA_OCR_TASK_TIMEOUT_SECONDS`, `AURORA_INFERENCE_TIMEOUT_SECONDS`) as a Celery soft limit; the child is killed `TASK_KILL_GRACE_SECONDS` (60 s) later if it does not react. Startup validation requires every kill time to come before the lease stops renewing.
- **Workers take jobs from Redis, but no commands** (2026-12-13, [plan](../security/redis-accounts.md)). Celery's remote control would obey anyone who can sign in to Redis, and AURORA doesn't use it, so it is off, and so are the status messages between workers. `celery inspect` and `celery control` therefore get no answer. Each service also has its own Redis user, limited to its queues, and each worker keeps its open messages under its own service name ([ADR 0013](0013-deployment-hardening-and-supply-chain.md)).
- **OCR time limits:** a soft limit of `AURORA_OCR_TASK_TIMEOUT_SECONDS` (600 s, the whole document, separate from Tesseract's 120 s per-page timeout) raises `SoftTimeLimitExceeded` inside the task, which takes the normal retryable-failure path. If the child does not react, it is killed 60 s later. Settings validation requires the kill to come before `stage_max_runtime_seconds`, so a killed attempt's lease always lapses after it.
- **The UI polls** for status. No SSE or WebSockets.

## Alternatives considered

- **Transactional outbox table plus relay:** gives exactly-once publish, but adds a relay process. The reconciler gives the same eventual guarantee with less machinery, because handlers are idempotent and fenced.
- **PostgreSQL as the queue** (`SELECT … FOR UPDATE SKIP LOCKED` polling): one less service. However, Celery provides routing, countdown retries and beat scheduling, and the documentation suggests a Redis-backed queue.
- **RQ:** simpler than Celery, but it has no built-in periodic scheduling or per-queue routing.
- **Threads pool for both workers** (the original choice, revised the same day). Cheap, but it caused two problems: PDFium is not thread-safe (heap corruption, hung threads), and Celery's time limits are inert in the threads pool, so a hung task was never killed. The OCR worker moved to prefork: its processes are small (no model is loaded), so one per concurrent task costs little. The inference worker moved to prefork afterwards, for the same reason: without it its timeout was never enforced. Each child keeps its own copy of the model (a small scikit-learn pipeline), loaded on the child's first task, so memory grows with concurrency.
- **Killable subprocesses inside a threaded worker:** would give the same isolation for the risky calls only. Prefork gives it to every OCR task with no custom code.
- **Server-sent events:** nicer UX, but needs a pub/sub path from workers to the API. Polling every few seconds is adequate at this scale.

## Consequences

- Recovery is automatic and observable. During development, a real defect (PDFium not thread-safe) hung OCR threads. The leases expired, the reconciler retried, the final attempt dead-lettered the documents, and after the fix they were reprocessed. This is the path this ADR was designed for.
- Each OCR task has its own process, so PDFium's thread-safety problem and a crash or heap corruption in a native parser are contained to one task. The library still keeps a process-wide lock for callers that use threads (the API's upload validation, tests).
- Recovery latency is bounded by the lease (≤ 300 s after a worker death) and the stale-pending window (10 min).
- **Both workers enforce their time limits.** Celery implements task time limits only in the prefork pool, which is why the pool is part of the design. A hung task is interrupted by the soft limit (retryable) or killed by the hard limit; its lease then lapses and the reconciler retries it. A late result from a task that outlived its lease is still discarded by the attempt fence.
- **Prefork needs per-process care.** A database engine or S3 client created before the fork must not be shared with the children, so each child resets them on start (`workers.common.reset_inherited_resources`). Counters incremented in children are only visible to the worker's metrics endpoint through `prometheus_client` multiprocess mode (`PROMETHEUS_MULTIPROC_DIR`, set and wiped by `workers/start-prefork.sh`). A child's metric files stay until the container restarts.
- **Verified on the running stack** (not in CI):
  - A 1 s task budget on a scanned PDF raised `SoftTimeLimitExceeded` in each of three attempts, with backoff, and ended in `FAILED`. After restoring the normal limits, reprocessing succeeded.
  - With the soft-limit signal blocked in the task, to simulate a native call that never returns, the hard limit killed the child with SIGKILL. The reconciler re-dispatched the stage about 40 s later (15 s lease plus the next 60 s reconcile tick), and the document completed.
  - Limits in that experiment were shortened (soft 2 s, kill at 6 s). The production limits are 600 s and 660 s.
  - The same two experiments for the inference worker, with a hung `predict` injected into a one-off worker: the soft limit failed three attempts with backoff and the document ended in `FAILED` with `SoftTimeLimitExceeded` recorded (reprocessing then succeeded); with the signal blocked the child was killed with SIGKILL at the hard limit and the stage then completed on attempt 2 after the reconciler re-dispatched it. The reconcile tick only ran once the real inference worker was back (the one-off consumed only the `inference` queue), so that run does not measure the recovery latency. Limits were shortened here too (soft 2 s, kill at 6 s). The production limits are 60 s and 120 s.
  - After switching the inference worker to prefork, a burst of 9 documents settled in 5.8 s, and the worker's metrics endpoint showed all 9 inference outcomes and a single heartbeat series, aggregated from the children.
- **A hard kill takes the Tesseract subprocess with it** (changed 2026-12-11). On Linux, Tesseract starts under `setpriv --pdeathsig KILL`, so the kernel kills it when the worker child that started it dies. `init: true` reaps what is left. `tests/ml/test_ocr_defaults.py` kills a worker process during a (fake) Tesseract run and checks that it dies; the test only runs on Linux, so CI runs it and macOS skips it. Elsewhere Tesseract still runs until it finishes by itself.
- Integration tests cover:
  - duplicate delivery
  - stale results
  - lease renewal fencing
  - the maximum-runtime cutoff
  - retry scheduling and dead-lettering through the real worker wrapper
