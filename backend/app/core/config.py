"""Application configuration.

All configuration comes from environment variables (optionally a `.env` file).
Required values are validated at startup so that a misconfigured deployment fails
fast instead of failing on the first request.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Seconds between Celery's soft time limit (raises in the task) and the hard limit (the
# prefork child is killed).
TASK_KILL_GRACE_SECONDS = 60

DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"  # noqa: S105 - dev/test only
INSECURE_PLACEHOLDERS = {"", "change-me", "changeme", "secret", "password", "minioadmin"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AURORA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,
    )

    # development: relaxed checks, demo seeding allowed
    # test: used by the automated test-suite
    # demo/production: strict secret validation
    profile: Literal["development", "test", "demo", "production"] = "development"
    service_name: str = "aurora-api"
    log_level: str = "INFO"

    # --- Persistence -------------------------------------------------------
    database_url: str = "postgresql+psycopg://aurora:aurora@localhost:5432/aurora"
    db_pool_size: int = 10
    db_statement_timeout_ms: int = 15_000
    # The services' least-privilege database roles (app/core/db_roles.py). Without its
    # password `ensure-db-roles` skips a role, and the service uses database_url as given.
    api_db_role: str = "aurora_api"
    api_db_password: str | None = None
    ocr_db_role: str = "aurora_ocr"
    ocr_db_password: str | None = None
    inference_db_role: str = "aurora_inference"
    inference_db_password: str | None = None
    maintenance_db_role: str = "aurora_maintenance"
    maintenance_db_password: str | None = None
    # Read-only, for backups (docs/operations/backups.md).
    backup_db_role: str = "aurora_backup"
    backup_db_password: str | None = None

    # --- Queue ---------------------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"

    # --- Object storage (S3-compatible) -------------------------------------
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_access_key: str = "aurora"
    s3_secret_key: str = "aurora-dev-secret"  # noqa: S105 - dev default; rejected in demo/production
    s3_bucket_originals: str = "aurora-originals"
    s3_bucket_derived: str = "aurora-derived"
    s3_bucket_models: str = "aurora-models"
    s3_connect_timeout_s: float = 5.0
    s3_read_timeout_s: float = 30.0

    # --- Security ------------------------------------------------------------
    # Unset in demo/production means this process holds no signing secret (the workers):
    # anything that signs or checks a token then fails (signing_secret()). Development and
    # test fall back to DEV_JWT_SECRET.
    jwt_secret: str = ""
    jwt_issuer: str = "aurora"
    jwt_audience: str = "aurora-api"
    access_token_ttl_minutes: int = 60
    # Login throttling (ADR 0008): this many failed sign-ins within the window lock the
    # account, or the client address, for the lockout period. 0 turns a limit off.
    login_max_failures_per_account: int = 5
    login_max_failures_per_address: int = 20
    login_failure_window_minutes: int = 15
    login_lockout_minutes: int = 15
    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    # --- Upload validation ---------------------------------------------------
    max_upload_bytes: int = 15 * 1024 * 1024
    max_pdf_pages: int = 30
    max_image_pixels: int = 40_000_000

    # --- Processing ----------------------------------------------------------
    stage_max_attempts: int = 3
    stage_lease_seconds: int = 300
    # Upper bound on one stage attempt. Workers renew their lease while running, but
    # stop renewing after this long, so a hung attempt (one that survives the
    # Celery time limits) is recovered by the reconciler instead of holding forever.
    stage_max_runtime_seconds: int = 900
    ocr_timeout_seconds: int = 120  # one Tesseract call (one page)
    # Budget for a whole OCR task (all pages). Enforced by Celery's prefork pool: a soft
    # limit raises inside the task (retry path), and the child is killed after the grace
    # period if it does not react. Must end before stage_max_runtime_seconds.
    ocr_task_timeout_seconds: int = 600
    # Budget for one inference task; enforced like the OCR budget above.
    inference_timeout_seconds: int = 60
    ocr_render_dpi: int = 200
    # Tesseract language(s), as ml.preprocessing.ocr.DEFAULT_LANGUAGE: Swedish data reads å, ä
    # and ö, which English data drops (ADR 0004). The OCR image has both.
    ocr_language: str = "eng+swe"
    stuck_run_minutes: int = 10
    # How long a stage waits for unreachable object storage before its document fails. These
    # attempts don't count towards stage_max_attempts. 0: they count like any other error.
    storage_outage_wait_minutes: int = Field(default=60, ge=0)

    # --- Human review routing -----------------------------------------------
    # When unset, thresholds selected during model evaluation (stored with the
    # model version) are used. Setting these overrides the model defaults.
    classification_threshold_override: float | None = None
    field_threshold_override: float | None = None
    # AI governance: approval always requires a human by default. Enabling this
    # lets results with no review reasons be approved by the system actor.
    auto_approve_straight_through: bool = False

    # --- Model registry -----------------------------------------------------
    # The quality gates a version must pass, now, before it reaches production (promotion
    # or rollback). Read as data; relative paths are from the working directory (/app in
    # the images).
    quality_gates_file: str = "ml/training/quality_gates.json"

    # --- Retention -----------------------------------------------------------
    # Documents older than this are deleted daily at 03:00 UTC by the maintenance worker
    # (app/workflows/retention.py). 0 turns automatic deletion off.
    retention_days: int = 365
    # Page images and OCR files of a run are deleted this many days after a newer run replaced
    # it, daily at 03:30 UTC; the original and the run's records stay. 0 keeps them.
    old_run_files_days: int = 30

    # --- Demo ----------------------------------------------------------------
    seed_demo_users: bool = False
    demo_password: str | None = None

    def signing_secret(self) -> str:
        """The JWT secret; raises in a process that was deliberately given none."""
        if not self.jwt_secret:
            raise RuntimeError("AURORA_JWT_SECRET is not set: this process can't sign or check tokens")
        return self.jwt_secret

    @property
    def cors_origin_list(self) -> list[str]:
        return [v.strip() for v in self.cors_origins.split(",") if v.strip()]

    @model_validator(mode="after")
    def _validate_secrets(self) -> Settings:
        strict = self.profile in {"demo", "production"}
        if not strict and not self.jwt_secret:
            self.jwt_secret = DEV_JWT_SECRET
        if strict:
            problems = []
            if self.jwt_secret and (len(self.jwt_secret) < 32 or "insecure" in self.jwt_secret):
                problems.append("AURORA_JWT_SECRET must be a random value of >= 32 characters")
            if self.s3_secret_key.lower() in INSECURE_PLACEHOLDERS:
                problems.append("AURORA_S3_SECRET_KEY uses an insecure placeholder")
            redis_password = urlsplit(self.redis_url).password or ""
            if len(redis_password) < 16:
                problems.append("AURORA_REDIS_URL must carry a Redis password of >= 16 characters "
                                "(redis://<user>:<password>@host:6379/0; see .env.example)")
            if self.seed_demo_users and not self.demo_password:
                problems.append("AURORA_DEMO_PASSWORD is required when seeding demo users")
            placeholders = [name for name, value in (
                ("AURORA_JWT_SECRET", self.jwt_secret),
                ("AURORA_S3_SECRET_KEY", self.s3_secret_key),
                ("AURORA_DEMO_PASSWORD", self.demo_password or ""),
                ("the password in AURORA_REDIS_URL", urlsplit(self.redis_url).password or ""),
                ("AURORA_API_DB_PASSWORD", self.api_db_password or ""),
                ("AURORA_OCR_DB_PASSWORD", self.ocr_db_password or ""),
                ("AURORA_INFERENCE_DB_PASSWORD", self.inference_db_password or ""),
                ("AURORA_MAINTENANCE_DB_PASSWORD", self.maintenance_db_password or ""),
                ("AURORA_BACKUP_DB_PASSWORD", self.backup_db_password or ""),
            ) if "change-me" in value.lower()]
            if placeholders:
                names = ", ".join(placeholders)
                problems.append(f"{names} still contain the CHANGE-ME placeholder "
                                "(scripts/init-env.sh generates random secrets)")
            if problems:
                raise ValueError("; ".join(problems))
        for env_name, soft_limit in (
            ("AURORA_OCR_TASK_TIMEOUT_SECONDS", self.ocr_task_timeout_seconds),
            ("AURORA_INFERENCE_TIMEOUT_SECONDS", self.inference_timeout_seconds),
        ):
            kill_at = soft_limit + TASK_KILL_GRACE_SECONDS
            if kill_at >= self.stage_max_runtime_seconds:
                raise ValueError(
                    f"tasks limited by {env_name} are killed after {kill_at}s "
                    f"({env_name} + {TASK_KILL_GRACE_SECONDS}s) but the stage lease stops "
                    f"renewing at {self.stage_max_runtime_seconds}s "
                    "(AURORA_STAGE_MAX_RUNTIME_SECONDS); the kill must come first"
                )
        if self.retention_days < 0:
            raise ValueError("AURORA_RETENTION_DAYS must be >= 0 (0 turns automatic deletion off)")
        if self.old_run_files_days < 0:
            raise ValueError("AURORA_OLD_RUN_FILES_DAYS must be >= 0 (0 keeps the files)")
        if self.profile == "production" and self.seed_demo_users:
            raise ValueError("Demo users must not be seeded in the production profile")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
