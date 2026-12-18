# Software Architecture

## 1. Architectural goals

AURORA should demonstrate: - Clear separation of business capabilities
and ML processing. - Secure document and data handling. - Asynchronous
processing for long-running tasks. - Reliable retries and failure
handling. - Traceability of predictions and human decisions. -
Maintainable architecture suitable for a solo-developed project.

## 2. Architectural style

Use a **modular monolith for core business capabilities**, with
separately deployable asynchronous OCR and ML workers.

Do not split every module into a microservice. Keep clear module
boundaries and extract services only when there is a concrete
operational or scaling reason.

## 3. Logical components

-   **React web application:** dashboards, document review and
    administration.
-   **FastAPI application:** REST API, authentication integration,
    business logic and workflow orchestration.
-   **Identity/authorization module:** users, roles and access checks.
-   **Document module:** metadata, file references and processing state.
-   **Workflow module:** processing stages, validation and review
    decisions.
-   **Audit module:** traceable security and business events.
-   **PostgreSQL:** metadata, workflow state and audit records.
-   **Object storage:** original documents and derived artifacts.
-   **Message broker/task queue:** asynchronous work dispatch.
-   **OCR worker:** text and layout extraction.
-   **ML inference worker:** classification and field extraction.
-   **Validation engine:** deterministic business rules.
-   **ML training/evaluation pipeline:** reproducible model development
    and evaluation.
-   **Observability:** logs, metrics, health and operational dashboards.

## 4. Processing flow

1.  API validates an upload, stores the original document and creates a
    database record.
2.  API enqueues a processing job and returns a document/job identifier.
3.  Workers claim jobs and process each stage asynchronously.
4.  Each stage persists its status and output.
5.  Retries are bounded; terminal failures are recorded in an explicit
    failed/dead-letter state.
6.  Processing operations are idempotent to prevent duplicate side
    effects.
7.  The UI obtains status through polling or server-sent events.
8.  Human review decisions are persisted with actor, timestamp and
    before/after values.
9.  Approved results become available through an authenticated
    integration API.

## 5. Suggested technology stack

  -----------------------------------------------------------------------
  Area                                Technology
  ----------------------------------- -----------------------------------
  Frontend                            React, TypeScript, Vite, Material
                                      UI

  Backend                             Python, FastAPI, Pydantic

  ML                                  PyTorch, Hugging Face, scikit-learn

  OCR                                 PaddleOCR or Tesseract; compare
                                      before choosing

  Database                            PostgreSQL

  Object storage                      MinIO locally; S3-compatible
                                      interface

  Queue/cache                         Redis-backed task queue such as
                                      Celery or RQ

  ML lifecycle                        MLflow; DVC if dataset versioning
                                      warrants it

  Containers                          Docker, Docker Compose

  Testing                             pytest, API/integration tests,
                                      Playwright

  Observability                       Structured logs, Prometheus and
                                      Grafana where practical

  API contracts                       OpenAPI
  -----------------------------------------------------------------------

These are proposed choices, not immutable requirements. Record
meaningful changes in ADRs.

## 6. Repository structure

``` text
aurora/
├── CLAUDE.md
├── frontend/
│   └── web-app/
├── backend/
│   └── app/
│       ├── api/
│       ├── identity/
│       ├── documents/
│       ├── workflows/
│       └── audit/
├── workers/
│   ├── ocr/
│   └── inference/
├── ml/
│   ├── preprocessing/
│   ├── classification/
│   ├── extraction/
│   ├── evaluation/
│   └── training/
├── infrastructure/
│   ├── docker/
│   ├── monitoring/
│   └── kubernetes/       # optional later
├── tests/
├── docs/
│   ├── adr/
│   └── ...
└── docker-compose.yml
```

Adjust this structure as implementation evolves. Avoid creating separate
deployable services without a clear reason.

## 7. Key architectural principles

-   Keep original documents immutable; store derived artifacts
    separately.
-   Store metadata and workflow state in PostgreSQL, binary documents in
    object storage.
-   Use explicit processing states and transitions.
-   Make job handlers idempotent.
-   Use bounded retries, timeouts and explicit terminal failure states.
-   Keep model inference behind a stable internal interface.
-   Version models and record the version used for every prediction.
-   Enforce authorization at API and data-access boundaries.
-   Keep model training separate from latency-sensitive inference.
-   Make external integrations explicit and versioned.

