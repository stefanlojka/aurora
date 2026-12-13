# Splitting the `workflows` module

- **Status:** accepted (2026-12-13). All three steps are done (2026-12-13). The problem below describes the code before them.
- **Goal:** each file does one job, and CI stops the parts from growing back together. Nothing a user, an integration client or an operator sees changes.

## The problem

`backend/app/workflows` has 2,332 lines, 661 of them in `pipeline.py`. That one file does five jobs:

| Job | Functions | Called by |
|---|---|---|
| Accept a document, start a run | `submit_document`, `start_run`, `reprocess` | API |
| The stage protocol: claim, lease, fence, fail, retry | `begin_stage`, `renew_lease`, `fail_stage`, `safe_dispatch` | workers |
| Store results and route them | `complete_ocr`, `complete_inference` | OCR and inference workers |
| Recover stuck runs | `reconcile` | maintenance worker, CLI |
| Delete a document | `delete_document` | API, retention |

The import rules in CI only cover `workflows` as a whole. Inside it, anything may import anything. One import is already hidden in a function body, "because review depends on this module". It doesn't: `review.py` never imports `pipeline.py`, so there is no cycle to avoid.

## The target

```text
backend/app/workflows/
├── models.py, schemas.py                tables, document types (unchanged)
├── contracts.py, states.py, validation.py   worker contract, state machine, rules (unchanged)
├── review.py                            human decisions and approval (unchanged)
├── queries.py                           read side (unchanged)
├── retention.py                         purge, plus delete_document
└── processing/
    ├── __init__.py                      the public functions, re-exported
    ├── submission.py                    submit_document, start_run, reprocess
    ├── stages.py                        StageTicket, begin_stage, renew_lease, fail_stage, safe_dispatch
    ├── results.py                       complete_ocr, complete_inference
    ├── recovery.py                      reconcile
    └── routing.py                       moved from workflows/
```

Callers write `processing.begin_stage(...)` instead of `pipeline.begin_stage(...)`. `pipeline.py` goes away, with no compatibility file left behind: every caller is in this repository.

Dependencies point one way, from top to bottom:

```mermaid
flowchart TB
    p[processing] --> r[review]
    p & r --> b[contracts, states, validation]
    ret[retention] --> m
    q[queries] --> m
    b --> m[schemas, models]
```

`processing` uses `review` for one thing: automatic approval, when it is switched on, goes through the same approval code as a human's.

### New import rules

Three import-linter contracts join the existing four:

1. **Inside `workflows`, dependencies point one way.** `processing | retention | queries`, then `review`, then `contracts | states | validation`, then `schemas | models`. The list is exhaustive: a new file fails CI until someone decides where it belongs.
2. **Retention and the read side don't import `review`.** The layers alone would allow it.
3. **Inside `processing`,** `submission`, `results` and `recovery` don't import each other. They build on `stages` and `routing`.

### What stays as it is, and why

- **`workflows` stays one module** in the architecture. All parts share the same tables and the same transactions, so separate top-level modules would need exceptions to the import rules from the first day.
- **`review.py`** (400 lines) and **`queries.py`** (414 lines) are long, but each does one job.
- **The database, the API, the task names and `.env`** don't change. There is no migration, and messages already in the queue stay valid.

## Steps

Every commit leaves the tests passing.

1. **Close the test gaps first** (done 2026-12-13; `pipeline.py` is now covered to 99%, and no bug was found). The tests covered 94% of `pipeline.py`. These paths, all about recovery, never ran in a test:
   - claiming a stage whose last allowed attempt already expired;
   - a late inference result, and a late failure report, from a worker that lost its lease (only the OCR result is tested);
   - recovery of a run waiting for inference;
   - a message for a deleted document, for an unknown run, or for OCR that is already done.

   One untested branch couldn't be reached at all: `start_run` superseded an unfinished run, but a document can only be reprocessed once its run has finished (otherwise the API answers 409). The branch is removed, and the test once called `test_reprocess_supersedes_inflight_run` now has a name that says what it checks.

   One more test fixes the order of the audit events that `complete_inference` writes, for step 3. If a new test finds a bug, the fix is its own commit.
