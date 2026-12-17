# Infrastructure and Operations

## 1. Development and deployment approach

Start with Docker Compose for a reproducible local environment.
Introduce Kubernetes only after the application works and there is a
concrete deployment or scaling reason.

The local environment should include the API, frontend, PostgreSQL,
object storage, queue/broker and required workers.

## 2. Configuration

-   Keep configuration environment-specific.
-   Provide a documented `.env.example` with safe placeholder values.
-   Never commit credentials or secrets.
-   Validate required configuration at startup.
-   Document development, test and demo profiles.

## 3. Observability

Implement structured logs and basic metrics for: - API request volume
and latency - Queue depth and job age - Processing duration by stage -
Success/failure counts - OCR and inference latency - Model version
usage - Human review volume - Worker health

Prometheus and Grafana are proposed for metrics and dashboards where
practical.

Do not log raw document contents or unnecessary personal data.

## 4. Reliability

-   Use bounded retries with backoff.
-   Make jobs idempotent.
-   Define explicit processing states.
-   Record terminal failures and provide a way to inspect them.
-   Use timeouts for external dependencies and model inference.
-   Expose health and readiness endpoints.
-   Ensure workers can restart without corrupting workflow state.

## 5. Storage and recovery

-   Store original documents separately from derived OCR and ML
    artifacts.
-   Keep metadata and workflow state in PostgreSQL.
-   Document backup and restore procedures.
-   Define retention and deletion behavior.
-   Ensure deletion policies cover originals and derived artifacts where
    required.

## 6. Deployment documentation

Document: - Prerequisites - Environment configuration - Startup and
shutdown commands - Database migrations - Demo data loading - Health
checks - Logs and metrics - Backup/restore basics - Known limitations

## 7. Optional Kubernetes extension

Only after a working Docker Compose deployment: - Define deployments and
services for API and workers. - Configure resource requests/limits. -
Separate configuration and secrets. - Add readiness/liveness probes. -
Document persistent storage needs. - Explain why Kubernetes is justified
for the deployment scenario.

## Implementation notes

The operations guide is in [operations/runbook.md](operations/runbook.md). It covers every topic in §6, including **Known limitations**.

- **Compose (§1).** The stack consists of:
  - `api`, `web`, `worker-ocr`, `worker-inference`, `worker-maintenance`, `backup`
  - `postgres`, `minio`; PostgreSQL is also the queue, so there is no separate broker ([ADR 0015](adr/0015-postgresql-job-queue.md); `redis` and `scheduler` until 2026-12-15)
  - `prometheus`, `grafana`
  - a one-shot `init` job (migrations, buckets, demo users, bootstrap models)
  - optionally `mlflow` (`--profile mlops`)

  PostgreSQL, MinIO, the API, the workers and the backup service have compose health checks, and `make up` waits for them. Workers are also monitored through heartbeat metrics and the `AuroraWorkerHeartbeatStale` alert.
- **Web app delivery.** nginx compresses the scripts, but not the API's answers (the size of a compressed answer can give away parts of its content). Each page's code is a separate file whose name changes with its content. A browser tab opened before an update may ask for a file that no longer exists; the page then says so and offers to load again.
- **Configuration (§2).**
  - `.env.example` holds placeholders only, and `make env` generates random secrets.
  - Settings are validated at startup.
  - The development, test, demo and production profiles are documented in the runbook.
- **Observability (§3).**
  - Every metric listed is exported: see the runbook's metric table.
  - A Grafana dashboard is provisioned.
  - Twelve Prometheus alert rules are defined. Grafana emails them once a mail server is set in `.env` ([runbook](operations/runbook.md#alert-emails)); `scripts/watch-host.sh` monitors Docker, Web, Prometheus and Grafana from the host, while nothing outside the host notices when the host itself stops.
- **Reliability (§4)** is covered by [ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md):
  - leases, fencing, bounded backoff, a dead-letter state with reprocessing, a reconciler, and live/ready endpoints;
  - jobs are enqueued in the same transaction as the state that makes them ready, so none is lost between a commit and a message ([ADR 0015](adr/0015-postgresql-job-queue.md));
  - recovery from a real worker hang was observed in practice.
  - **Timeouts (§4) are enforced.** Each worker runs its jobs in child processes under `workers/runner.py`, which enforces the time limits ([ADR 0015](adr/0015-postgresql-job-queue.md)). Tesseract has a per-page timeout (`AURORA_OCR_TIMEOUT_SECONDS`, 120 s). A whole OCR task has a soft limit (`AURORA_OCR_TASK_TIMEOUT_SECONDS`, 600 s) and an inference task one too (`AURORA_INFERENCE_TIMEOUT_SECONDS`, 60 s); a task that does not react is killed 60 s later. A killed attempt's lease lapses and the reconciler retries it ([ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md#consequences)). Storage clients have connection and read timeouts, and database statements a statement timeout (`AURORA_DB_STATEMENT_TIMEOUT_MS`).
- **Storage and recovery (§5).**
  - Originals and derived artifacts are kept in separate buckets.
  - Backup and restore are scripted (`make backup`, `scripts/restore.sh`). Backups are encrypted and made daily once a key exists, and CI restores one into an empty system.
  - Retention runs daily at 03:00 UTC on the maintenance worker (`AURORA_RETENTION_DAYS`, default 365; 0 turns it off; [ADR 0014](adr/0014-scheduled-retention-and-maintenance-worker.md)). Page images of replaced runs are deleted after `AURORA_OLD_RUN_FILES_DAYS` (default 30), and files of failed uploads within about a day.
- **Kubernetes (§7).** Not implemented, and `infrastructure/kubernetes/` is empty on purpose. The demo runs on one host, and no scaling or availability requirement yet justifies an orchestrator. Workers already scale horizontally (`--scale`), and the services hold no local state, so moving to Kubernetes would be a packaging change rather than an architectural one.
