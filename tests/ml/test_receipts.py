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


SWEDISH = "Hittepå Kiosk\nExempelgatan 1\n123 45 Exempelstad\nOrg.nr 556000-0000\n"
YEAR_FIRST = (receipts.DATE_YEAR_FIRST,)
DAYS = (receipts.DATES_DIFFER,)


@pytest.mark.parametrize(("line", "value", "hints"), [
    ("26-03-14 17:42", "2026-03-14", YEAR_FIRST),  # not 26 March 2014
    ("Datum 260314", "2026-03-14", YEAR_FIRST), ("260314 17:42", "2026-03-14", YEAR_FIRST),
    ("260314 kl 1742", "2026-03-14", YEAR_FIRST),
    ("20260314 17:42", "2026-03-14", ()), ("Datum: 20260314", "2026-03-14", ()),
    ("2026-03-14 17:42", "2026-03-14", ()), ("14 mars 2026", "2026-03-14", ()),
    ("14/3-26", "2026-03-14", ()), ("14/3 2026", "2026-03-14", ()), ("14/3 -26", "2026-03-14", ()),
    ("14.03.26", "2026-03-14", ()), ("14-03-2026", "2026-03-14", ()),
    ("26-03-14\nTransaktion 2026-03-14 17:42", "2026-03-14", ()),  # printed in full elsewhere
    ("26-03-14\nTransaktion 2026-03-15 17:42", "2026-03-15", DAYS),
    ("Öppet köp t.o.m. 2026-04-13\n2026-03-14", "2026-03-14", ()),  # the last day to return the goods
    ("Avgång 2026-04-01 08:15\n2026-03-14 17:42", "2026-03-14", ()),
    # A day of another kind above, with a word that is known, and with one that isn't.
    ("Inlämnad: 2026-03-02\nUtlämnad/betald: 2026-03-14 11:01", "2026-03-14", ()),
    ("Påhittat: 2026-03-02\nKöpt: 2026-03-14", "2026-03-14", ()),
    ("Påhittat: 2026-03-02\nlör 2026-03-14 11:01", "2026-03-14", ()),
    ("Påhittat: 2026-03-14 11:01\n2026-03-20", "2026-03-14", DAYS),
    ("2026-03-14\n2026-03-20", "2026-03-14", DAYS), ("2026-03-14 11:01\n2026-03-20 12:01", "2026-03-14", DAYS),
    ("11:01 2026-03-14\nPåhittat 2026-03-02", "2026-03-14", ()),
    ("Påhittat: 2026-03-14\n2026-03-14", "2026-03-14", ()),
    ("Kvitto 260314", None, ()), ("Ref 123456 9999", None, ()), ("26-13-14", None, ()),
    ("Datum 269914", None, ()),
])
def test_dates_on_a_swedish_receipt(line, value, hints):
    assert day(SWEDISH + line) == (value, hints)


@pytest.mark.parametrize("sign", ["Moms 25% 10,00", "KVITTO", "Orgnr: 556000-0000", "0rg nr 556000-0000",
                                  "Kaffe 35,50 kr", "123 45 Exempelstad"])
def test_what_shows_that_a_receipt_is_swedish(sign):
    assert day(f"{sign}\n26-03-14") == ("2026-03-14", YEAR_FIRST)


def kronor(*lines: str) -> tuple[str | None, tuple[str, ...]]:
    e = read(SWEDISH + "2026-03-14 17:42\n" + "\n".join(lines))["total_amount"]
    return e.value, e.review_hints


@pytest.mark.parametrize(("lines", "value"), [
    (("Totalt 2 varor", "Totalt 47,40 SEK", "Mottaget Kontokort 47,40"), "47.40"),
    (("SUMMA 125,00", "Betalt med Swish 125,00"), "125.00"),
    (("ATT BETALA SEK 12 995,00", "Bankkort 12 995,00"), "12995.00"),
    (("Totalt 12.995,00", "Kort 12.995,00"), "12995.00"),
    (("Summa 45:-", "Betalkort 45:-"), "45.00"), (("Totalt 412 kr", "Kontant 412 kr"), "412.00"),
    (("Totalt 35,50", "Öresavrundning 0,50", "Att betala 36,00", "Kontant 50,00", "Växel 14,00"), "36.00"),
    (("TOTALT 35,60", "ORESAVRUNDNING -0,60", "KONTANT 50,00", "VAXEL 15,00"), "35.60"),
    (("Totalt 35,60", "Avrundning 0,40", "Kontant 36,00"), "36.00"),  # only the payment is rounded
    (("Delsumma 308,00", "Rabatt -30,80", "Att betala 277,20", "VISA 277,20"), "277.20"),
    (("Delsumma 250,00", "Dricks 25,00", "Totalt 275,00", "Kort 275,00"), "275.00"),
    (("Totalt inkl moms 125,00", "Kort 125,00", "Total moms 25,00"), "125.00"),
    (("Totalt 125,00", "Netto 100,00", "Moms 25% 25,00"), "125.00"),
    (("Slutsumma 125,00 varav moms 25,00", "Kortköp 125,00"), "125.00"),
    (("Total 174:00", "Kort 174:00"), "174.00"), (("SUMMA 12:90 SEK", "KORT 12: 90"), "12.90"),
    (("Totalpris 8940,00 kr", "Betalt 2026-03-14 14:30", "KÖP SEK 8940,00"), "8940.00"),
    (("Summa inkl. moms 125,00", "Kortbetalning 125,00"), "125.00"),
])
def test_swedish_totals(lines, value):
    unsure = value == "35.60"  # rounded by more than there are coins for: something is misread
    assert kronor(*lines) == (value, UNSURE if unsure else ())


