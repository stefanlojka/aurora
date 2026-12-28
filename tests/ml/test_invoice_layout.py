"""Invoices whose values stand beside or under their label (ml/extraction/invoice_layout.py).

Every invoice here is made up; no value comes from a real document.
"""

import time

import pytest

from ml.extraction.extractor import (
    DATE_ORDER_UNKNOWN,
    NAME_IMPLAUSIBLE,
    NUMBER_CUT_OFF,
    TOTAL_BEFORE_VAT,
    VENDOR_UNLABELLED,
    RuleBasedExtractor,
)
from ml.extraction.invoice_layout import Layout

WIDTH, HEIGHT = 0.009, 0.012  # of a character, of a line


def page(*placed: tuple[str, float, float], order: list[int] | None = None) -> tuple[str, list]:
    """(text, boxes) of phrases with their places. The text has a phrase per line, in this order."""
    text, boxes = "", []
    for i in order or range(len(placed)):
        phrase, x, y = placed[i]
        for word in phrase.split(" "):
            boxes.append((len(text), len(text) + len(word), (x, y, x + WIDTH * len(word), y + HEIGHT)))
            text += word + " "
            x += WIDTH * (len(word) + 0.6)
        text = text[:-1] + "\n"
    return text, boxes


def read(*pages: tuple[str, list]) -> dict:
    texts, boxes = zip(*pages, strict=True)
    found = RuleBasedExtractor().extract("invoice", list(texts), page_boxes=list(boxes))
    for e in found:  # every value can be shown at its place
        for start, end in e.spans:
            assert texts[e.page_number - 1][start:end].strip()
    return {e.name: e for e in found}


def test_values_beside_labels_that_the_text_has_apart():
    """The PDF lists the labels first and the values after everything else."""
    found = read(page(
        ("Invoice No.", 0.1, 0.10), ("Invoice/Tax Date", 0.1, 0.13), ("Due Date", 0.1, 0.16),
        ("Quarry Lane Works", 0.1, 0.3), ("00731", 0.5, 0.10), ("03-JUN-2026", 0.5, 0.13), ("30/06/26", 0.5, 0.16)))
    assert found["invoice_number"].value == "00731"
    assert found["invoice_date"].value == "2026-06-03"
    assert found["due_date"].value == "2026-06-30"


def test_values_under_the_headings_of_a_table():
    found = read(page(
        ("Account", 0.1, 0.2), ("Invoice Date", 0.3, 0.2), ("Invoice Number", 0.5, 0.2), ("Invoice Value", 0.75, 0.2),
        ("48213", 0.1, 0.22), ("31/05/2026", 0.3, 0.22), ("7204411", 0.5, 0.22), ("£318.20", 0.75, 0.22)))
    assert found["invoice_number"].value == "7204411"
    assert found["invoice_date"].value == "2026-05-31"
    assert (found["total_amount"].value, found["currency"].value) == ("318.20", "GBP")


def test_the_customers_number_is_not_the_invoices():
    """In the text the customer's number comes right after "Invoice No."."""
    found = read(page(("Customer No.", 0.5, 0.1), ("Invoice No.", 0.5, 0.12), ("26000114", 0.7, 0.1),
                      ("80107733", 0.7, 0.12)))
    assert found["invoice_number"].value == "80107733"


@pytest.mark.parametrize(("printed", "number"), [
    ("Invoice No 507", "507"), ("INVOICE # 001", "001"), ("Invoice Number KFSI 26", "KFSI 26"),
    ("Invoice No4 of 2022", "4"), ("INVOICE QF5758", "QF5758"), ("Invoice Ref QH67886", "QH67886"),
    ("Please use invoice number as reference", None), ("Invoice Number 12/05/2026", None),
])
def test_numbers_as_small_companies_print_them(printed, number):
    assert read(page((printed, 0.1, 0.1)))["invoice_number"].value == number


LONG = "INV-GB-1234567890-2024-12345"


@pytest.mark.parametrize("number", [LONG, "DS/ASE/INV/GB/2024/123456789", LONG + "678", "INV-GB-" + "1" * 33])
@pytest.mark.parametrize("places", [((0.5, 0.1), (0.7, 0.1)), ((0.5, 0.1), (0.5, 0.115))])
def test_a_long_number_is_read_whole(number, places):
    """Marketplaces print 28 characters. The number was cut at a hyphen, without a warning."""
    found = read(page(("Invoice #", *places[0]), (number, *places[1]), ("Total payable £24.99", 0.5, 0.3)))
    assert (found["invoice_number"].value, found["invoice_number"].review_hints) == (number, ())


def test_a_number_that_is_too_long_is_missing_and_not_cut():
    number = LONG + "-" + "1" * 12  # 41 characters
    for boxes in (True, False):
        text, places = page(("Invoice number:", 0.1, 0.1), (number, 0.4, 0.1))
        found = read((text, places)) if boxes else {
            e.name: e for e in RuleBasedExtractor().extract("invoice", [f"Invoice number: {number}\n"])}
        assert found["invoice_number"].value is None


@pytest.mark.parametrize("printed", ["INV-GB-1234567890-2024-", "INV/2024/"])
def test_a_number_that_ends_in_a_hyphen_is_questioned(printed):
    """Its end is on the next line or was lost in the scan."""
    found = read(page(("Invoice #", 0.5, 0.1), (printed, 0.7, 0.1)))["invoice_number"]
    assert (found.value, NUMBER_CUT_OFF in found.review_hints) == (printed, True)


def test_hyphens_that_fill_the_place_behind_a_number_are_no_warning():
    found = read(page(("Invoice Number", 0.5, 0.1), ("00000731--", 0.7, 0.1)))["invoice_number"]
    assert (found.value, found.review_hints) == ("00000731--", ())


@pytest.mark.parametrize(("printed", "day"), [
    ("Invoice Date: 11th May 2023", "2023-05-11"), ("Date (Tax Point) 1 March 2022", "2022-03-01"),
    ("Invoice date Thu 22-May-2025", "2025-05-22"), ("Invoice Date: 17/02/25", "2025-02-17"),
    ("Issue date 2 June 2025", "2025-06-02"),
])
def test_dates_as_british_invoices_print_them(printed, day):
    assert read(page((printed, 0.1, 0.1)))["invoice_date"].value == day


