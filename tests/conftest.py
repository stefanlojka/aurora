"""Test configuration.

Integration tests run against real PostgreSQL and S3-compatible storage (MinIO),
but never against the development database or buckets: a separate `aurora_test`
database is used, and `aurora-test-<run>-*` buckets that each run makes for itself and removes
at the end (tests/integration/conftest.py). Configure with
AURORA_TEST_DATABASE_URL, or let the URL be derived from AURORA_DATABASE_URL.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

# Where `make up` and `make infra` leave the certificate of AURORA's own authority.
CA = Path(__file__).resolve().parents[1] / "artifacts" / "internal-ca.pem"


def _configure_test_environment() -> None:
    from app.core.config import Settings

    url = os.environ.get("AURORA_TEST_DATABASE_URL")
    if not url:
        # Only the URL is needed: profile="test" skips the strict checks a developer's
        # demo-profile .env would otherwise apply to unrelated settings.
        base = Settings(profile="test").database_url
        url = base.rsplit("/", 1)[0] + "/aurora_test"
    os.environ["AURORA_DATABASE_URL"] = url
    os.environ["AURORA_PROFILE"] = "test"
    os.environ["AURORA_SEED_DEMO_USERS"] = "false"
    os.environ["AURORA_DB_POOL_SIZE"] = "5"
    if "AURORA_S3_ENDPOINT_URL" not in os.environ:
        if CA.exists():  # the MinIO of docker-compose.yml speaks only HTTPS
            os.environ.setdefault("AWS_CA_BUNDLE", str(CA))
        else:
            os.environ["AURORA_S3_ENDPOINT_URL"] = "http://localhost:9000"
    run = uuid.uuid4().hex[:8]  # some tests list a whole bucket: files of earlier runs make them slow
    for kind in ("originals", "derived", "models"):
        os.environ[f"AURORA_S3_BUCKET_{kind.upper()}"] = f"aurora-test-{run}-{kind}"


_configure_test_environment()
