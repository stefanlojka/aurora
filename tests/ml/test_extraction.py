import random
import time

import pytest

from app.workflows.schemas import DOCUMENT_TYPES
from ml.datasets.synthetic import LABELS, Values, generate_corpus
from ml.extraction import missed, parsers
from ml.extraction.extractor import (
    DATE_ORDER_UNKNOWN,
    FIELDS,
    LIKELY_MISSED,
    NAME_IMPLAUSIBLE,
    NUMBER_CUT_OFF,
    START_IS_AGREEMENT_DATE,
    RuleBasedExtractor,
    is_letterhead,
    payment_days,
)
from ml.extraction.opening import OPENING


def test_the_extractor_covers_every_field_of_every_type():
    assert set(FIELDS) == set(DOCUMENT_TYPES)
    # The model doesn't predict a receipt yet: only a reviewer sets that type (docs/ai-ml.md).
    assert set(LABELS) == set(DOCUMENT_TYPES) - {"receipt"}
    for name, defs in FIELDS.items():
        assert {d.name for d in defs} == {s.name for s in DOCUMENT_TYPES[name]}


@pytest.mark.parametrize(("raw", "iso"), [
    ("2026-03-01", "2026-03-01"), ("01.03.2026", "2026-03-01"), ("1 March 2026", "2026-03-01"),
    ("March 1, 2026", "2026-03-01"), ("31/12/2025", "2025-12-31"),
    # Abbreviated months (rules-1.3.0, from FATURA's invoices).
    ("14-Apr-2022", "2022-04-14"), ("14 Apr 2022", "2022-04-14"), ("Apr 14, 2022", "2022-04-14"),
    ("Sept. 7, 1999", "1999-09-07"), ("7 September 1999", "1999-09-07"),
    # Year first with slashes, and dashes (rules-1.9.0).
    ("2024/07/26", "2024-07-26"), ("2024/7/4", "2024-07-04"),
    ("07-26-2024", "2024-07-26"), ("26-07-2024", "2024-07-26"), ("07-04-2024", "2024-04-07"),
])
def test_date_parsing(raw, iso):
    value, quality = parsers.parse_date(raw)
    assert value == iso and quality > 0


def test_invalid_dates_are_not_parsed():
    assert parsers.parse_date("31.02.2026")[0] is None
    assert parsers.parse_date("2024/26/07")[0] is None  # after the year, the month comes first
    assert parsers.parse_date("2024/07/04", "dmy")[0] == parsers.parse_date("2024/07/04", "mdy")[0] == "2024-07-04"


def _due(printed: str, rest: str = "") -> tuple[str | None, tuple[str, ...]]:
    e = _field("invoice", "due_date", f"INVOICE\nInvoice date: 2024-07-01\nDue date: {printed}\n{rest}")
    return e.value, e.review_hints


@pytest.mark.parametrize(("printed", "value", "hints"), [
    ("2024-07-26", "2024-07-26", ()), ("07/26/2024", "2024-07-26", ()), ("July 26, 2024", "2024-07-26", ()),
    ("2024/07/26", "2024-07-26", ()), ("2024/07/04", "2024-07-04", ()),
    ("07-26-2024", "2024-07-26", ()), ("26-07-2024", "2024-07-26", ()),
    ("07-04-2024", "2024-04-07", (DATE_ORDER_UNKNOWN,)),
    # Not read, but the empty field isn't silent.
    ("2024.07.26", None, (LIKELY_MISSED,)), ("07/26/24", None, (LIKELY_MISSED,)),
    ("2024/26/07", None, (LIKELY_MISSED,)),
    # A number that only looks like a date, or a part of one. After this label it's worth a question
    # where a date range without spaces could look the same.
    ("INV-12-05-2024", None, (LIKELY_MISSED,)), ("12-05-2024-7", None, (LIKELY_MISSED,)),
    ("555-12-05-2024", None, (LIKELY_MISSED,)), ("12-05-1042", None, (LIKELY_MISSED,)),
    ("12-05-20241", None, ()), ("1042/07/12", None, ()), ("2024/07/261", None, ()), ("2024/07/26/3", None, ()),
    # The OCR's letter in place of a digit: not 2 July, but worth a question.
    ("2024/07/2O", None, (LIKELY_MISSED,)),
])
def test_the_date_formats_of_a_due_date(printed, value, hints):
    assert _due(printed) == (value, hints)


def test_dates_with_dashes_follow_and_show_the_documents_order():
    assert _due("07-04-2024", "Delivered 07/26/2024\n") == ("2024-07-04", ())
    assert _due("07/04/2024", "Delivered 07-26-2024\n") == ("2024-07-04", ())
    assert _due("07/04/2024", "Delivered 26-07-2024\n") == ("2024-04-07", ())
    # A reference says nothing about the order.
    assert _due("07/04/2024", "Reference A-07-26-2024\n") == ("2024-04-07", (DATE_ORDER_UNKNOWN,))


@pytest.mark.parametrize("period", ["2024/07/01 - 2024/07/26", "01-07-2024 - 26-07-2024"])
def test_a_period_in_the_new_formats(period):
    text = f"MEDICAL CERTIFICATE\nPeriod of incapacity: {period}\n"
    assert _field("medical_certificate", "incapacity_from", text).value == "2024-07-01"
    assert _field("medical_certificate", "incapacity_to", text).value == "2024-07-26"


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


def test_norwegian_15_char_iban_is_extracted():
    text = "Invoice Total: NOK 1 200.00\nIBAN: NO93 8601 1117 947\n"
    (iban,) = [e for e in RuleBasedExtractor().extract("invoice", [text], [None]) if e.name == "iban"]
    assert iban.value == "NO9386011117947"


def test_only_a_norwegian_iban_has_15_characters():
    """Another country's is one cut short by a misread character, as on a poor synthetic scan."""
    assert parsers.normalize_iban("SE08 7489 8647 873")[0] is None
    text = "Please pay to IBAN: SE08 7489 8647 873) 4919 2028\nPayment terms: 14 days net."
    (iban,) = [e for e in RuleBasedExtractor().extract("invoice", [text], [None]) if e.name == "iban"]
    assert iban.value is None


@pytest.mark.parametrize(("raw", "clean", "expected"), [
    ("August 15; 2024", "August 15, 2024", "2024-08-15"),
    ("Aug. 15. 2024", "Aug. 15, 2024", "2024-08-15"),
    ("June 14.2026", "June 14,2026", "2026-06-14"),
])
def test_a_month_date_whose_comma_a_scan_damaged_is_read_less_certainly(raw, clean, expected):
    assert parsers.DATE_RE.fullmatch(raw)
    assert parsers.parse_date(raw) == (expected, parsers.DAMAGED_COMMA_QUALITY)
    assert parsers.parse_date(clean)[1] > parsers.DAMAGED_COMMA_QUALITY


@pytest.mark.parametrize("text", ["March 15. 1500.00", "May 3. 1066", "June 14. 20260"])
def test_a_month_and_a_number_after_a_full_stop_is_not_a_date(text):
    assert not parsers.DATE_RE.search(text)


def test_a_sick_leave_end_date_whose_comma_a_scan_damaged_is_read():
    """The old sample certificate scan, read by Tesseract."""
    text = ("Patient: Nora Karlsson\nI certify that the patient has been examined and is unfit for work "
            "from 2024-07-26 to August 15; 2024.\nPhysician: Dr. Linnea Bergman")
    found = {e.name: e for e in RuleBasedExtractor().extract("medical_certificate", [text], [None])}
    assert (found["incapacity_from"].value, found["incapacity_to"].value) == ("2024-07-26", "2024-08-15")
    assert found["incapacity_to"].confidence < found["incapacity_from"].confidence


@pytest.mark.parametrize("line", ["Total: - 500.00", "Total: ( 500.00 )"])
def test_spaced_negative_or_bracketed_amounts_are_flagged_unclear(line):
    (total,) = [e for e in RuleBasedExtractor().extract("invoice", [line], [None]) if e.name == "total_amount"]
    assert "amount_unclear" in total.review_hints