@pytest.mark.parametrize("lines", [
    ("Totalt 125,00",),
    ("Totalt 125,00", "Kort 135,00"),  # something is misread
    ("Totalt 125,00", "Netto 100,00", "Moms 25% 25,00", "Dricks 10,00", "Kort 135,00"),  # paid more
    ("Totalt 125,00", "Kontant 200,00", "Växel 85,00"),
    ("Delsumma 325,00", "Totalt 125,00", "Kort 125,00"),  # nothing says why it is less
    ("Retur", "Totalt 125,00", "Kort 125,00"), ("Återbetalat kort 125,00", "Totalt 125,00", "Kort 125,00"),
    ("EJ KVITTO", "Totalt 125,00", "Kort 125,00"),
    ("Pris 125,00 SEK", "Betalt med kort"),  # as on a ticket
    ("Entré 886,00", "Totalt 125,00", "Kort 125,00"),  # the scan may have lost a digit twice
    ("Totalt 125,00", "Swish 100,00", "Kort 25,00"),  # paid in two parts
])
def test_a_swedish_total_that_asks_for_a_check(lines):
    assert kronor(*lines) == ("125.00", UNSURE)


def test_only_the_payment_confirms_a_space_between_the_thousands():
    assert kronor("Totalt 3 120,50", "Totalt 3 120,50") == ("3120.50", UNSURE)  # or three pieces
    assert kronor("Totalt 3 120,50", "Kort 3 120,50") == ("3120.50", ())


@pytest.mark.parametrize("line", ["Totalt 2 varor", "Total rabatt 30,00", "Total moms 25,00", "Varav moms 25,00",
                                  "Delsumma 125,00", "Bensin 18,70 kr/l"])
def test_other_swedish_sums_are_not_the_total(line):
    assert kronor(line)[0] is None


def test_a_total_of_nothing_asks_for_a_check():
    assert kronor("Totalt 0,00", "Kort 0,00") == ("0.00", UNSURE)


def test_an_english_receipt_from_sweden_is_read_in_english():
    lines = "Hittepå Kiosk\n123 45 Exempelstad\n26-03-14\nTOTAL 13.45\nCASH 20.00\nCHANGE 6.55"
    found = read(lines)
    assert (found["total_amount"].value, found["total_amount"].review_hints) == ("13.45", ())
    assert found["receipt_date"].value == "2026-03-14"


def scanned(first: str, second: str) -> dict:
    """A receipt as the OCR worker gives it: each line one word, and the shop's line read twice."""
    boxes, at = [], 0
    for i, line in enumerate(first.split("\n")):
        boxes.append((at, at + len(line), (0.1, 0.1 + i * 0.05, 0.6, 0.13 + i * 0.05)))
        at += len(line) + 1
    return read(first, page_boxes=[boxes], second_readings=[[(second, (0.1, 0.1, 0.6, 0.13))]])


SWEDISH_SHOP = "\nPahittsgatan 7\n123 45 Exempelstad\nTotalt 13,45"


@pytest.mark.parametrize(("first", "second", "value"), [
    ("Angsladan Krog", "Ängsladan Krog", "Ängsladan Krog"),
    ("KAFE ANGSLADAN AB", "KAFÉ ÄNGSLADAN AB", "KAFÉ ÄNGSLADAN AB"),
    ("Kafé Hittepa", "Kafe Hittepå", "Kafé Hittepå"),  # each reading has a mark the other lost
    ("Hittepa Krog. HB", "Hittepå Krog HB", "Hittepå Krog. HB"),  # only the marks are taken
])
def test_a_second_reading_gives_a_swedish_shop_its_marks_with_a_warning(first, second, value):
    e = scanned(first + SWEDISH_SHOP, second)["vendor_name"]
    assert (e.value, e.raw_value) == (value, first)
    assert e.review_hints == (receipts.SHOP_UNCERTAIN, receipts.MARKS_RESTORED)


@pytest.mark.parametrize(("first", "second"), [
    ("Hittepå Krog", "Hittepa Krog"),  # the first reading has the marks
    ("Hittepa Krog", "Hittepå Krag"),  # another letter differs
    ("Hittepa Krog", "Hittepå Krog 7"),
    ("Hittepa Krog", ""),
])
def test_a_second_reading_changes_nothing_else(first, second):
    e = scanned(first + SWEDISH_SHOP, second)["vendor_name"]
    assert (e.value, e.review_hints) == (first, GUESSED)


