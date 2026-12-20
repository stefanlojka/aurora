# Plan: real letters from authorities (publishable)

**Status: planned (2026-12-19); the letters were chosen, split and fetched the same day ([below](#fetched-2026-12-19)). Phase 1 step 1 (type and sender) was built on 2026-12-20 with its design fixed [below](#step-1-type-sender-and-pages-fixed-2026-12-20) before any letter was read, and measured once the same day: 13.5% recognised, none auto-accepted, no sender found ([result](#step-1-result-measured-once-on-2026-12-20)).** The plan was written before any letter was fetched, so the sources, the splits and the measures were fixed first. Asked for by the product owner on 2026-12-19: data that may also be used for a model that is published.

## Why

Correspondence is the one type with no real data at all ([ADR 0011](../adr/0011-external-data-sources.md): "none found with usable terms"); its evidence is AURORA's own generator. AURORA's correspondence type is *official* correspondence ([AI and ML](../03-ai-ml.md)), and letters written by authorities are the rare real documents whose terms allow training and publishing.

## The sources

### 1. Swedish authorities' consultation responses (remissvar), regeringen.se

- **Terms.** The Copyright Act (1960:729), section 9: there is no copyright in "yttranden av svenska myndigheter" (statements of Swedish authorities) or in their decisions. Maps, works of fine art, music and poetry inside them stay protected; letters rarely hold any, and a page that is mainly a map or a picture is left out. Read on riksdagen.se on 2026-12-19. regeringen.se states no licence of its own; its page on the open data directive asks authorities to make data reusable freely or on generous terms.
- **What.** regeringen.se lists 3,374 consultations (2026-12-19). Each has the PDF responses of the bodies asked, one per organisation, with the organisation's name as the link text. Many are letters on the authority's letterhead with a date, a reference number (diarienummer), an addressee (a ministry) and a subject.
- **Only authorities.** Responses from companies, associations, unions and private persons are protected by copyright and are not used. A response counts as an authority's when its sender is on a published register of Swedish state authorities, fixed when the list is built and recorded with the data. Municipalities and regions are authorities too, but they are left out in this first round so that the rule is simple to check.
- **Personal data.** The letters name officials who signed or prepared them, in their role. They are public documents. Still, no person's name is used as a field, quoted or committed, and a model's vocabulary is checked for names before anything is published (`names_in_vocabulary`, as for 1.2.1).

### 2. SEC staff letters to companies, EDGAR (optional)

- **Terms.** sec.gov: information on the site "may be copied or further distributed" without the SEC's permission, with the SEC cited as the source; not its seal or logos. Read on 2026-12-19.
- **What.** The SEC's letters to companies about their filings, form type `UPLOAD` on EDGAR, released at least 20 business days after a review ends. One sender, so few layouts; useful as English official letters. The companies' answers (`CORRESP`) are written by the companies and are not used.
- **Condition.** The SEC asks automated downloads to declare a user agent with a contact address, at most 10 requests a second. Which address to give is the product owner's decision; without one, this source is left out.

## Fetching

- Only what the plan needs, from the sites' public pages, at most one request a second, with an honest user agent naming the project. No work-around if a site refuses (no other user agent, no archive copies).
- **Swedish:** consultations published 2021 to 2025. From each consultation page: the names of the responding organisations and the links to their PDFs. A PDF is fetched only if its sender is on the register, and at most 5 letters per authority, drawn with `random.Random(43)`, so that no single authority dominates.
- **SEC (if allowed):** 300 `UPLOAD` letters from 2025, drawn from EDGAR's quarterly form index with `random.Random(43)`.
- Every PDF is pinned by SHA-256 in a manifest with its URL, sender and consultation; the PDFs stay in the git-ignored `data/external/letters/` until the publishing question below is settled.

### Fetched (2026-12-19)

`make fetch-letters` (`scripts/fetch_letters.py`, choices in `ml/datasets/letters.py`):

- **The register:** SCB's register of state authorities (myndighetsregistret.scb.se), five groups: state administrative authorities, authorities under the Riksdag, public enterprises, the AP funds, and the courts with the National Courts Administration. 341 authorities. Swedish missions abroad are left out.
- **The consultations:** regeringen.se's sitemap lists 1,659 consultations published 2021 to 2025 (it holds 3,228 consultation pages of the 3,374 the site lists, so a few may be missing). 30 have no responses. The others list 74,806 responses.
- **The choice:** a sender counts as an authority when its name, as regeringen.se writes it, equals a name on the register, ignoring case, dashes and spacing. 1,442 responses from 307 authorities (271 of them with 5 letters, the rest fewer). Authorities whose name is written differently, or that were renamed or closed, are missed.
- **The split:** 77 authorities held out, 350 letters for the test split; 230 authorities, 1,092 letters for development and training. Written to `manifest.json` with each letter's URL and split before any PDF was fetched; the PDFs are pinned there by SHA-256.
- **The PDFs:** all 1,442 fetched, none failed (373 MB). Two are byte-identical to another: in each pair one authority sent the same letter to two consultations, both in the same split. Each counts once (1,440 distinct letters: 1,091 for training, 349 for the test). One connection reset stopped the first run; the second resumed from the kept files.

## Splits, fixed now

- **Grouped by sender:** each authority's letters share a layout. A quarter of the authorities on the list, drawn with `random.Random(43)` from the names before any PDF is opened, form the **test split**; their letters are never used to develop rules or features. The rest are for development and training.
- The SEC letters (one sender) are test only.

## Gold values

- **Type:** every letter is correspondence. This is known from the source, not judged.
- **Sender:** the organisation's name from regeringen.se's link text, normalized (case, whitespace). Independent of anything AURORA reads. For SEC letters: the Securities and Exchange Commission.
- **Date, reference number, subject:** labelled by hand on the test letters, from the page, before the measurement and with the extractor's output hidden. The labeller is the AI assistant that also wrote the extraction rules; the rules are frozen for phase 1 (`rules-1.20.0`), and the report says who labelled. A field that the letter doesn't show, or shows ambiguously, is left out and counted.

## Phase 1: how today's AURORA does (measured once)

The production model at the time (now 1.1.18), read as production reads an upload (`extract_pdf` in the OCR worker's image).

1. **Type:** recognised as correspondence; auto-accepted as correspondence; **another type auto-accepted** (the safety figure), with 95% intervals by bootstrap over senders.
2. **Fields:** `sender`, `letter_date`, `reference_number`, `subject`: correct, **wrong and unflagged**, flagged, missing.
3. **Pages:** how many have a text layer and how many go through Tesseract. Scanned signed letters are expected to be the minority.
4. Swedish and SEC letters are reported apart.

Done in two steps: first what needs no labelling (type, sender, pages), then the hand-labelled fields.

### Step 1: type, sender and pages (fixed 2026-12-20)

Written before any letter was read, by OCR or by eye.

- **Data:** the 349 distinct test letters (one duplicate file counted once) from the 77 held-out authorities, read by the OCR worker's image (`make external-letters-ocr`, `eng+swe` as production). No SEC letters (no contact address was given).
- **Model:** the production model 1.1.18 (1.1.1's classifier, extractor `rules-1.20.0`), its thresholds unchanged (`make external-letters-eval`), as for the other external sources (`scripts/evaluate_external.py`). Auto-accepted means the classification confidence reaches the package's threshold.
- **Measures:** accuracy, auto-accepted, **auto-accepted as another type**, and `sender` found correctly (exact match to regeringen.se's name, ignoring case), with *wrong, unflagged* counted as for the other fields. Pages read from the text layer and by Tesseract.
- **Intervals:** bootstrap over senders (whole authorities resampled, 2,000 draws, seed 0). If no letter is auto-accepted as another type, the report gives a rough one-sided bound instead, counting each sender once (1 − 0.05^(1/77) ≈ 3.8%).
- **Once:** the run is recorded as it comes out, and no rule or threshold is changed for these letters afterwards. Rules for correspondence may be developed on the training letters only.
- Not in this step: the letter's date, reference number and subject (step 2, after the test letters are labelled by hand).

### Step 1: result (measured once, on 2026-12-20)

[Full report](external-letters-1.1.18.md). 349 letters, 811 pages: 745 from the text layer, 66 through Tesseract; none failed.

- **Type: 47 of 349 recognised as correspondence (13.5%; 9.0–18.4% by sender).** 295 were taken for invoices, 4 for applications, 2 for contracts, 1 for a medical certificate. For 49 of the 77 authorities no letter was recognised; for 2, all were.
- **Nothing auto-accepted.** The highest confidences stayed far below the threshold 0.971 (median 0.456, p90 0.611), so all 349 go to a reviewer, and none was auto-accepted as another type (below 3.8% by the rough per-sender bound).
- **Sender: none found.** The correspondence rules know English phrasing only ("From:", "… informs:", "on behalf of"), and a Swedish letter has none of it. All 349 are left empty and flagged, so no wrong sender goes through unflagged.
- **What it means.** The safety property held: a real document unlike the training data was sent to review, not accepted. But 1.1.18 doesn't recognise a real Swedish authority's letter as correspondence, and its synthetic correspondence (100% recall on its own test set) says nothing about these. This is what phase 2 is for: training with the training letters, measured on these same test letters with their result recorded here as the baseline.

### Step 2: hand labels (fixed 2026-12-20, before any label was written)

- **Who and how:** the AI assistant that wrote the extraction rules labels all 349 test letters on 2026-12-20, from each letter's first page: the text for pages with a text layer, the rendered image for scanned pages. The extractor is not run on the test letters for these fields until every label is written, and its output is not looked at. The report names the labeller.
- **`letter_date`:** the date the letter is dated (usually under *Datum* or after the place, at the top or by the signature), as an ISO date. Not the date of the referral, of a decision or of a meeting.
- **`reference_number`:** the sender's own reference (*Dnr*, *Diarienummer*, *Vår beteckning*, *Ärendenummer* and the like), as printed, without its label word. Not the ministry's reference (*Er beteckning*, *Ert dnr*, or the number after the subject), which is a different value.
- **`subject`:** the letter's heading or subject line, as printed, joined into one line with single spaces, including any reference number written inside it. Clarified after reading the first six letters, before any measurement: a ministry reference on a line of its own under the heading is not part of the subject; one on the same line as heading text is.
- **Left out:** a field the first page doesn't show, or shows ambiguously (two different dates of the letter, two own references), is left out with its reason and counted in the report.
- **Scoring:** exact match after normalization (case and surrounding spaces ignored), *wrong, unflagged* counted as for the other fields, intervals by sender as in step 1. Measured once, with `rules-1.20.0` unchanged.
- **Storage:** the labels stay in the git-ignored `data/external/letters/gold/test.jsonl`, like the letters; the report records the file's SHA-256 and counts only. No label is changed after the measurement.

### Step 2: result (measured once, on 2026-12-20)

[Full report](external-letters-1.1.18.md), rewritten by the run: step 1's numbers in it are unchanged. Labels file SHA-256 `7b9789c960d5f39b9d3f5d6a482f8f433b966a7eeae1b15de47937dc33f6abb0`.

| field | labelled | found correctly | 95% CI by sender | values found | wrong, unflagged |
| --- | --- | --- | --- | --- | --- |
| `letter_date` | 343 | 175 (51.0%) | 41.3–60.1% | 176 | 1 |
| `reference_number` | 329 | 0 | 0.0–0.0% | 0 | 0 |
| `subject` | 345 | 0 | 0.0–0.0% | 0 | 0 |

Left out: `letter_date` 6 (4 not on the first page, 2 ambiguous), `reference_number` 20 (10 and 10), `subject` 4 (1 and 3).

- **Date: half found, and nearly always right.** 175 of the 176 dates found are correct, and the one wrong date carries no flag. The rules have no Swedish label (they look for `Date:`), so what they find is a date standing alone on its line, which is how many of these letters print it under *Datum*. A date on the same line as its label or the place can't be found this way, and the field is left empty for the reviewer.
- **Reference number and subject: none found, and nothing wrong passed on.** The rules need an English label with a colon (`Our reference:`, `Subject:`, `Re:`). A Swedish letter puts its reference under *Diarienummer* or *Dnr* and its subject as a heading with no label, so all are left empty.
- **What it means.** Together with step 1: on real Swedish letters 1.1.18 doesn't recognise the type, and of the four letter fields only the date is found, half the time. It doesn't pass wrong values on silently (1 wrong value without a flag among 1,017 hand-labelled ones). Phase 2's training letters are the way to learn the Swedish layout; these labels are its test.

**Disclosed.** Written down so the result can be judged:

- **Conventions fixed while labelling,** before the measurement and without the extractor's values: the own reference is taken with its prefix as printed (`FM2024-16556:2`, `TAD 2024/6;8`); a number printed next to the date without a label counts as the own reference; two numbers under one label make the reference ambiguous; a date without a year, or a heading cut by a reference line, makes the field ambiguous; a two-digit-year date (`250626`) is written in full; a date that looks wrong is taken as printed; stamps (received dates, handwritten numbers) are not the letter's date or reference; words broken by a soft hyphen are joined.
- **Labelling took the 22 scanned letters and 6 text letters with unclear text from rendered images** of the first page (two dates from the page's lower half, the rest from its top).
- **The extractor had already run on these letters in step 1**, since it extracts every field at once; only `sender` was scored and none of the other values was looked at. After the measurement, the number of values found per field was counted (the *values found* column), without looking at them.
- **The labels are not independent:** the labeller wrote the rules, and no second person checked the labels.

## Phase 2: training and publishing (not planned yet)

After phase 1, in its own plan: training the classifier with the training letters as correspondence (ADR 0011 point 6: synthetic data stays in every class, results per source, source gates). A model trained on them alone, with no DocILE or other non-commercial data, could be published as a release (the tooling 1.2.1 used, `make model-release`), with a NOTICE naming the sources. Whether the letters themselves may be redistributed (for CI or the demo) is decided then; until then they stay in `data/`.

## What it doesn't show

- **Letters from authorities only.** Not letters from companies or private persons, which a mailroom also gets, and not handwriting.
- **Mostly born-digital PDFs.** Little OCR is exercised; scanned letters are reported apart.
- **One kind of letter:** a formal response to a consultation, on a subject set by the ministry.

## Work

- `ml/datasets/letters.py`: the register, the fetch list, the manifest, the split and the gold values; tests with made-up pages.
- `scripts/fetch_letters.py`: the polite fetcher (`make fetch-letters`), pinning each PDF.
- `scripts/ocr_external.py` and `scripts/evaluate_external.py`: a `letters` source; reports `external-letters-1.1.18.md` and `.json`, counts only. Built 2026-12-20 with `make external-letters-ocr` and `make external-letters-eval`. The hand labels are read from `data/external/letters/gold/test.jsonl` when it is there.
- About a day and a half, plus about an hour of fetching and the hand labelling of the test letters.