@pytest.mark.parametrize(("printed", "day"), [
    ("05-OCT-23", "2023-10-05"), ("28/Sep/2025", "2025-09-28"), ("25.Apr.25", "2025-04-25"),
    ("1Nov 2026", "2026-11-01"), ("2026 Sep 08", "2026-09-08"), ("16.11.25", "2025-11-16"),
    ("17 / 06 / 2026", "2026-06-17"),
    ("23rd April 20 26", "2026-04-23"),  # a PDF's text with a space in the year
    ('23"! April 2026', "2026-04-23"), ("27” February 2026", "2026-02-27"),  # a scan's raised letters
    ("1%t June 2026", "2026-06-01"),
])
def test_dates_as_scans_and_small_companies_have_them(printed, day):
    found = read(page(("Invoice Date", 0.1, 0.10), (printed, 0.3, 0.10)))
    assert (found["invoice_date"].value, found["invoice_date"].review_hints) == (day, ())


@pytest.mark.parametrize("printed", ["34 June 2026", "5 Oct 20 14:05", "99.99.99"])
def test_what_is_no_date_is_left_to_a_person(printed):
    assert read(page(("Invoice Date", 0.1, 0.10), (printed, 0.3, 0.10)))["invoice_date"].value is None


def test_one_date_for_the_invoice_and_the_delivery():
    """Marketplaces print one label over two lines, with the date beside the second."""
    found = read(page(("Invoice date /", 0.6, 0.10), ("Delivery date", 0.6, 0.115), ("10.02.2026", 0.75, 0.115)))
    assert found["invoice_date"].value == "2026-02-10"


def test_a_written_date_on_a_line_of_its_own_is_checked_and_a_sort_code_is_none():
    found = read(page(("INVOICE", 0.4, 0.10), ('23"! April 2026', 0.4, 0.12), ("20-10-12", 0.4, 0.5)))
    assert found["invoice_date"].value == "2026-04-23"
    assert found["invoice_date"].confidence < 0.475


def test_the_postcode_beside_the_label_is_not_the_invoices_number():
    found = read(page(("Invoice Number", 0.6, 0.10), ("QX22 4JD", 0.78, 0.10), ("INV-3172", 0.6, 0.12)))
    assert found["invoice_number"].value == "INV-3172"


def test_a_short_date_that_can_be_read_two_ways_is_questioned():
    found = read(page(("Invoice Date: 05/06/25", 0.1, 0.1)))["invoice_date"]
    assert found.value == "2025-06-05"
    assert DATE_ORDER_UNKNOWN in found.review_hints


def test_a_date_without_a_label_is_always_checked():
    alone = read(page(("Quarry Lane Works", 0.1, 0.05), ("19th June 2022", 0.1, 0.2)))["invoice_date"]
    assert alone.value == "2022-06-19"
    assert alone.confidence < 0.475  # the released model's field threshold
    assert read(page(("19 June 2022", 0.1, 0.2), ("21 June 2022", 0.1, 0.3)))["invoice_date"].value is None


NET = (("Total Net Amount", 0.5, 0.7), ("£", 0.8, 0.7), ("150.00", 0.85, 0.7))
VAT = (("VAT @ 20%", 0.5, 0.72), ("£", 0.8, 0.72), ("30.00", 0.85, 0.72))


@pytest.mark.parametrize("label", ["Invoice Total", "Total Inc VAT", "TOTAL PAYABLE", "AMOUNT PAYABLE", "GRAND TOTAL",
                                   "Total Sum Payable", "Total due on this Invoice", "Total"])
def test_the_total_is_the_amount_with_vat(label):
    found = read(page(*NET, *VAT, (label, 0.5, 0.74), ("£", 0.8, 0.74), ("180.00", 0.85, 0.74)))["total_amount"]
    assert found.value == "180.00"
    assert found.confidence > 0.6


def test_a_total_before_vat_is_replaced_by_the_amount_with_it():
    found = read(page(("TOTAL £650.00", 0.6, 0.5), ("VAT @ 20% £130.00", 0.6, 0.52), ("To transfer £780.00", 0.6, 0.54)))
    assert found["total_amount"].value == "780.00"


def test_a_total_nobody_can_read_is_the_net_amount_and_its_vat():
    """Some PDFs' fonts give the digits of another script for the amount that counts."""
    found = read(page(("180.00 GBP", 0.1, 0.1), ("Subtotal 150.00", 0.6, 0.5), ("Total VAT 20% 30.00", 0.6, 0.52),
                      ("Amount due GBP ൬൳൫.൫൫", 0.6, 0.54)))
    assert found["total_amount"].value == "180.00"


def test_a_total_column_counts_only_if_it_adds_up():
    heading = (("Net amount", 0.3, 0.5), ("VAT", 0.55, 0.5), ("Total", 0.8, 0.5))
    right = read(page(*heading, ("£ 200.00", 0.3, 0.52), ("£ 40.00", 0.55, 0.52), ("£ 240.00", 0.8, 0.52)))
    assert right["total_amount"].value == "240.00"
    line = read(page(*heading, ("£ 200.00", 0.3, 0.52), ("£ 40.00", 0.55, 0.52), ("£ 75.00", 0.8, 0.52)))
    assert line["total_amount"].value is None


def test_the_only_amount_is_a_suggestion_for_a_person():
    found = read(page(("Invoice", 0.1, 0.1), ("Our membership fee remains at £12 for the year", 0.1, 0.3)))
    assert (found["total_amount"].value, found["currency"].value) == ("12.00", "GBP")
    assert found["total_amount"].confidence < 0.475


def test_the_amount_before_a_commission_is_not_the_total():
    found = read(page(("Gross Total $1,000.00", 0.6, 0.5), ("Agency Commission $150.00", 0.6, 0.52),
                      ("Net Due $850.00", 0.6, 0.54), ("Amount Due $850.00", 0.6, 0.56)))
    assert found["total_amount"].value == "850.00"


CUSTOMER = (("Invoice To", 0.1, 0.2), ("Amberfield Town Council", 0.1, 0.22), ("AB1 2CD", 0.1, 0.24))


