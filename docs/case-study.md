# Case study: document intake that knows when to ask

Every figure comes from the [evaluation](evaluation/README.md), an [ADR](adr/README.md) or the [runbook](operations/runbook.md), and was checked against them on 2026-12-17. The scenario is fictional, and all documents are synthetic or openly licensed.

## In short

AURORA takes in documents, reads them, predicts their type, extracts their fields and passes approved data on to other systems. The hard part turned out not to be the predictions. It was deciding **when a prediction may be trusted without a check**, and proving afterwards who decided what.

Seven of the attempts to automate more were stopped by measurements: three trained models, two guards and two fine-tuned transformers. Each looked better than the model in production on some test. Six of them would also have accepted wrong types without a flag; the seventh misread a whole kind of document. The model in production is the most cautious one, and its caution has a price that this document doesn't hide.

## The problem

A public-sector office receives invoices, contracts, applications, medical certificates and letters. Staff read each one, type values into other systems and forward it. The work is slow, and afterwards it is hard to say who entered a value and why.

Automating this raises four requirements beyond accuracy:

- A wrong value must not slip through **unnoticed**. A missing value costs a minute; a wrong one can pay the wrong account.
- Every result must be **traceable** to its page, its model version and the person who approved it.
- People may only see the documents of **their own group**.
- A crash must never **lose** a document or leave it half processed.

## The architecture

```mermaid
flowchart LR
    U[Reviewer] --> W[Web app]
    W --> A[API: modular monolith]
    A --> P[(PostgreSQL: state, audit, search)]
    A --> S[(Object storage: originals, pages, models)]
    P -. "queue: LISTEN / SKIP LOCKED" .-> O[OCR worker]
    P -.-> I[Inference worker]
    P -.-> M[Maintenance worker]
    O --> P
    I --> P
    M --> P
    O --> S
    I --> S
    M --> S
    E[Other systems] -->|approved results only| A
```

A document is stored, read (embedded text if there is any, otherwise OCR), classified, its fields extracted and validated, and then routed. Anything uncertain or invalid is flagged with a reason. By default a person approves every document; approval is blocked until each flagged field has been resolved. The [diagrams](architecture/diagrams.md) show the details.

## Five decisions and what they cost

| Decision | Why | Cost |
|---|---|---|
| **One application, separate workers** ([ADR 0001](adr/0001-modular-monolith-and-workers.md)) | The business modules share one database and its transactions. OCR and inference are different: heavy, slow, and OCR parses untrusted files. | The API and the workers share a schema, so they are deployed together. |
| **The database owns the job state, and is the queue** ([ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md), [ADR 0015](adr/0015-postgresql-job-queue.md)) | Work is queued in the same transaction that makes it ready, so nothing is lost between a commit and a message. A lease with an attempt number makes a dead or late worker harmless, and a reconciler recovers expired leases. Until 2026-12-15 Celery on Redis carried wake-up messages; PostgreSQL already did the rest, so they went. | We own a worker runner and a scheduler (under 400 lines) instead of Celery's pool and beat, and their tests are what proves them. |
| **Simple models first** ([ADR 0005](adr/0005-classification-and-extraction-baselines.md)) | TF-IDF with logistic regression takes about 1.4 ms per document, trains in CI and can be explained. Extraction rules know where each value came from. | Rules don't transfer to wording they don't know. They mostly leave those fields empty, and a person fills them in. |
| **Thresholds are measured, not chosen** ([ADR 0007](adr/0007-human-review-and-confidence-routing.md)) | The threshold is the lowest at which accepted validation documents reach 99% accuracy. It ships inside the model package. | It is only as good as the validation documents, which is where the next section starts. |
| **Access is enforced in the queries** ([ADR 0008](adr/0008-authentication-and-document-authorization.md)) | Every list, search and fetch starts from the documents the user may see. A hidden document looks exactly like a missing one. | Local accounts only; single sign-on is left to an identity provider. |

## What the measurements changed

**Accepted** below means that the predicted type's confidence reached the threshold, so the type isn't flagged.

