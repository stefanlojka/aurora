"""Stable internal contracts between the workflow module and the workers.

The workflow (business) side only depends on these plain data structures; the
workers adapt whatever OCR engine or ML library they use to them. Replacing the
model or OCR engine therefore does not change business code.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class BBox(BaseModel):
    """Bounding box in page-relative coordinates (0..1)."""

    x0: float
    y0: float
    x1: float
    y1: float


class PageResult(BaseModel):
    page_number: int
    text: str
    method: str  # text_layer | ocr
    ocr_confidence: float | None = None
    width: int | None = None
    height: int | None = None
    image_key: str | None = None
    # Words whose å, ä, ö or é only the second reading has: {"oberg": "öberg"}
    lost_marks: dict[str, str] | None = None


class OcrOutput(BaseModel):
    pages: list[PageResult]
    engine: str
    artifact_key: str


class ClassificationOutput(BaseModel):
    label: str
    confidence: float = Field(ge=0, le=1)
    probabilities: dict[str, float]
    model_name: str
    model_version: str
    model_version_id: str | None = None
    dataset_version: str | None = None
    threshold: float
    latency_ms: float | None = None


class FieldOutput(BaseModel):
    name: str
    raw_value: str | None = None
    value: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    page_number: int | None = None
    span_start: int | None = None
    span_end: int | None = None
    bboxes: list[BBox] = Field(default_factory=list)
    # Extractor-reported reasons to doubt the value (e.g. "possibly_truncated"), or, without a
    # value, to doubt that there is none ("likely_missed"; the place is then the label's).
    review_hints: list[str] = Field(default_factory=list)
    # What a second reading of the page has where the value was read, when it differs
    # ("ocr_readings_differ").
    second_reading: str | None = None


class TypeReading(BaseModel):
    """What the rules of one document type find, whatever type the model chose."""

    document_type: str
    fields: list[FieldOutput]
    vendor_in_letterhead: bool = False
    vendor_is_shown: bool = False


class InferenceOutput(BaseModel):
    classification: ClassificationOutput
    fields: list[FieldOutput]
    extractor_version: str
    field_threshold: float
    # Something on the document puts the month first. AURORA_DATE_ORDER doesn't apply to it.
    shows_month_first: bool = False
    # The days the document gives for paying it, to compare with its dates.
    payment_days: int | None = None
    # The vendor's name stands at the top of the document, where an invoice names its sender.
    vendor_in_letterhead: bool = False
    # Several signs on an invoice agree that this name is its supplier (Layout.shows_supplier).
    vendor_is_shown: bool = False
    # The document itself shows that it is of the type the model chose (ml/extraction/invoice_evidence.py).
    type_is_shown: bool = False
    # The OCR's word confidences, positions and second reading were missing or damaged.
    ocr_checks_skipped: bool = False
    # The same document read with the rules of the other types, for a reviewer who changes the type.
    # A type whose rules failed is missing.
    other_readings: list[TypeReading] = Field(default_factory=list)
