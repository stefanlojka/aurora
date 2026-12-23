# Architecture as implemented

These diagrams describe the code in this repository, not a target design. The written specification is in [02-architecture.md](../02-architecture.md), and the reasons behind each decision are in the [ADRs](../adr/README.md). If code and diagram disagree, the diagram is wrong: fix it in the same change.

## 1. System context (C4 level 1)

```mermaid
flowchart LR
    reviewer([Case handler / reviewer<br/>reviews flagged results])
    reader([Reader<br/>read-only access])
    admin([Administrator<br/>users, models, operations])
    erp[[ERP / case-management system<br/>integration client]]
    aurora{{AURORA<br/>document processing and decision support}}
    ops([Operator<br/>dashboards and alerts])

    reviewer -- "upload, review, approve (browser)" --> aurora
    reader -- "search, view (browser)" --> aurora
    admin -- "manage users, promote/roll back models" --> aurora
    erp -- "submit documents, fetch approved results<br/>(REST + API key)" --> aurora
    ops -- "Grafana / Prometheus" --> aurora
```

There are no outbound calls for document processing: no SaaS OCR and no hosted LLM ([ADR 0009](../adr/0009-self-hosted-inference.md)). Optional OIDC sign-in (`api`) and optional SMTP alert emails (`grafana`) are the only runtime outbound connections.

## 2. Containers (C4 level 2)

```mermaid
flowchart TB
    subgraph browser[Browser]
        spa[React SPA<br/>TypeScript, MUI]
    end
    subgraph compose[Docker Compose network]
        web[web<br/>nginx: static SPA + /api proxy]
        api[api<br/>FastAPI modular monolith]
        ocr[worker-ocr<br/>takes ocr stages<br/>PDFium + Tesseract]
        inf[worker-inference<br/>takes inference stages<br/>scikit-learn + rules]
        mnt[worker-maintenance<br/>timetable in scheduled_jobs:<br/>reconcile every 60 s,<br/>purge daily 03:00 UTC,<br/>old run files 03:30 UTC,<br/>failed uploads 03:45 UTC]
        bak[backup<br/>one encrypted file a day,<br/>read-only accounts]
        init[init, one-shot<br/>migrations, buckets, demo users,<br/>train + register bootstrap model]
        pg[(PostgreSQL 17<br/>state, job queue, audit,<br/>full-text index)]
        minio[(MinIO, S3 API<br/>originals, derived, models)]
        prom[Prometheus + alert rules]
        graf[Grafana dashboard]
    end
    erp[[Integration client]]
    files[(Backup folder<br/>on the host)]

    spa -- HTTPS/JSON --> web
    bak -- pg_dump --> pg
    bak -- "read every object" --> minio
    bak -- "age, public key only" --> files
    web -- "/api/* (HTTPS)" --> api
    erp -- "X-API-Key (HTTPS :8443)" --> web
    api -- "SQL; queues OCR in the upload's transaction" --> pg
    api -- "S3: put original, get page images" --> minio
    ocr -- "LISTEN, take a stage (SKIP LOCKED);<br/>short transactions: begin, complete, fail;<br/>queues inference on completion" --> pg
    ocr -- "get original, put pages + ocr.json" --> minio
    inf -- "LISTEN, take a stage; short transactions" --> pg
    inf -- "get ocr.json, get model (sha256-verified)" --> minio
    mnt -- "take a due job; short transactions" --> pg
    mnt -- "list + delete expired documents' files" --> minio
    init --> pg
    init --> minio
    prom -- "scrape /metrics (HTTPS)" --> api
    prom -- "scrape :9101" --> ocr
    prom -- "scrape :9102" --> inf
    prom -- "scrape :9103" --> mnt
    prom -- "scrape :9104" --> bak
    graf --> prom
```

`mlflow` is an optional compose profile (`--profile mlops`) for experiment tracking. It is not needed at runtime: the registry of record is the `model_versions` table plus the `models` bucket ([ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md)).

## 3. Components of the monolith and the workers (C4 level 3)