On 800 synthetic test documents, model 1.1.20, the release model, gets every type right. That number says little on its own, because the documents and the model share an author. It also still flags 28.12% of them as uncertain, although their types were right. All of these have a layout the model hadn't seen, and none with a known layout is flagged for its type. That turned out to be worth keeping. With one layout left out of training, the same configuration recognised only 31 of 304 medical certificates, and it called a whole layout of applications medical certificates.

Documents from other sources told more. On 3,002 test documents (contracts filed with the US SEC, invoices generated by other authors, US federal forms filled with synthetic values), **its classifier accepts none**. No wrong type gets through, and nothing is automated either. (Most of this was measured with 1.1.3, which has the same classifier and older extraction rules.) Each attempt to improve on that was tested the same way:

| Attempt | What improved | Why it isn't in production |
|---|---|---|
| **1.2.1**, also trained on third-party contracts and invoices | Accepts 99 of 102 contracts and all 2,000 invoices, no type wrong | Accepts 400 of 700 US government forms as contracts, all wrong. It had learned the source, not the type. |
| **1.3.0**, also trained on government forms | Recognises every medical form in the test | Calls every government application form a medical certificate, though it accepts none of them. Fails a gate. |
| **1.4.0**, with more application forms | Passes every gate on third-party documents | Recognises 78% of the synthetic applications, and the gate requires 80%. Trained without one synthetic layout, its configuration accepts 174 of that layout's 176 documents with the wrong type. |
| **Two novelty guards** in front of 1.2.1's configuration, one on words, one on text embeddings ([ADR 0012](adr/0012-embedding-novelty-guard.md)) | The first sends all unseen medical forms to review | The first still accepts 80 of 320 application forms as contracts, the second 320 of 400 wrong types |
| **Two fine-tuned transformers** | At most 0.75% of the synthetic test is flagged | Accept 396 and 725 wrong types of 2,400 on layouts left out of training; the production classifier's configuration accepts none |

Three lessons:

1. **A perfect test score can hide the risk.** The useful test was leaving out a whole layout or source and counting wrong types that were accepted. It is now a gate.
2. **Confidence has to be earned on mistakes.** The transformers made no error on the validation documents, so the calibration had nothing to learn from and pushed every confidence to 100%. That was a design mistake in the experiment, and the report says so. So one of the two models got a [second try](evaluation/README.md#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only) with a calibration that had errors to learn from. It failed as well: it accepted 22 documents with unseen layouts, and all 22 were wrong.
3. **Decide what counts as success before measuring.** For the later experiments the criteria were written down first. That made it possible to close them when they failed instead of adjusting them until they passed.

### Real contracts: better rules instead of a bigger model

VRDU is a public dataset of real contracts, invoices and orders from US TV stations. The classifier flagged every one of its 157 test documents, and the extraction rules found **none of the 160 labelled contract values**.

One possible answer was a model that also sees the page layout. The development documents showed a simpler cause: the rules didn't know these contracts' wording, and on many pages the contract number stands beside its label but far from it in the text. New rules for both were written on the development documents only. Then the test documents were measured a second time:

| Contract values, 160 labelled | Before (1.1.3) | After (1.1.4) |
|---|---|---|
| Correct | 0 | **145** |
| Missing | 160 | 13 |
| Wrong, without a flag | 0 | **2** |

- **The gain has a price.** Rules that find nothing are never wrong. Two values now are, and the reviewer sees them without a warning. The plan had said beforehand that from two on, the product owner decides and not the developer. They accepted it. The type of every one of these documents is flagged, so each still goes to a reviewer.
- **This was a second look.** The new rules exist because of the first result on the same test documents, which the report discloses. They cover one industry in one country.
- **The layout-aware model wasn't built.** The plan allowed an experiment only if the rules got fewer than half of the contract numbers right. They got 40 of 48.

**A last check on unread documents.** VRDU's other 182 documents were kept aside, unread, while the rules for its contracts and invoices were written. Once the rules were done, a plan fixed what would count as the rules holding, and they were measured once. On the 76 contracts, 96% of contract numbers and 91% of values were right. On the 46 invoices, numbers, dates and vendors were found on 45. Nothing was certainly wrong without a flag. These documents can share layouts with the ones the rules were written on, so this shows that the rules weren't fitted to particular documents, not that they handle new layouts. It also settles the layout-aware model for these forms: rules that read a word's place on the page were enough.

The [evaluation](evaluation/README.md#model-114-the-test-splits) has the details, and [the reserve's result](evaluation/README.md#vrdus-reserve-result) the last check.

### The OCR settings

Measuring the OCR paid off as well. It uncovered two faulty settings: a contrast step that turned background noise into speckle, and a page mode that read straight across two columns. Fixing the first cut the character error rate on good scans from 12.77% to 0.61% ([ADR 0004](adr/0004-ocr-engine.md)).

## When things fail

A library that isn't thread-safe once hung the OCR worker during development. The leases expired, the work was retried, and after the last attempt the documents were marked as failed instead of staying stuck. Once the cause was fixed, they were processed again. OCR tasks have run in separate processes since then, with time limits that are enforced.

Duplicate messages, late results and retries are covered by automated tests. Separate tests kill and freeze real workers and stop the database, the queue and the file storage while a document is being read. They check that the document recovers and that nothing is lost or stored twice. Another test restores an encrypted backup into an empty system and compares every table and file.

## Security and traceability

- The audit log is append-only: the database rejects changes to it.
- The OCR worker, which opens untrusted files, has its own database role with access to five tables, its own storage account and no signing key.
- Models are checked against their SHA-256 before they are loaded. Promotion and rollback are refused for a version that doesn't pass the current gates.
- Documents are deleted after 365 days by default. The audit trail stays, without document content.

The [threat model](security/threat-model.md) lists the remaining risks.

## What isn't solved

- **There is no evidence on real documents from such an office.** The third-party sources are the closest available, and the result there is that nearly every document goes to review. On 500 real invoice-like documents in unknown layouts, 27.2% of the labelled values are right, and 4.6% are wrong without a flag on the value ([DocILE](evaluation/external-docile.md#result-2026-12-22-measured-once)).
- **Extraction depends on known wording and layouts.** On 400 medical forms in unseen layouts it got no patient name right. None was wrong without a flag either, so a person has to enter them all.
- **Some wrong values carry no flag.** Besides the two above, 13 party names on 102 contracts filed with the SEC are wrong without a warning. Only a person who compares them with the page will notice.
- **One host.** There is no replication, so the latest backup is the recovery point.
- **Alerts reach a person only by email, once a mail server is set up**, and none comes if the host itself stops ([runbook](operations/runbook.md#alert-emails)). There is no single sign-on and no encryption at rest. Connections between the services have been encrypted since 2026-12-16 ([details](security/internal-tls.md)).

The [runbook](operations/runbook.md#known-limitations) has the full list.

## At ten times the volume

This is reasoning from the design; only the API has been measured under load.

1. **People become the bottleneck first.** Every flagged document needs attention, so a better-calibrated confidence is worth more than a faster worker.
2. **OCR is next.** It takes seconds per page where classification takes about a millisecond. More OCR workers can be started without a code change.
3. **Then the database and storage.** They would need replication and a limit on old processing runs, which are currently kept for as long as their document.
4. **The API** runs as one process on one core by default. A setting gives it more of both; with two each, it listed documents about twice as fast (320 lists a second instead of about 150).

OCR would be the first candidate for a service of its own, since it already has its own image, permissions and scaling. The rest shares transactions, and splitting it would buy little.

## What would come next

First, evidence on real, consented documents from such an office. Then a calibration that flags fewer correct results without accepting wrong ones. The first decides whether the second is worth doing, and whether layout-aware extraction, which the TV stations' contracts didn't need, is worth another look.

## Where to look

| Question | Document |
|---|---|
| How does it look in use? | The five-minute tour in the [README](../README.md) |
| Why was it built this way? | [Architecture decisions](adr/README.md) |
| Where do the numbers come from? | [Evaluation](evaluation/README.md) |
| How is it operated? | [Runbook](operations/runbook.md) |
