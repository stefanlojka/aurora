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
| `field_likely_missed` | `due_date`, `end_date` or `contract_value` was not found, but its label is printed with a fitting value after it (since 1.1.6; [evidence](../evaluation/README.md#warn-about-likely-misses-planned)). Since 1.1.10 also when a scan damaged the label or the value, and for `reference_number` ([evidence](../evaluation/README.md#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110)) |
| `field_low_confidence` | field confidence < field threshold |
| `validation_error` / `validation_warning` | deterministic rules: date format and order, IBAN checksum, positive amounts; as a warning, characters in numbers and company names that look misread (since 2026-12-16) |
| `ocr_checks_skipped` | the OCR's details of the document can't be read, so its confidence and the second reading weren't checked (since 2026-12-15) |
| `extraction_uncertain` | the extractor flagged its own match, whatever the threshold: `possibly_truncated`, `ocr_low_confidence` (a word of the value read with OCR confidence below 0.6), `currency_marks_doubled` and `total_far_from_subtotal` (a digit of the total is probably misread; [ADR 0011](0011-external-data-sources.md)), `amount_unclear` (an amount with a minus sign, in brackets or with unusual decimals; since `rules-1.11.0`), `vendor_unlabelled` (a vendor without a label may be the customer; [ADR 0005](0005-classification-and-extraction-baselines.md)), `start_date_is_agreement_date` (a contract's start date that is only the day the agreement was made; since `rules-1.13.0`, [evidence](../evaluation/README.md#rules-1130-the-date-of-the-agreement-as-a-proposed-start-date-model-1111)), `number_cut_off` (more digits right behind an invoice, contract, application or reference number; since `rules-1.14.0`, [evidence](../evaluation/README.md#rules-1140-numbers-the-scan-cut-off-model-1112); since `rules-1.20.0` also digits and digit-like letters right behind an amount), `word_misread` (a word in a name, a company or a subject that the OCR's dictionary knows only with a letter read differently, such as `Adrninistrative`; since `rules-1.20.0`, [evidence](../evaluation/misread-words.md)), `digit_misread` (a number that ends in a letter that looks like a digit, such as `REF1200O`; a letter between two digits is the validation rule `number_characters`; since `rules-1.20.0`), `ocr_readings_differ` (a second reading of the scanned page, with Swedish data only, has other letters where a person's name was read; the reason shows what it read; [ADR 0004](0004-ocr-engine.md)) |

**Thresholds are selected on the validation split, not by hand.** The rule is: the lowest threshold whose accepted predictions reach ≥ 99% accuracy (classification) or ≥ 97% precision (fields). The thresholds ship inside the model package and are reported on test. Environment overrides exist for operations.

**An operator can settle unclear dates** (added 2026-12-14). With `AURORA_DATE_ORDER=day-first`, the hint `date_order_unknown` no longer sends a field to review, unless something on the document puts the month first. It's off by default, because only the operator knows where the documents come from, and it's wrong for installations that receive American documents. The routing lists the dates it settled. Values don't change: unclear dates are read day first either way. [Evidence](../evaluation/unnecessary-reviews.md#step-2-now-a-setting-for-the-operator-built-2026-12-14).

**A date that can only be day first isn't questioned** (added 2026-12-16). `date_order_unknown` no longer sends a field to review when the month-first reading would break a validation rule (due before issued, a period that ends before it starts, or dated after the upload) and the day-first reading breaks none. It stays when anything on the document puts the month first. Values don't change, and the routing lists the dates (`dates_settled_by_elimination`). The risk that remains is an American document dated in the future. With `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on, such a document can be published without a person looking at it, if nothing else is flagged. [Evidence](../evaluation/unnecessary-reviews.md#step-5-dates-that-can-only-be-day-first-built-2026-12-16).

**A date that only fits the document's terms day first isn't questioned** (added 2026-12-16). The same holds when an invoice is due exactly as many days after its date as it says, or a contract runs for whole years, and neither is true month first. This is strong evidence, not proof. The routing lists the dates (`dates_settled_by_terms`). On 32 US forms and 277 documents rewritten with American dates, it removed no warning. [Evidence](../evaluation/unnecessary-reviews.md#step-6-dates-that-fit-the-terms-and-vendors-at-the-top-of-the-page-built-2026-12-16).

**On an invoice that states no terms, a usual term counts too** (added 2026-12-19). The same holds when the invoice is due a usual number of days after its date day first (7, 10, 14, 15, 20, 21, 28, 30, 45, 60 or 90), and not month first. That is weaker evidence than terms the invoice states, so the routing lists these dates apart (`dates_settled_by_usual_terms`). On 99 invoices rewritten with American dates and on the third-party documents, it removed no warning. [Evidence](../evaluation/unnecessary-reviews.md#step-7-a-usual-payment-term-on-invoices-that-state-none-built-2026-12-19).

**A vendor at the top of the page isn't questioned** (added 2026-12-16). `vendor_unlabelled` no longer sends an invoice to review when the name stands alone on one of the first three lines and no other unlabelled company has a line of its own. It stays when people have approved invoices with this name in the access group, but none with this IBAN. The review page says why there is no question, and the routing stores `vendor_settled_by_letterhead`. The risk that remains is a customer's address at the top without a label. With `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on, such an invoice can be published without a person looking at it, if nothing else is flagged, also when the supplier is new. [Evidence](../evaluation/unnecessary-reviews.md#step-6-dates-that-fit-the-terms-and-vendors-at-the-top-of-the-page-built-2026-12-16).

**Numbers and company names that look misread are questioned** (added 2026-12-16). A letter between digits (`2O23`), one between a usual prefix and the digits (`REFS8253`) or a digit inside a word (`Si1verdal`) sends the field to review. It's a warning from the validation rules, not an error: a real number can look like this, so a person may confirm it, and no value is changed. On synthetic validation, documents with an error and no flag fall from 29 to 21, with no more unnecessary reviews. On real invoice images it finds 3 of 13 such errors. A company whose real name looks like this is questioned on every invoice, also when the supplier is known. [Evidence](../evaluation/unnecessary-reviews.md#the-other-side-errors-nobody-is-warned-about-built-2026-12-16).

**A known supplier's name isn't questioned** (added 2026-12-14). `vendor_unlabelled` no longer sends an invoice to review once people have approved two other invoices in the same access group with the same vendor name and the same IBAN. Automatic approvals and withdrawn results don't count. The same name with another IBAN is still questioned, because that is how invoice fraud looks. The review page says why there is no question, and the routing record and `routing.decided` hold the number of invoices. Other departments' approvals don't count, because the note would tell one department about another's suppliers. With `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on, such an invoice can be published without a person looking at it, if nothing else is flagged. [Plan and limits](../evaluation/unnecessary-reviews.md#step-3-suppliers-a-person-has-already-confirmed-built-2026-12-14).

**Straight-through documents still need one human approval by default** (`AURORA_AUTO_APPROVE_STRAIGHT_THROUGH=false`). Turning on auto-approval is a business decision, not a technical default.

**Review mechanics:**

- Field actions are confirm, correct and reject. Rejecting a required field isn't allowed.
- Reclassification realigns the field schema. It holds for the current run: processing the document again starts from the new prediction (since 2026-12-15; before, the old type stayed and the new fields were checked against its rules).
- Approval is **blocked** until every flagged field is resolved.
- A likely missed field shows the reviewer where its label is. The approved result names no source for it, because no value was read.
- Every decision stores its before and after values, the actor, a comment and the model version.
- Approval publishes an `approved_results` row for the integration API.
- **An approved result stays published while its document is reprocessed and reviewed again.** A new approval replaces it. A rejection withdraws it, recorded as a `results.withdraw` audit event (added 2026-12-12; before that, a rejected document's earlier result stayed published). Since 2026-12-13 deleting a published document, by an admin or at the end of the retention period, is recorded the same way, with its reason. The document page and the reject dialog say when an earlier run's result is still published.

**Calibration is gated one-sided.** Overconfidence error must be ≤ 0.03; overall ECE only ≤ 0.1. Overconfidence lets errors bypass review. Underconfidence only adds review work, which is reported as the review rate.

## Alternatives considered

- **Hand-picked thresholds** (for example 0.9): simple, but unjustifiable and silently wrong after retraining.
- **Top-k margin or entropy instead of calibrated probability:** harder to explain and to gate.
- **Review only invalid results:** misses wrong-but-valid values. A truncated party name passed validation with confidence 0.88 during development, which is why extractor hints exist.

## Consequences

- **Measured cost, all reasons** (1.1.18 and 1.1.19, synthetic validation, layouts the model knows): 148 of 600 documents are flagged, and on 47 of them nothing is wrong. 4 have an error and no flag, all with simulated OCR noise. (Before the changes of 2026-12-16: 204, 127 and 29; with 1.1.17: 136, 46 and 15.) Of documents that arrive within 30 days of their date, fewer are flagged: 133, and on 32 nothing is wrong ([report](../evaluation/review-load-1.1.19.md)). The warning for names a second reading reads differently can't show here: synthetic documents have no page images.
- **Measured cost of the thresholds** (1.1.1 to 1.1.19, synthetic test; the same classifier):
  - The classification threshold of 0.971 sends **28.1%** of documents to review, although all of them were correct. Calibration is underconfident. These are the 225 documents with a layout the model never saw; of the 575 with a known layout, none is flagged.
  - At the field threshold of 0.475 (extractors `rules-1.3.0` to `rules-1.21.0`; `rules-1.2.0` gave the same threshold), 99.97% of fields are auto-accepted, at 98.2% precision. In 1.0.0 (`rules-1.1.0`) the threshold was 0.539 and test precision 96.8%, slightly below the 97% validation target. The threshold is re-selected whenever the extractor changes, which means a new model version.
- **On third-party documents** the synthetic-only 1.1.1, 1.1.2 and 1.1.3 auto-accept none of CUAD's 102 test contracts and none of FATURA's 2,000 test invoices: all of them go to review. 1.1.4 has the same classifier and was measured on CUAD, with the same result. 1.2.1, trained on those sources' training splits as well, auto-accepts 99 and 2,000, with no wrong type accepted ([ADR 0011](0011-external-data-sources.md)).
- **Recalibration isn't the next improvement** (changed on 2026-12-14). On known layouts the type's confidence flags 1 of 600 documents, and on unseen layouts the type is often wrong, so a person should check it. The needless reviews come from `date_order_unknown` and `vendor_unlabelled` ([plan](../evaluation/unnecessary-reviews.md)).
- **Integration clients are told about withdrawals when they poll** `GET /integration/v1/changes` (since 2026-12-13, [plan](../api/withdrawn-results.md)), which lists approved and withdrawn results in the order they were saved. Nothing is pushed to them. A client that only polls `/results` keeps its copy until it asks for that document again and gets 404.
- The review rate is exported as a metric. An alert fires when it shifts (`AuroraReviewRateShift`), serving as a proxy for drift or a bad promotion.
