# Product Requirements

## 1. Product vision

AURORA is an enterprise AI document-processing and decision-support
platform for organizations that process large volumes of complex
documents.

It demonstrates how machine-learning capabilities can be integrated into
real business processes with validation, human oversight, traceability
and secure system integration.

## 2. Business scenario

A fictional public-sector organization receives documents such as: -
Applications for public services - Invoices - Contracts - Medical
certificates - Official correspondence - Supporting documentation

AURORA processes these documents and routes validated results into
downstream business systems.

Use synthetic or public, appropriately licensed sample data. Do not use
real personal or medical data.

## 3. Primary workflow

1.  A user or external system uploads a PDF or image.
2.  The system validates the file and stores the original.
3.  OCR and preprocessing extract text and preserve page references.
4.  A classification model predicts the document type.
5.  An extraction component identifies relevant structured fields.
6.  Deterministic business rules validate the extracted information.
7.  Low-confidence or invalid results enter a human review queue.
8.  A reviewer confirms, corrects or rejects the result.
9.  Approved data is persisted and made available through an API.
10. Reviewer corrections may become candidate training data after
    quality checks and explicit dataset versioning.

## 4. Users and roles

Initial roles: - **Administrator:** manages users, roles and system
configuration. - **Operator/reviewer:** reviews documents and corrects
predictions. - **Read-only user:** views permitted documents and
processing results. - **Integration client:** submits documents and
retrieves approved results through an authenticated API.

Enforce authorization on every document and derived artifact, not only
on UI routes.

## 5. MVP requirements

### Must have

-   PDF and image ingestion
-   File validation and document status tracking
-   Asynchronous processing pipeline
-   OCR and text preprocessing
-   Trained document classification model
-   Structured field extraction
-   Confidence-based human review
-   Deterministic validation rules
-   Secure REST API
-   PostgreSQL metadata storage
-   S3-compatible document storage
-   Model versioning and evaluation reports
-   Audit trail
-   Docker-based local deployment
-   Automated unit and integration tests
-   Architecture and operational documentation

### Stretch goals

-   Semantic search using embeddings
-   RAG assistant with page-level citations
-   Model/data drift monitoring
-   Retraining workflow based on reviewed corrections
-   Kubernetes deployment
-   Advanced multi-tenant administration

Keep the MVP focused. A complete, measured and documented system is more
valuable than many unfinished features.

## 6. User-facing application areas

1.  **Overview:** processing volume, queue health, model performance and
    failures.
2.  **Documents:** upload, search, status and processing history.
3.  **Review workspace:** source preview, extracted fields, confidence
    and correction controls.
4.  **ML management:** model versions, training runs, evaluation metrics
    and promotion status.
5.  **Administration/audit:** users, roles, permissions, audit events
    and configuration.

Prioritize a polished review workflow and traceability over decorative
dashboards.

## 7. Acceptance criteria

A user should be able to: - Upload a supported sample document. - See
its processing status and history. - Inspect OCR output and page
references. - See predicted document type and extracted fields. -
Understand which fields require manual review and why. - Correct or
approve a prediction. - See that the correction was recorded in the
audit history. - Retrieve approved results through an authenticated API.

The system must also handle unsupported files, duplicate jobs,
processing failures and low-confidence predictions explicitly.

## Implementation notes

As of 2026-12-14. The sections above are the original requirements; this one says how the system relates to them. All "must have" requirements are built. Of the stretch goals, two are partly built and four are not. Open points are on the [to-do list](todo.md).

- **Document types (§2).** Five are recognised: invoice, contract, application, medical certificate and correspondence. A sixth, receipt, isn't recognised yet, but a reviewer can choose it ([plan](architecture/receipts.md)). **"Supporting documentation" isn't a type of its own.** Each type has a fixed list of 4 to 7 fields (`backend/app/workflows/schemas.py`).
- **Uploads (§3).** PDF, PNG, JPEG and TIFF, by default up to 15 MB and 30 PDF pages. The content is checked, not the file name.
- **Every document needs a person's approval (§3, step 7).** Uncertain or invalid results are flagged. The document can't be approved until each flag has a decision and every value passes its checks. The others can be approved in one step. Approval without a person exists as a setting (`AURORA_AUTO_APPROVE_STRAIGHT_THROUGH`) and is off by default ([ADR 0007](adr/0007-human-review-and-confidence-routing.md)).
- **Corrections as training data (§3, step 10).** They can be exported into a new dataset version by command. Nothing retrains by itself ([03](03-ai-ml.md#implementation-notes)).
- **Roles (§4).** The four roles exist, and document access is also limited by access groups. Administrators give roles to users; **what a role may do is fixed in the code** (`backend/app/identity/policy.py`). System configuration is set in `.env`, not by an administrator in the app.
- **Application areas (§6).** All five exist, and work on a phone too ([phone layout](architecture/phone-layout.md)). What differs:

  | Area | Not in the app | Where it is instead |
  |---|---|---|
  | Overview | Queue lengths and alerts | Grafana and Prometheus ([runbook](operations/runbook.md)) |
  | ML management | Training runs | Only the result is shown: versions, evaluation reports, gates, promotion and rollback. Training runs on the command line, optionally logged in MLflow |
  | Administration | The configuration and the permissions of each role | `GET /api/v1/admin/config` and the [API overview](api/README.md#authorization) |

**Stretch goals (§5)**

| Goal | State |
|---|---|
| Semantic search using embeddings | Not built. Search is PostgreSQL full-text search over the recognised text, with word forms, plus field values and file names |
| RAG assistant with citations | Not built |
| Drift monitoring | Partly: an alert when the share of documents needing review rises above 60%, and prediction metrics per model version |
| Retraining from corrections | Partly: export and training by command, no workflow |
| Kubernetes | Not built, on purpose ([06](06-infrastructure-operations.md#implementation-notes)) |
| Advanced multi-tenant administration | Not built. Access groups separate documents within one organisation |

**Acceptance criteria (§7)**

Each criterion is covered by automated tests that run in CI. "Browser" means `frontend/web-app/e2e` against the complete system, "screen" means `frontend/web-app/tests` with a simulated API, and the rest is in `tests/integration`.

| A user can | Tested in |
|---|---|
| Upload a sample document | browser; `test_pipeline.py` |
| See its status and history | browser; `test_pipeline.py` |
| Inspect the recognised text and the page it came from | screen; `test_pipeline.py` |
| See the predicted type and the fields | browser; `test_pipeline.py` |
| See which fields need review, and why | browser; `test_review_and_integration.py` |
| Correct or approve a prediction | browser, also at a phone's size; `test_review_and_integration.py` |
| See the correction in the audit history | browser; `test_review_and_integration.py` |
| Retrieve approved results through the API | `test_review_and_integration.py`, `test_changes_api.py` |

| The system handles | How | Tested in |
|---|---|---|
| Unsupported files | Refused with a reason, and recorded in the audit history | `test_pipeline.py` |
| Duplicate jobs | The same file is accepted once per access group; a job delivered twice runs once | `test_pipeline.py` |
| Processing failures | Retried with growing pauses, then shown as failed with the reason; can be reprocessed | `test_pipeline.py`, `test_outages.py`, and the [failure tests](operations/failure-tests.md) |
| Low-confidence predictions | Sent to review with the reason | `test_review_and_integration.py` |

**What this doesn't show.** The criteria say that the workflow works, not that the predictions are right on an organisation's own documents. The models are measured on synthetic documents and third-party datasets only ([evaluation](evaluation/README.md)). No load test has been run, and AURORA hasn't been used by a real organisation.
