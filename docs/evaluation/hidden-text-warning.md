# Plan: warn when a scan's text layer doesn't match its picture

**Status: planned and approved by the product owner on 2026-12-22, before either candidate was tried. Step 1 ran the same day and neither passed ([result](#result-of-step-1-2026-12-22-neither-candidate-passes)), mostly because of a bug in AURORA's word boxes. With the bug fixed and the same candidates and limits, **candidate 1 passes** ([second run](#second-run-of-step-1-2026-12-22-with-the-boxes-fixed-candidate-1-passes)). The single check, run before building anything, **passes too, with a weakness on invoices** ([result](#result-of-the-check-2026-12-22-it-passes-invoices-are-the-weak-spot)). It was then **built the same day**, with a setting to turn it off ([what was built](#built-2026-12-22)). It follows from the [attempt to replace such layers](scans-with-text-layer.md#result-2026-12-22-neither-rule-passes), which failed.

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

## Result of step 1 (2026-12-22): neither candidate passes

Counts from `scripts/evaluate_hidden_text_warning.py`, in [`hidden-text-warning.json`](hidden-text-warning.json) as of commit `8e3acf9`; the file now holds the second run.

| On the 51 right, unflagged values | Limit | 1: any difference | 2: any digit, or much of the text |
|---|---|---|---|
| Replaced by another value: noticed | at least 95% | 51 of 51 | 51 of 51 |
| One digit changed: noticed | at least 95% | 51 of 51 | 51 of 51 |
| **Right values newly flagged** | **at most 5** | **7** | **7** |
| **Passes** | | **no** | **no** |

All seven are dates (5) and reference numbers (2) of the Swedish letters. They were looked at after the result was known:

- **Six aren't misread.** Our reading has the same value on the page, but not where AURORA says it is: on these pages every word's box has a height of zero and lies on the baseline, so nothing is found at the value's place.
- **One** has other text at that place, and the date isn't in our reading at all.

**The cause is a bug in AURORA's word boxes.** `_pdf_text_layer` uses PDFium's tight box around each character's shape. Some scanning software hides its text in a font without shapes, and the box is then flat.

| Training documents | Pages with a hidden layer | With flat boxes | Documents |
|---|---|---|---|
| Swedish authorities' letters | 194 | 49 | 23 |
| TV stations' documents | 86 | 0 | 0 |
| Registration forms | 360 | 0 (on 2, single words) | 0 |

None of the 3,049 born-digital pages of the letters and TV stations' documents has them. The bug matters without any warning: the review screen marks a value by its box, and the rules use boxes to find a value beside its label. PDFium's other kind of box, which takes the height from the font, has a usable height on all 49 pages.

**Not tried:** the same candidates with the boxes repaired. That is a new attempt designed after seeing this result, and needs a decision. The documents set aside for the check are still unused: no difference in them has been counted, only the height of their boxes.

### Second run of step 1 (2026-12-22), with the boxes fixed: candidate 1 passes

**This is a second attempt, decided after seeing the first result.** The candidates, the values and the limits are the same. Only the word boxes changed: a word whose box is flat gets the one from the font's size ([ADR 0004](../adr/0004-ocr-engine.md)). The letters and the TV stations' documents were read again in the worker's image; the layers' text and our own readings came out identical, and no extracted value, confidence or hint of the letters changed.

| On the 51 right, unflagged values | Limit | 1: any difference | 2: any digit, or much of the text |
|---|---|---|---|
| Replaced by another value: noticed | at least 95% | 51 of 51 | 51 of 51 |
| One digit changed: noticed | at least 95% | 51 of 51 | 51 of 51 |
| Right values newly flagged | at most 5 | 1 (was 7) | 1 (was 7) |
| **Passes** | | **yes** | yes |

Candidate 1 comes first in the plan, so it is the rule. The one flag left is the date that our reading doesn't have.

**What this doesn't show:** the replaced values are the easy part, since a replaced value differs from the page unless our reading is wrong in exactly the same way. The number that can still go wrong is the extra reviews, on documents that played no part here. That is what the check below measures.

## Result of the check (2026-12-22): it passes, invoices are the weak spot

Run once, before the build and not after it as planned: it only needs the stored readings, and a failure would have saved the build. Counts in [`hidden-text-warning-check.json`](hidden-text-warning-check.json). The letters are 75 and not 74, because one of the hand-labelled ones has no page that counts as hidden text here.

| | Limit | Result |
|---|---|---|
| Replaced by another value: noticed | at least 95% | 149 of 149 |
| **Values newly flagged, of those that pass without a flag today** | **at most 15%** | **12 of 150 (8.0%)** |
| **Passes** | | **yes** |
| One digit changed: noticed (reported only) | | 143 of 143 |

One value couldn't be compared, because it isn't on a page with hidden text.

**The two sources differ a lot:**

| | Documents | With a new flag | Values newly flagged |
|---|---|---|---|
| Swedish letters | 75 | 5, all of which have another flagged field already | 5 of 119 |
| US TV invoices | 9 | **5, none of which has another flagged field** | 7 of 31 |

The limit was set for both together, and the letters are most of the values. On the invoices alone, 23% are flagged. Nine old, poorly scanned invoices are few, but invoices are what the warning is mainly for.

**The 12 flags, looked at after the check:** on 7 our reading has the same value on the page, but not exactly at that place, or with the label beside it. On the other 5 our reading doesn't have the value at all. At least one of these looks like an error in the hidden text, an invoice number that is no number. The pictures weren't compared by eye.

**Not adjusted:** ignoring a flag when the value stands elsewhere on the page would remove most of these. It would also let someone replace the total by another amount printed on the same page, so it isn't an obvious improvement. The check is used up, and any such change needs new documents.

### The check as planned

- **Extra reviews:** the 74 letters with such a page that nobody labelled by hand, and the 9 invoices. Their readings are stored, but no difference in them has been counted. At most 15% of the values that pass without a flag today may be newly flagged. The labels aren't needed: every new flag counts as a cost, even one that is justified.
- **Mismatch:** the same replacement on those values, at least 95% flagged.

If the check fails, it isn't shipped and there is no second attempt on the same documents. The reserve of 850 forms isn't used: the extraction rules have no fields for it.

## Built (2026-12-22)

- **OCR worker:** every scan whose text layer is used, hidden or visible, is also read from its picture, and the OCR artifact keeps the words and their places (`picture`). `AURORA_OCR_CHECK_TEXT_LAYERS=false` turns it off.
- **Extraction rules 1.22.0, model 1.1.20:** the hints `text_differs_from_page` and `page_not_compared`, for all kinds of values. On the 287 values of the stored documents, the built rule flags exactly those the measuring script flags.
- **Different from the plan:**
  - *No limit of 100 pages:* documents have at most 30 pages.
  - *These readings come last,* after the pages that have no text. A long document can't fail because of them; what isn't read when the OCR's time is over counts as not compared.
- **Known limit:** a tilted page is straightened before it is read, and the places are then those of the straightened page. A value may be flagged for that alone. The measurements above include this.

## Release and cost

- **Time:** the attempt measured a median of 5 to 12 seconds more per document with such a page, 163 seconds at most, with 5 documents at once. Other documents cost nothing.
- **What changes:** the OCR worker, the extraction rules (a new version, so a new model package with the same training data) and the review screen's message. The deployment upgrade is a separate decision.
- **With it:** tests, a failure test for the failed reading, a metric, the runbook, the threat model, and ADRs 0004 and 0007.

## Steps

1. **Development:** compare both candidates on the stored readings. Stops here if neither passes.
2. **Build** the chosen rule with its tests and documents.
3. **Check** once, then the result here and in the todo list.
