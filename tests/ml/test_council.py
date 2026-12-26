"""The councils' invoices: which files are scored, and how values are counted. Everything here is made up."""

from __future__ import annotations

import hashlib
import json

import pytest

from ml.datasets import council
from ml.evaluation import council_eval as E
from scripts import evaluate_council


def _set(root, gold, split="development", chosen=None):
    chosen = chosen or {"development": {"quarry": ["a.pdf"], "hazel": ["b.pdf"]}, "test": {"rowan": ["c.pdf"]}}
    (root / "pdf").mkdir()
    (root / "ocr").mkdir()
    files = [n for s in chosen.values() for names in s.values() for n in names]
    for name in files:
        (root / "pdf" / name).write_bytes(name.encode())
    shas = {n: hashlib.sha256(n.encode()).hexdigest() for n in files}
    (root / "manifest.json").write_text(json.dumps([{"file": n, "sha256": s} for n, s in shas.items()]))
    (root / "selection.json").write_text(json.dumps({"split": chosen}))
    (root / f"gold-{split}.json").write_text(json.dumps(gold))
    names = [n for ns in chosen[split].values() for n in ns]
    rows = [{"split": split}, *({"doc": n, "sha256": shas[n], "seconds": 0.1, "pages": []} for n in names)]
    (root / "ocr" / f"{split}.jsonl").write_text("\n".join(map(json.dumps, rows)))
    return root


def test_only_invoices_with_gold_values_are_scored(tmp_path):
    root = _set(tmp_path, {"a.pdf": {"total_amount": "12.00", "vendor_name": ["Quarry Ltd", "Quarry"]},
                           "b.pdf": {"left_out": "a quote"}})
    docs, left_out = council.load(root, "development")
    assert [(d.name, d.supplier) for d in docs] == [("a.pdf", "quarry")]
    assert docs[0].fields == {"total_amount": ("12.00",), "vendor_name": ("Quarry Ltd", "Quarry")}
    assert left_out == {"b.pdf": "a quote"}


def test_a_set_that_does_not_fit_together_is_refused(tmp_path):
    root = _set(tmp_path, {"a.pdf": {"total": "12.00"}, "b.pdf": {}})
    with pytest.raises(ValueError, match="unknown fields"):
        council.load(root, "development")
    with pytest.raises(ValueError, match="unknown split"):
        council.names(root, "training")
    (root / "gold-development.json").write_text(json.dumps({"a.pdf": {}}))
    with pytest.raises(ValueError, match="don't cover"):
        council.load(root, "development")
    (root / "pdf" / "a.pdf").write_bytes(b"another file")
    with pytest.raises(ValueError, match="isn't the file"):
        council.pdf(root, "a.pdf")


def test_a_supplier_is_in_one_split_only(tmp_path):
    root = _set(tmp_path, {}, chosen={"development": {"quarry": ["a.pdf"]}, "test": {"quarry": ["c.pdf"]}})
    with pytest.raises(ValueError, match="both splits"):
        council.names(root, "test")


@pytest.mark.parametrize(("name", "right", "found", "flagged", "expected"), [
    ("vendor_name", ("Rowan's Garden Co.",), "ROWAN’S GARDEN CO", False, "correct_unflagged"),
    ("invoice_number", ("KFSI 26",), "KFSI26", True, "correct_flagged"),
    ("total_amount", ("120.00",), "100.00", False, "wrong_unflagged"),
    ("total_amount", ("120.00",), "100.00", True, "wrong_flagged"),
    ("due_date", ("2026-06-30",), None, True, "missing"),
])
def test_outcomes(name, right, found, flagged, expected):
    assert E.outcome(name, right, found, flagged) == expected


def test_a_failed_document_misses_everything_and_the_report_quotes_nothing():
    doc = council.CouncilInvoice("a.pdf", "quarry", {"total_amount": ("4321.09",)}, [], 0.0, "unreadable")
    record = evaluate_council.judge(None, doc)
    assert (record["review"], record["fields"]) == (True, {"total_amount": "missing"})
    report = {"split": "test", "extractor": "rules", "model": "m", "results": E.summarize([record])}
    written = json.dumps(report) + E.render(report)
    assert "4321.09" not in written and "quarry" not in written and "a.pdf" not in written


def test_the_test_split_is_never_shown(capsys):
    with pytest.raises(SystemExit):
        evaluate_council.main(["--split", "test", "--show"])
    assert "development split" in capsys.readouterr().err


def _others(root, kinds):
    _set(root, {}, "test", {"development": {}, "test": {"others": list(kinds)}})
    (root / "kinds.json").write_text(json.dumps(kinds))
    return root


def test_other_documents_carry_their_kind_and_must_all_be_there(tmp_path):
    root = _others(tmp_path, {"q.pdf": "a quotation", "s.pdf": "a statement"})
    assert [(d.name, d.supplier, d.fields) for d in council.load_others(root)] == [
        ("q.pdf", "a quotation", {}), ("s.pdf", "a statement", {})]
    (root / "kinds.json").write_text(json.dumps({"q.pdf": "a quotation"}))
    with pytest.raises(ValueError, match="don't cover"):
        council.load_others(root)


def test_a_document_is_accepted_as_an_invoice_when_nobody_is_asked_about_the_type():
    def record(label, *reasons):
        return {"supplier": "a quotation", "label": label, "scan": False, "review": bool(reasons),
                "reasons": list(reasons)}

    counts = E.summarize_others([record("invoice", E.ASKED_TYPE), record("invoice", "total_amount: field_missing"),
                                 record("invoice"), record("letter"), record(None, "failed")])
    assert counts["accepted_as_invoice"] == 2
    assert counts["accepted_as"] == {"invoice": 2, "letter": 1}
    assert counts["predicted"] == {"invoice": 3, "letter": 1, "failed": 1}
    assert counts["sent_to_review"]["count"] == 3
