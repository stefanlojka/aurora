# Plan: semantic search

**Status: stopped after slice 1 (2026-12-18). Nothing is built into the application.** [The check](#check-2026-12-18-stopped-after-slice-1) met the usefulness criterion in both collections but not the quiet one on the contracts: 5 of the 20 unanswerable queries showed a result there, where at most 2 may. [A second attempt](#second-attempt-result-2026-12-18-stopped), with vectors that don't depend on their batch and a stricter floor, failed the same way: 4 of 20 new unanswerable queries. The two open decisions were made by the project owner on 2026-12-18 ([below](#decisions)). The decision record is [ADR 0010](../adr/0010-semantic-search.md).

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

### Amendment (2026-12-18, before any download or query)

Written while preparing slice 1, after the plan was committed and before any model was downloaded or any query run.

- **The synthetic documents are all in English.** Their names and places are Swedish, but the text isn't. So the 15 Swedish queries test a Swedish search over English documents, not Swedish documents.
- **The queries** are in [`ml/search/queries.json`](../../ml/search/queries.json) (SHA-256 `ff2fb9c7948be6ef56039327b09f8927e9a45f700faa868a0ad8363024d370a2`). They are short, as typed into a search box, and avoid the words of the clause's or the field's name.
  - *CUAD:* 40 queries on 31 of its 41 clause kinds. Left out: the document's name, parties and dates, which aren't about meaning; the four kinds that at least half the contracts have (governing law, anti-assignment, cap on liability, license grant), for which almost any result would count as right; and the exceptions to non-compete clauses, which can't be asked for without naming them. The nine kinds with most contracts among the rest have two queries each.
  - *Synthetic:* per language, one query for each of the five document types and ten for a field value: the service applied for, or a letter's subject.
  - *Unanswerable:* 10 in English, 10 in Swedish, about cooking, gardening, hobbies and travel.
- **How CUAD's training contracts are divided:** sorted by `doc_id` as `ml/datasets/cuad.py` returns them, shuffled with `random.Random(42)`; the first 204 are for development, the other 204 for the check.
- **What a result is:** a document. Its passages are ranked by their best similarity to the query, and a document counts once, at its best passage.

### How development chooses (amendment, 2026-12-18, before the first run)

The models were downloaded and checked against their pinned SHA-256 before this was written; no query had run. MiniLM reads at most 128 tokens, about 80 words, so 200-word passages would be cut short for it.

- *Settings tried,* each with the full-size and the 8-bit file: e5 with passages of 200 words (overlap 40) and of 80 words (overlap 16); MiniLM with 80 words (overlap 16). Six in all.
- *The floor of a setting:* the lowest similarity at which at most 1 of the 20 unanswerable queries has a result, in each of the two development collections. Where the two collections give different values, the higher one.
- *Its score:* of the 70 answerable queries, those with a relevant document among the first 10 semantic results at or above the floor.
- *The choice:* the full-size setting with the highest score; at a tie, the one that computes a page faster. Then its 8-bit file, if that scores at most 2 queries lower.
- Today's search is measured on the development collections too, for information. It decides nothing there.

### Development result and the check's setup (2026-12-18, before the check)

Six settings on CUAD's 204 development contracts and the 600 synthetic validation documents. A score counts answerable queries with a relevant document among the first 10 semantic results at or above the setting's floor (CUAD 40, synthetic 30). "Together" is what the user would see: today's results first, then the semantic ones it didn't find, cut at 10. Unanswerable: queries of the 20 with a result, per collection.

| Setting | File | Score | CUAD | Synthetic | Floor | Unanswerable with a result | Together, CUAD / synthetic | Compute (synthetic) |
|---|---|---|---|---|---|---|---|---|
| e5, 200 words | full | 50 | 37 | 13 | 0.8348 | 1 / 0 | 36 / 13 | 24.8 ms/page |
| e5, 200 words | 8-bit | 45 | 35 | 10 | 0.8415 | 1 / 0 | 34 / 10 | 7.1 ms/page |
| e5, 80 words | full | 52 | 38 | 14 | 0.8330 | 1 / 0 | 37 / 14 | 18.1 ms/page |
| **e5, 80 words** | **8-bit** | **52** | **39** | **13** | **0.8349** | **1 / 0** | **38 / 13** | **9.3 ms/page** |
| MiniLM, 80 words | full | 44 | 35 | 9 | 0.4989 | 1 / 0 | 36 / 9 | 15.5 ms/page |
| MiniLM, 80 words | 8-bit | 37 | 32 | 5 | 0.5282 | 1 / 0 | 33 / 5 | 7.4 ms/page |

Today's search alone: 19 of 40 on CUAD and 0 of 30 on the synthetic documents; none of the unanswerable queries finds anything. A query must have all its words on a page, and the synthetic queries are paraphrases or Swedish while the documents are English, so it finds none of them. That favours semantic search on the synthetic collection by how the queries are written; CUAD is the harder test.

**Chosen by the rule:** e5 at 80 words is the best full-size setting (52), and its 8-bit file scores the same, so the check uses **e5, 80 words (overlap 16), the 8-bit file, floor 0.83486694** (shown as 0.8349 in the table).

**How today's search is run** (`scripts/search_baseline.py`): the application's own `search()` as a reader of a group holding only that collection, in a separate database (`aurora_semantic_eval_test`) migrated to head. Pages and file names are stored; the extracted fields aren't, so a query can't match a field value. The file names are the documents' ids, which no query contains.

**Criterion 4 in slice 1:** it asks for the search with the stack running, which needs pgvector, and that only arrives in slice 2. Slice 1 records a stand-in: the synthetic check documents' passage vectors repeated up to 20,000 documents and searched exactly in memory (query vector, every passage, best per document). The real search is measured against criterion 4 in slice 3. Criteria 1 and 2 decide slice 1, as written above.

### Check (2026-12-18): stopped after slice 1

Run once, with the chosen setting (e5, 80 words, the 8-bit file, floor 0.83486694), on CUAD's 204 check contracts and the 800 synthetic test documents, after today's search had been run on them. A first start with the floor rounded to 0.8349 was stopped while it was still computing the contracts' vectors: it had scored nothing and written nothing, and it was started again with the exact value.

| | CUAD (40 answerable) | Synthetic (30 answerable) |
|---|---|---|
| Today's search alone | 23 | 0 |
| Semantic search alone | 37 | 13 (English 8 of 15, Swedish 5 of 15) |
| Both together, as shown | 38 | 13 |
| Points gained (criterion 1: at least 25) | 37.5, **met** | 43.3, **met** |
| Unanswerable queries with no result (criterion 2: at least 18 of 20) | 15, **not met** | 20, met |

- **Criterion 1 is met** in both collections; on the synthetic one partly by how the queries are written (above).
- **Criterion 2 is not met** on the contracts. The five unanswerable queries above the floor were English how-to questions (green tea, a snowman, chess, a bicycle tyre, tulip bulbs), between 0.8353 and 0.8477. The best unrelated matches and the relevant ones lie close together with this model (development's floor was 0.8349), so a floor set on one half of the contracts doesn't hold on the other.
- **Criterion 3** was not tested: it belongs to the API (slice 3). **Criterion 4's stand-in:** an exact in-memory search over 20,000 documents (22,500 passages) took 7.4 ms median and 8.5 ms at most, query vector included; a vector is 1,536 bytes as 32-bit floats, 1.12 passages per synthetic document. Computing the vectors took 7.2 ms per synthetic page and 1.4 s per contract (about 130 passages each).

### Second attempt (amendment, 2026-12-18, after the first check and before anything of the second ran)

**Why.** The project owner suspected the test itself. Measured afterwards on development data only: the 8-bit files' vectors depend on the other passages in their batch (the file scales its numbers per batch). The same 1,500 contract passages, computed in two different batch mixes, moved their similarity to a query by 0.0019 at the median, 0.0073 at the 99th percentile and 0.0134 at most; the full-size file's didn't move. The five unanswerable queries above the check's floor were above it by 0.0004, 0.0006, 0.0031, 0.0038 and 0.0128, so the verdict depended on how passages happened to be batched. The floor also had no margin: it sat just above the second-highest of 20 scores. The first check's result above stays as it was.

**What changes; everything else is as written above:**

1. **Vectors that don't depend on their batch:** the 8-bit files compute one passage at a time; the full-size files keep batches of 32, which don't change their results. A test checks both.
2. **The floor:** just above the **highest** of the first 20 unanswerable queries' best scores, in each development collection (so none of them has a result there); where the two differ, the higher. Not the second-highest any more.
3. **Development again:** all six settings, with the same score and the same choice rule.
4. **The check:**
   - On the same collections as the first check (CUAD's 204 check contracts, the 800 synthetic test documents). **This reuses them:** their aggregate results and the five unanswerable queries that showed a result there are known.
   - Criterion 1 as before. **Criterion 2 is judged on 20 new unanswerable queries**, in `ml/search/queries-fresh.json` (SHA-256 `b04e5bacea9680b09897cef49f325f987d2838c6e06f16d1809d1e9836610ff3`). They were written before any part of the second attempt ran, in the first 20's style (everyday subjects, 10 English, 10 Swedish), without steering around the subjects that failed. At least 18 of the 20 must show no semantic result in each collection. The first 20 are reported too, but decide nothing at the check.
   - Today's search is run again on the check collections for the new queries.
5. **Files:** the second attempt's vectors and results go to `data/search-eval/attempt-2/`; the first attempt's stay where they are. The script reproduces either attempt (`--attempt 1|2`).

A third attempt on these collections would not be credible: if this one fails, semantic search stays stopped until there is new check data.

### Second attempt: result (2026-12-18), stopped

**Development**, with the 8-bit files one passage at a time and the floor above the highest of the first 20 unanswerable queries (none of them has a result in development, in any setting):

| Setting | File | Score | CUAD | Synthetic | Floor | Together, CUAD / synthetic | Compute (synthetic) |
|---|---|---|---|---|---|---|---|
| e5, 200 words | full | 47 | 35 | 12 | 0.8383 | 34 / 12 | 22.3 ms/page |
| e5, 200 words | 8-bit | 43 | 34 | 9 | 0.8441 | 33 / 9 | 10.4 ms/page |
| e5, 80 words | full | 49 | 37 | 12 | 0.8386 | 36 / 12 | 23.8 ms/page |
| **e5, 80 words** | **8-bit** | **51** | **39** | **12** | **0.8386** | **38 / 12** | **11.5 ms/page** |
| MiniLM, 80 words | full | 19 | 18 | 1 | 0.6119 | 24 / 1 | 19.9 ms/page |
| MiniLM, 80 words | 8-bit | 17 | 16 | 1 | 0.6316 | 24 / 1 | 13.1 ms/page |

Chosen by the rule: e5, 80 words, the 8-bit file, floor 0.83858532. A warning sign that decided nothing: on the development contracts, 3 of the 20 new unanswerable queries already had a result with it.

**Check**, run once with that setting:

| | CUAD (40 answerable) | Synthetic (30 answerable) |
|---|---|---|
| Today's search alone | 23 | 0 |
| Semantic search alone | 37 | 11 (English 7 of 15, Swedish 4 of 15) |
| Both together, as shown | 39 | 11 |
| Points gained (criterion 1: at least 25) | 40.0, **met** | 36.7, **met** |
| New unanswerable queries with no semantic result (criterion 2: at least 18 of 20) | 16, **not met** | 20, met |
| The first 20 unanswerable queries, for information | 17 of 20 | 20 of 20 |

- **Criterion 2 is not met** on the contracts again. The four new queries above the floor were "how long to boil an egg for a soft yolk" (0.8668), "tips for running a first marathon" (0.8551), "how to tell edible mushrooms from poisonous ones" (0.8485) and "why do cats purr" (0.8388). The vectors no longer depend on their batch, and three of the four are 0.01 to 0.03 above the floor, more than the batch effect ever was. So this is the model, not the measurement: with e5-small, an everyday question and a long contract's closest passage score as similar as a real match does, and a fixed floor can't separate them.
- **Criterion 4's stand-in:** 8.8 ms median and 11.7 ms at most over 20,000 documents. Computing the vectors one passage at a time took 13.1 ms per synthetic page and 2.3 s per contract.

**Stopped, as committed above:** semantic search stays stopped until there is new check data. A next attempt would also need a different way to decide what is too weak to show, for example a score relative to the query's own results, or a model that separates unrelated text more clearly; MiniLM did, but found far less.

By the plan, nothing is merged into the application. The measurement code stays in the repository (`ml/search/`, `scripts/evaluate_semantic_search.py`, `scripts/search_baseline.py`), with the model outside it. The check halves have now been used: a next attempt (for example a floor relative to each query's own scores, or another model) needs new check data or must say that it reuses these.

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
