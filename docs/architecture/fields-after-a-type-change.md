# Plan: fill in the fields when a reviewer changes a document's type

**Status: approved by the product owner on 2026-12-23, for all document types. Steps 1 and 2 are being built.**

## Why

When a reviewer changes a document's type, AURORA keeps the fields both types share, as the old type's rules read them. All others are empty, with the note "Enter value after reclassification" (`backend/app/workflows/review.py`). Changing the type back doesn't bring the first values back either.

This matters most for receipts. [Recognising them is closed](receipts.md#result-of-the-second-attempt-2026-12-23-fails-and-recognition-is-closed), so a reviewer always sets that type by hand, and the [receipt rules](../evaluation/receipt-fields.md) never run. On 96 receipts nobody had read, they got 63 totals right, and none wrong without a flag. But any document the model takes for the wrong type has the same problem, such as most [letters from Swedish authorities](../evaluation/external-letters.md).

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
- After a type change, the fields are exactly those the worker would have stored had the model chosen that type.
- Reading with all types adds at most 1 second to any of these documents.
- A field without a flag is accepted on approval, as for any other document. Receipts still always go to a person.

This doesn't measure the rules again. How well they read a document whose type is known is in the existing reports.

## Steps

1. **Store and use the readings:** migration 0017 with the table and the rights, the worker, the type change, and deletion at the decision, on request and by retention. Tests: unit; integration with the real database roles, including changing the type twice, fields already decided, an old document, and a deleted one.
2. **Check it** on the documents above, and on the 626 opened receipts from the stored page text to the reviewed fields.
3. **The public demo.** It imitates the type change in the browser. The recorder would change the type of each sample on the disposable stack and record the fields. Until then the demo shows empty fields.
4. **Documents:** [ADR 0007](../adr/0007-human-review-and-confidence-routing.md), the API description, security and governance, and the runbook.

Commits, pushes, the demo's publication and the upgrade of the deployment are asked for separately.

## What it won't do

- Recognise receipts, or any type, better than today.
- Read Swedish receipts: their rules know no Swedish words.
- Let a reviewer's type change train the model. That stays a [separate export](../03-ai-ml.md).