def test_a_shop_abroad_gets_no_marks():
    e = scanned("Hittepa Krog\nNO 1, JALAN CONTOH\nTOTAL 13.45", "Hittepå Krog")["vendor_name"]
    assert (e.value, e.review_hints) == ("Hittepa Krog", GUESSED)


def test_the_right_to_return_the_goods_is_no_return():
    assert kronor("Totalt 125,00", "Kort 125,00", "Returer inom 30 dagar", "Retur mot kvitto") == ("125.00", ())


def _placed(*words: tuple[str, float, float]) -> tuple[str, list]:
    """A page's text, a line per entry, and the words' places. Each entry: its text, left edge and height."""
    text, boxes = "", []
    for line, x, y in words:
        for word in line.split(" "):
            boxes.append((len(text), len(text) + len(word), (x, y, x + 0.01 * len(word), y + 0.01)))
            text, x = f"{text}{word} ", x + 0.01 * len(word) + 0.01
        text = text[:-1] + "\n"
    return text[:-1], boxes


@pytest.mark.parametrize("tilt", [0.0, 0.012, -0.012])
def test_amounts_read_as_a_column_go_back_to_their_rows(tilt):
    left = ["Hittepå Kiosk och bageri", "Exempelgatan 1 i Exempelstad", "Org.nr 556000-0000 i Sverige",
            "Totalt", "Öresavrundning", "Att betala", "Kontant", "Växel"]
    right = [(3, "35,50"), (4, "0,50"), (5, "36,00"), (6, "50,00"), (7, "14,00")]
    text, boxes = _placed(*((line, 0.1, 0.1 + 0.02 * i) for i, line in enumerate(left)),
                          *((amount, 0.7, 0.1 + 0.02 * i) for i, amount in right))
    boxes = [(s, e, (x0, y0 + tilt * x0, x1, y1 + tilt * x0)) for s, e, (x0, y0, x1, y1) in boxes]
    e = read(text, page_boxes=[boxes])["total_amount"]
    assert (e.value, e.review_hints, e.raw_value) == ("36.00", (), "36,00")
    assert text[e.span_start:e.span_end] == "36,00"
    assert read(text)["total_amount"].value is None  # without the places


def test_an_amount_in_two_columns_has_two_places():
    text, boxes = _placed(("Kvitto från kiosken i Exempelstad", 0.1, 0.1), ("Totalt", 0.1, 0.12),
                          ("Kort", 0.1, 0.14), ("236,", 0.7, 0.12), ("236,", 0.7, 0.14),
                          ("10", 0.8, 0.12), ("10", 0.8, 0.14))
    e = read(text, page_boxes=[boxes])["total_amount"]
    assert (e.value, [text[s:end] for s, end in e.spans]) == ("236.10", ["236,", "10"])


@pytest.mark.parametrize(("lines", "currency", "hints"), [
    ("Totalt 412 kr", "SEK", ()), ("Totalt SEK 412", "SEK", ()),
    ("Totalt 125,00\nMoms 25% 25,00", "SEK", (receipts.CURRENCY_ASSUMED,)),
    ("Totalt 125,00", None, ()), ("Totalt EUR 12,50\nMoms 25% 2,50", "EUR", ()),
])
def test_the_currency_of_a_swedish_receipt(lines, currency, hints):
    e = read(SWEDISH + lines)["currency"]
    assert (e.value, e.review_hints) == (currency, hints)


def test_a_street_with_a_misread_postcode_is_not_the_shop():
    for below in ("1@3 45 Exempelstad", "123-45 Exempelstad", "Org.nr 556000-0000"):
        assert shop("Hittepå Kiosk", "Påhittsvägen 1", below, "Moms 25%") == ("Hittepå Kiosk", GUESSED)


def test_elsewhere_a_short_date_keeps_its_day_first():
    assert day("TOTAL 13.45\n26-03-14") == ("2014-03-26", ())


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
    "incl " * 40000 + "in", "moms 26-03-14 " * 30000, "moms\n" + "260314 " * 40000, "moms\n" + "1 234,50 kr " * 30000,
    "moms\n" + "Totalt 1 234,50\nKort 1 234,50\nRabatt 1,00\n" * 5000, "moms\n" + "1 234 " * 40000,
    "moms\n" + "retur" + " " * 60000, "moms\n" + "sek 1 " * 40000, "moms " + "1/2 " * 60000,
    "moms " + "senast " * 30000 + "26-03-14", "round 1.00\n" * 20000,
])
def test_hostile_text_is_read_quickly(text):
    start = time.perf_counter()
    read(text)
    assert time.perf_counter() - start < 3


def test_many_placed_words_are_read_quickly():
    text, boxes = _placed(*(("moms", 0.1 + 0.2 * (i % 4), 0.5) for i in range(20000)))
    start = time.perf_counter()
    read(text, page_boxes=[boxes])
    text, boxes = _placed(*(("moms", 0.1 + 0.002 * (i % 390), 0.5) for i in range(390)))
    read(text, page_boxes=[boxes])
    assert time.perf_counter() - start < 3
