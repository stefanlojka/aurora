# ADR 0010: Semantic search with a self-hosted embedding model, inside the access check

- **Status:** proposed (2026-12-18); stopped after slice 1 the same day, nothing is built into the application. Its two open decisions were made by the project owner the same day. The measurement met the usefulness criterion but not the quiet one on the contracts ([result](../architecture/semantic-search.md#check-2026-12-18-stopped-after-slice-1)); a disclosed second attempt failed the same way ([result](../architecture/semantic-search.md#second-attempt-result-2026-12-18-stopped)).
- **Related:** [plan and pre-registered measurement](../architecture/semantic-search.md), [full-text search](../architecture/search.md), [ADR 0003](0003-postgresql-and-object-storage.md), [ADR 0008](0008-authentication-and-document-authorization.md), [ADR 0009](0009-self-hosted-inference.md), [ADR 0011](0011-external-data-sources.md)

## Context

The specification lists semantic search as a stretch goal ([AI and ML, §4](../03-ai-ml.md)): embeddings of document passages, a vector index, permissions enforced before results are returned, and citations of document and page. RAG question answering is optional there.

AURORA's search is PostgreSQL full-text search over the recognised text, field values and file names, with word forms and without accents ([plan](../architecture/search.md)). The access filter is part of the same SQL query, so a result the user may not see is never loaded. It finds words, not meanings: "a doctor's note that someone can't work" finds nothing unless a page uses those words.

Language models are on hold (decided 2026-12-14), and ADR 0009 keeps inference self-hosted, with no network access.

## Decision (proposed)

1. **Semantic search only, no RAG.** Results are passages of the documents with their document and page. Nothing is generated, so nothing can be invented.
2. **A small multilingual embedding model on the CPU, with ONNX Runtime** instead of PyTorch. It is pinned by revision and SHA-256 and ships in a model package; it is never fetched at runtime. The model is chosen in development between `intfloat/multilingual-e5-small` (MIT) and `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (Apache 2.0), both of which read Swedish.
3. **Vectors in PostgreSQL with `pgvector`**, in a table of passages per page of a run, deleted with the run or the document. No separate vector database.
4. **The access filter is inside the vector query**, as in the full-text search. The search is exact (no approximate index) until a measurement shows it is too slow, so that the filter can't make results go missing.
5. **Today's results first, unchanged.** Semantic results come after them, under their own heading, only above a similarity floor. If nothing reaches the floor, the answer is that nothing similar was found.
6. **Passages are computed by a separate worker** on a new queue, `embed`, after inference. It isn't a processing stage and can't change a document's status.
7. **The API turns the typed text into a vector**, in its own process ([decision 1](../architecture/semantic-search.md#decisions)). This is the one exception to ADR 0009's rule that models stay out of the API, for the search model only. A separate embedding service was the alternative: no ML in the API, but one more service.
8. **The model's size:** both the full and the 8-bit ONNX files are measured, and the 8-bit one is taken if it meets the criterion.
9. **Released only if it passes its pre-registered criterion** on CUAD's real contracts and on the synthetic documents ([plan](../architecture/semantic-search.md#measurement-pre-registered-2026-12-18)).

## Alternatives considered

- **A separate vector database** (Qdrant, Weaviate, OpenSearch): another service, and the access filter would have to be copied into it and kept in step with PostgreSQL. A leak there would be outside ADR 0008's design.
- **An approximate index (HNSW) from the start:** with a filter, it can return fewer results than asked for, without saying so. At the expected size, an exact search is fast enough; this is measured.
- **PyTorch and `sentence-transformers` at runtime:** several hundred MB more in each image that runs the model, for the same result.
- **Larger models** (`BAAI/bge-m3`, 2.3 GB of weights): too large for a CPU worker. **`BAAI/bge-small-en-v1.5`**, pinned for [ADR 0012](0012-embedding-novelty-guard.md): English only.
- **RAG with a language model:** on hold with all language models. This search would be its retrieval step.
- **Full-text search only (today):** the default if the criterion fails.

## Consequences

- **Privacy:** a vector can be partly turned back into the text it came from, so vectors are treated like the page's text: the same access groups, the same deletion, retention and backups. They are never logged, and neither is the typed text.
- **Operations:** the PostgreSQL image is built with `pgvector`. A new worker and queue, a backfill command for existing documents, and a new backfill after a change of model.
- **Dependencies:** ONNX Runtime and `tokenizers` in the images that run the model, and the model package. Sizes and times are measured in slice 1 and recorded here.
- **Evidence:** the measurement uses real contracts (CUAD) and synthetic documents, with queries written by the project. It shows how the search does on those, not on an operator's documents.
