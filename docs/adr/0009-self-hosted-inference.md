# ADR 0009: Self-hosted, in-process model inference behind a stable worker interface

- **Status:** accepted (2026-12-09)

## Context

Documents contain personal and medical data, and the deployment must work offline (no external AI APIs). Models must be swappable through promotion and rollback without redeploying code, and every prediction must record the exact model used.

## Decision

- **Inference runs inside the inference worker process.** The worker loads the current `production` version from the registry ([ADR 0006](0006-model-registry-and-reproducible-evaluation.md)), verifies its SHA-256 and keeps **only the active version** in memory (`ModelCache`).
- Each task resolves the production version, so a promotion or rollback takes effect **on the next task**, without a restart.
- **Stable interface:** `workers/inference/engine.infer(model, pages, …)` returns the `InferenceOutput` contract from `app/workflows/contracts.py`: classification with probabilities, model and dataset version, threshold; fields with spans, boxes and review hints. Swapping the model type means implementing this function; the API, routing and UI stay untouched.
- **Failure semantics:**
  - Model unavailable is retryable.
  - An integrity mismatch is permanent and is never retried.
  - **Inference has no enforced timeout.** `AURORA_INFERENCE_TIMEOUT_SECONDS` sets a Celery soft time limit on the task, but Celery enforces task time limits only in the prefork pool, and the inference worker runs the threads pool ([ADR 0002](0002-asynchronous-processing-and-job-lifecycle.md); the OCR worker moved to prefork), so the setting has no effect. A hung inference is bounded only by the stage lease and the maximum attempt runtime. Inference is a ~1 ms scikit-learn call, so this is a low risk today. It would matter for a slower model.
- **No outbound network** is needed by any service at runtime.

## Alternatives considered

- **A model server** (TorchServe, Triton, KServe, BentoML): it pays off for GPU models, batching or many models. For a 1 ms scikit-learn model it adds a network hop, another service and another deployment unit, with no benefit.
- **Hosted ML or LLM APIs:** excluded for data protection and residency, and because the results would not be reproducible.
- **Loading the model in the API:** couples the API's memory and dependencies to ML, and the API couldn't scale independently ([ADR 0001](0001-modular-monolith-and-workers.md)).

## Consequences

- Inference scales with the inference worker containers. Each holds one model copy, which is small.
- A future transformer model would likely still fit this design on CPU. If GPU serving becomes necessary, `infer()` would call a model server instead, behind the same contract.
- The training stack and inference stack must agree on library versions, because `joblib` pickles are version-sensitive. Both come from the same `pyproject`, and CI builds both images.
