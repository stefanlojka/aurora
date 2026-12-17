# ADR 0001: Modular monolith with separately deployable OCR and inference workers

- **Status:** accepted (2026-12-09); on 2026-12-13 the `workflows` module was divided into parts with import rules of their own
- **Related:** [diagrams §2–3](../architecture/diagrams.md), [ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md)

## Context

AURORA has several business capabilities: identity, documents, workflow and review, the model registry and audit. They share one database, one consistency model and one team (a single developer). Two workloads are different in kind:

- OCR is CPU-heavy, parses untrusted files and is slow (seconds per page).
- Inference needs ML libraries and a loaded model.

Neither should run in the request path, and neither should force its dependencies on the API.

## Decision

1. **One FastAPI application** (`backend/app`) holds every business capability as a module: `api`, `workflows`, `mlops`, `documents`, `identity`, `audit`, `core`. The modules call each other only downward through service functions. import-linter enforces this layering in CI.
2. **Separately deployable workers** (Celery workers until 2026-12-15; since then they take work from PostgreSQL under `workers/runner.py`, [ADR 0015](0015-postgresql-job-queue.md)):
   - `workers/ocr`: PDFium and Tesseract.
   - `workers/inference`: scikit-learn and the rule-based extractor.
   - `workers/maintenance`: scheduled recovery, retention and cleanup jobs ([ADR 0014](0014-scheduled-retention-and-maintenance-worker.md), [ADR 0015](0015-postgresql-job-queue.md); the reconciler originally lived in `workers/inference`).
   - `workers/backup`: daily `age`-encrypted backups using read-only accounts.

   Each has its own image with only the dependencies it needs, selected through `pyproject` extras `ocr`, `inference`, `backup` and `api`.
3. **`ml/` is an independent library.** It imports nothing from `app` or `workers`, and the API never imports `ml`, so it never loads a model. Workers combine the two. They reuse the `app.workflows.processing` service for every state change, so state rules live in exactly one place.
4. **No Kubernetes and no more services** (no separate search engine, model server or identity provider) until there is a concrete need.

## Alternatives considered

- **Microservices per capability:** independent deployability, but distributed transactions, duplicated authorization and far more operational surface. That doesn't pay off for one team and one database.
- **Everything in the API process** (background tasks or a thread pool): the simplest option, but OCR would compete with request handling. The API image would carry Tesseract and ML libraries, and a crash while parsing a hostile PDF would take the API down.
- **One worker for OCR and inference:** fewer containers, but the two can't scale independently, and the OCR attack surface would sit next to the model.

## Consequences

- Workers depend on `app` (models, processing service, config). A schema change therefore means deploying the API and workers together. Compose does this, and the one-shot `init` job runs migrations first.
- The API runs as one process by default. Since 2026-12-14 it can run as several (`AURORA_API_PROCESSES`), each with its own processor core. Before, it couldn't, because Prometheus client counters are per process; they are now kept in files that the processes share, as in the workers. On one core, more processes were no faster ([measured](../operations/runbook.md#metrics-dashboard-alerts)).
- The API's code is synchronous and runs in threads. Each process lets in only as many requests as it has database connections, because a request holds its connection while it waits for a thread (`database_turn` in `app/api/deps.py`).
- The boundaries are testable: eight import-linter contracts run in CI, three of them inside `workflows`. One keeps the API and the sign-in code out of the workers, whose images lack the packages for them. That module stays one module, because its parts (processing, review, retention and the read side) share tables and transactions ([the split](../architecture/workflows-split.md)). Workers can scale independently, for example `docker compose up --scale worker-ocr=3`.
- Per-image import smoke tests in CI catch missing dependencies. Two bugs of this kind occurred during development: the bootstrap image lacked auth libraries, and the inference image imported Pillow via the upload validator.
