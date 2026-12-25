"""Model registry governance: quality gates, promotion, rollback, integrity."""

from __future__ import annotations

import json
import shutil
import threading
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from app.audit.service import SYSTEM
from app.core.errors import Conflict
from app.documents.models import Document
from app.mlops import service as registry
from app.mlops.models import ModelVersion
from tests.integration.helpers import process, queued_again, run_ocr, upload, worker_runs

pytestmark = pytest.mark.integration


GATES = json.loads(Path("ml/training/quality_gates.json").read_text())


def _results(names_and_gates, **actuals) -> list[dict]:
    """Recorded results meeting each gate exactly, except the `actuals` given."""
    return [{**g, "name": name, "actual": actuals.get(name, g["value"]), "passed": True}
            for name, g in names_and_gates]


def _package(src, tmp_path, version: str, passed: bool, dataset_version: str | None = None,
             results: list[dict] | None = None):
    dst = tmp_path / version
    shutil.copytree(src, dst)
    meta = json.loads((dst / "metadata.json").read_text())
    meta["version"] = version
    if dataset_version:
        meta["dataset_version"] = dataset_version
    if results is None:
        results = _results([(g["name"], g) for g in GATES["gates"]],
                           **({} if passed else {"test_min_class_recall": 0.5}))
    meta["quality_gates"] = {"passed": passed, "failed": [] if passed else ["test_min_class_recall"],
                             "results": results}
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
    assert r.json()["details"]["failed"] == ["test_min_class_recall", "package_verdict"]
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


def test_a_package_gated_before_the_newer_gates_is_refused(client, auth, session, storage,
                                                          model_package, tmp_path):
    """Like the published 1.2.1: trained on CUAD and FATURA, it recorded the synthetic and
    source gates and passed them, but has no result for gates added since."""
    names = [(g["name"], g) for g in GATES["gates"]] + [
        (f"{s}_{g['name']}", g) for s in ("cuad", "fatura") for g in GATES["source_gates"]]
    pkg = _package(model_package, tmp_path, "8.0.0", True,
                   dataset_version="synthetic-1.1.0-s42-ac3c4a39eb+cuad+fatura-5c7d255252",
                   results=_results(names))
    mv = registry.register_package(session, storage, SYSTEM, pkg)
    session.commit()

    shown = client.get(f"/api/v1/models/{mv.id}", headers=auth("reviewer")).json()["quality_gates"]
    assert shown["recorded_passed"] and not shown["passed"]
    r = client.post(f"/api/v1/models/{mv.id}/promote", headers=auth("admin"))
    assert r.status_code == 409
    assert set(r.json()["details"]["failed"]) == {
        "us-medical-forms_test_auto_accepted_wrong", "us-application-forms_test_auto_accepted_wrong",
        "letters_test_auto_accepted_wrong", "left_out_layouts_auto_accepted_wrong"}
    assert registry.get_production(session) is None


def test_rollback_to_a_version_that_fails_the_current_gates_is_refused(client, auth, versions, session):
    for v in ("1.0.0", "1.1.0"):
        assert client.post(f"/api/v1/models/{versions[v].id}/promote", headers=auth("admin")).status_code == 200
    # As if a gate had been tightened since 1.0.0 was in production.
    old = session.get(ModelVersion, versions["1.0.0"].id)
    old.quality_gates = {**old.quality_gates, "results": [
        {**r, "actual": 0.5} if r["name"] == "test_min_class_recall" else r
        for r in old.quality_gates["results"]]}
    session.commit()

    r = client.post("/api/v1/models/rollback/document-classifier", headers=auth("admin"))
    assert r.status_code == 409 and r.json()["details"]["failed"] == ["test_min_class_recall"]
    session.expire_all()
    assert registry.get_production(session).version == "1.1.0"
    refused = session.scalar(select(AuditEvent).where(AuditEvent.action == "model.rollback_refused"))
    assert refused.outcome == "denied"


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


def test_tampered_metadata_is_not_loaded(session, storage, versions):
    from workers.inference.engine import ModelCache, ModelIntegrityError

    mv = versions["1.0.0"]
    assert mv.metadata_sha256 is not None
    storage.put(storage.buckets.models, mv.metadata_key, b'{"environment": {}}', "application/json")
    with pytest.raises(ModelIntegrityError, match="metadata hash mismatch"):
        ModelCache().get(mv, storage)


def test_a_version_registered_before_metadata_hashes_gets_one_and_only_then_loads(
        session, storage, model_package, tmp_path, versions):
    """Migration 0014 left older versions without a metadata hash: the worker refuses them until
    `make up` records the hash of the stored file (app.cli record-model-hashes)."""
    from workers.inference.engine import ModelCache, ModelIntegrityError

    mv = versions["1.0.0"]
    expected = mv.metadata_sha256
    mv.metadata_sha256 = None
    session.commit()
    with pytest.raises(ModelIntegrityError, match="no metadata hash"):
        ModelCache().get(mv, storage)

    assert registry.record_metadata_hashes(session, storage, SYSTEM) == [mv]
    session.commit()
    assert mv.metadata_sha256 == expected
    event = session.scalar(select(AuditEvent).where(AuditEvent.action == "model.metadata_hash_recorded"))
    assert event.resource_id == str(mv.id) and event.details["metadata_sha256"] == expected
    assert ModelCache().get(mv, storage).version == "1.0.0"
    assert registry.record_metadata_hashes(session, storage, SYSTEM) == []


