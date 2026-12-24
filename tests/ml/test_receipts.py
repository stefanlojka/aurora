"""The rules for receipts (ml/extraction/receipts.py). Every receipt here is made up."""

import time

import pytest

from ml.extraction import receipts
from ml.extraction.extractor import AMOUNT_UNCLEAR, DATE_ORDER_UNKNOWN, RuleBasedExtractor

HEAD = "HITTEPA KIOSK SDN BHD (123456-X)\nNO 1, JALAN CONTOH\n12345 KOTA CONTOH\n27/09/2019\n"


def read(*pages: str, **more) -> dict:
    return {e.name: e for e in RuleBasedExtractor().extract("receipt", list(pages), **more)}


def total(*lines: str) -> tuple[str | None, tuple[str, ...]]:
    e = read(HEAD + "\n".join(lines))["total_amount"]
    return e.value, e.review_hints


def day(line: str) -> tuple[str | None, tuple[str, ...]]:
    e = read(line)["receipt_date"]
    return e.value, e.review_hints


def shop(*lines: str) -> tuple[str | None, tuple[str, ...]]:
    e = read("\n".join(lines))["vendor_name"]
    return e.value, e.review_hints


UNSURE = (receipts.TOTAL_NOT_CONFIRMED,)
GUESSED = (receipts.SHOP_UNCERTAIN,)


def test_every_value_has_its_place():
    pages = [HEAD + "BUN 2.00", "TEA 1.50\nTOTAL RM3.50\nCASH 5.00\nCHANGE 1.50"]
    found = read(*pages)
    assert {n: (e.value, e.page_number) for n, e in found.items()} == {
        "vendor_name": ("HITTEPA KIOSK SDN BHD", 1), "receipt_date": ("2019-09-27", 1),
        "total_amount": ("3.50", 2), "currency": (None, None)}
    for e in found.values():
        if e.value:
            assert pages[e.page_number - 1][e.span_start:e.span_end] == e.raw_value
            assert not e.review_hints


def test_nothing_is_read_from_a_page_without_text():
    assert all(e.value is None for e in read("", "\n\n").values())


@pytest.mark.parametrize("lines", [
    ("TOTAL 13.45", "CASH 20.00", "CHANGE 6.55"),  # the cash less the change
    ("TOTAL 13.45", "VISA 13.45"),  # the same amount paid
    ("SUBTOTAL 13.45", "TOTAL 13.45"),
    ("TOTAL 13.44", "ROUNDING 0.01", "TOTAL 13.45"),
    ("SUBTOTAL 12.69", "GST 6% 0.76", "TOTAL 13.45"),
    ("SUBTOTAL 12.69", "GST 6% 0.77", "ROUNDING -0.01", "TOTAL 13.45"),
    ("TOTAL 13.45", "GST SUMMARY", "S 6% 12.69 0.76"),  # a row of the tax table
    ("TOTAL 13.45", "3 PCS 13.45"),  # printed again
    ("SUBTOTAL 12.69", "GST 0.76", "CASH 20.00", "13.45", "CHANGE 6.55"),  # "total" can't be read
])
def test_a_total_that_something_confirms_has_no_hint(lines):
    assert total(*lines) == ("13.45", ())


@pytest.mark.parametrize("lines", [
    ("TOTAL 13.45",),
    ("TOTAL 13.45", "CASH 20.00"),
    ("TOTAL 13.45", "CASH 20.00", "CHANGE 5.55"),  # an amount is misread
    ("TOTAL 13.45", "TOTAL 13.45", "ROUNDING ADJ"),  # the rounding below can't be read
    ("TOTAL 18.45", "TOTAL 13.45", "CARD 13.45"),  # a higher sum above
    ("SUBTOTAL 83.45", "TOTAL 13.45", "CASH 13.45", "CHANGE 0.00"),  # the same digit misread twice
    ("SUBTOTAL 33.45", "VOUCHER 20.00", "TOTAL 13.45", "CASH 20.00", "CHANGE 6.55"),
    ("CARD 13.45",),  # only the payment
])
def test_any_other_total_asks_for_a_check(lines):
    assert total(*lines) == ("13.45", UNSURE)


