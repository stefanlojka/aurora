# Testing and Quality Strategy

## 1. Quality objectives

Demonstrate that AURORA is testable, reliable and maintainable,
including its asynchronous and ML components.

## 2. Test layers

### Unit tests

-   Domain logic and workflow state transitions
-   Validation rules
-   File validation and preprocessing
-   Authorization policies
-   Data transformations
-   Confidence-based routing

### Integration tests

-   API/database interaction
-   Object storage interaction
-   Queue dispatch and worker processing
-   OCR-to-inference pipeline
-   Audit event persistence
-   Failure and retry handling

### End-to-end tests

-   Upload a document
-   Observe processing status
-   Inspect classification and extracted fields
-   Submit a correction
-   Approve the document
-   Verify audit history and API output

Use Playwright for browser-level workflows where appropriate.

## 3. ML evaluation

Keep model evaluation distinct from ordinary software tests.

-   Maintain a held-out test set.
-   Avoid data leakage between training and test data.
-   Track dataset and model versions.
-   Report classification precision, recall, macro-F1 and confusion
    matrix.
-   Report field-level extraction metrics.
-   Evaluate confidence calibration.
-   Measure inference latency under a documented setup.
-   Include representative difficult and low-confidence examples.

Do not make up benchmark results. Store scripts and reports so results
can be reproduced.

## 4. Reliability and failure tests

Test: - Malformed and unsupported files - Duplicate job delivery -
Worker crashes - Queue delays - OCR failures - Model service timeouts -
Database/object storage unavailability - Retry exhaustion and terminal
failure state - Partial processing and safe recovery

Processing operations should be idempotent, and retries should be
bounded.

## 5. Quality gates

A change is not complete until: - Relevant tests pass. - Authorization
implications are considered. - Errors and failure states are explicit. -
Logs avoid sensitive document content. - API contracts and documentation
are updated. - Any architectural change is recorded in an ADR.

## Implementation notes

**Where CI starts by itself.** Only in the public repository, where GitHub doesn't charge for it. In any other copy both workflows run only when started by hand, because a full CI run takes about 50 minutes of paid time: `gh workflow run CI` and `gh workflow run "Dependency audit"`. Elsewhere, run `make lint`, `make test` and `make failure-test` before a push.

CI (`.github/workflows/ci.yml`) runs six jobs, on every push and pull request and every Monday at 05:00 UTC (so images are rebuilt from current base images and rescanned without a code change):

1. **backend**: installs from the lock and checks every installed package is in it (`scripts/check_lock.py`), then ruff, import-linter, the indentation check (below), Alembic upgrade, drift check and downgrade, and pytest against real PostgreSQL, MinIO and Tesseract.
2. **model**: retrains the synthetic-only release configuration (1.1.20), checks the gates, and verifies the published evaluation numbers. A model trained on third-party data (1.2.1) can't be retrained in CI; `make evaluation-check-external` verifies it by hand where the data has been fetched ([ADR 0011](adr/0011-external-data-sources.md)).
3. **frontend**: build, type check, and the screen tests (`make web-test`) in Chromium, which also build the [public demo](adr/0016-public-demo-as-a-recording.md) and try it.
4. **images**: builds all nine custom images and smoke-tests their imports, verifies the web image's HTTPS-only mode and that its logs hold no search text (`scripts/check-web-tls.sh`), and scans the custom images with Trivy for HIGH and CRITICAL vulnerabilities that have a fix (`scripts/scan-images.sh`, accepted findings in `.trivyignore`). It scans the digest-pinned third-party compose images too, but only reports their findings as a warning: their fixes come from upstream releases, not from a rebuild of ours.
5. **e2e**: Playwright against the full compose stack, then `scripts/check-storage-users.sh`, which tries what each service's object-storage user may and may not do (46 checks).
6. **failures**: `make failure-test`, beside e2e. It prints the service logs when a test fails. Failed tests aren't repeated automatically.

A second workflow (`.github/workflows/audit.yml`) checks the locked dependencies for known vulnerabilities, on every push and pull request and every Monday, since a new advisory needs no code change:

