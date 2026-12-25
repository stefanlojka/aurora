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

| Document | Contents |
|---|---|
| [Overview](docs/README.md) | Business scenario, requirements, roles, what isn't shown |
| [Architecture](docs/architecture.md) | Components, processing flow, principles |
| [Decisions](docs/decisions.md) | Architecture decisions (ADRs), one entry each |
| [AI and ML](docs/ai-ml.md) | Models, rules, data, results, language model trial |
| [Security](docs/security.md) | Access, audit, data protection, threats |
| [API](docs/api.md) | Permissions, errors, integration |
| [Operations](docs/operations.md) | Running, alerts, backup, deletion, limitations |
| [Testing](docs/testing.md) | Test layers, CI, dependencies |
| [To do](docs/todo.md) | Open items |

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
