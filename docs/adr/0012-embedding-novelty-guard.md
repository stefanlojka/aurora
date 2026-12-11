# ADR 0012: A novelty guard in a text-embedding space, in front of the classifier

- **Status:** rejected (2026-12-11). Proposed and pre-registered the same day in the [evaluation README](../evaluation/README.md#training-on-third-party-data-slice-4), it failed its first stage, on training data only. With the guard, 1.2.1 still auto-accepts 320 of the 400 wrong types on the forms' training splits it would accept without it (122 per type). That is worse than the TF-IDF guard: the unseen forms are as close to the training data in this embedding space (cosine 0.74–0.85) as 1.2.1's own validation documents (cut-off 0.778). Nothing was packaged or deployed. The code stays so the result reproduces.

## Context

The released classifier is TF-IDF features with logistic regression ([ADR 0005](0005-classification-and-extraction-baselines.md)). Its confidence is only reliable on documents like its training data. 1.2.1, trained on CUAD and FATURA as well as the synthetic documents, recognises and auto-accepts contracts and invoices that 1.1.1 sends to review. But it also calls US federal forms contracts with confidence above its threshold: it auto-accepts 400 of the 700 held-out test forms, all wrong, and so fails the unseen-source gate. Production therefore runs 1.1.1, which sends every third-party document to review.

A guard in the classifier's own TF-IDF space was tried on 1.2.1's training configuration, with training data only. A document went to review when its highest cosine similarity to any training document was below the 1st percentile of the validation documents' similarity. The guard sent all of the unseen medical forms to review but still auto-accepted 80 of 320 applications as contracts. In those features a US application looks as familiar as a contract from a layout the model hasn't seen.

## Decision (proposed, then rejected on its measurement)

Measure the same guard rule in a different feature space: a small, self-hosted text-embedding model, which places documents by what they say rather than by their words and character n-grams.

- **Model:** `BAAI/bge-small-en-v1.5` (MIT licence, 33M parameters, 512-token context, 133 MB of weights). It is pinned by revision and by the weights' SHA-256, and runs on CPU.
- **Classifier unchanged:** the published 1.2.1 package classifies. The guard only decides whether its answer may be auto-accepted. It can send more documents to review, never fewer.
- **Inside the existing contract:** as [ADR 0009](0009-self-hosted-inference.md) requires, it runs in the inference worker's process with no network access. The weights would ship with the model package, pinned by checksum, and are never fetched at runtime.

## Alternatives considered

- **The TF-IDF guard:** measured, and fails on applications (above).
- **Layout-aware or image models** (LayoutLMv3, DiT, Donut): heavier on CPU. Some weights have non-commercial licences. Trained on synthetic renders, they would likely learn the generator's templates, the shortcut seen already.
- **Hosted LLMs or vision-language models:** excluded by ADR 0009.
- **An embedding classifier replacing TF-IDF:** a larger change. It is not needed to test whether the embedding space separates unseen sources.
- **Staying on 1.1.1:** the default if this fails.

## Consequences

- **Dependencies:** `torch` and `transformers` (the existing `transformer` extra) enter the inference image. That is about 140 MB of wheels on macOS and more on Linux, plus the weights. Inference goes from about 1 ms to an embedding pass per document, to be measured.
- **Privacy:** the guard compares against training documents' embeddings. Embeddings of CUAD contracts, which name real people, can be partly inverted. Before anything is packaged, the product owner decides whether the package may hold them or only synthetic and FATURA references (which changes the guard and needs its own measurement).
- **Evidence:** synthetic fills of US forms are not real documents. A pass shows the guard separates these sources, not that it will catch every unseen document type.
