"""Today's full-text search on the semantic-search collections, for comparison (slice 1 of
docs/architecture/semantic-search.md).

    make infra
    .venv/bin/python scripts/search_baseline.py [--attempt 1|2] dev   # or: check, before the semantic check

It creates its own database, `aurora_semantic_eval_test`, next to the integration tests' one,
migrates it and stores each collection's documents as one-page-per-page documents in an access
group of their own. Then it runs the application's own search (`app.workflows.queries.search`)
as a reader of that group for every pre-registered query, and writes the documents it finds, in
its order, to fulltext-<collection>.json in the attempt's folder of data/search-eval/. Field values
aren't stored, so the search finds pages and file names only, and a query can't match a field value.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(ROOT / "scripts")]

import evaluate_semantic_search as ev  # noqa: E402
import psycopg  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, delete, make_url  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.documents.models import Document  # noqa: E402
from app.identity.models import Role  # noqa: E402
from app.identity.policy import Principal  # noqa: E402
from app.workflows import queries  # noqa: E402
from app.workflows.models import DocumentPage, ProcessingRun  # noqa: E402

DB_NAME = "aurora_semantic_eval_test"
TOP = ev.TOP


def database_url() -> str:
    from app.core.config import get_settings
    url = make_url(get_settings().database_url).set(database=DB_NAME)
    return url.render_as_string(hide_password=False)


def prepare(url: str) -> None:
    admin = make_url(url).set(drivername="postgresql", database="postgres")
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True,
                         connect_timeout=3) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)).fetchone():
            c.execute(f'CREATE DATABASE "{DB_NAME}"')
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "head")


def store(session: Session, group: str, docs: list[ev.Doc]) -> dict[str, str]:
    """The collection's documents, replacing an earlier copy; returns database id -> doc_id."""
    old = [d.id for d in session.query(Document).filter(Document.access_group == group)]
    if old:
        session.execute(delete(Document).where(Document.id.in_(old)))
    ids = {}
    for d in docs:
        doc = Document(filename=f"{d.doc_id}.txt", content_type="text/plain", size_bytes=1,
                       sha256=uuid.uuid4().hex * 2, storage_key="none", access_group=group,
                       status="IN_REVIEW")
        session.add(doc)
        session.flush()
        run = ProcessingRun(document_id=doc.id, run_number=1, trigger="upload", status="succeeded")
        session.add(run)
        session.flush()
        for n, text in enumerate(d.pages, 1):
            session.add(DocumentPage(run_id=run.id, document_id=doc.id, page_number=n, text=text,
                                     method="text_layer"))
        doc.current_run_id = run.id
        ids[str(doc.id)] = d.doc_id
    session.commit()
    return ids


def found(session: Session, reader: Principal, q: str, ids: dict[str, str]) -> list[str]:
    """Documents in the order the search lists them, each once, at most TOP."""
    out: list[str] = []
    offset = 0
    while len(out) < TOP:
        hits, total = queries.search(session, reader, q, limit=100, offset=offset)
        for h in hits:
            d = ids[str(h["document"].id)]
            if d not in out:
                out.append(d)
        offset += len(hits)
        if not hits or offset >= total:
            break
    return out[:TOP]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--attempt", type=int, choices=[1, 2], default=2)
    ap.add_argument("phase", choices=["dev", "check"])
    args = ap.parse_args()
    ev.set_attempt(args.attempt)
    ev.OUT.mkdir(parents=True, exist_ok=True)
    qs = ev.load_queries()
    off_topic = [q for g in ev.unanswerable_groups(qs) for q in qs[g]]
    cuad_dev, cuad_check = ev.cuad_halves()
    collections = ({"cuad-dev": cuad_dev, "synthetic-dev": ev.synthetic("validation")} if args.phase == "dev"
                   else {"cuad-check": cuad_check, "synthetic-check": ev.synthetic("test")})
    url = database_url()
    prepare(url)
    engine = create_engine(url)
    for name, docs in collections.items():
        group = "eval-" + name
        reader = Principal(uuid.uuid4(), "eval@example.com", "eval", Role.READER, (group,))
        group_queries = qs["cuad" if name.startswith("cuad") else "synthetic"] + off_topic
        with Session(engine) as session:
            ids = store(session, group, docs)
            result = {q["id"]: found(session, reader, q["query"], ids) for q in group_queries}
        (ev.OUT / f"fulltext-{name}.json").write_text(json.dumps(result, indent=1))
        by_id = {d.doc_id: d for d in docs}
        answerable = [q for q in group_queries if q["relevant"]]
        hit = sum(any(ev.relevant(by_id[d], q["relevant"]) for d in result[q["id"]]) for q in answerable)
        empty = sum(not result[q["id"]] for q in group_queries)
        print(f"{name}: {len(docs)} documents; {hit} of {len(answerable)} answerable queries with a relevant "
              f"document in the first {TOP}; {empty} of {len(group_queries)} queries find nothing; "
              f"unanswerable with a result: {sum(bool(result[q['id']]) for q in off_topic)} "
              f"of {len(off_topic)}")


if __name__ == "__main__":
    main()
