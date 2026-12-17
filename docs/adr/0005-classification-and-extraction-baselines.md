# ADR 0005: Calibrated linear classifier and rule-based extraction as baselines; no LLM

- **Status:** accepted (2026-12-09). The transformer comparison was run on 2026-12-12: neither model met the pre-registered criterion, so the decision stands.
- **Evidence:** [docs/evaluation](../evaluation/README.md)

## Context

The task is to classify five document types and extract 3–7 typed fields per type, with provenance (page, span, boxes) and confidence scores good enough to route work to humans. The project principle is to use the simplest reliable method for each task and not to use an LLM for everything. Every claim must be measured.

## Decision

**Classification.**

- Features: TF-IDF on word 1–2-grams plus character 3–5-grams. Character n-grams tolerate OCR noise.
- Model: multinomial logistic regression with **sigmoid calibration** fitted on the validation split.
- Measured inference latency: classifier p50 1.36 ms, extractor p50 0.05 ms per document (single thread, arm64 laptop; see the [1.0.0 report](../evaluation/document-classifier-1.0.0.md#inference-latency)).

**Extraction.**

- A rule-based extractor (`ml/extraction`): per-field anchored regular expressions with a strength, plus typed parsers that normalize dates, amounts, IBANs (with checksum) and names.
- Confidence = rule strength × parse quality × OCR confidence × candidate agreement.
- Rules can attach explicit review hints when a match may be incomplete or misread: `possibly_truncated`, `ocr_low_confidence` (from the OCR's per-word confidence, which the extractor receives with the text), `currency_marks_doubled` and `total_far_from_subtotal` ([ADR 0011](0011-external-data-sources.md)), and from `rules-1.10.0` `ocr_readings_differ` for names of people that a second reading of the scanned page reads with other letters ([ADR 0004](0004-ocr-engine.md)). The extractor receives the second reading's words and their places with the text, and the field carries what the second reading has there (`second_reading`).
- Since `rules-1.7.0` an invoice's vendor read without a label (`Vendor:`, `Supplier:`, `Seller:`) always gets the hint `vendor_unlabelled`. On real invoices such names were mostly label words, the customer or its agency ([evidence](../evaluation/README.md#vendor-names-a-fix-then-a-model-that-chooses-planned)). Since `rules-1.17.0` the name under `Remit To`, `Remit Address` or `Payment To:` on the page takes their place. It is less certain than a `Vendor:` label (0.85), and a station's call sign or another single word less still (0.6); a single word that is no call sign gets `name_implausible`, and different names on the pages give none ([evidence](../evaluation/README.md#rules-1170-whom-an-invoice-is-paid-to-model-1115)).
- Since `rules-1.8.0` an empty `due_date`, `end_date` or `contract_value` gets the hint `likely_missed` when its label is printed with a fitting value close behind it. The extraction then carries the label's place and no value. Routing turns it into a reason to review ([ADR 0007](0007-human-review-and-confidence-routing.md), [evidence](../evaluation/README.md#warn-about-likely-misses-planned)).
- Since `rules-1.9.0` dates are also read with the year first and slashes (`2024/07/26`, where the month always comes second) and with dashes (`07-26-2024`, in the document's own order like dates with slashes). A date with dashes that touches a digit, or a letter or hyphen, is part of a reference and isn't read. `incapacity_from` and `incapacity_to` are read one at a time where the pair can't be read, only directly beside the wording of a sick-leave period. The other date stays empty, so the document goes to review. Dates written in separate boxes (`03 /21 _ / 2023`) are read on five US forms, month first, only with the form's own label ([evidence](../evaluation/date-formats.md)).
- Since `rules-1.10.0` a contract's start date is also read from `valid from … until …`, only with both dates. `Valid from` alone can be the date of an attachment, so the field stays empty and a person looks. Details in the [evaluation](../evaluation/date-formats.md#after-117-contracts-that-are-valid-from).
- Since `rules-1.11.0` an amount with a minus sign, in brackets or with unusual separators gets the hint `amount_unclear`, and no pattern takes quadratic time on blank lines ([evidence](../evaluation/README.md#rules-1110-amounts-printed-in-an-unusual-way-model-119)).
- Since `rules-1.12.0` an optional field that wasn't found also gets the hint `likely_missed` when a scan damaged its label or its value (`Payment. due`, `June 14. 2026`), and a letter's reference number is covered too. No value is proposed ([evidence](../evaluation/README.md#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110)).
- Since `rules-1.13.0` a contract that states no start date gets the date of its opening sentence (`entered into as of March 1, 2019`) as a proposal, always with the hint `start_date_is_agreement_date`: the day an agreement was made isn't always the day it starts, so a person checks it ([evidence](../evaluation/README.md#rules-1130-the-date-of-the-agreement-as-a-proposed-start-date-model-1111)).
- Since `rules-1.15.0` an invoice, contract, application or reference number has at least one digit. Before, the word behind an empty label became the number (`SUPPLIER`, `LATER`), with high confidence. An empty number goes to review, except an optional letter reference with no sign of a value ([evidence](../evaluation/README.md#rules-1150-a-number-has-at-least-one-digit-model-1113)).
- Character spans are mapped to OCR word boxes for highlighting. Since `rules-1.6.0` the extractor can also use the boxes: where the text gives no `contract_number`, it takes the number directly right of `Contract #` (or, weaker, `Contract`) on the page. Since `rules-1.16.0` it does the same for an invoice's number and date (`Invoice #`, `Invoice Date`; [evidence](../evaluation/README.md#rules-1160-invoice-numbers-and-dates-beside-their-label-model-1114)). A PDF's text can list labels and values apart. This is still a rule, not a layout-aware model ([evidence](../evaluation/README.md#step-2-the-position-of-words-planned)).

**Deterministic validation rules** (app side) check date order, IBAN checksums and positive amounts, independently of the models.

**No LLM and no RAG.** Search is authorization-filtered PostgreSQL full-text search. ADR topic 10 (RAG authorization and citation) does not apply.

## Alternatives considered

| Option | Status |
|---|---|
| Fine-tuned transformer classifier | **Measured on 2026-12-12, not adopted** ([result](../evaluation/README.md#transformer-comparison-pre-registered)). `bge-small-en-v1.5` and multilingual DistilBERT, trained on the same synthetic data, also reach macro-F1 1.0 and send almost nothing to review. But they auto-accept wrong types on left-out layouts (396 and 725 of 2,400; TF-IDF 0) and on third-party documents (110 and 26 of 3,002; TF-IDF 0), at about 30 times the latency. The pre-registered temperature scaling collapsed on an error-free validation split, so bge-small got a [follow-up](../evaluation/README.md#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only) with a calibration that can't collapse. It failed as well: the 22 left-out-layout documents it accepted were all wrong, and no threshold separates its right answers from its wrong ones. |
| Layout-aware extraction (LayoutLMv3, Donut) | Deferred. It needs labeled real layouts, and its licenses and compute don't fit this scope. The measured weakness of rules on unseen layouts (some fields F1 0.0) is the strongest argument for it. |
| LLM extraction (prompted) | Rejected for now. It is non-deterministic, hard to calibrate, exposes data if hosted, and brings a prompt-injection surface from document content. A self-hosted LLM could later be a *fallback candidate generator* behind the same validation and review. |
| Isotonic calibration | Not chosen: it needs more validation data per class. The current sigmoid calibration is measurably *under*confident (see [ADR 0007](0007-human-review-and-confidence-routing.md)), so recalibration was to be the next experiment. Temperature scaling was tried on a model also trained on third-party documents and failed the left-out-layout gate, and the unnecessary reviews turned out to have another cause ([plan](../evaluation/unnecessary-reviews.md)). |

## Consequences

- The system is fast and explainable. Every extracted value points at a rule and a text span. The models are small and train on a laptop CPU in the `init` job; training time has not been benchmarked.
- Rules don't generalize to unseen phrasing. Fields missing on held-out layouts are routed to review as `field_missing`; they are not wrong silently.
- Testing found three extractor defects (IBAN across line breaks, amounts truncated inside numbers, wrapped party names). Each was fixed with a regression test, and the before/after numbers are recorded in the evaluation README.
