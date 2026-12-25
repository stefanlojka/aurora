# Decisions

One entry per architecture decision record (ADR). Code comments refer to them by number. Add an entry for a decision with long-term consequences: what, why, and what was rejected.

- **0001 Modular monolith, separate workers.** One FastAPI application holds the business logic. OCR, inference, maintenance and backup are deployed separately because their load, dependencies and risks differ. No more services, and no Kubernetes, without a concrete need.
- **0002 The database owns the job state.** Each stage has a row with status, attempts and a 300 s lease. Results count only for the current attempt. At most 3 attempts with growing pauses; while storage is unreachable, waiting for up to 60 minutes instead. A reconciler recovers lost work every 60 s.
- **0003 PostgreSQL and S3-compatible storage.** Metadata, state, search and audit in PostgreSQL; files in three buckets. No separate search engine.
- **0004 Text layer first, then Tesseract** with English and Swedish. Scans are turned upright and straightened. A second, Swedish-only reading warns about misread names, and a scan that brings its own text is compared with its picture. PaddleOCR was dropped before its accuracy was measured.
- **0005 Linear classifier and rules, no language model.** TF-IDF with calibrated logistic regression, and rules that record where each value stands. Two fine-tuned transformers were compared and accepted wrong types on unseen layouts, so they weren't adopted.
- **0006 Own model registry, reproducible evaluation.** Packages are pinned by SHA-256. Promotion and rollback need passed quality gates. CI retrains the production model and compares every published number. The registry also records which extraction rules a version was measured with: the rules are part of the worker's image, so a rollback doesn't change them.
- **0007 Review by confidence and by rule.** Low confidence, missing or invalid values and the extractor's own doubts send a document to a person. Nothing is approved by a model alone by default.
- **0008 Local accounts, roles and access groups.** Argon2id passwords, 60-minute tokens, API keys for clients, optional company sign-in. An invisible document answers 404. The token stays in `sessionStorage`, with a strict content security policy.
- **0009 Models run in our own worker,** behind a stable contract (`app/workflows/contracts.py`). No document leaves the machine.
- **0010 Semantic search: tried, not built.** Two attempts showed results for questions nothing answers.
- **0011 Third-party data** is pinned, checked and never committed. A model trained on non-commercial data isn't published.
- **0012 Novelty guard with text embeddings: rejected.** It let 320 of 400 wrong types through.
- **0013 Least privilege.** Every service has its own database role, storage user and secrets. Containers are read-only without Linux capabilities, workers have no internet, everything but metrics is encrypted, and dependencies are pinned.
- **0014 Scheduled deletion** on a maintenance worker that may only list and delete files.
- **0015 PostgreSQL is the queue** (`SKIP LOCKED`, `LISTEN`/`NOTIFY`). It replaced Celery and Redis, because the database already held every job's state.
- **0016 The public demo is a recording,** without a server or uploads.
- **0017 A local language model may only suggest;** a person decides. Accepted for a trial outside the application, which failed both its checks and ended on 2026-12-25; nothing is built in. A value must stand on the page, and the model gets no tools. Pass marks are written before a run, and a failed one stays failed ([trial](ai-ml.md#language-model-trial)).
