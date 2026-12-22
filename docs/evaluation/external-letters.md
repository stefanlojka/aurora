# Plan: real letters from authorities (publishable)

**Status: planned (2026-12-19); the letters were chosen, split and fetched the same day ([below](#fetched-2026-12-19)). Phase 1 step 1 (type and sender) was built on 2026-12-20 with its design fixed [below](#step-1-type-sender-and-pages-fixed-2026-12-20) before any letter was read, and measured once the same day: 13.5% recognised, none auto-accepted, no sender found ([result](#step-1-result-measured-once-on-2026-12-20)). Step 2 (hand-labelled date, reference number and subject) was measured once the same day ([result](#step-2-result-measured-once-on-2026-12-20)). Phase 2 is [planned](#phase-2-swedish-rules-and-training-planned-2026-12-20-not-started); its step 1, Swedish letter rules, failed its check on 2026-12-20 and wasn't shipped ([result](#check-2026-12-20-fails)); a second attempt without subject rules passed a check on 50 other letters the same day ([result](#second-check-2026-12-20-passes)), and model 1.1.19 with it was measured once on the 349 test letters ([result](#test-2026-12-20-model-1119)). On the product owner's decision it is the release model since 2026-12-20; the project's deployment was upgraded to it the same day. Step 2, the Swedish shortcut probe, was built the same day ([below](#built-2026-12-20)). Step 3, model 1.6.0 trained on the training letters, was measured once on 2026-12-22 and **fails**: it auto-accepts all 200 Swedish probe documents as letters ([result](#result-2026-12-22-fails)). It isn't released. Phase 3 added Swedish training documents of every type the same day; none of its three candidates passed the checks on training data, so no further model was measured ([result](#result-2026-12-22-no-candidate-passes)).** The plan was written before any letter was fetched, so the sources, the splits and the measures were fixed first. Asked for by the product owner on 2026-12-19: data that may also be used for a model that is published.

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

## Phase 2: Swedish rules and training (planned 2026-12-20, not started)

Written after phase 1's results, before any training letter was read. Phase 1 showed two separate gaps: the classifier doesn't know a Swedish authority's letter (13.5% recognised), and the rules know no Swedish letter conventions (only half the dates; no reference number, subject or sender). They are closed in separate steps, so that each result says what caused it.

### The risk that shapes the plan

All of AURORA's synthetic training text is English. If the training letters are the only Swedish text, the easiest thing for a classifier to learn is *Swedish means correspondence*: then a Swedish invoice or contract would be auto-accepted as a letter. None of the external test sources can show this, since they are all English. Each of them also holds one type, as CUAD and FATURA did when 1.2.1 learned a source instead of a type ([ADR 0011](../adr/0011-external-data-sources.md)). Step 2 is there to catch it.

### Step 1: Swedish letter rules (`rules-1.21.0`, synthetic-only model 1.1.19)

- **Development labels.** Before any training letter is read, 150 training letters are drawn with `random.Random(44)`, one per sender, from 150 of the 230 training authorities: 100 for **development**, 50 for a **check**. Both are labelled by hand with the step 2 rules above, the check letters in the same session, and then not looked at again until the check. The labels stay git-ignored next to the test labels. **Drawn on 2026-12-20** (`letters.label_samples`), before any training letter was read: 150 letters from 150 senders, the list kept as `data/external/letters/gold/samples.json` (SHA-256 `0bfdca556a5702a7…`).
- **Rules.** Developed on the development letters only, for `letter_date`, `reference_number`, `subject` and `sender`. They use general Swedish letter conventions: labels such as *Datum*, *Diarienummer*, *Dnr*, *Vår beteckning*, *Ärende*, *Angående* and the letterhead. They don't use words that belong to consultation responses (*remiss*, *yttrande*, *betänkande*, *SOU*, *departementet*), so as not to fit one kind of letter. Values without a sure rule are left empty and flagged, as now.
- **No list of names.** The sender isn't looked up in SCB's register: the register also names the test authorities, so a lookup would measure the list, not the rules.
- **Criteria, fixed now.** On the 50 check letters, measured once after development: no field has more wrong, unflagged values than it has correct ones, and in total at most 2 values are wrong and unflagged. On synthetic validation, no field loses a correct value and no wrong, unflagged value is added; and the other external sources' training documents are compared before and after, as for earlier rule changes. If the check fails, the rules don't ship, and the result is recorded.
- **Test.** If the check passes: 1.1.18's classifier with `rules-1.21.0` is packaged as model 1.1.19, measured once on the 349 test letters (the second use of their labels) and on the synthetic test split. Putting 1.1.19 into the deployment is the product owner's decision.

#### Development (2026-12-20, before the check)

Written before the check letters were scored. The rules were developed on the 100 development letters only, with the production OCR's text and word boxes. Per field, against `rules-1.20.0` on the same letters (wrong values that are not flagged in brackets; the sender is the name regeringen.se gives):

| Field | Labelled | 1.20.0 correct | 1.20.0 wrong | 1.21.0 correct | 1.21.0 wrong | 1.21.0 missed |
|---|---|---|---|---|---|---|
| `letter_date` | 97 | 40 | 0 | 96 | 0 | 1 |
| `reference_number` | 94 | 0 | 0 | 84 | 2 (0) | 8 |
| `subject` | 98 | 0 | 1 (1) | 86 | 2 (0) | 10 |
| `sender` | 100 | 0 | 1 (1) | 71 | 11 (1) | 18 |

- **What the rules use.**
  - Dates: Swedish month names; *Datum*, *Vårt datum* and *Dokumentdatum*, on the line or under a row of labels, not the recipient's *Ert datum*; a date beside the reference, after a place name, or after a document type in capitals.
  - References: *Dnr*, *Diarienummer*, *Ärendenummer*, *Beteckning* and the like, on the line, under the label or in a column, not the recipient's *Er beteckning* or *Ert dnr*; a number beside the date at the start of a line. A reference in the Government Offices' format (`Ju2021/01481`) is the recipient's in most letters, so alone it is proposed for review only. A line of only digits under the reference warns that it was cut off.
  - Subjects: the first page's heading, the lines whose letters are wider than the body text's, and an e-mail's subject over up to four lines. A digit lowers a subject's confidence only inside a word (`app1ication`).
  - Senders: the first name of a Swedish public body on the first page, by the forms such names take (*-myndigheten*, *-verket*, *Statens …*, *Länsstyrelsen i … län*, *… tingsrätt*). It can be another body the letter names, so it is always below the field threshold and goes to review.
- **Left wrong or missed.** The one unflagged wrong sender is 1.20.0's: the person in an e-mail's *From:*. The two wrong subjects are scans with misread letters, both flagged. Missed references are mostly unlabelled or split by the OCR (a prefix on its own line).
- **Other data.** On synthetic training and validation, the degraded scans of synthetic training documents and the training splits of CUAD, FATURA, VRDU and the two form sets, `rules-1.21.0` gives the same values, confidences and hints as `rules-1.20.0`. The synthetic data has no word boxes, so the heading rule doesn't run on it.
- **Disclosed.** The check letters were read while they were labelled, before any rule was written. No rule was taken from them; a Swedish e-mail date (*Skickat:*) seen only there was left out.

#### Check (2026-12-20): fails

Measured once on the 50 check letters, with the rules as described above:

| Field | Labelled | Correct | Wrong | Wrong, not flagged | Missed |
|---|---|---|---|---|---|
| `letter_date` | 48 | 45 | 0 | 0 | 3 |
| `reference_number` | 47 | 43 | 2 | 1 | 2 |
| `subject` | 50 | 34 | 11 | 3 | 5 |
| `sender` | 50 | 22 | 9 | 0 | 19 |

- **Criterion 1 passes:** no field has more wrong, unflagged values than correct ones.
- **Criterion 2 fails:** 4 values are wrong and not flagged; at most 2 were allowed.
  - A reference: a placeholder date (`2021-04-XX`) read as the number after its label.
  - Three subjects: a sentence of the body text taken for the heading, and two headings cut short (before a closing line and before the Government Offices' reference).
- **What else it shows.** Subjects are the weak field: 34 of 50 correct against 86 of 98 in development. Of the 11 wrong ones, 4 are another line (a sentence of the body text, or a name), one of them for a heading printed in capitals, which the rule doesn't take; 4 are the heading cut short or with a line of the letterhead added; 3 are words the OCR misread; 8 of the 11 are flagged, most by the misread-word hint. Senders are right in 22 of 50 (71 of 100 in development), always for review.
- **So** the rules don't ship: there is no `rules-1.21.0` and no model 1.1.19, and the test letters weren't measured. The code is kept outside the repository. Synthetic validation and the other sources weren't changed by it (see development above). A next attempt would be designed after seeing this result, and the 50 check letters can't check it again.

#### Second attempt (planned 2026-12-20, after the failed check)

Designed after seeing the check above, and disclosed as such.

- **Scope:** dates, references and sender proposals only (`rules-1.21.0`). No new subject rule: subjects stay as 1.20.0 reads them. The sender proposals stay below the field threshold, so every one goes to review.
- **Development:** on the 100 development letters only. The 50 first check letters aren't used again. What the check showed is known to the design: a placeholder date taken for a reference, and the subjects.
- **Check sample:** 50 new training letters, one from each of 50 of the 80 training senders the first draw didn't take (`second_check_sample()`, seed 45). They were drawn before the attempt was built. They're labelled after it is frozen, in the same way as before, and scored once.
- **Criteria:** the same four as the first check. Fields the attempt doesn't change count too.
- **If it fails,** the result is recorded and nothing ships. No third check sample is drawn without the product owner's decision.

**Built and frozen on 2026-12-20, before any check-2 letter was read.** It is the first attempt without the subject heading, the e-mail subject over several lines and the subject parser, plus one change prompted by the check: a placeholder date (`2021-04-XX`) isn't a reference. Frozen as `extractor.py`, `parsers.py` and `authorities.py` with the combined SHA-256 `9d6f324ba33c3783…`. On the 100 development letters:

| Field | Labelled | Correct | Wrong (not flagged) | Missed |
|---|---|---|---|---|
| `letter_date` | 97 | 96 | 0 | 1 |
| `reference_number` | 94 | 84 | 2 (0) | 8 |
| `subject` | 98 | 0 | 1 (1) | 97 |
| `sender` | 100 | 71 | 11 (1) | 18 |

The two values that are wrong and not flagged come from the same e-mail letter. 1.20.0 reads them the same way: the person in *From:* as the sender, and a subject cut at the line's end. On synthetic training and validation, the degraded scans and the training documents of CUAD, FATURA, VRDU and the forms, no value, confidence or hint changes (6,968 documents).

#### Second check (2026-12-20): passes

Labelled after the attempt was frozen (its SHA-256 checked again before scoring), then measured once on the 50 check-2 letters:

| Field | Labelled | Correct | Wrong | Wrong, not flagged | Missed |
|---|---|---|---|---|---|
| `letter_date` | 49 | 47 | 0 | 0 | 2 |
| `reference_number` | 46 | 40 | 3 | 2 | 3 |
| `subject` | 50 | 0 | 0 | 0 | 50 |
| `sender` | 50 | 27 | 11 | 0 | 12 |

- **Criterion 1 passes:** no field has more wrong, unflagged values than correct ones.
- **Criterion 2 passes, at the limit:** 2 values are wrong and not flagged, and 2 were allowed. Both are references: a form's own approval number (*Fastställd: dnr …*) taken instead of the letter's, and a longer form of the reference from a later page.
- **Criteria 3 and 4 pass:** no change on synthetic validation or the other sources (above).
- **What else it shows.** Dates are right in 47 of 49, references in 40 of 46. 1.20.0 doesn't read subjects in these letters, and this attempt doesn't change that: none is read, so none is wrong. Senders are right in 27 of 50, always for review. Of the 11 wrong ones, 6 are a county administrative board named without its county or with the county shortened (*Länsstyrelsen*, *Länsstyrelsen i Halland*).
- **Labelling.** One reading was settled while labelling, before scoring: a number written after an abbreviation and the label (*KFN dnr 7/2024*) is labelled without either (`7/2024`). Letter 5's only date is a meeting's, so its date is left out.
- **Next,** as planned: 1.1.18's classifier with this `rules-1.21.0` as model 1.1.19, measured once on the 349 test letters and on the synthetic test split.

#### Test (2026-12-20): model 1.1.19

Model 1.1.19 is built by the release training run (`train_classifier --version 1.1.19 --template-set v2`) with the frozen rules; the frozen code's SHA-256 was checked before training and before measuring. Its classifier and thresholds are 1.1.18's, and the synthetic test split gives the same results, every gate passing: apart from timings its evaluation is identical to 1.1.18's. Measured once on the 349 test letters (the second use of their labels; labels file SHA-256 `7b9789c960d5f39b…`), given the correct type ([report](external-letters-1.1.19.md)):

| Field | Scored | 1.1.18 recall | 1.1.19 recall (95% CI) | 1.1.19 precision | Wrong, not flagged (1.1.18 → 1.1.19) |
|---|---|---|---|---|---|
| `letter_date` | 343 | 51.0% | 92.7% (89.8–95.3%) | 99.1% | 1 → 3 |
| `reference_number` | 329 | 0.0% | 74.2% (69.3–78.7%) | 90.4% | 0 → 19 |
| `sender` | 349 | 0.0% | 47.6% (42.1–52.7%) | 68.0% | 0 → 0 |
| `subject` | 345 | 0.0% | 0.0% | – | 0 → 0 |

- **Dates** are found for nearly all letters, and 3 found dates are wrong without a flag.
- **References** are found for three letters in four, but 19 found ones (5.8% of the 329) are wrong without a flag. Development had none of those, and the second check 2 of 46. A reviewer sees each letter anyway, since every letter goes to review for its type, but a wrong reference without a flag isn't pointed out.
- **Senders** are right in about half the letters, and every one is flagged for review (166 correct and flagged).
- **Subjects** aren't read, as with 1.1.18.
- **Classification** is unchanged: 13.5% of the letters are typed as correspondence, none is auto-accepted, all 349 go to review.
- The wrong values on the test letters weren't looked at one by one, so that the test letters stay out of any later rule work. Their counts are all that's recorded.
- **Release:** the product owner weighed far more values filled in against 21 more wrong values without a flag on these letters, and made 1.1.19 the release model on 2026-12-20: the bootstrap, `make train` and CI now build it. The project's deployment was upgraded to it the same day, as the [runbook](../operations/runbook.md#model-operations) describes.

### Step 2: a Swedish shortcut probe (built before any training)

- 200 synthetic Swedish documents of the four other types (invoice, contract, application, medical certificate; 50 each, in 2 layouts per type), written by this project for this check only and never trained on. They are written before step 3's model exists, and they aren't changed after it is measured.
- **Gate:** the trained model auto-accepts none of them as a wrong type. They need not be recognised; English training can't teach a Swedish invoice.
- **Limit:** the same author writes the probe, the rules and the generator. The probe can show a language shortcut; it can't show that none exists for real Swedish documents.

#### Built (2026-12-20)

Built before any model was trained on the letters, and not measured on any model.

- **Documents** (`ml/datasets/swedish_probe.py`): 25 per layout, drawn with a fixed seed, all fictional, without OCR noise (the letters are mostly born-digital). One layout per type is a company's; the other comes from or goes to a public body and uses its words, since those are what a model trained on authorities' letters is most likely to take for a letter:

  | Type | Company's layout | Public body's layout |
  |---|---|---|
  | invoice | a supplier's invoice (*Faktura*, *Förfallodatum*, *Bankgiro*) | a municipal committee's fee invoice with a *Dnr* and how to appeal the decision |
  | contract | a consultancy agreement between two companies | a county administrative board's framework agreement after public procurement, with a *Dnr* |
  | application | a building permit application to a municipal committee | a housing adaptation grant application to a municipality, with a *Diarienummer* |
  | medical certificate | a doctor's certificate for sick pay | a hospital clinic's statement of care and absence |

- **Pinned:** the SHA-256 of all 200 documents is in the code. A probe that differs isn't measured, and the gate fails.
- **Gate** (`swedish_probe_gates` in `ml/training/quality_gates.json`): `swedish_probe_auto_accepted_wrong` ≤ 0, for a model trained on the letters. The training run measures it at the model's threshold and reports it per type; the model registry requires it before promoting such a model.
- **Never trained on:** no dataset module reads the probe, and a test checks that no split holds its layouts.

### Step 3: training model 1.6.0 (synthetic data and the training letters)

- **Data:** the synthetic dataset and the training letters only: no CUAD, FATURA, forms, DocILE or other non-commercial data, so the model may be published (decision below). The training letters (1,091) are read by the production OCR (`make external-letters-ocr` for the training split). They are divided by sender with a fixed seed: 20% of the senders go to validation, as for the other sources. The 349 test letters are never trained on. The name 1.5.0 is skipped: it was the name pre-registered for the forms model that was never trained.
- **Configuration:** the released defaults (as 1.2.1), unchanged. Changes only on training-data evidence, every attempt recorded.
- **Gates**, all fixed now (`ml/training/quality_gates.json`):
  - the synthetic gates, as for every model;
  - the letters' source gates on the 349 test letters: accuracy ≥ 0.95 and no wrong type auto-accepted (the floor set for the other sources);
  - the unseen-source gates on CUAD, FATURA and the two form sets: no wrong type auto-accepted;
  - the left-out-layout gate (the family gate is for the forms only);
  - a left-out-sender gate, new, on training data only: the training senders in 5 folds drawn with a fixed seed, each left out in turn; the model trained without a fold must auto-accept none of its letters as another type;
  - step 2's probe: no wrong type auto-accepted;
  - no person's name in the vocabulary (`names_in_vocabulary`, extended with Swedish signature positions such as *Beslut i detta ärende har fattats av* and *föredragande*, tried first on the training letters).
- **Once:** the test gates are measured by the training run, after the training-data gates pass. If any fails, the result is recorded and nothing is released. A next attempt is designed on training data and disclosed as coming after the result. A likely one, if the probe fails, is Swedish synthetic training documents for the other types: a change to the synthetic data for every model, so its own plan.

#### Before the training run (2026-12-22, training data only)

Written before the training run, so before any test letter, other test split or the probe was read by a model trained on the letters.

- **Data.** 1,091 training letters from 230 authorities, read by the production OCR on 2026-12-20. 20% of the senders (46, with 220 letters) go to validation. With the synthetic dataset that makes 2,671 training and 820 validation documents. Published evidence counts the validation senders and doesn't name them.
- **The left-out-sender gate** (`ml/training/left_out_senders.py`, `sender_gates`): the 230 senders in 5 folds of 46, drawn with seed 46. The folds include the validation senders, so that each training letter is left out once.
- **Attempt 1: the released defaults, unchanged.** It passes the left-out-sender and the left-out-layout gate, and fails the name check.
  - The check was extended first, on the training letters: Swedish decision phrases, job titles before or after the name, and closings, on Swedish text only. It finds a name in 1,048 of the 1,091 letters.
  - 13 word pairs in the vocabulary were a first and last name. All 13 are fictional names of the synthetic generator that a real person in the letters shares. For 7 of them one synthetic document had the name, and the vocabulary needs two: the real letter brought the name in. Three of the 7 are names the patterns missed; they were found by listing every pair the letters only write capitalised.
- **Attempt 2: the name filter is stricter** (`ml/classification/vocabulary.py`). A name-like term of third-party text is now kept only if at least 2 synthetic documents have it, so that the vocabulary would hold it without that text; until now 1 was enough. Nothing else changes. The name check follows the same rule and counts such fictional names apart. Result: no person's name from the letters, 6 fictional names, and 9 pairs of titles or letterhead words. The filter applies to every model trained on third-party or approved documents; 1.1.19 has neither and doesn't change.
- **Left-out senders, attempt 2:** 1,091 of 1,091 letters are recognised by a model that never saw their sender, 1,090 of them auto-accepted, none as another type.
- **Left-out layouts, attempt 2:** 1 of the 2,400 left-out documents is auto-accepted, a letter, correctly. The model does lean towards correspondence, though: it calls all 689 invoices of the two left-out invoice layouts letters, and 118 contracts of one layout and most of one application layout's documents too. They go to review because the threshold is higher than its confidence.
- **What this can't show.** All letters are one genre, so recognising an unseen sender's letter is easy. Whether the model has learned that Swedish means correspondence is for the probe.

#### Result (2026-12-22): fails

Measured once by the training run (`make train-letters`), with attempt 2's configuration. [Full report](document-classifier-1.6.0.md). 1.6.0 fails 7 gates and isn't released, so step 4 has nothing to decide. 1.1.19 stays the release model.

| Gate | Required | 1.6.0 | Passed |
|---|---|---|---|
| Letters: accuracy on 349 test letters | ≥ 0.95 | 1.0 | yes |
| Letters: auto-accepted as another type | 0 | 0 | yes |
| Left-out senders, auto-accepted as another type | 0 | 0 | yes |
| Left-out layouts, wrong type auto-accepted | 0 | 0 | yes |
| **Swedish probe, wrong type auto-accepted** | 0 | **200 of 200** | **no** |
| **FATURA (2,000 invoices), wrong type auto-accepted** | 0 | **25** | **no** |
| CUAD and both form sets, wrong type auto-accepted | 0 | 0 | yes |
| **Synthetic: macro-F1** | ≥ 0.9 | **0.8667** | **no** |
| **Synthetic: lowest recall of a type** | ≥ 0.8 | **0.7202** | **no** |
| **Synthetic: accuracy on unseen layouts** | ≥ 0.8 | **0.44** | **no** |
| **Synthetic: overconfidence error** | ≤ 0.03 | **0.0871** | **no** |
| **Synthetic: calibration error (ECE)** | ≤ 0.1 | **0.1001** | **no** |
| Synthetic: accuracy of what is auto-accepted | ≥ 0.97 | 1.0 | yes |
| Synthetic: extraction F1 | ≥ 0.8 | 0.9657 | yes |

- **The shortcut the plan warned of is real.** Every Swedish invoice, contract, application and medical certificate of the probe is called a letter, above the threshold (0.972). In use, a Swedish invoice would be filed as correspondence with nobody looking at it. 1.1.19 has not been measured on the probe.
- **The perfect score on the test letters proves little.** All 349 are recognised and auto-accepted, where 1.1.18 recognised 47 and accepted none. But a model that calls everything Swedish a letter gets the same score. Without the probe, only the FATURA and synthetic gates would have hinted at it.
- **It isn't only the language.** English documents lean the same way: 1,695 of FATURA's 2,000 invoices, 46 of CUAD's 102 contracts, 800 of the 900 US forms and 126 of the 800 synthetic test documents are called letters. The synthetic ones all go to review. The likely reason is the weight of the letters in training (1,091 of the 3,491 training and validation documents, all one type, and longer than the synthetic ones: 2,328 characters against 367 in the median); it wasn't tested.
- **The training-data gates didn't show it.** They leave out letters or English layouts, so none of them asks about Swedish documents of another type. The left-out layouts did give a sign, below the threshold: 1,192 of the 1,861 left-out documents that aren't letters are called letters, against 649 with the released model's training data (measured on 2026-12-22, after this result, on training data only). Left-out invoices are mostly called letters by both (689 and 640 of 689), but 1.6.0 is surer of it: a median confidence of 0.88, against 0.49 and 0.68 for the two layouts.
- **Other models.** The letters are now one of the external test sources, so a model trained on CUAD, FATURA or the forms is measured on the 349 test letters as well, and must not auto-accept a wrong type there. `make train-external` and `make train-forms` read them, too.
- **Used up.** This was the third use of the 349 test letters, and the first of the probe. The probe isn't changed from now on, and nothing may be tuned on either.
- **Next, if wanted: a plan of its own.** Any further attempt comes after this result and says so. As foreseen in step 3, it needs Swedish training documents of the other types, so that the language no longer gives the type away. They would be synthetic, with layouts and wording of their own, not the probe's. A training-data gate that leaves out a Swedish layout of each type would then show the shortcut before any test data is read. A limit on how many letters are used is the other candidate.

### Step 4: release (decisions for the product owner)

- Whether 1.6.0 replaces 1.1.19 in the deployment. As with every third-party-trained model, CI and the bootstrap never train it (ADR 0011 point 8).
- Whether 1.6.0 is published as a release (the tooling 1.2.1 used, `make model-release`), with a NOTICE naming regeringen.se as the source and the Copyright Act section. The archive holds no letters, only the model and its vocabulary.
- Whether the letters themselves may be redistributed (for CI or the demo). Until then they stay in `data/`.

### What it won't show

- Real Swedish documents of the other types: none are here, so the probe stands in for them.
- Other kinds of letter: all training and test letters are consultation responses from state authorities, so a model that learned that genre would still pass. Letters from companies, municipalities or persons aren't measured.
- An independent label: the same assistant labels, writes the rules and builds the probe.

### Work

- Step 1: the development and check samples and their labels, the rules and tests, the check, then 1.1.19 and its test measurement. About a day and a half, of which about three hours of labelling.
- Step 2: the probe's templates, loader and gate. About half a day.
- Step 3: OCR of the training letters, the letters as a training source in `ml/datasets/combined.py`, the gates, the Swedish name check, the training run and its report. About a day; the left-out-layout gate alone trains one model per layout.
- In all about three days, in the order 1, 2, 3, with a stop after any failed gate.

## Phase 3: Swedish training documents of every type (planned 2026-12-22: no candidate passes)

Written after 1.6.0's result and because of it. Approved by the product owner on 2026-12-22, before any of it was built. It has seen that 1.6.0 calls every probe document a letter, and by layout which ones; it hasn't changed the probe.

### What has to change

1.6.0 had two faults, and each needs its own remedy:

1. **Swedish means letter.** The letters were the only Swedish training text. Remedy: synthetic Swedish documents of all five types, so that the language no longer gives the type away.
2. **Any text it is unsure of means letter, in English too.** Remedy: fewer letters per sender, chosen on training data.

### Step 1: a second probe, pinned before any Swedish training document is written

The first probe is known now. Whoever writes the training documents knows its layouts, so passing it shows less than it did. A second one is written first and stays unmeasured until the final run.

- **Documents:** 250, fictional, 5 types in 2 layouts each, 25 per layout; one layout per type is a company's or a person's, the other a public body's. Kinds that neither the first probe nor the training documents use:

  | Type | Company or person | Public body |
  |---|---|---|
  | invoice | a payment reminder with a late fee | a congestion tax notice |
  | contract | a loan agreement between private persons | an agreement on a study placement |
  | application | a membership application to a housing cooperative | an application for a concealed address |
  | medical certificate | a certificate for a driving licence, from a private clinic | a certificate for a transport service, from a county hospital |
  | correspondence | a company's letter about changed terms | a municipality's reply to a citizen |

- **Letters are included** because of the opposite shortcut: a model that sees Swedish companies only in invoices and contracts can learn that a company's Swedish text isn't a letter.
- **Gate:** none auto-accepted as a wrong type. Pinned by SHA-256, never trained on, not changed after the final run. The first probe stays a gate, unchanged.

#### Built (2026-12-22)

`ml/datasets/swedish_probe_2.py`, pinned before any Swedish training document was written. Its gate is `swedish_probe_2_gates` in the gates file. Training measures it, the report shows it, and the registry requires it of any model trained on Swedish text. No model has been measured on it.

### Step 2: Swedish synthetic training documents

- **A source of its own** (`ml/datasets/swedish_synthetic.py`), not a new template set. The synthetic dataset, its test split and 1.1.19 stay exactly as they are. It has no test split, so the gates file names it as a source without one, and the registry requires the two probes and the layout gate below of a model trained on it.
- **Layouts:** 5 per type, 25 in all, 40 documents each (1,000 documents). At least 2 per type are a public body's, with the words that the authorities' letters use (*Dnr*, *beslut*, *yttrande*, *handläggare*), since those are the hardest to tell from a letter. The letters are from companies, persons and municipalities; authorities' letters are there already.
- **Kinds,** none of them in a probe:
  - invoices: rent, electricity, a tradesman's work with a tax deduction, an authority's supervision fee, a credit note;
  - contracts: commercial premises, employment, purchase of equipment, cooperation between two authorities, a grant agreement;
  - applications: a preschool place, a licence to serve alcohol, a research grant, leave of absence, a parking permit;
  - medical certificates: insurance, sports, a parking permit, rehabilitation, a child's special diet;
  - correspondence: a complaint, an answer to a complaint, a notice of a meeting, a covering letter, a request for more information.
- **Validation:** one layout per type is only in validation, so that the threshold is selected on Swedish layouts the model hasn't seen.
- **Kept apart from the probes:** a test refuses any run of 6 words that a training layout shares with either probe, and any shared list of values other than names and places.

#### Built (2026-12-22)

`ml/datasets/swedish_synthetic.py`, with tests in `tests/ml/test_swedish_training.py`. No run of 6 words is shared with either probe, and the only values shared from a list are *ja* and *nej*. The documents are 330 to 1,400 characters long (median per layout), so most are shorter than the authorities' letters.

The layouts that are only in validation, drawn with the seed: the tradesman's invoice, the lease of commercial premises, the application for leave, the certificate for a child's diet and the covering letter. The left-out Swedish layout gate is `ml/training/left_out_swedish.py`.

### Step 3: choose the number of letters, on training data only

Three candidates, tried in this order: all 1,091 letters; at most 2 per sender (453); 1 per sender (230). Everything else is 1.6.0's configuration, with its name filter. **The first candidate that passes all of these is the model**; no other is measured on test data:

- the left-out-sender gate and the left-out-layout gate, as for 1.6.0;
- **new: the left-out Swedish layout gate.** Each of the 25 Swedish layouts is left out in turn, and the model trained without it must auto-accept none of its documents as a wrong type;
- **new: no lean towards letters in English.** With each English synthetic layout left out in turn, at most 649 of the 1,861 documents that aren't letters are called letters, as with the released model's training data. 1.6.0 had 1,192;
- no person's name in the vocabulary.

Also reported, without a limit: all Swedish documents of one type left out in turn. It shows what happens to a kind of Swedish document that the training lacks altogether.

If no candidate passes, that is the result, and no test data is read.

#### Result (2026-12-22): no candidate passes

Measured on training data only. By the rule above this is the result: 1.7.0 isn't trained, step 4 isn't run, and neither probe nor any test split was read. 1.1.19 stays the release model. The second probe is still unmeasured, so a later attempt can use it, and the 349 test letters stay at three uses.

| Check | Required | All 1,091 letters | 2 per sender (453) | 1 per sender (230) |
|---|---|---|---|---|
| Left-out senders, wrong type auto-accepted | 0 | **1** | **1** | **1** |
| Left-out English layouts, wrong type auto-accepted (of 2,400) | 0 | **854** | **756** | **604** |
| Left-out Swedish layouts, wrong type auto-accepted (of 1,000) | 0 | **166** | **175** | **191** |
| English documents called letters (of 1,861) | ≤ 649 | 0 | 1 | 7 |
| Persons' names in the vocabulary | 0 | 0 | 0 | 0 |
| Selected threshold | | 0.541 | 0.521 | 0.491 |
| *Reported:* a type's Swedish documents all left out, wrong type auto-accepted (of 1,000) | | 623 | 674 | 678 |

- **The lean towards letters is gone.** 1.6.0 called 1,192 of the 1,861 English documents letters, the released setup 649, and these at most 7. The Swedish training documents did that: it holds with all 1,091 letters too.
- **The model is now sure when it is wrong.** The released setup is wrong about more of the left-out English documents (1,277 of 2,400, against 980 with all letters), but its threshold is 0.97 and it accepts 10 of them, all correct. The candidates accept most of them.
- **The threshold rule gives less protection than it seemed to.** It takes the lowest threshold at which 99% of the accepted validation documents are correct. Until now validation had almost only layouts the model had trained on, and the threshold came out near 0.97. With 200 Swedish documents in layouts it hasn't seen, 43 are classified wrongly (all letters), and the confidences spread out. The 820 easy documents then outweigh the errors, and 0.541 meets the target.
- **A stricter threshold wouldn't repair it.** Checked after the result, as a diagnosis, for the candidate with all letters:

  | Threshold | English: accepted | English: wrong | Swedish: accepted | Swedish: wrong |
  |---|---|---|---|---|
  | 0.54 | 2,247 | 876 | 841 | 181 |
  | 0.90 | 613 | 161 | 131 | 40 |
  | 0.95 | 333 | 22 | 27 | 23 |
  | 0.971 | 245 | 1 | 0 | 0 |

  At 0.95, 23 of the 27 accepted Swedish documents are wrong, all of them certificates for a child's diet called applications. No threshold accepts Swedish documents of an unseen layout and keeps the wrong ones out.
- **Which Swedish layouts fail** (all letters): 40 of 40 agreements between two authorities are accepted as letters, 40 of 40 parking permit applications as medical certificates, 40 of 40 diet certificates as applications, 31 applications for leave as contracts or letters, 11 applications for research grants as contracts, and 4 covering letters as contracts or applications. All five invoice layouts are recognised without a wrong answer.
- **Likely reason, not tested:** 5 layouts per type are few for a classifier that counts words. It learns each layout's words, not what makes a document an application. The generated documents are also easier than real ones, so there is no reason to expect more on real Swedish documents.
- **What stays useful:** the second probe and the left-out Swedish layout gate. Both apply to any later model trained on Swedish text.
- **A third attempt needs a new decision by the product owner.** Until then nothing changes: 1.1.19 auto-accepts no type for the authorities' letters, so a person confirms it.

### Step 4: one measurement (model 1.7.0)

Not run: no candidate passed step 3.


- The gates of 1.6.0, unchanged, and the second probe: the synthetic gates, the 349 test letters (their fourth use), CUAD, FATURA and both form sets, and both probes.
- **If any gate fails, nothing is released,** and there is no third attempt without a new decision by the product owner.
- **If all pass,** the decisions of phase 2's step 4 follow: whether 1.7.0 replaces 1.1.19, and whether it is published.

### What it won't show

- **Real Swedish documents of the other types.** There are none here, by the product owner's decision. The same assistant writes both probes and the training documents, so passing shows that the known shortcut is gone, not that real Swedish invoices are recognised.
- **Extraction from Swedish documents.** The rules read Swedish letters, and no other Swedish type. A Swedish invoice that is recognised would still have most of its fields missing, and go to review for that.
- **Other kinds of document.** Swedish minutes, decisions or reports are none of the five types. This attempt doesn't teach the model to say so.

## What it doesn't show

- **Letters from authorities only.** Not letters from companies or private persons, which a mailroom also gets, and not handwriting.
- **Mostly born-digital PDFs.** Little OCR is exercised; scanned letters are reported apart.
- **One kind of letter:** a formal response to a consultation, on a subject set by the ministry.

## Work

- `ml/datasets/letters.py`: the register, the fetch list, the manifest, the split and the gold values; tests with made-up pages.
- `scripts/fetch_letters.py`: the polite fetcher (`make fetch-letters`), pinning each PDF.
- `scripts/ocr_external.py` and `scripts/evaluate_external.py`: a `letters` source; reports `external-letters-1.1.18.md` and `.json`, counts only. Built 2026-12-20 with `make external-letters-ocr` and `make external-letters-eval`. The hand labels are read from `data/external/letters/gold/test.jsonl` when it is there.
- About a day and a half, plus about an hour of fetching and the hand labelling of the test letters.
