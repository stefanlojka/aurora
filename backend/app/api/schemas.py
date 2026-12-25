"""Public API contracts (OpenAPI). Kept separate from persistence models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.workflows.schemas import is_required

# The largest numbers PostgreSQL's types hold. Beyond them a query fails.
MAX_INTEGER = 2**31 - 1
MAX_OFFSET = 2**63 - 1


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ErrorResponse(BaseModel):
    error: str
    message: str
    details: dict[str, Any] = {}
    request_id: str | None = None


# --- identity -----------------------------------------------------------------


class TokenRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int


class SignInOptions(BaseModel):
    password: Literal["all", "admins", "none"]  # who may use one
    company: bool


class CompanySignInStart(BaseModel):
    url: str


class CompanySignInFinish(BaseModel):
    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=1, max_length=200)


class UserOut(ORM):
    id: uuid.UUID
    email: str
    display_name: str
    role: str
    access_groups: list[str]
    is_active: bool
    created_at: datetime
    company_account: bool = False  # connected with one (docs/security.md)
    # Set while too many failed sign-ins lock the account.
    locked_until: datetime | None = None


class MeOut(UserOut):
    permissions: list[str]


class UserCreate(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    display_name: str = Field(min_length=1, max_length=200)
    role: str
    access_groups: list[str] = []
    password: str | None = Field(default=None, min_length=12, max_length=200)


class UserUpdate(BaseModel):
    role: str | None = None
    access_groups: list[str] | None = None
    is_active: bool | None = None


class CompanyAccount(BaseModel):
    # The person's permanent id at the provider; null disconnects the user.
    subject: str | None = Field(min_length=1, max_length=255, pattern=r"^[!-~]+$")


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class ApiKeyInfo(ORM):
    """A key without its secret part. `prefix` is how it begins after `ak_`."""

    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeyOut(BaseModel):
    api_key: str
    note: str = "Store this key securely; it is shown only once."


# --- documents -----------------------------------------------------------------


class DocumentOut(ORM):
    id: uuid.UUID
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    page_count: int | None
    access_group: str
    status: str
    document_type: str | None
    failure_reason: str | None
    source: str
    current_run_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class DocumentListItem(DocumentOut):
    # The model's answer for the current run. `document_type` is set once a person has decided.
    predicted_type: str | None = None


class DocumentList(BaseModel):
    items: list[DocumentListItem]
    total: int


class StageOut(ORM):
    stage: str
    status: str
    attempts: int
    max_attempts: int
    last_error: str | None
    engine: str | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None


class RunOut(ORM):
    id: uuid.UUID
    run_number: int
    trigger: str
    status: str
    pipeline_version: str
    routing: dict | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class PredictionOut(ORM):
    label: str
    confidence: float
    probabilities: dict[str, float]
    threshold: float
    model_name: str
    model_version: str
    model_version_id: uuid.UUID | None
    dataset_version: str | None
    latency_ms: float | None
    created_at: datetime


class UploadResponse(BaseModel):
    document: DocumentOut
    run_id: uuid.UUID
    status_url: str


class DocumentDetail(BaseModel):
    document: DocumentOut
    run: RunOut | None
    stages: list[StageOut]
    prediction: PredictionOut | None


class PageOut(ORM):
    page_number: int
    text: str
    method: str
    ocr_confidence: float | None
    width: int | None
    height: int | None
    has_image: bool = False


class FieldOut(ORM):
    id: uuid.UUID
    name: str
    data_type: str
    required: bool
    raw_value: str | None
    value: str | None
    confidence: float | None
    threshold: float | None
    page_number: int | None
    span_start: int | None
    span_end: int | None
    bboxes: list | None
    extractor_version: str
    status: str
    review_reasons: list
    final_value: str | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None

    @classmethod
    def of(cls, field: object, document_type: str) -> FieldOut:
        out = cls.model_validate(field)
        return out.model_copy(update={"required": is_required(document_type, out.name, out.required)})


class ValidationOut(ORM):
    phase: str
    rule_id: str
    ruleset_version: str
    field_name: str | None
    severity: str
    passed: bool
    message: str


class ApprovedOut(ORM):
    id: uuid.UUID
    document_id: uuid.UUID
    schema_version: str
    document_type: str
    fields: dict[str, Any]
    provenance: dict[str, Any]
    approved_by: str
    approval_mode: str
    created_at: datetime


class ResultsOut(BaseModel):
    document: DocumentOut
    run: RunOut | None
    prediction: PredictionOut | None
    fields: list[FieldOut]
    validation: list[ValidationOut]
    approved: ApprovedOut | None = None


class AuditEventOut(ORM):
    id: int
    occurred_at: datetime
    actor_type: str
    actor_label: str
    action: str
    resource_type: str
    resource_id: str | None
    outcome: str
    details: dict
    request_id: str | None


class ReviewDecisionOut(ORM):
    id: uuid.UUID
    run_id: uuid.UUID
    reviewer_label: str
    action: str
    target: str
    before: dict | None
    after: dict | None
    comment: str | None
    created_at: datetime


class HistoryOut(BaseModel):
    runs: list[RunOut]
    stages: dict[str, list[StageOut]]
    events: list[AuditEventOut]
    decisions: list[ReviewDecisionOut]


class DeleteRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class SearchRequest(BaseModel):
    q: str = Field(min_length=2, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)


class FoundField(BaseModel):
    name: str
    value: str


class SearchHit(BaseModel):
    """Where the typed text was found: in the page's text (`snippet`), in values or in the file name."""

    document: DocumentOut
    page_number: int | None  # None: the match isn't on a page
    snippet: str
    rank: float
    in_filename: bool
    fields: list[FoundField]


