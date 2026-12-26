// Mirrors backend/app/api/schemas.py (the OpenAPI contract at /api/v1/openapi.json).

export type Role = "admin" | "reviewer" | "reader" | "integration";

export interface Me {
    id: string;
    email: string;
    display_name: string;
    role: Role;
    access_groups: string[];
    is_active: boolean;
    permissions: string[];
    created_at: string;
}

export interface SignInOptions {
    password: "all" | "admins" | "none"; // who may use one
    company: boolean;
}

export type DocumentStatus =
    | "RECEIVED" | "QUEUED" | "OCR_RUNNING" | "OCR_COMPLETED" | "INFERENCE_RUNNING"
    | "IN_REVIEW" | "APPROVED" | "REJECTED" | "FAILED";

export interface DocumentOut {
    id: string;
    filename: string;
    content_type: string;
    size_bytes: number;
    sha256: string;
    page_count: number | null;
    access_group: string;
    status: DocumentStatus;
    document_type: string | null;
    failure_reason: string | null;
    source: string;
    current_run_id: string | null;
    created_at: string;
    updated_at: string;
}

// predicted_type: the model's answer for the current run; document_type is set once a person has decided.
export interface DocumentList { items: (DocumentOut & { predicted_type: string | null })[]; total: number }

export interface Stage {
    stage: string;
    status: string;
    attempts: number;
    max_attempts: number;
    last_error: string | null;
    engine: string | null;
    started_at: string | null;
    finished_at: string | null;
    duration_ms: number | null;
}

export interface Reason { code: string; message: string }

export interface Routing {
    review_required: boolean;
    decision: string;
    document_reasons: Reason[];
    field_reasons: Record<string, Reason[]>;
    classification_threshold: number;
    field_threshold: number;
    /** Missing in runs from before 2026-12-14. */
    known_supplier_invoices?: number;
    /** Missing in runs from before 2026-12-16. */
    vendor_settled_by_letterhead?: boolean;
    /** Several signs on the invoice agree that the unlabelled vendor's name is the supplier's. */
    vendor_settled_by_signs?: boolean;
    /** Missing in runs from before rules-1.32.0. */
    type_settled_by_evidence?: boolean;
}

export interface Run {
    id: string;
    run_number: number;
    trigger: string;
    status: string;
    pipeline_version: string;
    routing: Routing | null;
    error: string | null;
    created_at: string;
    finished_at: string | null;
}

export interface Prediction {
    label: string;
    confidence: number;
    probabilities: Record<string, number>;
    threshold: number;
    model_name: string;
    model_version: string;
    model_version_id: string | null;
    dataset_version: string | null;
    latency_ms: number | null;
    created_at: string;
}

export interface DocumentDetail { document: DocumentOut; run: Run | null; stages: Stage[]; prediction: Prediction | null }

export interface BBox { x0: number; y0: number; x1: number; y1: number }

export interface Field {
    id: string;
    name: string;
    data_type: string;
    required: boolean;
    raw_value: string | null;
    value: string | null;
    confidence: number | null;
    threshold: number | null;
    page_number: number | null;
    span_start: number | null;
    span_end: number | null;
    bboxes: BBox[] | null;
    extractor_version: string;
    status: "pending" | "confirmed" | "corrected" | "rejected";
    review_reasons: Reason[];
    final_value: string | null;
    reviewed_by: string | null;
    reviewed_at: string | null;
}

export interface ValidationRow {
    phase: string;
    rule_id: string;
    ruleset_version: string;
    field_name: string | null;
    severity: string;
    passed: boolean;
    message: string;
}

export interface Approved {
    id: string;
    document_id: string;
    schema_version: string;
    document_type: string;
    fields: Record<string, string | null>;
    provenance: Record<string, unknown>;
    approved_by: string;
    approval_mode: string;
    created_at: string;
}

export interface Results {
    document: DocumentOut;
    run: Run | null;
    prediction: Prediction | null;
    fields: Field[];
    validation: ValidationRow[];
    approved: Approved | null;
}