```mermaid
flowchart TB
    subgraph app[backend/app: modular monolith]
        apiL[api<br/>routers, schemas, auth dependencies, error envelope]
        wf[workflows<br/>processing, review, retention, queries,<br/>publishing, search_query, states, validation, contracts]
        mlops[mlops<br/>model registry, promotion, rollback]
        docs[documents<br/>file validation, storage keys, document service]
        ident[identity<br/>users, API keys, JWT, OIDC, roles, access groups]
        audit[audit<br/>append-only audit events]
        core[core<br/>config, db, db_roles, storage, schedule, certificates, logging, metrics, errors]
    end
    subgraph w[workers]
        wr[runner: spawn child pool + soft/hard limits]
        wo[ocr.tasks]
        wi[inference.tasks / engine]
        wm[maintenance.tasks]
        wb[backup: create, extract, service]
        wc[common: run_stage, LeaseRenewer, error classification]
    end
    subgraph ml[ml: independent library]
        pre[preprocessing.ocr]
        cls[classification]
        ext[extraction]
        ds[datasets]
        tr[training]
        ev[evaluation]
    end

    apiL --> wf & mlops
    wf --> docs
    mlops --> docs
    docs --> ident --> audit --> core
    wo & wi & wm --> wc --> wf
    wo --> pre
    wi --> cls & ext
    tr --> ds & ev & cls & ext
```

The arrows are import directions, and CI enforces them with import-linter (`pyproject.toml`):

- `ml` imports neither `app` nor `workers`.
- `app` imports neither `workers` nor `ml`. The API never loads a model.
- `workers.ocr`, `workers.inference`, `workers.maintenance` and `workers.backup` are mutually independent.
- Inside `app`, layers only call downward: `api` → `workflows | mlops` → `documents` → `identity` → `audit` → `core`.

Workers and the API share one contract module, `app/workflows/contracts.py` (Pydantic models for stage outputs), and one service for every state change during processing, `app/workflows/processing`.

Inside `workflows`, three more contracts keep the parts separate ([how it was split](workflows-split.md)):

- `processing | retention | queries` → `review` → `contracts | publishing | search_query | states | validation` → `schemas | models`. A new file fails CI until it is given a place. `processing` uses `review` only for automatic approval.
- `retention` and `queries` don't import `review`.
- Inside `processing`, `submission`, `results` and `recovery` build on `stages` and `routing`, not on each other.

## 4. Processing sequence

```mermaid
sequenceDiagram
    autonumber
    actor U as Reviewer / integration client
    participant API as api
    participant DB as PostgreSQL
    participant S3 as MinIO
    participant O as worker-ocr
    participant I as worker-inference

    U->>API: POST /documents (file, access_group)
    API->>API: validate (magic bytes, size, page/pixel limits, PDF opens, not encrypted)
    API->>DB: announce the file in pending_uploads (its own transaction)
    API->>S3: put documents/{doc}/original/{sha256} (originals bucket, immutable)
    API->>DB: remove the announcement, document RECEIVED→QUEUED, run, stage rows (OCR ready now), audit, NOTIFY (one transaction)
    API-->>U: 202 {document, run_id}

    DB-->>O: notification on commit (or the worker's 5 s poll)
    O->>DB: claim_next: oldest ready ocr stage, FOR UPDATE SKIP LOCKED
    O->>DB: begin_stage: lock row, attempt+=1, lease until now+300 s, OCR_RUNNING
    O->>S3: get original
    O->>O: PDFium text layer, else Tesseract (outside DB transaction; lease renewed every 100 s)
    O->>S3: put documents/{doc}/runs/{run}/pages/*.png + ocr.json (derived bucket)
    O->>DB: complete_ocr (fenced by attempt): pages, OCR_COMPLETED, audit, inference ready, NOTIFY

    DB-->>I: notification on commit
    I->>DB: claim_next, begin_stage (lease), INFERENCE_RUNNING
    I->>S3: get ocr.json, get model.joblib (sha256 verified, cached)
    I->>I: classify, extract fields with spans and bboxes
    I->>DB: complete_inference: prediction (model version), fields, validation results, routing decision → IN_REVIEW
    Note over I,DB: auto-approval of straight-through documents is off by default

    U->>API: review field decisions, then approve
    API->>DB: review_decisions (before/after, actor), approved_results, APPROVED, audit
    U->>API: GET /integration/v1/changes (API key)
    API-->>U: approved results, and which ones were withdrawn
```

**Failure paths.** A stage error is classified as retryable or permanent.

- Retryable errors go back to `pending` and are ready again after a backoff of 5 s · 2^(n−1), capped at 300 s, for at most 3 attempts.
- Permanent errors, and retryable errors once attempts are exhausted, move the run and document to `FAILED`, the dead-letter state. An admin can see these under *Failed runs* and reprocess them.

If a worker dies, its lease expires and the reconciler puts the stage back in the queue. A waiting stage left out of the queue, which nothing should leave behind, is put back too. A late result from an expired attempt is discarded by the attempt-number fence.

