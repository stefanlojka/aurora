# Warnings for misread letters on noisy scans (`rules-1.20.0`)

Plan and criterion written on 2026-12-18, after development on training data only and before synthetic validation was measured with the change.

## The problem

On synthetic validation, 15 of the 152 documents with simulated OCR noise have an error that no warning points to ([review load of 1.1.17](review-load-1.1.17.md)). None of the 448 clean documents has one. Fresh noisy documents from the training layouts show where these errors come from: 1,500 documents generated for development (seed 1001, every one noisy), with model 1.1.17 and `rules-1.19.0`. Of them, 153 have an error without a warning, in 173 values:

| Kind | Values | Example |
|---|---|---|
| Letters misread in a name, a company or a subject | 128 | `Lakeside County Adrninistrative Board`, `Rcsponse to your enquiry` |
| An optional field missed without a warning | 40 | `Subjcct: Change of address`, `Payment due: June 10, 2O23`, `IBAN: 5E80 9528 …` |
| A total cut off at a misread digit | 5 | `SEK 139 0S7,40` read as 139.00 |

The confidence of these values is high (0.88 to 0.97), because synthetic validation is text: no word confidence or second reading can lower it. On a real scan the OCR's word confidence catches some such errors, but not all: the degraded pages below have misread names with no warning too.

## The change

Every hint only asks a person to look. No value or confidence changes.

1. **A misread word** (`word_misread`). A word in a name, a company or a subject gets the hint when both of these hold:
   - it isn't in the OCR's own dictionary;
   - it would be in it if one letter were read as text recognition typically misreads it (`rn`/`m`, `c`/`e`, `í`/`i`, `l`/`i`, `0`/`o`, `ö`/`o` and others). From 8 letters, two such letters count.

   Two lower-case words run together (`yourapplication`) also count.
   - **The dictionary:** Tesseract's English and Swedish word lists, 273,742 words, unpacked from the pinned language data by `make word-list`. They are Apache 2.0, by Google ([NOTICE](../../ml/extraction/dictionary/NOTICE)).
   - **Not counted:** words shorter than 4 letters. Also not counted are words run together with a capital inside: real company names are written like that (`VerticalNet`, `PhaseBio`), and on CUAD's training contracts that rule warned on 38 right party names.
   - **Case matters:** a capital `C` isn't taken for an `e`. Before that, `CURO` was taken for `euro`.
2. **A letter among a number's digits** (`digit_misread`). This is an invoice, contract, application or reference number with `O`, `o`, `S`, `l` or `I` between two digits, or at the end of three or more: `REF1200O`, `INV5S8636856`. *Narrowed after the measurement, see the result:* only the letter at the end.
3. **An amount cut off** (the existing `number_cut_off`). Right behind the amount comes a run of digits and digit-like letters (`139 0S7,40`, `1l4174.38`, `78,279.S1`).
4. **The warning on likely misses**, also where:
   - a year is damaged (`2O23`);
   - a subject's label is damaged (`Subjcct:`, `5ubject:`);
   - an IBAN is damaged (`5E80 9528 …`, `SEB2 3855 …`).

   A subject counts only with a colon or the like behind its label: "subject to the terms" isn't a label.

## Development (training data only)

| Data | Before | After |
|---|---|---|
| 1,500 fresh noisy synthetic documents (seed 1001): with an error and no warning | 153 | 29 |
| The same: flagged although nothing is wrong | 64 | 64 |
| 1,500 fresh clean synthetic documents (seed 1002) | no error without a warning; 161 flagged | the same, document by document |

- **The synthetic number flatters the check.** The simulated noise swaps `e`/`c`, `m`/`rn`, `i`/`í`, `0`/`O`, `1`/`l`, `5`/`S` and `8`/`B`, and the check knows all of these. So it was also tried on real OCR output.
- **Real OCR of degraded pages.** These are Tesseract's readings of 540 clean synthetic training documents, rendered as pages and degraded four ways (`fair`, `poor`, `severe`, blurred): 2,160 readings, the same ones used for `rules-1.12.0`.
  - **Wrong values:** 36 that had no hint get one. They include `Kvamby` for Kvarnby, `Graniund` for Granlund, `Sociai`, `Compiaint fegarding service` and `INV7S9776`.
  - **Missed IBANs:** 62 now get the warning on likely misses.
  - **No false alarms:** none of the 9,302 right values gets a new hint, and no rightly empty field gets a warning.
