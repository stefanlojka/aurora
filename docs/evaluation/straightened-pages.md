# Straightening tilted pages before OCR

An experiment for [ADR 0004](../adr/0004-ocr-engine.md), **adopted on 2026-12-18** ([conclusion](#conclusion-2026-12-18)). The plan and the criterion below were written on 2026-12-18, before any code for it existed. Results go in a section of their own; nothing above it changes after the first measurement.

## Plan (pre-registered 2026-12-18)

**The problem.** Tesseract reads a page tilted by 2 degrees almost as well as a straight one, but not one tilted further. In the OCR report of 2026-12-16 (seed 2024, 66 pages), the wrong characters were:

| Tilt | Wrong characters | Mean word confidence |
|---|---|---|
| 0° | 0.55% | 0.952 |
| 2° | 0.63% | 0.951 |
| 3° | 5.40% | 0.948 |
| 5° | 15.24% | 0.933 |

The confidence hardly changes, so neither a reviewer nor the review routing is warned. AURORA turns pages that are upside down or sideways, but doesn't straighten a slightly tilted one.

**The change.**

1. *Estimate the tilt* of each page before reading it, from its rows of ink. The page, reduced in size, is turned by angles up to 10 degrees either way, and the angle kept is the one where ink and white rows differ most. No Tesseract call is needed for this.
2. *Read the straightened page as well* when the tilt is at least a minimum angle. The straightened page goes through everything a page goes through today: enlarging, the noise filter and turning.
3. *Keep the straightened reading* by one of two rules, chosen during development:
   - **A:** keep it only if the existing rule for the noise filter would keep it. That rule asks for more confidence and at least 90% as many characters. A page that gave no text needs a confidence of at least 0.6.
   - **B:** keep it whenever the tilt was found.
4. *Show it.* The preview and the word boxes show the straightened page, as they do for a turned one. The OCR artifact records the angle.

**Chosen during development:** the minimum angle (0.5, 1, 1.5 or 2 degrees), rule A or B, and the estimator's details.

**Development data.**

- Generated pages with the seeds 31 and 47, which the noise filter was developed on, from the generator without its held-out layouts.
- The tilt sweep, extended to 7 and 10 degrees, and the presets from `clean` to `severe`.
- The report's seed 2024 isn't used until the measurement.

**The measurement, once.**

- `make ocr-eval` (seed 2024) with the change, compared with the report of 2026-12-16.
- The development training data the language comparison used:
  - the filled US application and medical forms (360 and 400 documents);
  - FATURA's training sample (800 invoices);
  - VRDU's development documents (counts only).
- These scans are straight, so they show what wrong estimates cost. The tilt is estimated on every page read by OCR. Only the pages where the change could act are read by Tesseract, once without the change and once with it, in the OCR worker's image. Every other page reads as before by construction. No test split, held-out layout or reserve is read (ADR 0011).

## Criterion (pre-registered 2026-12-18)

The change is adopted only if all of these hold:

1. **The tilt is handled.** On the report's pages, wrong characters at 3 and 5 degrees fall to at most half of the values above.
2. **Nothing else gets worse on the report's pages.** For every preset and every other row of every sweep:
   - wrong characters rise by at most 0.1 percentage points;
   - words with a letter outside ASCII are not found less often;
   - field micro-F1 on the presets falls by at most 0.005.
3. **The straight training scans are left alone.** The change acts on at most 2% of their OCR pages. On the documents where it acts:
   - no more values are wrong without a warning;
   - at most 1% fewer values are right than before.
   This is counted per set, together with the document types (model 1.1.17).

Reported, not judged: how many pages the change acts on, how long estimating the tilt takes per page, and how many more Tesseract readings it costs.

## Chosen during development (2026-12-18, before the measurement)

All on generated pages with the seeds 31 and 47, 64 pages per condition, from the generator without its held-out layouts.

**The estimator.**

- It works on the page reduced to a long side of 1,000 pixels. Ink is anything darker than halfway between the page's darkest 0.1% and its median.
  - The darkest 1% was tried first. It missed sparse pages, where ink covers less than 1%; the contrast stretch failed the same way.
- It tries turns up to 10 degrees either way in steps of 0.5 degrees, then refines to 0.1 degrees.
- It reports a tilt only when straightening makes the rows at least twice as sharp as they are on the page as it is:
  - on these pages, a tilt of 1 degree made them at least 2.7 times as sharp;
  - straight pages and pure noise stay at 1.
- The angle it found was within 0.1 degrees of the true tilt on every page, from 0 to 10 degrees and at every quality. It took 0.3 seconds per page.

**Rule B, with a minimum of 2 degrees.**

Wrong characters, with no change and with the four variants that were kept apart:

| Condition | No change | A, from 1° | A, from 2° | B, from 1° | B, from 2° |
|---|---|---|---|---|---|
| tilt 2° | 0.78% | 0.72% | 0.72% | 0.43% | 0.43% |
| tilt 3° | 4.17% | 2.23% | 2.23% | 0.43% | 0.43% |
| tilt 5° | 13.35% | 1.44% | 1.44% | 0.43% | 0.43% |
| tilt 10° | 93.96% | 1.42% | 1.42% | 1.42% | 1.42% |
| `fair` (1.5°) | 0.83% | 0.94% | 0.83% | 1.53% | 0.83% |
| `poor` (2.5°) | 1.05% | 0.73% | 0.73% | 0.78% | 0.78% |
| `severe` (2.5°) | 9.52% | 5.04% | 5.04% | 5.81% | 5.81% |

- **Rule A keeps too little.** Tesseract stays confident on a tilted page, so the noise filter's rule often keeps the tilted reading.
- **The minimum is 2 degrees,** because straightening the blurred, low-resolution `fair` pages at 1.5 degrees made them worse.
- **The trade-off on `poor` and `severe`:** rule A was slightly better there, rule B much better on clean tilted pages.
- **Words with a letter outside ASCII** don't decide anything here. There are 63 per condition, so one word is 1.6 points. Straight clean pages found 6 of them, pages tilted by 1 degree 14. Rule B from 2 degrees found more on `poor` and `severe` (13 against 11, 18 against 16).

**One detail added to rule B.** Rule B keeps the straightened reading. If it has no text, or a confidence under 0.6, the page is also read as it is:

- if the straightened reading is empty, the reading of the page as it is is kept;
- if the page as it is gave no text either, the page fails as an unreadable page always has.

That way an unreadable page still fails rather than returning made-up text. A straightened reading that is confident is kept without reading the page as it is, so a tilted page costs no more Tesseract readings than a straight one.

## Measurement on the report's pages (2026-12-18, once)

`make ocr-eval` with seed 2024, compared with the report of 2026-12-16. Only pages tilted by at least 2 degrees changed: the `poor` and `severe` presets, and the sweep's 2, 3 and 5 degrees. `clean`, `good` and `fair` and every other sweep row are the same as before.

| Row | Wrong characters before → after | Non-ASCII words found (of 52) | Field micro-F1 |
|---|---|---|---|
| tilt 2° | 0.63% → 0.55% | not in the sweep | not measured |
| tilt 3° | 5.40% → 0.56% | not in the sweep | not measured |
| tilt 5° | 15.24% → 0.55% | not in the sweep | not measured |
| `poor` (2.5°) | 1.58% → 1.37% | 6 → 4 | 0.858 → 0.879 |
| `severe` (2.5°) | 8.84% → 5.41% | 9 → 8 | 0.767 → 0.787 |

The F1 before comes from the report of 2026-12-16, which used `rules-1.11.0`; today's uses `rules-1.19.0`. On `clean`, `good` and `fair` the F1 is the same with both, so the change in F1 here is most likely the straightening.

**Against the criterion:**

1. **Passes.** Wrong characters at 3 and 5 degrees fell to about a tenth (required: at most half).
2. **Fails on its second part.** Wrong characters rose nowhere, and field micro-F1 rose on both presets. But words with a letter outside ASCII were found less often on `poor` (2 words fewer) and `severe` (1 word fewer). The criterion said "not lower".
3. Not measured yet.

**Also seen, outside the criterion:** a two-column page tilted by 2 degrees now has 14.0% wrong characters instead of 5.2%. Straight two-column pages have 14.0% too: Tesseract often reads the two columns across, and the tilt happened to help it. The estimator found the right angle on all 18 two-column development pages (2 degrees, either way).

**The owner's decision (2026-12-18), after seeing these results:** adopt straightening despite criterion 2's second part. The 3 fewer non-ASCII words weigh less than wrong characters falling to a tenth on tilted pages. On the development pages, those counts varied by more than that with no change at all. Criterion 3 still decides: if it fails, straightening isn't adopted.

## Criterion 3: the training and development scans (2026-12-18, once)

The tilt was estimated on every page that goes to OCR, through production's own PDF and image paths: the forms' training splits (360 application forms and 400 medical forms), FATURA's training sample (800 images) and VRDU's development documents (300).

| Set | Pages read by OCR | Straightened |
|---|---|---|
| US application forms | 1,640 | 0 |
| US medical forms | 2,440 | 0 |
| FATURA | 800 | 0 |
| VRDU | 52 | 1 |

- **Share: passes.** Straightening acts on 1 of 4,932 pages (0.02%; the limit was 2%). The forms and FATURA are rendered straight. VRDU's other pages are tilted by 1.3 degrees or less.
- **The one document: passes.** It was read in the worker image with and without straightening. Straightened, its page reads at a mean word confidence of 0.89 instead of 0.69, with nearly twice as many characters. It is a VRDU document of neither type the model knows, with no scored fields. Model 1.1.17 sends it to review either way. So no value is wrong without a warning, and none of the right values is lost.

**Reported, not judged:**

- Estimating the tilt took 0.26–0.36 seconds per page (median per set) and at most 0.57 seconds on this Mac. That is added to every page that goes to OCR.
- A tilted page whose straightened reading is confident is read as often as a straight page. Only an unsure straightened reading costs one reading more, of the page as it is.

## Conclusion (2026-12-18)

**Adopted, by the project owner's decision.** Criteria 1 and 3 pass. Criterion 2 fails on its non-ASCII part: 3 fewer words found, of 104, on `poor` and `severe` (see the owner's decision above).

- The report `ocr-tesseract.md` now shows the pages straightened.
- Documents processed earlier keep their text until they are reprocessed.
- The test splits of the third-party sources weren't read again, and the published results don't include straightening. On their training and development scans it acts on one page.
