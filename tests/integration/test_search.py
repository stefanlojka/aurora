"""The search finds other forms of a word and ignores accents (docs/architecture/search.md)."""

from __future__ import annotations

import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.db import utcnow
from app.documents.models import Document
from app.workflows import search_query
from app.workflows.models import DocumentPage, ExtractedField, ProcessingRun
from tests.integration.conftest import _plain_url

pytestmark = pytest.mark.integration


@pytest.fixture
def pages(session):
    """Stores one-page documents: pages("text", ...) -> their ids as strings."""
    def make(*texts: str, group: str = "finance", filename: str = "x.pdf") -> list[str]:
        ids = []
        for page_text in texts:
            doc = Document(filename=filename, content_type="application/pdf", size_bytes=1,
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
def field(session):
    """Adds a field to a stored document: field(id, "iban", "SE45...", status="corrected", ...)."""
    def add(doc_id: str, name: str, value: str | None, *, run: ProcessingRun | None = None, **more) -> None:
        run_id = run.id if run else session.get(Document, uuid.UUID(doc_id)).current_run_id
        session.add(ExtractedField(**{
            "run_id": run_id, "document_id": uuid.UUID(doc_id), "name": name, "data_type": "string",
            "value": value, "page_number": 1, "extractor_version": "test", **more}))
        session.commit()
    return add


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
    ("wikstrom", "Wikström"), ("Wikstro\u0308m", "Wikström"), ("Åke", "ake"), ("rum ö12", "Rum O12"), ("cafe-könig", "Café-Konig"),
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


def where(hits: list[dict]) -> list[tuple]:
    return [(h["page_number"], h["snippet"] != "", h["in_filename"], [f["name"] for f in h["fields"]]) for h in hits]


@pytest.mark.parametrize(("value", "typed"), [
    ("INV/2023/255468", "255468"), ("INV/2023/255468", "inv/2023"), ("INV/2023/255468", '"2023/2554"'),
    ("SE9068113405079547758191", "SE90 6811 3405 0795 4775 8191"), ("SE9068113405079547758191", "4775 8191"),
    ("SE90 6811 3405", "se9068113405"), ("Anna Wikström", "anna wikstrom"), ("Anna Wikstrom", "Wikström"),
    ("Anna Wikström", "Wikstro\u0308m"), ("50%_off", "50%_"),
])
def test_part_of_a_value_is_found(pages, field, search, value, typed):
    (doc,) = pages("nothing here")
    field(doc, "invoice_number", value)
    (hit,) = search(typed)
    assert hit["fields"] == [{"name": "invoice_number", "value": value}]
    assert where([hit]) == [(1, False, False, ["invoice_number"])]
    assert search(typed, "social") == []


@pytest.mark.parametrize("typed", ["468", "4 6 8", "%%%%", "____", "INV%255468", "255469"])
def test_other_text_finds_no_value(pages, field, search, typed):
    (doc,) = pages("nothing here")
    field(doc, "invoice_number", "INV/2023/255468")
    assert search(typed) == []


def test_the_reviewers_decision_counts(pages, field, search):
    corrected, confirmed, rejected = pages("a", "b", "c")
    field(corrected, "vendor_name", "Nordvlk", status="corrected", final_value="Nordvik")
    field(confirmed, "vendor_name", "Sundbyberg", status="confirmed", final_value="Sundbyberg")
    field(rejected, "vendor_name", "Malmberg", status="rejected", final_value=None)
    (hit,) = search("nordvik")
    assert ids([hit]) == [corrected] and hit["fields"] == [{"name": "vendor_name", "value": "Nordvik"}]
    assert search("nordvlk") == []
    assert ids(search("sundby")) == [confirmed]
    assert search("malmberg") == []


def test_values_of_earlier_runs_are_not_found(session, pages, field, search):
    (doc,) = pages("nothing here")
    earlier = ProcessingRun(document_id=uuid.UUID(doc), run_number=2, trigger="reprocess", status="failed")
    session.add(earlier)
    session.flush()
    field(doc, "vendor_name", "Nordvik", run=earlier)
    assert search("nordvik") == []


def test_file_names_are_found(session, pages, search):
    (doc,) = pages("nothing here", filename="Årsavtal 2026_final.pdf")
    for typed in ("arsavtal", "2026_fin", "avtal 2026", "ÅRSAVTAL"):
        assert where(search(typed)) == [(None, False, True, [])], typed
        assert search(typed, "social") == []
    # macOS stores accents as characters of their own.
    (from_a_mac,) = pages("nothing here", filename="Wikstro\u0308m.pdf")
    assert ids(search("Wikström")) == ids(search("wikstrom")) == [from_a_mac]
    # Also while a document waits to be processed.
    session.get(Document, uuid.UUID(doc)).current_run_id = None
    session.commit()
    assert ids(search("arsavtal")) == [doc]
    session.get(Document, uuid.UUID(doc)).deleted_at = utcnow()
    session.commit()
    assert search("arsavtal") == []


def test_a_page_is_listed_once(pages, field, search):
    """Values and file names first, and a file name's match with the document's pages."""
    text_only, with_value = pages("Nordvik, Nordvik, Nordvik", "From Nordvik")
    field(with_value, "vendor_name", "Nordvik Bygg")
    field(with_value, "applicant_name", "Eva Nordvik")
    (named,) = pages("To Nordvik", filename="nordvik.pdf")
    (elsewhere,) = pages("To Nordvik", filename="nordvik.pdf")
    field(elsewhere, "vendor_name", "Nordvik", page_number=None)  # a reviewer typed it in
    hits = search("nordvik")
    assert len(hits) == 5 and ids(hits)[-1] == text_only
    by_document = {doc: where([h for h in hits if h["document"]["id"] == doc]) for doc in ids(hits)}
    assert by_document == {
        with_value: [(1, True, False, ["applicant_name", "vendor_name"])],
        named: [(1, True, True, [])],
        elsewhere: [(1, True, True, []), (None, False, True, ["vendor_name"])],
        text_only: [(1, True, False, [])],
    }
    paged = [h for offset in range(0, 6, 2) for h in search("nordvik", limit=2, offset=offset)]
    assert paged == hits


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
