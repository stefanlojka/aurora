from __future__ import annotations

import uuid
from collections import defaultdict
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import (
    current_principal,
    download_turn,
    get_db,
    settings_dep,
    storage_dep,
    storage_turn,
)
from app.api.schemas import (
    MAX_INTEGER,
    MAX_OFFSET,
    DeleteRequest,
    DocumentDetail,
    DocumentList,
    DocumentListItem,
    DocumentOut,
    FieldOut,
    HistoryOut,
    PageOut,
    PredictionOut,
    ResultsOut,
    RunOut,
    SearchHit,
    SearchRequest,
    SearchResults,
    StageOut,
    UploadResponse,
)
from app.audit import service as audit
from app.core.config import Settings
from app.core.errors import NotFound
from app.core.storage import ObjectStorage, StorageError
from app.documents import service as documents
from app.identity.policy import Principal
from app.workflows import processing, queries, retention

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", response_model=UploadResponse, status_code=202)
def upload_document(
    file: UploadFile = File(...),
    access_group: str | None = Form(default=None),
    _turn: None = Depends(storage_turn),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
    storage: ObjectStorage = Depends(storage_dep),
    settings: Settings = Depends(settings_dep),
) -> UploadResponse:
    """Upload a PDF or image. Processing is asynchronous: poll the status URL."""
    # One byte too many is enough: `submit_document` then refuses, counts and records it.
    data = file.file.read(settings.max_upload_bytes + 1)
    document, run = processing.submit_document(
        session,
        storage,
        settings,
        principal,
        data,
        file.filename,
        access_group=access_group,
        source="api" if principal.auth_method == "api_key" else "ui",
    )
    return UploadResponse(
        document=DocumentOut.model_validate(document),
        run_id=run.id,
        status_url=f"/api/v1/documents/{document.id}",
    )


@router.get("", response_model=DocumentList)
def list_documents(
    status: str | None = None,
    document_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=MAX_OFFSET),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> DocumentList:
    items, total = documents.list_documents(
        session, principal, status=status, document_type=document_type, limit=limit, offset=offset,
    )
    predicted = queries.predicted_types(session, items)
    return DocumentList(
        items=[
            DocumentListItem.model_validate(d).model_copy(update={"predicted_type": predicted.get(d.id)})
            for d in items
        ],
        total=total,
    )


@router.post("/search", response_model=SearchResults)
def search(
    body: SearchRequest,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> SearchResults:
    """Search in page texts, field values and file names; only documents the caller may read are
    returned.

    A POST because what people search for, such as a patient's name, would end up in the web
    server's log as part of the address.
    """
    rows, total = queries.search(session, principal, body.q, limit=body.limit, offset=body.offset)
    items = [
        SearchHit(
            document=DocumentOut.model_validate(h["document"]),
            page_number=h["page_number"],
            snippet=h["snippet"],
            rank=h["rank"],
            in_filename=h["in_filename"],
            fields=h["fields"],
        )
        for h in rows
    ]
    if items:  # their snippets were shown; the searched words can name a person and aren't kept
        audit.record(session, principal.actor, "document.search", "document",
                     details={"documents": [str(item.document.id) for item in items]})
        session.commit()
    return SearchResults(items=items, total=total)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> DocumentDetail:
    d = queries.document_detail(session, principal, document_id)
    out = DocumentDetail(
        document=DocumentOut.model_validate(d["document"]),
        run=RunOut.model_validate(d["run"]) if d["run"] else None,
        stages=[StageOut.model_validate(s) for s in d["stages"]],
        prediction=PredictionOut.model_validate(d["prediction"]) if d["prediction"] else None,
    )
    audit.record_view(session, principal.actor, "document", document_id)
    return out


@router.get("/{document_id}/results", response_model=ResultsOut)
def get_results(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> ResultsOut:
    r = queries.results(session, principal, document_id)
    document_type = r["document"].document_type or (r["prediction"].label if r["prediction"] else "")
    out = ResultsOut.model_validate(
        {
            "document": r["document"],
            "run": r["run"],
            "prediction": r["prediction"],
            "fields": [FieldOut.of(f, document_type) for f in r["fields"]],
            "validation": r["validation"],
            "approved": r.get("approved"),
        },
        from_attributes=True,
    )
    audit.record_view(session, principal.actor, "document", document_id)
    return out


@router.get("/{document_id}/history", response_model=HistoryOut)
def get_history(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> HistoryOut:
    h = queries.history(session, principal, document_id)
    stages: dict[str, list[StageOut]] = defaultdict(list)
    for s in h["stages"]:
        stages[str(s.run_id)].append(StageOut.model_validate(s))
    out = HistoryOut.model_validate(
        {"runs": h["runs"], "stages": stages, "events": h["events"], "decisions": h["decisions"]},
        from_attributes=True,
    )
    audit.record_view(session, principal.actor, "document", document_id)
    return out


@router.get("/{document_id}/pages", response_model=list[PageOut])
def get_pages(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
) -> list[PageOut]:
    out = []
    for p in queries.pages(session, principal, document_id):
        item = PageOut.model_validate(p)
        item.has_image = bool(p.image_key)
        out.append(item)
    audit.record_view(session, principal.actor, "document", document_id)
    return out


@router.get(
    "/{document_id}/pages/{page_number}/image",
    responses={200: {"content": {"image/png": {}}}},
    response_class=Response,
)
def get_page_image(
    document_id: uuid.UUID,
    page_number: int = Path(ge=1, le=MAX_INTEGER),
    _turn: None = Depends(download_turn),  # before the session's
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
    storage: ObjectStorage = Depends(storage_dep),
) -> Response:
    page = queries.page(session, principal, document_id, page_number)
    if not page.image_key:
        raise NotFound("No rendering available for this page")
    image_key = page.image_key
    # Commits, which gives the connection back: the storage can take long.
    audit.record_view(session, principal.actor, "document", document_id)
    try:
        data = storage.get(storage.buckets.derived, image_key)
    except StorageError as exc:
        raise documents.StorageUnavailable("Storage unavailable") from exc
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/{document_id}/content", response_class=Response)
def download_original(
    document_id: uuid.UUID,
    _turn: None = Depends(download_turn),  # before the session's
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
    storage: ObjectStorage = Depends(storage_dep),
) -> Response:
    """Download the immutable original (audited)."""
    document, data = documents.read_original(session, storage, principal, document_id)
    return Response(
        content=data,
        media_type=document.content_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(document.filename)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{document_id}/reprocess", response_model=RunOut, status_code=202)
def reprocess(
    document_id: uuid.UUID,
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
) -> RunOut:
    run = processing.reprocess(session, settings, principal, document_id)
    return RunOut.model_validate(run)


@router.post("/{document_id}/delete")
def delete_document(
    document_id: uuid.UUID,
    body: DeleteRequest,
    _turn: None = Depends(storage_turn),
    principal: Principal = Depends(current_principal),
    session: Session = Depends(get_db),
    storage: ObjectStorage = Depends(storage_dep),
) -> dict:
    """Delete the original, derived artifacts and extracted personal data (admin only).

    A POST, because the reason is free text: in the address, it would end up in web server logs.
    """
    try:
        removed = retention.delete_document(session, storage, principal, document_id, body.reason)
    except StorageError as exc:
        raise documents.StorageUnavailable("Document storage is temporarily unavailable") from exc
    return {"deleted": True, "objects_removed": removed}