2. **Move the code** (done 2026-12-13; every pass criterion for it was met). Only moves, import changes and dropping the underscore from the three helpers that other files now use. This step also includes:
   - the three import rules;
   - `app.workflows.processing` in the package list of `pyproject.toml`, and a test that every package is listed. The list is kept by hand, and the images install from it, so a forgotten package would break them while local tests pass;
   - the documents that name the old file: [ADR 0001](../adr/0001-modular-monolith-and-workers.md) (with a dated note on the split), [02](../02-architecture.md), the [diagrams](diagrams.md) and the [to-do list](../todo.md).
3. **Break up `complete_inference`** (done 2026-12-13). It was 132 lines long: it decided the routing, stored three kinds of rows, wrote three audit events and could approve. It is now a short function that calls one helper for each part, in the same order and the same transaction.

## Pass criteria

- After step 2, a script compares every moved function with the original. The only differences allowed are the renamed helpers, the import inside `complete_inference` and the call inside `purge_expired`.
- No existing test changes in step 2, apart from its imports and the module name it calls.
- All seven import contracts hold, and each new one is seen to fail on a deliberate violation.
- The four Python images (API, `ops`, OCR worker, inference worker) build, and their import checks pass.
- A temporary copy of the stack processes the sample documents, and the browser tests pass.

If step 3 makes the code harder to follow, it is dropped. Steps 1 and 2 stand without it.

### Result of step 2

Checked on 2026-12-13:

- The comparison covered 26 functions, classes and constants. Only `complete_inference` (its import) and `purge_expired` (its call) differ, as allowed. The renamed helpers are `fenced_stage`, `finish_stage` and `fail_run`.
- The full test suite passes (695 passed, 1 skipped), and existing tests changed only in imports and module names.
- Each new import rule reported a deliberate violation, and so did a file without a place, in `workflows` and in `processing`.
- The four images build and import what they run. On a temporary copy of the stack, the 9 sample documents reached review and the 7 browser tests passed. A document whose queued message was deleted was recovered by the maintenance worker, and deletion and the retention purge worked.

### Result of step 3

`complete_inference` has 40 lines and reads as the list of what happens: check the lease, validate, route, store, record, approve if allowed. Storing the prediction, the fields and the validation results, and writing the metrics and audit events, are four private functions in the same file.

To check that nothing changed, every table row, audit event and metric that a run produces was recorded with the old and the new code: the 9 sample documents, with automatic approval off and on (with it on, 5 were approved). Apart from IDs, timestamps and durations, which were left out, the 7,823 values are identical except for one checksum of the test model package, which is new in every test run.

## Risks

| Risk | Answer |
|---|---|
| A move changes behaviour unnoticed | The comparison script, and the tests from step 1 |
| The package is missing from an image | The new package test, and the import checks in CI |
| The OCR worker now loads `review` at start | It only uses modules the worker already loads; CI's import check covers the image |
| Log entries get a new logger name | No alert or dashboard in the repository uses the old one |
| Other work on `pipeline.py` at the same time | Do steps 2 and 3 back to back, with nothing else open |

## Already checked

A throwaway prototype of step 2 was built from commit `08c9b78` on 2026-12-13, outside the repository:

- All 262 unit and integration tests passed on it, with only imports and module names changed.
- All seven contracts held. Deliberate violations of the first two, and a file missing from the first one's list, were each reported.
- Of the 21 moved or neighbouring functions and classes, only `complete_inference` and `purge_expired` differed, as expected. The prototype kept the underscores.
- The largest file in `processing` was 244 lines, with imports not yet tidied.

Not checked: the images, the running stack and the machine learning tests.