@pytest.mark.parametrize("supplier", [
    (("From", 0.6, 0.2), ("Quarry Lane Maintenance Limited", 0.6, 0.22)),
    (("From", 0.5, 0.2), ("Quarry Lane Maintenance Limited", 0.65, 0.2)),
    (("PAYMENT ADVICE", 0.1, 0.8), ("To:", 0.1, 0.83), ("Quarry Lane Maintenance Limited", 0.2, 0.83)),
])
def test_a_supplier_named_by_a_label(supplier):
    found = read(page(*CUSTOMER, *supplier))["vendor_name"]
    assert found.value == "Quarry Lane Maintenance Limited"
    assert VENDOR_UNLABELLED not in found.review_hints


@pytest.mark.parametrize("signs", [
    (("Please make cheques payable to Quarry Lane Works", 0.1, 0.8),),
    (("Acc. Name", 0.1, 0.8), ("Quarry Lane Works", 0.3, 0.8)),
    (("Quarry Lane Works", 0.6, 0.05), ("accounts@quarrylaneworks.co.uk", 0.6, 0.07)),
])
def test_a_supplier_found_by_signs_that_agree_is_checked_by_a_person(signs):
    found = read(page(*CUSTOMER, *signs))["vendor_name"]
    assert found.value == "Quarry Lane Works"
    assert VENDOR_UNLABELLED in found.review_hints


def test_a_name_that_goes_on_in_the_next_line():
    found = read(page(*CUSTOMER, ("Please make cheques payable to Quarry", 0.1, 0.8), ("Lane Ltd.", 0.1, 0.815)))
    assert found["vendor_name"].value == "Quarry Lane Ltd"


def test_neither_the_customer_nor_the_bank_is_the_supplier():
    found = read(page(*CUSTOMER, ("Account Name: Example Bank plc", 0.1, 0.8),
                      ("clerk@amberfieldtowncouncil.example.org", 0.1, 0.26)))
    assert found["vendor_name"].value is None


def test_a_name_that_only_the_letterhead_has_is_always_checked():
    found = read(page(("Rowan’s Garden Services", 0.1, 0.03), ("4 Hazel Way, Amberfield", 0.1, 0.05),
                      ("AB1 2CD", 0.1, 0.07), *CUSTOMER))["vendor_name"]
    assert found.value == "Rowan’s Garden Services"
    assert found.confidence < 0.475


def test_an_iban_over_two_lines_and_a_vehicle_that_has_none():
    found = read(page(("IBAN GB33 BUKB", 0.1, 0.8), ("2020 1555 5555 55", 0.1, 0.82), ("Weight 0.00", 0.1, 0.84)))
    assert found["iban"].value == "GB33BUKB20201555555555"
    assert read(page(("VIN: VF77BBHW6HJ000724", 0.1, 0.3)))["iban"].value is None


def test_a_page_without_places_is_read_as_text():
    text, _ = page(("Invoice No: 80107733", 0.1, 0.1))
    found = {e.name: e.value for e in RuleBasedExtractor().extract("invoice", [text, text], page_boxes=[None, []])}
    assert found["invoice_number"] == "80107733"


def test_a_long_page_is_searched_quickly():
    text, boxes = page(*[(f"Invoice Total To Date Quarry Lane Works From {i}", 0.1, 0.001 * i) for i in range(900)])
    started = time.perf_counter()
    layout = Layout([text], [boxes])
    layout.number(), layout.invoice_date(None), layout.due_date(None), layout.total(), layout.supplier()
    assert time.perf_counter() - started < 3


# --- rules-1.30.0: names over two lines, and totals beside "VAT TOTAL" -------------------------


def _large(text: str, boxes: list, phrases: tuple[str, ...]) -> tuple[str, list]:
    """The same page with these phrases printed twice as high."""
    out = []
    for start, end, box in boxes:
        line = text[text.rfind("\n", 0, start) + 1:text.find("\n", start)]
        out.append((start, end, (*box[:3], box[1] + 2 * HEIGHT) if line in phrases else box))
    return text, out


LETTERHEAD = (("Quarry & Lane Ground", 0.5, 0.03), ("Maintenance Ltd", 0.5, 0.057), ("4 Hazel Way, Amberfield", 0.5, 0.085),
              ("AB1 2CD", 0.5, 0.1))


def test_a_letterhead_over_two_lines_is_one_name():
    found = read(_large(*page(*LETTERHEAD, *CUSTOMER), ("Quarry & Lane Ground", "Maintenance Ltd")))["vendor_name"]
    assert found.value == "Quarry & Lane Ground Maintenance Ltd"
    assert VENDOR_UNLABELLED in found.review_hints


def test_half_a_name_is_completed_when_nothing_else_supports_it():
    """No address or phone number under the letterhead."""
    found = read(_large(*page(*LETTERHEAD[:3], *CUSTOMER), ("Quarry & Lane Ground", "Maintenance Ltd")))["vendor_name"]
    assert found.value == "Quarry & Lane Ground Maintenance Ltd"
    assert found.confidence < 0.475


@pytest.mark.parametrize("mark", [".", "..", ". ."])
def test_a_speck_under_the_letterhead_is_no_second_half_of_the_name(mark):
    """Scans have specks, which are read as full stops."""
    found = read(page(("Quarry Lane Heating Ltd", 0.1, 0.03), (mark, 0.1, 0.045), ("AB1 2CD", 0.1, 0.06), *CUSTOMER))
    assert found["vendor_name"].value == "Quarry Lane Heating Ltd"
    read(page(("Quarry Lane Heating", 0.1, 0.03), (mark, 0.1, 0.045), ("AB1 2CD", 0.1, 0.06), *CUSTOMER))


def test_the_last_word_of_a_long_name_belongs_to_it_in_any_size():
    found = read(page(("Quarry Lane Heating and Plumbing", 0.1, 0.03), ("Services Ltd.", 0.1, 0.045), ("AB1 2CD", 0.1, 0.06),
                      ("Invoice To", 0.1, 0.3), ("Amberfield Town Council", 0.1, 0.32)))["vendor_name"]
    assert found.value == "Quarry Lane Heating and Plumbing Services Ltd"