- **The training splits of CUAD, FATURA, VRDU and the filled US forms.** Text layers and real OCR, 12,390 values.
  - **13 new hints:** 10 are on wrong values. 9 of these are names whose `ö` was lost (`Engstrom` for Engström); the tenth is an invoice number, `INV5S8636856`.
  - **One false alarm:** a right name, `Aitan Zacharin` (`Aitan` is one letter from `altan`).
  - **Two values without gold:** a contract number `4998S60076`, and a VRDU vendor name (not quoted).
  - Nothing else changes.
- **What remains on the noisy development documents:**
  - **Lines the noise dropped completely** (17 values): the due date, the subject or the reference is no longer on the page. No sign of them is left.
  - **Words run together with a capital** (`Cityof`, `BuildingCommittee`).
  - **Place names the dictionary doesn't know** (`Västerholrn`), and a comma read as a full stop.

## Criterion (pre-registered)

Measured once on synthetic validation with model 1.1.18 (1.1.17's classifier, `rules-1.20.0`, the field threshold re-selected as for every extractor), against 1.1.17's [review load](review-load-1.1.17.md):

1. Documents with an error and no flag fall from 15 to **at most 7**.
2. Documents flagged although nothing is wrong rise by **at most 2** (from 46).
3. On the 448 clean documents, the flags don't change.
4. 1.1.18 passes every quality gate.

If it fails, nothing is released and the result is recorded here. No third-party test split is measured: the real evidence is the development data above.

## Result (2026-12-18): passes

Measured once on synthetic validation, model 1.1.18 against 1.1.17 ([review load of 1.1.18](review-load-1.1.18.md)):

| | 1.1.17 | 1.1.18 | Criterion |
|---|---|---|---|
| Documents with an error and no flag | 15 | **4** | at most 7: met |
| Documents flagged although nothing is wrong | 46 | **47** | at most 48: met |
| The 448 clean documents | | the same flags and reasons, document by document | unchanged: met |
| Quality gates | passed | **passed** | met |

- **11 documents with an error are now flagged,** all by `word_misread`: 6 letters, 3 contracts and 2 medical certificates. One letter also gets the warning on a likely missed subject.
- **The one more unnecessary review** is an invoice whose total reads `33 009,O0 SEK`. The value, 33,009, is right, but the decimals behind it have a letter, so the amount gets `number_cut_off`. A person looking at it would see why.
- **The 4 left:** three values with words the noise ran together (`Decisionon`, `CleaningServices`, `Services,Ekeby`) and an invoice whose due-date line the noise dropped.
- **The thresholds and the synthetic test numbers** are 1.1.17's, because the hints change no value or confidence.
- **Cost:** the word list takes about 40 MB of memory in the inference worker. It loads in under 0.1 s, on the first value it checks. Extraction takes a median of 0.16 ms per document instead of 0.13 ms (600 fresh synthetic documents, this Mac).

**Changed after the measurement, disclosed:** `digit_misread` fired on 7 validation documents, but on each of them the validation rule `number_characters` already warned about the same number: it flags a letter between two digits, case-insensitive. So a reviewer saw the same thing twice. The hint now covers only what that rule misses, a digit-like letter at the end of the number (`REF1200O`). This can't change which documents are flagged, and the review load measured again is the same: 148, 47 and 4. No document of validation has a number that ends this way, so the narrowed hint isn't confirmed there; on the training splits' real numbers it questions none of the 753 that were read right.

No third-party test split was measured. 1.1.18 is the bootstrap's production model; the project's deployment still runs 1.1.17 until it is switched ([how](../operations/runbook.md#model-operations)).
