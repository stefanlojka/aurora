"""Whether a document shows by itself that it is an invoice (ml/extraction/invoice_evidence.py).

Every document here is made up; no value comes from a real one.
"""

import time

import pytest

from ml.extraction.invoice_evidence import is_shown

INVOICE = ("Nordvik Bygg Ltd\nINVOICE\nInvoice No: 4711\tDate: 01/12/2026\nBill to: Lakeside Council\n"
           "Net 100.00\nVAT 20.00\nTotal 120.00\n")
VALUES = {"invoice_number": "4711", "invoice_date": "2026-12-01", "total_amount": "120.00"}


def shown(*pages: str, doubted=(), **values) -> bool:
    return is_shown(pages, {**VALUES, **values}, frozenset(doubted))


def test_a_page_with_everything_an_invoice_has():
    assert shown(INVOICE)
    assert shown(INVOICE.replace("INVOICE", "Tax Invoice"))
    assert shown(INVOICE.replace("INVOICE\n", ""))  # "Invoice No:" says it too
    assert shown("", INVOICE)  # an empty first page


@pytest.mark.parametrize("name", ["invoice_number", "invoice_date", "total_amount"])
def test_every_value_is_needed(name):
    assert not shown(INVOICE, **{name: None})


@pytest.mark.parametrize("name", ["invoice_number", "total_amount"])
def test_a_doubted_value_is_no_evidence(name):
    assert not shown(INVOICE, doubted=[name])
    assert shown(INVOICE, doubted=["vendor_name"])  # it is asked about on its own


def test_it_must_say_invoice_itself():
    said = INVOICE.replace("INVOICE\n", "").replace("Invoice No", "Our number")
    assert not shown(said)
    assert not shown(said + "Please quote the invoice in your letter\n")


@pytest.mark.parametrize("title", [
    "Quotation", "ESTIMATE", "Purchase Order", "Order Confirmation", "Credit Note", "Statement of Account",
    "Statement", "Pro Forma Invoice", "Proforma", "Delivery Note", "Official Receipt", "Payment Reminder",
    "Service Agreement", "Application Form", "Certificate", "Credit Note No: 12", "Receipt 881"])
def test_the_name_of_another_kind_of_document_counts_against_it(title):
    assert not shown(INVOICE.replace("INVOICE", title))  # "Invoice No:" is still there
    assert not shown(f"{title}\n{INVOICE}")


def test_labels_and_sentences_on_an_invoice_do_not():
    assert shown(INVOICE + "Purchase Order: 77\nContract: 12\nDelivery note no 5\n"
                 "We don't take cash. Tell us about any change of address.\nThis is not a receipt for payment.\n")


@pytest.mark.parametrize("till", ["Cashier: 3", "CASH 150.00", "Change: 30.00", "Cash received RM 150.00"])
def test_a_shops_receipt_headed_tax_invoice_is_none(till):
    assert not shown(INVOICE.replace("INVOICE", "Tax Invoice") + till)


def test_several_invoices_or_a_list_of_them_are_none():
    assert not shown(INVOICE, INVOICE.replace("4711", "4712"))
    assert shown(INVOICE, INVOICE)  # a copy, or its second page
    assert not shown(INVOICE + "Overdue\nInvoices outstanding: 3\n")


def test_an_invoice_attached_to_something_else_is_none():
    assert not shown("From: Anna\nTo: Bo\nHere is what we talked about.\n", INVOICE)


def test_the_total_must_add_up_or_be_there_twice():
    assert not shown(INVOICE.replace("VAT 20.00", "VAT 21.00"))
    assert not shown("INVOICE\nInvoice No: 4711\nTotal 120.00")
    assert shown("INVOICE\nInvoice No: 4711\nFlowers 120.00\nTotal 120.00")
    assert not shown(INVOICE.replace("Net 100.00\nVAT 20.00", "Paid 60.00\nOpen 60.00"))  # no such VAT
    assert not shown(INVOICE.replace("120.00", "0.00"), total_amount="0.00")


@pytest.mark.parametrize("noise", ["\n", "-\n", "\t", "- ", "a\n", "cash ", "invoice no ", "1."])
def test_a_page_made_to_be_slow_is_not(noise):
    start = time.perf_counter()
    shown(INVOICE + noise * 20_000)
    assert time.perf_counter() - start < 2
