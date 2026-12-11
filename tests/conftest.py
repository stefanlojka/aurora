"""Test configuration.

Integration tests run against real PostgreSQL and S3-compatible storage (MinIO),
but never against the development database or buckets: a separate `aurora_test`
database and `aurora-test-*` buckets are used. Configure with
AURORA_TEST_DATABASE_URL, or let the URL be derived from AURORA_DATABASE_URL.
"""

from __future__ import annotations

import os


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
    for kind in ("originals", "derived", "models"):
        os.environ[f"AURORA_S3_BUCKET_{kind.upper()}"] = f"aurora-test-{kind}"


_configure_test_environment()
