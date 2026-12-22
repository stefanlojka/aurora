# Plan: warn when a scan's text layer doesn't match its picture

**Status: planned and approved by the product owner on 2026-12-22, before either candidate was tried.** It follows from the [attempt to replace such layers](scans-with-text-layer.md#result-2026-12-22-neither-rule-passes), which failed.

## What it is for

On a scan that brings its own text, AURORA takes the values from that text while the reviewer sees the picture. Two things can go wrong:

1. **By accident:** the scanner's OCR misread the page.
2. **On purpose:** the text says something else than the picture. An invoice can show one amount or IBAN and carry another in its hidden text. If nothing else is doubtful, it passes without a person comparing the two.

**The training documents only support the second reason.** Counted before writing this plan, on the documents of the earlier attempt with today's rules:

| Labelled values found on documents with such a page | Right | Wrong |
|---|---|---|
| Without a flag | 51 | **0** |
| With a flag | 10 | 7 |

No wrong value gets through unflagged today, so on these 51 values a warning could only add work. That is a small sample: the true share of wrong ones could still be up to 5.7%. The layers' weakness shows elsewhere, as values that aren't found at all, and a warning on found values doesn't help there.

So this is a **security control with a price in extra reviews**, not an accuracy improvement. It is judged as one.

## The change

- **Which pages:** every scan (one image covers at least half of the page) whose text layer is used, whether that text is hidden or visible. Checking hidden text only could be avoided by drawing the same text visibly under the image.
- **What happens:** the page is also read with Tesseract, and that reading is stored in the OCR artifact beside the layer. The layer stays the page's text; values, offsets and boxes don't change.
- **The comparison** is the one that already exists for misread names (`ml/extraction/readings.py`): what does the other reading have at the place of the value? If it differs, the field gets the new hint `text_differs_from_page`, and the reviewer sees what was read there.
- **All kinds of fields,** not only names: amounts, dates, numbers and IBANs matter most here.

### Two candidates, in this order

The first that meets every criterion is the rule.

1. **Any difference** in letters or digits, as for names today.
2. **Any different digit; for letters, only a large difference** (less than half of the longer text's characters agree). One misread letter in a sender's name is then no reason for a review. The weakness: a small change to a name isn't noticed.

### Failure modes

- **Our reading fails, times out, or the page is beyond the limit of 100 per document:** the values of that page get the hint "couldn't be compared with the page". A control that switches itself off silently would be worth little.
- **Nothing readable at that place:** counts as a difference.
- **Not covered:** pages where the image covers less than half, white or tiny text in a born-digital PDF, and a value that is absent from the picture's reading and wasn't extracted. The threat model must say so.

## Development: training documents only

No page has to be read again: both readings of these documents are stored.

| Data | What it shows |
|---|---|
| The 51 right, unflagged values above (22 hand-labelled letters, 11 contracts) | extra reviews |
| The same 51 values, each replaced in the layer by another value of its kind, and once with a single character changed | whether a mismatch is noticed |

**Criteria, all needed:**

1. **Replaced values:** at least 95% flagged.
2. **A single changed digit** in an amount, date or number: at least 95% flagged.
3. **Extra reviews:** at most 5 of the 51 right values (10%) newly flagged.
4. Text, boxes, values and confidences don't change on any page, and born-digital pages aren't read.

**Known beforehand:** our reading loses 5 of 13 right reference numbers on these letters. Not all of them have to differ at the value's place, but candidate 1 may well fail the third criterion, and the second may too. If both do, nothing is built.

## Check: once

- **Extra reviews:** the 74 letters with such a page that nobody labelled by hand, and the 9 invoices. Their readings are stored, but no difference in them has been counted. At most 15% of the values that pass without a flag today may be newly flagged. The labels aren't needed: every new flag counts as a cost, even one that is justified.
- **Mismatch:** the same replacement on those values, at least 95% flagged.

If the check fails, it isn't shipped and there is no second attempt on the same documents. The reserve of 850 forms isn't used: the extraction rules have no fields for it.

## Release and cost

- **Time:** the attempt measured a median of 5 to 12 seconds more per document with such a page, 163 seconds at most, with 5 documents at once. Other documents cost nothing.
- **What changes:** the OCR worker, the extraction rules (a new version, so a new model package with the same training data) and the review screen's message. The deployment upgrade is a separate decision.
- **With it:** tests, a failure test for the failed reading, a metric, the runbook, the threat model, and ADRs 0004 and 0007.

## Steps

1. **Development:** compare both candidates on the stored readings. Stops here if neither passes.
2. **Build** the chosen rule with its tests and documents.
3. **Check** once, then the result here and in the todo list.
