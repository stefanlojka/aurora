"""Value parsers that turn raw text spans into canonical values.

Each parser returns (normalized_value, quality) where quality in [0, 1] reflects
how unambiguous the parse was; it feeds into the field confidence.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["january", "february", "march", "april", "may", "june", "july", "august", "september",
         "october", "november", "december"]
    )
}
# Three-letter abbreviations ("14-Apr-2022", "Apr 14, 2022"), and "Sept".
MONTHS |= {m[:3]: n for m, n in MONTHS.items()} | {"sept": 9}
# Longest first, so "september" isn't matched as "sep" followed by "tember".
MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_MONTH = rf"(?:{MONTH_ALT})\.?"

DATE_PATTERN = (
    r"(?:\d{4}-\d{2}-\d{2}"
    rf"|\d{{1,2}}\s+{_MONTH}\s+\d{{4}}"
    rf"|\d{{1,2}}-{_MONTH}-\d{{4}}"
    rf"|{_MONTH}\s+\d{{1,2}},\s*\d{{4}}"
    r"|\d{1,2}[./]\d{1,2}[./]\d{4})"
)
DATE_RE = re.compile(DATE_PATTERN, re.IGNORECASE)

CURRENCY_CODES = ["SEK", "EUR", "USD", "GBP", "NOK", "DKK", "CHF"]
CURRENCY_SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "kr": "SEK"}
# Digit lookarounds stop a match from ending inside a longer number: without them
# the grouped alternative matched "516" out of "51686.00".
AMOUNT_NUM = r"(?<!\d)(?:\d{1,3}(?:[ ,. ]\d{3})*(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)(?!\d)"
MONEY_PATTERN = (
    rf"(?:(?P<cur1>{'|'.join(CURRENCY_CODES)}|€|\$|£)\s*(?P<num1>{AMOUNT_NUM})"
    rf"|(?P<num2>{AMOUNT_NUM})\s*(?P<cur2>{'|'.join(CURRENCY_CODES)}|€|kr)?)"
)
MONEY_RE = re.compile(MONEY_PATTERN)
# Groups are separated by single spaces only: a newline must never join an IBAN
# with the start of the next line.
IBAN_BODY = r"[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?"
IBAN_RE = re.compile(rf"\b({IBAN_BODY})\b")


def parse_date(raw: str) -> tuple[str | None, float]:
    s = raw.strip().lower().replace(",", ", ").replace("  ", " ")
    s = re.sub(rf"\b({MONTH_ALT})\.", r"\1", s)  # "Sept." -> "sept"
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s).isoformat(), 1.0
        m = re.fullmatch(rf"(\d{{1,2}})(?:\s+|-)({MONTH_ALT})(?:\s+|-)(\d{{4}})", s)
        if m:
            return date(int(m[3]), MONTHS[m[2]], int(m[1])).isoformat(), 0.98
        m = re.fullmatch(rf"({MONTH_ALT})\s+(\d{{1,2}}),\s*(\d{{4}})", s)
        if m:
            return date(int(m[3]), MONTHS[m[1]], int(m[2])).isoformat(), 0.98
        m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", s)
        if m:
            # European order (day first). Ambiguous when both parts are <= 12.
            day, month = int(m[1]), int(m[2])
            quality = 0.9 if day <= 12 else 0.97
            return date(int(m[3]), month, day).isoformat(), quality
    except ValueError:
        return None, 0.0
    return None, 0.0


def parse_amount(raw: str) -> tuple[str | None, float]:
    s = raw.replace(" ", " ").strip()
    s = re.sub(r"[^\d,. ]", "", s).strip()
    if not s:
        return None, 0.0
    quality = 1.0
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2}|\d+", s):
        normalized = s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?: \d{3})+(?:[.,]\d{2})?|\d+,\d{2}", s):
        # Space-grouped thousands (SI style) with either decimal mark.
        normalized = s.replace(" ", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d{2})?", s):
        normalized = s.replace(".", "").replace(",", ".")
    else:
        # Unrecognised grouping: keep a trailing 2-digit decimal part, drop the rest
        # of the separators, and flag the result as low quality (-> human review).
        m = re.fullmatch(r"(.*\d)[.,](\d{2})", s)
        whole, frac = (m[1], m[2]) if m else (s, "00")
        normalized = f"{re.sub(r'[ ,.]', '', whole)}.{frac}"
        quality = 0.5
    try:
        return f"{Decimal(normalized):.2f}", quality
    except InvalidOperation:
        return None, 0.0


def parse_currency(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    return CURRENCY_SYMBOLS.get(raw, raw.upper() if raw.upper() in CURRENCY_CODES else None)


def normalize_iban(raw: str) -> tuple[str | None, float]:
    iban = re.sub(r"\s", "", raw).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", iban):
        return None, 0.0
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    # An invalid checksum is still extracted faithfully; validation rules flag it.
    return iban, 1.0 if int(digits) % 97 == 1 else 0.85


def _strip_unbalanced(s: str) -> str:
    """Trim edge punctuation, keeping brackets that belong to the name ("Office (Demo)")."""
    while True:
        t = s.strip(" .,:;-\"'")
        if t.endswith(")") and t.count(")") > t.count("("):
            t = t[:-1]
        elif t.startswith("(") and t.count("(") > t.count(")"):
            t = t[1:]
        elif t.endswith("(") or t.startswith(")"):
            t = t[:-1] if t.endswith("(") else t[1:]
        if t == s:
            return s
        s = t


def clean_name(raw: str) -> tuple[str | None, float]:
    s = _strip_unbalanced(re.sub(r"\s+", " ", raw))
    if len(s) < 2:
        return None, 0.0
    quality = 1.0
    if re.search(r"\d", s):
        quality = 0.6  # names rarely contain digits; likely an OCR error
    return s, quality


def clean_reference(raw: str) -> tuple[str | None, float]:
    s = raw.strip(" .,:;").upper()
    if len(s) < 4:
        return None, 0.0
    quality = 1.0
    if re.search(r"[O](?=\d)|(?<=\d)[O]|[IL](?=\d{2})", s):
        quality = 0.7  # letter O / I / L between digits: OCR confusion likely
    return s, quality