class SearchResults(BaseModel):
    items: list[SearchHit]
    total: int


# --- review ---------------------------------------------------------------------


class FieldReview(BaseModel):
    action: str = Field(pattern="^(confirm|correct|reject)$")
    value: str | None = Field(default=None, max_length=1000)
    comment: str | None = Field(default=None, max_length=2000)


class SuggestionOut(BaseModel):
    field: str
    value: str
    page: int
    other: str | None = None  # the value may be this one instead: the person chooses
    doubt: str | None = None  # why: date_order | lost_marks
    printed: str | None = None  # a date of unclear order, as it stands on the page


class SuggestionsOut(ORM):
    """Values a connected language model suggests, for a person to decide about."""

    available: bool
    model: str | None
    service: str | None  # the host the document's text goes to
    external: bool  # outside the computer AURORA runs on
    status: str  # none | waiting | ready | failed
    error: str | None
    asked: list[str]  # names of fields, and "document_type"
    document_type: str | None  # the type the model named
    type_open: bool  # it differs from the document's and needs a decision
    items: list[SuggestionOut]


class Reclassify(BaseModel):
    document_type: str
    comment: str | None = Field(default=None, max_length=2000)
    expected_run_id: uuid.UUID | None = None
    expected_updated_at: datetime | None = None


class Approve(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)
    expected_run_id: uuid.UUID | None = None
    expected_updated_at: datetime | None = None


class Reject(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)
    expected_run_id: uuid.UUID | None = None
    expected_updated_at: datetime | None = None


class ReviewQueueItem(BaseModel):
    document: DocumentOut
    predicted_type: str | None
    confidence: float | None
    review_required: bool
    reason_count: int
    document_reasons: list[dict]
    fields_flagged: list[str]


class ReviewQueue(BaseModel):
    items: list[ReviewQueueItem]
    total: int


# --- models -----------------------------------------------------------------------


class ModelVersionOut(ORM):
    id: uuid.UUID
    name: str
    version: str
    stage: str
    algorithm: str
    artifact_sha256: str
    dataset_version: str
    extractor_version: str | None  # the extraction rules it was measured with
    extractor_in_use: str | None = None  # the rules the worker last used, whatever the model
    metrics: dict
    thresholds: dict
    quality_gates: dict
    training_run_id: str | None
    created_at: datetime
    promoted_at: datetime | None
    promoted_by: str | None


class ModelVersionDetail(ModelVersionOut):
    report_markdown: str | None


# --- integration -------------------------------------------------------------------


class IntegrationResult(BaseModel):
    document_id: uuid.UUID
    external_filename: str
    access_group: str
    document_type: str
    schema_version: str
    fields: dict[str, Any]
    approved_at: datetime
    approval_mode: str
    provenance: dict[str, Any]


class IntegrationResultList(BaseModel):
    items: list[IntegrationResult]
    next_since: datetime | None


class IntegrationChange(BaseModel):
    change: int
    type: Literal["approved", "withdrawn"]
    document_id: uuid.UUID
    changed_at: datetime
    reason: Literal["rejected", "deleted", "retention"] | None = Field(
        default=None, description="Why the result was withdrawn")
    result: IntegrationResult | None = Field(default=None, description="The approved result")


class IntegrationChangeList(BaseModel):
    items: list[IntegrationChange]
    next_after: int
    has_more: bool


class FailedRunOut(BaseModel):
    document: DocumentOut
    run: RunOut
    stages: list[StageOut]
