from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, new_id


class Role(enum.StrEnum):
    ADMIN = "admin"
    REVIEWER = "reviewer"
    READER = "reader"
    INTEGRATION = "integration"


class User(TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("oidc_issuer", "oidc_subject"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    # Document-level authorization: a user may access documents whose
    # access_group is in this list. Administrators may access all groups.
    access_groups: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Carried in every access token as `ver`. Raising it ends all of the user's sessions
    # (signing out on all devices, an administrator's revocation, deactivation).
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # The user's company account: the provider's address and the person's permanent id there
    # (identity.oidc). Both are set or neither.
    oidc_issuer: Mapped[str | None] = mapped_column(String(255))
    oidc_subject: Mapped[str | None] = mapped_column(String(255))

    @property
    def company_account(self) -> bool:
        return self.oidc_subject is not None


class EndedSession(Base):
    """An access token whose user signed out before it expired. It is refused from then on.

    A row is needed until `expires_at`; after that the token is refused as expired.
    """

    __tablename__ = "ended_sessions"

    token_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the token's `jti`
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_ended_sessions_expires", "expires_at"),)


class LoginThrottle(Base):
    """Failed sign-ins per account or client address, and the lock they caused.

    `key` is an HMAC of the email or address (identity.throttle), so neither is stored.
    """

    __tablename__ = "login_throttle"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(10), nullable=False)  # account|address
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    failures: Mapped[int] = mapped_column(Integer, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_login_throttle_window", "window_started_at"),)


class ApiKey(TimestampMixin, Base):
    """Credentials for integration clients. Only a hash of the secret is stored."""

    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    prefix: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    key_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
