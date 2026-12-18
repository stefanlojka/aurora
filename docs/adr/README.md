# Architecture Decision Records

Record significant architecture decisions in this directory.

An ADR should capture: - **Context:** the problem and constraints. -
**Decision:** the chosen approach. - **Alternatives:** realistic options
considered. - **Consequences:** benefits, costs, risks and follow-up
work. - **Status:** proposed, accepted, superseded or deprecated.

Use sequential filenames such as `0001-modular-monolith-and-workers.md`.

## Initial ADRs to write

1.  Modular monolith for business capabilities with independent OCR/ML
    workers.
2.  Asynchronous document processing and job lifecycle.
3.  PostgreSQL for metadata plus object storage for document files.
4.  OCR engine selection.
5.  Classification baseline and transformer comparison.
6.  Model registry, dataset versioning and reproducible evaluation.
7.  Human review and confidence-based routing.
8.  Authentication and document-level authorization.
9.  Self-hosted/configurable model inference.
10. Search/RAG authorization and source citation, if the stretch feature
    is implemented.

Do not write ADRs merely to justify obvious implementation details. Use
them for decisions with meaningful long-term consequences.

## Index

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-modular-monolith-and-workers.md) | Modular monolith with separately deployable OCR and inference workers | accepted |
| [0002](0002-asynchronous-processing-and-job-lifecycle.md) | Asynchronous processing with database-owned job state, leases, fencing and a reconciler | accepted; partly replaced by 0015 |
| [0003](0003-postgresql-and-object-storage.md) | PostgreSQL (including full-text search) plus S3-compatible object storage | accepted |
| [0004](0004-ocr-engine.md) | Text layer first, Tesseract for scans | accepted; PaddleOCR comparison stopped before measuring accuracy (2026-12-18) |
| [0005](0005-classification-and-extraction-baselines.md) | Calibrated TF-IDF + logistic regression, rule-based extraction, no LLM | accepted; two transformers compared, not adopted (2026-12-12) |
| [0006](0006-model-registry-and-reproducible-evaluation.md) | Database-backed registry, code-generated datasets, CI-checked evaluation | accepted |
| [0007](0007-human-review-and-confidence-routing.md) | Review routing by validated thresholds, validation rules and extractor hints | accepted |
| [0008](0008-authentication-and-document-authorization.md) | Local authentication, role permissions and document access groups | accepted |
| [0009](0009-self-hosted-inference.md) | Self-hosted in-process inference behind a stable worker contract | accepted |
| [0010](0010-semantic-search.md) | Semantic search with a self-hosted embedding model, inside the access check; no RAG | proposed (2026-12-18); stopped after slice 1, nothing built |
| [0011](0011-external-data-sources.md) | Third-party data: pinned, verified, never committed; frozen splits; "wrong and unflagged" as the safety metric | accepted; CUAD, FATURA, US federal forms and VRDU implemented; no usable source for correspondence |
| [0012](0012-embedding-novelty-guard.md) | A novelty guard in a text-embedding space in front of the classifier (1.2.2) | rejected: failed its pre-registered first stage (2026-12-11) |
| [0013](0013-deployment-hardening-and-supply-chain.md) | Least privilege per container and per-service database/storage accounts, mandatory HTTPS & internal TLS, actions pinned by SHA, Trivy and Dependabot | accepted |
| [0014](0014-scheduled-retention-and-maintenance-worker.md) | Daily retention purge on a separate maintenance worker that may only list and delete stored files | accepted; partly replaced by 0015 |
| [0015](0015-postgresql-job-queue.md) | PostgreSQL as the job queue and the maintenance timetable, without Celery and Redis | accepted (2026-12-15) |
| [0016](0016-public-demo-as-a-recording.md) | The public demo: the web app as static files, with recorded results of the samples | accepted and [published](https://huggingface.co/spaces/stefanlojka/aurora) (2026-12-17) |