def test_another_amount_to_pay_contradicts_a_total():
    assert total("GRAND TOTAL 20.00", "TOTAL 13.45", "TOTAL 13.45") == ("13.45", UNSURE)


@pytest.mark.parametrize("label", [
    "TOTAL", "T0ta1", "Fata1", "Jotai :", "GRAND TOTAL RM", "Total to settle, GST incl.", "AMOUNT DUE",
    "NETT AMT", "To be paid",
])
def test_the_names_of_a_total(label):
    assert total(f"{label} 13.45", "CARD 13.45") == ("13.45", ())
    assert total("CARD 20.00", f"{label} 13.45")[0] == "13.45"


@pytest.mark.parametrize("line", [
    "TOTAL QTY 3.00", "TOTAL ITEMS 3.00", "TOTAL POINTS 99.00", "TOTAL GST 0.76", "TOTAL DISCOUNT 1.00",
    "SUB TOTAL 12.69", "TOTAL EXCL GST 12.69", "TAX SUMMARY 1.00\nTOTAL 12.69 0.76",
])
def test_other_totals_are_not_the_total(line):
    assert total("TOTAL 13.45", line)[0] == "13.45"


def test_the_payment_chooses_between_totals():
    assert total("TOTAL 13.45", "TOTAL 15.00", "CASH 20.00", "CHANGE 6.55") == ("13.45", ())
    assert total("TOTAL 13.45", "TOTAL 15.00") == ("15.00", UNSURE)


def test_a_rounded_total():
    assert total("TOTAL 13.46", "ROUNDING 13.45", "CASH 13.45") == ("13.45", ())
    assert total("TOTAL 13.46", "ROUNDING -0.01", "CASH 13.45") == ("13.45", ())  # only in the payment


@pytest.mark.parametrize(("printed", "value"), [
    ("918. 00", "918.00"), ("918 .00", "918.00"), ("918 40", "918.40"), ("1,234.50", "1234.50"), ("89,50", "89.50"),
])
def test_how_an_amount_is_printed(printed, value):
    assert total(f"TOTAL {printed}")[0] == value


@pytest.mark.parametrize("printed", ["1 234,50", "1\u00a0234,50", "12 234.50"])
def test_a_space_between_the_thousands_asks_for_a_check(printed):
    value, hints = total(f"TOTAL {printed}", f"VISA {printed}")
    assert value == "234.50" and AMOUNT_UNCLEAR in hints


def test_a_percentage_is_not_an_amount():
    assert total("TOTAL 6.00%") == (None, ())


def test_a_refund_is_not_read_as_a_purchase():
    assert AMOUNT_UNCLEAR in total("TOTAL -13.45", "CASH -13.45")[1]


@pytest.mark.parametrize(("line", "value"), [
    ("Date: 27/09/2019 14:05", "2019-09-27"), ("27-09- 19", "2019-09-27"), ("27/O9/2O19", None),
    ("27/O9/2019", "2019-09-27"), ("2019-09-27", "2019-09-27"), ("27 Sep 2019", "2019-09-27"),
    ("27SEP19", "2019-09-27"), ("INV 27/09/20191", None), ("31/02/2019", None),
])
def test_dates(line, value):
    assert day(line) == (value, ())


def test_a_date_that_can_be_read_both_ways_asks_for_a_check():
    assert day("05/06/2019") == ("2019-06-05", (DATE_ORDER_UNKNOWN,))


@pytest.mark.parametrize(("lines", "name"), [
    (("* * *", "HITTEPA KIOSK SDN BHD", "NO 1"), "HITTEPA KIOSK SDN BHD"),
    (("WELCOME", "HITTEPA KIOSK SON BHD - 7", "NO 1"), "HITTEPA KIOSK SDN BHD"),
    (("HITTEPA KIOSK", "SDN BHD (123456-X)"), "HITTEPA KIOSK SDN BHD"),
    (("HITTEPA KIOSK", "(KOTA CONTOH) SDN BHD"), "HITTEPA KIOSK (KOTA CONTOH) SDN BHD"),
    (("HITTEPA &", "GODTAGBAR ENTERPRISE", "NO 1"), "HITTEPA & GODTAGBAR ENTERPRISE"),
    (("HITTEPA TRADING 001234567-X", "NO 1"), "HITTEPA TRADING"),
])
def test_a_company_at_the_top_is_the_shop(lines, name):
    assert shop(*lines) == (name, ())


