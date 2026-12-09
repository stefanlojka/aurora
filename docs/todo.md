# Open issues and to-do list

Collected after the OCR worker moved to the prefork pool. The details behind each item are in the [ADRs](adr/README.md), the [threat model](security/threat-model.md), the [runbook](operations/runbook.md#known-limitations) and the [evaluation notes](evaluation/README.md). Tick an item when it is done and move the facts into the relevant document.

## Suggested order

1. Get CI running on a real remote.
2. Build a small labeled test set from public documents and re-measure.
3. Give the inference worker enforced timeouts (prefork or killable subprocesses).

## Most important

- [ ] **CI has never run.** There is no remote, so the workflow's steps were only run locally. Push to a remote and fix whatever the image build, e2e and frontend jobs reveal.
- [ ] **ML evidence can't support claims about real documents.**
  - The training data is synthetic, and the same author wrote the generator and the extraction rules.
  - The 1.0 macro-F1 mostly shows that templates were memorised.
  - On unseen layouts, `contract_value`, `due_date` and `reference_number` score F1 0.0.
  - Version 1.0.0 is underconfident: 28% of documents go to review although all were correct.
  - Fix: a labeled test set from public documents that nobody tuned against, then re-measure everything. See [ADR 0005](adr/0005-classification-and-extraction-baselines.md) and [ADR 0007](adr/0007-human-review-and-confidence-routing.md).
- [ ] **Not measured at all:** OCR accuracy (CER/WER), the Tesseract vs PaddleOCR comparison ([ADR 0004](adr/0004-ocr-engine.md)), and the transformer classifier comparison.
- [ ] **Inference has no enforced timeout.** The inference worker uses the threads pool, where Celery's time limits do nothing, so a hung inference thread is never killed ([ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md), [ADR 0009](adr/0009-self-hosted-inference.md)). Fix: prefork pool or killable subprocesses, as done for OCR.

## Security

Details in the [threat model](security/threat-model.md).

- [ ] No TLS and no encryption at rest. Redis has no password.
- [ ] No login rate limiting or lockout.
- [ ] No SSO (OIDC) and no MFA.
- [ ] Tokens can't be revoked, and the token is kept in `sessionStorage`.
- [ ] Workers hold full database credentials. Give OCR a narrower role, drop capabilities, use a read-only root filesystem.
- [ ] A hard-killed OCR task can leave an orphaned Tesseract process. The container's init process reaps it, but nothing bounds its lifetime, and this case is untested.
- [ ] Dependency vulnerability scanning is not in CI (`pip-audit`, `npm audit`, image scanning).

## Operations

- [ ] Prometheus alerts have no notification channel (no Alertmanager).
- [ ] `purge-expired` (retention) is not scheduled.
- [ ] Single host: no replication, so the recovery point is the backup interval.
- [ ] No Kubernetes setup (`infrastructure/kubernetes/` is empty on purpose, see its README).
- [ ] Backups are unencrypted and contain personal data.

## Architecture and code

- [ ] **The `workflows` module is too large** (about 2,200 lines). `pipeline.py` alone (660 lines) mixes the state machine, leases, reconciliation and deletion. Split it into processing, review and retention, and add import-linter contracts inside it.
- [ ] **API metrics:** the API runs as a single process only because of the metrics library. The Prometheus multiprocess mode now used by the OCR worker could be used there too. `/metrics` also queries the database and Redis on every scrape.
- [ ] **Celery on Redis is the most debatable choice.** The database already holds the leases, fencing and reconciler, so Celery is mostly a wake-up signal plus beat scheduling. Postgres (`SKIP LOCKED`) could do the job with one service less. Revisit [ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md).
- [ ] The API is entirely synchronous, and the database pool (10) was never tuned against the request thread pool.
- [ ] Reprocessing keeps every old run's pages and images forever, and retention only works by document age, so storage grows.
- [ ] Full-text search uses the `simple` configuration (no stemming).

## Frontend

- [ ] No unit tests (only 2 Playwright tests).
- [ ] No ESLint: its TypeScript support doesn't work with TypeScript 7.
- [ ] A single 837 kB bundle, with no code splitting.
- [ ] Dependencies are on very new major versions (TypeScript 7, MUI 9, Vite 8, React Router 8).

## Testing gaps

- [ ] The soft-limit and hard-kill experiments for the OCR worker were run by hand. Automate them, or at least script them.
- [ ] No test stops the database or object storage mid-run.
- [ ] Worker-crash recovery was exercised manually, not in CI.
- [ ] The MLflow logging code (`ml/training/train_classifier.py`) has never been exercised.

## Not built

- [ ] Semantic search and RAG (a stretch goal in the spec; [ADR 0010](adr/README.md#index) is therefore not written).
- [ ] OIDC integration, layout-aware extraction models, DVC.
- [ ] Week 8 items from the [roadmap](07-roadmap.md): a recorded demo video and an architectural case study.

## Housekeeping

- [ ] `docs/01-product-requirements.md` and `docs/07-roadmap.md` have no implementation notes.
