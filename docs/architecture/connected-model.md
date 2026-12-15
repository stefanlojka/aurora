# Plan: let operators connect their own language model

**Status: on hold (decided 2026-12-14). Nothing is built.** It needs a new decision record first, because [ADR 0005](../adr/0005-classification-and-extraction-baselines.md) and [ADR 0009](../adr/0009-self-hosted-inference.md) rule out a language model and hosted services.

## Goal

An operator can connect a language model of their choice, on their own machines or hosted. It suggests values for required fields that the rules didn't find. A reviewer decides about every suggestion.

It is off by default. Without it, AURORA works exactly as it does now and sends no document anywhere.

## What it can bring, and what not

Version 1.1.7 leaves 87 required fields empty on 75 of the 600 synthetic validation documents ([report](../evaluation/review-load-1.1.7.md)). I checked whether the right value is still in the text:

| Documents | Empty fields | Value still in the text | Value damaged by the simulated OCR errors |
|---|---|---|---|
| Clean | 17 | 17 | 0 |
| With simulated OCR errors | 70 | 33 | 37 |
| Total | 87 | **50** | 37 |

- **At most 50 of the 87 can be suggested**, because a suggestion must be in the text (below).
- **All 17 on clean documents are the start date of a contract.** A rule finds them since `rules-1.10.0` ([result](../evaluation/date-formats.md#after-117-contracts-that-are-valid-from)), so at most 33 of 70 are left to suggest.
- **It saves typing, not reviews.** The document still goes to a person.
- **It doesn't find wrong values.** 31 of the 600 documents have an error and no flag, and the model isn't asked about them.
- On real documents with unknown layouts the gain may be larger. Nothing here measures that.

## How it works

1. The document is processed as today. A required field is missing, so it goes to review.
2. The inference worker puts a job on a new queue, `assist`, but only if a model is connected and the document type is allowed.
3. A new worker reads the document's text, asks the model for the missing fields, checks the answers and stores the suggestions.
4. The review screen shows each suggestion with the model's name and its place on the page. The reviewer takes it over, changes it or ignores it.

**The document never waits for the model.** The job isn't a processing stage: it can't change the document's status, fail it or hold up an approval. If the model is down, the worker tries once more and then gives up, and a job that waits longer than an hour is dropped. If the document has been approved, reprocessed or deleted in the meantime, the answer is thrown away.

### Why a separate worker

Only this worker gets the model's key, and only it contacts the model. A slow model also can't hold up the inference worker. It uses the existing worker image with another start command, like the maintenance worker, and starts only with the Compose profile `assist`.

Its accounts are as narrow as the others':

- **Database:** read the pages and the fields, write suggestions and audit events. It can't change a field or a document.
- **Storage:** read the stored OCR results, for the position of words.
- **Queue:** its own stage in the database queue, taken with the same rights as the others ([ADR 0015](../adr/0015-postgresql-job-queue.md)).

**A limit:** Docker doesn't stop the other containers from opening connections to the internet, today or after this change. They have no reason to and don't hold the key. Blocking it is a separate task.

## Connecting a model

Settings in `.env`, so only the operator can change them:

| Setting | Meaning |
|---|---|
| `AURORA_ASSIST_URL` | Address of the model. Empty means off, the default |
| `AURORA_ASSIST_MODEL` | Name of the model |
| `AURORA_ASSIST_API_KEY` | Key, if the service needs one. Only the new worker gets it |
| `AURORA_ASSIST_DOCUMENT_TYPES` | Types whose text may be sent. Default: `invoice,contract` |
| `AURORA_ASSIST_TIMEOUT_SECONDS` | Default: 60 |

- **The first version speaks the OpenAI-style chat interface.** Ollama, vLLM, llama.cpp and many hosted services offer it. A connector for Claude, with Anthropic's own library, can follow if someone needs it.
- **No new package:** Python's standard library is enough, as for the company sign-in.
- **Encryption is required** (`https`) unless the address is on the same machine or a private network. Certificates are checked and redirects are refused, because a redirect could carry the text and the key elsewhere.

## Rules for every model

### What is sent

- The text of the document, its type, and the names and kinds of the missing fields. No file name, user, group or document number, and no page image.
- **Only allowed types.** AURORA can be wrong about the type, so a document with an uncertain type is sent only if all five types are allowed. A wrong type that AURORA is sure of can still get through.
- A document longer than the limit (60,000 characters to start with) isn't sent. Cutting it silently could hide the right value.
- The audit log records **before** sending which document goes to which address and model, and for which fields. It holds no values.

### What is accepted

- Only an answer in the required structure, only for the fields that were asked for, and only up to a fixed size.
- **The value must be in the text of the page that the model names.** This blocks invented values and gives the place to highlight. It also blocks a correct guess at a damaged value.
- It must pass the same parsing and validation as a value found by the rules. The reviewer sees the original text and the normalised value, because a date like `03/04/2025` has two readings.
- Rejected answers are counted, not stored. Neither the text nor the answer is logged.

### Instructions hidden in a document

A document can contain text aimed at the model. The model gets no tools and no access to anything, and its answer is only data. The worst result is a wrong suggestion that really stands in that document, and a person still has to accept it. The prompt also marks the text as untrusted, but the design doesn't rely on that.

### What the reviewer sees

- A suggestion looks different from a value found by the rules, and it shows no confidence, because a model's own estimate isn't calibrated.
- Nothing is filled in beforehand. Taking it over is one deliberate click and is stored as a correction, together with the suggestion it came from.
- There is no "accept all".

## Data

A new table, `field_suggestions`: the field, the text as found, the normalised value, the page and position, the model's name, the version of the prompt and the time. Rows are deleted with the document, by a person's deletion and by the retention job, and when the document is reprocessed. Backups include them.

Text sent to a hosted service is outside AURORA's control: deleting a document here doesn't delete it there. The runbook will say so, and that the operator needs an agreement with the service.

## Testing a connected model

`make assist-check` sends synthetic validation documents to the connected model and reports for each field how many suggestions were right, wrong, rejected or absent, and how long they took. It says beforehand how many requests it will make, because a hosted service may charge for them. It never reads a test split.

**Proposed bar, set before any model is tried.** On the 87 empty fields:

- at least 35 right (70% of the 50 possible), **and**
- at most 10% of the suggestions shown are wrong.

A model below the bar can still be connected, but the command says clearly that it isn't recommended. Passing says nothing certain about real documents.

## Steps

Each step is built, tested and committed on its own.

| Step | What | Done when |
|---|---|---|
| 1 | Decision record 0015, and the changes to ADR 0005, ADR 0009 and the threat model (T11, and what leaves AURORA) | You have accepted it |
| 2 | The connector, the rules for answers, and `make assist-check` | Tests pass against a fake model server: wrong structure, invented value, hidden instruction, redirect, timeout, oversized answer |
| 3 | **Try one real model** | The result is recorded, also if it misses the bar |
| 4 | The worker, its accounts and queue, the table, deletion, metrics and alerts | With the model off, slow or down, documents go through as today; no other service gets the key |
| 5 | The review screen, also on a phone, and the runbook | Browser tests cover taking over, changing and ignoring a suggestion |

**Step 3 decides.** If no model we try reaches the bar, I recommend stopping there: steps 4 and 5 are most of the work. Step 3 needs your approval for a download, or an account with a hosted service, which then gets synthetic documents only. CI always uses the fake server.

## Not included

- Deciding the document type, checking values the rules found, or approving anything.
- Sending page images.
- A different model for each user or access group.
- Asking again after a reviewer changes the document type.
- Training or adapting a model.

## Decisions for you

1. **Which types may be sent by default?** I recommend invoices and contracts. Medical certificates, applications and letters need a deliberate choice by the operator.
2. **Is the bar right?** 35 of the 50 possible values, and at most one wrong suggestion in ten.
3. **Which model for step 3?** I recommend Qwen3-VL 8B on your own machine. It is a download of several gigabytes, and memory will be tight beside Docker.
