"""Inference engine: adapts the ML library to the workflow's stable contract.

The production model is looked up in the registry on every run, so promotion and
rollback take effect without restarting workers. Artifacts are verified against
the SHA-256 recorded at registration *before* deserialization, because loading
a pickle executes code.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass

import joblib

from app.core import metrics
from app.core.storage import ObjectStorage, StorageError, StorageUnreachable, ocr_artifact_key
from app.mlops.models import ModelVersion
from app.workflows.contracts import (
    BBox,
    ClassificationOutput,
    FieldOutput,
    InferenceOutput,
    TypeReading,
)
from ml import environment as ml_environment
from ml.extraction import invoice_evidence
from ml.extraction.extractor import (
    EXTRACTOR_VERSION,
    FIELDS,
    VENDOR_UNLABELLED,
    RuleBasedExtractor,
    is_letterhead,
    payment_days,
    shows_month_first,
)
from ml.extraction.invoice_layout import Layout
from ml.extraction.readings import Picture
from workers.runner import StageTimeLimit

log = logging.getLogger("aurora.worker.inference")

# Off until a test on new invoices is passed (ADR 0020).
SIGNS_CONFIRM_SUPPLIER = False


class ModelUnavailable(Exception):
    retryable = True


class ModelIntegrityError(Exception):
    retryable = False


class ModelEnvironmentMismatch(Exception):
    """The worker's ML libraries differ from the ones the model was trained with.

    Not retryable: only a worker image built from the pinned versions, or a model trained
    under the worker's versions, fixes it. The run fails with this message and can be
    reprocessed after the fix.
    """

    retryable = False


@dataclass
class LoadedModel:
    id: str
    name: str
    version: str
    dataset_version: str
    classification_threshold: float
    field_threshold: float
    classifier: object


class ModelCache:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._models: dict[str, LoadedModel] = {}

    def get(self, mv: ModelVersion, storage: ObjectStorage) -> LoadedModel:
        key = str(mv.id)
        with self._lock:
            if key in self._models:
                return self._models[key]
            try:
                blob = storage.get(storage.buckets.models, mv.artifact_key)
                raw_metadata = storage.get(storage.buckets.models, mv.metadata_key)
            except StorageUnreachable:
                raise  # the stage waits for storage
            except StorageError as exc:
                raise ModelUnavailable(f"model artifact unavailable: {mv.artifact_key}") from exc
            digest = hashlib.sha256(blob).hexdigest()
            if digest != mv.artifact_sha256:
                raise ModelIntegrityError(
                    f"artifact hash mismatch for {mv.name}:{mv.version}; refusing to load"
                )
            # The metadata decides the environment check below, so it is verified like the model.
            if mv.metadata_sha256 is None:
                raise ModelIntegrityError(
                    f"no metadata hash is recorded for {mv.name}:{mv.version}; refusing to load. "
                    "`make up` records it (python -m app.cli record-model-hashes)"
                )
            if hashlib.sha256(raw_metadata).hexdigest() != mv.metadata_sha256:
                raise ModelIntegrityError(
                    f"metadata hash mismatch for {mv.name}:{mv.version}; refusing to load"
                )
            try:
                metadata = json.loads(raw_metadata)
            except ValueError as exc:
                raise ModelIntegrityError(
                    f"metadata.json of {mv.name}:{mv.version} is damaged; refusing to load") from exc
            # Checked before unpickling: a pickle loaded under other library versions can
            # predict differently without any error.
            recorded = metadata.get("environment") if isinstance(metadata, dict) else None
            problems = (ml_environment.mismatches(recorded) if isinstance(recorded, dict)
                        else ["the package records no training environment"])
            if problems:
                log.error("model environment mismatch",
                          extra={"model": mv.name, "version": mv.version, "problems": problems})
                raise ModelEnvironmentMismatch(
                    f"{mv.name}:{mv.version} was trained with other ML library versions: "
                    + "; ".join(problems) + ". Rebuild the worker from the pinned versions or "
                    "retrain the model; refusing to load"
                )
            classifier = joblib.load(io.BytesIO(blob))
            loaded = LoadedModel(
                id=key,
                name=mv.name,
                version=mv.version,
                dataset_version=mv.dataset_version,
                classification_threshold=float(mv.thresholds.get("classification", 0.9)),
                field_threshold=float(mv.thresholds.get("field", 0.9)),
                classifier=classifier,
            )
            self._models = {key: loaded}  # keep only the active version in memory
            # The rules are this code's own, whichever model is loaded (ADR 0006).
            log.info("model loaded", extra={"model": mv.name, "version": mv.version,
                                            "measured_with": metadata.get("extractor_version"),
                                            "extractor": EXTRACTOR_VERSION})
            return loaded


def _bboxes_for_spans(tokens: list[dict], spans: Iterable[tuple[int, int]]) -> list[BBox]:
    out = []
    for t in tokens:
        if any(t["s"] < end and t["e"] > start for start, end in spans):
            x0, y0, x1, y1 = t["b"]
            out.append(BBox(x0=x0, y0=y0, x1=x1, y1=y1))
    return out


def _picture(reading: dict) -> Picture:
    if "tokens" not in reading:
        return Picture(None)
    return Picture([(t["t"], tuple(t["b"])) for t in reading["tokens"]])


def _other_readings(read, chosen: str) -> list[TypeReading]:
    """The document read with every other type's rules. They are only needed if a reviewer changes
    the type, so a failure or the time limit costs the reading and not the document."""
    readings = []
    for document_type in FIELDS:
        if document_type == chosen:
            continue
        try:
            readings.append(read(document_type))
        except StageTimeLimit:
            log.warning("no time left to read the document as other types",
                        extra={"document_type": document_type})
            break
        except Exception:
            log.exception("reading the document as another type failed",
                          extra={"document_type": document_type})
    return readings


MAX_OCR_ARTIFACT_BYTES = 50 * 1024 * 1024  # guard worker RAM against pathological ocr.json


def infer(
    model: LoadedModel,
    pages: list[tuple[int, str, float | None]],
    storage: ObjectStorage,
    document_id: str,
    run_id: str,
) -> InferenceOutput:
    texts = [text for _, text, _ in pages]
    label, confidence, probabilities, latency_ms = model.classifier.predict("\n\n".join(texts))
    metrics.INFERENCE_LATENCY.labels(component="classifier").observe(latency_ms / 1000)

    checks_skipped = False
    try:
        raw_artifact = storage.get(storage.buckets.derived, ocr_artifact_key(document_id, run_id))
        if len(raw_artifact) > MAX_OCR_ARTIFACT_BYTES:
            raise ValueError(f"OCR artifact exceeds {MAX_OCR_ARTIFACT_BYTES} bytes")
        artifact = json.loads(raw_artifact)
        tokens_by_page = {p["page_number"]: p["tokens"] for p in artifact["pages"]}
        # A failed second reading, and an artifact from before there were any, have no words.
        second_by_page = {p["page_number"]: [(t["t"], tuple(t["b"])) for t in p["second"]["tokens"]]
                          for p in artifact["pages"] if "tokens" in p.get("second", {})}
        # Only pages whose text came with the scan have one. Without words, reading it failed.
        picture_by_page = {p["page_number"]: _picture(p["picture"])
                           for p in artifact["pages"] if "picture" in p}
    except StorageUnreachable:
        raise  # wait for it: without the artifact, checks on the fields would be skipped
    except (StorageError, ValueError, KeyError, TypeError, AttributeError):
        log.warning("OCR artifact missing or damaged; fields will have no boxes and no "
                    "word-confidence or position check", extra={"run_id": run_id})
        checks_skipped = True  # a person looks at the document instead
        tokens_by_page, second_by_page, picture_by_page = {}, {}, {}

    page_numbers = [n for n, _, _ in pages]
    # Word confidences let the extractor flag values the OCR was unsure of (text-layer pages
    # have none: their words are exact).
    page_words = [[(t["s"], t["e"], t.get("c")) for t in tokens_by_page.get(n, [])]
                  for n in page_numbers]
    # Word boxes let it find a value beside its label where the text separates the two.
    page_boxes = [[(t["s"], t["e"], tuple(t["b"])) for t in tokens_by_page.get(n, [])]
                  for n in page_numbers]
    extractor = RuleBasedExtractor()
    second_readings = [second_by_page.get(n) for n in page_numbers]
    pictures = [picture_by_page.get(n) for n in page_numbers]

    def read(document_type: str) -> TypeReading:
        extractions = extractor.extract(document_type, texts, [conf for _, _, conf in pages],
                                        page_words, page_boxes, second_readings, pictures)
        fields = []
        for e in extractions:
            page_number = page_numbers[e.page_number - 1] if e.page_number else None
            fields.append(
                FieldOutput(
                    name=e.name,
                    raw_value=e.raw_value,
                    value=e.value,
                    confidence=e.confidence if e.value is not None else None,
                    page_number=page_number,
                    span_start=e.span_start,
                    span_end=e.span_end,
                    bboxes=_bboxes_for_spans(tokens_by_page.get(page_number, []), e.spans),
                    review_hints=list(e.review_hints),
                    second_reading=e.second_reading,
                )
            )
        vendor = next((f for f in fields if f.name == "vendor_name"), None)
        name = vendor.value if vendor else None
        asked = document_type == "invoice" and name and VENDOR_UNLABELLED in vendor.review_hints
        layout = Layout(texts, page_boxes) if asked else None
        at_top = bool(layout) and is_letterhead(texts, name) and layout.backs_letterhead(name)
        return TypeReading(
            document_type=document_type, fields=fields, vendor_in_letterhead=at_top,
            vendor_is_shown=bool(layout) and SIGNS_CONFIRM_SUPPLIER and layout.shows_supplier(name))

    started = time.perf_counter()
    chosen = read(label)
    metrics.INFERENCE_LATENCY.labels(component="extractor").observe(time.perf_counter() - started)
    started = time.perf_counter()
    others = _other_readings(read, label)
    metrics.INFERENCE_LATENCY.labels(component="other_types").observe(time.perf_counter() - started)
    return InferenceOutput(
        classification=ClassificationOutput(
            label=label,
            confidence=confidence,
            probabilities=probabilities,
            model_name=model.name,
            model_version=model.version,
            model_version_id=model.id,
            dataset_version=model.dataset_version,
            threshold=model.classification_threshold,
            latency_ms=round(latency_ms, 3),
        ),
        fields=chosen.fields,
        extractor_version=extractor.version,
        field_threshold=model.field_threshold,
        shows_month_first=shows_month_first(texts),
        payment_days=payment_days(texts),
        vendor_in_letterhead=chosen.vendor_in_letterhead,
        vendor_is_shown=chosen.vendor_is_shown,
        type_is_shown=label == "invoice" and invoice_evidence.is_shown(
            texts, {f.name: f.value for f in chosen.fields},
            frozenset(f.name for f in chosen.fields if f.review_hints)),
        ocr_checks_skipped=checks_skipped,
        other_readings=others,
    )