def test_the_line_above_a_company_is_only_joined_in_a_letterhead():
    """In the size of the text it can be a contact or a department."""
    found = read(page(("Rowan Hill", 0.5, 0.03), ("Quarry Lane Ltd", 0.5, 0.045), ("AB1 2CD", 0.5, 0.06), *CUSTOMER))
    assert found["vendor_name"].value == "Quarry Lane Ltd"


def test_a_name_that_ends_in_of_goes_on_in_the_next_line():
    found = read(page(("Amber & Hazel Association of", 0.1, 0.03), ("Local Clubs", 0.1, 0.045), ("AB1 2CD", 0.1, 0.06),
                      ("office@amberhazel.example.org", 0.1, 0.075), ("Invoice To", 0.1, 0.3),
                      ("Amberfield Town Council", 0.1, 0.32)))["vendor_name"]
    assert found.value == "Amber & Hazel Association of Local Clubs"


def test_the_payee_under_a_label_keeps_its_first_word():
    """The label starts at "REMIT", and the second word of the name is nearer to it."""
    text, boxes = page(("PLEASE REMIT TO:", 0.05, 0.7), ("Elm Association of Local Clubs", 0.05, 0.715))
    assert read((text, boxes))["vendor_name"].value == "Elm Association of Local Clubs"


def test_a_stray_mark_before_the_payee_is_no_part_of_its_name():
    found = read(page(("Remit To:", 0.1, 0.7), ("AGG", 0.065, 0.715), ("Quarry Lane Works", 0.1, 0.715)))
    assert found["vendor_name"].value == "Quarry Lane Works"


def test_a_payee_with_half_a_bracket_is_checked():
    found = read(page(("Remit To:", 0.1, 0.7), ("Quarry La)ne Works", 0.1, 0.715)))["vendor_name"]
    assert NAME_IMPLAUSIBLE in found.review_hints


@pytest.mark.parametrize("amount_at", [0.83, 0.845])
def test_a_total_over_two_lines_with_its_amount_between_them(amount_at):
    found = read(page(("GOODS TOTAL", 0.6, 0.78), ("150.00", 0.85, 0.78), ("VAT TOTAL", 0.6, 0.8), ("30.00", 0.85, 0.8),
                      ("INVOICE", 0.6, 0.82), ("TOTAL", 0.6, 0.845), ("£", 0.75, amount_at), ("180.00", 0.85, amount_at)))
    assert found["total_amount"].value == "180.00"


@pytest.mark.parametrize("label", ["VAT TOTAL", "Tax Total", "VAT total:"])
def test_a_vat_total_is_never_the_total(label):
    text = f"GOODS\n150.00\n{label} 30.00\n"
    found = {e.name: e.value for e in RuleBasedExtractor().extract("invoice", [text])}
    assert found["total_amount"] is None


# --- rules-1.31.0: "Gross", and an amount before VAT with a total's label ------------------------


def _totals(*rows: tuple[str, str]) -> tuple[str, list]:
    return page(*(x for i, (label, amount) in enumerate(rows)
                  for x in ((label, 0.6, 0.7 + 0.03 * i), (amount, 0.85, 0.7 + 0.03 * i))))


@pytest.mark.parametrize("label", ["Gross", "GROSS:", "Gross Amount"])
def test_gross_is_the_total_if_net_and_vat_add_up_to_it(label):
    total = read(_totals(("Net", "150.00"), ("VAT", "30.00"), (label, "180.00")))["total_amount"]
    assert (total.value, total.review_hints) == ("180.00", ())


def test_gross_without_vat():
    assert read(_totals(("Net", "60.00"), ("VAT", "0.00"), ("Gross", "60.00")))["total_amount"].value == "60.00"


def test_a_gross_amount_before_a_commission_isnt_the_total():
    found = read(_totals(("Gross", "1000.00"), ("Commission", "150.00"), ("Net", "850.00")))
    assert found["total_amount"].value != "1000.00"


HEADINGS = (("Net", 0.5, 0.7), ("VAT", 0.65, 0.7), ("Gross", 0.8, 0.7))


def test_gross_over_its_amount():
    amounts = (("150.00", 0.5, 0.72), ("30.00", 0.65, 0.72), ("180.00", 0.8, 0.72))
    assert read(page(*HEADINGS, *amounts))["total_amount"].value == "180.00"


def test_the_gross_amount_of_one_item_isnt_the_total():
    items = (("Hedge", 0.1, 0.72), ("150.00", 0.5, 0.72), ("30.00", 0.65, 0.72), ("180.00", 0.8, 0.72),
             ("Lawn", 0.1, 0.74), ("50.00", 0.5, 0.74), ("10.00", 0.65, 0.74), ("60.00", 0.8, 0.74))
    assert read(page(*HEADINGS, *items))["total_amount"].value is None


@pytest.mark.parametrize("label", ["Invoice Value", "Invoice Amount"])
def test_the_total_has_the_vat_in_it_whatever_the_label_says(label):
    total = read(_totals((label, "150.00"), ("Sub Total:", "150.00"), ("VAT:", "30.00"),
                         ("Total:", "180.00")))["total_amount"]
    assert (total.value, total.review_hints) == ("180.00", ())


def test_an_amount_before_vat_is_checked_if_the_total_isnt_printed():
    assert TOTAL_BEFORE_VAT in read(_totals(("Invoice Value", "150.00"), ("VAT", "30.00")))["total_amount"].review_hints


@pytest.mark.parametrize("net, vat, total", [("150.00", "30.00", "180.00"), ("100.00", "25.00", "125.00")])
def test_a_total_with_its_vat_isnt_doubted(net, vat, total):
    """25 of 125 is a fifth, as a VAT of 20% on 125 would be; the net amount shows which it is."""
    found = read(_totals(("Net", net), ("VAT", vat), ("Invoice Total", total)))["total_amount"]
    assert (found.value, found.review_hints) == (total, ())


@pytest.mark.parametrize("placed", [
    (("Total:", "Nett 150.00"), ("Vat 20%", "31.00"), ("Incl Vat", "181.00")),
    (("Totals", "140.00"), ("Total Charge", "181.00"), ("Less Paid", "50.00"), ("Balance Due", "131.00")),
    (("Pledge total:", "£1000"), ("Amount of pledge due:", "181.00")),
])
def test_other_names_of_the_total(placed):
    assert read(_totals(*placed))["total_amount"].value == "181.00"


