"""Operational commands: `python -m app.cli <command>`.

Commands are idempotent so they can run on every deployment (see scripts/bootstrap.sh).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from app.audit.service import SYSTEM
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.logging import configure_logging
from app.core.queue import CeleryDispatcher
from app.core.storage import StorageError, get_storage

log = logging.getLogger("aurora.cli")

DEMO_USERS = [
    # email, name, role, groups
    ("admin@aurora.example", "Ada Admin", "admin", ["finance", "social-services"]),
    ("reviewer@aurora.example", "Rui Reviewer", "reviewer", ["finance", "social-services"]),
    ("finance.reviewer@aurora.example", "Fia Finance", "reviewer", ["finance"]),
    ("reader@aurora.example", "Rea Reader", "reader", ["finance"]),
    ("erp-integration@aurora.example", "ERP integration client", "integration", ["finance"]),
]


def init_storage(_: argparse.Namespace) -> int:
    storage = get_storage()
    for attempt in range(1, 31):
        try:
            storage.ensure_buckets()
            print("object storage ready")
            return 0
        except (StorageError, Exception) as exc:
            log.warning("object storage not ready", extra={"attempt": attempt, "error": str(exc)})
            time.sleep(2)
    return 1


def seed_demo_users(args: argparse.Namespace) -> int:
    from app.identity import service as identity
    from app.identity.models import Role

    settings = get_settings()
    if not settings.seed_demo_users:
        print("demo user seeding disabled (AURORA_SEED_DEMO_USERS=false)")
        return 0
    if not settings.demo_password or len(settings.demo_password) < 12:
        print("AURORA_DEMO_PASSWORD must be set (>= 12 chars) to seed demo users", file=sys.stderr)
        return 1
    key_file = Path(args.api_key_file) if args.api_key_file else None
    with session_scope() as session:
        for email, name, role, groups in DEMO_USERS:
            r = Role(role)
            user = identity.ensure_user(
                session,
                email=email,
                display_name=name,
                role=r,
                access_groups=groups,
                password=None if r == Role.INTEGRATION else settings.demo_password,
            )
            session.flush()
            if r == Role.INTEGRATION and key_file and not key_file.exists():
                key = identity.create_api_key(session, SYSTEM, user.id, "demo")
                key_file.parent.mkdir(parents=True, exist_ok=True)
                key_file.write_text(key + "\n")
                key_file.chmod(0o600)
                print(f"integration API key written to {key_file}")
    print(f"seeded {len(DEMO_USERS)} demo users")
    return 0


def model_status(args: argparse.Namespace) -> int:
    from app.mlops import service as registry

    with session_scope() as session:
        prod = registry.get_production(session, args.name)
        if prod is None:
            print(f"no production version of {args.name}")
            return 3
        print(json.dumps({"name": prod.name, "version": prod.version, "id": str(prod.id)}))
        return 0


def register_model(args: argparse.Namespace) -> int:
    from app.mlops import service as registry

    with session_scope() as session:
        mv = registry.register_package(session, get_storage(), SYSTEM, Path(args.package))
        session.flush()
        status = registry.gate_status(mv)
        failed = "" if status["passed"] else f" (failed: {', '.join(status['failed'])})"
        print(f"registered {mv.name}:{mv.version} ({mv.id}), passes the current quality gates: "
              f"{status['passed']}{failed}")
        if args.promote:
            registry.promote(session, SYSTEM, mv.id)
            print(f"promoted {mv.name}:{mv.version} to production")
    return 0


def purge_expired(args: argparse.Namespace) -> int:
    from app.documents import service as documents
    from app.workflows import pipeline

    settings = get_settings()
    days = args.days or settings.retention_days
    with session_scope() as session:
        expired = documents.expired_documents(session, days)
        ids = [d.id for d in expired]
    if args.dry_run:
        print(f"{len(ids)} documents older than {days} days would be deleted")
        return 0
    for document_id in ids:
        with session_scope() as session:
            pipeline.delete_document(
                session, get_storage(), SYSTEM, document_id, f"retention policy ({days} days)"
            )
    print(f"deleted {len(ids)} documents older than {days} days")
    return 0


def export_feedback(args: argparse.Namespace) -> int:
    from app.workflows import queries

    out = Path(args.output)
    with session_scope() as session:
        examples = queries.feedback_examples(session)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as fh:
        for ex in examples:
            fh.write(json.dumps(ex) + "\n")
    print(f"exported {len(examples)} reviewed examples to {out}")
    return 0


def reconcile(_: argparse.Namespace) -> int:
    from app.workflows import pipeline

    with session_scope() as session:
        counts = pipeline.reconcile(session, CeleryDispatcher(), get_settings())
    print(json.dumps(counts))
    return 0


def ensure_db_roles(_: argparse.Namespace) -> int:
    from app.core.db import get_engine
    from app.core.db_roles import ensure_ocr_role

    settings = get_settings()
    if not settings.ocr_db_password:
        print("AURORA_OCR_DB_PASSWORD not set: the OCR worker connects as the owner role")
        return 0
    with get_engine().begin() as conn:
        ensure_ocr_role(conn, settings.ocr_db_role, settings.ocr_db_password)
    print(f"database role {settings.ocr_db_role} is ready")
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging("aurora-cli", get_settings().log_level)
    parser = argparse.ArgumentParser(prog="aurora")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-storage").set_defaults(fn=init_storage)
    p = sub.add_parser("seed-demo-users")
    p.add_argument("--api-key-file", default=None)
    p.set_defaults(fn=seed_demo_users)
    p = sub.add_parser("model-status")
    p.add_argument("--name", default="document-classifier")
    p.set_defaults(fn=model_status)
    p = sub.add_parser("register-model")
    p.add_argument("package")
    p.add_argument("--promote", action="store_true")
    p.set_defaults(fn=register_model)
    p = sub.add_parser("purge-expired")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=purge_expired)
    p = sub.add_parser("export-feedback")
    p.add_argument("--output", default="data/feedback/reviewed.jsonl")
    p.set_defaults(fn=export_feedback)
    sub.add_parser("reconcile").set_defaults(fn=reconcile)
    sub.add_parser("ensure-db-roles").set_defaults(fn=ensure_db_roles)
    args = parser.parse_args(argv)
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
