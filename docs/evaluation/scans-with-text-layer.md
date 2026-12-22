# Plan: scans that bring a text layer of their own

**Status: planned and approved by the product owner (2026-12-22), before any of it was built.** Written after the [measurement on real scans](ocr-real-scans.md#pages-with-a-text-layer-the-larger-finding) and because of it. Nothing in the product has changed.

## The problem

Scanners and archives often run a page through OCR and put the text, invisibly, behind the page image. AURORA takes that text as the page's text ([ADR 0004](../adr/0004-ocr-engine.md)), as it does for a born-digital PDF, where the text is exact. Here it is another program's guess:

- **It is often wrong.** On 450 real US forms, 903 of 1,647 labelled values are in such layers (54.8%). On 120 training forms the layer has 233 of 419 values, and AURORA's own OCR reads 328.
- **Nothing warns.** The layer has no word confidence, so the review hint for poorly read words can't appear, and the confidence of a value isn't lowered.
- **The reviewer sees something else than AURORA read.** The screen shows the page image, while the value comes from hidden text. A sender could use that on purpose: an invoice that shows one amount and hides another.

**How common it is**, counted on training documents only, without reading any with OCR:

| Training documents | Documents | With such a page | Pages with a hidden layer | With a visible layer | Mixed |
|---|---|---|---|---|---|
| Registration forms (US) | 300 | 299 | 360 | 69 | 0 |
| TV stations' contracts and invoices (US) | 300 | 41 | 86 | 1 | 0 |
| Swedish authorities' letters | 1,091 | 100 | 194 | 3 | 2 |

## The change

On a page that is a scan (one image covers at least half of it, as today) and whose text layer is **hidden** (PDF text render mode 3), AURORA reads the page itself, and a rule decides which reading is kept. Hidden text is a clear sign: a born-digital page has no reason to hide its text.

Not touched:

- **Born-digital pages.** Text and boxes stay byte for byte the same.
- **Visible text over or under a large image,** for example a brochure page: that text can be exact. The 69 visible layers of the registration forms are reported, not changed.
- **The rule for turned pages,** which stays as it is for the pages this one doesn't cover.

### Which reading is kept: candidates, in this order

The first that meets every criterion below is the rule. No other is checked on the reserve.

1. **AURORA's own,** if its mean word confidence is at least 0.6 (the limit already used for turned pages). Otherwise the layer.
2. **The one with the larger share of dictionary words,** among words of 4 letters or more, using the word list the review hints use. On a tie, AURORA's own.

A third idea is left out: joining both readings. It would give text that no single reading contains, with offsets and boxes from two sources.

### Failure modes

- **OCR fails or times out on such a page:** the layer is kept, as today. The document doesn't fail for it.
- **Long documents:** reading takes about 2 seconds per page and the OCR task has 10 minutes. At most 100 such pages per document are read; the others keep their layer. A fixed number, and not the time left, so that a document always gives the same result.
- **Traceability:** the OCR artifact records per page whether a hidden layer was replaced or kept, and why. The page's method is `ocr` when AURORA's reading is used.
- **Hidden text that disagrees:** the share of common words is recorded with it. Warning a reviewer about a large difference is a possible next step, not part of this one.

## Development: training documents only

| Data | What it shows |
|---|---|
| Registration forms: the 300 training documents (120 of them seen already, see above) | labelled values in the text |
| Swedish letters: the 22 of the 200 hand-labelled training letters that have such a page | dates, references and senders found by the rules |
| TV stations' documents: the 12 development contracts that have such a page | contract fields found by the rules |
| Born-digital pages of all three | nothing changes |

**Criteria, all needed:**

1. Registration forms: at least 10 percentage points more values read than from the layer, and no field more than 5 points worse. (Known from the 120: registration numbers are slightly worse, 106 against 109.)
2. Letters and contracts: no fewer correct values, and no more wrong values without a flag, each counted over all its fields.
3. The classifier of 1.1.19 auto-accepts no wrong type on the 100 letters and the 41 TV stations' documents. (The latter's orders and unclear documents are none of AURORA's types and only reported.)
4. Born-digital pages: text, boxes and confidence identical.
5. No document fails or times out that didn't before.

If neither candidate meets them, that is the result, and nothing changes.

## Check: once, on the reserve

- **Documents:** 450 of the 850 registration forms nobody has read, 150 per layout, drawn with `random.Random(44)`. The other 400 stay unread.
- **Passes if** the share of values read on pages with a hidden layer is at least 10 points above the layer's, the 95% interval of the difference (bootstrap over documents) is above 0, and no field with at least 30 values is more than 5 points worse.
- **If it fails,** the change isn't shipped, and there is no second attempt on the same documents.

The test splits of the other sources aren't read again. Their stored texts and the published results predate this change, and the reports say so.

## Release

- It changes the OCR worker and no model: 1.1.19 stays, and its evidence isn't affected (synthetic documents have no such layers).
- Documents processed earlier keep their text until they are reprocessed.
- Upgrading the project's deployment is the product owner's decision, after the check.

## What it won't show

- **Handwriting** stays unread. It is the main cause of the misses in the first measurement.
- **Extraction on real Swedish scans,** beyond the 22 letters: too few for a rate.
- **One collection decides the check.** US forms, many decades old. A modern scanner's layer can be better than those, and the rule then replaces a good reading with another good one.

## Work

1. **Step 1, the rule:** `ml/preprocessing/ocr.py` (hidden layers, the two candidates, the page limit), the record in the OCR artifact, and tests with made-up PDFs: hidden and visible layers, a born-digital page with a background image, a failing OCR, more than 100 pages.
2. **Step 2, development:** a script that compares both readings on the training documents, and the choice between the candidates.
3. **Step 3, the check on the reserve,** once, then [ADR 0004](../adr/0004-ocr-engine.md), the todo list and the result here.

Reading the documents takes about 10 minutes for development and 5 for the check, in the OCR worker's image.
