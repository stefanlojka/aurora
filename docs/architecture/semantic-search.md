# Plan: semantic search

**Status: proposed (2026-12-18). Nothing is built.** The two open decisions were made by the project owner on 2026-12-18 ([below](#decisions)). The decision record is [ADR 0010](../adr/0010-semantic-search.md).

## Goal

Someone who describes what they are looking for finds it, even when the document says it in other words. Examples:

- "a doctor's note that someone can't work" finds the medical certificates;
- "can either party end the agreement without a reason" finds the contracts with a termination-for-convenience clause;
- "räkning från leverantören" finds invoices.

Every result names its document and page and shows the passage it found. Nothing is generated: AURORA shows what the documents say.

## What it isn't

- **No RAG assistant.** Answering questions in sentences needs a language model, and those are on hold (decided 2026-12-14). The spec calls RAG optional. If language models come back, this search is the retrieval part they would use.
- **No change to today's search.** The [full-text search](search.md) keeps finding words, names and numbers exactly as it does. Semantic results are added after its results, never in place of them.

## How it works

1. **Passages.** Each page of a document's current run is cut into passages of at most about 200 words, with an overlap of 40, so each passage knows its page.
2. **Embeddings.** A small, self-hosted multilingual model turns each passage into a vector. It runs on the CPU with ONNX Runtime, without PyTorch, and with no network access, as [ADR 0009](../adr/0009-self-hosted-inference.md) requires.
3. **When.** After inference, a job on a new queue, `embed`, computes the passages of the run. It isn't a processing stage: it can't change the document's status, fail it or hold up a review. If it fails, it is retried and later dropped, and the document is still found by its words.
4. **Storage.** The vectors go into PostgreSQL, in a table `page_passages` with the `pgvector` extension. Each row has the run, page, passage, the model's name and revision, and its vector. Deleting a document or a run deletes its rows (foreign keys with cascade), so retention and deletion cover them.
5. **Searching.**
   - The API turns the typed text into a vector with the same model (decision 1).
   - One SQL query finds the closest passages of current runs, **with the access filter inside the same query**, as today's search does. A user never receives, and the API never loads, a passage of a document they may not see.
   - Search is exact, without an approximate index, so the access filter can't make results go missing. An index is added only when a measurement shows the exact search is too slow.
   - Results below a similarity floor are left out. If nothing reaches it, the answer is "nothing similar found", not the closest unrelated passages.
6. **Results.** Today's results first, unchanged. Then, under "Similar in meaning", the documents that today's search didn't find, with their page and passage, best first.
7. **A new model** means new vectors. A backfill command computes them for all current runs, and the search uses only vectors of the model that is configured. Every row records which model made it.

## Choosing the model (in development)

The model must read English and Swedish, allow commercial use, and run on the CPU. Two candidates, both measured the same way before one is chosen:

| Model | Licence | Languages | Notes |
|---|---|---|---|
| `intfloat/multilingual-e5-small` | MIT | about 100, Swedish included | Needs `query:` and `passage:` before the text |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Apache 2.0 | 50, Swedish included | Has ONNX files, also 8-bit for ARM. Weights 471 MB in full precision |

Each is pinned by revision and by the SHA-256 of its files, and ships in a model package like the classifier ([ADR 0006](../adr/0006-model-registry-and-reproducible-evaluation.md)), never fetched at runtime. `BAAI/bge-m3` (MIT) was looked at and not chosen: 2.3 GB of weights is too much for a CPU worker. `BAAI/bge-small-en-v1.5`, pinned for [ADR 0012](../adr/0012-embedding-novelty-guard.md), reads only English.

## Measurement (pre-registered 2026-12-18)

Written before any model is downloaded or any query is run.

**Two collections:**

- **Real contracts:** CUAD's 408 training contracts. Its test split isn't used ([ADR 0011](../adr/0011-external-data-sources.md)). They are divided now, by a fixed draw (seed 42), into 204 for development and 204 for the check. The check half isn't searched until the model, the passage size and the floor are fixed.
  - CUAD marks which of 41 kinds of clause each contract has (termination for convenience, governing law, non-compete, and so on). A contract is relevant to a query about a clause when CUAD marks that clause in it.
  - These contracts name real people. Their texts and vectors stay in the git-ignored `data/`, and only counts are committed.
- **AURORA's own documents:** the 600 synthetic validation documents for development and the 800 test documents once for the check, in English and Swedish. A document is relevant when its type, and for some queries a field, matches the query (for example invoices from one named supplier).

**Queries.** Written before anything runs, and kept in the repository with their relevance rule:

- 40 queries about CUAD clauses, worded as a person would ask, without the clause's own name or the words CUAD's annotators marked;
- 30 queries about the synthetic documents, 15 in English and 15 in Swedish, also without the words the documents use;
- 20 queries that nothing in either collection answers (for example "a recipe for pancakes"), to set and check the floor.

Writing the queries is the weak point: I write them, and I know the documents. They are written from CUAD's clause definitions and the document types' descriptions, before I search anything, and they stay unchanged after the first run.

**Measured, on the check halves, once:**

- the share of answerable queries with a relevant document in the first 10 results, for today's search alone, semantic search alone, and both together as shown to the user;
- the share of the 20 unanswerable queries with no semantic result above the floor;
- time to compute the vectors of one page, time for a search over 20,000 synthetic documents, and the size of the vectors on disk.

**Criterion:**

1. **Useful:** with both together, at least 25 percentage points more answerable queries have a relevant document in the first 10 results than with today's search alone, in each collection.
2. **Quiet when it should be:** at least 18 of the 20 unanswerable queries show no semantic result.
3. **Nothing lost:** today's results and their order don't change (by design; a test checks it).
4. **Fast enough:** a search over 20,000 synthetic documents takes at most 500 ms on this Mac, with the stack running.

If 1 or 2 fails, nothing is merged into the application, and the result is recorded here.

## Delivery, in slices

1. **The measurement, outside the application:** a script in `scripts/` that cuts passages, computes the vectors and scores the queries. It needs the model and ONNX Runtime in a separate, git-ignored environment. It stops here if the criterion isn't met.
2. **Storage and the worker:** `pgvector`, built into AURORA's PostgreSQL image from a pinned release; the `page_passages` table with its migration and database rights; the `embed` queue and worker; the backfill command. The OCR and inference workers don't change.
3. **The API:** semantic results in `POST /documents/search`, with tests that a user of another group sees none of another group's passages, and that today's results stay as they are.
4. **The web app:** the "Similar in meaning" section, with the page link and the passage; a Playwright test.
5. **Documentation:** ADR 0010 accepted, the architecture and AI/ML documents, the runbook (backfill, a model change), the product requirements' status table.

## Risks

| Risk | Handling |
|---|---|
| A search shows a passage from another group's document | The access filter is inside the SQL query, as in today's search. Each slice that touches search has a test with a user of another group |
| Vectors give away what a page says | They are treated like the page's text: the same access groups, the same deletion and retention, in the same backups. They are never logged. The typed text stays out of logs, as today |
| Plausible but wrong results | They come after the exact ones, under their own heading, and the floor leaves out weak ones. The criterion measures it |
| The synthetic documents are templates, so they make semantic search look easy | CUAD's real contracts are the second collection, and the criterion must hold in both |
| Computing vectors is slow on the CPU | It runs in its own worker and never holds up a document. Measured in slice 1 |
| Larger images and memory | ONNX Runtime instead of PyTorch. Sizes are measured in slice 1 and recorded in the ADR |
| `pgvector` adds C code to the database image | A pinned release, built from source in the image, scanned by Trivy like the rest |

## Decisions

Both made by the project owner on 2026-12-18, as recommended.


1. **Where the typed text becomes a vector.**
   - *Decided: in the API process.* One short text takes a few milliseconds with ONNX Runtime, and the answer is needed while the user waits. The cost is ONNX Runtime and the model in the API image, and the model in the API's memory. [ADR 0009](../adr/0009-self-hosted-inference.md) keeps models out of the API so that the API doesn't carry ML; ADR 0010 would make this one exception, for the search model only.
   - *Alternative: a small embedding service* on the internal network, which the API calls. It keeps the API free of ML, but it is one more service to run, secure and monitor.
   - The job queue isn't suitable: it is built for work that may take seconds, and the user would wait for a worker to pick the job up.
2. **The model's size.** The 8-bit ONNX files are about a quarter of the full size and usually a little less accurate. *Decided:* measure both in slice 1 and take the 8-bit file if it meets the criterion.

## What it needs to download (each with your approval first)

- the two candidate models, a few hundred MB each;
- `onnxruntime` and `tokenizers` for Python, into a separate environment for slice 1;
- `pgvector`'s source at a pinned release, in slice 2.
