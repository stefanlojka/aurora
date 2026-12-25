# Architecture

A modular monolith with separate workers. They communicate only through PostgreSQL, which also holds the job queue.

```mermaid
flowchart LR
    user[Browser] -->|HTTPS| web[nginx + React app]
    client[Integration client] -->|HTTPS| web
    web --> api[FastAPI application]
    api --> db[(PostgreSQL: data, queue, audit)]
    api --> s3[(MinIO: originals, derived, models)]
    ocr[worker-ocr] --> db & s3
    inf[worker-inference] --> db & s3
    mnt[worker-maintenance] --> db & s3
    bak[backup] --> db & s3
    sug[worker-suggestions, optional] --> db
    sug -.->|only when a reviewer asks| llm[Language model you connect]
    prom[Prometheus + Grafana] --> api & ocr & inf & mnt & bak
```

| Part | Built with |
|---|---|
| Web app (`frontend/web-app`) | React 19, TypeScript, Vite, MUI, TanStack Query |
| Application (`backend/app`: `api`, `workflows`, `mlops`, `documents`, `identity`, `audit`, `core`) | Python 3.14, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic |
| Workers (`workers/ocr`, `inference`, `maintenance`, `backup`, `suggestions`) | Child processes under `workers/runner.py`, which enforces time limits |
| Models and rules (`ml/`) | scikit-learn, rules, PDFium, Tesseract 5. Imports nothing from `app` or `workers` |
| Storage | PostgreSQL 17, MinIO through the S3 API |

Eight import-linter contracts enforce the module boundaries in CI. The API never imports `ml`.

## Processing

1. The API checks an upload in a separate, locked-down process, stores the original, and queues the work in the same transaction as the document's record.
2. The OCR worker uses the PDF's text layer or Tesseract, and stores page text, word boxes and page images.
3. The inference worker classifies, extracts and validates, then routes: flagged for review, or ready for approval.
4. A person decides. Approval publishes the result; a later rejection or deletion withdraws it.

Rules that hold everywhere:

- **Originals never change.** Derived files are stored separately, per run.
- **States and transitions are explicit** (`app/workflows/states.py`).
- **A stage is leased and fenced.** A late result from an old attempt is discarded, so a job delivered twice counts once.
- **Retries are bounded.** After that the document is `FAILED` and can be reprocessed.
- **Every prediction records** its document, page, text span, run, model version, confidence, validation and decisions.
- **Access is checked in the database query,** not afterwards.

**Changing the type.** While a document waits for review, the values the other types' rules would read are kept, so a new type fills its fields. They are deleted once the document is decided.

**Suggestions** from a [language model you connect](ai-ml.md#connecting-a-language-model) are a question beside the processing, not a stage of it: a failure changes nothing about the document. They are kept apart from the field values and deleted once the document is decided.

**Search** is PostgreSQL full-text search over page texts, field values and file names. It finds word forms, ignores accents and applies the access filter.
