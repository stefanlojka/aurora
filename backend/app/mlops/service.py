"""Model registry: registration, quality-gated promotion and rollback."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.audit.service import Actor
from app.core.config import get_settings
from app.core.db import utcnow
from app.core.errors import Conflict, InvalidState, NotFound
from app.core.storage import ObjectStorage
from app.mlops import gates
from app.mlops.models import ModelVersion

log = logging.getLogger(__name__)

CLASSIFIER_NAME = "document-classifier"


def record_metadata_hashes(session: Session, storage: ObjectStorage, actor: Actor) -> list[ModelVersion]:
    """Record the SHA-256 of the stored metadata.json of every version that has none.

    Versions registered before migration 0014 have no recorded hash, and a worker refuses to
    load a model without one. The hash is taken of the file as it is stored now (trust on first
    use), and each recording is audited. `scripts/bootstrap.sh` runs this at every `make up`.
    """
    missing = list(session.scalars(
        select(ModelVersion).where(ModelVersion.metadata_sha256.is_(None)).order_by(ModelVersion.created_at)
    ))
    for mv in missing:
        _record_metadata_hash(session, storage, actor, mv)
    return missing


def _record_metadata_hash(session: Session, storage: ObjectStorage, actor: Actor, mv: ModelVersion) -> None:
    mv.metadata_sha256 = hashlib.sha256(storage.get(storage.buckets.models, mv.metadata_key)).hexdigest()
    audit.record(
        session, actor, "model.metadata_hash_recorded", "model_version", mv.id,
        details={"name": mv.name, "version": mv.version, "metadata_sha256": mv.metadata_sha256},
    )


def record_extractor_versions(session: Session, storage: ObjectStorage) -> list[ModelVersion]:
    """Copy the rules version from the stored metadata.json of versions registered before
    migration 0018, if the file is still the recorded one."""
    changed = []
    for mv in session.scalars(select(ModelVersion).where(ModelVersion.extractor_version.is_(None))
                              .order_by(ModelVersion.created_at)):
        blob = storage.get(storage.buckets.models, mv.metadata_key)
        if hashlib.sha256(blob).hexdigest() != mv.metadata_sha256:
            log.error("metadata.json of %s isn't the recorded file", mv.version)
            continue
        mv.extractor_version = json.loads(blob).get("extractor_version")
        if mv.extractor_version:
            changed.append(mv)
    return changed


def list_versions(session: Session, name: str | None = None) -> list[ModelVersion]:
    stmt = select(ModelVersion).order_by(ModelVersion.created_at.desc())
    if name:
        stmt = stmt.where(ModelVersion.name == name)
    return list(session.scalars(stmt))


def get_version(session: Session, version_id: uuid.UUID) -> ModelVersion:
    mv = session.get(ModelVersion, version_id)
    if not mv:
        raise NotFound("Model version not found")
    return mv


def get_production(session: Session, name: str = CLASSIFIER_NAME) -> ModelVersion | None:
    return session.scalar(
        select(ModelVersion).where(ModelVersion.name == name, ModelVersion.stage == "production")
    )


def register_package(
    session: Session, storage: ObjectStorage, actor: Actor, package_dir: Path
) -> ModelVersion:
    """Register a model package produced by `ml.training` (model.joblib + metadata.json).

    The registry only reads the metadata and stores bytes; it does not import the
    ML library, keeping the business application independent of it.
    """
    metadata_bytes = (package_dir / "metadata.json").read_bytes()
    metadata = json.loads(metadata_bytes)
    metadata_digest = hashlib.sha256(metadata_bytes).hexdigest()
    artifact = (package_dir / "model.joblib").read_bytes()
    digest = hashlib.sha256(artifact).hexdigest()
    name, version = metadata["name"], metadata["version"]

    def _check_existing(existing: ModelVersion) -> ModelVersion:
        if existing.metadata_sha256 is None:
            _record_metadata_hash(session, storage, actor, existing)
        if existing.artifact_sha256 != digest or existing.metadata_sha256 != metadata_digest:
            raise Conflict(f"{name}:{version} is already registered with different content")
        return existing

    existing = session.scalar(
        select(ModelVersion).where(ModelVersion.name == name, ModelVersion.version == version)
    )
    if existing:
        return _check_existing(existing)
    prefix = f"{name}/{version}"
    report = package_dir / "evaluation_report.md"
    mv = ModelVersion(
        name=name,
        version=version,
        stage="candidate",
        algorithm=metadata["algorithm"],
        artifact_key=f"{prefix}/model.joblib",
        artifact_sha256=digest,
        metadata_sha256=metadata_digest,
        dataset_version=metadata["dataset_version"],
        extractor_version=metadata.get("extractor_version"),
        metrics=metadata.get("metrics", {}),
        thresholds=metadata.get("thresholds", {}),
        quality_gates=metadata.get("quality_gates", {}),
        report_markdown=report.read_text() if report.exists() else None,
        training_run_id=metadata.get("mlflow_run_id"),
    )
    # Claim (name, version) in the database before writing to storage so a concurrent
    # registration with different bytes cannot overwrite the winning version's objects.
    try:
        with session.begin_nested():
            session.add(mv)
            session.flush()
    except IntegrityError as exc:
        winner = session.scalar(
            select(ModelVersion).where(ModelVersion.name == name, ModelVersion.version == version)
        )
        if winner:
            return _check_existing(winner)
        raise Conflict(f"{name}:{version} could not be registered") from exc
    storage.put(storage.buckets.models, f"{prefix}/model.joblib", artifact, immutable=False)
    storage.put(storage.buckets.models, f"{prefix}/metadata.json", metadata_bytes, "application/json")
    audit.record(
        session,
        actor,
        "model.registered",
        "model_version",
        mv.id,
        details={"name": name, "version": version, "sha256": digest, "metadata_sha256": metadata_digest},
    )
    return mv


def gate_status(mv: ModelVersion) -> dict:
    """The version's gates as they stand now: its recorded measurements against the current
    gates file (`gates.recheck`). If the file can't be read, nothing passes."""
    path = Path(get_settings().quality_gates_file)
    try:
        spec, digest = gates.load_spec(path)
        return gates.recheck(mv.quality_gates or {}, mv.dataset_version, spec, digest)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.error("quality gates of %s can't be checked against %s: %r", mv.version, path, exc)
        return {"passed": False, "failed": ["gates_file_unreadable"], "results": [],
                "recorded_passed": _recorded_verdict(mv)}


