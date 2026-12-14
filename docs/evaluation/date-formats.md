# Plan: read two more date formats

Status: planned on 2026-12-14, not started.

## The problem

Tried on short invented documents with the rules of model 1.1.6:

| Printed | Now | Planned |
|---|---|---|
| `2024-07-26`, `07/26/2024`, `July 26, 2024` | read | unchanged |
| `2024/07/26` | not read; **an empty due date gets no warning** | read as 26 July |
| `07-26-2024`, `26-07-2024` | not read; an empty due date gets a warning | read as 26 July |
| `07-04-2024` | not read; an empty due date gets a warning | read like `07/04/2024`: in the document's own order, otherwise as 7 April with the warning `date_order_unknown` |
| `2024.07.26` | not read, no warning | still not read, but an empty due date or end date gets the warning |
| `07/26/24` | read only in contract periods; an empty due date gets a warning | unchanged |

A required date that isn't read already sends the document to review. Only the optional dates, `due_date` and `end_date`, can stay empty unnoticed.

## How often it matters

Counted in the training splits of the third-party data (2,168 documents) and in synthetic validation (600). No test split was read.

| Format | Documents |
|---|---|
| `2024/07/26` | 0 |
| `2024.07.26` | 2 |
| `07-26-2024`, `26-07-2024` or `07-04-2024` | at most 8 |

Two of the labelled dates that the rules miss are in documents with such a format. **The benefit on this data is therefore close to zero and can't be measured.** The reason to do it is that a missing due date goes unnoticed, and that the change is small.

## Step 1: the rules

- `ml/extraction/parsers.py`: year first with slashes, and day, month and four-digit year with dashes. With the year first, the month always comes second: `2024/26/07` stays unread.
- `ml/extraction/extractor.py`: dates with dashes count as evidence of the document's date order, as those with slashes do.
- `ml/extraction/missed.py`: year first with dots counts as a date, for the warning only. It can also be a version number, so it isn't read.
- **The main risk is a number that only looks like a date**, such as part of a phone, invoice or contract number (`INV-12-05-2024`). A date must not touch another digit, or a letter and a hyphen.
- The new extractor version is `rules-1.9.0`.

**Passes if**

1. Tests cover every row of the table above, date ranges, and numbers that only look like dates.
2. On the training splits and synthetic validation, no value that was right becomes wrong or is lost, and no new wrong value is without a warning. Every changed value on the training splits is looked at.
3. The unnecessary reviews on synthetic validation don't increase ([report](review-load-1.1.6.md)).

If 2 fails for dates with dashes, only the year-first format and the warnings are kept.

## Step 2: the release

A new extractor needs a new model version (1.1.7), which passes the usual quality gates. The classifier doesn't change. The third-party test splits aren't measured for this: they hold too few such dates to say anything, and they were already used for 1.1.6.

Documents that were processed earlier keep their values until they are reprocessed.

**Recommendation:** build step 1 after the known suppliers ([step 3](unnecessary-reviews.md)), and release it together with the next change to the extraction rules. Release it on its own only if documents with these formats arrive.

## Not planned

- **Short years in more places** (`07/26/24`). Two digits at the end are too often something else. The warning already covers an empty due date.
- **A month-first setting.** AURORA reads American dates correctly when the document shows the order, and asks otherwise.
