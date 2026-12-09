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


def _parties(text: str) -> tuple[str | None, str | None]:
    result = {e.name: e for e in RuleBasedExtractor().extract("contract", [text], [None])}
    for e in (result["party_a"], result["party_b"]):
        if e.value:  # provenance: the span points at the extracted text
            assert parsers.clean_name(text[e.span_start:e.span_end])[0] == e.value
    return result["party_a"].value, result["party_b"].value


# Shapes seen in real contract preambles (rules-1.2.0); the texts here are invented.
# clean_name drops a final full stop, so "Inc." is stored as "Inc".
@pytest.mark.parametrize(("text", "expected"), [
    ('THIS AGREEMENT is made as of May 1, 2020 by and between Alpha Widgets, Inc., a Delaware '
     'corporation ("Alpha"), and Beta Labs LLC, a Nevada limited liability company ("Beta").',
     ("Alpha Widgets, Inc", "Beta Labs LLC")),
    ('This Agreement is entered into by and among (1) Nordvik Bygg AB ("Nordvik") and (2) Ekholm '
     'Logistics Oy ("Ekholm").', ("Nordvik Bygg AB", "Ekholm Logistics Oy")),
    ('This Agreement is made between Michael T. Murray ("Consultant") and Dr. Jane Q. Smith ("Client").',
     ("Michael T. Murray", "Dr. Jane Q. Smith")),
    ('Supply contract between Shanghai Example Trading Co. Ltd. ("Seller") and Gamma GmbH ("Buyer").',
     ("Shanghai Example Trading Co. Ltd", "Gamma GmbH")),
    ('This Agreement is made between Acme Pharma A/S of Testvej 1, 2750 Ballerup ("Acme") and '
     'Delta Limited a company incorporated in England ("Delta").', ("Acme Pharma A/S", "Delta Limited")),
    ('This agreement is made between Regional Social Insurance Office (Demo) (the "Client") and '
     'Kvarnby Print & Media AB (the "Supplier").',
     ("Regional Social Insurance Office (Demo)", "Kvarnby Print & Media AB")),
    ("Memorandum of Understanding\nBetweenNordvik Bygg AB and Ekholm Logistics Oy\n",  # OCR lost a space
     ("Nordvik Bygg AB", "Ekholm Logistics Oy")),
    ('Purchase agreement entered into on 1 May 2020.\nParty A (Buyer): Alpha Trading Co., Ltd. '
     '("Alpha") Address: 1 Main Road Party B: Beta Supply Ltd. Representative:',
     ("Alpha Trading Co., Ltd", "Beta Supply Ltd")),
])
def test_contract_parties_from_real_world_preamble_shapes(text, expected):
    assert _parties(text) == expected


@pytest.mark.parametrize("text", [
    # Boilerplate far into the text: rules-1.1.0 returned sentence fragments here with
    # confidence 0.72, above the field threshold, so they were shown without a flag.
    "1. Scope\n" + "The Supplier shall deliver the goods. " * 200
    + "This Agreement constitutes the entire agreement between the parties with respect to the subject"
      " matter hereof and supersedes all prior agreements.",
    # "between" without an agreement word before it is not a preamble.
    "Support is available between 9:00 and 17:00 on weekdays.",
    # A defined term, not a party.
    "The Agreement sets out terms under which the Licensor provides Maintenance (as defined below) and "
    "Support Services (as defined below).",
])
def test_contract_parties_are_not_taken_from_boilerplate(text):
    assert _parties(text) == (None, None)


def test_contract_party_list_does_not_merge_two_parties():
    text = "STRATEGIC ALLIANCE AGREEMENT Among ALPHA BANKING CORPORATION, BETA SECURITIES INC. And GAMMA LP"
    party_a, _ = _parties(text)
    assert party_a == "ALPHA BANKING CORPORATION"


@pytest.mark.parametrize(("raw", "expected"), [
    ("Regional Social Insurance Office (Demo)", "Regional Social Insurance Office (Demo)"),
    ('"Alpha AB".', "Alpha AB"),
    ("Office (Demo", "Office (Demo"),
    ("Beta Oy (", "Beta Oy"),
    ("Gamma Ltd)", "Gamma Ltd"),
])
def test_clean_name_keeps_balanced_brackets(raw, expected):
    """Regression: "(Demo)" lost its closing bracket, so every labelled agency name was wrong."""
    assert parsers.clean_name(raw)[0] == expected
