"""Application configuration.

All configuration comes from environment variables (optionally a `.env` file).
Required values are validated at startup so that a misconfigured deployment fails
fast instead of failing on the first request.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Seconds between the soft time limit (raises in the task) and the hard limit (the child
# process is killed by workers/runner.py).
TASK_KILL_GRACE_SECONDS = 60

DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"  # noqa: S105 - dev/test only
DEV_S3_SECRET = "aurora-dev-secret"  # noqa: S105 - dev/test only
INSECURE_PLACEHOLDERS = {"", "change-me", "changeme", "secret", "password", "minioadmin"}


# What AURORA itself decides in a request to the language model.
LLM_FIXED_OPTIONS = {"model", "messages", "stream", "tools", "tool_choice", "functions", "n"}


def is_this_computer(url: str) -> bool:
    """The address is on the machine AURORA runs on. `host.docker.internal` is Docker's name for it."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return host in {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


def is_safe_url(url: str) -> bool:
    """HTTPS, or HTTP to this machine: passwords, codes and secrets travel there."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return False
    local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
    return bool(host) and (parts.scheme == "https" or (parts.scheme == "http" and local))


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
    # Only used while a language model is connected (below).
    suggestions_db_role: str = "aurora_suggestions"
    suggestions_db_password: str | None = None
    # Read-only, for backups (docs/operations.md).
    backup_db_role: str = "aurora_backup"
    backup_db_password: str | None = None

    # --- Object storage (S3-compatible) -------------------------------------
    # False for a service that has no access to it, and so no key.
    object_storage: bool = True
    s3_endpoint_url: str | None = "https://localhost:9000"
    s3_region: str = "us-east-1"
    s3_access_key: str = "aurora"
    s3_secret_key: str = DEV_S3_SECRET  # rejected in demo/production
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
    # Signing in with a company account (OpenID Connect, docs/security.md). Off
    # without an issuer. check_sign_in() says what else is needed.
    oidc_issuer: str = ""  # exactly as the provider writes it, for example https://login.example/realms/a
    oidc_client_id: str = ""
    oidc_client_secret: str = ""  # only the API gets it
    oidc_redirect_url: str = ""  # AURORA's own address for the way back: https://<host>/signed-in
    oidc_subject_claim: str = "sub"  # the claim with the person's permanent id (Entra ID: oid)
    oidc_required_acr: str = ""  # refuse sign-ins whose `acr` is another one, for a second factor
    # Who may still use an AURORA password: all | admins | none. Nobody who has connected a
    # company account may, while company sign-in is on.
    password_sign_in: Literal["all", "admins", "none"] = "all"  # noqa: S105 - not a password
    # Comma-separated list of allowed browser origins.
    cors_origins: str = "http://localhost:5173,https://localhost:8443"

    # Comma-separated servers whose certificates /metrics reports on (core/certificates.py).
    certificate_addresses: str = ""

    # --- Upload validation ---------------------------------------------------
    max_upload_bytes: int = 15 * 1024 * 1024
    max_pdf_pages: int = 30
    max_image_pixels: int = 40_000_000

    # --- Processing ----------------------------------------------------------
    stage_max_attempts: int = 3
    stage_lease_seconds: int = 300
    # Upper bound on one stage attempt. Workers renew their lease while running, but
    # stop renewing after this long, so a hung attempt (one that survives the
    # worker's time limits) is recovered by the reconciler instead of holding forever.
    stage_max_runtime_seconds: int = 900
    ocr_timeout_seconds: int = 120  # one Tesseract call (one page)
    # Budget for a whole OCR task (all pages). Enforced by the worker runner (workers/runner.py):
    # a soft limit raises inside the task (retry path), and the child process is killed after
    # the grace period if it does not react. Must end before stage_max_runtime_seconds.
    ocr_task_timeout_seconds: int = 600
    # Budget for one inference task; enforced like the OCR budget above.
    inference_timeout_seconds: int = 60
    # Processes per worker container, each taking one stage at a time.
    ocr_concurrency: int = Field(default=2, ge=1)
    inference_concurrency: int = Field(default=2, ge=1)
    # A worker is woken by a notification when a stage becomes ready, and looks anyway this
    # often, in case one was missed (a restart, a dropped connection).
    queue_poll_seconds: float = Field(default=5.0, gt=0, le=60)
    ocr_render_dpi: int = 200
    # Tesseract language(s), as ml.preprocessing.ocr.DEFAULT_LANGUAGE: Swedish data reads å, ä
    # and ö, which English data drops (ADR 0004). The OCR image has both.
    ocr_language: str = "eng+swe"
    # Scanned pages are read a second time with this language data, and a person's name that
    # reads differently gets a warning (docs/ai-ml.md).
    # Empty: no second reading.
    ocr_second_language: str = "swe"
    # A scan can bring a text of its own that nobody sees. Such a page is also read from its
    # picture, and a value that differs there gets a warning (docs/ai-ml.md).
    ocr_check_text_layers: bool = True
    stuck_run_minutes: int = 10
    # How long a stage waits for unreachable object storage before its document fails. These
    # attempts don't count towards stage_max_attempts. 0: they count like any other error.
    storage_outage_wait_minutes: int = Field(default=60, ge=0)

    # --- Human review routing -----------------------------------------------
    # When unset, thresholds selected during model evaluation (stored with the
    # model version) are used. Setting these overrides the model defaults.
    classification_threshold_override: float | None = None
    field_threshold_override: float | None = None
    # What the operator knows about the documents: "day-first" ends the question whether 03/04/2026
    # is in March or April, except on a document that shows a month-first date. Only for
    # installations that receive no month-first documents: those would be read wrongly, unflagged.
    date_order: Literal["unknown", "day-first"] = "unknown"
    # The names of the organisation AURORA works for, separated by semicolons. A supplier with one of
    # them gets a warning: on an invoice that was received, it is the customer.
    own_names: str = ""
    # AI governance: approval always requires a human by default. Enabling this
    # lets results with no review reasons be approved by the system actor.
    auto_approve_straight_through: bool = False

    # --- Suggestions from a language model (ADR 0018, docs/ai-ml.md) ---------
    # Off without an address. check_language_model() says what else is needed.
    llm_url: str = ""  # with the version: http://host.docker.internal:11434/v1
    llm_model: str = ""
    llm_api_key: str = Field(default="", repr=False)  # only the suggestions worker gets it
    # The address isn't on this computer: whole document texts then leave it.
    llm_external: bool = False
    # Whose documents may be sent: access groups separated by commas, or * for all.
    llm_groups: str = ""
    llm_style: Literal["general", "nuextract"] = "general"
    # More options for each request, as JSON: {"temperature": 0, "max_tokens": 1024}. Services
    # refuse different ones, so by default none is sent.
    llm_options: str = ""
    llm_timeout_seconds: int = Field(default=120, ge=10, le=600)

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
    def passwords_for_everyone(self) -> bool:
        return self.password_sign_in == "all"  # noqa: S105 - not a password

    @property
    def passwords_for_nobody(self) -> bool:
        return self.password_sign_in == "none"  # noqa: S105 - not a password

    def check_sign_in(self) -> None:
        """Raises when signing in can't work as set up. For the API: the workers lack the secrets."""
        self.signing_secret()
        if not self.oidc_issuer:
            if not self.passwords_for_everyone:
                raise RuntimeError("AURORA_PASSWORD_SIGN_IN limits passwords, so it needs AURORA_OIDC_ISSUER")
            return
        missing = [f"AURORA_{name.upper()}" for name in (
            "oidc_client_id", "oidc_client_secret", "oidc_redirect_url") if not getattr(self, name)]
        if missing:
            raise RuntimeError(f"AURORA_OIDC_ISSUER is set, so {', '.join(missing)} must be set too")
        if "change-me" in self.oidc_client_secret.lower():
            raise RuntimeError("AURORA_OIDC_CLIENT_SECRET still contains the CHANGE-ME placeholder")
        for name in ("oidc_issuer", "oidc_redirect_url"):
            if not is_safe_url(getattr(self, name)):
                raise RuntimeError(
                    f"AURORA_{name.upper()} must start with https:// (http:// only for localhost)")

    @property
    def own_name_list(self) -> list[str]:
        return [v.strip() for v in self.own_names.split(";") if v.strip()]

    @property
    def llm_group_list(self) -> list[str]:
        return [v.strip() for v in self.llm_groups.split(",") if v.strip()]

    def llm_allows(self, access_group: str) -> bool:
        """Whether a document of this group may be sent to the language model."""
        return bool(self.llm_url) and ("*" in self.llm_group_list or access_group in self.llm_group_list)

    @property
    def llm_service(self) -> str:
        """The language model's host, for people and the audit trail."""
        return urlsplit(self.llm_url).hostname or ""

    @property
    def llm_option_values(self) -> dict:
        return json.loads(self.llm_options) if self.llm_options else {}

    def check_language_model(self) -> None:
        """Raises when a language model is connected in a way that can't work or isn't allowed. For the
        API and the suggestions worker."""
        if not self.llm_url:
            return
        missing = [name for name, value in (("AURORA_LLM_MODEL", self.llm_model),
                                            ("AURORA_LLM_GROUPS", self.llm_group_list)) if not value]
        if missing:
            raise RuntimeError(f"AURORA_LLM_URL is set, so {', '.join(missing)} must be set too")
        parts = urlsplit(self.llm_url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.query or parts.username:
            raise RuntimeError(
                "AURORA_LLM_URL must look like https://<host>/v1, without a user name or a query")
        if not is_this_computer(self.llm_url):
            if not self.llm_external:
                raise RuntimeError("AURORA_LLM_URL isn't on this computer, so documents would leave it: "
                                   "set AURORA_LLM_EXTERNAL=true if that is allowed")
            if parts.scheme != "https":
                raise RuntimeError("AURORA_LLM_URL must start with https:// (http:// only for this computer)")
        try:
            options = self.llm_option_values
        except ValueError:
            options = None
        if not isinstance(options, dict):
            raise RuntimeError('AURORA_LLM_OPTIONS must be a JSON object, for example {"temperature": 0}')
        if fixed := LLM_FIXED_OPTIONS & set(options):
            raise RuntimeError(f"AURORA_LLM_OPTIONS can't set {', '.join(sorted(fixed))}")

    @property
    def cors_origin_list(self) -> list[str]:
        return [v.strip() for v in self.cors_origins.split(",") if v.strip()]

    @property
    def certificate_address_list(self) -> list[str]:
        return [v.strip() for v in self.certificate_addresses.split(",") if v.strip()]

    @model_validator(mode="after")
    def _validate_secrets(self) -> Settings:
        strict = self.profile in {"demo", "production"}
        if not strict and not self.jwt_secret:
            self.jwt_secret = DEV_JWT_SECRET
        if strict:
            problems = []
            if self.jwt_secret and (len(self.jwt_secret) < 32 or "insecure" in self.jwt_secret):
                problems.append("AURORA_JWT_SECRET must be a random value of >= 32 characters")
            # The development default too.
            if self.object_storage and self.s3_secret_key.lower() in INSECURE_PLACEHOLDERS | {DEV_S3_SECRET}:
                problems.append("AURORA_S3_SECRET_KEY uses an insecure placeholder")
            # Whole documents travel there.
            if self.s3_endpoint_url and not is_safe_url(self.s3_endpoint_url):
                problems.append(
                    "AURORA_S3_ENDPOINT_URL must start with https:// (http:// only for localhost)")
            if self.seed_demo_users and not self.demo_password:
                problems.append("AURORA_DEMO_PASSWORD is required when seeding demo users")
            placeholders = [name for name, value in (
                ("AURORA_JWT_SECRET", self.jwt_secret),
                ("AURORA_S3_SECRET_KEY", self.s3_secret_key),
                ("AURORA_DEMO_PASSWORD", self.demo_password or ""),
                ("AURORA_API_DB_PASSWORD", self.api_db_password or ""),
                ("AURORA_OCR_DB_PASSWORD", self.ocr_db_password or ""),
                ("AURORA_INFERENCE_DB_PASSWORD", self.inference_db_password or ""),
                ("AURORA_MAINTENANCE_DB_PASSWORD", self.maintenance_db_password or ""),
                ("AURORA_BACKUP_DB_PASSWORD", self.backup_db_password or ""),
                ("AURORA_SUGGESTIONS_DB_PASSWORD", self.suggestions_db_password or ""),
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
