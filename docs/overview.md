# AURORA in brief

AURORA reads incoming documents, recognises their type, extracts their fields and checks them. It asks a person whenever it isn't sure, and passes only approved data on to other systems. Every value can be traced to its page, the model version that found it and the person who approved it.

The point of the project is the part around the model: deciding when a prediction may be trusted, keeping work safe when something fails, and proving afterwards who decided what. The models are deliberately simple. All numbers below were measured; the data is synthetic or openly licensed, except DocILE's invoices, which may be used for non-commercial research only.

## What works today

- **End to end, from one command.** `make up` builds and starts everything, and trains and registers the models. A document uploaded in the web app is read, classified, extracted, validated and either sent to review or offered for approval. The [five-minute tour](../README.md#quick-start) walks through it.
- **Review with evidence.** Each flagged field says why it was flagged and shows where on the page the value stands. Approval is blocked until every flagged field is resolved.
- **Traceability.** The append-only audit log records each step: OCR, prediction with model version, validation, routing and every human decision.
- **Access by group.** Users only ever see the documents of their own groups. Every list, search and fetch enforces it, and tests check it.
- **Failure safety.** Workers take work from the database under a lease. Tests kill and freeze real workers and stop the database and storage mid-document, and check that nothing is lost or done twice.
- **Model governance.** Every model version has a report and must pass quality gates before it can be promoted. CI retrains the production model and fails if any published number changes.

## What the measurements show

| Question | Result | Source |
|---|---|---|
| Does the classifier accept wrong types? | 0 wrong types accepted on 3,002 test documents from other sources. It accepts none of them at all, so nothing is automated there either. | [Case study](case-study.md#what-the-measurements-changed) |
| Does it know when it's unsure? | On 800 synthetic test documents every type is right. It flags all 225 with a layout it never saw, and none of the 575 it knows. | [Evaluation](evaluation/README.md) |
| How many reviews are unnecessary? | On 600 synthetic validation documents, 142 (23.7%) are flagged; on 41 of them nothing is wrong. 4 have an error and no flag. | [Review load](evaluation/review-load-1.1.20.md) |
| Can the rules read real documents? | On real US TV-station contracts: 145 of 160 values right (0 before), 2 wrong without a flag. On 181 more of their documents, kept unread until the rules were done: 96% of contract numbers and 91% of values right, and invoice numbers, dates and vendors found on 45 of 46, with nothing certainly wrong without a flag. | [VRDU](evaluation/README.md#model-114-the-test-splits), [reserve](evaluation/README.md#vrdus-reserve-result) |
| Were bigger models better? | Seven attempts were stopped by measurements, two fine-tuned transformers among them. Each accepted wrong types that the production model flags. | [Case study](case-study.md#what-the-measurements-changed) |
| Did measuring the OCR help? | Two faulty settings found. The character error rate on good scans fell from 12.77% to 0.61%. | [ADR 0004](adr/0004-ocr-engine.md) |

## What isn't shown

- **No real documents from the intended users.** Nothing shows how AURORA does on the documents of an actual office. On the real documents tried, everything goes to review, because the type is uncertain on unfamiliar layouts. That isn't automation yet, and not every error is marked: on 500 real invoice-like documents in unknown layouts, 27.2% of the labelled values are right and 4.6% are wrong without a flag ([DocILE](evaluation/external-docile.md#result-2026-12-22-measured-once)).
- **Extraction is rules.** They work on wording and layouts they were written for. The rules for the TV stations' forms held on 181 of their documents nothing was developed on, but those can share layouts with the documents the rules were written on. New layouts are another matter.
- **Some wrong values carry no flag**, for example 13 party names on 102 contracts filed with the SEC.
- **One host.** No replication, and backups stay on the same disk unless they are moved. Company sign-in hasn't been tried with a real provider.

The full list is in the [runbook](operations/runbook.md#known-limitations).

## How it is built

A modular monolith (FastAPI) with separate OCR, inference and maintenance workers, which communicate only through PostgreSQL. PostgreSQL also holds the job queue. Files are kept in MinIO, and people use a React web app. Connections to the web app, the database and the storage are encrypted ([details](security/internal-tls.md)). Classification uses TF-IDF with logistic regression, extraction uses rules that record where each value came from, and no language model is involved.

CI runs lint and architecture rules, all tests against real services, the model gates and evaluation check, image builds and scans, the browser tests on the full stack, and the failure tests.

## Where to look

| To see | Read |
|---|---|
| The whole story, with what failed | [Case study](case-study.md) |
| Why it is built this way | [Architecture decisions](adr/README.md) and [diagrams](architecture/diagrams.md) |
| Every measurement | [Evaluation](evaluation/README.md) |
| How it is run and what can go wrong | [Runbook](operations/runbook.md) and [threat model](security/threat-model.md) |
