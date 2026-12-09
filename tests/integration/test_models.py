"""Model registry governance: quality gates, promotion, rollback, integrity."""

from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from app.audit.service import SYSTEM
from app.mlops import service as registry
from app.mlops.models import ModelVersion

pytestmark = pytest.mark.integration


def _package(src, tmp_path, version: str, passed: bool):
    dst = tmp_path / version
    shutil.copytree(src, dst)
    meta = json.loads((dst / "metadata.json").read_text())
    meta["version"] = version
    meta["quality_gates"] = {"passed": passed, "failed": [] if passed else ["test_min_class_recall"]}
    (dst / "metadata.json").write_text(json.dumps(meta))
    return dst


@pytest.fixture
def versions(session, storage, model_package, tmp_path):
    out = {}
    for version, passed in (("1.0.0", True), ("1.1.0", True), ("2.0.0-bad", False)):
        out[version] = registry.register_package(session, storage, SYSTEM,
                                                 _package(model_package, tmp_path, version, passed))
    session.commit()
    return out


def test_registration_is_idempotent_and_content_addressed(session, storage, model_package, tmp_path, versions):
    again = registry.register_package(session, storage, SYSTEM, _package(model_package, tmp_path, "1.0.0-b", True))
    assert again.artifact_sha256 == versions["1.0.0"].artifact_sha256
    same = registry.register_package(session, storage, SYSTEM, tmp_path / "1.0.0")
    assert same.id == versions["1.0.0"].id


def test_promotion_requires_passing_gates(client, auth, versions, session):
    bad = versions["2.0.0-bad"]
    r = client.post(f"/api/v1/models/{bad.id}/promote", headers=auth("admin"))
    assert r.status_code == 409
    assert r.json()["details"]["failed"] == ["test_min_class_recall"]
    refused = session.scalar(select(AuditEvent).where(AuditEvent.action == "model.promotion_refused"))
    assert refused.outcome == "denied"
    assert client.post(f"/api/v1/models/{versions['1.0.0'].id}/promote", headers=auth("reviewer")).status_code == 403


def test_promote_and_rollback(client, auth, versions, session):
    for v in ("1.0.0", "1.1.0"):
        assert client.post(f"/api/v1/models/{versions[v].id}/promote", headers=auth("admin")).status_code == 200
    session.expire_all()
    assert registry.get_production(session).version == "1.1.0"
    assert len(session.scalars(select(ModelVersion).where(ModelVersion.stage == "production")).all()) == 1

    r = client.post("/api/v1/models/rollback/document-classifier", headers=auth("admin"))
    assert r.status_code == 200 and r.json()["version"] == "1.0.0"
    session.expire_all()
    assert session.get(ModelVersion, versions["1.1.0"].id).stage == "rolled_back"
    # A second rollback must not flip back to the version that was just rolled back.
    assert client.post("/api/v1/models/rollback/document-classifier", headers=auth("admin")).status_code == 409


def test_model_details_expose_evidence(client, auth, versions):
    detail = client.get(f"/api/v1/models/{versions['1.0.0'].id}", headers=auth("reviewer")).json()
    assert detail["report_markdown"].startswith("#")
    assert "test_macro_f1" in detail["metrics"]
    assert detail["dataset_version"].startswith("synthetic-")


def test_tampered_artifact_is_not_loaded(session, storage, versions):
    from workers.inference.engine import ModelCache, ModelIntegrityError

    mv = versions["1.0.0"]
    storage.put(storage.buckets.models, mv.artifact_key, b"not the registered model")
    with pytest.raises(ModelIntegrityError):
        ModelCache().get(mv, storage)


def test_inference_without_production_model_is_retryable(client, auth, dispatcher, session):
    from workers.common import classify_error
    from workers.inference.engine import ModelUnavailable

    assert classify_error(ModelUnavailable("none")) == (True, "none")
