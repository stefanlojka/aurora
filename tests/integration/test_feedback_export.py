"""`app.cli export-feedback` writes what `train_classifier --feedback` reads."""

from __future__ import annotations

import json

import pytest

from app import cli
from ml.classification.vocabulary import approved_names
from ml.datasets.build import load_feedback
from ml.datasets.combined import APPROVED, source_of
from tests.integration.helpers import process, upload
from tests.integration.test_result_changes import decide

pytestmark = pytest.mark.integration


def test_only_documents_that_people_approved_reach_the_training(client, auth,
                                                                production_model, tmp_path):
    ids = {}
    for name in ("invoice-digital.pdf", "invoice-supplier-b.pdf"):
        r = upload(client, auth("finance"), name)
        assert r.status_code == 202, r.text
        process(r.json()["run_id"])
        ids[name] = r.json()["document"]["id"]

    doc_id = ids["invoice-digital.pdf"]
    fields = client.get(f"/api/v1/documents/{doc_id}/results", headers=auth("finance")).json()["fields"]
    for f in fields:
        if f["name"] == "vendor_name":
            body = {"action": "correct", "value": "Wrenna Quillfeather Bygg AB"}
        elif f["review_reasons"]:
            body = {"action": "confirm" if f["value"] else "reject"}
        else:
            continue
        r = client.post(f"/api/v1/documents/{doc_id}/review/fields/{f['id']}", headers=auth("finance"), json=body)
        assert r.status_code == 200, r.text
    decide(client, auth, doc_id, "approve")

    out = tmp_path / "new-folder" / "feedback.jsonl"
    assert cli.main(["export-feedback", "--output", str(out)]) == 0
    assert out.stat().st_mode & 0o777 == 0o600
    (example,) = [json.loads(line) for line in out.read_text().splitlines()]
    assert example["document_id"] == doc_id and example["corrected_fields"] == ["vendor_name"]

    (document,), report = load_feedback(out, set())
    assert report == {"read": 1, "accepted": 1, "rejected": {}}
    assert source_of(document) == APPROVED and document.label == "invoice"
    # The corrected name, which the training keeps out of the model.
    assert approved_names([document.fields]) == ["Wrenna Quillfeather Bygg AB"]
