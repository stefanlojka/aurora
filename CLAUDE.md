# AURORA --- Project Guide

## Project at a glance

AURORA is an enterprise AI document-processing and
decision-support platform.

AURORA ingests documents, extracts text, classifies them, extracts
structured information, validates results, routes uncertain cases to
human reviewers, and exposes approved data through documented
integrations.

**Core positioning:** demonstrate how AI models can be operationalized
inside secure, reliable, auditable business workflows---not merely how
to call an LLM API.

## Read the project documentation

Use these documents as the source of truth for their respective topics:

  ---------------------------------------------------------------------------------------
  Document                                            Contents
  --------------------------------------------------- -----------------------------------
  [Product                                            Business scenario, users, use
  requirements](docs/01-product-requirements.md)      cases, MVP and acceptance criteria

  [Architecture](docs/02-architecture.md)             System boundaries, components,
                                                      processing flow, stack and
                                                      repository structure

  [AI and ML](docs/03-ai-ml.md)                       Classification, extraction,
                                                      semantic search, evaluation and
                                                      model lifecycle

  [Security and                                       Authentication, authorization,
  governance](docs/04-security-governance.md)         privacy, auditability and threat
                                                      considerations

  [Testing and quality](docs/05-testing-quality.md)   Test strategy, evaluation evidence
                                                      and quality gates

  [Infrastructure and                                 Local deployment, observability,
  operations](docs/06-infrastructure-operations.md)   reliability and operational
                                                      concerns

  [Development roadmap](docs/07-roadmap.md)           Eight-week implementation plan and
                                                      priorities

  [Architecture decisions](docs/adr/README.md)        Required ADR topics and
                                                      decision-record process
  ---------------------------------------------------------------------------------------

## Instructions for AI coding assistants

Treat this file as the entry point and the topic documents as the
detailed project specification.

1.  Before implementing a feature, read the relevant topic documents and
    applicable ADRs.
2.  Propose a short implementation plan and identify affected files
    before making broad changes.
3.  Implement one bounded vertical slice at a time.
4.  Include appropriate tests with every feature.
5.  Consider security, data integrity, failure modes, observability and
    operational impact.
6.  Do not silently change architectural boundaries or introduce
    unnecessary services.
7.  Update the relevant documentation and ADRs when implementation
    decisions change.
8.  Keep documentation consistent with the code. If a requirement is
    ambiguous, ask rather than inventing a product decision.
9.  Never commit secrets, credentials or real personal/medical data. Use
    synthetic or appropriately licensed sample data.

### Preferred implementation approach

-   Start with a modular monolith for core business capabilities.
-   Keep OCR and ML processing asynchronous and independently runnable
    as workers.
-   Start with Docker Compose; introduce Kubernetes only when there is a
    concrete need.
-   Prefer the simplest reliable AI method for each task. Do not use an
    LLM for everything.
-   Make predictions traceable to their source document, page,
    processing run and model version.
-   Use measured results only. Never invent model accuracy or
    performance claims.

## Definition of done

AURORA is complete when a reviewer can run it using documented
commands, upload a sample document, see it processed end-to-end, inspect
classification and extraction results, review uncertain predictions, and
trace all decisions. Automated tests must run in CI, authorization must
be tested, and architecture/operations documentation must match the
implementation.