/** With a `doubt` ("date_order" or "lost_marks") the reviewer chooses between `value` and `other`. */
export interface Suggestion {
    field: string;
    value: string;
    page: number;
    other: string | null;
    doubt: string | null;
    printed: string | null; // a date of unclear order, as it stands on the page
}

/** What a connected language model suggests for a document in review. */
export interface Suggestions {
    available: boolean;
    model: string | null;
    service: string | null;
    external: boolean;
    status: "none" | "waiting" | "ready" | "failed";
    error: string | null;
    asked: string[]; // names of fields, and "document_type"
    document_type: string | null; // the type the model named
    type_open: boolean; // it differs from the document's and needs a decision
    items: Suggestion[]; // only those that still need a decision
}

export interface Page {
    page_number: number;
    text: string;
    method: string;
    ocr_confidence: number | null;
    width: number | null;
    height: number | null;
    has_image: boolean;
}

export interface AuditEvent {
    id: number;
    occurred_at: string;
    actor_type: string;
    actor_label: string;
    action: string;
    resource_type: string;
    resource_id: string | null;
    outcome: string;
    details: Record<string, unknown>;
    request_id: string | null;
}

export interface ReviewDecision {
    id: string;
    run_id: string;
    reviewer_label: string;
    action: string;
    target: string;
    before: Record<string, unknown> | null;
    after: Record<string, unknown> | null;
    comment: string | null;
    created_at: string;
}

export interface History { runs: Run[]; stages: Record<string, Stage[]>; events: AuditEvent[]; decisions: ReviewDecision[] }

export interface FoundField { name: string; value: string }

export interface SearchHit {
    document: DocumentOut;
    page_number: number | null; // null: the match isn't on a page
    snippet: string;
    rank: number;
    in_filename: boolean;
    fields: FoundField[];
}

export interface SearchResults { items: SearchHit[]; total: number }

export interface QueueItem {
    document: DocumentOut;
    predicted_type: string | null;
    confidence: number | null;
    review_required: boolean;
    reason_count: number;
    document_reasons: Reason[];
    fields_flagged: string[];
}

export interface ReviewQueue { items: QueueItem[]; total: number }

export interface Gate { name: string; op: string; value: number; actual: number | null; passed: boolean; reason?: string }

export interface ModelVersion {
    id: string;
    name: string;
    version: string;
    stage: string;
    algorithm: string;
    artifact_sha256: string;
    dataset_version: string;
    // The extraction rules it was measured with, and those the worker uses, whichever model is in production.
    extractor_version: string | null;
    extractor_in_use: string | null;
    metrics: Record<string, number>;
    thresholds: { classification?: number; field?: number };
    // The current check: the recorded results against today's quality gates (recorded_passed: the package's own verdict).
    quality_gates: { passed?: boolean; failed?: string[]; results?: Gate[]; recorded_passed?: boolean; gates_file_sha256?: string };
    training_run_id: string | null;
    created_at: string;
    promoted_at: string | null;
    promoted_by: string | null;
    report_markdown?: string | null;
}

export interface Overview {
    documents_by_status: Record<string, number>;
    uploaded_last_24h: number;
    predictions_by_model: { model_name: string; model_version: string; count: number; avg_confidence: number; avg_latency_ms: number | null }[];
    routing: Record<string, number>;
    stages: { stage: string; status: string; count: number; avg_duration_ms: number | null; attempts: number }[];
    field_review_status: Record<string, number>;
    oldest_pending_age_s: number | null;
}

export interface FieldSpec { name: string; data_type: string; required: boolean; label: string }

export interface UserOut {
    id: string;
    email: string;
    display_name: string;
    role: Role;
    access_groups: string[];
    is_active: boolean;
    created_at: string;
    company_account: boolean; // connected with one
    // Set while too many failed sign-ins lock the account.
    locked_until?: string | null;
}

export interface ApiKeyInfo {
    id: string;
    name: string;
    prefix: string;
    created_at: string;
    last_used_at: string | null;
    revoked_at: string | null;
}

export interface FailedRun { document: DocumentOut; run: Run; stages: Stage[] }
