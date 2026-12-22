# Scans that bring a text layer of their own

**Status: planned and approved by the product owner on 2026-12-22, developed the same day: neither rule passes on the training documents ([result](#result-2026-12-22-neither-rule-passes)). Nothing in the product changes, and the reserve wasn't read.** Written after the [measurement on real scans](ocr-real-scans.md#pages-with-a-text-layer-the-larger-finding) and because of it. Nothing in the product has changed.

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

## Result (2026-12-22): neither rule passes

Training documents only; counts in [`scans-with-text-layer.json`](scans-with-text-layer.json), reproduced with `make hidden-layers`.

| | Today (the layer) | 1: our reading, if confident | 2: more dictionary words |
|---|---|---|---|
| Pages replaced, of 640 | | 635 | 396 |
| US forms: labelled values in the text (of 914) | 510 | 713 | 629 |
| US forms: gain (95% interval) | | 22.2 points (18.2 to 26.2) | 13.0 points (10.3 to 15.8) |
| US TV contracts: correct fields (of 39) | 20 | 34 | 34 |
| **Swedish letters: correct fields (of 82)** | **41** | **32** | **37** |
| **Swedish letters: wrong without a flag** | 0 | **2** | 0 |
| Wrong type auto-accepted | 0 | 0 | 0 |
| **Passes** | | **no** | **no** |

- **A hidden layer isn't always bad.** The US layers are old and poor. The Swedish authorities' scanners read better than Tesseract does: with rule 1, 5 of 13 correct reference numbers and 4 of 10 correct senders are lost, and 2 wrong reference numbers come without a flag. Without the letters in the criteria, rule 1 would have gone to the check.
- **Confidence doesn't tell them apart.** Our reading is confident on 635 of 640 pages, also where the layer is better. The confidence says how sure Tesseract is, not which text is right.
- **The share of dictionary words hardly differs** on the forms and the letters: for half of the pages by less than one point. What the fields need, numbers and names, isn't in a dictionary.
- **Cost:** reading the pages takes a median of 5 to 12 seconds per document with 5 documents at once, and 163 seconds for the longest letter.
- **Built differently from the plan:** the rule was first built into `ml/preprocessing/ocr.py` with its record, page limit and tests, and taken out again when it failed. Both rules now live in `scripts/evaluate_hidden_layers.py`. The two criteria about other pages and failures weren't affected by either rule.

**A lead for another attempt, seen only after these results:** replace the layer only when our reading's share of dictionary words is clearly higher. With a margin of 5 points, the letters stay at 41, the contracts go from 20 to 31, and the forms gain almost nothing (510 to 512). It would repair clearly broken layers and nothing else. The margin was picked on these same documents, so it needs a plan of its own, with other criteria than a gain on the forms.

**What stays open:** a layer's words have no confidence, and nothing tells a reviewer that a value comes from hidden text that may differ from the picture. Our reading could be used to warn and not to replace: if it has something else where the value is, the field gets a flag. That keeps the better layers and also covers text hidden on purpose. It would need a plan and a limit on extra reviews: [the plan](hidden-text-warning.md).

## Check: once, on the reserve

Not run: neither rule passed development. All 850 documents stay unread.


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
