# Plan: fill in the fields when a reviewer changes a document's type

**Status: approved by the product owner on 2026-12-23, for all document types. Steps 1 and 2 are done ([result](#result-of-steps-1-and-2-2026-12-23)), and so are step 3 (the demo's code and recording; publishing it is asked for separately) and step 4.**

## Why

Before this change, when a reviewer changed a document's type, AURORA kept the fields both types share, as the old type's rules read them. All others were empty, with the note "Enter value after reclassification" (`backend/app/workflows/review.py`). Changing the type back didn't bring the first values back either.

This matters most for receipts. [Recognising them is closed](receipts.md#result-of-the-second-attempt-2026-12-23-fails-and-recognition-is-closed), so a reviewer always sets that type by hand, and the [receipt rules](../evaluation/receipt-fields.md) never ran. On 96 receipts nobody had read, they got 63 totals right, and none wrong without a flag. But any document the model takes for the wrong type has the same problem, such as most [letters from Swedish authorities](../evaluation/external-letters.md).

## How it would work

1. **While processing a document,** the inference worker reads it with the rules of the type the model chose, as today. Then it reads it with the rules of every type, and stores those readings in a table of their own: value, place on the page, confidence, flags and failed checks for each field.
2. **When a reviewer changes the type,** the API replaces the fields with the stored reading for that type, in the same request. The reviewer sees the values, their places and their flags at once.
3. **What a person has decided stays.** A field that was already confirmed, corrected or rejected keeps that decision if the new type has the field too, as today.
4. **When the document is approved or rejected,** its stored readings are deleted. Deleting a document deletes them too.

Nothing else changes: the model, its type and confidence, the fields of the type it chose, and the rule that a person checks every document sent to review.

**If there is no stored reading,** the type change works as today, with empty fields. That is so for documents processed before the upgrade (processing them again helps), and if reading with another type's rules fails. Such a failure is logged and never stops the document.

## What it costs

Measured on 2026-12-23 on 2,230 development documents, on the developer's Mac, without the second OCR reading:

| Documents | One type (invoice), median | All six types, median | All six, longest |
|---|---|---|---|
| Synthetic, 600 | 0.3 ms | 1.7 ms | 92 ms |
| Receipts (SROIE), 530 | 1.5 ms | 4.6 ms | 104 ms |
| Invoices (FATURA), 800 | 0.9 ms | 3.3 ms | 72 ms |
| Contracts and invoices (VRDU), 300 | 24 ms | 44 ms | 548 ms |

The readings take about 6 kB per document, until it is approved or rejected.

## Other ways considered

- **Send the document back to the worker when the type changes.** Needs a new status change, a way to reuse the OCR result and a waiting state on the review page, and the reviewer waits. It would store nothing in advance.
- **Run the rules in the API.** The API doesn't contain the ML code, by [decision](../adr/0001-modular-monolith-and-workers.md).
- **Only for receipts.** The code would be the same, with an extra condition, and other wrong types would stay as they are.

## Security and privacy

- **More text from the document is stored:** what the other types' rules find, for example a person's name read as a patient. It comes from the page text, which is stored already, and is deleted at the decision or with the document.
- **No new access.** The API returns a reading only after someone who may review the document has chosen that type. Unused readings aren't in any response, the search, the logs or the audit trail.
- **Database rights** (`backend/app/core/db_roles.py`): the inference worker may add and delete readings, the API and the maintenance worker may read and delete them, and the OCR worker gets nothing. The API still can't change what was read: it deletes and adds field rows, as it may today.
- **Known suppliers:** the worker decides the flags for every type, because only it may ask about earlier approvals.

## What must hold

- The fields, flags and routing of the type the model chose are exactly those of today, on the synthetic, FATURA, VRDU and receipt documents above.
- After a type change, the fields are exactly those the worker would have stored had the model chosen that type. (Since 2026-12-24 with one exception: a receipt's shop can come from [an earlier approved receipt](receipt-shop-names.md).)
- Reading with all types adds at most 1 second to any of these documents.
- A field without a flag is accepted on approval, as for any other document. Receipts still always go to a person.

This doesn't measure the rules again. How well they read a document whose type is known is in the existing reports.

## Steps

1. **Store and use the readings:** migration 0017 with the table and the rights, the worker, the type change, and deletion at the decision, on request and by retention. Tests: unit; integration with the real database roles, including changing the type twice, fields already decided, an old document, and a deleted one.
2. **Check it** on the documents above, and on the 626 opened receipts from the stored page text to the reviewed fields.
3. **The public demo.** It imitates the type change in the browser. The recorder changes the type of each sample on the disposable stack and records the fields. **Done (2026-12-23):** ten samples as each of the five other types (eleven since 2026-12-24) ([ADR 0016](../adr/0016-public-demo-as-a-recording.md)). One of them is a receipt, written by hand before AURORA read it and not adjusted afterwards. The model takes it for an invoice with 82% confidence, so it goes to review. As a receipt, its date and total are right, the total with a warning because the OCR read a minus sign; the shop's name is wrong, with a warning; and the currency is missing. (Since `rules-1.26.0`, 2026-12-24, the shop is found, with one wrong letter and a warning. The recording in the repository shows it.) One document is an example, not a measurement. Published on Hugging Face the same day; the demo's six screen tests also pass against the public page.
4. **Documents:** [ADR 0007](../adr/0007-human-review-and-confidence-routing.md), the API description, security and governance, and the runbook.

Commits, pushes, the demo's publication and the upgrade of the deployment are asked for separately.

## Result of steps 1 and 2 (2026-12-23)

**Everything that must hold does.** All documents are development documents; nothing here measures the rules again.

| Check | Result |
|---|---|
| The worker's result for the type the model chose is the same as with the code before | 2,326 of 2,326 documents (600 synthetic, 626 receipts, 800 FATURA, 300 VRDU) |
| Every other type's reading is there | 2,326 of 2,326 |
| Time added, longest | 0.24 s (limit: 1 s); medians 1.5 to 18 ms |
| After a type change, the fields, failed checks and flags are those stored when the model chooses that type | 2,126 of 2,126 changes: 626 receipts to `receipt`, and 100 synthetic, 100 FATURA and 100 VRDU documents to all five other types |
| Changed back to the first type, everything is as at first | 926 of 926 documents |
| A document changed to `receipt` says that a person always checks it | 926 of 926 |
| No readings are left after the decision | 926 of 926 |

The type changes ran through the database, with the API's own role, on PostgreSQL. The documents came as page text, so without boxes, second OCR readings and pictures of the page; the integration tests cover places on the page with the sample files. The times don't include those parts of the OCR result either, nor storing the readings.

Decided while building:

- **The reading of the type the model chose is stored too,** so that changing the type back works.
- **The reasons shown for the document** are those of the new type. The note that the model was unsure stays: it is about the model's choice.
- **Processing a document again** deletes the readings of the earlier run at once.
- **The time limit of the stage** ends the extra readings and not the document. The types not read by then have no reading.

## What it won't do

- Recognise receipts, or any type, better than today.
- Read Swedish receipts: their rules knew no Swedish words then ([they do since `rules-1.27.0`](swedish-receipts.md)).
- Let a reviewer's type change train the model. That stays a [separate export](../03-ai-ml.md).