## 8. Architecture diagrams to maintain

Create and update: - C4 system context diagram - C4 container diagram -
Component diagram for the backend/workflow - Document processing
sequence diagram - Deployment diagram - Data-flow diagram, including
trust boundaries

Diagrams must reflect the implementation rather than an aspirational
design that was never built.

## Implementation notes

The diagrams are maintained in [architecture/diagrams.md](architecture/diagrams.md), and the decisions in the [ADRs](adr/README.md). How the implementation relates to this specification:

- **Style.** A FastAPI modular monolith (`backend/app`: `api`, `workflows`, `mlops`, `documents`, `identity`, `audit`, `core`) and three workers (`workers/ocr`, `workers/inference`, `workers/maintenance`, each a parent and child processes under `workers/runner.py`) that deploy separately. `ml/` is a standalone library. Module boundaries are enforced by eight import-linter contracts in CI ([ADR 0001](adr/0001-modular-monolith-and-workers.md)).
- **Components beyond §3.** `mlops` (model registry) is its own module; the `worker-maintenance` container runs recovery (every 60 s) and the cleanups (daily: retention, files of replaced runs, failed uploads) on its own timetable in the `scheduled_jobs` table ([ADR 0014](adr/0014-scheduled-retention-and-maintenance-worker.md), [ADR 0015](adr/0015-postgresql-job-queue.md)).
- **Stack: chosen against the proposal in §5.**

  | Area | Built with | Note |
  |---|---|---|
  | Frontend | React 19, TypeScript, Vite, MUI, TanStack Query | served by nginx (unprivileged) |
  | Backend | Python 3.14, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic | |
  | ML | scikit-learn; rule-based extraction | **PyTorch and Hugging Face are not used in the running system**: two transformers were compared offline and not adopted ([ADR 0005](adr/0005-classification-and-extraction-baselines.md)) |
  | OCR | PDFium text layer, then Tesseract 5 | **PaddleOCR was not adopted**: its comparison was stopped before accuracy was measured ([ADR 0004](adr/0004-ocr-engine.md), [reasons](evaluation/ocr-engines.md#stopped-2026-12-18-tesseract-stays)) |
  | Database | PostgreSQL 17, including full-text search | |
  | Object storage | MinIO (Chainguard build, digest-pinned) via the S3 API | [ADR 0003](adr/0003-postgresql-and-object-storage.md) |
  | Queue | **PostgreSQL, not a Redis-backed queue** (a deviation from §5): the stage table, taken with `SKIP LOCKED`, woken by `LISTEN`/`NOTIFY`. Celery on Redis 8 until 2026-12-15 | [ADR 0015](adr/0015-postgresql-job-queue.md): the database already held every job's state, so Redis only carried wake-up messages, at the cost of two services, six secrets and a gap between commit and message |
  | ML lifecycle | own registry in PostgreSQL and S3; MLflow optional (`--profile mlops`); no DVC | [ADR 0006](adr/0006-model-registry-and-reproducible-evaluation.md) |
  | Observability | JSON logs, Prometheus, Grafana | |
  | Testing | pytest, Playwright, GitHub Actions | |

- **Repository structure** follows §6, with these additions:
  - `backend/app/mlops` and `backend/app/core`
  - `ml/datasets` (synthetic data generator)
  - `samples/` (synthetic demo documents)
  - `scripts/` (bootstrap, evaluation export and check, backup and restore)
  - `docs/{architecture,api,security,operations,evaluation}`

  Browser tests live in `frontend/web-app/e2e`. `infrastructure/kubernetes/` is intentionally empty (see [06 implementation notes](06-infrastructure-operations.md#implementation-notes)).
- **Principles in §7** map to the implementation as follows:
  - Immutable originals: written once to the `originals` bucket under a content hash.
  - Explicit states: `app/workflows/states.py`, with transition tests.
  - Idempotent, fenced handlers and bounded retries: [ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md).
  - A stable inference contract: `app/workflows/contracts.py`.
  - Model version recorded on every prediction.
  - Authorization in the data-access layer: [ADR 0008](adr/0008-authentication-and-document-authorization.md).
  - A versioned integration API: `/api/v1/integration/v1`.