def test_a_name_above_the_address_is_a_guess():
    assert shop("HITTEPA KIOSK", "NO 1, JALAN CONTOH") == ("HITTEPA KIOSK", GUESSED)
    assert shop("HITTEPA KIOSK", "FRESH EVERY DAY") == (None, ())


def test_a_swedish_postcode_is_an_address():
    assert shop("Hittepå Kiosk", "Exempelgatan 1, 123 45 Exempelstad") == ("Hittepå Kiosk", GUESSED)
    assert shop("Hittepå Kiosk", "Exempelgatan 1", "123 45 Exempelstad") == ("Hittepå Kiosk", GUESSED)
    assert shop("Exempelgatan 1 B", "123 45 Exempelstad") == (None, ())  # the street isn't the shop
    assert shop("Hittepå Kiosk", "Bulle och kaffe 123 45") == (None, ())  # no town behind it


def test_a_company_further_down_is_not_the_shop():
    goods = [f"GOODS NUMBER {word}" for word in ("ONE", "TWO", "THREE", "FOUR", "FIVE")]
    assert shop(*goods, "KUNDEN SDN BHD") == (None, ())


@pytest.mark.parametrize(("lines", "currency"), [
    ("TOTAL SEK 13.45", "SEK"), ("TOTAL 13.45 kr", "SEK"), ("TOTAL EUR 13.45", "EUR"),
    ("BUN £13.45\nTOTAL £13.45", "GBP"),
    ("TOTAL £13.45", None),  # one symbol may be a misread digit
    ("BUN $13.45\nTOTAL $13.45", None),  # not only in the USA
    ("TOTAL RM 13.45", None), ("TOTAL MYR 13.45", None),  # not supported
    ("TOTAL SEK 13.45\nCARD EUR 1.20", None), ("SEK AND EUR ACCEPTED\nTOTAL 13.45", None),
])
def test_only_a_printed_and_supported_currency(lines, currency):
    assert read(HEAD + lines)["currency"].value == currency


@pytest.mark.parametrize(("word", "confidence", "name", "flagged"), [
    ("HITTEPA", 0.85, "vendor_name", True), ("HITTEPA", 0.95, "vendor_name", False),
    ("27/09/2019", 0.75, "receipt_date", True), ("27/09/2019", 0.85, "receipt_date", False),
])
def test_the_shop_and_the_date_need_a_surer_ocr(word, confidence, name, flagged):
    text = HEAD + "TOTAL 13.45\nCASH 20.00\nCHANGE 6.55"
    at = text.index(word)
    e = read(text, page_words=[[(at, at + len(word), confidence)]])[name]
    assert ("ocr_low_confidence" in e.review_hints) == flagged


@pytest.mark.parametrize("text", [
    "TOTAL 1.00\n" * 20000, "CASH 9.99 CHANGE 1.23\nTOTAL 1.11 2.22\nTAX 0.10\n" * 5000,
    "\n".join(f"CASH {i}.00\nCHANGE {i}.01\nTOTAL {i}.02\nGST {i}.03\nSUBTOTAL {i}.04\nROUND 0.0{i % 9}"
              for i in range(5000)),
    "total " * 40000, "1 " * 100000, "1,111" * 40000, "0" * 200000, "27-09- " * 30000, "(1" * 60000,
    "SDN " * 40000, "\n" * 200000, "a" * 200000, " \t" * 100000, "£1.00 " * 30000, "O/" * 80000,
    "incl " * 40000 + "in", "round 1.00\n" * 20000,
])
def test_hostile_text_is_read_quickly(text):
    start = time.perf_counter()
    read(text)
    assert time.perf_counter() - start < 3