def test_a_price_column_with_the_vat_in_it_is_not_the_total():
    found = read(page(("Item", 0.1, 0.3), ("Incl Vat", 0.8, 0.3), ("Chair", 0.1, 0.32), ("12.00", 0.8, 0.32),
                      ("Total", 0.6, 0.5), ("£36.00", 0.8, 0.5)))
    assert found["total_amount"].value == "36.00"


def test_an_amount_whose_sum_with_the_vat_is_printed_too_is_checked():
    """"Invoice Total 109.00 . 130.80": the net amount, then the one with VAT."""
    total = read(page(("Invoice Total", 0.5, 0.5), ("150.00", 0.7, 0.5), (".", 0.8, 0.5), ("180.00", 0.85, 0.5)))
    assert TOTAL_BEFORE_VAT in total["total_amount"].review_hints


# --- does the invoice itself show who the supplier is? ------------------------------------

PAID = ("Please make cheques payable to Quarry Lane Works", 0.1, 0.8)
SITE = ("accounts@quarrylaneworks.co.uk", 0.6, 0.07)
TOP = (("Quarry Lane Works", 0.6, 0.05), SITE)
REGISTERED = ("Quarry Lane Works Ltd registered in England no. 1234", 0.1, 0.95)


def shown(*placed: tuple[str, float, float], name: str = "Quarry Lane Works") -> bool:
    text, boxes = page(*placed)
    return Layout([text], [boxes]).shows_supplier(name)


@pytest.mark.parametrize("signs", [
    (PAID, SITE),
    (("Acc. Name", 0.1, 0.8), ("Quarry Lane Works", 0.3, 0.8), SITE),
    (REGISTERED, SITE),
    (REGISTERED, ("Thank you", 0.1, 0.9), PAID),
])
def test_two_kinds_of_signs_show_the_supplier(signs):
    assert shown(*signs) and shown(*CUSTOMER, *signs)


@pytest.mark.parametrize("signs", [
    (PAID,),
    (PAID, ("Acc. Name", 0.1, 0.85), ("Quarry Lane Works", 0.3, 0.85)),  # both are about the money
    (REGISTERED,),
    (("Quarry Lane Works", 0.6, 0.05), ("Hazel Way 4", 0.6, 0.07)),
])
def test_one_kind_of_sign_does_not(signs):
    assert not shown(*CUSTOMER, *signs)


def test_a_letterhead_with_its_web_address_counts_only_if_the_customer_is_somebody_else():
    """Without "Invoice To", the name at the top can be the customer's, with the customer's e-mail."""
    assert shown(*TOP, *CUSTOMER)
    assert not shown(*TOP)
    assert not shown(*TOP, ("Invoice To", 0.1, 0.2), ("Quarry Lane Works", 0.1, 0.22), name="Quarry Lane Works")
    assert not shown(*TOP, ("Customer: 4711", 0.1, 0.2))


@pytest.mark.parametrize("other", [
    ("Account Name: Hazel Insurance Brokers", 0.1, 0.85),
    ("Payee: Hazel Factoring", 0.1, 0.85),
    ("Hazel Trading Ltd registered in England no. 5678", 0.1, 0.9),
])
def test_a_sign_for_another_name_leaves_it_to_a_person(other):
    assert shown(*CUSTOMER, *TOP) and not shown(*CUSTOMER, *TOP, other)


def test_a_cut_off_name_does_not_borrow_the_signs_of_the_whole_one():
    signs = (*CUSTOMER, ("Quarry Lane", 0.6, 0.05), ("accounts@quarrylane.co.uk", 0.6, 0.07),
             ("Please make cheques payable to Quarry Lane Works", 0.1, 0.8))
    assert shown(*signs) and not shown(*signs[:-1], ("Payee: Quarry Lane Works", 0.1, 0.8), name="Quarry")
    paid = (*CUSTOMER, ("Please make cheques payable to Quarry Lane", 0.1, 0.8), signs[4])
    assert shown(*paid, name="Quarry Lane")
    assert not shown(*paid, ("Quarry Lane Works Ltd", 0.6, 0.05), name="Quarry Lane")


def test_a_name_nothing_supports_is_not_shown():
    assert not shown(*CUSTOMER, PAID, SITE, name="Amberfield Town Council")
    assert not shown(*CUSTOMER, PAID, SITE, name="Rowan Hill Ltd")
    assert not shown(*CUSTOMER, PAID, SITE, name="Ltd")
    assert not Layout(["Quarry Lane Works"], [None]).shows_supplier("Quarry Lane Works")


def test_and_is_the_same_word_as_the_sign():
    assert shown(("Please make cheques payable to Quarry and Lane", 0.1, 0.8),
                 ("Quarry & Lane", 0.6, 0.05), ("office@quarrylane.co.uk", 0.6, 0.07), name="Quarry & Lane")


# --- rules-1.34.0: names and totals nobody was asked about --------------------------------

@pytest.mark.parametrize("beside", ["as per above", "For Payment by Credit Transfer:", "Bank Payment Details:"])
def test_words_beside_a_payment_label_are_not_the_supplier(beside):
    found = read(page(("Remittance Address", 0.1, 0.7), (beside, 0.3, 0.7), ("Quarry Lane Works", 0.1, 0.715)))
    assert found["vendor_name"].value == "Quarry Lane Works"


def test_a_payee_whose_second_word_stands_under_the_label_is_whole():
    found = read(page(("Remit To:", 0.1594, 0.7), ("Quarry Lane Works", 0.1, 0.715)))
    assert found["vendor_name"].value == "Quarry Lane Works"


@pytest.mark.parametrize("rest", ["and sent to the address below", "within 30 days", "quoting the number"])
def test_the_rest_of_the_sentence_is_no_part_of_the_payee(rest):
    names = [f.value for f, sign in Layout(*([x] for x in page((f"payable to Quarry and Lane {rest}", 0.1, 0.8))))._names()
             if sign == "pay"]
    assert names == ["Quarry and Lane"]


def backed(*placed: tuple[str, float, float], name: str = "Quarry Lane Works") -> bool:
    return Layout(*([x] for x in page((name, 0.1, 0.05), *placed))).backs_letterhead(name)


