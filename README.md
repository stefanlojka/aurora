# AURORA

AURORA is an AI document-processing and decision-support platform. It ingests documents, extracts their text, classifies them and pulls out structured fields. It validates those fields with business rules, sends anything uncertain or invalid to a human reviewer, and publishes approved data through an authenticated integration API. Every decision can be traced to its source document, page, processing run, model version and reviewer.

The focus is **operationalizing ML inside a secure, reliable, auditable workflow**: asynchronous workers with leases, retries and a dead-letter state; confidence-based human review; document-level authorization; an append-only audit log; a model registry with quality gates; and reproducible, measured evaluation. Each task uses the simplest method that works; there is no LLM in the loop.

**Try it:** [demo on Hugging Face](https://huggingface.co/spaces/stefanlojka/aurora) (or [full window](https://stefanlojka-aurora.static.hf.space)), with recorded results of eleven synthetic documents; no installation or sign-in.

**In brief:** what works, what was measured and what isn't shown, on one page: [overview](docs/overview.md).

> All data in this repository is **synthetic**. The metrics come from synthetic data unless they name a third-party source (see [evaluation](docs/evaluation/README.md)).

## Quick start

Prerequisites: Docker with Compose v2 (about 4 GB RAM for the containers). `make` is optional; every target is a plain command in the [Makefile](Makefile).

```bash
make env     # creates .env with freshly generated secrets (scripts/init-env.sh)
make up      # builds and starts everything, waits until healthy (first run: ~3-5 min)
make demo    # uploads the sample documents through the API
```

The first start runs a one-shot `init` job. It applies migrations, creates the buckets, seeds the demo users, and trains, evaluates and registers the bootstrap models. It runs no network downloads beyond the image builds.

| What | Where |
|---|---|
| Web UI | https://localhost:8443 (the browser warns until it knows AURORA's certificate authority: [HTTPS](docs/operations/runbook.md#https)) |
| API (OpenAPI / Swagger UI) | https://localhost:8443/api/v1/docs |
| Grafana (user `admin`, password `GRAFANA_ADMIN_PASSWORD` in `.env`) | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| MinIO console | https://localhost:9001 |

All ports bind to `127.0.0.1` only. A `.env` made before 2026-12-13 lacks `AURORA_API_DB_PASSWORD`, `AURORA_INFERENCE_DB_PASSWORD`, `AURORA_MAINTENANCE_DB_PASSWORD`, and one made before 2026-12-11 also `AURORA_OCR_DB_PASSWORD` and the `AURORA_*_S3_SECRET_KEY` values, and `make up` then stops with an error naming the missing one: see the [runbook](docs/operations/runbook.md#start-stop-upgrade).

**Demo users.** The password is `AURORA_DEMO_PASSWORD` in `.env` (`grep DEMO_PASSWORD .env`).

| User | Role | Access groups |
|---|---|---|
| `admin@aurora.example` | admin: users, models, audit, failed runs | all |
| `reviewer@aurora.example` | reviewer | finance, social-services |
| `finance.reviewer@aurora.example` | reviewer | finance |
| `reader@aurora.example` | reader (read-only) | finance |
| `erp-integration@aurora.example` | integration (API key only, no UI login) | finance |

**A five-minute tour**

1. Sign in as the reviewer and open **Review queue**. Every sample waits there, because by default a person approves each document; those without flags say "no flags: confirm and approve".
   - `invoice-invalid-iban.pdf` is flagged because its IBAN fails the checksum.
   - `contract-unseen-layout.pdf` is flagged because it uses an unseen layout, so classification confidence is low.
   - `receipt-bakery-scan.png` is taken for an invoice, with low confidence: the model doesn't know receipts. Change its type to Receipt, and the fields are read by the receipt's rules. The shop's name has one wrong letter ("Lindgarden" for "Lindgården"), with a warning. Once you approve the receipt with the right name, the same shop's next receipt gets it.
   - `receipt-swedish-scan.png` is a Swedish receipt. As a receipt, its short date "26-03-14" is read as 14 March 2026, and its total is the cash amount after rounding, 1 704 kr. Both have a warning.
2. Open a document. The page viewer highlights where each value was found.
3. Confirm or correct the flagged fields, then **Approve**. The **History & audit** tab shows every step: OCR, prediction with model version, validation, routing, and your decisions.
4. As admin, open **Models**.
   - Version 0.9.0 *failed* its quality gates and can't be promoted.
   - Version 1.1.20 is the release model (1.1.1's classifier with extractor `rules-1.22.0`, which also warns when the text a scan brings differs from its picture; OCR reads English and Swedish). Version 1.2.1, also trained on third-party data, is built and installed by hand: `make train-external` where the data has been fetched, then register it (see the runbook). It auto-accepts US government forms as contracts, where the production model sends them to review ([evaluation](docs/evaluation/README.md#third-party-data-medical-certificates-and-applications-slice-3)).
   - Each version links to its evaluation report.
5. Create an API key for `erp-integration` under **Administration → Users & API keys** (**New API key**; it is shown once), then call:
   ```bash
   curl --cacert artifacts/internal-ca.pem -H "X-API-Key: <key>" https://localhost:8443/api/v1/integration/v1/results
   ```
   Only approved results are returned. Systems that keep copies poll `…/integration/v1/changes` instead, which also says when a result is withdrawn ([API](docs/api/README.md#polling-for-changes)).

## Architecture

The core is a **modular monolith** (FastAPI). Two separately deployable **workers** do the heavy lifting: OCR and ML inference. They communicate only through PostgreSQL, which also holds the job queue ([ADR 0015](docs/adr/0015-postgresql-job-queue.md)); a third worker runs maintenance on a timetable. Originals and derived artifacts live in S3-compatible object storage (MinIO).

```
React SPA (nginx) --/api--> FastAPI monolith ---> PostgreSQL (state, job queue, audit)
                                  |                      ^          ^
                                  |          takes OCR stages    takes inference stages
                                  |                      |          |
                                  |                 OCR worker   inference worker
                                  |                      |          |
                                  +--------> MinIO (originals | derived | models)
```

- [Architecture diagrams](docs/architecture/diagrams.md): C4 context and containers, components, processing sequence, deployment, data flow and trust boundaries, data model, state machine.
- [Architecture decision records](docs/adr/README.md)
- [API overview](docs/api/README.md)
- [Threat model](docs/security/threat-model.md)
- [Operations runbook](docs/operations/runbook.md): configuration, health, metrics and alerts, failure handling, backup and restore, retention, known limitations.
- [Evaluation evidence](docs/evaluation/README.md)
- [Case study](docs/case-study.md)

The specification lives in [`docs/01`–`08`](CLAUDE.md#read-the-project-documentation). Each spec document ends with an *Implementation notes* section that links to what was built.

| Area | Implementation |
|---|---|
| Backend | Python 3.14, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic |
| Workers | Own runner (`workers/runner.py`): child processes with soft and hard time limits, taking stages from PostgreSQL; the maintenance worker runs the reconciler and the daily cleanups from the `scheduled_jobs` timetable |
| OCR | Text layer via PDFium when present, otherwise Tesseract 5 with word boxes |
| ML | scikit-learn: TF-IDF + logistic regression, sigmoid-calibrated; rule-based extraction with provenance |
| Storage | PostgreSQL 17 (state, audit, full-text search), MinIO (S3 API) |
| Frontend | React 19, TypeScript, Vite, MUI, TanStack Query |
| Observability | JSON logs with request ids, Prometheus metrics and alerts, Grafana dashboard |
| Quality | pytest (unit, ML, integration against real services), Playwright, Ruff, import-linter, editorconfig-checker, GitHub Actions |

## Development

```bash
make install   # .venv with all extras + frontend packages (needs Python 3.14, Node 24, Tesseract)
make infra     # only PostgreSQL and MinIO
make lint      # ruff, import-linter (architecture boundaries), indentation: 4 spaces, no tabs
make test      # unit, ML and integration tests; integration tests use a separate aurora_test database
make web-test  # browser tests of single screens against a simulated API; needs no running stack
make e2e       # Playwright against the running stack
make failure-test       # kill workers and stop services on a separate, disposable stack; takes about 11 min
make evaluation-check   # retrain and verify docs/evaluation is reproduced
make demo-site          # build the static demo (recorded results of the samples) and show it on http://localhost:4175
```

API with hot reload: `.venv/bin/uvicorn app.main:app --reload`. Web dev server: `cd frontend/web-app && npm run dev` (proxies `/api` to `:8000`).

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs:

- lint and architecture rules
- migrations (apply, drift check, downgrade)
- all tests against real PostgreSQL, MinIO and Tesseract
- model quality gates, plus a check that the documented evaluation is reproduced
- frontend build, and its screens and the static demo in a browser against a simulated API
- image builds with per-image import checks
- the full compose stack with Playwright
- failure tests: workers killed or frozen, and PostgreSQL (also the queue) or MinIO stopped, on a disposable stack

A second workflow ([`.github/workflows/audit.yml`](.github/workflows/audit.yml)) checks the locked Python and npm dependencies for known vulnerabilities, on every push and every Monday. CI also scans the built images with Trivy; actions are pinned by commit SHA, and Dependabot proposes updates ([testing](docs/05-testing-quality.md#implementation-notes)).

## Repository layout

```
backend/app/        modular monolith: api, identity, documents, workflows, mlops, audit, core
workers/            runner and jobs: ocr, inference, maintenance (reconciler, retention)
ml/                 independent ML library: preprocessing (OCR), classification, extraction,
                    datasets (synthetic generator), training, evaluation
frontend/web-app/   React SPA + Playwright tests; demo/ is the static public demo (ADR 0016)
infrastructure/     Dockerfiles, nginx, Prometheus rules, Grafana dashboards
samples/            deterministic synthetic sample documents (scripts/generate_samples.py)
docs/               specification, ADRs, architecture, operations, evaluation evidence
scripts/            bootstrap, env generation, backup/restore, evaluation export/check, demo
tests/              unit, ml, integration
```

## Known limitations

The measured results are summarized here; details are in [evaluation](docs/evaluation/README.md) and the [runbook](docs/operations/runbook.md#known-limitations).

- **Built on synthetic data, and much weaker on real documents.** On 500 real invoice-like documents in layouts it didn't know, 27% of the labelled values are right, 61% are missing, and 4.6% are wrong without a mark, mostly totals ([result](docs/evaluation/external-docile.md#result-2026-12-22-measured-once)). All 500 go to review, so a person sees each one, but nothing points to those wrong values.
- **Reviewers confirm many values that are right.** On synthetic documents with known layouts, 24% are flagged, and on more than a quarter of those nothing is wrong. Dates that could be day first or month first cause nearly all of that ([report](docs/evaluation/review-load-1.1.20.md), [plan](docs/evaluation/unnecessary-reviews.md)). Documents with a layout the model hasn't seen go to review because of their type, which is intended: it's often wrong there.
- **No layout-aware extraction model** is used. A light learned extractor and LiLT were tried on forms they hadn't seen and stopped in development: too many wrong values, then too few right ones ([result](docs/evaluation/layout-extractor.md)). Two fine-tuned transformer classifiers were compared with the TF-IDF model and not adopted; a follow-up with a better calibration failed too ([result](docs/evaluation/README.md#transformer-comparison-pre-registered)).
- **Passwords without a second factor.** AURORA can be connected to a company's own sign-in, which brings one, but this hasn't been tried with a real provider yet ([details](docs/security/company-sign-in.md)).
- **Single-node Docker Compose.** No Kubernetes manifests, because there is no concrete need yet ([ADR 0001](docs/adr/0001-modular-monolith-and-workers.md)).

## License

[MIT](LICENSE), except the word list in `ml/extraction/dictionary/`: it is derived from Tesseract's language data and stays under the Apache License 2.0 ([notice](ml/extraction/dictionary/NOTICE)). The datasets used for training and evaluation aren't part of this repository and keep their own licenses, listed in [ADR 0011](docs/adr/0011-external-data-sources.md). A release archive of a model trained on third-party data contains a `NOTICE.md` crediting the datasets it was trained on.
