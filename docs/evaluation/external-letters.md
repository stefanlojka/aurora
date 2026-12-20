# Plan: real letters from authorities (publishable)

**Status: planned (2026-12-19); the letters were chosen, split and fetched the same day ([below](#fetched-2026-12-19)). No letter has been read or measured.** The plan was written before any letter was fetched, so the sources, the splits and the measures were fixed first. Asked for by the product owner on 2026-12-19: data that may also be used for a model that is published.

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

## Phase 2: training and publishing (not planned yet)

After phase 1, in its own plan: training the classifier with the training letters as correspondence (ADR 0011 point 6: synthetic data stays in every class, results per source, source gates). A model trained on them alone, with no DocILE or other non-commercial data, could be published like 1.2.1, with a NOTICE naming the sources. Whether the letters themselves may be redistributed (for CI or the demo) is decided then; until then they stay in `data/`.

## What it doesn't show

- **Letters from authorities only.** Not letters from companies or private persons, which a mailroom also gets, and not handwriting.
- **Mostly born-digital PDFs.** Little OCR is exercised; scanned letters are reported apart.
- **One kind of letter:** a formal response to a consultation, on a subject set by the ministry.

## Work

- `ml/datasets/letters.py`: the register, the fetch list, the manifest, the split and the gold values; tests with made-up pages.
- `scripts/fetch_letters.py`: the polite fetcher (`make fetch-letters`), pinning each PDF.
- `scripts/ocr_external.py` and `scripts/evaluate_external.py`: a `letters` source; reports `external-letters-1.1.18.md` and `.json`, counts only.
- About a day and a half, plus about an hour of fetching and the hand labelling of the test letters.
