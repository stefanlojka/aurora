# Threat model (lightweight)

Scope: the Docker Compose deployment in this repository. The trust boundaries are drawn in [diagrams §8](../architecture/diagrams.md#8-data-flow-and-trust-boundaries). Requirements are in [04-security-governance.md](../04-security-governance.md). Each mitigation names the code or test that implements it. A threat with no code behind it is listed as a residual risk.

## Assets

| Asset | Where | Why it matters |
|---|---|---|
| Original documents (may contain personal and medical data) | MinIO `originals` bucket | confidentiality; also evidence (immutable) |
| Derived text, page images, extracted fields | MinIO `derived`, PostgreSQL | same personal data in another form |
| Approved results | PostgreSQL `approved_results`, integration API | downstream systems act on them |
| Audit trail and review decisions | PostgreSQL `audit_events`, `review_decisions` | accountability; must not be altered |
| Model artifacts | MinIO `models`, `model_versions` | a swapped model silently changes decisions |
| Credentials | `.env`, password hashes, API-key hashes, JWT secret | everything else depends on them |

## Actors

- Authenticated users in the roles admin, reviewer and reader, each restricted to their access groups.
- Integration clients (API key only).
- An unauthenticated network attacker.
- A malicious document author, who controls file *content* even when the uploader is legitimate.
- A compromised or misbehaving worker.

## Threats, mitigations, residual risk

| # | Threat | Mitigations (implementation / test) | Residual risk |
|---|---|---|---|
| T1 | **Unauthorized document access**: guessing ids, reading another group's documents | <ul><li>Every document query goes through `identity.access` with a role permission *and* an access-group check.</li><li>Inaccessible documents return **404**, not 403, so their existence isn't revealed.</li><li>Ids are random UUIDs.</li><li>Tests: `test_document_level_access_is_enforced`, `test_users_cannot_upload_into_foreign_groups`, `test_reader_cannot_review_or_delete`, and the Playwright test that a finance-only user can't see social-services documents.</li></ul> | Access groups are coarse (one group per document). There's no field-level masking within a document. |
| T2 | **Cross-tenant leakage via search or listings** | <ul><li>The access-group filter is part of the SQL of search, listings, the review queue and the overview counts, not applied afterwards.</li><li>Test: `test_search_respects_document_access`.</li></ul> | Aggregate counts in metrics aren't group-scoped (Prometheus is internal-only). |
| T3 | **Malicious or malformed uploads**: polyglots, decompression bombs, encrypted or corrupt PDFs, huge page counts | <ul><li>Type comes from magic bytes, not the extension or the client's MIME type. Allowed types are PDF, PNG, JPEG and TIFF.</li><li>15 MiB size cap (nginx 16 MiB).</li><li>30-page and 40-megapixel limits; Pillow decompression-bomb guard; PDF opened and page-counted before acceptance; encrypted PDFs rejected.</li><li>Filenames sanitized.</li><li>Tests: `tests/unit/test_file_validation.py`, `samples/invalid/*`.</li><li>Parsing runs in workers as non-root, without document content in queue messages. OCR tasks run in separate prefork child processes with an enforced time budget (a crash or heap corruption stays inside one task).</li></ul> | PDFium and Tesseract are native parsers of untrusted input. A parser exploit would run with the worker's privileges, which include DB and S3 credentials. Next step: drop capabilities, use a read-only root filesystem, give OCR a narrower DB role. |
| T4 | **Sensitive data in logs** | <ul><li>Structured JSON logs carry ids and codes, never document text.</li><li>A redaction filter masks emails, IBAN-like strings, personal identity numbers and bearer tokens in every record.</li><li>Error messages stored on stages are classified and truncated.</li><li>Tests: `test_masking_of_personal_data`, `test_json_logs_redact_sensitive_keys`, `test_errors_do_not_leak_internals`.</li></ul> | Pattern-based masking can miss unusual formats (for example names). |
| T5 | **Credential leakage or weak secrets** | <ul><li>Passwords hashed with Argon2id.</li><li>API keys are random. Only a SHA-256 hash and a lookup prefix are stored, and a key is shown once at creation.</li><li>JWTs are HS256 with issuer and audience checks and a 60-minute TTL.</li><li>The `demo` and `production` profiles refuse to start with placeholder or short secrets, including the `.env.example` `CHANGE-ME` values (`test_strict_profiles_reject_*`).</li><li>`.env` is git-ignored; `scripts/init-env.sh` generates random secrets.</li><li>Integration identities can't log in with a password.</li></ul> | <ul><li>No login rate limiting or lockout. Failed logins are audited but not throttled.</li><li>The token sits in `sessionStorage`, so a successful XSS could read it. A strict CSP (`script-src 'self'`) reduces that risk.</li><li>No SSO, MFA or token revocation list.</li></ul> |
| T6 | **Queue or job tampering, duplicate processing** | <ul><li>Messages carry only a run id. Workers re-read all state from PostgreSQL.</li><li>`begin_stage` locks the row, and results are fenced by attempt number, so a late or duplicate delivery can't overwrite a newer attempt (`test_stale_worker_result_is_discarded`, `test_duplicate_delivery_is_skipped`, `test_lease_renewal_is_fenced`).</li><li>Writes are idempotent per run.</li><li>Redis and PostgreSQL are reachable only inside the compose network and on 127.0.0.1.</li></ul> | Redis has no password. Anyone on the host or compose network could enqueue tasks (they can only trigger processing of existing runs) or read queue contents (run ids). Next step: `requirepass` / ACL and TLS. |
| T7 | **Audit trail tampering** | <ul><li>A database trigger rejects `UPDATE`/`DELETE` on `audit_events`.</li><li>Audit rows are written in the same transaction as the change they describe.</li><li>Document deletion keeps the audit trail (which holds no document content) and redacts the values in review decisions.</li></ul> | A database superuser can disable triggers. Next step: ship audit events to append-only external storage. |
| T8 | **Model substitution or poisoning** | <ul><li>Each artifact's SHA-256 is recorded at registration and verified before `joblib.load` (`ModelIntegrityError`, not retried).</li><li>Promotion is admin-only, audited, and refused for versions that failed quality gates.</li><li>Rollback is one action.</li><li>Training data is generated deterministically with hashed splits.</li><li>The reviewer-feedback export for retraining is explicit (`app.cli export-feedback`) and never automatic.</li></ul> | `joblib`/pickle runs code on load. The SHA-256 check protects integrity only if the registry database is trusted. |
| T9 | **Unsafe downstream exports** | <ul><li>The integration API returns only `APPROVED` results, scoped to the client's access groups.</li><li>Field values are normalized (dates ISO-8601, amounts decimal strings, IBANs without spaces).</li><li>No CSV export, so no formula injection surface.</li><li>Every integration read is audited.</li></ul> | Consumers must still treat values as data. A free-text field such as `subject` can contain anything a document author wrote. |
| T10 | **Denial of service** through expensive documents | <ul><li>Page, pixel and size limits; Tesseract per-page timeout.</li><li>OCR tasks have a 600 s soft limit and are killed 60 s later; the lease then lapses and the reconciler retries, with bounded attempts that then dead-letter.</li><li>Worker concurrency is bounded.</li><li>Alerts: `QueueBacklog`, `StuckProcessing`.</li></ul> | No per-user upload quota. A hung inference thread is not killed (the inference worker uses the threads pool, where Celery time limits don't apply), but inference runs a small classifier on already-extracted text. A killed OCR task can leave its Tesseract subprocess running. |
| T11 | **Prompt injection, or RAG returning unauthorized content** | Not applicable: no LLM and no retrieval-augmented generation are implemented ([ADR 0005](../adr/0005-classification-and-extraction-baselines.md)). Full-text search is authorization-filtered (T2). | Revisit if an LLM feature is added: document text must then be treated as untrusted instructions. |
| T12 | **Clickjacking, content sniffing, mixed content** in the web UI | nginx sends a CSP with `frame-ancestors 'none'`, `X-Frame-Options: DENY`, `nosniff` and `Referrer-Policy: no-referrer`. The API sets the same headers (`test_security_headers_and_request_id`). | No TLS in the local deployment: terminate TLS at a reverse proxy in any shared environment. |

## Security testing in CI

- Unauthenticated and invalid-credential requests to every protected route.
- The role-permission matrix.
- Document-level and search authorization.
- Download auditing.
- Invalid uploads.
- Secret validation.
- Error-envelope hygiene.

The tests live in `tests/integration/test_api_security.py`, `tests/unit/test_security_and_logging.py`, `tests/unit/test_file_validation.py` and `frontend/web-app/e2e/review.spec.ts`. Dependency vulnerability scanning is not yet in CI (next step: `pip-audit`, `npm audit`, image scanning).