@pytest.mark.parametrize("sign", [PAID, SITE, ("Account Name: Quarry Lane Works", 0.1, 0.8)])
def test_a_name_at_the_top_needs_a_second_sign(sign):
    assert backed(sign)
    assert not backed() and not backed(("Hazel Way 4", 0.1, 0.07))
    assert not backed(sign, name="Rowan Hall")


@pytest.mark.parametrize("name", ["Quarry Lane Ltd", "Quarry Group", "Quarry & Sons"])
def test_a_company_at_the_top_needs_none_unless_somebody_else_is_paid(name):
    assert backed(name=name)
    assert not backed(("Please make cheques payable to Rowan Hill", 0.1, 0.8), name=name)
    assert not backed(("Invoice To", 0.6, 0.2), (name, 0.6, 0.22), name=name)


def test_a_total_whose_pound_sign_the_scan_read_as_a_letter():
    found = read(_totals(("Total plants:", "150.00"), ("Subtotal:", "150.00"), ("TOTALE:", "180.00")))
    assert found["total_amount"].value == "180.00"


def test_the_pence_in_a_column_of_their_own():
    found = read(page(
        ("Sub Total", 0.1, 0.5), ("£344 00", 0.6, 0.5), ("VAT @ 20%", 0.1, 0.53), ("£68 80", 0.6, 0.53),
        ("BALANCE DUE", 0.1, 0.56), ("£412 80", 0.6, 0.56), order=[0, 2, 4, 1, 3, 5]))
    total = found["total_amount"]
    assert (total.value, total.raw_value) == ("412.80", "412 80")
    assert len(total.parts) == 2  # both places are shown
    assert "amount_unclear" in total.review_hints


def test_total_invoice_is_the_total():
    found = read(_totals(("Total Net Amount", "150.00"), ("Total Invoice", "180.00"), ("Total", "6.00")))
    assert found["total_amount"].value == "180.00"


def test_the_smaller_of_several_totals_is_checked():
    assert read(_totals(("Total", "150.00"), ("Total", "6.00")))["total_amount"].confidence < 0.475
    assert read(_totals(("Total", "6.00"), ("Total", "150.00")))["total_amount"].confidence > 0.475


def test_an_amount_whose_vat_and_sum_are_printed_is_checked():
    layout = Layout(*([x] for x in _totals(("Plants", "150.00"), ("20 % (H) over 150.00", "30.00"), ("To pay", "180.00"))))
    assert layout.before_vat("150.00") and not layout.before_vat("180.00")


# --- rules-1.35.0: "From" on a payment slip -----------------------------------------------

SLIP_FROM = (("From", 0.1, 0.83), ("Amberfield Town Counil", 0.2, 0.83))  # misspelt, as on the invoice that showed it


@pytest.mark.parametrize("heading", ["REMITTANCE", "Remittance Advice", "PAYMENT SLIP"])
def test_from_on_a_payment_slip_names_the_customer(heading):
    found = read(page(*CUSTOMER, (heading, 0.1, 0.8), *SLIP_FROM))["vendor_name"]
    assert found.value is None
    paid = ("Please make cheques payable to Quarry Lane Works", 0.1, 0.7)
    found = read(page(*CUSTOMER, paid, (heading, 0.1, 0.8), *SLIP_FROM))["vendor_name"]
    assert found.value == "Quarry Lane Works"
    assert VENDOR_UNLABELLED in found.review_hints


@pytest.mark.parametrize("heading", ["Invoice/Remittance Advice", "Send your remittance with the invoice", "INVOICE"])
def test_from_under_any_other_heading_names_the_supplier(heading):
    found = read(page((heading, 0.1, 0.05), ("From", 0.1, 0.1), ("Quarry Lane Works", 0.2, 0.1), *CUSTOMER))
    assert found["vendor_name"].value == "Quarry Lane Works"


# --- rules-1.36.0: a line beside one that is printed a little higher ----------------------


def test_a_name_beside_a_date_that_stands_higher_stays_whole():
    """The words' boxes differ by a hair, so only some of them reached the date's line."""
    text, boxes = page(*CUSTOMER, ("PAYMENT ADVICE", 0.1, 0.8), ("Due Date 5 Jun 2023", 0.55, 0.8255),
                       ("To:", 0.1, 0.83), ("Quarry", 0.16, 0.8318), ("Lane Ltd", 0.2194, 0.83))
    assert "Quarry Lane Ltd" in [cell for line in Layout([text], [boxes]).lines for _, cell in line.cells()]
    found = read((text, boxes))["vendor_name"]
    assert (found.value, found.review_hints) == ("Quarry Lane Ltd", ())


# --- labels seen on councils' scans (1.41.0) ------------------------------------------------

@pytest.mark.parametrize(("printed", "number"), [
    ("INVOICE: 1204/26", "1204/26"), ("INVOICE > 408-7315", "408-7315"), ("VAT Invoice HZLP/26/27/15", "HZLP/26/27/15"),
    ("Invoice Number: INV_5540917", "INV_5540917"), ("Invoice\\No5021", "5021"), ("Bill number qx-INV90817", "QX-INV90817"),
    ("Bill reference Q715 KD", "Q715 KD"),
])
def test_more_labels_of_the_number(printed, number):
    found = read(page((printed, 0.1, 0.1)))["invoice_number"]
    assert found.value == number
    assert found.confidence > 0.475


def test_a_bill_reference_beside_its_label():
    found = read(page(("Bill reference", 0.6, 0.1), ("Q802 7T", 0.8, 0.1)))["invoice_number"]
    assert found.value == "Q802 7T"


def test_a_number_label_under_the_title():
    found = read(page(("Invoice", 0.7, 0.1), ("Number:", 0.7, 0.12), ("3380917", 0.8, 0.12)))["invoice_number"]
    assert found.value == "3380917"
    alone = read(page(("Account", 0.7, 0.1), ("Number:", 0.7, 0.12), ("3380917", 0.8, 0.12)))["invoice_number"]
    assert alone.value is None


def test_a_house_number_beside_the_label_is_not_the_invoices():
    found = read(page(("Invoice Number", 0.6, 0.1), ("18 Hazel Road", 0.78, 0.1), ("INV-7083", 0.6, 0.115)))
    assert found["invoice_number"].value == "INV-7083"


