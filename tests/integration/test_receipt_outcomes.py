"""How often reviewers changed what was read on their receipts, as counts without values
(docs/architecture/swedish-receipts.md, step 5)."""

from __future__ import annotations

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
from tests.integration.test_result_changes import decide, decide_fields

pytestmark = pytest.mark.integration


def test_only_counts_of_approved_receipts(client, auth, session, capsys, receive, retype, results,  # noqa: F811
                                          correct):  # noqa: F811
    assert cli.main(["receipt-outcomes"]) == 0
    assert "no approved receipts yet" in capsys.readouterr().out
    retype(receive())  # still in review: doesn't count
    doc_id = retype(receive())
    version = results(doc_id)["fields"][0]["extractor_version"]
    correct(doc_id, "total_amount", "145.00")
    decide_fields(client, auth, doc_id, "reviewer")
    decide(client, auth, doc_id, "approve", "reviewer")
    session.rollback()
    counts = {k: {n: dict(c) for n, c in v.items()} for k, v in queries.receipt_outcomes(session).items()}
    assert counts == {version: {
        "vendor_name": {"kept with a warning": 1}, "receipt_date": {"kept": 1},
        "total_amount": {"changed": 1}, "currency": {"kept": 1}}}
    assert cli.main(["receipt-outcomes"]) == 0
    out = capsys.readouterr().out
    assert f"{version}: 1 receipts approved by a person" in out and "total_amount: 1 changed" in out
    assert "145" not in out and "Hittepa" not in out