def test_subtotal_check_uses_last_subtotal_before_total():
    text = "Subtotal: 100.00\nSubtotal: 500.00\nTotal: 600.00\n"
    (total,) = [e for e in RuleBasedExtractor().extract("invoice", [text], [None]) if e.name == "total_amount"]
    assert total.value == "600.00"
    assert "total_far_from_subtotal" not in total.review_hints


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


# --- invoices (rules-1.3.0, developed on FATURA's training sample) -------------------------


def _invoice(text, **kwargs):
    return {e.name: e for e in RuleBasedExtractor().extract("invoice", [text], **kwargs)}


@pytest.mark.parametrize(("text", "date"), [
    ("Tel:+(033)917-7946 Date: 25-Oct-2018\n", "2018-10-25"),  # OCR joined two columns
    ("Due Date: 25-Oct-2018\n", None),
    ("Ship date: 25-Oct-2018\n", None),
])
def test_a_date_label_inside_a_line_is_the_invoice_date_unless_it_names_another_date(text, date):
    assert _invoice(text)["invoice_date"].value == date


def test_invoice_dates_with_abbreviated_months_and_an_invoice_id():
    got = _invoice("INVOICE ID INV/78-64/532\nInvoice Date: 14-Apr-2022\nDue Date : 19-Mar-2002\n")
    assert got["invoice_number"].value == "INV/78-64/532"
    assert (got["invoice_date"].value, got["due_date"].value) == ("2022-04-14", "2002-03-19")


@pytest.mark.parametrize(("text", "total"), [
    ("Note:Total payment due in 14 days.\nSUB_TOTAL : 885.25 USD\nTOTAL : 870.74 USD\n", "870.74"),
    ("TOTAL : 677.45 USD\nBALANCE DUE : 677.33 USD\n", "677.33"),  # the amount due wins
    ("Montgomery, Harrison and Vaughan AMOUNT_DUE : 595.57 USD\n", "595.57"),
    ("Total in words: eight hundred\nTOTAL: 19.12 EUR\n", "19.12"),
    # "SUB_TOTAL" as Tesseract with Swedish data reads it
    ("SUB TOTAL : 856.82 EUR\nTAX:VAT (5.95%): 50.95 EUR\nTOTAL : 879.92 EUR\n", "879.92"),
    ("Sub-total: 856.82 EUR\nTotal 879.92 EUR\n", "879.92"),
])
def test_invoice_totals_from_labels_not_from_sentences(text, total):
    assert _invoice(text)["total_amount"].value == total


def test_a_number_of_days_is_never_a_total():
    assert _invoice("Total payment due in 14 days.\n")["total_amount"].value is None


@pytest.mark.parametrize(("text", "vendor"), [
    ("INVOICE\nFaulkner LLC\nBill to: Jensen Group\n", "Faulkner LLC"),
    ("Buchanan and Sons\n831 Harrison Manors\n", "Buchanan and Sons"),
    ("INVOICE\nBerg, Ward and Wright\nAddress:5776 Whitney Meadow\n", "Berg, Ward and Wright"),
    ("Woods-Gibbs\n\u2018Address:696 Thompson Forest\n", "Woods-Gibbs"),  # OCR quote mark
    ("TAX INVOICE\nKirk, Murphy and Daniels\nInvoice Date: 03-Nov-2021\n", "Kirk, Murphy and Daniels"),
    ("INVOICE\nPhillips, Thomas and Malone F q\nBuyer :Ariel Davis\n", "Phillips, Thomas and Malone"),
    # The OCR joined the letterhead to the next column.
    ("Jensen Group TAX INVOICE\nAddress:496 Buck Rest\n", "Jensen Group"),
    ("Fernandez PLC Address:2942 Gary Village\n", "Fernandez PLC"),
    ("Berg, Ward and Wright Buyer :Matthew Peterson\n", "Berg, Ward and Wright"),
    ("Patel-Reid INVOICE ID INV15982624\n", "Patel-Reid"),
])
def test_vendor_names_by_legal_form_or_letterhead(text, vendor):
    got = _invoice(text)["vendor_name"]
    assert got.value == vendor
    assert "vendor_unlabelled" in got.review_hints  # it could be the customer


def test_a_labelled_vendor_is_not_flagged():
    got = _invoice("Supplier: Nordvik Media Group\nBill to: Jensen Group\n")["vendor_name"]
    assert (got.value, got.review_hints) == ("Nordvik Media Group", ())


@pytest.mark.parametrize("text", [
    "Billing Address:\nKXYZ\nInvoice #\n",                    # "Billing" before "Address:"
    "Remit Address: KXYZ\n",
    "INVOICE\nAlt Order #\nSpecial Handling\n",               # a label under the title
    "INVOICE\nBroadcast\nCash\nBilling Calendar\n",          # a billing type under the title
])
def test_a_label_is_never_the_vendor(text):
    assert _invoice(text)["vendor_name"].value is None


def test_a_label_word_inside_a_name_is_kept():
    assert _invoice("Office Products Ltd\n12 Main Street\n")["vendor_name"].value == "Office Products Ltd"


@pytest.mark.parametrize("text", [
    "Billing Address:\nFjordby Media LLC\n12 Main Street\n",
    "Fjordby Media, LLC\nOrder # 1042\nBill to: Fjordby Media LLC\n",  # named again as the customer
])
def test_the_customer_is_not_the_vendor(text):
    assert _invoice(text)["vendor_name"].value is None


@pytest.mark.parametrize("line", ["REMIT TO Nordvik Media Group Inc", "REMIT TONordvik Media Group Inc"])
def test_remit_to_is_not_part_of_the_name(line):
    text = f"Invoice Date: 03-Nov-2021\n{line}\nPO Box 12\n"
    got = _invoice(text)["vendor_name"]
    assert got.value == got.raw_value == "Nordvik Media Group Inc"
    assert text[got.span_start:got.span_end] == got.raw_value


def test_no_weaker_candidate_replaces_a_rejected_vendor():
    # "This" from "This invoice" must not appear because "Alt Order" was rejected.
    assert _invoice("INVOICE\nAlt Order #\nThis invoice is payable now\n")["vendor_name"].value is None


@pytest.mark.parametrize("text", [
    "Bill to: Jensen Group\n",                                # a labelled other party
    "Buyer Johnathan Black\nAddress:12 Main Street\n",       # the buyer's colon was lost
    "COMMERCIAL INVOICE\nAddress:12 Main Street\n",          # a heading
    "INVOICE\nInvoice Date: 03-Nov-2021\n",                   # a label under the title
    "INVOICE\nBill To Jensen Group\n",                        # the buyer under the title
    "COMMERCIAL INVOICE\nINVOICE # 7800-657\n",               # no name at all
    "SF\nAddress:12 Main Street\n",                           # too short to be a name
])
def test_lines_that_are_not_the_vendor_are_not_taken(text):
    assert _invoice(text)["vendor_name"].value is None


INVOICE_TEXT = "Invoice number INV-1042\nAmount 870.74\nTOTAL : 870.74 USD\n"


def _words(text, low=()):
    """One (start, end, confidence) per word, with the listed words read at 0.3."""
    out, pos = [], 0
    for word in text.split():
        start = text.index(word, pos)
        pos = start + len(word)
        out.append((start, pos, 0.3 if word in low else 0.95))
    return [out]


def test_a_value_read_from_a_low_confidence_word_gets_a_review_hint():
    got = _invoice(INVOICE_TEXT, page_confidences=[0.9],
                   page_words=_words(INVOICE_TEXT, low={"INV-1042", "870.74"}))
    assert got["invoice_number"].review_hints == ("ocr_low_confidence",)
    # Amounts are left out: misread amounts weren't read with lower confidence than correct ones.
    assert got["total_amount"].review_hints == ()


def test_confident_words_text_layers_and_missing_words_add_no_hint():
    confident = _invoice(INVOICE_TEXT, page_words=_words(INVOICE_TEXT))
    text_layer = _invoice(INVOICE_TEXT, page_words=[[(0, 7, None), (8, 14, None), (15, 23, None)]])
    no_words = _invoice(INVOICE_TEXT)
    for got in (confident, text_layer, no_words):
        assert got["invoice_number"].review_hints == ()


