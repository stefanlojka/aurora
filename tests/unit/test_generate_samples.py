"""The sample generator: scans draw every letter, and regenerated files diff cleanly."""
import json
import random
from pathlib import Path

import pytest

from ml.extraction.extractor import RuleBasedExtractor, date_order, shows_month_first
from scripts import generate_samples as G

ROOT = Path(__file__).resolve().parents[2]


def test_a_scan_refuses_a_letter_its_font_cannot_draw():
    # Pillow's built-in font drew `Wikstr▯m`; the scan must never disagree with the manifest.
    with pytest.raises(ValueError, match="no glyph"):
        G.render_scan("Name of applicant: 王", random.Random(0))


def test_a_scan_refuses_a_line_wider_than_the_page():
    with pytest.raises(ValueError, match="too wide"):
        G.render_scan("x" * 400, random.Random(0))


def test_swedish_letters_are_drawn():
    G.render_scan("Nora Wikström, Åsa Ängel", random.Random(0))


def test_the_receipts_values_are_printed_on_it():
    shop, total, currency = (G.RECEIPT_FIELDS[k] for k in ("vendor_name", "total_amount", "currency"))
    assert G.RECEIPT.startswith(f"{shop}\n") and f"Total {currency}  {total}" in G.RECEIPT
    assert G.SWEDISH_RECEIPT.startswith(f"{G.SWEDISH_RECEIPT_FIELDS['vendor_name']}\n")
    assert "Att betala  1 704,00 kr" in G.SWEDISH_RECEIPT and "Datum 26-03-14" in G.SWEDISH_RECEIPT


def test_the_form_holds_both_doubts_and_nothing_the_rules_find():
    assert "Family name     Öberg\n" in G.FORM and "Completed on            05/03/2026\n" in G.FORM
    assert date_order([G.FORM]) is None and not shows_month_first([G.FORM])
    read = RuleBasedExtractor().extract("medical_certificate", [G.FORM], [0.9])
    assert {e.name for e in read} == set(G.FORM_FIELDS) and not any(e.value for e in read)


def test_the_samples_regenerate_identically_with_the_committed_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["generate_samples.py", "--out", str(tmp_path / "a")])
    G.main()
    monkeypatch.setattr("sys.argv", ["generate_samples.py", "--out", str(tmp_path / "b")])
    G.main()
    files = sorted(p.relative_to(tmp_path / "a") for p in (tmp_path / "a").rglob("*") if p.is_file())
    assert files and all((tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes()
                         for f in files)
    committed = json.loads((ROOT / "samples" / "manifest.json").read_text())
    assert json.loads((tmp_path / "a" / "manifest.json").read_text()) == committed
    assert b"/CreationDate (D:20260101000000Z)" in (tmp_path / "a" / "medical-certificate-scan.pdf").read_bytes()
