"""An email printed above an invoice (ml/extraction/email_header.py), with made-up names."""

import pytest

from ml.extraction import email_header
from ml.extraction.extractor import RuleBasedExtractor

INVOICE = """
Invoice number: INV-1001
Invoice date: 30 June 2026
Total amount due: £216.00
Payable to Quarry Lane Ltd
Total due: £216.00"""
HEADERS = [
    "From: NORA BERG nora.berg@example.org &\nSubject: Invoice for the hall\nDate: 16 July 2026 at 17:06\n"
    "To: Leila Berg clerk@example.org",
    "Subject: New invoice #1001\nFrom: Hedlund Heating <invoices@hedlund.example>\nDate: 15/07/2026, 15:24\n"
    "To: clerk@example.org",
    "From: Nora Berg\nSent: 16 July 2026 17:06\nTo: clerk@example.org; other@example.org;\nthird@example.org\n"
    "Cc: Leila Berg\nSubject: FW: Invoice\nAttachments: invoice.pdf",
]


@pytest.mark.parametrize("header", HEADERS)
def test_the_header_is_found_whole(header):
    text = f"Page 1\n{header}\nPlease see attached\n{INVOICE}"
    start, end = email_header.find(text)
    assert text[start:end] == header
    left = email_header.without(text)
    assert len(left) == len(text) and left[:start] + left[end:] == text[:start] + text[end:]
    assert not left[start:end].strip()


def test_a_forwarded_email_has_two():
    text = f"{HEADERS[0]}\nSee below\nBegin forwarded message:\n\n{HEADERS[1]}\n{INVOICE}"
    assert "@" not in email_header.without(text)


@pytest.mark.parametrize("text", [
    # A letter, and an invoice laid out like one
    "From: Lakeside County\nTo: Nora Berg\nDate: 03/04/2026\nSubject: Your request",
    "From: Quarry Lane Ltd\nTo: Lakeside County\nDate: 03/04/2026\nInvoice number: 1001\noffice@quarry.example",
    "From: Quarry Lane Ltd office@quarry.example\nTo: Lakeside County\nDate: 03/04/2026",
    "Subject: Invoice\nTo: clerk@example.org",
    "",
])
def test_other_pages_stay_as_they_are(text):
    assert email_header.find(text) is None and email_header.without(text) == text


@pytest.mark.parametrize("header", HEADERS)
def test_neither_sender_nor_day_of_the_email_is_the_invoices(header):
    text = f"{header}\n{INVOICE}"
    found = {e.name: e for e in RuleBasedExtractor().extract("invoice", [text])}
    assert found["invoice_date"].value == "2026-06-30"
    assert found["vendor_name"].value not in ("Nora Berg", "NORA BERG", "Hedlund Heating")
    assert "@" not in (found["vendor_name"].value or "")
    total = found["total_amount"]
    assert total.value == "216.00" and text[total.span_start:total.span_end] == "216.00"


def test_a_letters_sender_is_still_read():
    text = f"{HEADERS[1]}\nDear Leila Berg,\nThank you for your letter.\nKind regards,\nHedlund Heating"
    found = {e.name: e.value for e in RuleBasedExtractor().extract("correspondence", [text])}
    assert found["sender"] and "Hedlund" in found["sender"]