@pytest.mark.parametrize(("placed", "number"), [
    ((("INVOICE", 0.7, 0.1), ("SI-5570418", 0.7, 0.12)), "SI-5570418"),
    ((("INVOICE", 0.4, 0.1), ("Amberfield", 0.1, 0.15), ("No.", 0.7, 0.2), ("07700123", 0.8, 0.2)), "07700123"),
    ((("INVOICE", 0.4, 0.1), ("INV-GB-900800700-2026-556677", 0.7, 0.3)), "INV-GB-900800700-2026-556677"),
])
def test_what_is_only_likely_the_number_is_checked_by_a_person(placed, number):
    found = read(page(*placed))["invoice_number"]
    assert found.value == number
    assert found.confidence < 0.475


@pytest.mark.parametrize("placed", [
    (("INVOICE", 0.7, 0.1), ("12/05/2026", 0.7, 0.12)),
    (("INVOICE", 0.7, 0.1), ("QX22 4JD", 0.7, 0.12)),
    (("INVOICE", 0.4, 0.1), ("Amberfield", 0.1, 0.15), ("No. 07700123", 0.7, 0.2), ("No. 07700124", 0.7, 0.22)),
    (("Tel. No. 01632 960123", 0.1, 0.1),),
    (("Please pay each invoice 30 days after its date", 0.1, 0.1),),
])
def test_no_number_is_made_up(placed):
    assert read(page(*placed))["invoice_number"].value is None


MARKET = (("Payment reference ID 3Qxy", 0.57, 0.1), ("Amberfield Town Council", 0.1, 0.2), ("AB1 2CD", 0.1, 0.22))


@pytest.mark.parametrize(("seller", "name"), [
    ("Sold by QUARRY LANE LTD", "QUARRY LANE LTD"), ("Sold by Quarry Lane Limited", "Quarry Lane Limited"),
    ("Sold by quarry hedlund maoyi", "quarry hedlund maoyi"), ("Sold by Hedlund Co", "Hedlund Co"),
])
def test_the_seller_on_a_marketplace_is_the_supplier_and_checked_by_a_person(seller, name):
    found = read(page(*MARKET, (seller, 0.57, 0.12), ("Paid", 0.57, 0.08)))["vendor_name"]
    assert (found.value, found.review_hints) == (name, (VENDOR_UNLABELLED,))


def test_sold_by_names_a_member_of_the_staff_on_other_invoices():
    found = read(page(("Quarry Lane Ltd", 0.1, 0.03), ("Sold by Rowan Hill", 0.57, 0.12), *CUSTOMER))["vendor_name"]
    assert found.value == "Quarry Lane Ltd"


def test_the_supplier_in_the_column_beside_the_date_is_checked_by_a_person():
    column = (("Invoice Date", 0.55, 0.1), ("Quarry Lane Services", 0.77, 0.1), ("29 Jul 2026", 0.55, 0.115),
              ("7 Hazel Road", 0.77, 0.115), ("Amberfield", 0.77, 0.13), ("AB1 2CD", 0.77, 0.145))
    found = read(page(("INVOICE", 0.1, 0.1), *column))["vendor_name"]
    assert (found.value, found.review_hints) == ("Quarry Lane Services", (VENDOR_UNLABELLED,))
    assert read(page(("INVOICE", 0.1, 0.1), *column[:3]))["vendor_name"].value is None
    paid = ("Please make cheques payable to Hedlund Works", 0.1, 0.8)  # says more than the column
    assert read(page(("INVOICE", 0.1, 0.1), *column, paid))["vendor_name"].value == "Hedlund Works"


@pytest.mark.parametrize("payee", [
    (("Please make cheques payable to", 0.1, 0.8), ("“Quarry Lane Associations”", 0.1, 0.815)),
    (("Please make cheques payable to Quarry Lane Associations and", 0.1, 0.8),),
    (("Please make cheques payable to Quarry Lane Associations and BACS payments to:", 0.1, 0.8),),
    (("Cheque made payable to Quarry Lane Associations for £ 17.50", 0.1, 0.8),),
    (("By BACS: — Quarry Lane Associations", 0.1, 0.8),),
    (("By BACS: Example Bank Amberfield, s/c 12-34-56. Or cheques payable to Quarry Lane Associations", 0.1, 0.8),),
])
def test_the_payee_without_what_is_printed_around_it(payee):
    assert read(page(*CUSTOMER, *payee))["vendor_name"].value == "Quarry Lane Associations"


def test_by_bacs_a_sort_code_is_no_payee():
    assert read(page(*CUSTOMER, ("By BACS: Sort Code 12-34-56", 0.1, 0.8)))["vendor_name"].value is None


def test_a_council_that_sends_the_invoice_has_its_whole_name():
    found = read(page(("South Quarry", 0.1, 0.03), ("www.southquarry.gov.uk", 0.1, 0.05), *CUSTOMER,
                      ("By BACS: South Quarry District Council", 0.1, 0.8)))["vendor_name"]
    assert found.value == "South Quarry District Council"


def test_the_new_rules_read_any_page_quickly():
    began = time.perf_counter()
    for words in ("INVOICE ", "No. 1234 ", "INV-", "Sold by ", "Invoice Date\t", "18 Hazel ", "payable to ", "1-"):
        read(page(*((words * 12, 0.05, 0.01 + i * 0.012) for i in range(80))))
    assert time.perf_counter() - began < 8


def _checked_name(*placed) -> str | None:
    """The supplier's name; whatever names it here, a person has to check it."""
    vendor = read(page(("INVOICE", 0.1, 0.05), ("Invoice to: Alder Town Council", 0.1, 0.2), ("Total", 0.5, 0.6),
                       ("£41.20", 0.7, 0.6), *placed))["vendor_name"]
    assert vendor.value is None or VENDOR_UNLABELLED in vendor.review_hints
    return vendor.value