def test_the_registry_shows_which_rules_a_version_was_measured_with(
        client, auth, session, storage, production_model, monkeypatch):
    """The rules come with the worker, so a promotion or rollback doesn't change them (ADR 0006)."""
    from ml.extraction.extractor import EXTRACTOR_VERSION

    def shown() -> tuple:
        [m] = client.get("/api/v1/models", headers=auth("admin")).json()
        return m["extractor_version"], m["extractor_in_use"]

    assert shown() == (EXTRACTOR_VERSION, None)  # no document yet
    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    monkeypatch.setattr("ml.extraction.extractor.RuleBasedExtractor.version", "rules-99.0.0")
    process(r["run_id"])
    assert shown() == (EXTRACTOR_VERSION, "rules-99.0.0")

    # A version registered before migration 0018: filled in from its stored, unchanged metadata.
    production_model.extractor_version = None
    session.commit()
    assert registry.record_extractor_versions(session, storage) == [production_model]
    session.commit()
    assert shown()[0] == EXTRACTOR_VERSION
    production_model.extractor_version = None
    session.commit()
    storage.put(storage.buckets.models, production_model.metadata_key, b"{}", "application/json")
    assert registry.record_extractor_versions(session, storage) == []


def test_registering_again_records_a_missing_metadata_hash_and_refuses_other_metadata(
        session, storage, model_package, tmp_path, versions):
    mv = versions["1.1.0"]
    expected = mv.metadata_sha256
    mv.metadata_sha256 = None
    session.commit()
    package = tmp_path / "1.1.0"  # what the fixture registered
    assert registry.register_package(session, storage, SYSTEM, package).metadata_sha256 == expected

    mv.metadata_sha256 = None
    session.commit()
    meta = json.loads((package / "metadata.json").read_text())
    (package / "metadata.json").write_text(json.dumps({**meta, "seed": -1}))
    with pytest.raises(Conflict):
        registry.register_package(session, storage, SYSTEM, package)


def _with_environment(session, storage, model_package, tmp_path, version, environment):
    pkg = _package(model_package, tmp_path, version, True)
    meta = json.loads((pkg / "metadata.json").read_text())
    if environment is None:
        meta.pop("environment", None)
    else:
        meta["environment"] = environment
    (pkg / "metadata.json").write_text(json.dumps(meta))
    mv = registry.register_package(session, storage, SYSTEM, pkg)
    session.commit()
    return mv


@pytest.mark.parametrize("environment", [
    {"scikit_learn": "0.0.1", "numpy": "0.0.1"},  # trained under other library versions
    {},  # empty environment dict must fail closed
    None,  # nothing recorded, so nothing can be checked
])
def test_model_from_another_environment_is_not_loaded(session, storage, model_package, tmp_path,
                                                       environment):
    from workers.common import classify_error
    from workers.inference.engine import ModelCache, ModelEnvironmentMismatch

    mv = _with_environment(session, storage, model_package, tmp_path, "9.0.0", environment)
    with pytest.raises(ModelEnvironmentMismatch) as exc:
        ModelCache().get(mv, storage)
    retryable, message = classify_error(exc.value)
    assert not retryable  # a retry can't fix it; the run fails with the reason
    assert "refusing to load" in message


def test_model_recording_only_some_libraries_still_loads(session, storage, model_package, tmp_path):
    """Packages before 1.1.0 recorded scikit-learn and numpy only."""
    from ml.environment import current
    from workers.inference.engine import ModelCache

    env = current()
    mv = _with_environment(session, storage, model_package, tmp_path, "9.1.0",
                           {"scikit_learn": env["scikit_learn"], "numpy": env["numpy"]})
    assert ModelCache().get(mv, storage).version == "9.1.0"


def test_inference_without_production_model_is_retryable(client, auth, session, monkeypatch):
    """As before the first model is promoted: the stage is tried again, not given up."""
    from workers.inference import tasks

    r = upload(client, auth("finance"), "invoice-digital.pdf").json()
    run_ocr(r["run_id"])
    assert worker_runs(tasks.JOB, r["run_id"]) == "retry_scheduled"
    assert queued_again(session, r["run_id"], "inference")
    assert session.get(Document, uuid.UUID(r["document"]["id"])).status == "OCR_COMPLETED"


def test_two_promotions_at_once_leave_one_version_in_production(api_sessions, versions, session):
    start, problems = threading.Barrier(2), []

    def promote(version):
        with api_sessions() as s:
            start.wait()
            try:
                registry.promote(s, SYSTEM, versions[version].id)
                s.commit()
            except Exception as exc:
                problems.append(exc)

    threads = [threading.Thread(target=promote, args=(v,)) for v in ("1.0.0", "1.1.0")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert problems == []
    session.expire_all()
    stages = sorted(session.get(ModelVersion, versions[v].id).stage for v in ("1.0.0", "1.1.0"))
    assert stages == ["archived", "production"]


@pytest.mark.parametrize("recorded", [{"passed": True, "results": [1]}, {"passed": True, "results": 5}, [1]])
def test_a_version_whose_recorded_gates_are_damaged_is_refused(session, versions, recorded):
    mv = versions["1.0.0"]
    mv.quality_gates = recorded
    assert registry.gate_status(mv)["passed"] is False