def test_a_currency_code_wins_over_a_symbol_the_ocr_made_from_a_digit():
    got = _invoice("SUB_TOTAL : 503.35 EUR\nTOTAL : $22.34 EUR\n")  # printed "522.34 EUR"
    assert got["currency"].value == "EUR"
    assert "currency_marks_doubled" in got["total_amount"].review_hints


def test_a_symbol_alone_still_gives_the_currency():
    got = _invoice("TOTAL : $522.34\n")
    assert got["currency"].value == "USD" and got["total_amount"].review_hints == ()


@pytest.mark.parametrize(("text", "flagged"), [
    ("SUB_TOTAL : 551.16 USD\nTOTAL : 57.76 USD\n", True),          # first digit lost
    ("SUB_TOTAL : 191.95 $\nTOTAL: 197.108\n", True),               # "$" read as "8"
    ("SUB_TOTAL : 1153.32 EUR\nDISCOUNT: 44.63\nTOTAL : 1147.85 EUR\n", False),
    ("SUB_TOTAL : 412.04 EUR\nTAX:VAT (6.01%): 24.78 EUR\nTOTAL : 436.82 EUR\n", False),
    ("TOTAL : 57.76 USD\n", False),                                   # no subtotal to compare
    ("Total agreement be. 3.64\nSUB_TOTAL : 1028.31 EUR\n", True),  # a "total" above the subtotal
])
def test_a_total_far_from_the_subtotal_is_flagged(text, flagged):
    hints = _invoice(text)["total_amount"].review_hints
    assert ("total_far_from_subtotal" in hints) is flagged


# --- rules-1.6.0: order contracts of US broadcasters (invented texts, VRDU's shapes) ---------


def _contract(text, conf=None):
    return {e.name: e for e in RuleBasedExtractor().extract("contract", [text], [conf])}


@pytest.mark.parametrize(("text", "number"), [
    ("Contract / Revision\n2005111 /\nEstimate #", "2005111"),
    ("Contract/Revision 2005111 / 2", "2005111"),
    ("Contract / Revision Alt Order #\n150111 / 06308111", "150111"),
    ("Contract # 26800111 CPE: AB/CD", "26800111"),
    ("Contract / Revision\n05/28/20", None),
    ("Contract #\nSchedule Dates 02/26/20", None),       # the value is somewhere else
    ("Alt Order #\n26802111", None),
    # A house number: a word follows it. "I" is the OCR's "/".
    ("Contract / Revision\n2960 North Example Street", None),
    ("Contract / Revision\n2960 N. Example Street", None),
    ("Contract / Revision\n2960 Östra gatan", None),
    ("Contract / Revision\n2005111 I", "2005111"),
])
def test_contract_number_of_an_order_contract(text, number):
    assert _contract(text)["contract_number"].value == number


@pytest.mark.parametrize(("text", "period"), [
    ("Contract Dates 05/28/20 - 06/01/20", ("2020-05-28", "2020-06-01")),
    ("Schedule Dates 02/26/20-03/03/20", ("2020-02-26", "2020-03-03")),
    ("Flight: 6/30/2020 - 7/6/2020", ("2020-06-30", "2020-07-06")),
    # Another column's heading between the label and the range
    ("Contract Dates\nOriginal Date / Revision\n05/28/20 - 06/01/20", ("2020-05-28", "2020-06-01")),
    ("Contract Dates\n10/30/42 - 11/05/12", (None, None)),   # the OCR misread a year
    ("Contract Dates\n13/45/20 - 14/50/20", (None, None)),
    ("The flight of 05/28/20 - 06/01/20", (None, None)),
    ("Start Date End Date\n05/28/20 06/01/20", (None, None)),  # a line item, not the period
])
def test_contract_period_from_one_range(text, period):
    found = _contract(text)
    assert (found["start_date"].value, found["end_date"].value) == period


def test_contract_period_keeps_its_place_and_flags_an_unknown_date_order():
    text = "Contract Dates 05/06/20 - 07/08/20"
    start, end = _contract(text)["start_date"], _contract(text)["end_date"]
    assert text[start.span_start:start.span_end] == "05/06/20"
    assert text[end.span_start:end.span_end] == "07/08/20"
    assert start.review_hints == end.review_hints == (DATE_ORDER_UNKNOWN,)
    # Another date on the page settles it, also with a two-digit year
    clear = _contract(text + "\nPrint Date 05/28/20")["start_date"]
    assert clear.value == "2020-05-06" and not clear.review_hints


def test_a_labelled_start_date_wins_over_a_range():
    found = _contract("Start date: 2026-01-15\nContract Dates 05/28/20 - 06/01/20")
    assert found["start_date"].value == "2026-01-15" and found["end_date"].value is None


@pytest.mark.parametrize(("text", "start"), [
    ("Valid from 23/06/2024 until 23/06/2026.", "2024-06-23"),
    ("This agreement is valid from 1 May 2025\nuntil 2028-04-30.", "2025-05-01"),
    ("Released 2007-09-28. Valid from 2007-11-01  04798372", None),    # an attachment's own date
    ("Valid from 1 May 2025 until further notice", None),
    ("Invalid from 2025-05-01 until 2026-05-01", None),
    ("Valid from 2025-05-01 until 2026-04-30\nStart date: 2025-06-01", "2025-06-01"),  # the label wins
])
def test_contract_start_date_from_valid_from_and_until(text, start):
    assert _contract(text)["start_date"].value == start


def test_valid_from_keeps_its_place_and_flags_an_unknown_date_order():
    text = "Valid from 05/09/2024 until 2026-09-05"
    start = _contract(text)["start_date"]
    assert text[start.span_start:start.span_end] == "05/09/2024"
    assert start.review_hints == (DATE_ORDER_UNKNOWN,)


@pytest.mark.parametrize(("text", "value"), [
    ("Totals 68 $70,275.00", "70275.00"),
    ("Totals 23.30 38 $23,580.00", "23580.00"),       # rating, spots, gross amount
    ("Grand Total: 24 $1,540.00", "1540.00"),
    ("$12,350.00 Grand Total: 30", "12350.00"),
    ("Gross Total $1,080.00 Total Spots", "1080.00"),
    ("Net Total $1,309.00", None),
    ("Totals 68", None),
])
def test_contract_value_is_the_gross_total(text, value):
    assert _contract(text)["contract_value"].value == value


def test_two_digit_years_are_read_only_where_a_contract_rule_asks():
    invoice = {e.name: e.value for e in RuleBasedExtractor().extract(
        "invoice", ["Invoice date: 05/28/20\nContract / Revision 2005111"], [None])}
    assert invoice["invoice_date"] is None


# --- rules-1.6.0: values beside their label, by the words' places on the page ----------------


def _placed(*lines):
    """(text, boxes) of a page from words with their place, in the order of the PDF's text:
    (word, x0, y0). A word is 0.01 wide per character and 0.012 high."""
    text, boxes = "", []
    for word, x, y in lines:
        text += word + "\n"
        start = len(text) - len(word) - 1
        boxes.append((start, start + len(word), (x, y, x + 0.01 * len(word), y + 0.012)))
    return text, boxes


def _contract_number(*pages, conf=None):
    texts, boxes = zip(*pages, strict=True)
    found = RuleBasedExtractor().extract("contract", list(texts), [conf] * len(texts),
                                         page_boxes=list(boxes))
    return next(e for e in found if e.name == "contract_number")


# The labels come first in the text and the values later, as in the PDFs this is for.
HASH = [("Contract", 0.28, 0.034), ("#", 0.365, 0.034), ("Estimate", 0.28, 0.06), ("#", 0.365, 0.06)]


def test_a_number_right_of_its_label_is_found_where_the_text_separates_them():
    text, boxes = _placed(*HASH, ("7777", 0.39, 0.06), ("26800111", 0.39, 0.035))
    assert _contract(text)["contract_number"].value is None      # the text alone isn't enough
    found = _contract_number((text, boxes))
    assert found.value == "26800111" and found.page_number == 1
    assert text[found.span_start:found.span_end] == "26800111"   # highlighted where it stands


