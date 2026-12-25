import type { Approved, DocumentOut, Field, ModelVersion, Page, Prediction, Reason, Results, Run } from "../src/api/types";

// Invented data in the API's format. The types are the app's own, and
// tests/unit/test_frontend_contract.py compares those with the API.

export const reason = (code: string, message = code): Reason => ({ code, message });

export function document(change: Partial<DocumentOut> = {}): DocumentOut {
    return {
        id: "doc-1", filename: "invoice.pdf", content_type: "application/pdf", size_bytes: 2048, sha256: "a".repeat(64), page_count: 2,
        access_group: "finance", status: "IN_REVIEW", document_type: null, failure_reason: null, source: "web", current_run_id: "run-1",
        created_at: "2026-12-01T08:00:00Z", updated_at: "2026-12-01T08:00:00Z", ...change,
    };
}

export function run(change: Partial<Run> = {}): Run {
    return {
        id: "run-1", run_number: 1, trigger: "upload", status: "succeeded", pipeline_version: "1.0.0", routing: null, error: null,
        created_at: "2026-12-01T08:00:00Z", finished_at: "2026-12-01T08:00:05Z", ...change,
    };
}

export const prediction: Prediction = {
    label: "invoice", confidence: 0.97, probabilities: { invoice: 0.97, contract: 0.03 }, threshold: 0.6, model_name: "document-classifier",
    model_version: "1.1.5", model_version_id: "model-1", dataset_version: "synthetic-v2", latency_ms: 4, created_at: "2026-12-01T08:00:05Z",
};

export function field(name: string, change: Partial<Field> = {}): Field {
    return {
        id: `field-${name}`, name, data_type: "string", required: false, raw_value: "value", value: "value", confidence: 0.9, threshold: 0.5,
        page_number: 1, span_start: 0, span_end: 5, bboxes: null, extractor_version: "rules-1.7.0", status: "pending", review_reasons: [],
        final_value: null, reviewed_by: null, reviewed_at: null, ...change,
    };
}

export function results(change: Partial<Results> = {}): Results {
    return { document: document(), run: run(), prediction, fields: [], validation: [], approved: null, ...change };
}

export function page(page_number: number, change: Partial<Page> = {}): Page {
    return { page_number, text: `Text of page ${page_number}`, method: "text_layer", ocr_confidence: null, width: 100, height: 140, has_image: true, ...change };
}

export function approved(change: Partial<Approved> = {}): Approved {
    return {
        id: "result-1", document_id: "doc-1", schema_version: "1.0", document_type: "invoice", fields: {}, provenance: { run_id: "run-1" },
        approved_by: "reviewer@aurora.example", approval_mode: "human", created_at: "2026-12-02T08:00:00Z", ...change,
    };
}

export function model(version: string, change: Partial<ModelVersion> = {}): ModelVersion {
    return {
        id: `model-${version}`, name: "document-classifier", version, stage: "candidate", algorithm: "logistic-regression", artifact_sha256: "b".repeat(64),
        dataset_version: "synthetic-v2", extractor_version: "rules-1.0.0", extractor_in_use: "rules-1.0.0", metrics: { test_macro_f1: 0.5 }, thresholds: { classification: 0.6, field: 0.5 },
        quality_gates: { passed: true, failed: [], results: [], recorded_passed: true }, training_run_id: null, created_at: "2026-12-01T08:00:00Z",
        promoted_at: null, promoted_by: null, ...change,
    };
}