def _recorded_verdict(mv: ModelVersion) -> bool:
    return isinstance(mv.quality_gates, dict) and bool(mv.quality_gates.get("passed"))


def _lock_versions(session: Session, name: str) -> None:
    """One promotion or rollback of a model at a time. Reads the versions afresh."""
    session.execute(select(ModelVersion).where(ModelVersion.name == name).order_by(ModelVersion.id)
                    .with_for_update().execution_options(populate_existing=True))


def _require_gates(session: Session, actor: Actor, mv: ModelVersion, action: str) -> dict:
    """Refuse (and audit) a version that fails the current gates."""
    status = gate_status(mv)
    if not status["passed"]:
        audit.record(
            session,
            actor,
            f"model.{action}_refused",
            "model_version",
            mv.id,
            outcome="denied",
            details={"failed_gates": status["failed"],
                     "gates_file_sha256": status.get("gates_file_sha256")},
        )
        session.commit()
        raise InvalidState(
            "Model version does not pass the current quality gates", failed=status["failed"]
        )
    return status


def promote(session: Session, actor: Actor, version_id: uuid.UUID) -> ModelVersion:
    mv = get_version(session, version_id)
    _lock_versions(session, mv.name)
    if mv.stage == "production":
        return mv
    status = _require_gates(session, actor, mv, "promotion")
    current = get_production(session, mv.name)
    if current:
        current.stage = "archived"
        session.flush()
    mv.stage = "production"
    mv.promoted_at = utcnow()
    mv.promoted_by = actor.label
    audit.record(
        session,
        actor,
        "model.promoted",
        "model_version",
        mv.id,
        details={
            "name": mv.name,
            "version": mv.version,
            "previous_version": current.version if current else None,
            "gates_file_sha256": status["gates_file_sha256"],
            "extractor_version": mv.extractor_version,
        },
    )
    return mv


def rollback(session: Session, actor: Actor, name: str) -> ModelVersion:
    """Re-activate the most recently promoted archived version."""
    _lock_versions(session, name)
    current = get_production(session, name)
    previous = session.scalar(
        select(ModelVersion)
        .where(
            ModelVersion.name == name,
            ModelVersion.stage == "archived",
            ModelVersion.promoted_at.is_not(None),
        )
        .order_by(ModelVersion.promoted_at.desc())
        .limit(1)
    )
    if not previous:
        raise InvalidState("There is no previous production version to roll back to")
    # A version that was in production once may fail gates added since.
    status = _require_gates(session, actor, previous, "rollback")
    if current:
        # Not "archived": a rolled-back version must not be picked by the next rollback.
        current.stage = "rolled_back"
        session.flush()
    previous.stage = "production"
    audit.record(
        session,
        actor,
        "model.rolled_back",
        "model_version",
        previous.id,
        details={
            "name": name,
            "to_version": previous.version,
            "from_version": current.version if current else None,
            "gates_file_sha256": status["gates_file_sha256"],
            "extractor_version": previous.extractor_version,
        },
    )
    return previous
