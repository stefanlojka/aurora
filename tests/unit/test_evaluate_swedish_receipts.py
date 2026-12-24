"""The count of made-up Swedish receipts. The check receipts are generated, but nothing of them is shown."""

import json
import re
from decimal import Decimal

import pytest

from ml.datasets import swedish_receipts, swedish_receipts_check, swedish_receipts_check_2
from ml.extraction.extractor import Extraction, RuleBasedExtractor
from scripts import evaluate_swedish_receipts as ev

# Recorded before each count (docs/architecture/swedish-receipts.md).
SEALED = {swedish_receipts_check: "8d94b7d013f04b0a970eb827c119c73d96c1521ca23bfe092c8bca14694f192c",
          swedish_receipts_check_2: "1bff9caa1d3584bbf4598c7802ff7e9b8cffe657f4856e32268fae5d8bcc1172"}
FIELDS = {"vendor_name": "Hittepå", "receipt_date": "2026-03-14", "total_amount": "36.00", "currency": "SEK"}


@pytest.mark.parametrize("module", SEALED)
def test_the_check_receipts_are_those_that_were_sealed(module):
    assert module.fingerprint(module.generate()) == SEALED[module]


@pytest.mark.parametrize("module", [swedish_receipts, *SEALED])
def test_200_receipts_with_answers(module):
    receipts = module.generate()
    assert len({r.text for r in receipts}) == 200 and len({r.layout for r in receipts}) == 8
    for r in receipts:
        ok = (set(r.fields) == set(FIELDS) and r.fields["vendor_name"] in r.text
              and re.fullmatch(r"\d+\.\d\d", r.fields["total_amount"]) and Decimal(r.fields["total_amount"]) > 0
              and re.fullmatch(r"202[4-6]-\d\d-\d\d", r.fields["receipt_date"]))
        assert ok, r.name  # not the receipt


@pytest.mark.parametrize(("value", "hints", "confidence", "kind"), [
    ("36.00", (), 0.9, "right"), ("36.00", ("a",), 0.9, "right_flagged"), ("36.00", (), 0.4, "right_flagged"),
    ("63.00", (), 0.9, "wrong"), ("63.00", ("a",), 0.9, "wrong_flagged"), (None, (), 0.0, "missing"),
])
def test_an_outcome(value, hints, confidence, kind):
    assert ev.outcome("total_amount", "36.00", Extraction("total_amount", value, value, confidence, 1, 0, 1,
                                                          hints)) == kind


def test_a_shop_may_be_in_capitals_but_not_lose_a_letter():
    def kind(name):
        return ev.outcome("vendor_name", "Hittepå Kiosk", Extraction("vendor_name", name, name, 0.9, 1, 0, 1))

    assert (kind("HITTEPÅ  KIOSK"), kind("Hittepa Kiosk")) == ("right", "wrong")


def test_the_limits():
    good = {"right": 98, "right_flagged": 0, "wrong": 2, "wrong_flagged": 0, "missing": 0}
    counts = {"total_amount": good, "receipt_date": good, "vendor_name": good | {"wrong": 0}, "currency": good}
    assert [k for k, met in ev.limits(counts).items() if not met] == ["currency_never_wrong_without_a_flag"]
    counts["total_amount"] = good | {"right": 79, "wrong": 3, "missing": 18}
    assert not ev.limits(counts)["total_right_at_least_80%"]
    assert not ev.limits(counts)["total_wrong_without_a_flag_at_most_2%"]


def test_the_check_is_counted_once(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ev, "RESULT", tmp_path / "result.json")
    ev.RESULT.write_text(json.dumps({}))
    with pytest.raises(SystemExit):
        ev.main(["check"])
    assert "counted once" in capsys.readouterr().err


def test_the_rules_read_every_field_of_most_practice_receipts():
    """On the exact text, without a scan: the rules do what they should."""
    receipts = swedish_receipts.generate()
    pages = [ev.Page(r.text, None, [], []) for r in receipts]
    counts = ev.count(ev.judge(receipts, pages, RuleBasedExtractor()))
    for name in ev.FIELDS:
        assert counts[name]["wrong"] == 0
        assert counts[name]["right"] + counts[name]["right_flagged"] >= 195, name
