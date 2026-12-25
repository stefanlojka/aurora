"""Prometheus metric definitions shared by the API and the workers.

Labels are kept low-cardinality (no document ids, no user ids).
"""

from __future__ import annotations

import os

from prometheus_client import REGISTRY, CollectorRegistry, Counter, Gauge, Histogram, multiprocess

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
OCR_SECOND_READINGS = Counter(
    "aurora_ocr_second_readings_total",
    "Second readings of scanned pages, which show misread names; a failed one leaves no warning",
    ["outcome"],
)
OCR_TEXT_LAYER_CHECKS = Counter(
    "aurora_ocr_text_layer_checks_total",
    "Scans with a text of their own that were also read from their picture; after a failed one, "
    "the page's values are all sent to review",
    ["outcome"],
)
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
SUGGESTIONS = Counter(
    "aurora_suggestions_total", "Requests to the connected language model", ["outcome"]
)
REVIEW_ACTIONS = Counter("aurora_review_actions_total", "Human review actions", ["action"])
# multiprocess_mode only matters with PROMETHEUS_MULTIPROC_DIR: "max" keeps a single series per
# worker instead of one per process id.
WORKER_HEARTBEAT = Gauge(
    "aurora_worker_last_heartbeat_timestamp", "Last worker heartbeat", ["worker"],
    multiprocess_mode="max",
)


def registry() -> CollectorRegistry:
    """What a metrics endpoint serves: this process's numbers, or the sum over all processes.

    The API and the prefork workers start with PROMETHEUS_MULTIPROC_DIR. Then every process keeps
    its numbers in files there, and whichever is asked adds them up.
    """
    if not os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        return REGISTRY
    summed = CollectorRegistry()
    multiprocess.MultiProcessCollector(summed)
    return summed
