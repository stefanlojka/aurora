"""Prometheus metric definitions shared by the API and the workers.

Labels are kept low-cardinality (no document ids, no user ids).
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "aurora_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "aurora_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
DOCUMENTS_UPLOADED = Counter(
    "aurora_documents_uploaded_total", "Accepted uploads", ["content_type"]
)
UPLOADS_REJECTED = Counter("aurora_uploads_rejected_total", "Rejected uploads", ["reason"])
STAGE_DURATION = Histogram(
    "aurora_stage_duration_seconds",
    "Processing stage duration",
    ["stage"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
STAGE_OUTCOMES = Counter(
    "aurora_stage_outcomes_total",
    "Processing stage outcomes (succeeded, retry, failed, duplicate_skipped)",
    ["stage", "outcome"],
)
OCR_PAGES = Counter("aurora_ocr_pages_total", "Pages processed", ["method"])
INFERENCE_LATENCY = Histogram(
    "aurora_inference_seconds",
    "Model inference latency",
    ["component"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1),
)
PREDICTIONS = Counter(
    "aurora_predictions_total", "Predictions by model version", ["model", "version", "label"]
)
ROUTING = Counter("aurora_routing_total", "Routing decisions", ["decision"])
REVIEW_ACTIONS = Counter("aurora_review_actions_total", "Human review actions", ["action"])
QUEUE_DEPTH = Gauge("aurora_queue_depth", "Messages waiting in the broker", ["queue"])
OLDEST_PENDING_AGE = Gauge(
    "aurora_oldest_pending_job_age_seconds", "Age of the oldest unfinished processing run"
)
DOCUMENTS_BY_STATUS = Gauge("aurora_documents_by_status", "Documents per status", ["status"])
# multiprocess_mode only matters for prefork workers (PROMETHEUS_MULTIPROC_DIR): "max"
# keeps a single series per worker instead of one per process id.
WORKER_HEARTBEAT = Gauge(
    "aurora_worker_last_heartbeat_timestamp", "Last worker heartbeat", ["worker"],
    multiprocess_mode="max",
)
