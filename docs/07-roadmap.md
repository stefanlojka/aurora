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
