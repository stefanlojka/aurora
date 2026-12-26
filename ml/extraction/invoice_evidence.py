"""Whether a document shows by itself that it is an invoice (docs/ai-ml.md).

The classifier learned from made-up documents and is seldom sure of a real invoice. A person sees at
once that one is: it says so, and it has a number, a date and a total that adds up. All of these must
be there, and nothing that names another kind of document. This never changes the type, it only
confirms the classifier's own first choice.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from decimal import Decimal

from ml.extraction import parsers as p

_I = re.IGNORECASE
_LINES = _I | re.MULTILINE
# In a line of its own or in a column's cell: "INVOICE", "Tax Invoice 1234", "Invoice No: 1234".
_SAYS_INVOICE = re.compile(
    r"^\W*(?:(?:vat|tax|sales|service|commercial|customer|copy)\W+){0,2}invoice"
    r"(?:\W*$|\W+(?:no|num|number|nr|ref|reference|date|id)\b|\W*[#:]|\W+[A-Z]{0,5}[-/]?\d)", _LINES)
# The name of another kind of document in a cell of its own. "Purchase order:" is a label on an invoice.
_OTHER = (r"quot(?:e|ation)|estimate|(?:sales|purchase|work)\W+order|"
          r"order\W+(?:confirmation|acknowledge?ment)|"
          r"credit\W+(?:note|memo)|debit\W+note|(?:account\W+)?statement(?:\W+of\W+account)?|"
          r"pro\W?forma(?:\W+invoice)?|delivery\W+note|packing\W+(?:slip|list)|receipt|cash\W+(?:bill|sale)s?|"
          r"(?:payment\W+)?reminder|final\W+(?:demand|notice)|"
          r"(?:\w+\W+){0,3}(?:agreement|contract)|(?:\w+\W+){0,3}application(?:\W+form)?|"
          r"(?:\w+\W+){0,3}certificate")
_SAYS_OTHER = re.compile(rf"^\W*(?:(?:official|sales|cash|your|our|tax|vat)\W+)?(?:{_OTHER})[^\w:]*$",
                         _LINES)
# These have a number of their own only on the document itself, unlike an order or a delivery note.
_OTHER_NUMBERED = re.compile(
    r"^\W*(?:(?:official|sales|cash|tax|vat)\W+)?(?:credit\W+(?:note|memo)|debit\W+note|statement|receipt|reminder)"
    r"\W+(?:no|num|number|nr|ref|reference|date|[A-Z]{0,4}[-/]?\d)", _LINES)
# A shop's till: "CASH 50.00", "Change: 10.10", "Cashier: 3". A receipt can be headed "Tax Invoice".
_TILL = re.compile(r"\bcashier\b|\b(?:cash(?:\W+(?:received|tendered|paid))?|change(?:\W+due)?|tendered)"
                   r"[^\w\n]{0,12}(?:[A-Z]{2,3}\W{0,2})?\d+[.,]\d{2}\b", _I)
_NOT_AN_INVOICE = re.compile(
    r"\bnot\W+(?:an?|your)\W+(?:\w+\W+){0,2}invoice\b|\binvoice\W+(?:will|to)\W+follow\b|\bpro\W?forma\b|"
    r"\binvoices?\W+(?:listed|outstanding|overdue)\b|\breceived\W+with\W+thanks\b", _I)
_AMOUNT = re.compile(p.AMOUNT_NUM)
_NUMBERED = re.compile(r"\binvoice\W{0,3}(?:no|num|number|nr|#)\W{0,4}(?P<v>[A-Z0-9][\w/\-]*\d[\w/\-]*)", _I)


def _cells(pages: Sequence[str]) -> str:
    """One cell per line. Without the empty ones: the patterns would search a run of them again from
    each of its lines, which takes minutes on a page made for that."""
    cells = "\n".join(pages).replace("\t", "\n").split("\n")
    return "\n".join(c for c in cells if re.search(r"\w", c))


def adds_up(total: str, pages: Sequence[str]) -> bool:
    """The total is the sum of two other amounts on the pages (net and VAT), or stands there twice
    (one item, or a payment slip)."""
    amounts = [Decimal(v) for m in _AMOUNT.finditer("\n".join(pages))
               if re.search(r"[.,]\d{2}$", m[0]) and (v := p.parse_amount(m[0])[0])]
    value = Decimal(total)
    smaller = {a for a in amounts if 0 < a < value}
    # The VAT is at most 25% of the net amount, so the net amount is at least 80% of the total.
    net = {a for a in smaller if a >= value * Decimal("0.8")}
    return amounts.count(value) > 1 or any(value - a in smaller for a in net)


def is_shown(pages: Sequence[str], values: Mapping[str, str | None], doubted: frozenset[str]) -> bool:
    """`values`: what the invoice rules read; `doubted`: the fields they aren't sure of."""
    needed = ("invoice_number", "invoice_date", "total_amount")
    if any(not values.get(n) for n in needed) or {"invoice_number", "total_amount"} & doubted:
        return False
    text = _cells(pages)
    # On the first page: further back an invoice can be the attachment of something else.
    first = next((x for x in pages if x.strip()), "")
    if not _SAYS_INVOICE.search(_cells([first])) or any(
            other.search(text) for other in (_SAYS_OTHER, _OTHER_NUMBERED, _TILL, _NOT_AN_INVOICE)):
        return False
    # Several numbers: a statement of account, or several invoices in one file.
    if len({m["v"].casefold() for m in _NUMBERED.finditer("\n".join(pages))}) > 1:
        return False
    return Decimal(values["total_amount"]) > 0 and adds_up(values["total_amount"], pages)