@pytest.mark.parametrize("words", [
    [*HASH],                                                     # no value
    [*HASH, ("26800111", 0.39, 0.08)],                           # on another line
    [*HASH, ("26800111", 0.60, 0.034)],                          # in another column
    [*HASH, ("26800111", 0.15, 0.034)],                          # left of the label
    [*HASH, ("Draft", 0.39, 0.034), ("26800111", 0.46, 0.034)],  # something else comes first
    [*HASH, ("05/28/20", 0.39, 0.034)],
    [("Contract", 0.28, 0.034), ("2026", 0.38, 0.034)],          # a year in a heading
    [("Contract", 0.28, 0.034), ("26800111", 0.60, 0.034)],      # no "#" or ":", and far away
    [("Contracts", 0.28, 0.034), ("26800111", 0.39, 0.034)],
])
def test_a_number_that_is_not_beside_a_contract_label_is_not_taken(words):
    assert _contract_number(_placed(*words)).value is None


def test_the_word_contract_alone_is_weaker_evidence():
    plain = _contract_number(_placed(("Contract", 0.28, 0.034), ("26800111", 0.38, 0.034)))
    far = _contract_number(_placed(("Contract:", 0.28, 0.034), ("26800111", 0.60, 0.034)))
    hashed = _contract_number(_placed(*HASH, ("26800111", 0.39, 0.034)))
    assert plain.value == far.value == hashed.value == "26800111"
    assert plain.confidence == far.confidence < hashed.confidence
    both = _placed(*HASH, ("26800111", 0.39, 0.034),
                   ("Contract", 0.28, 0.5), ("99999111", 0.38, 0.5))
    assert _contract_number(both).value == "26800111"


def test_different_numbers_beside_the_same_label_give_none():
    first, same = _placed(*HASH, ("26800111", 0.39, 0.034)), _placed(*HASH, ("26800111", 0.39, 0.035))
    other = _placed(*HASH, ("26800222", 0.39, 0.034))
    assert _contract_number(first, same).value == "26800111"
    assert _contract_number(first, other).value is None
    # Nor does weaker evidence decide between them
    plain = _placed(("Contract", 0.28, 0.034), ("26800111", 0.38, 0.034))
    assert _contract_number(first, other, plain).value is None


def test_the_place_is_only_used_where_the_text_gives_no_number():
    text, boxes = _placed(*HASH, ("26800111", 0.39, 0.034))
    text += "Contract number: AB-2026-17"
    assert _contract_number((text, boxes)).value == "AB-2026-17"


def test_a_page_without_boxes_is_read_as_text_and_ocr_confidence_still_counts():
    page = _placed(*HASH, ("26800111", 0.39, 0.034))
    assert _contract_number((page[0], None)).value is None
    assert _contract_number(("no words", None), page).page_number == 2
    assert _contract_number(page, conf=0.6).confidence < _contract_number(page).confidence


# --- likely misses (rules-1.8.0): an empty optional field whose label and value are printed ---

def _field(doc_type, name, *pages):
    return next(e for e in RuleBasedExtractor().extract(doc_type, list(pages), [None] * len(pages))
                if e.name == name)


@pytest.mark.parametrize(("doc_type", "name", "text", "label"), [
    ("contract", "end_date", "Order 17\nFlight\nWeekly\n04/06/26 to 05/03/26\n", "Flight"),
    ("contract", "end_date", "Order 17\nFlight 04/06/26-05/03/26\nWeekly\n", "Flight"),
    ("contract", "end_date", "Station copy\nEnd Date  Buyer  Office\n05/03/26  Team 4  North\n", "End Date"),
    ("contract", "contract_value", "Spots and totals\nweek 1\n1,250.00\n", "totals"),
    ("contract", "contract_value", "Grand Total: 24 spots\n", "Grand Total"),
    ("invoice", "due_date", "INVOICE 7\nPay before\nthe bank closes on\n2026-05-03\n", "Pay before"),
])
def test_a_label_with_a_value_after_it_marks_an_empty_field_as_likely_missed(doc_type, name, text, label):
    e = _field(doc_type, name, "Cover page", text)
    assert e.review_hints == (LIKELY_MISSED,)
    assert e.page_number == 2 and text[e.span_start:e.span_end] == label
    # The value isn't proposed.
    assert e.value is None and e.raw_value is None and e.confidence == 0.0


@pytest.mark.parametrize(("doc_type", "name", "text"), [
    # No label, or a label that says the end in words.
    ("contract", "end_date", "Signed in Lund on 04/06/26\n"),
    ("contract", "end_date", "The expiration date is five years after the start.\n"),
    # Not an amount: a clause, a percentage, a number of days.
    ("contract", "contract_value", "Deductions from the contract price (9) are excluded.\n"),
    ("contract", "contract_value", "A fee of the contract price, 15 % at most, applies.\n"),
    ("contract", "contract_value", "The contract price is payable within 30 days.\n"),
    # After a blank line something else begins.
    ("contract", "end_date", "as of the termination date.\n\n12\nFiled 04/06/26\n"),
    # Part of a longer number, and too far away.
    ("contract", "end_date", "End Date\nRef 104/06/2611\n"),
    ("contract", "end_date", "End Date " + "x" * 80 + " 04/06/26\n"),
])
def test_a_label_without_a_fitting_value_close_behind_it_adds_no_hint(doc_type, name, text):
    e = _field(doc_type, name, text)
    assert (e.value, e.review_hints, e.page_number, e.span_start) == (None, (), None, None)


@pytest.mark.parametrize(("doc_type", "name", "text", "label"), [
    # The label is damaged: a misread letter, or a stray mark.
    ("invoice", "due_date", "Payrnent due: 2026-05-03\n", "Payrnent due"),
    ("invoice", "due_date", "Payment. due: 2026-05-03\n", "Payment. due"),
    ("invoice", "due_date", "Invoice date: 2026-04-01\nDue: date: 12 April 2026\n", "Due: date"),
    ("contract", "contract_value", "The contract vaiue is 1,817,617.00 SEK.\n", "contract vaiue"),
    ("correspondence", "reference_number", "Our refcrence: REF/2026/0712\n", "Our refcrence"),
    ("correspondence", "reference_number", "Our reference; REF49073\n", "Our reference"),
    # The value is.
    ("invoice", "due_date", "Due date: 20.06 2026\n", "Due date"),
    ("invoice", "due_date", "Due date: June 14: 2026\n", "Due date"),  # with a full stop, read since 1.19.0
    ("invoice", "due_date", "Payment due: Märch 5, 2023\n", "Payment due"),
    ("contract", "end_date", "It remains in force until 2025-03-3O.\n", "in force until"),
    ("contract", "end_date", "Valid from 2024-10-22 until 22:10 2025.\n", "until"),
    ("correspondence", "reference_number", "Reference: REF 2023-05994\n", "Reference"),
])
def test_a_label_or_value_that_the_scan_damaged_marks_an_empty_field_too(doc_type, name, text, label):
    e = _field(doc_type, name, "Cover page", text)
    assert e.value is None and e.review_hints == (LIKELY_MISSED,)
    assert e.page_number == 2 and text[e.span_start:e.span_end] == label


@pytest.mark.parametrize(("doc_type", "name", "text"), [
    # Another word, not a misread one.
    ("contract", "end_date", "Signature and date 04/06/26\n"),
    ("invoice", "due_date", "Pay my 2026-05-03 invoice\n"),
    # Nothing is damaged, and there is no value.
    ("contract", "end_date", "It remains in force until further notice, as agreed in 2025.\n"),
    ("correspondence", "reference_number", "Please contact us quoting the reference above.\n"),
    ("correspondence", "reference_number", "Your reference: none\n"),
    # A damaged label, with nothing that fits close behind it.
    ("invoice", "due_date", "Payrnent due: on receipt\n\n2026-05-03\n"),
])
def test_other_words_and_labels_without_a_value_are_not_damaged_ones(doc_type, name, text):
    assert _field(doc_type, name, text).review_hints == ()


def test_a_damaged_label_before_the_value_of_another_field_is_not_a_miss():
    text = "INVOICE\nPayrnent due in 14 days. Invoice date: 2026-05-03\n"
    assert _field("invoice", "invoice_date", text).value == "2026-05-03"
    assert _field("invoice", "due_date", text).review_hints == ()


