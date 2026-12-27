"""The British bank account on an invoice (ml/extraction/bank_account.py), with made-up numbers."""

import pytest

from ml.extraction import bank_account
from ml.extraction.extractor import RuleBasedExtractor


def read(*pages: str) -> tuple[str | None, str | None] | None:
    found = bank_account.find(list(pages))
    if found is None:
        return None
    text = pages[found.page]
    return (bank_account.sort_code(text[slice(*found.sort_code)]),
            bank_account.account_number(text[slice(*found.account_number)]))


ACCOUNT = ("10-20-30", "12345678")


@pytest.mark.parametrize("text", [
    "Sort Code: 10-20-30\nAccount Number: 12345678",
    "Account No - 12345678\nSort code - 10-20-30",
    "Sort Code 10 20 30\nAcc. No. 12345678",
    "Sort Code : 102030\nAccount Number : 12345678",
    "Sort Code: 10 – 20 - 30 Bank: A Bank PLC\nAcc Number: 12345678",
    "Sort Code: 10\u00ad20\u00ad30 Account Number: 12345678",  # a PDF's soft hyphens
    "The account number is 12345678, sort code 10-20-\n30. We thank you",
    "A/C No.12345678 - Sort Code 10-20-30",
    "sort code-10.20.30.Account-12345678-cheques payable to us",
    "Account no: 1234 5678\nSort code: 10-20-30",
    "A Bank Sort: 10-20-30, Acc: 12345678",
    "BSB: 10-20-30 Account #: 12345678",
    "Sort Code Account Number\n10-20-30 12345678",
    "AC 12345678\nSort 102030\nCash",
    # The same account twice, and other numbers of eight digits near it
    "Sort Code: 10-20-30 Account: 12345678 UTR: 98765432\nCompany Registration Number: 87654321\n"
    "Account Number 12345678\nSort Code 10-20-30",
    "Invoice No 87654321\nSort code 10-20-30\nPay to 12345678",
    "Sorting Code Number\n40-50-60\nSort Code 10-20-30, Account No: 12345678",  # a paying-in slip
])
def test_an_account_is_read_however_it_is_printed(text):
    assert read(text) == ACCOUNT


@pytest.mark.parametrize("text", [
    "Sort Code: 10-20-30",  # alone it names no account
    "Account Number: 12345678",
    "Sort Code: 10-20-30\nAccount Number: ****5678",
    "Sort Code:\nAccount Number:",
    "Sort Code: 10-20-30\nCompany Registration No: 12345678",
    "Sort code 10-20-30\n1234 5678",  # two groups count only behind a label
    "Sort Code: 10-20-3\nAccount Number: 12345678",
    "Sort Code: 10-20-301\nAccount Number: 123456789",
    "Sort code 10-20-30\nTel 020 12345678",
    # Two accounts: which one is the supplier's?
    "Sort Code: 10-20-30 Account Number: 12345678\nSort Code: 40-50-60 Account Number: 87654321",
])
def test_nothing_is_read_that_is_not_clear(text):
    assert read(text) is None


def test_two_pages_with_different_accounts_give_none():
    pages = [f"Sort Code: 10-20-30 Account Number: {n}" for n in ("12345678", "87654321")]
    assert read("nothing", pages[0]) == ACCOUNT and read(pages[0], pages[0]) == ACCOUNT
    assert read(*pages) is None


def test_the_extractor_gives_both_with_their_place():
    text = "INVOICE\nInvoice number: INV-1001\nSort Code: 10 20 30\nAccount Number: 12345678"
    found = {e.name: e for e in RuleBasedExtractor().extract("invoice", [text], [None])}
    for name, value, raw in (("sort_code", "10-20-30", "10 20 30"), ("account_number", "12345678", "12345678")):
        e = found[name]
        assert (e.value, e.raw_value, e.page_number, e.review_hints) == (value, raw, 1, ())
        assert text[e.span_start:e.span_end] == raw
    nothing = {e.name: e for e in RuleBasedExtractor().extract("invoice", ["INVOICE"], [None])}
    assert nothing["sort_code"].value is None and nothing["account_number"].review_hints == ()
