"""The search finds other forms of a word and ignores accents (docs/architecture/search.md)."""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.documents.models import Document
from app.workflows import search_query
from app.workflows.models import DocumentPage, ProcessingRun
from tests.integration.conftest import _plain_url

pytestmark = pytest.mark.integration


@pytest.fixture
def pages(session):
    """Stores one-page documents: pages("text", ...) -> their ids as strings."""
    def make(*texts: str, group: str = "finance") -> list[str]:
        ids = []
        for page_text in texts:
            doc = Document(filename="page.pdf", content_type="application/pdf", size_bytes=1,
                           sha256=uuid.uuid4().hex * 2, storage_key="none", access_group=group,
                           status="IN_REVIEW")
            session.add(doc)
            session.flush()
            run = ProcessingRun(document_id=doc.id, run_number=1, trigger="upload", status="succeeded")
            session.add(run)
            session.flush()
            session.add(DocumentPage(run_id=run.id, document_id=doc.id, page_number=1, text=page_text,
                                     method="text_layer"))
            doc.current_run_id = run.id
            ids.append(str(doc.id))
        session.commit()
        return ids
    return make


@pytest.fixture
def search(client, auth):
    def run(q: str, who: str = "reader", **paging) -> list[dict]:
        r = client.post("/api/v1/documents/search", json={"q": q, **paging}, headers=auth(who))
        assert r.status_code == 200, r.text
        return r.json()["items"]
    return run


def ids(hits: list[dict]) -> list[str]:
    return [h["document"]["id"] for h in hits]


def matches(session, typed: str, page: str) -> tuple[bool, bool]:
    """Whether the page has the words as typed, and whether the search finds it."""
    query = search_query.build(session, typed)
    return tuple(session.execute(
        text("SELECT v @@ CAST(:exact AS tsquery), v @@ CAST(:broad AS tsquery) "
             "FROM to_tsvector('aurora', :page) v"), {**query._asdict(), "page": page}).one())


@pytest.mark.parametrize(("typed", "page"), [
    ("invoice", "invoices"), ("invoices", "invoice"), ("payments", "payment"),
    ("agreements", "agreement"), ("certify", "certified"), ("certificates", "certificate"),
    ("apply", "application"), ("parties", "party"), ("party", "parties"), ("companies", "company"),
    ("company", "companies"), ("taxes", "tax"), ("INVOICES", "Invoice"),
    ("faktura", "fakturan"), ("faktura", "fakturor"), ("fakturor", "faktura"), ("avtal", "avtalet"),
    ("läkarintyg", "läkarintyget"), ("betalning", "betalningar"), ("betalningar", "betalning"),
    ("beslut", "beslutet"), ("kommun", "kommunen"), ("kommunen", "kommun"), ("kund", "kunder"),
    ("belopp", "beloppet"), ("ansökningar", "Ansokningar"), ("ansökan", "ansökanden"), ("räkningar", "räkning"),
])
def test_other_forms_of_a_word_are_found(session, typed, page):
    assert matches(session, typed, page)[1]


@pytest.mark.parametrize(("typed", "page"), [
    ("Ostergatan", "Östergatan"), ("Östergatan", "Ostergatan"), ("ÖSTERGATAN", "östergatan"),
    ("wikstrom", "Wikström"), ("Åke", "ake"), ("rum ö12", "Rum O12"), ("cafe-könig", "Café-Konig"),
])
def test_accents_are_ignored(session, typed, page):
    assert matches(session, typed, page) == (True, True)


@pytest.mark.parametrize(("typed", "page", "found"), [
    ("tax", "taxes", False), ("IT", "item", False),  # short words
    ("25546", "255468", False), ("INV/2025/58", "INV/2025/583832", False),  # numbers
    ('"total amount"', "the total amount due", True), ('"total amounts"', "the total amount due", False),
    ('"total amount" invoices', "invoice, total amount", True),
    ("contract -invoices", "contract, invoice", True), ("contract -invoices", "contract, invoices", False),
    ("contract or invoices", "one invoice", True), ("contract invoices", "one invoice", False),
    ('contract -"total amount"', "contract amount", True),
    ('contract -"total amount"', "contract total amount", False),
    ("invoice", "invocation", False), ("payment", "party", False),
    ("hyresgäst", "hyresgaranti", False),  # its stem would be "hyresg" without the accent
])
def test_what_must_match_exactly(session, typed, page, found):
    assert matches(session, typed, page)[1] is found


