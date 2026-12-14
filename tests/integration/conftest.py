from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import dispatcher_dep, get_db, unqueued_db
from app.audit.service import SYSTEM
from app.core import db_roles
from app.core.config import get_settings
from app.core.db import Base, get_engine, get_session_factory
from app.core.storage import get_storage
from app.identity import service as identity
from app.identity.models import Role
from app.main import create_app
from app.mlops import service as registry
from app.mlops.models import ModelVersion
from tests.integration.helpers import connected_as

ROOT = Path(__file__).resolve().parents[2]
PASSWORD = "Test-password-2026"
pytestmark = pytest.mark.integration


@dataclass
class FakeDispatcher:
    """Records dispatches instead of sending them to the broker."""

    sent: list[tuple[str, str, int | None]] = field(default_factory=list)
    fail: bool = False

    def dispatch(self, task_name: str, run_id: str, countdown: int | None = None) -> None:
        if self.fail:
            raise ConnectionError("broker unavailable")
        self.sent.append((task_name, run_id, countdown))


def _plain_url(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


@pytest.fixture(scope="session")
def database() -> str:
    url = get_settings().database_url
    plain = _plain_url(url)
    db_name = plain.rsplit("/", 1)[1]
    assert db_name.endswith("_test"), "refusing to run integration tests against a non-test database"
    try:
        with psycopg.connect(plain.rsplit("/", 1)[0] + "/postgres", autocommit=True,
                             connect_timeout=3) as conn:
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
            if not exists:
                conn.execute(f'CREATE DATABASE "{db_name}"')
    except psycopg.OperationalError as exc:
        if os.environ.get("AURORA_REQUIRE_INTEGRATION"):
            raise
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")
    return url


@pytest.fixture(scope="session")
def storage(database):
    store = get_storage()
    try:
        store.ensure_buckets()
    except Exception as exc:
        if os.environ.get("AURORA_REQUIRE_INTEGRATION"):
            raise
        pytest.skip(f"object storage not reachable: {exc}")
    return store


@pytest.fixture(autouse=True)
def clean_database(database, storage):
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        # The audit table is append-only via triggers; only the test harness may reset it.
        conn.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        conn.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


@pytest.fixture
def session(database):
    s = get_session_factory()()
    yield s
    s.close()


@pytest.fixture
def dispatcher() -> FakeDispatcher:
    return FakeDispatcher()


@pytest.fixture(scope="session")
def api_sessions(database):
    """Sessions of the API's restricted role, under a name of its own: a local deployment's role
    on the same server keeps its password."""
    with connected_as(database, "aurora_api_test", db_roles.API_GRANTS) as factory:
        yield factory


@pytest.fixture
def maintenance_sessions(database):
    """Connected with exactly the rights of the maintenance worker."""
    with connected_as(database, "aurora_maintenance_test", db_roles.MAINTENANCE_GRANTS) as factory:
        yield factory


@pytest.fixture
def client(storage, dispatcher, api_sessions):
    """The API, connected to the database as its restricted role. The tests' own `session` is the
    owner's."""
    def restricted_db():
        with api_sessions() as s:  # rolls back what wasn't committed, like get_db
            yield s

    app = create_app()
    app.dependency_overrides[get_db] = restricted_db
    app.dependency_overrides[unqueued_db] = restricted_db
    app.dependency_overrides[dispatcher_dep] = lambda: dispatcher
    with TestClient(app) as c:
        yield c


USERS = {
    "admin": (Role.ADMIN, ["finance", "social-services"]),
    "reviewer": (Role.REVIEWER, ["finance", "social-services"]),
    "finance": (Role.REVIEWER, ["finance"]),
    "social": (Role.REVIEWER, ["social-services"]),
    "reader": (Role.READER, ["finance"]),
    "nogroups": (Role.REVIEWER, []),
}


@pytest.fixture
def users(session):
    created = {}
    for key, (role, groups) in USERS.items():
        created[key] = identity.create_user(
            session, SYSTEM, email=f"{key}@aurora.example", display_name=key.title(),
            role=role, access_groups=groups, password=PASSWORD,
        )
    integration_user = identity.create_user(
        session, SYSTEM, email="erp@aurora.example", display_name="ERP", role=Role.INTEGRATION,
        access_groups=["finance"], password=None,
    )
    session.flush()
    api_key = identity.create_api_key(session, SYSTEM, integration_user.id, "test")
    session.commit()
    created["integration"] = integration_user
    created["api_key"] = api_key
    return created


@pytest.fixture
def auth(client, users):
    """auth("reviewer") -> headers for that user; auth("integration") -> API key headers."""
    cache: dict[str, dict] = {}

    def headers(who: str) -> dict[str, str]:
        if who == "integration":
            return {"X-API-Key": users["api_key"]}
        if who not in cache:
            r = client.post("/api/v1/auth/token",
                            json={"email": f"{who}@aurora.example", "password": PASSWORD})
            assert r.status_code == 200, r.text
            cache[who] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return cache[who]

    return headers


# ---------------------------------------------------------------------------
# Model fixture: a small model trained once per test session
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def model_package(tmp_path_factory) -> Path:
    from ml.training.train_classifier import main

    out = tmp_path_factory.mktemp("models")
    main(["--version", "test-1", "--out", str(out), "--n-train", "400", "--n-val", "200",
          "--n-test", "200"])
    return out / "document-classifier" / "test-1"


@pytest.fixture
def production_model(session, storage, model_package) -> ModelVersion:
    mv = registry.register_package(session, storage, SYSTEM, model_package)
    # Test setup only: promotion governance is tested separately in test_models.py.
    mv.stage = "production"
    session.commit()
    return mv


def new_uuid() -> str:
    return str(uuid.uuid4())