- **Python:** `pip-audit` reads `constraints.txt` and `constraints-experiments.txt` (the optional `tracking` and `transformer` extras) without installing them (`--strict`: a package it can't audit fails the job).
- **Frontend:** `npm audit` over `package-lock.json`, build and test tools included, failing at any severity.
- **A finding with no fix** is accepted only explicitly: `--ignore-vuln <ID>` in the workflow with the reason and date, or an npm `overrides` entry, and an item in the [to-do list](todo.md).
- Both were clean when added (2026-12-11).

**Supply chain.**

- Every action in the workflows is pinned by commit SHA, with its version in a comment.
- Python packages are installed by `scripts/install.py`, which checks each one against the SHA-256 in the lock and accepts only ready-built packages (one exception, `editorconfig-checker`, only for development). The tools that CI and `make lock` install on their own, `pip-audit` and `pip-tools`, are pinned by version only.
- Trivy runs from its release image, pinned by digest. It does not use the `aquasecurity` actions, whose tags were hijacked in March 2026 (GHSA-69fq-xp46-6x23).
- Images upgrade their OS packages when built, so a fix Debian or Alpine has released doesn't wait for a new base image.
- Dependabot (`.github/dependabot.yml`) proposes updates weekly for actions, npm, Dockerfile base images and compose images, each only once the release is 7 days old. **That wait doesn't reliably cover an image that was only rebuilt** (a new digest under the same tag): on 2026-12-21 a MinIO image was proposed on the day it was built. So before merging a digest update, check the build date with `docker buildx imagetools inspect <image>@<digest> --format '{{json .Image}}'` and wait until it is 7 days old. Dependabot proposes only patch releases for nginx (stable line), no new Python minor or major (that needs `make lock` and a model evaluation, as above), and no new Node major (the odd ones are never LTS). Dependabot doesn't update the service images in `ci.yml`; `tests/unit/test_ci_images.py` fails until they match `docker-compose.yml`. Python is excluded: an update needs `make lock` and a model evaluation, and pip-audit covers its known vulnerabilities.

**Code style.** Indentation is 4 spaces, never tabs, as configured in `.editorconfig`, which editors also read:

- Ruff enforces it for Python (W191, E111, E114, E117).
- `editorconfig-checker` enforces it for TypeScript, shell scripts and Dockerfiles. It also checks that no file has tab indentation, trailing whitespace or a missing final newline.

Exceptions: the `Makefile` uses tabs, because `make` requires them. YAML, JSON and Markdown keep their conventional 2-space nesting.

| Layer | Location | Covers |
|---|---|---|
| Unit | `tests/unit` | state transitions, the role-permission matrix, routing, file validation, configuration and secret checks, log masking |
| ML (software tests) | `tests/ml` | dataset determinism and leakage checks, metrics, parsers and extractor regressions, PDFium concurrency |
| Integration | `tests/integration` | API and database, object storage, dispatch after commit, OCR to inference through the real stage functions, audit persistence, review and integration API, model registry |
| Frontend screens | `frontend/web-app/tests` | single screens in a real browser, with the API simulated (`make web-test`, no running stack needed): what each role sees, sign-in, expired sessions and outages, when a document can be approved, corrected or rejected and what is sent, failed saves and loads, uploads, search, paging, evidence boxes, model promotion, users and API keys; on a phone or tablet, that every view fits, the lists lose no information, the menu works by touch, an uncertain value is in view together with its place on the page and its buttons, and a whole review works by touch. A call the test didn't expect fails it. `tests/unit/test_frontend_contract.py` compares the frontend's types, the roles' permissions and the simulated addresses with the real API |
| End to end | `frontend/web-app/e2e` | upload, processing, search, review, IBAN correction, approval, audit history; cross-group visibility; reprocessing and rejecting an approved document; a correction and approval on a phone; page widths on a laptop, a tablet and a phone; pages that are missing or not allowed |
| Failures | `tests/failures` | while a document is read, the OCR worker is killed, frozen or out of time, or PostgreSQL (also the queue) or object storage goes down. On a disposable copy of the whole stack. Run with `make failure-test`, also in CI; `make test` leaves it out ([plan and results](operations/failure-tests.md)) |
| ML evaluation | `ml/evaluation`, `docs/evaluation` | kept separate from tests; reproducibility checked in CI. The OCR harness (`ml/evaluation/ocr_eval.py`, `make ocr-eval`) has its own regression tests in `tests/ml/test_ocr_eval.py`, which run in CI. The external-data evaluation (`ml/evaluation/external_eval.py`, `make external-eval`) is tested with synthetic fixtures in `tests/ml/test_external_data.py` and `tests/ml/test_fatura.py`: gold derivation, checksum-pinned download, split handling, the OCR cache and the metrics |

**Reliability tests (§4)**, all in `tests/integration/test_pipeline.py` unless noted:

| Scenario | Test |
|---|---|
| Malformed or unsupported files | `test_invalid_uploads_are_rejected_and_audited`, `tests/unit/test_file_validation.py` |
| Duplicate delivery | `test_duplicate_delivery_is_skipped` |
| Worker crash or concurrent claim | `test_concurrent_claim_is_prevented_by_lease`, `test_stale_worker_result_is_discarded`, `test_stale_inference_result_is_discarded`, `test_stale_failure_report_is_discarded`, `test_lease_renewal_is_fenced`, `test_a_crash_on_the_last_attempt_fails_the_document` |
| A real worker killed, frozen or too slow, or its second reading failing | `tests/failures/test_worker_failures.py` (`make failure-test`) |
| PostgreSQL or MinIO killed while a document is read (PostgreSQL is also the queue) | `tests/failures/test_service_outages.py` (`make failure-test`) |
| The job queue: taking, waking, retries | `tests/integration/test_job_queue.py` (two workers never take the same stage, a retry waits for its delay, inference waits for OCR, workers are woken only on commit and still poll without notifications), `test_inference_waits_for_ocr` |
| The maintenance timetable | `tests/integration/test_schedule.py` (each due job taken once, no repeat after a restart, a nightly run more than 23 h late skipped) |
| The worker runner: limits, crashes, stopping | `tests/unit/test_runner.py` |
| Storage or database unreachable | `tests/integration/test_outages.py`: a refused connection, a database session that is cut off, waiting and its end, uploads |
| OCR or model failure, timeouts | `test_inference_without_production_model_is_retryable`, `test_worker_records_failure_and_schedules_retry`, `test_lease_renewer_stops_at_max_runtime` |
| Retry exhaustion and terminal state | `test_retryable_failures_back_off_then_dead_letter`, `test_failed_runs_are_visible_to_admins_and_reprocessable` |
| Reprocessing or deleting while work is queued | `test_a_document_being_processed_cannot_be_reprocessed`, `test_a_message_for_a_deleted_document_is_skipped` |

**Gaps:**

- The failure tests use shorter waiting times than the real system, and they don't cover faults during inference or a slow network ([why](operations/failure-tests.md#not-included)).
- The weekly run rebuilds images from the current base images, so a newly published fixable vulnerability fails CI within a week even without a push. GitHub disables scheduled workflows after 60 days without repository activity. Base and service images are pinned by digest (`@sha256:`); Dependabot proposes their updates.