## 5. Document state machine

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> QUEUED
    QUEUED --> OCR_RUNNING
    OCR_RUNNING --> OCR_COMPLETED
    OCR_RUNNING --> QUEUED: retry / lease expired
    OCR_COMPLETED --> INFERENCE_RUNNING
    INFERENCE_RUNNING --> OCR_COMPLETED: retry / lease expired
    INFERENCE_RUNNING --> IN_REVIEW
    INFERENCE_RUNNING --> APPROVED: straight-through and auto-approve enabled
    IN_REVIEW --> APPROVED
    IN_REVIEW --> REJECTED
    RECEIVED --> FAILED
    QUEUED --> FAILED
    OCR_RUNNING --> FAILED
    OCR_COMPLETED --> FAILED
    INFERENCE_RUNNING --> FAILED
    IN_REVIEW --> QUEUED: reprocess
    APPROVED --> QUEUED: reprocess
    REJECTED --> QUEUED: reprocess
    FAILED --> QUEUED: reprocess
```

`app/workflows/states.py` enforces this table. Every transition writes a `document.status_changed` audit event with its reason.

## 6. Data model

```mermaid
erDiagram
    users ||--o{ api_keys : owns
    documents ||--o{ processing_runs : "has (reprocess = new run)"
    processing_runs ||--o{ stage_executions : "ocr, inference"
    processing_runs ||--o{ document_pages : produces
    processing_runs ||--o| classification_predictions : produces
    processing_runs ||--o{ extracted_fields : produces
    processing_runs ||--o{ type_readings : "read as each type, until decided"
    processing_runs ||--o{ validation_results : produces
    model_versions ||--o{ classification_predictions : "made by"
    documents ||--o{ review_decisions : "decided on"
    users ||--o{ review_decisions : "decided by"
    documents ||--o| approved_results : "published as"
    documents ||--o| result_changes : "latest change announced"
    documents ||--o{ audit_events : "subject of"

    documents { uuid id; text access_group; text status; text sha256; text storage_key; uuid current_run_id }
    processing_runs { uuid id; int run_number; text trigger; text status; text pipeline_version; jsonb routing }
    stage_executions { text stage; text status; int attempts; int max_attempts; timestamptz available_at; timestamptz locked_until; timestamptz waiting_since; text last_error }
    document_pages { int page_number; text method; float ocr_confidence; text image_key; tsvector search_vector }
    classification_predictions { text label; float confidence; jsonb probabilities; float threshold }
    extracted_fields { text name; text value; float confidence; int page_number; int span_start; int span_end; jsonb bboxes; text status; text final_value }
    type_readings { text document_type; jsonb fields; jsonb checks; jsonb routing }
    model_versions { text name; text version; text stage; text artifact_sha256; text metadata_sha256; text dataset_version; jsonb metrics; jsonb quality_gates }
    result_changes { bigint change; text kind; text reason; timestamptz changed_at }
    pending_uploads { uuid document_id; timestamptz created_at }
    ended_sessions { text token_id; timestamptz expires_at }
    login_throttle { text scope; text key; int failures; timestamptz window_started_at; timestamptz locked_until }
    scheduled_jobs { text name; timestamptz next_run_at; timestamptz last_started_at; timestamptz last_finished_at; text last_outcome }
    audit_events { bigint id; timestamptz occurred_at; text actor_label; text action; text outcome; jsonb details }
```

`pending_uploads` has no relation on purpose: a row stands for a stored file whose document isn't saved (yet). Neither has `ended_sessions`: it holds only the ids of tokens that are refused.

The migrations are in `backend/migrations/versions/`. CI checks that they upgrade and downgrade cleanly and have no drift (`alembic check`).

Traceability chain for any value shown to a user:

1. `extracted_fields` row
2. `processing_runs` row, which records `pipeline_version` and routing
3. `classification_predictions`, which points to `model_versions` (artifact SHA-256, dataset version, metrics, gates)
4. `document_pages` (page, method, OCR confidence) and the span/bbox in `ocr.json`
5. `review_decisions` (before/after, actor)
6. `audit_events`

## 7. Deployment (Docker Compose, single host)

```mermaid
flowchart TB
    subgraph host[Host: all published ports bound to 127.0.0.1]
        subgraph net[Segmented compose networks: web, data (internal), workers (internal), monitoring, mlops]
            web[web :8443 / :8080] -- HTTPS --> api[api :8000 internal<br/>1 process]
            api
            wocr[worker-ocr<br/>runner, 2 children, metrics :9101]
            winf[worker-inference<br/>runner, 2 children, metrics :9102]
            wmnt[worker-maintenance<br/>runner, 2 children, metrics :9103]
            bak[backup<br/>metrics :9104]
            certs[certs, network_mode: none, exits 0]
            susers[storage-users, exits 0]
            init[init, exits 0]
            pg[(postgres :5432 TLS 1.3)]
            mn[(minio :9000 / console :9001 HTTPS)]
            prom[prometheus :9090]
            graf[grafana :3000]
        end
        v1[(volume postgres-data)]
        v3[(volume minio-data)]
        v4[(volumes prometheus-data, grafana-data)]
        vc[(volumes certs-ca, certs-public, certs-*)]
        dir[(folder backups/<br/>or AURORA_BACKUP_DIR)]
    end
    pg --- v1
    mn --- v3
    prom --- v4
    certs --- vc
    bak --- dir
```

| Image | Base | Runs as | Notes |
|---|---|---|---|
| `aurora/api` | python:3.14-slim | uid 10001 | `.[api]` only; no ML libraries |
| `aurora/worker-ocr` | python:3.14-slim + Tesseract 5.5.0 with tesseract-ocr-eng and tesseract-ocr-swe 4.1.0, pinned | uid 10001 | `.[ocr]` |
| `aurora/worker-inference` (target `worker`) | python:3.14-slim | uid 10001 | `.[inference]`; also used by the maintenance worker |
| `aurora/ops` (target `ops`) | worker + `.[ops]` | uid 10001 | one-shot `init`; contains training code and the bootstrap script |
| `aurora/backup` | python:3.14-slim + age, postgresql-client-17 | the folder's owner (`AURORA_BACKUP_USER`) | `.[backup]` |
| `aurora/web` | nginx:1.30-alpine, own `nginx.conf` for a non-root user | nginx, uid 101 | static build; CSP and security headers; proxies only `/api/` |
| `aurora/mlflow` | python:3.14-slim | uid 10001 | optional `--profile mlops` tracking server |
| `aurora/postgres` | postgres:17-alpine, without `gosu` | postgres, uid 70 | starts as its user instead of root |
| `aurora/grafana` | grafana/grafana:13.4.0, without the bundled plugins AURORA doesn't use | grafana, uid 472 | keeps the Prometheus data source and the canvas panel |

Every base image, and every service image in `docker-compose.yml` and CI, is pinned by digest (`tag@sha256:…`).

The API's `/metrics` and `/health/*` are not exposed through `web`. Prometheus scrapes them inside the network.

Health checks:

- api: `/health/ready` checks the database (which is also the queue) and object storage.
- postgres and minio have native health checks.
- The three workers: the runner has started its children and the heartbeat is recent. The backup service: the newest backup is under 36 h old, or there is no key (`workers/healthcheck.py`, `workers/backup/healthcheck.py`).

`docker compose up --wait` blocks until all of them pass.

## 8. Data flow and trust boundaries

```mermaid
flowchart LR
    subgraph tb0[Untrusted: internet / user devices]
        user[Browser]
        client[Integration client]
        file[/Uploaded file: untrusted content/]
    end
    subgraph tb1[Trust boundary 1: edge]
        web[nginx<br/>size limit 16 MiB, CSP, no-sniff, deny framing]
    end
    subgraph tb2[Trust boundary 2: application]
        api[API<br/>authn: JWT or hashed API key<br/>authz: role permission + access group per document<br/>file validation]
    end
    subgraph tb3[Trust boundary 3: processing - parses untrusted content]
        ocr[OCR worker<br/>PDFium / Tesseract (per-page subprocess timeout), no network egress needed]
        inf[Inference worker<br/>model loaded only after sha256 check]
    end
    subgraph tb4[Trust boundary 4: data stores]
        pg[(PostgreSQL<br/>personal data in fields/pages;<br/>append-only audit)]
        s3[(MinIO<br/>originals immutable;<br/>derived per run)]
    end

    user -- "credentials once, then bearer token" --> web --> api
    client -- "API key (HTTPS :8443)" --> web
    file --> web
    api -- "validated bytes" --> s3
    api -- "stage row + empty pg_notify wake-up" --> pg
    ocr -- "text, boxes" --> s3
    ocr --> pg
    inf --> pg
    api -- "only documents in caller's access groups; inaccessible = 404" --> user
    api -- "approved results only" --> client
```

Queue notifications (`pg_notify`) carry an empty payload — never document content or personal data — and workers claim stages directly from PostgreSQL. Logs pass through a redaction filter that masks emails, IBAN-like strings, personal identity numbers, API keys, Basic auth and bearer tokens. The threats and mitigations for each boundary are in the [threat model](../security/threat-model.md).