@pytest.mark.parametrize("typed", [
    "o'brien & (x | y):*", "!!! ((", "''", "\\'", "a\\", "<-> <2>", "'invoice':*", "invoice:*A", "--", '""', "-- ;",
    "%s :words {}", "ŉŉŉŉ ßßßß ﬁﬁ", "-invoice", "e-invoice -e-invoice", "invoice\x00s", "日本語文書", "😀😀",
])
def test_no_input_breaks_the_search(session, pages, search, typed):
    pages("An e-invoice from O'Brien")
    search(typed)
    exact, broad = matches(session, typed, "An e-invoice from O'Brien")
    assert broad or not exact


def test_pages_with_the_typed_words_come_first(pages, search):
    other = pages(*["certificate " * n for n in (9, 8, 7)])
    typed = pages("one of the certificates", "two certificates, certificates")
    found = ids(search("certificates"))
    assert set(found[:2]) == set(typed) and set(found[2:]) == set(other)
    paged = [i for offset in range(0, 6, 2) for i in ids(search("certificates", limit=2, offset=offset))]
    assert paged == found


def test_the_matching_words_are_highlighted(pages, search):
    pages("Fakturan ska betalas till Östergatan 5")
    assert search("faktura ostergatan")[0]["snippet"] .startswith("<<Fakturan>> ska betalas till <<Östergatan>>")


def test_other_groups_documents_stay_hidden(pages, search):
    pages("certificates, Wikström")
    for typed in ("certificate", "wikstrom"):
        assert len(search(typed)) == 1
        assert search(typed, "social") == []


def test_the_migration_keeps_existing_pages_searchable(database):
    """Both directions, with a page stored before the update."""
    url = database.rsplit("/", 1)[0] + "/aurora_migration_test"
    admin = _plain_url(database)
    cfg = Config(str(Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"))
    cfg.attributes["database_url"] = url

    def found(configuration: str) -> int:
        with psycopg.connect(_plain_url(url)) as conn:
            return conn.execute("SELECT count(*) FROM document_pages WHERE search_vector @@ "
                                "to_tsquery(CAST(%s AS regconfig), 'wikstrom')", (configuration,)).fetchone()[0]

    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS aurora_migration_test")
        conn.execute("CREATE DATABASE aurora_migration_test")
    try:
        command.upgrade(cfg, "0005")
        with psycopg.connect(_plain_url(url)) as conn:
            conn.execute("""
                WITH d AS (INSERT INTO documents (id, filename, content_type, size_bytes, sha256, storage_key,
                                                  access_group, status, source, created_at, updated_at)
                           VALUES (gen_random_uuid(), 'a.pdf', 'application/pdf', 1, 'x', 'x', 'finance',
                                   'IN_REVIEW', 'ui', now(), now()) RETURNING id),
                     r AS (INSERT INTO processing_runs (id, document_id, run_number, trigger, status,
                                                        pipeline_version, created_at)
                           SELECT gen_random_uuid(), id, 1, 'upload', 'succeeded', '1', now() FROM d
                           RETURNING id, document_id)
                INSERT INTO document_pages (id, run_id, document_id, page_number, text, method)
                SELECT gen_random_uuid(), id, document_id, 1, 'Wikström', 'ocr' FROM r""")
        assert found("simple") == 0
        command.upgrade(cfg, "head")
        assert found("aurora") == 1
        command.downgrade(cfg, "0005")
        assert found("simple") == 0
        command.upgrade(cfg, "head")
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute("DROP DATABASE aurora_migration_test WITH (FORCE)")
