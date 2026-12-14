# Development Roadmap

## Planning assumptions

Eight weeks at approximately 15--20 hours per week (roughly 120--160
hours total). The schedule is a target, not a reason to compromise
quality. If time is limited, complete the core workflow before stretch
goals.

## Week 1 --- Requirements and architecture

-   Define user roles, use cases and acceptance criteria.
-   Specify functional and non-functional requirements.
-   Create C4 context/container diagrams and initial component diagram.
-   Design core data model and API contracts.
-   Set up repository, CI and Docker Compose skeleton.
-   Write initial ADRs.

**Deliverable:** architecture specification and runnable skeleton.

## Week 2 --- Ingestion and workflow foundation

-   Implement upload API and file validation.
-   Store originals in object storage.
-   Persist document metadata and processing state.
-   Add queue and asynchronous job lifecycle.
-   Implement status tracking and failure states.

**Deliverable:** end-to-end ingestion pipeline.

## Week 3 --- OCR and preprocessing

-   Integrate OCR.
-   Normalize extracted text.
-   Preserve page references and extraction artifacts.
-   Handle malformed/unsupported files.
-   Add representative tests.

**Deliverable:** reliable text extraction service.

## Week 4 --- Classification and extraction

-   Prepare and version a labeled dataset.
-   Train a classical classification baseline.
-   Compare with a transformer model if feasible.
-   Implement initial field extraction.
-   Add evaluation scripts and model registry/version metadata.

**Deliverable:** measurable ML inference service.

## Week 5 --- Workflow and human review

-   Implement validation rules.
-   Build document review UI with source preview.
-   Allow reviewers to confirm/correct/reject fields and
    classifications.
-   Record reviewer identity, timestamp and changes.
-   Set confidence thresholds based on evaluation.

**Deliverable:** complete human-in-the-loop workflow.

## Week 6 --- Model lifecycle and observability

-   Version datasets and models.
-   Make training/evaluation reproducible.
-   Store evaluation reports.
-   Track prediction and operational metrics.
-   Add basic drift indicators/alerts if feasible.

**Deliverable:** demonstrable ML lifecycle and monitoring.

## Week 7 --- Enterprise hardening

-   Implement RBAC and authorization tests.
-   Review tenant/document isolation if applicable.
-   Add integration and end-to-end tests.
-   Test retries, duplicate jobs and worker failures.
-   Document threat model, backup and deployment approach.

**Deliverable:** secure, resilient release candidate.

## Week 8 --- Release and documentation

-   Deploy a reproducible demo.
-   Prepare synthetic demonstration data.
-   Finish architecture diagrams and ADRs.
-   Write setup, API, security and operations documentation.
-   Record a short demo video.
-   Prepare an architectural case study and trade-off discussion.

**Deliverable:** documented, demo-ready release.

## Priority rule

If schedule pressure occurs, prioritize in this order: 1. Working
end-to-end document workflow 2. Measured classification and extraction
3. Human review and audit trail 4. Security and automated tests 5.
Architecture and operational documentation 6. Semantic search/RAG 7.
Kubernetes and advanced drift monitoring

## Implementation notes

As of 2026-12-14. **The weekly schedule wasn't followed:** the repository's first commit (2026-12-09) already holds the platform from end to end, and the work since then measured, corrected and hardened it. The weeks are therefore best read as a list of contents. Seven of the eight deliverables exist in full, and week 8 lacks the video.

| Week | State | Where | Different from the plan |
|---|---|---|---|
| 1 Requirements and architecture | Done | [01](01-product-requirements.md), [diagrams](architecture/diagrams.md), [ADRs](adr/README.md) | Non-functional requirements are spread over [04](04-security-governance.md), [05](05-testing-quality.md) and [06](06-infrastructure-operations.md), without targets for speed or availability |
| 2 Ingestion and workflow | Done | [ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md), [ADR 0003](adr/0003-postgresql-and-object-storage.md) | |
| 3 OCR and preprocessing | Done | [ADR 0004](adr/0004-ocr-engine.md) | Accuracy is measured on machine-made pages only, not on real scans |
| 4 Classification and extraction | Done | [evaluation](evaluation/README.md), [ADR 0005](adr/0005-classification-and-extraction-baselines.md) | Two transformer models were compared and not adopted. Fields are found by rules, not by a trained model |
| 5 Workflow and human review | Done | [ADR 0007](adr/0007-human-review-and-confidence-routing.md) | |
| 6 Model lifecycle and observability | Done | [ADR 0006](adr/0006-model-registry-and-reproducible-evaluation.md), [06](06-infrastructure-operations.md#implementation-notes) | AURORA has its own model registry. The drift indicator is one alert on the review rate |
| 7 Enterprise hardening | Done | [threat model](security/threat-model.md), [failure tests](operations/failure-tests.md), [backups](operations/backups.md) | Access groups instead of tenants. Passwords and API keys instead of single sign-on |
| 8 Release and documentation | Done except the video | [README](../README.md), [runbook](operations/runbook.md), [API](api/README.md), [case study](case-study.md) | The demo runs on one computer with documented commands and isn't hosted. The case study is a draft |

**The priority rule was kept:** points 1 to 5 are built. Of points 6 and 7, only full-text search and the review-rate alert exist; semantic search, RAG and Kubernetes don't.

**Added beyond the plan:**

- Measurements on third-party documents: contracts, invoices and US federal forms ([ADR 0011](adr/0011-external-data-sources.md)).
- Quality gates that a model must pass before promotion and rollback ([ADR 0006](adr/0006-model-registry-and-reproducible-evaluation.md)).
- A separate database, storage and queue account for each service, and scans of images and dependencies in CI ([ADR 0013](adr/0013-deployment-hardening-and-supply-chain.md)).
- Encrypted daily backups with a restore test ([backups](operations/backups.md)), and automatic cleanup ([ADR 0014](adr/0014-scheduled-retention-and-maintenance-worker.md)).
- A list of changes for connected systems, so that they learn about withdrawn results ([withdrawn results](api/withdrawn-results.md)).
- Pages that work on a phone ([phone layout](architecture/phone-layout.md)).

What comes next is on the [to-do list](todo.md).
