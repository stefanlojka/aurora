# ADR 0007: Human review with confidence- and rule-based routing

- **Status:** accepted (2026-12-09)

## Context

Automated results go into decisions about invoices, contracts and social-insurance cases. Errors must be caught by people, and reviewer time is the main operating cost. Routing has to be explainable to the reviewer (why was this flagged?) and to an auditor (who decided what, based on which model?).

## Decision

**A document goes to review if any of these reasons apply.** Routing records each reason per document and per field, with a code and a message:

| Code | Trigger |
|---|---|
| `classification_low_confidence` | calibrated confidence < classification threshold |
| `field_missing` | a required field for the predicted type was not found |
| `field_low_confidence` | field confidence < field threshold |
| `validation_error` / `validation_warning` | deterministic rules: date format and order, IBAN checksum, positive amounts |
| `extraction_uncertain` | the extractor flagged its own match, whatever the threshold: `possibly_truncated`, `ocr_low_confidence` (a word of the value read with OCR confidence below 0.6), `currency_marks_doubled` and `total_far_from_subtotal` (a digit of the total is probably misread; [ADR 0011](0011-external-data-sources.md)), `vendor_unlabelled` (a vendor without a label may be the customer; [ADR 0005](0005-classification-and-extraction-baselines.md)) |

**Thresholds are selected on the validation split, not by hand.** The rule is: the lowest threshold whose accepted predictions reach ≥ 99% accuracy (classification) or ≥ 97% precision (fields). The thresholds ship inside the model package and are reported on test. Environment overrides exist for operations.

**Straight-through documents still need one human approval by default** (`AURORA_AUTO_APPROVE_STRAIGHT_THROUGH=false`). Turning on auto-approval is a business decision, not a technical default.

**Review mechanics:**

- Field actions are confirm, correct and reject. Rejecting a required field isn't allowed.
- Reclassification realigns the field schema.
- Approval is **blocked** until every flagged field is resolved.
- Every decision stores its before and after values, the actor, a comment and the model version.
- Approval publishes an `approved_results` row for the integration API.
- **An approved result stays published while its document is reprocessed and reviewed again.** A new approval replaces it. A rejection withdraws it, recorded as a `results.withdraw` audit event (added 2026-12-12; before that, a rejected document's earlier result stayed published). Since 2026-12-13 deleting a published document, by an admin or at the end of the retention period, is recorded the same way, with its reason. The document page and the reject dialog say when an earlier run's result is still published.

**Calibration is gated one-sided.** Overconfidence error must be ≤ 0.03; overall ECE only ≤ 0.1. Overconfidence lets errors bypass review. Underconfidence only adds review work, which is reported as the review rate.

## Alternatives considered

- **Hand-picked thresholds** (for example 0.9): simple, but unjustifiable and silently wrong after retraining.
- **Top-k margin or entropy instead of calibrated probability:** harder to explain and to gate.
- **Review only invalid results:** misses wrong-but-valid values. A truncated party name passed validation with confidence 0.88 during development, which is why extractor hints exist.

## Consequences

- **Measured cost** (1.1.1 to 1.1.5, synthetic test; the same classifier):
  - The classification threshold of 0.971 sends **28.1%** of documents to review, although all of them were correct. Calibration is underconfident.
  - At the field threshold of 0.475 (extractors `rules-1.3.0` to `rules-1.7.0`; `rules-1.2.0` gave the same threshold), 99.97% of fields are auto-accepted, at 98.2% precision. In 1.0.0 (`rules-1.1.0`) the threshold was 0.539 and test precision 96.8%, slightly below the 97% validation target. The threshold is re-selected whenever the extractor changes, which means a new model version.
- **On third-party documents** the synthetic-only 1.1.1, 1.1.2 and 1.1.3 auto-accept none of CUAD's 102 test contracts and none of FATURA's 2,000 test invoices: all of them go to review. 1.1.4 has the same classifier and was measured on CUAD, with the same result. 1.2.1, trained on those sources' training splits as well, auto-accepts 99 and 2,000, with no wrong type accepted ([ADR 0011](0011-external-data-sources.md)).
- **The next improvement is recalibration**, measured against the same gates, to cut the needless review load without raising overconfidence.
- **A withdrawal isn't pushed to integration clients.** A client that already fetched the result keeps its copy until it asks for that document again and gets 404. AURORA records every change of a published result in the order it is saved (`result_changes`), and since 2026-12-13 a client can poll that list, `GET /integration/v1/changes` ([plan](../api/withdrawn-results.md)).
- The review rate is exported as a metric. An alert fires when it shifts (`AuroraReviewRateShift`), serving as a proxy for drift or a bad promotion.
