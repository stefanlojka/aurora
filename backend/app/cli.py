"""Operational commands: `python -m app.cli <command>`.

Commands are idempotent so they can run on every deployment (see scripts/bootstrap.sh).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.audit.service import SYSTEM
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.logging import configure_logging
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
    key = None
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
    if key:  # only now is it in the database
        key_file.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.write(key + "\n")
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


def record_model_hashes(_args: argparse.Namespace) -> int:
    from app.mlops import service as registry

    with session_scope() as session:
        recorded = registry.record_metadata_hashes(session, get_storage(), SYSTEM)
        for mv in recorded:
            print(f"recorded the metadata hash of {mv.name}:{mv.version}: {mv.metadata_sha256}")
        session.flush()
        for mv in registry.record_extractor_versions(session, get_storage()):
            print(f"recorded the extraction rules of {mv.name}:{mv.version}: {mv.extractor_version}")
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
    from app.core.db import get_session_factory
    from app.workflows import retention

    days = get_settings().retention_days if args.days is None else args.days
    if days <= 0:
        print("retention is off (AURORA_RETENTION_DAYS=0): nothing deleted")
        return 0
    result = retention.purge_expired(get_session_factory(), get_storage(), days, dry_run=args.dry_run)
    if args.dry_run:
        print(f"{result.expired} documents older than {days} days would be deleted")
        return 0
    print(f"deleted {result.deleted} of {result.expired} documents older than {days} days"
          + (f"; {result.failed} failed (see the log)" if result.failed else ""))
    return 1 if result.failed else 0


def remove_old_run_files(args: argparse.Namespace) -> int:
    from app.core.db import get_session_factory
    from app.workflows import retention

    days = get_settings().old_run_files_days if args.days is None else args.days
    result = retention.remove_old_run_files(
        get_session_factory(), get_storage(), days, dry_run=args.dry_run)
    if args.dry_run:
        print(f"the files of {result.found} runs would be deleted")
    else:
        print(f"deleted the files of {result.cleaned} of {result.found} runs ({result.objects} files)"
              + (f"; {result.failed} failed (see the log)" if result.failed else ""))
    if result.unknown:
        print(f"kept the files of {result.unknown} runs the database doesn't know")
    return 1 if result.failed else 0


def remove_abandoned_uploads(args: argparse.Namespace) -> int:
    from app.core.db import get_session_factory
    from app.documents import uploads

    result = uploads.remove_abandoned_uploads(
        get_session_factory(), get_storage(), dry_run=args.dry_run)
    if args.dry_run:
        print(f"{result.found} failed uploads would be cleaned up")
    else:
        print(f"cleaned up {result.cleaned} of {result.found} failed uploads ({result.objects} files)"
              + (f"; {result.failed} failed (see the log)" if result.failed else ""))
    if result.unknown:
        print(f"kept {result.unknown} originals the database doesn't know")
    return 1 if result.failed else 0


def export_feedback(args: argparse.Namespace) -> int:
    from app.workflows import queries

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    # Feedback JSONL contains document text (personal data): restrict permissions to owner only.
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh, session_scope() as session:
        for ex in queries.iter_feedback_examples(session):
            fh.write(json.dumps(ex) + "\n")
            count += 1
    print(f"exported {count} reviewed examples to {out}")
    return 0


def review_outcomes(args: argparse.Namespace) -> int:
    from app.workflows import queries

    with session_scope() as session:
        counts = queries.review_outcomes(session, args.type, args.since)
    if not counts:
        print("no approved documents")
    for document_type, found in sorted(counts.items()):
        print(f"{document_type}: {found.documents} approved by a person")
        print("  suggested type: " + _counted(found.suggestions))
        for version, by_field in sorted(found.fields.items()):
            print(f"  {version}:")
            for name, kinds in sorted(by_field.items()):
                print(f"    {name}: " + _counted(kinds))
    return 0


def _counted(kinds: Counter[str]) -> str:
    return "; ".join(f"{n} {kind}" for kind, n in sorted(kinds.items())) or "none"


def _day(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)


def reconcile(_: argparse.Namespace) -> int:
    from app.workflows import processing

    with session_scope() as session:
        counts = processing.reconcile(session, get_settings())
    print(json.dumps(counts))
    return 0


def ensure_db_roles(_: argparse.Namespace) -> int:
    from app.core.db import get_engine
    from app.core.db_roles import ensure_backup_role, ensure_role, service_roles

    with get_engine().begin() as conn:
        for role, password, grants in service_roles(get_settings()):
            if not password:
                print(f"no password set for {role}: its service connects as the owner role")
                continue
            ensure_role(conn, role, password, grants)
            print(f"database role {role} is ready")
        settings = get_settings()
        if settings.backup_db_password:
            ensure_backup_role(conn, settings.backup_db_role, settings.backup_db_password)
            print(f"database role {settings.backup_db_role} is ready")
        else:
            print("no backup password set: backups are off until `make backup-key`")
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
    sub.add_parser("record-model-hashes").set_defaults(fn=record_model_hashes)
    p = sub.add_parser("register-model")
    p.add_argument("package")
    p.add_argument("--promote", action="store_true")
    p.set_defaults(fn=register_model)
    p = sub.add_parser("purge-expired")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=purge_expired)
    p = sub.add_parser("remove-old-run-files")
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=remove_old_run_files)
    p = sub.add_parser("remove-abandoned-uploads")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=remove_abandoned_uploads)
    p = sub.add_parser("export-feedback")
    p.add_argument("--output", default="data/feedback/reviewed.jsonl")
    p.set_defaults(fn=export_feedback)
    p = sub.add_parser("review-outcomes")
    p.add_argument("--type", default=None, help="only this document type")
    p.add_argument("--since", type=_day, default=None, metavar="YYYY-MM-DD",
                   help="only documents approved on this day (UTC) or later")
    p.set_defaults(fn=review_outcomes)
    sub.add_parser("reconcile").set_defaults(fn=reconcile)
    sub.add_parser("ensure-db-roles").set_defaults(fn=ensure_db_roles)
    args = parser.parse_args(argv)
    return int(args.fn(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