@pytest.mark.parametrize(("sentence", "name"), [
    ("Please make payments to Rowan Hill Services, account 1234", "Rowan Hill Services"),
    ("Payment to Bank Account: Quarry Lane Ltd | Acc No: 12345678", "Quarry Lane Ltd"),
    ("BACS Payments: Rowan & Hill Mowers", "Rowan & Hill Mowers"),
    ("Please pay The Hazel Trust", "The Hazel Trust"),
    ("Rowan Services is a trading name of Hedlund County Council", "Hedlund County Council"),
    ("rowan.example is a trading name of Hedlund Group Limited an example company", "Hedlund Group Limited"),
    ("Rowan UK is a trading name of Hed/und Direct Lid. Registered Office", "Rowan UK"),
    ("Goods remain the property of Hazel Supplies Ltd until paid in full", "Hazel Supplies Ltd"),
    ("acts only as a limited commercial agent on behalf of HAZEL ASSOCIATION OF CLUBS for the sale",
     "HAZEL ASSOCIATION OF CLUBS"),
])
def test_a_sentence_names_the_supplier(sentence, name):
    assert _checked_name((sentence, 0.1, 0.8)) == name


@pytest.mark.parametrize("sentence", [
    "Please make payment to the following account", "Please pay By BACS", "Please pay Within 30 Days",
    "Payments to Our Bank Account", "PLEASE SEND ALL CHEQUES TO THIS ADDRESS", "Please pay Total Amount",
    "Please make payment to Barclays Bank", "All goods remain the property of The Company until paid"])
def test_a_sentence_about_the_payment_can_name_nobody(sentence):
    assert _checked_name((sentence, 0.1, 0.8)) is None


@pytest.mark.parametrize("placed", [
    [("Please make payment to:", 0.1, 0.70), ("Rowan Hill Services", 0.1, 0.72)],
    [("Please transfer funds to:", 0.1, 0.70), ("Mr Rowan Hill Services", 0.1, 0.72)],
    [("Please make payment to:", 0.1, 0.70), ("Account Rowan Hill Services", 0.1, 0.72)],
    [("Please make payment to:", 0.1, 0.70), ("Account", 0.1, 0.72), ("Rowan Hill Services", 0.3, 0.72)],
    [("ACCOUNT HOLDER", 0.1, 0.70), ("Rowan Hill Services", 0.4, 0.70)],
    [("Name: Rowan Hill Services", 0.1, 0.70), ("Account: 12345678", 0.1, 0.72), ("Sort code: 00-00-00", 0.1, 0.74)],
    [("Rowan Hill Services", 0.1, 0.70), ("Acc No 12345678", 0.1, 0.72), ("Sort Code 000000", 0.1, 0.74)],
    [("Rowan Hill Services", 0.1, 0.70), ("Hazel Bank plc", 0.1, 0.72), ("Sort Code 000000", 0.1, 0.74)],
    [("Payable to", 0.4, 0.3), ("Invoice #", 0.7, 0.3), ("Rowan Hill Services", 0.4, 0.32), ("77", 0.7, 0.32)],
    [("PAYM E N T ADVI C E", 0.1, 0.70), ("To: Rowan Hill Services", 0.1, 0.73)],
    [("PAYMENT", 0.1, 0.71), ("ADVICE", 0.3, 0.69), ("To: Rowan Hill Services", 0.1, 0.74),
     ("Please make payments to: Hazel Lane Holdings", 0.1, 0.6)],
    [("Account name: Mr Hazel Lane t/a Rowan Hill Services", 0.1, 0.7), ("Rowan Hill Services", 0.1, 0.9)],
    [("Invoice From:", 0.6, 0.3), ("Rowan Hill Services", 0.6, 0.32)],
])
def test_the_payment_details_name_the_supplier(placed):
    assert _checked_name(*placed) == "Rowan Hill Services"


def test_a_name_over_a_customers_account_number_is_not_the_payee():
    assert _checked_name(("Hazel Parish Hall", 0.1, 0.70), ("Account No 4471", 0.1, 0.72)) is None


def test_a_company_whose_number_is_in_the_next_line():
    assert _checked_name(("you must pay that sum. Hazel 2 Business Limited", 0.1, 0.70),
                         ("company registered no. 01234567", 0.1, 0.72)) == "Hazel 2 Business Limited"


def test_who_is_paid_comes_before_a_name_at_the_top():
    placed = [("Alder Parish Clerk", 0.1, 0.05), ("clerk@alder.example", 0.1, 0.07), ("INVOICE", 0.5, 0.05),
              ("Total", 0.5, 0.6), ("£41.20", 0.7, 0.6)]
    paid = read(page(*placed, ("Please make payments to Rowan Hill Services", 0.1, 0.8)))["vendor_name"]
    assert paid.value == "Rowan Hill Services"
    cheque = read(page(*placed, ("Account name: Hazel Holdings", 0.1, 0.78),
                       ("Cheques payable to Rowan Hill Services", 0.1, 0.8)))["vendor_name"]
    assert cheque.value == "Rowan Hill Services"  # who is paid, before whose account it is


def test_the_payment_details_have_the_whole_name():
    vendor = read(page(("Hazel Hall", 0.1, 0.05), ("Hazel Hall Trust", 0.1, 0.08), ("Main Street", 0.1, 0.10),
                       ("Address cheques to Hazel Hall Trust", 0.1, 0.8)))["vendor_name"]
    assert vendor.value == "Hazel Hall Trust"


@pytest.mark.parametrize("sentence", ["Please make payments to Rowan Hill Services",
                                      "Goods remain the property of Rowan Hill Services"])
def test_the_new_signs_settle_no_name_without_a_person(sentence):
    layout = Layout(*map(list, zip(page(
        ("Rowan Hill Services", 0.1, 0.05), ("1 Quarry Lane", 0.1, 0.07), ("01234 567890", 0.1, 0.09),
        ("Invoice to: Alder Town Council", 0.1, 0.2), (sentence, 0.1, 0.8)), strict=True)))
    assert not layout.backs_letterhead("Rowan Hill Services")
    assert not layout.shows_supplier("Rowan Hill Services")


def test_an_address_beside_a_payment_label_is_no_name():
    vendor = read(page(("Cheques payable to: Rowan & Co. Ltd", 0.1, 0.80),
                       ("Remittance Address: Unit 2 Quarry Farm, Hazel Hill", 0.1, 0.82)))["vendor_name"]
    assert vendor.value == "Rowan & Co. Ltd"
