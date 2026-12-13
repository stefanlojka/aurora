"""Document-level authorization.

Every query for documents or derived artifacts goes through `visible_documents`
or `get_document_for`, so authorization is enforced at the data-access boundary
rather than only in route handlers or the UI.

Unauthorized access to an existing document returns 404 (not 403) to avoid
disclosing which document ids exist.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound
from app.documents.models import Document
from app.identity.policy import Permission, Principal


def scope(stmt: Select, principal: Principal) -> Select:
    """Restrict a statement selecting from `documents` to what the principal may see."""
    return scope_with_deleted(stmt.where(Document.deleted_at.is_(None)), principal)


def scope_with_deleted(stmt: Select, principal: Principal) -> Select:
    """Like `scope`, but keeps deleted documents: only for telling a client that one is gone."""
    if principal.is_admin:
        return stmt
    if not principal.access_groups:
        return stmt.where(False)
    return stmt.where(Document.access_group.in_(principal.access_groups))


def visible_documents(principal: Principal) -> Select:
    return scope(select(Document), principal)


def get_document_for(
    session: Session,
    principal: Principal,
    document_id: uuid.UUID,
    permission: Permission,
    *,
    for_update: bool = False,
) -> Document:
    if not principal.has(permission):
        raise Forbidden("Missing permission", permission=permission.value)
    stmt = scope(select(Document).where(Document.id == document_id), principal)
    if for_update:
        stmt = stmt.with_for_update()
    document = session.scalar(stmt)
    if document is None:
        raise NotFound("Document not found")
    return document


def require(principal: Principal, permission: Permission) -> None:
    if not principal.has(permission):
        raise Forbidden("Missing permission", permission=permission.value)
