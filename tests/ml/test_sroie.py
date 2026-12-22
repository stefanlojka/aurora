"""SROIE's receipts: the halves, the labelled totals and the counting. All receipts are made up."""

from __future__ import annotations

import hashlib
import json
import zipfile

import pytest

from ml.datasets import sroie
from scripts import evaluate_receipts, ocr_external


@pytest.mark.parametrize(("printed", "value"), [
    ("9.00", "9.00"), ("RM9.00", "9.00"), ("RM 1,234.50", "1234.50"), ("$8.20 ", "8.20"),
    ("", None), ("-4.50", None), ("9", None), ("9.0", None), ("9.00 10.00", None), ("1,23.00", None)])
def test_a_label_is_one_amount_with_two_decimals(printed, value):
    assert sroie.gold_total(printed) == value


def _archive(path, receipts):
    with zipfile.ZipFile(path, "w") as z:
        for name, (image, company, total) in receipts.items():
            z.writestr(f"{name}.jpg", image)
            z.writestr(f"{name}.txt", json.dumps({"company": company, "date": "", "total": total}))
    return path


def test_one_shop_is_in_one_half_however_its_name_is_typed(tmp_path):
    receipts = {f"r{i}": (f"image {i}", f"{chr(97 + i % 26) * 9} TRADING {chr(97 + i % 7) * 9}", "1.00")
                for i in range(60)}
    receipts |= {"a1": ("a1", "Corner Stationery Sdn Bhd (12345-X)", "1.00"),
                 "a2": ("a2", "CORNER STATIONERY SDN. BHD.", "1.00"),
                 "a3": ("a3", "CORNER STATlONERY SDN BHD", "1.00"),
                 "b1": ("copy", "Quayside Hardware", "1.00"), "b2": ("copy", "Unrelated Bakery", "1.00")}
    with zipfile.ZipFile(_archive(tmp_path / "a.zip", receipts)) as z:
        shops = sroie.shops(z)
        halves = {s: sroie.split_images(z, s) for s in sroie.SPLITS}
        with pytest.raises(ValueError, match="halves"):
            sroie.split_images(z, "test")
    assert shops["a1.jpg"] == shops["a2.jpg"] == shops["a3.jpg"] and shops["b1.jpg"] == shops["b2.jpg"]
    assert sorted(halves["development"] + halves["check"]) == sorted(shops) and all(halves.values())
    assert not {shops[n] for n in halves["development"]} & {shops[n] for n in halves["check"]}


def _reading(path, image, text, sha=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"kind": "header", "engine": "x"},
            {"image": f"{image}.jpg", "sha256": sha or hashlib.sha256(image.encode()).hexdigest(),
             "text": text, "confidence": 0.95, "words": [], "boxes": []}]
    path.write_text("\n".join(map(json.dumps, rows)) + "\n")


def test_a_reading_of_other_receipts_is_refused(tmp_path):
    archive = _archive(tmp_path / "a.zip", {"r1": ("r1", "Quayside Hardware", "92.50")})
    with zipfile.ZipFile(archive) as z:
        split = next(s for s in sroie.SPLITS if sroie.split_images(z, s))
    path = sroie.ocr_path(archive, split)
    with pytest.raises(FileNotFoundError, match="external-receipts-ocr"):
        sroie.load(archive, split)
    _reading(path, "r2", "TOTAL 92.50\n")
    with pytest.raises(ValueError, match="doesn't cover"):
        sroie.load(archive, split)
    _reading(path, "r1", "TOTAL 92.50\n", sha="0" * 64)
    with pytest.raises(ValueError, match="different image"):
        sroie.load(archive, split)
    _reading(path, "r1", "TOTAL 92.50\n")
    docs, manifest = sroie.load(archive, split)
    assert docs[0].fields == {"total_amount": "92.50"} and manifest["shops"] == 1
    assert evaluate_receipts.count(docs)["outcomes"]["right"] == 1


def _receipt(text, total, shop="a"):
    return sroie.ExternalDocument("x", "sroie", "invoice", [text], {"total_amount": total} if total else {},
                                  page_confidences=[0.95], group=shop)


def test_the_used_half_has_two_parts_with_different_shops(tmp_path):
    receipts = {f"r{i}": (f"image {i}", f"{chr(97 + i % 26) * 9} TRADING {chr(97 + i % 7) * 9}", "1.00")
                for i in range(60)}
    archive = _archive(tmp_path / "a.zip", receipts)
    with zipfile.ZipFile(archive) as z:
        names = sroie.split_images(z, "check")
        rows = [{"image": n, "sha256": hashlib.sha256(z.read(n)).hexdigest(), "text": "", "confidence": 0.9}
                for n in names]
    path = sroie.ocr_path(archive, "check")
    path.parent.mkdir()
    path.write_text("\n".join(map(json.dumps, [{"kind": "header"}, *rows])))
    opened, rehearsal = (sroie.load(archive, part)[0] for part in sroie.PARTS)
    assert opened and rehearsal and len(opened) + len(rehearsal) == len(names)
    assert not {d.group for d in opened} & {d.group for d in rehearsal}


def test_the_counts():
    r = evaluate_receipts.count([
        _receipt("TOTAL: 92.50\n", "92.50"), _receipt("TOTAL: 92.52\n", "92.50"),
        _receipt("TOTAL: 80.00\n", "92.50", "b"), _receipt("THANK YOU\n", "92.50", "b"),
        _receipt("TOTAL: 1.00\n", None)])
    assert r["labelled"] == 4
    assert r["outcomes"] == {"right": 1, "right_flagged": 0, "wrong": 2, "wrong_flagged": 0, "missing": 1}
    assert r["wrong_by_at_most_0.05"] == 1 and r["shops_with_a_wrong_total"] == 2
    assert r["wrong_share_with_every_shop_counting_the_same"] == 0.5


def test_the_check_compares_with_the_released_rules(monkeypatch):
    # The released rules come from git, and CI has only the newest commit.
    monkeypatch.setattr(evaluate_receipts, "rules_before", evaluate_receipts.RuleBasedExtractor)
    r = evaluate_receipts.compare([_receipt("TOTAL: 92.50\n", "92.50"), _receipt("THANK YOU\n", "1.00")],
                                  evaluate_receipts.ONCE["check"][1])
    assert r["before"]["outcomes"] == r["after"]["outcomes"]
    assert r["right_without_a_flag_before"]["right"] == 1 and all(r["limits"].values())


def test_the_check_is_used_once(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluate_receipts, "RESULTS", tmp_path)
    (tmp_path / "receipt-totals.json").write_text("{}")
    with pytest.raises(SystemExit):
        evaluate_receipts.main(["check"])


def test_the_reading_needs_a_half():
    for split in ([], ["--split", "test"]):
        with pytest.raises(SystemExit):
            ocr_external.main(["sroie", *split])
