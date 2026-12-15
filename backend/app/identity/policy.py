"""Role-based authorization policy.

This is the single place that maps roles to permissions. Document-level checks
(access groups) are layered on top in `app.documents.access`.
"""

from __future__ import annotations

import enum
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from app.audit.service import Actor
from app.identity.models import Role

_GROUP_NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,62}")


def normalize_group(name: str) -> str:
    """Groups are compared as text, so "Finance" must become the "finance" that users have."""
    return name.strip().lower()


def is_group_name(name: str) -> bool:
    return _GROUP_NAME.fullmatch(name) is not None


class Permission(enum.StrEnum):
    DOCUMENT_UPLOAD = "documents:upload"
    DOCUMENT_READ = "documents:read"
    DOCUMENT_DOWNLOAD = "documents:download"
    DOCUMENT_REVIEW = "documents:review"
    DOCUMENT_REPROCESS = "documents:reprocess"
    DOCUMENT_DELETE = "documents:delete"
    RESULTS_READ = "results:read"
    MODELS_READ = "models:read"
    MODELS_MANAGE = "models:manage"
    AUDIT_READ = "audit:read"
    USERS_MANAGE = "users:manage"
    OVERVIEW_READ = "overview:read"
    OPERATIONS_MANAGE = "operations:manage"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.ADMIN: frozenset(Permission),
    Role.REVIEWER: frozenset(
        {
            Permission.DOCUMENT_UPLOAD,
            Permission.DOCUMENT_READ,
            Permission.DOCUMENT_DOWNLOAD,
            Permission.DOCUMENT_REVIEW,
            Permission.DOCUMENT_REPROCESS,
            Permission.MODELS_READ,
            Permission.OVERVIEW_READ,
        }
    ),
    Role.READER: frozenset(
        {
            Permission.DOCUMENT_READ,
            Permission.DOCUMENT_DOWNLOAD,
            Permission.OVERVIEW_READ,
        }
    ),
    # Integration clients submit documents and fetch *approved* results only.
    Role.INTEGRATION: frozenset({Permission.DOCUMENT_UPLOAD, Permission.RESULTS_READ}),
}


@dataclass(frozen=True)
class AccessToken:
    """One session of a signed-in user. Here, because the workers load this module but not `security`."""

    id: str
    user_id: uuid.UUID
    version: int
    refused_after: datetime  # its expiry, plus the tolerance for clocks


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    email: str
    display_name: str
    role: Role
    access_groups: tuple[str, ...] = field(default_factory=tuple)
    auth_method: str = "password"  # password | api_key
    token: AccessToken | None = None  # the session of a signed-in user

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def has(self, permission: Permission) -> bool:
        return permission in ROLE_PERMISSIONS[self.role]

    def can_access_group(self, group: str) -> bool:
        return self.is_admin or group in self.access_groups

    @property
    def actor(self) -> Actor:
        kind = "integration" if self.role == Role.INTEGRATION else "user"
        return Actor(id=self.id, type=kind, label=self.email)
