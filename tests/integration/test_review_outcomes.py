"""How often reviewers changed the type and the values AURORA suggested, as counts without values
(docs/operations/runbook.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app import cli
from app.workflows import queries
from tests.integration.test_known_shops import (  # noqa: F401 - fixtures
    approved,
    correct,
    receive,
    results,
    retype,
)
from tests.integration.test_result_changes import decide, decide_fields, in_review  # noqa: F401 - fixture

pytestmark = pytest.mark.integration


def plain(found: queries.TypeOutcomes) -> dict:
    return {version: {name: dict(kinds) for name, kinds in by_field.items()}
            for version, by_field in found.fields.items()}


def test_only_counts_of_approved_documents(client, auth, session, capsys, receive, retype, results,  # noqa: F811
                                           correct, in_review):  # noqa: F811
    assert cli.main(["review-outcomes"]) == 0
    assert "no approved documents" in capsys.readouterr().out
    retype(receive())  # still in review: doesn't count
    receipt = retype(receive())
    version = results(receipt)["fields"][0]["extractor_version"]
    correct(receipt, "total_amount", "145.00")
    decide_fields(client, auth, receipt, "reviewer")
    decide(client, auth, receipt, "approve", "reviewer")
    invoice = in_review()
    decide_fields(client, auth, invoice)
    decide(client, auth, invoice, "approve")
    session.rollback()

    counts = queries.review_outcomes(session)
    assert set(counts) == {"receipt", "invoice"}
    assert counts["receipt"].documents == counts["invoice"].documents == 1
    # The classifier doesn't know receipts, so its suggestion is always another type.
    assert [kind.split(",")[0] for kind in counts["receipt"].suggestions] == ["wrong"]
    assert [kind.split(",")[0] for kind in counts["invoice"].suggestions] == ["right"]
    assert plain(counts["receipt"]) == {version: {
        "vendor_name": {"kept with a warning": 1}, "receipt_date": {"kept": 1},
        "total_amount": {"changed": 1}, "currency": {"kept": 1}}}
    assert "invoice_number" in plain(counts["invoice"])[version]

    assert cli.main(["review-outcomes"]) == 0
    out = capsys.readouterr().out
    assert "receipt: 1 approved by a person" in out and "total_amount: 1 changed" in out
    assert "invoice: 1 approved by a person" in out
    assert "145" not in out and "Hittepa" not in out


def test_one_type_or_from_a_day_on(client, auth, session, capsys, in_review):  # noqa: F811
    doc_id = in_review()
    decide_fields(client, auth, doc_id)
    decide(client, auth, doc_id, "approve")
    session.rollback()
    assert set(queries.review_outcomes(session, "invoice")) == {"invoice"}
    assert not queries.review_outcomes(session, "contract")
    today = datetime.now(UTC)
    for day, shown in ((today - timedelta(days=1), "invoice: 1 approved"),
                       (today + timedelta(days=1), "no approved documents")):
        assert cli.main(["review-outcomes", "--since", day.strftime("%Y-%m-%d")]) == 0
        assert shown in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["review-outcomes", "--since", "yesterday"])
