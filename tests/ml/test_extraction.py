import random

import pytest

from ml.datasets.synthetic import LABELS, Values, generate_corpus
from ml.extraction import parsers
from ml.extraction.extractor import RuleBasedExtractor


@pytest.mark.parametrize(("raw", "iso"), [
    ("2026-03-01", "2026-03-01"), ("01.03.2026", "2026-03-01"), ("1 March 2026", "2026-03-01"),
    ("March 1, 2026", "2026-03-01"), ("31/12/2025", "2025-12-31"),
])
def test_date_parsing(raw, iso):
    value, quality = parsers.parse_date(raw)
    assert value == iso and quality > 0


def test_ambiguous_dates_get_lower_quality():
    _, unambiguous = parsers.parse_date("31/12/2025")
    _, ambiguous = parsers.parse_date("03/04/2025")
    assert ambiguous < unambiguous


def test_invalid_dates_are_not_parsed():
    assert parsers.parse_date("31.02.2026")[0] is None


@pytest.mark.parametrize(("raw", "amount"), [
    ("SEK 12 345.50", "12345.50"), ("12 345,50 SEK", "12345.50"), ("12,345.50 EUR", "12345.50"),
    ("12.345,50 EUR", "12345.50"), ("€ 99", "99.00"), ("1234.5", None),
])
def test_amount_parsing(raw, amount):
    value, quality = parsers.parse_amount(raw)
    if amount is None:
        assert quality < 1.0  # unusual format is flagged for review
    else:
        assert value == amount and quality == 1.0


def test_unrecognised_grouping_keeps_decimals_but_is_low_quality():
    assert parsers.parse_amount("1,23,456.78") == ("123456.78", 0.5)


def test_iban_normalization():
    assert parsers.normalize_iban("se45 5000 0000 0583 9825 7466")[0] == "SE4550000000058398257466"


def test_iban_is_not_joined_with_the_next_line():
    text = "Please pay to IBAN: SE45 5000 0000 0583 9825 7466\nPayment terms: 30 days"
    (iban,) = [e for e in RuleBasedExtractor().extract("invoice", [text], [None]) if e.name == "iban"]
    assert iban.value == "SE4550000000058398257466"
    assert text[iban.span_start:iban.span_end] == "SE45 5000 0000 0583 9825 7466"


def test_extraction_carries_provenance():
    doc = next(d for d in generate_corpus(40, 3, allow_holdout=False, noise_share=0) if d.label == "invoice")
    result = {e.name: e for e in RuleBasedExtractor().extract("invoice", doc.pages, [None] * len(doc.pages))}
    total = result["total_amount"]
    assert total.value == doc.fields["total_amount"]
    assert total.page_number == 1
    page = doc.pages[0]
    assert total.raw_value in page[total.span_start:total.span_end] or \
        page[total.span_start:total.span_end] in total.raw_value
    assert 0 < total.confidence <= 1


def test_ocr_confidence_lowers_field_confidence():
    doc = next(d for d in generate_corpus(40, 3, allow_holdout=False, noise_share=0) if d.label == "invoice")
    clean = {e.name: e.confidence for e in RuleBasedExtractor().extract("invoice", doc.pages, [None])}
    scanned = {e.name: e.confidence for e in RuleBasedExtractor().extract("invoice", doc.pages, [0.6])}
    assert scanned["invoice_number"] < clean["invoice_number"]


@pytest.mark.parametrize("label", LABELS)
def test_required_fields_are_extracted_from_clean_training_layouts(label):
    docs = [d for d in generate_corpus(300, 11, allow_holdout=False, noise_share=0) if d.label == label][:15]
    extractor = RuleBasedExtractor()
    hits = total = 0
    for d in docs:
        out = {e.name: e.value for e in extractor.extract(label, d.pages, [None] * len(d.pages))}
        for name, expected in d.fields.items():
            total += 1
            hits += out.get(name) == expected
    # A smoke floor, not an accuracy claim: measured accuracy lives in docs/evaluation.
    assert total and hits / total >= 0.7


def test_values_generator_produces_valid_and_invalid_ibans():
    from app.workflows.validation import iban_is_valid  # test-only cross-check
    v = Values(random.Random(1))
    assert iban_is_valid(v.iban(True))
    assert not iban_is_valid(v.iban(False))


def test_pdf_text_extraction_is_safe_under_concurrency():
    """Regression: concurrent pdfium use in the OCR worker's thread pool corrupted
    the heap (`free(): corrupted unsorted chunks`) and hung the worker."""
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    from ml.preprocessing import ocr

    root = Path(__file__).resolve().parents[2] / "samples"
    files = ["invoice-digital.pdf", "invoice-supplier-b.pdf", "contract-service-agreement.pdf",
             "correspondence-letter.pdf"] * 6
    with ThreadPoolExecutor(max_workers=4) as pool:
        pages = list(pool.map(lambda f: ocr.extract((root / f).read_bytes(), "application/pdf",
                                                    render_previews=False), files))
    assert all(p and p[0].method == "text_layer" and p[0].text for p in pages)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Amount to pay: SEK 51686.00", "51686.00"),
        ("Amount to pay: SEK 1234", "1234.00"),
        ("Total: 12 345,50 SEK", "12345.50"),
        ("Total: EUR 1,234,567.89", "1234567.89"),
        ("Total: 4.822,50 EUR", "4822.50"),
    ],
)
def test_total_is_not_truncated_inside_ungrouped_numbers(line, expected):
    text = f"INVOICE\nInvoice No. F9504083\n{line}\n"
    (total,) = [e for e in RuleBasedExtractor().extract("invoice", [text], [None]) if e.name == "total_amount"]
    assert total.value == expected


def test_contract_party_wrapped_across_lines_is_extracted_whole():
    """Regression: a party name wrapped onto the next line was cut to its first word
    with high confidence (a silent error)."""
    text = ('This agreement is made between Department of Public Services, Ekeby (the "Client") and Kvarnby\n'
            'Print & Media AB (the "Supplier").\n1. Scope\n')
    result = {e.name: e for e in RuleBasedExtractor().extract("contract", [text], [None])}
    assert result["party_a"].value == "Department of Public Services, Ekeby"
    assert result["party_b"].value == "Kvarnby Print & Media AB"
    assert text[result["party_b"].span_start:result["party_b"].span_end] == "Kvarnby\nPrint & Media AB"


def test_contract_party_cut_at_line_end_is_flagged_for_review():
    text = 'This agreement is made between Ekeby Municipality (the "Client") and Kvarnby\nScope of work\n'
    (party_b,) = [e for e in RuleBasedExtractor().extract("contract", [text], [None]) if e.name == "party_b"]
    assert party_b.review_hints == ("possibly_truncated",)
    assert party_b.confidence < 0.65