def test_the_value_of_another_field_is_not_a_missed_one():
    text = "INVOICE\nTotal payment due in 14 days.\nInvoice Date: 2026-05-03\n"
    assert _field("invoice", "invoice_date", text).value == "2026-05-03"
    assert _field("invoice", "due_date", text).review_hints == ()


def test_a_field_with_a_value_and_other_empty_fields_get_no_missed_hint():
    text = "INVOICE\nDue date: 2026-05-03\nPay before\n2026-05-04\nIBAN\nOur reference\n"
    results = RuleBasedExtractor().extract("invoice", [text], [None])
    assert next(e for e in results if e.name == "due_date").value == "2026-05-03"
    assert not any(LIKELY_MISSED in e.review_hints for e in results)


def test_searching_for_missed_values_stays_quick_on_a_long_page():
    # Without a limit on each search, a page like this takes minutes (12,000 labels) or, at this
    # size, over ten seconds.
    page = "grand total (9) " * 4_000
    start = time.perf_counter()
    assert missed.find_label("contract_value", [page], ()) is None
    assert time.perf_counter() - start < 3


@pytest.mark.parametrize("name", sorted(missed.DAMAGED_FIELDS))
@pytest.mark.parametrize("text", ["grand total (9) ", "until 12.", "reference: A", "due   date.  ", "rnrnrn", "1l|!"])
def test_searching_for_damaged_labels_stays_quick_on_a_long_page(name, text):
    start = time.perf_counter()
    assert missed.find_damaged(name, [text * (60_000 // len(text))], ()) is None
    assert time.perf_counter() - start < 3


def _sick_leave(text):
    return tuple(_field("medical_certificate", f, "CERTIFICATE\n" + text).value
                 for f in ("incapacity_from", "incapacity_to"))


@pytest.mark.parametrize(("text", "dates"), [
    # One date can't be read (letters in place of digits, or a digit split off).
    ("She is unfit for work from 25/06/2025 to 2025-O7-12.", ("2025-06-25", None)),
    ("She is unfit for work from 10/O6/2026 to August 6, 2026.", (None, "2026-08-06")),
    ("He is unable to attend work between 3 May 2025 and 2O May 2025.", ("2025-05-03", None)),
    ("Period of incapacity: 2026-0S-07 - August 25, 2026", (None, "2026-08-25")),
    ("Period of incapacity: 15 June 2025 -202S-09-27", ("2025-06-15", None)),
    ("incapacitated for more than three\nconsecutive, full calendar days from: 07/22/2026 (mmidd/yyyy) "
     "to 09/2 0/2026 (mm/dd/yyyy).", ("2026-07-22", None)),
    ("incapacitated for more than three\nconsecutive, full calendar days from: 07/2 2/2026 (mmidd/yyyy) "
     "to 09/20/2026 (mm/dd/yyyy).", (None, "2026-09-20")),
    # The words around them are misread.
    ("Pcriod of incapacity: 16/08/2023 - 2023-10-17", ("2023-08-16", "2023-10-17")),
    ("Periodof íncapacity: March 4, 2024 - 20/03/2024", ("2024-03-04", "2024-03-20")),
    ("He is unfitfor work frorn 22 March 2025\nto 15 May 2025.", ("2025-03-22", "2025-05-15")),
    ("She is unfit for work frorn 18/10/2026 to Dccember 8, 2O26.", ("2026-10-18", None)),
])
def test_sick_leave_dates_are_read_one_at_a_time(text, dates):
    assert _sick_leave(text) == dates


@pytest.mark.parametrize("text", [
    # Dates beside other wording.
    "Patient since 3 May 2025.\nTreated from 4 May 2025 to 2O May 2025.",
    "The patient was incapacitated. Discharged from 3 May 2025 on.",
    "Unfit for work.\nNext visit: 3 May 2025",
    "Unfit for work from today. Next visit between 1l May 2025 and 2O May 2025.",
    # A part of something longer.
    "Period of incapacity: 2025/1/1l - 2025/2/2O",
    "Unfit for work from 2025/1/1l to 2025/2/2O.",
    # Neither can be read, and the date behind them is another one.
    "Unfit for work from 2O25-01-03 to 2O25-02-03 and reviewed until 3 May 2025.",
])
def test_other_dates_are_never_taken_for_a_sick_leave_date(text):
    assert _sick_leave(text) == (None, None)


def test_a_readable_sick_leave_period_goes_before_a_single_date():
    text = ("Unfit for work from 3 May 2025 to 2O May 2025.\n"
            "Period of incapacity: 2025-06-01 - 2025-06-20\n")
    assert _sick_leave(text) == ("2025-06-01", "2025-06-20")


def test_searching_for_sick_leave_dates_stays_quick_on_a_long_page():
    for words in ("unfit for work from 1 ", "incapacitated from ", "period of incapacity: 1 "):
        start = time.perf_counter()
        assert _sick_leave(words * 4_000) == (None, None)
        assert time.perf_counter() - start < 3


@pytest.mark.parametrize(("raw", "amount"), [
    ("100.5", "100.50"), ("1,234.5", "1234.50"), ("1.234,5", "1234.50"), ("12,5", "12.50"), (".50", "0.50")])
def test_one_decimal_is_not_ten_times_the_amount(raw, amount):
    assert parsers.parse_amount(raw) == (amount, 0.5)


@pytest.mark.parametrize("raw", [".,", "", "SEK", " . "])
def test_an_amount_needs_a_digit(raw):
    assert parsers.parse_amount(raw) == (None, 0.0)


@pytest.mark.parametrize(("printed", "value", "unclear"), [
    ("500.00", "500.00", False), ("$1,500.00", "1500.00", False), ("500.00 SEK", "500.00", False),
    ("500.00. Thank you", "500.00", False), ("500.00 - paid", "500.00", False), ("500, paid", "500.00", False),
    ("-500.00", "500.00", True), ("$ -500.00", "500.00", True), ("-$500.00", "500.00", True),
    ("\u2212500.00", "500.00", True), ("500.00-", "500.00", True), ("500.00 SEK-", "500.00", True),
    ("(500.00)", "500.00", True), ("(USD 500.00)", "500.00", True),
    ("229903.5 SEK", "229903.50", True), ("1,816,745.5", "1816745.50", True),
    ("12.3456", "12.00", True), ("1,23,456.78", "1.23", True), ("29,582,50", "29582.50", True),
])
def test_an_amount_that_is_not_clear_is_reviewed(printed, value, unclear):
    """Whatever the field threshold: 0.95 times the low quality is exactly 0.475, which passes."""
    total = _invoice(f"Invoice number: A-1234\nTotal {printed}\n")["total_amount"]
    assert total.value == value
    assert ("amount_unclear" in total.review_hints) is unclear


@pytest.mark.parametrize(("printed", "raw", "value"), [
    ("£412 65", "412 65", "412.65"), ("£1,412 65", "1,412 65", "1412.65"), ("£1 412 65", "1 412 65", "1412.65"),
    ("GBP 412 65", "412 65", "412.65"), ("£412 | 65", "412 | 65", "412.65"), ("£412 65°", "412 65", "412.65"),
])
def test_pence_that_stand_apart_belong_to_the_total(printed, raw, value):
    found = _invoice(f"Invoice number: A-1234\nTOTAL {printed}\nTerms strictly net\n")
    total = found["total_amount"]
    assert (total.raw_value, total.value) == (raw, value)
    assert "amount_unclear" in total.review_hints
    assert found["currency"].value == "GBP"


@pytest.mark.parametrize("printed", [
    "£412 65 £412", "£412 12 months", "£412 6", "£412 65%", "£412 65.00", "£412\n65", "£412 00", "412 65"])
def test_other_digits_behind_a_total_are_not_its_pence(printed):
    total = _invoice(f"Invoice number: A-1234\nTOTAL {printed}\n")["total_amount"]
    assert total.value == "412.00"
    assert "amount_unclear" not in total.review_hints


def test_a_total_with_its_pence_keeps_them():
    assert _invoice("Invoice number: A-1234\nTOTAL £412.65 20\n")["total_amount"].value == "412.65"


@pytest.mark.parametrize("printed", ["1 500,00 KR", "1 500,00 Kr", "1 500,00 kr"])
def test_the_swedish_currency_in_any_case(printed):
    assert _invoice(f"Amount to pay: {printed}\n")["currency"].value == "SEK"


def test_a_period_that_only_fits_month_first_is_read_so():
    from ml.extraction.extractor import shows_month_first

    def period(text):
        found = {e.name: e for e in RuleBasedExtractor().extract("contract", [text])}
        return found["start_date"], found["end_date"]

    text = "Contract Dates 05/06/20 - 06/01/20\n"
    start, end = period(text)
    assert (start.value, end.value) == ("2020-05-06", "2020-06-01")
    assert DATE_ORDER_UNKNOWN in start.review_hints and DATE_ORDER_UNKNOWN in end.review_hints
    assert shows_month_first([text])  # so "all dates are day first" doesn't settle it
    assert not shows_month_first(["Contract Dates 05/06/20 - 06/07/20\n"])
    # Neither order fits, or the document shows the day first: misread.
    assert period("Contract Dates 05/06/20 - 04/05/20\n")[0].value is None
    assert period("Contract Dates 05/06/20 - 06/01/20\nSigned 29/10/2025\n")[0].value is None


def test_a_name_from_two_boxes_does_not_cover_the_labels_between():
    text = "FIRST NAME\nAnna\nMIDDLE NAME\nMaria\nLAST NAME\nBergman\n"
    place = {w: (text.index(w), text.index(w) + len(w)) for w in ("Anna", "Maria", "Bergman")}

    def name(**confidence):
        words = [(*place[w], confidence.get(w, 0.95)) for w in place]
        found = RuleBasedExtractor().extract("application", [text], [0.9], [words])
        return next(e for e in found if e.name == "applicant_name")

    assert name().value == "Anna Bergman" and name().spans == (place["Anna"], place["Bergman"])
    assert name(Maria=0.1).review_hints == ()
    assert name(Bergman=0.1).review_hints == ("ocr_low_confidence",)


@pytest.mark.parametrize("text", [
    "\n" * 20_000, " \n" * 10_000, " " * 20_000, "INVOICE\n" + "Ab " * 7_000 + "!!!!", "from " * 4_000,
    "Aa Bb, " * 3_000, "date " * 4_000, "1 " * 10_000,
])
def test_a_page_of_nothing_much_is_read_quickly(text):
    """Empty lines took 8.6 seconds per 8,000, growing with their square."""
    started = time.perf_counter()
    for doc_type in FIELDS:
        RuleBasedExtractor().extract(doc_type, [text + "end"])
    assert time.perf_counter() - started < 5


def start_date(*pages, **kwargs):
    return {e.name: e for e in RuleBasedExtractor().extract("contract", list(pages), **kwargs)}["start_date"]


@pytest.mark.parametrize(("text", "printed"), [
    ("This Agreement is entered into as of March 1, 2019 by and between", "March 1, 2019"),
    ("This Agreement is made and entered into as of this 1st day of March, 2019, by", "1st day of March, 2019"),
    ("THIS AGREEMENT, dated as of the 1st of March 2019,", "1st of March 2019"),
    ("This Agreement (the \"Agreement\") is made\neffective as of\nMarch 1st, 2019", "March 1st, 2019"),
    ("SERVICES AGREEMENT\nDated: Mar. 1, 2019", "Mar. 1, 2019"),
    ("This Agreement is executed on 1 March 2019 between", "1 March 2019"),
])
def test_the_date_of_the_agreement_is_proposed_as_its_start_and_always_questioned(text, printed):
    got = start_date(text)
    assert (got.value, got.raw_value) == ("2019-03-01", printed)
    assert got.review_hints == (START_IS_AGREEMENT_DATE,)
    assert text[got.span_start:got.span_end] == printed


@pytest.mark.parametrize("text", [
    "This Agreement is dated February 30, 2019 by and between",     # no such day
    "This Agreement is entered into as of March __, 2019 between",  # left open
    "This Agreement is entered into as of March 1, 20195",
    "The Buyer, founded on March 1, 2019, and the Seller",
    "x" * OPENING + " entered into as of March 1, 2019",            # another agreement's, further down
])
def test_other_dates_are_not_taken_for_the_date_of_the_agreement(text):
    assert start_date(text).value is None


def test_the_opening_of_a_contract_may_start_on_its_second_page():
    got = start_date("SERVICES AGREEMENT", "This Agreement is made as of March 1, 2019")
    assert (got.value, got.page_number) == ("2019-03-01", 2)
    assert start_date("x" * OPENING, "This Agreement is made as of March 1, 2019").value is None


@pytest.mark.parametrize("stated", ["Start date: 2019-04-01", "Contract Dates 04/01/19 - 04/30/19"])
def test_a_stated_start_date_wins_over_the_date_of_the_agreement(stated):
    got = start_date(f"This Agreement is made as of March 1, 2019.\n{stated}")
    assert got.value == "2019-04-01" and START_IS_AGREEMENT_DATE not in got.review_hints


def test_a_misread_agreement_date_gets_both_warnings():
    text = "This Agreement is made as of March 1, 2019"
    got = start_date(text, page_confidences=[0.9], page_words=[[(29, 34, 0.9), (35, 37, 0.3), (38, 42, 0.9)]])
    assert got.review_hints == (START_IS_AGREEMENT_DATE, "ocr_low_confidence")


def test_the_opening_sentence_is_read_quickly_whatever_the_page_holds():
    began = time.perf_counter()
    for text in ("made and " * 20_000, "entered into" + "\n" * 100_000, "dated as of this " * 10_000):
        start_date(text)
    assert time.perf_counter() - began < 5


@pytest.mark.parametrize(("printed", "value"), [
    ("REF2 7170", "REF2"), ("REF-2024.63504", "REF-2024"), ("REF-2023:77355", "REF-2023"),
    ("REF-202 3-66002", "REF-202"), ("REF/2025/11 109", "REF/2025/11"),
])
def test_a_number_the_scan_cut_off_is_questioned(printed, value):
    """The rest isn't joined to it: what stands between them may have been a digit, too."""
    e = _field("correspondence", "reference_number", f"Our reference: {printed}\nSubject: Decision")
    assert (e.value, e.review_hints) == (value, (NUMBER_CUT_OFF,))


@pytest.mark.parametrize("printed", ["REFS 1819", "REF- 2026-04338"])
def test_a_number_cut_off_before_its_first_digit_is_missing_and_questioned(printed):
    e = _field("correspondence", "reference_number", f"Our reference: {printed}\nSubject: Decision")
    assert (e.value, e.review_hints) == (None, (LIKELY_MISSED,))


@pytest.mark.parametrize("behind", [
    "", ".", " 10/12/2024", " 12.50", "\n2026-04-01", "   17", ", dated 3 May", " 1,200.00", " 14:30",
])
def test_what_may_follow_a_whole_number_is_no_warning(behind):
    e = _field("correspondence", "reference_number", f"Our reference: REF-2024-63504{behind}")
    assert (e.value, e.review_hints) == ("REF-2024-63504", ())


@pytest.mark.parametrize(("doc_type", "name", "text"), [
    ("invoice", "invoice_number", "INVOICE\nInvoice number: INV-2024.097876"),
    ("contract", "contract_number", "AGREEMENT\nAgreement no.: FA-2026-62 129"),
    ("application", "application_number", "BENEFITS OFFICE\nApplication number: APP-2025 597864"),
])
def test_every_kind_of_number_is_checked_for_lost_digits(doc_type, name, text):
    assert NUMBER_CUT_OFF in _field(doc_type, name, text).review_hints


def test_a_cut_off_number_read_with_low_confidence_gets_both_warnings():
    text = "Our reference: REF2 7170"
    got = {e.name: e for e in RuleBasedExtractor().extract(
        "correspondence", [text], [0.9], [[(0, 3, 0.9), (4, 14, 0.9), (15, 19, 0.3), (20, 24, 0.9)]])}
    assert got["reference_number"].review_hints == (NUMBER_CUT_OFF, "ocr_low_confidence")


@pytest.mark.parametrize("heading", ["APPLICATION", "Application", "CASE", "REQUEST"])
@pytest.mark.parametrize("line", ["Application number: APP-2023-550023", "Application no.: APP-2023-550023"])
def test_a_heading_doesnt_make_the_label_the_application_number(heading, line):
    fields = {f.name: f for f in RuleBasedExtractor().extract("application", [f"{heading}\n{line}\nApplicant: Anna Berg\n"])}
    assert fields["application_number"].value == "APP-2023-550023"


@pytest.mark.parametrize(("doc_type", "name", "text"), [
    ("application", "application_number", "APPLICATION\nApplication number:\nApplicant: Anna Berg"),
    ("invoice", "invoice_number", "INVOICE\nInvoice number:\nSupplier: Berg AB"),
    ("invoice", "invoice_number", "INVOICE\nInvoice no.: Date: 2026-03-01"),
    ("contract", "contract_number", "Contract number:\nParty A: Berg AB"),
    ("correspondence", "reference_number", "Our reference:\nSubject: Your question"),
])
def test_the_word_behind_an_empty_label_is_no_number(doc_type, name, text):
    assert _field(doc_type, name, text).value is None


def test_a_word_before_the_number_doesnt_hide_it():
    text = "Agreement reference below\nContract number: CTR-2026-0042"
    assert _field("contract", "contract_number", text).value == "CTR-2026-0042"


# --- rules-1.16.0: invoice number and date beside their label on the page --------------------

# A PDF's text with the labels first and the values later.
INVOICE_LABELS = [("Invoice", 0.5, 0.05), ("#", 0.575, 0.05), ("Invoice", 0.5, 0.07), ("Date", 0.575, 0.07),
                  ("Invoice", 0.5, 0.09), ("Month", 0.575, 0.09)]


def _placed_invoice(*pages):
    texts, boxes = zip(*pages, strict=True)
    found = RuleBasedExtractor().extract("invoice", list(texts), [None] * len(texts), page_boxes=list(boxes))
    return {e.name: e for e in found}


def test_an_invoice_number_and_date_beside_their_labels_are_found():
    text, boxes = _placed(*INVOICE_LABELS, ("05/28/20", 0.65, 0.07), ("1234567-2", 0.65, 0.051))
    e = _placed_invoice((text, boxes))
    assert (e["invoice_number"].value, e["invoice_date"].value) == ("1234567-2", "2020-05-28")
    assert e["invoice_date"].review_hints == ()
    assert text[e["invoice_number"].span_start:e["invoice_number"].span_end] == "1234567-2"
    alone = _placed_invoice((text, None))                               # the text alone isn't enough
    assert alone["invoice_number"].value is None and alone["invoice_date"].value is None


@pytest.mark.parametrize("words", [
    [],
    [("1234567-2", 0.65, 0.12)],                                 # on another line
    [("Order", 0.65, 0.05), ("1234567", 0.72, 0.05)],            # something else comes first
    [("Draft", 0.65, 0.05)],
    [("05/28/20", 0.65, 0.05)],                                  # a date is no number
])
def test_what_is_not_beside_the_invoice_label_is_no_invoice_number(words):
    assert _placed_invoice(_placed(*INVOICE_LABELS, *words))["invoice_number"].value is None


def test_a_number_in_the_next_column_counts_if_nothing_is_between():
    """Since rules-1.29.0: accounting programs put labels left and values right."""
    text, boxes = _placed(*INVOICE_LABELS, ("1234567-2", 0.85, 0.05))
    assert _placed_invoice((text, boxes))["invoice_number"].value == "1234567-2"


def test_a_date_beside_its_label_that_can_be_read_two_ways_is_questioned():
    words = [*INVOICE_LABELS, ("03/04/20", 0.65, 0.07)]
    unclear = _placed_invoice(_placed(*words))["invoice_date"]
    assert (unclear.value, unclear.review_hints) == ("2020-04-03", (DATE_ORDER_UNKNOWN,))
    # another date on the page shows that the month comes first
    clear = _placed_invoice(_placed(*words, ("05/28/20", 0.1, 0.5)))["invoice_date"]
    assert (clear.value, clear.review_hints) == ("2020-03-04", ())


def test_different_invoice_numbers_or_dates_on_two_pages_give_none():
    def page(number, day):
        return _placed(*INVOICE_LABELS, (number, 0.65, 0.05), (day, 0.65, 0.07))
    e = _placed_invoice(page("1234567-2", "05/28/20"), page("1234567-2", "05/28/20"))
    assert (e["invoice_number"].value, e["invoice_date"].value) == ("1234567-2", "2020-05-28")
    e = _placed_invoice(page("1234567-2", "05/28/20"), page("1234567-3", "05/29/20"))
    assert e["invoice_number"].value is None and e["invoice_date"].value is None


def test_the_place_is_only_used_where_the_text_gives_no_invoice_number():
    text, boxes = _placed(*INVOICE_LABELS, ("1234567-2", 0.65, 0.05), ("05/28/20", 0.65, 0.07))
    e = _placed_invoice((text + "Invoice number: INV-2026-17\nInvoice date: 2026-03-01\n", boxes))
    assert (e["invoice_number"].value, e["invoice_date"].value) == ("INV-2026-17", "2026-03-01")


def test_a_contract_takes_nothing_from_an_invoice_label():
    page = _placed(*INVOICE_LABELS, ("1234567-2", 0.65, 0.05))
    assert _contract_number(page).value is None


@pytest.mark.parametrize(("text", "days"), [
    ("Payment terms: 45 days net. Late payment interest applies.", 45),
    ("Terms: Net 30 days", 30),
    ("Please pay within 14 days.", 14),
    ("30 days net\nPay within 30 days", 30),
    ("30 days net, 2% discount within 10 days", None),  # which one counts isn't clear
    ("Net 250.00 EUR", None),
    ("Delivery took 12 days", None),
    ("", None),
])
def test_the_days_an_invoice_gives_for_paying(text, days):
    assert payment_days([text]) == days


@pytest.mark.parametrize(("text", "name", "expected"), [
    ("Solberg Print & Media GmbH\nSkolgatan 85\nINVOICE", "Solberg Print & Media GmbH", True),
    ("\n\nINVOICE\n 4711\nAcme  Inc.\nMain Street 1", "Acme Inc", True),
    ("INVOICE\nNumber 1\nDate 2\nAcme Inc", "Acme Inc", False),  # the fourth line
    ("Acme Inc INVOICE", "Acme Inc", False),  # not alone on its line
    ("Acme Inc\nINVOICE\nRemit to:\nNordvik Bygg AB", "Acme Inc", False),  # either could be the sender
    ("Acme Inc\nINVOICE\nBill to: Nordvik Bygg AB\nACME INC", "Acme Inc", True),
    ("> Yoder LLC\nINVOICE", "> Yoder LLC", False),
    ("Quarry & Lane Ground\nMaintenance Ltd\n4 Hazel Way", "Maintenance Ltd", False),  # half a name
    ("INVOICE", None, False),
    ("", "Acme Inc", False),
])
def test_a_company_at_the_top_of_an_invoice(text, name, expected):
    assert is_letterhead([text], name) is expected
    assert not is_letterhead([], name)


def test_only_the_first_page_has_a_letterhead():
    assert not is_letterhead(["INVOICE", "Acme Inc"], "Acme Inc")
    assert not is_letterhead(["Acme Inc\nINVOICE", "Nordvik Bygg AB"], "Acme Inc")


# --- rules-1.17.0: whom an invoice is paid to, under "Remit To" or "Payment To" ---------------


def _line(text, x, y):
    """The words of a line, 0.005 apart, as (word, x0, y0)."""
    words = []
    for word in text.split():
        words.append((word, x, y))
        x += 0.01 * len(word) + 0.005
    return words


REMIT_TO = _line("Remit To:", 0.1, 0.2)


def _vendor(*pages, conf=None):
    texts, boxes = zip(*pages, strict=True)
    found = RuleBasedExtractor().extract("invoice", list(texts), [conf] * len(texts), page_boxes=list(boxes))
    return next(e for e in found if e.name == "vendor_name")


def test_the_company_under_remit_to_is_the_vendor():
    text, boxes = _placed(*REMIT_TO, *_line("Nordvik Media Group Inc", 0.1, 0.215))
    e = _vendor((text, boxes))
    assert (e.value, e.confidence, e.review_hints) == ("Nordvik Media Group Inc", 0.85, ())
    assert [text[a:b] for a, b in e.parts] == ["Nordvik", "Media", "Group", "Inc"]
    assert _vendor((text, None)).value is None                         # the text alone isn't enough


@pytest.mark.parametrize("label", ["Remit To", "Remit To:", "REMIT ADDRESS:", "Remittance Address", "Payment To:",
                                   "PaymentTo:"])
def test_every_payment_label_counts(label):
    assert _vendor(_placed(*_line(label, 0.1, 0.2), *_line("Nordvik Media Group Inc", 0.1, 0.215))).value


def test_the_name_may_stand_beside_the_label():
    words = [*REMIT_TO, *_line("Nordvik Media Group Inc", 0.2, 0.2)]
    assert _vendor(_placed(*words)).value == "Nordvik Media Group Inc"


@pytest.mark.parametrize("sign", ["KQZX", "WQZX-TV12", "WQZX TV", "KQZX7"])
def test_a_call_sign_is_the_vendor_with_less_confidence(sign):
    e = _vendor(_placed(*REMIT_TO, *_line(sign, 0.1, 0.215)))
    assert (e.value, e.confidence, e.review_hints) == (sign, 0.6, ())


def test_the_scan_lowers_the_confidence_further():
    e = _vendor(_placed(*REMIT_TO, *_line("KQZX", 0.1, 0.215)), conf=0.6)
    assert e.confidence == 0.45                                         # below the field threshold


def test_a_single_word_that_is_no_call_sign_is_questioned():
    e = _vendor(_placed(*REMIT_TO, *_line("Nordvik", 0.1, 0.215)))
    assert (e.value, e.confidence, e.review_hints) == ("Nordvik", 0.6, (NAME_IMPLAUSIBLE,))


def test_the_company_beats_its_stations_call_sign():
    words = [*REMIT_TO, *_line("Nordvik Broadcast Group Inc", 0.1, 0.215),
             *_line("Payment To:", 0.5, 0.2), *_line("KQZX", 0.5, 0.215)]
    assert _vendor(_placed(*words)).value == "Nordvik Broadcast Group Inc"


def test_a_stamp_on_a_later_page_is_passed_over():
    first = _placed(*REMIT_TO, *_line("KQZX", 0.1, 0.215))
    later = _placed(*REMIT_TO, *_line("DUPLICATE", 0.1, 0.215), *_line("KQZX", 0.1, 0.23))
    stamped = _placed(*REMIT_TO, *_line("DUPLICATE", 0.1, 0.215))
    assert _vendor(first, later, stamped).value == "KQZX"


def test_different_names_on_two_pages_give_none():
    one, other = (_placed(*REMIT_TO, *_line(sign, 0.1, 0.215)) for sign in ("KQZX", "KQZl"))
    assert _vendor(one, other).value is None


@pytest.mark.parametrize("words", [
    _line("Please send payment to the station", 0.1, 0.2) + _line("The station sends a receipt", 0.1, 0.215),
    _line("remit to", 0.1, 0.2) + _line("Nordvik Media Group Inc", 0.1, 0.215),   # not a label
    REMIT_TO + _line("Nordvik Media Group Inc", 0.4, 0.215),                      # another column
    REMIT_TO + _line("Nordvik Media Group Inc", 0.1, 0.3),                        # far below
    REMIT_TO + _line("PO Box 12345-6789", 0.1, 0.215),                            # an address
    REMIT_TO + _line("Address", 0.1, 0.215),                                      # a label's word
])
def test_what_is_not_under_a_payment_label_is_no_vendor(words):
    assert _vendor(_placed(*words)).value is None


def test_the_name_ends_where_the_next_column_starts():
    words = [*REMIT_TO, *_line("Nordvik Media Group Inc", 0.1, 0.215), *_line("Invoice Date 03/02/21", 0.355, 0.215)]
    assert _vendor(_placed(*words)).value == "Nordvik Media Group Inc"


def test_a_labelled_vendor_keeps_its_place():
    text, boxes = _placed(*REMIT_TO, *_line("KQZX", 0.1, 0.215))
    assert _vendor((text + "Vendor: Berg Media AB\n", boxes)).value == "Berg Media AB"


def test_the_text_order_doesnt_make_the_payee_the_customer():
    """A PDF's text may list "Billing Address:" right before the name under "Remit To"."""
    text, boxes = _placed(("Billing", 0.6, 0.5), ("Address:", 0.66, 0.5), *REMIT_TO, *_line("KQZX", 0.1, 0.215))
    assert "Billing\nAddress:\nRemit\nTo:\nKQZX" in text
    e = _vendor((text, boxes))
    assert (e.value, e.review_hints) == ("KQZX", ())


def test_an_unlabelled_guess_gives_way_to_the_payee():
    text, boxes = _placed(*REMIT_TO, *_line("KQZX", 0.1, 0.215))
    guess = "Lindqvist Partners Media LLC\n"
    guessed = _vendor((guess + text, [(s + len(guess), e + len(guess), b) for s, e, b in boxes]))
    assert guessed.value == "KQZX"


def test_extraction_regexes_resist_unicode_whitespace_redos():
    import time

    from ml.extraction import parties

    evil_party = "Party A: A" + "\u2003" * 10_000 + "!"
    evil_from = "from: a" + "\u2003" * 10_000 + "!"
    evil_behalf = "on behalf of a" + "\u2003" * 10_000 + "!"

    started = time.perf_counter()
    parties.find_labelled(evil_party)
    parties.find_parties("This agreement is made between A" + "\u2003" * 10_000 + "!")
    RuleBasedExtractor().extract("correspondence", [evil_from, evil_behalf], [None, None])
    assert time.perf_counter() - started < 0.25


# --- is the total an amount, and does anything else on the invoice confirm it? -------------

@pytest.mark.parametrize("text, total", [
    ("Total Hours:Minutes 12:00\nTotal Labour Cost £252.00\n", "252.00"),     # a time
    ("AMOUNT DUE:\n490011223 £45.00\nTotal £45.00\n", "45.00"),              # the invoice's number
    ("Total: Nett £150.00\nTotal £180.00\n", "180.00"),                       # the amount before VAT
    ("Total Goods. £150.00\nTotal £180.00\n", "180.00"),
])
def test_what_stands_near_the_word_total_isnt_always_it(text, total):
    assert _invoice(text)["total_amount"].value == total


@pytest.mark.parametrize("text, confirmed", [
    ("Item 45.00\nTotal: £45.00\n", True),                        # printed twice
    ("Net 150.00\nVAT 30.00\nTotal: £180.00\n", True),            # adds up
    ("Net 150.00\nTotal: £180.00\n", True),                       # with the usual VAT on it
    ("Item 45.00\nItem 30.00\nTotal: £15.00\n", False),           # "£75.00" misread
    ("Pay 22.50 now and later\nTotal: £45.00\n", False),          # printed once, so not twice 22.50
    ("Total: £45.00\n", False),
])
def test_a_total_on_a_scan_needs_something_that_confirms_it(text, confirmed):
    scan, own_text = _invoice(text, page_confidences=[0.95])["total_amount"], _invoice(text)["total_amount"]
    assert ("total_not_confirmed" not in scan.review_hints) is confirmed
    assert "total_not_confirmed" not in own_text.review_hints  # its digits can't be misread


def test_a_weakly_labelled_total_or_a_bare_number_is_checked_on_any_page():
    for text in ("Total hall hire 45.00\nDeposit 30.00\n", "Total: 18 HOURS\nHire £117.00\n"):
        assert "total_not_confirmed" in _invoice(text)["total_amount"].review_hints


def test_an_amount_right_behind_a_comma_has_lost_its_first_digits():
    total = _invoice("TOTAL: El ,212.95\n1,212.95\n")["total_amount"]
    assert "amount_unclear" in total.review_hints


def test_a_page_full_of_amounts_is_checked_quickly():
    text = "\n".join(f"Item {i} £{i}.{i % 100:02}" for i in range(1, 4000)) + "\nTotal: £9999999.99\n"
    started = time.perf_counter()
    assert "total_not_confirmed" in _invoice(text, page_confidences=[0.95])["total_amount"].review_hints
    assert time.perf_counter() - started < 5
