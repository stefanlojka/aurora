# Open issues and to-do list

Collected after the OCR worker moved to the prefork pool. The details behind each item are in the [ADRs](adr/README.md), the [threat model](security/threat-model.md), the [runbook](operations/runbook.md#known-limitations) and the [evaluation notes](evaluation/README.md). Tick an item when it is done and move the facts into the relevant document.

## Suggested order

1. ~~Get CI running on a real remote~~ (done: GitHub Actions runs on every push to `main`, since 2026-12-15 only in the public repository; [how](05-testing-quality.md#implementation-notes)).
2. ~~Build a small labeled test set from public documents and re-measure~~ (done: CUAD, FATURA and the US forms, [ADR 0011](adr/0011-external-data-sources.md)).
3. ~~Give the inference worker enforced timeouts~~ (done: prefork).

## Most important

- [x] **CI runs and is green** on GitHub: all six jobs pass (`backend`, `model`, `frontend`, `images`, `e2e`, `failures`), including the end-to-end job on the full compose stack. The first run failed because an unpinned scikit-learn changed the model's calibration; the ML stack is now pinned (see the next item for the rest).
- [x] **Python dependencies are locked:** `constraints.txt` (`make lock`) is used by `make install`, CI and every Python image, and CI fails on an unpinned package. The inference worker refuses a model trained under other ML library versions ([ADR 0006](adr/0006-model-registry-and-reproducible-evaluation.md)).
  - [x] **Base and service images pinned by digest, Tesseract and its language data exactly, and Python 3.14** (2026-12-15, [result](operations/python-3.14-and-base-images.md#result-2026-12-15)). The same predictions and the same OCR text as on 3.12. The other Debian packages are still upgraded at build time (option A).
    - [x] The project's deployment runs the 3.14 images (moved 2026-12-15).
  - [x] **The build backend is pinned too** (2026-12-15): `setuptools` is in `constraints.txt`, and the project is always built under that lock, without which pip builds it with the newest setuptools of the day. A test checks both.
  - [x] **Every package is checked against its SHA-256** (2026-12-15): both locks hold the hashes, and `scripts/install.py` installs from them in the images, CI and `make install` ([ADR 0013](adr/0013-deployment-hardening-and-supply-chain.md)). The same packages as before in every image. One exception, for development only: `editorconfig-checker` downloads its program while it is built, and nothing checks that download.
- [x] **A public demo on Hugging Face** ([ADR 0016](adr/0016-public-demo-as-a-recording.md)): free, with the samples only.
  - [x] Built and tried locally (2026-12-17): `make demo-site`.
  - [x] [Published](https://huggingface.co/spaces/stefanlojka/aurora) as a free static Space (2026-12-17).
- [x] **Order of the processing stages** (2026-12-17): the API listed a run's processing stages in no fixed order, so a document's page could show the inference before the OCR. The document, its history and the failed runs now list them in the order they run; an integration test checks it.
- [ ] **ML evidence can't support claims about real documents.**
  - The training data is synthetic, and the same author wrote the generator and the extraction rules.
  - The 1.0 macro-F1 mostly shows that templates were memorised.
  - On unseen layouts, `contract_value`, `due_date` and `reference_number` score F1 0.0.
  - Version 1.1.18 (like 1.0.0 and 1.1.0 to 1.1.17) sends 28% of the synthetic test documents to review because of their type, although all types were right. All of them have a layout the model never saw. Recalibrating isn't the remedy ([why](evaluation/unnecessary-reviews.md#why-not-recalibrate)).
  - [ ] **Fewer unnecessary reviews** ([plan](evaluation/unnecessary-reviews.md)): on 47 of 600 synthetic validation documents, nothing is wrong and a person is asked anyway (127 until 2026-12-16).
    - [x] Step 1: measure every reason for a review ([report](evaluation/review-load-1.1.6.md), checked in CI).
    - [x] Step 2: dates with full stops are day first. **Not built:** a training contract writes `04.18.2018`, so full stops prove nothing ([result](evaluation/unnecessary-reviews.md#step-2-dates-with-full-stops-are-day-first-stopped-2026-12-14-not-built)).
    - [x] In place of step 2: `AURORA_DATE_ORDER=day-first`, off by default (2026-12-14). On validation, unnecessary reviews fall from 123 to 67. Not for operators who receive American documents ([risk](evaluation/unnecessary-reviews.md#step-2-now-a-setting-for-the-operator-built-2026-12-14)).
    - [x] Step 3: no vendor warning for suppliers that people have confirmed on two invoices with the same IBAN (2026-12-14). The gain on real invoices isn't known, because synthetic suppliers don't repeat.
    - [x] Step 4: measured how many examples a new layout needs (2026-12-14): about 20 for 11 of 12 synthetic layouts ([result](evaluation/unnecessary-reviews.md#step-4-how-many-examples-a-new-layout-needs-experiment-done-2026-12-14)).
    - [x] Step 5: no date warning when only day first is possible (2026-12-16): 127 fall to 117, or to 102 when documents arrive within 30 days of their date ([result](evaluation/unnecessary-reviews.md#step-5-dates-that-can-only-be-day-first-built-2026-12-16)).
    - [x] Step 6: no date warning when only day first fits the terms, and no vendor warning for a name at the top of the page, unless the supplier is known with another IBAN (2026-12-16): 117 fall to 46 ([result](evaluation/unnecessary-reviews.md#step-6-dates-that-fit-the-terms-and-vendors-at-the-top-of-the-page-built-2026-12-16)). On the 1,800 training documents, errors without a warning rise from 39 to 43.
    - [x] With 1.1.7: the review rate of known and unseen layouts on the test split (0 of 575 and 225 of 225).
  - [ ] **Errors nobody is warned about** ([analysis](evaluation/unnecessary-reviews.md#the-other-side-errors-nobody-is-warned-about-built-2026-12-16)): 4 of 600 synthetic validation documents (29 until 2026-12-16, 15 until 2026-12-18).
    - [x] Warn about numbers and company names that look misread (2026-12-16).
    - [x] Warn when a scan damaged the label or the value of an empty optional field: `rules-1.12.0`, model 1.1.10 (2026-12-16, [result](evaluation/README.md#rules-1120-warnings-where-a-scan-damaged-the-label-or-the-value-model-1110)).
    - [x] The project's deployment runs 1.1.15, with rules 1.17.0 (2026-12-17).
    - [x] Warn about misread letters on noisy scans: `rules-1.20.0`, model 1.1.18 (2026-12-18, [result](evaluation/misread-words.md#result-2026-12-18-passes)). 15 fall to 4, and one more document is flagged where nothing is wrong. The 4 left are words the noise ran together and a line it dropped.
    - [x] The project's deployment runs 1.1.17, with rules 1.19.0 (since 2026-12-17) ([how](operations/runbook.md#model-operations)).
  - [ ] **Learn from approved documents, and catch misread names** ([plan](evaluation/approved-documents-and-names.md)):
    - [x] Part A (2026-12-14): names are kept out of the words of a model trained on approved documents, and its report shows whether the training helped. With 20 documents of a new layout, 9.5% still go to review (8.5% without the name filter).
    - [x] Part B, step 1 (2026-12-14, **passes**): reading a page again with Swedish only shows 56 of 62 misread names and warns on 1 of 584 right ones ([result](evaluation/approved-documents-and-names.md#result-of-step-1-2026-12-14)).
    - [x] Swedish only can't replace today's reading (2026-12-15): misread names fall from 77 to 7, but 242 more FATURA invoice numbers are wrong or missing ([result](evaluation/approved-documents-and-names.md#result-2026-12-15)).
    - [x] Part B, step 2: the warning on the review screen ([result](evaluation/approved-documents-and-names.md#result-of-step-2-2026-12-15-built-and-the-checks-pass), 2026-12-15). On by default, names of people only. 70 of 77 unflagged misread names warned, 3 of 953 right ones; the second reading takes 1.36 times as long as the first. Part of `rules-1.10.0`: released with model 1.1.8.
  - Fix in progress ([ADR 0011](adr/0011-external-data-sources.md)), in slices:
    - [x] Slice 1: pinned third-party data pipeline and CUAD contracts ([report](evaluation/external-cuad.md)). 1.0.0 recognises 97.1% of the 102 test contracts but auto-accepts none; party extraction is mostly wrong (party_a 38, party_b 6 of 102 correct) and 45 / 59 of the wrong values carry no review flag.
    - [x] Slice 2: FATURA invoices (CC BY 4.0): FATURA's own held-out split, 2,000 images of 10 unseen layouts, read by the production OCR ([report](evaluation/external-fatura.md)). 1.1.0 recognises 98.0% but auto-accepts none. Dates and vendor names are never found (flagged), and 228 wrong invoice numbers and 175 wrong totals would be shown unflagged.
    - [x] **Invoice fixes from slice 2** (extractor `rules-1.3.0`, developed on FATURA's 800-image training sample): abbreviated month names, `Invoice ID`, due-amount total labels, vendor names by legal form or letterhead, currency codes over symbols, and review hints for low OCR word confidence and implausible totals. Extended with a mid-line `Date:` rule and two vendor rules, and with an upscaled second OCR reading of small images ([ADR 0004](adr/0004-ocr-engine.md)). On FATURA test, wrong unflagged invoice numbers 228 → 9, totals 175 → 0, currency 36 → 0; dates 91–99% and vendor names 47% found ([ADR 0011](adr/0011-external-data-sources.md)).
    - [x] **`rules-1.3.0` released** as model 1.1.1 (synthetic only; the bootstrap and CI model until 1.1.2) and in 1.2.1. Deployments upgrade by hand ([runbook](operations/runbook.md#model-operations)).
    - [ ] Invoice follow-ups:
      - 9 wrong invoice numbers and 9 wrong due dates are still unflagged on FATURA test; 43 correct invoice numbers go to review.
      - Vendor names are found in 47% of FATURA test; four test layouts give 0–50 of 200. Only the training sample may be used to find new rules.
      - [x] **Wrong vendor names without a flag:** [fixed in `rules-1.7.0`](evaluation/README.md#vendor-names-a-fix-then-a-model-that-chooses-planned) (57 of 62 real invoices before, 0 after). Model 1.1.5 is the default and runs in the project's deployment (2026-12-13). Documents processed before keep their old vendor until reprocessed.
      - [x] [Step 2](evaluation/README.md#vendor-names-a-fix-then-a-model-that-chooses-planned), a small model that chooses the vendor: **failed its first criterion** (0 of the 15 layouts needed) and isn't released (2026-12-13). `rules-1.7.0` stays.
      - [x] Template 49 (176 of 200 recognised by 1.1.1) is recognised in all 200 by 1.2.1.
    - [x] Slice 3: US federal blank forms filled with synthetic values, public domain, pinned by SHA-256, downloaded by hand where the agency refuses scripts. Medical certificates: DOL WH-380-E, WH-380-F, WH-385, CA-17, CA-20, VA 21-2680 and three Disability Benefits Questionnaires, DOT MCSA-5875, MCSA-5876. Applications: SSA SS-5, SSA-16, IRS SS-4, W-7, VA 10-10EZ, 21-526EZ ([medical](evaluation/external-us-medical-forms.md), [applications](evaluation/external-us-application-forms.md)). Held out by family; the VA's forms are certificates in training and applications in test. DS-82 (State) isn't used: its PDF has no form fields.
      - [x] **1.2.1 auto-accepts 400 of the 700 held-out forms as contracts, all wrong** (all 300 applications, all 100 MCSA-5875); 1.1.1 sends them all to review. Decided 2026-12-10: the deployment is back on 1.1.1.
      - [x] 1.3.0: trained on the forms' training splits as well (`make train-forms`). **Failed its gates, not released:** all 400 held-out medical forms recognised (none wrong auto-accepted), none of the 300 held-out applications (all called medical certificates, none auto-accepted). The shortcut moved to the type with more training forms.
      - [x] 1.4.0, designed after 1.3.0's test results: five application training forms (OPM SF 3107 and SF 2801, SBA Forms 5C and 1919, CMS-40B), two new test families held out first (FAA SF-424, USDA FSA-2001), validation by family for the applications. **Passes every external gate, fails `test_min_class_recall` on synthetic data, not released:** 36 synthetic applications in held-out layouts called medical certificates (none auto-accepted).
      - [x] Diagnosed on training data only, and added the left-out-layout gate (`layout_gates`): 1.1.1's and 1.2.1's configurations pass, 1.4.0's fails (255 wrong auto-accepted, at thresholds near 0.85).
      - [x] Tried after 1.4.0, on training data only: the left-out-layout threshold, synthetic-only calibration, temperature scaling, group-weighted calibration, template set v3 and a novelty guard. None passes the left-out-layout gate (best: 24 wrong auto-accepted), so no 1.5.0 was trained. The ML line on the forms is closed; recorded in the [evaluation README](evaluation/README.md#training-on-third-party-data-slice-4).
      - [x] **1.5.0, pre-registered on 2026-12-10, closed on 2026-12-11 at the first stage** ([evaluation README](evaluation/README.md#training-on-third-party-data-slice-4)): ten more forms (CMS-484, -847, SF 88, OF 178, I-693, NRC 396; I-90, NRC 398, FWS 3-200-60, the Education disability discharge application; CMS-849 and SF 3112C dropped for lack of fields), validation made of whole families by agency, and a left-out-family gate. Steps:
        - [x] Pin the forms and write their fill functions, one family at a time.
        - [x] Add a validation split to the form sets and the `family_gates` gate.
        - [x] Run the training-data gates; record every configuration tried. Configuration 1 (the released defaults): synthetic gates and `family_gates` pass, `layout_gates` fails (287 wrong auto-accepted). No test split read. Closed by the product owner's decision: no other configuration tried.
        - [x] ~~Only if they pass: train 1.5.0 once and measure it once.~~ Not reached.
      - [x] **1.2.2, pre-registered on 2026-12-11, closed the same day at stage 1** ([evaluation README](evaluation/README.md#training-on-third-party-data-slice-4), [ADR 0012](adr/0012-embedding-novelty-guard.md)): 1.2.1 with a novelty guard in a text-embedding space. Steps:
        - [x] Install the `transformer` extra and the pinned embedding model (approved download).
        - [x] Stage 1: the forms' training splits. **Fails:** 320 of 400 wrong types still auto-accepted (per type: 122), worse than the TF-IDF guard.
        - [x] ~~Stage 2: the forms' validation families, once.~~ Not run.
        - [x] ~~Only if both pass: a privacy decision on the reference embeddings, then package 1.2.2 and measure it once.~~ Not reached.
      - [ ] Using the third-party data safely needs real reviewed documents (the `--feedback` path) to set a calibration or a novelty cut-off with. Not possible without a real deployment.
      - [x] SF-424 and FSA-2001 measured with 1.1.2 (1.1.1's classifier): all 200 recognised, none auto-accepted. 1.2.1 hasn't been measured on them.
      - [x] Gate every model trained on third-party data on the external sources it wasn't trained on (`unseen_source_gates`: no auto-accepted wrong type). 1.2.1 fails it on both form sets.
      - [x] The registry re-checks a package's recorded gate results against the current `quality_gates.json` before promotion and rollback (2026-12-11, [ADR 0006](adr/0006-model-registry-and-reproducible-evaluation.md)). A gate with no recorded result fails. The pretrained 1.2.1 still registers, but can't be promoted: it has no results for the unseen-source and layout gates. Refusals are audited with the gates file's SHA-256.
      - [x] **Extractor `rules-1.4.0` released as model 1.1.2** (2026-12-11; [evaluation README](evaluation/README.md#rules-140-us-forms-model-112)): US names and dates from the forms' training splits; a document's own date order, with `date_order_unknown` when it shows none; names that stop at form words; review hints `name_implausible` and `name_role_unclear`. On the 900 test forms, measured once: names and dates wrong and unflagged 274 (of 700, `rules-1.3.0`) → 3; 67 values correct. The synthetic test split was measured twice (disclosed).
      - [ ] The US rules barely transfer to unseen layouts: on the validation families only physician names are found (16 of 120), on the test forms 67 of 2,100 scored values. A layout-aware or learned extractor would be the next step ([ADR 0005](adr/0005-classification-and-extraction-baselines.md)); the plan is under [Not built](#not-built).
      - [x] **OCR reads English and Swedish, extractor `rules-1.5.0` released as model 1.1.3** (2026-12-11; [ADR 0004](adr/0004-ocr-engine.md), [evaluation README](evaluation/README.md#rules-150-english-and-swedish-ocr-model-113)). On the training forms, names wrong only in a diacritic 93 → 72 and other unflagged wrong names 28 → 5; correct names 747 → 910. The test splits, read again and measured once: FATURA's wrong unflagged totals 0 → 12 and invoice numbers 9 → 17; the US test forms' physician names 46 → 50 correct.
      - [ ] Diacritics still lost: mostly a capital `Ö` read as `O` (72 names on the training forms, unflagged). And the Swedish model misreads some English invoice numbers (`/` as `I`). A better OCR model or engine would be needed.
      - [x] Dates in separate boxes on CMS-484, CMS-847, VA 21-2680, CMS-40B and SBA-5C are read since `rules-1.9.0` (2026-12-14). W-7's applicant name was tried and left out ([result](evaluation/date-formats.md#result-2026-12-14-2)).
      - [ ] `rules-1.4.0` loses 2 of 164 `applicant_name` values on the synthetic test split (noisy held-out layouts); not reproducible on training layouts.
      - [ ] WH-381 and WH-382 (FMLA employer notices) were downloaded but not used: they could be correspondence, which is a product decision.
    - [x] Slice 4: model 1.2.1 trained on synthetic data plus CUAD's and FATURA's training splits ([report](evaluation/document-classifier-1.2.1.md)). 100% of both test splits recognised, 99 of 102 contracts and all 2,000 invoices auto-accepted, none wrong; synthetic test unchanged. Source gates added (accuracy ≥ 0.95, no auto-accepted wrong type on each source's test split). Installed by hand, since CI can't rebuild it.
      - [x] Each source holds one document type, so a source shortcut couldn't be ruled out by these test splits. Slice 3's forms measured it: 1.2.1 calls US government forms contracts (above).
      - [ ] Application, medical certificate and correspondence still have synthetic training data only.
    - [x] Slice 5: VRDU's real contracts and invoices, evaluation only, [pre-registered and measured once](evaluation/README.md#real-broadcast-documents-vrdu-pre-registered). No wrong type auto-accepted by 1.1.3 or 1.2.1. The rules find none of the 160 labelled contract values.
      - [x] Contract rules for these layouts (`rules-1.6.0`), [with pass criteria](evaluation/README.md#contract-rules-for-vrdus-layouts-rules-160-planned).
        - [x] Step 1, wording and two-digit years: passes its check on 38 contracts (number correct in 21, value in 34 of 37, dates in 20 of 22; one wrong and unflagged).
        - [x] Step 2, the position of words, for contracts that print "Contract #" away from its value, [planned with pass criteria](evaluation/README.md#step-2-the-position-of-words-planned): passes its check (number correct in 34 of 38, nothing wrong).
          - [x] **Bug, any document type:** word boxes were wrong on PDF pages with a rotation setting or a crop box, so the review screen highlighted the wrong place. Fixed ([ADR 0004](adr/0004-ocr-engine.md)); documents processed earlier need reprocessing.
          - [x] Don't take a house number after "Contract / Revision" for the contract number.
        - [x] Model 1.1.4 built and [measured once on VRDU's and CUAD's test splits](evaluation/README.md#model-114-the-test-splits): 145 of 160 VRDU contract values correct (before: none), 2 wrong and unflagged; CUAD unchanged. No layout-aware experiment.
        - [x] The product owner accepted 1.1.4 with its 2 wrong and unflagged values (2026-12-12). It was the default until 1.1.5.
      - [x] Pages scanned upside down were read as noise, also where the PDF brought its own bad text layer. They are now turned upright, and so are sideways ones (2026-12-13, [ADR 0004](adr/0004-ocr-engine.md)). Documents processed earlier need reprocessing; the stored test texts weren't read again.
      - [x] **Bug, photos:** the preview ignored a photo's rotation tag, so the review screen showed it sideways with highlights in the wrong place. Fixed (2026-12-13).
      - [x] 1.2.0's vocabulary held real people's names from CUAD (5 full names found); withdrawn. 1.2.1 keeps name-like third-party terms out of the vocabulary, and the same check finds none ([ADR 0011](adr/0011-external-data-sources.md)).
      - [x] **Pretrained 1.2.1 published** as the GitHub release `model-document-classifier-1.2.1` (commit 14cf87f), archive SHA-256 as pinned in `ml/releases.py`. `make fetch-model` downloads and verifies it.
  - [x] **Contract party rules returned wrong names with high confidence on real contracts** (the "between X and Y" rule matched boilerplate such as "the entire agreement between the parties ..."). Fixed in extractor `rules-1.2.0` (parties from the preamble only), developed on CUAD's training split and released as model 1.1.0. On the CUAD test split, measured once: party_a 38 → 75 and party_b 6 → 53 of 102 correct; wrong unflagged values 45 → 8 and 59 → 5. Still open: party_b is found in only 52% of real contracts (missing values are flagged for review), and three-party preambles keep only the first two.
- [x] **OCR accuracy (CER/WER) is measured** on synthetic, machine-rendered pages: `make ocr-eval`, [report](evaluation/ocr-tesseract.md), [ADR 0004](adr/0004-ocr-engine.md). The harness found and fixed two defects in the OCR path (a contrast stretch that destroyed noisy sparse pages, and a page-segmentation mode that failed on columns and skew).
- [x] **Transformer classifier compared** with TF-IDF (2026-12-12, pre-registered): neither bge-small nor multilingual DistilBERT met the criterion ([result](evaluation/README.md#transformer-comparison-pre-registered)). The [calibration follow-up](evaluation/README.md#follow-up-a-calibration-that-cant-collapse-bge-small-training-data-only) for bge-small failed too, so this is closed.
- [x] **Warn about likely misses:** an optional value that AURORA didn't find got no warning, even when its label was printed. [Planned with pass criteria](evaluation/README.md#warn-about-likely-misses-planned) (2026-12-13).
  - [x] Step 1, the rule (`rules-1.8.0`): **passes**. On the 38 check contracts, all 22 missed end dates and all 37 missed contract values get the warning.
  - [x] Date ranges printed without spaces ("04/06/26-05/03/26") get the warning too. Changed after the check, which wasn't repeated.
  - [x] Step 2: the message on the review screen, model 1.1.6 (the default), and CUAD's and FATURA's test splits, measured once: few false alarms (0 of 600, 2 of 95 and 3 of 102), but only 9 missed values to catch, 3 of them caught.
  - [x] Update the project's deployment to 1.1.6 (2026-12-13).
- [x] **Extraction rules 1.9.0, released as model 1.1.7** ([plan](evaluation/date-formats.md), 2026-12-14), after the known suppliers:
  - [x] Part A (2026-12-14, **passes**): read `2024/07/26` and dates with dashes (`07-26-2024`), and warn when an empty due date has one.
  - [x] Part B (2026-12-14, **passes**): read the two sick-leave dates one at a time. On synthetic validation, 14 dates more are found, all right.
  - [x] Part C (2026-12-14): dates in separate boxes **pass** on five US forms (181 dates more, all right). The name on the W-7 **fails** (7 of 40 wrong without a warning) and is left out.
  - [x] The release: model 1.1.7 passes its gates and is the default for new deployments ([result](evaluation/date-formats.md#result-2026-12-14-3)).
  - [x] ~~Update the project's deployment to 1.1.7.~~ Replaced by 1.1.8, below.
- [x] **Extraction rules 1.10.0, released as model 1.1.8** (2026-12-15): the warning for names a second reading reads differently (above), and the start date of contracts that are "valid from … until …" ([result](evaluation/date-formats.md#after-117-contracts-that-are-valid-from), 2026-12-14). 1.1.8 passes every quality gate and is the default for new deployments ([result](evaluation/date-formats.md#release-as-118-2026-12-15)). On synthetic validation 202 documents go to review instead of 215, and 17 start dates more are found.
  - [x] The project's deployment runs 1.1.8 (2026-12-15, from 1.1.6, after a backup). Documents processed earlier keep their values until they are reprocessed.
- [x] **Extraction rules 1.11.0, released as model 1.1.9** (2026-12-15): amounts printed in an unusual way are read better and flagged ([result](evaluation/README.md#rules-1110-amounts-printed-in-an-unusual-way-model-119)). On synthetic validation, 29 documents have an error and no flag instead of 31.
  - [x] The project's deployment runs 1.1.9 (2026-12-15, from 1.1.8). Documents processed earlier keep their values until they are reprocessed.
- [x] **Extraction rules 1.13.0, released as model 1.1.11** (2026-12-16): a contract that states no start date gets the date of its opening sentence as a proposal, always for a person to check ([result](evaluation/README.md#rules-1130-the-date-of-the-agreement-as-a-proposed-start-date-model-1111)). On CUAD's training contracts, 137 of 167 start dates are right instead of 38.
- [x] **Extraction rules 1.14.0, released as model 1.1.12** (2026-12-16): a number with more digits behind it goes to a person ([result](evaluation/README.md#rules-1140-numbers-the-scan-cut-off-model-1112)). On fresh generated scans, wrong numbers without a warning fall from 27 to 12 of 1,920 scans. Almost all of the gain is in letters.
- [x] **Extraction rules 1.15.0, released as model 1.1.13** (2026-12-16): a number needs a digit, so a heading or the next label is no longer taken for it ([result](evaluation/README.md#rules-1150-a-number-has-at-least-one-digit-model-1113)). 54 of 62 VRDU invoices had the number `INVOICE`, and 22 of 408 CUAD contracts had a word. They are now empty and go to a person.
- [x] **Extraction rules 1.16.0, released as model 1.1.14** (2026-12-16): an invoice's number and date are also found beside their label on the page ([result](evaluation/README.md#rules-1160-invoice-numbers-and-dates-beside-their-label-model-1114)). On VRDU's 62 development invoices, numbers go from 5 to 57 and dates from 0 to 57. All 62 still go to review, because the model isn't sure of their type.
- [x] **Extraction rules 1.17.0, released as model 1.1.15** (2026-12-17): an invoice's vendor is also found under `Remit To` or `Payment To` on the page, a call sign with less confidence ([result](evaluation/README.md#rules-1170-whom-an-invoice-is-paid-to-model-1115)). On VRDU's 62 development invoices, vendors go from 21 to 60, 45 of them the station on the invoice. No review is saved.
- [x] **Extraction rules 1.19.0, released as model 1.1.17** (2026-12-17): a date with a month name whose comma a scan read as a semicolon or a full stop (`August 15; 2024`) is read, with a lower confidence. On 6,968 training documents and scans, 64 dates that were missing or wrong are now right, and one CUAD contract gets an end date its labels don't have ([result](evaluation/README.md#rules-1190-dates-whose-comma-a-scan-damaged-model-1117)).
- [x] **Extraction rules 1.18.0, released as model 1.1.16** (2026-12-17): releases the rule changes of the code review of 2026-12-17, which had kept the name `rules-1.17.0`, with two corrections made on development data: only a Norwegian IBAN has 15 characters, and a total is compared with the subtotal below it where none is above ([result](evaluation/README.md#rules-1180-a-reviews-corrections-checked-on-development-data-model-1116)). One hint more on 6,968 training documents and scans; 1.1.16 has 1.1.15's numbers.
- [x] **Extraction rules 1.20.0, released as model 1.1.18** (2026-12-18): review hints for misread letters on noisy scans: a word in a name, a company or a subject that the OCR's dictionary knows only with a letter read differently, an amount cut off at a digit-like letter, a number ending in one, and damaged years, subject labels and IBANs behind an empty optional field ([result](evaluation/misread-words.md)). On 2,160 degraded-page readings, 36 wrong values that had no hint get one, and none of 9,302 right values does. The project's deployment still runs 1.1.17.
- [x] **VRDU's 182 reserve documents measured once** (2026-12-17), by a plan written before they were opened ([result](evaluation/README.md#vrdus-reserve-result)). The rules hold: 96% of contract numbers right, invoice numbers, dates and vendors found on 45 of 46, nothing certainly wrong without a flag. VRDU has no untouched document left.
- [ ] **Still not measured:** OCR accuracy on real scans.
- [x] **Tesseract vs PaddleOCR: stopped, Tesseract stays** (2026-12-18). PaddleOCR took 48 seconds per page on this Mac's CPU, and Tesseract's known weak spots (noisy scans, skew, skipped text) have cheaper remedies. Accuracy was not measured ([reasons](evaluation/ocr-engines.md#stopped-2026-12-18-tesseract-stays)).
- [ ] **OCR follow-ups from the harness** (details in [ADR 0004](adr/0004-ocr-engine.md#evidence-measured)):
  - [x] Swedish letters were lost with English language data (0 of 52 words read correctly). Production reads `eng+swe` since 2026-12-11 ([ADR 0004](adr/0004-ocr-engine.md)). Most diacritic errors that remain are a capital `Ö` read as `O`.
  - [x] Pages tilted by 3 degrees or more were read badly (5.4% wrong characters at 3 degrees, 15.2% at 5) without being less confident. They are now read straightened (2026-12-18, [ADR 0004](adr/0004-ocr-engine.md), [result](evaluation/straightened-pages.md)): 0.6% at both. Adopted by the owner's decision although 3 fewer words with Swedish letters were found on poor scans. It acts on 1 of 4,932 training and development pages.
  - [x] OCR collapsed abruptly at high noise (sigma 40, or sigma 18 on dim ink). Noisy pages are now also read through a median filter (2026-12-16, [ADR 0004](adr/0004-ocr-engine.md)): on generated `severe` pages, wrong characters fall from 100% to 8.8%, and pages without noise don't change. No development document is noisy enough to show the effect on a real scan.
  - [x] Page confidence cannot see text that was never recognized: a page with a whole sentence missing scored 0.917. A warning for skipped text was measured and **not built** (2026-12-16, [ADR 0004](adr/0004-ocr-engine.md#evidence-measured)): it finds the text, but would flag 46% of FATURA's training invoices and caught almost no lost field value.
  - [x] A letter whose reference number is lost because its label was partly unread gets no warning. Measured on 1,208 generated scans: 4 cases, too few for a rule (2026-12-16). Wrong numbers were more common and now get a warning ([result](evaluation/README.md#rules-1140-numbers-the-scan-cut-off-model-1112)).
  - ~~The sample scans drew empty boxes for Swedish letters~~ (done 2026-12-11: they use Bitstream Vera, the generator refuses a letter it can't draw, and the image PDF's dates are fixed so regenerated files diff cleanly; [ADR 0004](adr/0004-ocr-engine.md)).
  - [x] One OCR slip lost the sick-leave end date (and, before `rules-1.9.0`, the start date too): the old certificate scan read `August 15; 2024`. Found on a demo sample, not a test split. Read since `rules-1.19.0` (2026-12-17).
- [x] **Inference timeouts are enforced.** The inference worker originally moved to the prefork pool like OCR; since 2026-12-15 both run on `workers/runner.py` with per-task subprocess soft/hard limits ([ADR 0002](adr/0002-asynchronous-processing-and-job-lifecycle.md), [ADR 0009](adr/0009-self-hosted-inference.md), [ADR 0015](adr/0015-postgresql-job-queue.md)). Verified by hand and covered by `make failure-test`.

## Security

Details in the [threat model](security/threat-model.md).

- [x] **HTTPS only** (2026-12-16; optional since 2026-12-11): with the certificate in `infrastructure/tls/`, or one from AURORA's own authority.
- [x] **TLS inside the compose network** (2026-12-16, [design](security/internal-tls.md)): PostgreSQL, MinIO and the API, with an alert 30 days before a certificate ends. Not the metrics.
- [ ] No encryption at rest by AURORA itself. On this project's Mac, FileVault encrypts the disk.
- [x] **Redis requires a password** (2026-12-11): generated by `make env`; strict profiles refuse a URL without one. Existing `.env` files needed it added. Since 2026-12-15 there is no Redis ([ADR 0015](adr/0015-postgresql-job-queue.md)).
- [x] **Login throttling** (2026-12-11, [ADR 0008](adr/0008-authentication-and-document-authorization.md)): 5 failures per account or 20 per address in 15 minutes lock it for 15 minutes; admins can unlock.
- [x] **Ending sessions** (2026-12-11): sign-out, an admin's *End sessions* and deactivation make the user's tokens stop working.
- [x] **A new sign-in is no longer refused when the server's clock is set back slightly** (2026-12-14, [ADR 0008](adr/0008-authentication-and-document-authorization.md)). A failure test found it; a difference of up to 10 seconds is now accepted.
- [x] **Search text ended up in logs** (found and fixed 2026-12-14, step 1 of the [search plan](architecture/search.md)): nginx logged it with the address, and the API logged it when the database refused a search. Such database errors could also hold page texts and field values.
- [ ] Signing in with a company account (OIDC), which also brings a second factor ([plan](security/company-sign-in.md)):
  - [x] **Step 1, the API** (2026-12-14). Off until a provider is configured.
  - [x] **Step 2, the web app** (2026-12-14): the button, the way back, and *Company account* in the user administration.
  - [ ] Step 3, Keycloak for demos and tests: on hold (decided 2026-12-14). Until then nobody has tried the sign-in with a real provider; do that before relying on it.
- [x] **Signing out ends only this browser's sessions** (2026-12-14, [plan](security/sign-out.md)). Before, it ended all of the user's sessions; *Sign out on all devices* still does.
- [ ] The token stays in `sessionStorage` (ADR 0008's trade-off, with a strict CSP).
- [x] **The OCR worker has its own database role** (2026-12-11): `aurora_ocr`, five tables, insert-only audit; our containers drop all capabilities and run read-only with `no-new-privileges`.
- [x] **Credentials per service** (2026-12-11): a MinIO user per service, limited by a policy; the OCR worker gets no `.env` and no JWT secret (ADR 0013).
- [x] **Only `init` gets the whole `.env`** (2026-12-13, [ADR 0013](adr/0013-deployment-hardening-and-supply-chain.md)): the inference and maintenance workers have their own database roles, only the API gets the JWT secret. (The scheduler got only Redis; both went on 2026-12-15.)
  - [x] **Bug found on the way:** with `AURORA_AUTO_APPROVE_STRAIGHT_THROUGH` on, every document that needed no review failed. The setting is off by default and had no test. Fixed and tested.
- [x] **The API has its own restricted database account** (2026-12-13, [plan and results](security/api-database-role.md)). Before, it connected as the owner role, a superuser. An existing `.env` needs `AURORA_API_DB_PASSWORD` ([runbook](operations/runbook.md#start-stop-upgrade)).
- [x] **Workers ignore commands sent through Redis** (2026-12-13): Celery's remote control let any service stop the others. Its scheduler also no longer adds a useless message a day to a queue nobody reads. Since 2026-12-15 there is no Redis ([ADR 0015](adr/0015-postgresql-job-queue.md)).
- [x] **Each service has its own Redis user** (2026-12-13, [plan and results](security/redis-accounts.md)), limited to its queues. Before, all shared one password with full rights. An existing `.env` needed five new passwords. Since 2026-12-15 there is no Redis ([ADR 0015](adr/0015-postgresql-job-queue.md)).
- [x] **The workers have health checks** (2026-12-13, `workers/healthcheck.py`; originally also the separate scheduler container before [ADR 0015](adr/0015-postgresql-job-queue.md) moved scheduling into the maintenance worker), so `make up` fails when one can't start.
- [x] **A hard-killed OCR task takes Tesseract with it** (2026-12-11): `setpriv --pdeathsig KILL`, tested on Linux.
- [x] **Dependency vulnerability scanning** (2026-12-11): `pip-audit` on `constraints.txt` and `npm audit` on `package-lock.json`, on every push and every Monday (`.github/workflows/audit.yml`). Both clean when added.
- [x] **Container images are scanned** (2026-12-11): Trivy, pinned by digest, on every push; fails on fixable HIGH/CRITICAL in the custom images. Third-party compose images are scanned too, as a warning only (2026-12-17); their remaining findings wait for upstream releases ([ADR 0013](adr/0013-deployment-hardening-and-supply-chain.md)). Since 2026-12-17 PostgreSQL and Grafana are built as our own images, without `gosu` and without the unused Grafana plugins; Grafana's last 7 findings are accepted until 2027-01-17.
- [x] **The packages for experiments are locked and audited too** (2026-12-14): `constraints-experiments.txt` pins what MLflow and the transformer experiments add. The MLflow image took the newest 2.x version until then, which has 29 known vulnerabilities by the audit; it now gets 3.18.1, which has none.
- [x] **Actions pinned by commit SHA; Dependabot** for actions, npm, base and compose images, with a 7-day cooldown (2026-12-11). Python updates stay manual (`make lock` and a model evaluation).

## Operations

- [x] **Alerts are sent as emails** (2026-12-13) by Grafana, once a mail server is set in `.env` ([runbook](operations/runbook.md#alert-emails)).
- [ ] Nothing outside the host notices when the host stops: no email is sent then.
  - [x] **A watch outside Docker** (2026-12-16, [plan](operations/host-watch.md)): `scripts/watch-host.sh` emails when Docker, Prometheus or Grafana stops.
  - [ ] Its cron job has to be set up by hand ([how](operations/runbook.md#the-host-watch)), and the emails need a mail server in `.env`.
  - [ ] The Mac itself being off or asleep still needs something on another machine.
- [x] **Retention is scheduled** (2026-12-11): daily at 03:00 UTC on a maintenance worker that may only list and delete stored files (ADR 0014). CI also runs weekly, rescanning freshly built images.
- [ ] Single host: no replication, so the recovery point is the backup interval.
- [ ] No Kubernetes setup (`infrastructure/kubernetes/` is empty on purpose, see its README).
- [x] **Backups are encrypted and made daily** (2026-12-13, [runbook](operations/runbook.md#backup-and-restore)), once `make backup-key` has run. This project's deployment uses them, and a trial restore was identical ([result](operations/backups.md#steps)).
- [ ] The backups are on the same disk as AURORA. `AURORA_BACKUP_DIR` moves them to another one.
  - [x] **Bug fixed 2026-12-13:** changed alert rules only took effect when Prometheus was restarted by hand. It now notices them itself.
  - [x] **Bug fixed 2026-12-13:** a backup from before the newest table (migration 0004) couldn't be restored. The restore script now replaces the whole database, and a failure test covers it.
  - [x] **Bug fixed 2026-12-13:** after a restore on a new machine, every new document failed: the restore kept the new installation's own model file instead of the one in the backup ([details](operations/backups.md#steps)).

## Architecture and code

- [x] **The `workflows` module was too large:** `pipeline.py` (661 lines) did five jobs. It is now a `processing` package next to review, retention and the read side, with import-linter contracts between them ([how](architecture/workflows-split.md), 2026-12-13).
- [x] **The API can run as several processes** (2026-12-14): `AURORA_API_PROCESSES`, with a processor core for each. They count together, like the workers' processes. One stays the default, because more don't help on one core ([measured](operations/runbook.md#metrics-dashboard-alerts)).
  - [x] **Bug fixed on the way:** when the last document with a status was gone, the metrics kept its old count until the API restarted.
  - [x] **Bug fixed on the way:** while the database was down, `/metrics` failed and the API's error counts were missing. They are now served, and a new alert says what can't be reached. `/metrics` still queries the database on every scrape (every 15 s); until 2026-12-15 it also asked Redis.
- [x] **Celery on Redis was the most debatable choice.** The database already held the leases, fencing and reconciler, so Celery was mostly a wake-up signal plus beat scheduling.
  - [x] Replaced on 2026-12-15 ([plan](architecture/postgres-job-queue.md), [ADR 0015](adr/0015-postgresql-job-queue.md)): PostgreSQL takes the jobs (`SKIP LOCKED`, `LISTEN`/`NOTIFY`), `workers/runner.py` keeps the time limits, the maintenance worker runs the schedule. Two services, six secrets and 11 packages fewer.
  - [x] **Bug found on the way:** production accepted the development storage key; the check for the Redis password had hidden it. It is now refused.
  - [x] The check (step 6): end-to-end, failure and full tests pass, and the pipeline is not slower; idle workers use a little more CPU and hold 6 or 7 more database connections ([measured](architecture/postgres-job-queue.md#result-postgresql-step-6-2026-12-15)).
  - [x] The project's deployment moved (2026-12-15): a backup, then `make up`; the browser tests passed against it. The `redis-data` volume and the Redis lines in its `.env` are removed.
  - [x] **Found afterwards: one thread per Tesseract** ([measured](architecture/postgres-job-queue.md#afterwards-one-thread-per-tesseract-2026-12-15)). A failure test timed out in the public repository's CI. The OCR worker's processes slowed each other down; scans now finish in half the time.
- [x] **Many requests at once no longer lock up the API** (2026-12-14, [measured](operations/runbook.md#metrics-dashboard-alerts)). With 128 clients at once it fell to 3 answers per second, and 37% of the requests failed. Only as many requests are now let in as there are database connections, and the others wait their turn. The pool stays at 10, because more connections weren't faster.
  - [x] **Bug fixed on the way:** an upload stopped all other requests while it was checked and stored. It now runs in a thread like the rest. With four small uploads at a time, the health check's median answer took 5 ms instead of 49.
- [x] **Old runs no longer fill the storage** (2026-12-13): page images and OCR files of a replaced run are deleted after 30 days ([ADR 0014](adr/0014-scheduled-retention-and-maintenance-worker.md)); its database records stay.
  - [x] **Bug found on the way:** deleting a document while a worker was processing it let the worker store its text or values again. Fixed and tested for both stages.
- [x] **A failed upload no longer leaves its file behind** (2026-12-14, [how](operations/stray-uploads.md)). If the database failed between storing an uploaded file and saving its record, the file stayed without a document, and nothing found it.
  - [x] Step 1: an upload announces its file before storing it.
  - [x] Step 2: a daily job deletes the files of failed uploads.
- [x] **Integration clients learn when an approved result is withdrawn, and why** (2026-12-13): they poll a list of changes ([API](api/README.md#polling-for-changes), [plan](api/withdrawn-results.md)).
- [x] **A client that polled `/results` could miss one of two overlapping approvals** (found and fixed 2026-12-13): approvals are now saved one after the other, with times in the same order.
- [x] **Search** ([plan](architecture/search.md), 2026-12-14): finds other word forms ("invoices" finds "invoice"), ignores accents ("wikstrom" finds "Wikström"), and finds parts of numbers, values corrected by a reviewer, and file names.
- [x] **The reason for deleting a document** was part of the address, so nginx's error messages could contain it. It is now sent in the request body, like the search text, and a test checks that no address takes free text (2026-12-14).
- [x] **A review of the whole project** (2026-12-15) named 71 problems; nearly all were real and are fixed, each with a test where one is possible. The ones that mattered most:
  - The API's limit on how long a query may run was lost on most connections, and an unusual role change could have given an API key an admin's rights ([ADR 0008](adr/0008-authentication-and-document-authorization.md)).
  - Deleting a document left names and amounts in its validation messages, and files the storage couldn't delete counted as deleted ([ADR 0014](adr/0014-scheduled-retention-and-maintenance-worker.md)). Migration 0012 cleans up what was left.
  - A document processed again kept its old type ([ADR 0007](adr/0007-human-review-and-confidence-routing.md)).
  - Large pages in a small file could use up a worker's memory, and some patterns took minutes on blank lines.
  - The workers could reach the internet, the API and Grafana ([ADR 0013](adr/0013-deployment-hardening-and-supply-chain.md)).
  - [x] Looked at and left: the classification threshold is chosen on the documents the calibration was fitted on. Chosen on documents left out of the fit it would be 0.964 (by document) or 0.960 (by layout) instead of 0.971, so today's is the stricter one.

## Frontend

- [x] **Screen tests** (2026-12-13): 43 tests run single screens in a browser against a simulated API (`make web-test`), in addition to the 7 end-to-end tests. They found these bugs, all fixed:
  - Opening or reloading the page while the API was down signed the user out. It now says so and offers another try.
  - A refused correction closed the editor, and a failed rejection was reported behind its dialog.
  - Nothing was shown when a download, a tab of the document page, the review pages or a model report failed to load.
  - A page image that failed late hid the image of the page opened next.
  - A double click created two API keys and showed only one, or sent a rejection twice.
  - A search for one character showed the previous search's matches.
- [x] **Phones** ([plan](architecture/phone-layout.md), 2026-12-14): every page fits, the lists show everything without scrolling sideways, and on the review page each uncertain value has a cut-out of the page and large buttons, also on a tablet held sideways. Not tried on a real phone, because AURORA can only be reached from this computer.
- [x] **The Models table fits a tablet and a laptop** (2026-12-15). Below 1536 px its six metrics share one column and the stage and dates stand under the version, because beside the menu the eleven columns didn't fit at 1024 px (a tablet held sideways) or even at 1280 px. A browser test checks 768 to 1536 px. Since 2026-12-17 each metric has its own column again at every width, with a short header; below 1680 px the stage, dates, thresholds, gates and buttons stand under the version instead (1536 px was too narrow with the fonts on Linux, as CI showed).
- [ ] No ESLint: its TypeScript support doesn't work with TypeScript 7.0. typescript-eslint 8.76 supports TypeScript 7 from 7.1 on, through its `tsrs` package; both were still pre-releases on 2026-12-17. Decided that day: wait for the stable TypeScript 7.1 rather than pin pre-releases or switch to another linter.
- [x] **Loading the web app** (2026-12-14): nginx sent its one 858 kB script uncompressed. Scripts are now compressed, and each page's code is a file of its own, loaded when the page is first opened. The sign-in page loads 183 kB of script instead of 858 kB.
- [ ] Dependencies are on very new major versions (TypeScript 7, MUI 9, Vite 8, React Router 8).

## Testing gaps

- [x] **[Automated failure tests](operations/failure-tests.md)** (2026-12-13) for worker crashes, time limits and service outages. All four steps are built: documents now wait up to an hour for storage instead of failing after 15 s, inference no longer skips checks when storage is down, and a database outage gives a 503 instead of a 500. `make failure-test` covers all eight scenarios and is a CI job. The job's first run on GitHub passed in 13 min, which makes CI about 22 min long.
- [x] **The MLflow logging code works** (2026-12-14): a small training run arrived in the locked server with its parameters, metrics, model and report. Tried by hand; no automated test covers it. Since 2026-12-15 `metadata.json` is among the files too; it was written after the upload before.

## Not built

- [ ] Semantic search and RAG (a stretch goal in the spec; [ADR 0010](adr/README.md#index) is therefore not written).
- [ ] DVC.
- [ ] **Layout-aware extraction** (discussed and tried 2026-12-18; steps 1 and 2 stopped in development, step 3 planned). It would address the US rules on unseen layouts (above), in steps:
  1. [x] **A light learned extractor with scikit-learn: tried and stopped in development (2026-12-18)** ([result](evaluation/layout-extractor.md#development-2026-12-18-stopped-before-the-check)). On forms it hadn't seen, its wrong values outnumbered the right ones at every threshold, and were just as confident. The validation families weren't used. What was planned:
     - Each OCR word gets features: its text pattern, its position on the page, and the nearest label word with its direction and distance (for example "right of `Invoice no.`").
     - A gradient-boosted classifier picks the value for each field.
     - It needs no new runtime dependency and keeps the worker image small. It should generalize better than hand-written rules, but less than a pretrained model.
     - Estimate: about a day.
  2. [x] **[LiLT](https://huggingface.co/docs/transformers/model_doc/lilt) (MIT licence): tried and stopped in development (2026-12-18)** ([result](evaluation/layout-extractor.md#step-2-development-2026-12-18-stopped-before-the-check)). On forms it hadn't seen it was safe but found too little: 123 of 1,840 values right and 8 wrong at the safe threshold, against 368 needed. The validation families weren't used. What was planned:
     - A pretrained layout transformer that reads words with their boxes. With a multilingual text backbone it can handle Swedish.
     - It brings PyTorch into the inference worker image.
     - Estimate: 1½–3 days, or about a day to a documented negative result. Training time is the unknown, so time one training epoch on the M1 Pro first.
  3. [ ] **More form families for LiLT** (planned 2026-12-18, [plan](evaluation/layout-extractor.md#step-3-more-form-families-for-lilt-plan-pre-registered-2026-12-18)). Both steps stopped because 10 families are too few. Adds 11 public-domain US forms in 6 new families and 300 of VRDU's registration forms as training data only; the gate is step 2's.
  - **Shared first step: labels for the words.** The training data gives the values (synthetic documents, the forms' training splits, FATURA and VRDU training), not which OCR words hold them. Matching values to words with their boxes is about 3–5 hours, and step 2 reuses it.
  - **Rules for both steps:** write the plan and criterion before training, and measure the test splits once ([ADR 0011](adr/0011-external-data-sources.md)).
  - **Looked at and not chosen:**
    - LayoutLMv3 and LayoutXLM: their licences don't allow commercial use.
    - Docling: it is a document converter for search and language models. Its field extraction is a beta API that runs vision-language models, so it falls under the hold on language models.
- [ ] **Let operators connect their own language model** ([plan](architecture/connected-model.md), 2026-12-14), off by default. It suggests values for missing fields, and a reviewer decides. At most 50 of the 87 missing values on the synthetic validation documents can be suggested. On hold (decided 2026-12-14); nothing is built.
- [ ] Week 8 items from the [roadmap](07-roadmap.md): the [case study](case-study.md) is finished, its figures checked (2026-12-17); the demo video isn't made.

## Housekeeping

- [x] The [product requirements](01-product-requirements.md#implementation-notes) and the [roadmap](07-roadmap.md#implementation-notes) say what was built, what differs and what is missing (2026-12-14).
