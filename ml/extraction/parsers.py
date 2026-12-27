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
# Swedish month names ("27 maj 2024", "3 okt. 2023"): letters from Swedish authorities (ADR 0011).
MONTHS |= {m: i + 1 for i, m in enumerate(
    ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september",
     "oktober", "november", "december"])} | {"okt": 10}
# Longest first, so "september" isn't matched as "sep" followed by "tember".
MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_MONTH = rf"(?:{MONTH_ALT})\.?"

# Part of a longer number or a reference ("INV-12-05-2024") isn't a date.
DASHED_DATE = r"(?<![\w-])\d{1,2}-\d{1,2}-(?:19|20)\d{2}(?![\w-])"
# "August 15; 2024": a scan read the comma as a semicolon or a full stop (on the generated
# development scans, 57 of 573 such dates). Only with a year of this era, and not where an amount
# follows ("March 15. 1500.00").
DAMAGED_COMMA_QUALITY = 0.85
DAMAGED_COMMA_DATE = rf"{_MONTH}\s+\d{{1,2}}[;.]\s*(?:19|20)\d{{2}}(?!\d|[.,]\d)"
# "2024/07/2O" must not be read as 2 July.
YEAR_FIRST_DATE = r"(?:19|20)\d{2}/\d{1,2}/\d{1,2}(?!/|[^\W_])"
DATE_PATTERN = (
    r"(?:\d{4}-\d{2}-\d{2}"
    # "11th May 2023"; a raised "th" can be on a line of its own in a PDF's text
    rf"|\d{{1,2}}(?:\s?(?:st|nd|rd|th))?\s+{_MONTH},?\s+\d{{4}}"
    rf"|\d{{1,2}}-{_MONTH}-\d{{4}}"
    rf"|{_MONTH}\s+\d{{1,2}},\s*\d{{4}}"
    rf"|{DAMAGED_COMMA_DATE}"
    r"|\d{1,2}[./]\d{1,2}[./]\d{4}"
    rf"|{YEAR_FIRST_DATE}"
    rf"|{DASHED_DATE})"
)
DATE_RE = re.compile(DATE_PATTERN, re.IGNORECASE)
# With a two-digit year or dashes ("05/28/20"); see expand_short_year.
SHORT_DATE_PATTERN = r"\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})"

CURRENCY_CODES = ["SEK", "EUR", "USD", "GBP", "NOK", "DKK", "CHF"]
CURRENCY_SYMBOLS = {"€": "EUR", "$": "USD", "£": "GBP", "kr": "SEK"}
# Digit lookarounds stop a match from ending inside a longer number: without them
# the grouped alternative matched "516" out of "51686.00".
# Only 0-9: "\d" also matches the digits of other scripts, which some PDFs' fonts give for these.
AMOUNT_NUM = r"(?<!\d)(?:[0-9]{1,3}(?:[ ,. ][0-9]{3})*(?:[.,][0-9]{2})?|[0-9]+(?:[.,][0-9]{2})?)(?!\d)"
MONEY_PATTERN = (
    rf"(?:(?P<cur1>{'|'.join(CURRENCY_CODES)}|€|\$|£)\s*(?P<num1>{AMOUNT_NUM})"
    rf"|(?P<num2>{AMOUNT_NUM})\s*(?P<cur2>{'|'.join(CURRENCY_CODES)}|€|kr)?)"
)
MONEY_RE = re.compile(MONEY_PATTERN)
# Groups are separated by single spaces only: a newline must never join an IBAN
# with the start of the next line. Allows 15-char IBANs (e.g. Norway) up to ISO 13616's 34 chars.
IBAN_BODY = r"[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?"
# The countries of the IBAN registry (ISO 13616) with the length of their IBANs.
IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BI":
    27, "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DJ": 27, "DK": 18,
    "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FK": 18, "FO": 18, "FR": 27, "GB": 22, "GE":
    22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HN": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23,
    "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT":
    20, "LU": 20, "LV": 21, "LY": 25, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MN": 20, "MR": 27,
    "MT": 31, "MU": 30, "NI": 28, "NL": 18, "NO": 15, "OM": 23, "PK": 24, "PL": 28, "PS": 29, "PT":
    25, "QA": 29, "RO": 24, "RS": 22, "RU": 33, "SA": 24, "SC": 31, "SD": 18, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "SO": 23, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA":
    22, "VG": 24, "XK": 20, "YE": 30,
}
IBAN_RE = re.compile(rf"\b({IBAN_BODY})\b")


# The order of a numeric date's first two parts: "dmy" (European, the default) or "mdy" (US).
DATE_ORDERS = ("dmy", "mdy")
_NUMERIC_DATE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})")


def expand_short_year(raw: str) -> str | None:
    """"05/28/20" as "05/28/2020", for parse_date. Two digits always mean 20yy.
    Used only where a rule expects a date (contract periods): elsewhere two digits at the end
    are too often something else."""
    m = re.fullmatch(r"(\d{1,2})([/-])(\d{1,2})\2(\d{4}|\d{2})", raw.strip())
    return f"{m[1]}/{m[3]}/{m[4] if len(m[4]) == 4 else '20' + m[4]}" if m else None


# Dates that small companies and scans have and DATE_PATTERN doesn't: "05-OCT-23", "28/Sep/2025",
# "1Nov 2026", "2026 Sep 08", "06.11.25", "07 / 06 / 2026". A scan often reads the raised "rd" of
# "23rd April" as marks. Only for a place where a date is expected: two digits as a year, or spaces
# around the strokes, are too often something else.
# A PDF's text can have a space in the year ("20 26"), which isn't 2020.
_SHORT_OR_LONG_YEAR = r"(?:20[ ]?\d{2}(?![\d:])|\d{2}(?![ ]?\d))"
_RAISED = r"(?:[ ]?(?:st|nd|rd|th)\b|[^\w\s.,/\-]{1,2}[a-z]?(?=[ ]))"
WRITTEN_DATE_PATTERN = (
    rf"(?:\d{{1,2}}{_RAISED}?[ ./\-]{{0,3}}(?:{MONTH_ALT})[ .,/\-]{{0,3}}{_SHORT_OR_LONG_YEAR}"
    rf"|20\d{{2}}[ ./\-](?:{MONTH_ALT})[ ./\-]\d{{1,2}}(?!\d))"
)
LOOSE_DATE_PATTERN = (
    rf"(?:{WRITTEN_DATE_PATTERN}|\d{{1,2}}(?P<_mark>[ ]?[./\-][ ]?)\d{{1,2}}(?P=_mark){_SHORT_OR_LONG_YEAR})"
)
_LOOSE_DATE = re.compile(LOOSE_DATE_PATTERN, re.IGNORECASE)


def usual_date(raw: str) -> str:
    """A date as LOOSE_DATE_PATTERN finds it in a form that parse_date reads; any other text as it is.
    Two digits always mean 20yy."""
    raw = raw.strip()
    if re.fullmatch(DATE_PATTERN, raw, re.IGNORECASE) or not _LOOSE_DATE.fullmatch(raw):
        return raw
    # The raised letters may have been read as a mark and a letter, which is no part of the date.
    parts = re.findall(rf"\d+|{MONTH_ALT}", raw, re.IGNORECASE)
    if len(parts[0]) == 4:
        parts.reverse()
    day, month, *rest = parts
    year = "".join(rest).removeprefix("20") if len(rest) > 1 else rest[0]
    year = year if len(year) == 4 else f"20{year}"
    return f"{day}/{month}/{year}" if month.isdigit() else f"{day} {month} {year}"


def date_order_ambiguous(raw: str) -> bool:
    """A numeric date that reads as two different dates ("03/04/2025"), whichever order."""
    m = _NUMERIC_DATE.fullmatch(raw.strip())
    return bool(m) and int(m[1]) <= 12 and int(m[2]) <= 12 and m[1].lstrip("0") != m[2].lstrip("0")


def parse_date(raw: str, order: str | None = None) -> tuple[str | None, float]:
    """`order`: the document's numeric date order, if known (see the extractor). Without it,
    a numeric date is read in the only order that is valid ("10/29/2025" month first,
    "29/10/2025" day first), and day first when both are valid, with lower quality."""
    if order not in (None, *DATE_ORDERS):
        raise ValueError(f"unknown date order {order}")
    s = raw.strip().lower().replace(",", ", ").replace("  ", " ")
    s = re.sub(rf"\b({MONTH_ALT})\.", r"\1", s)  # "Sept." -> "sept"
    s = re.sub(rf"^(\d{{1,2}})\s?(?:st|nd|rd|th)?\s+({MONTH_ALT}),?\s+", r"\1 \2 ", s)  # "11th May, 2023"
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return date.fromisoformat(s).isoformat(), 1.0
        m = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", s)
        if m:  # after the year, the month always comes first
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat(), 0.98
        m = re.fullmatch(rf"(\d{{1,2}})(?:\s+|-)({MONTH_ALT})(?:\s+|-)(\d{{4}})", s)
        if m:
            return date(int(m[3]), MONTHS[m[2]], int(m[1])).isoformat(), 0.98
        m = re.fullmatch(rf"({MONTH_ALT})\s+(\d{{1,2}}),\s*(\d{{4}})", s)
        if m:
            return date(int(m[3]), MONTHS[m[1]], int(m[2])).isoformat(), 0.98
        m = re.fullmatch(rf"({MONTH_ALT})\s+(\d{{1,2}})[;.]\s*(\d{{4}})", s)
        if m:  # the comma damaged by the scan: certain enough to propose, not to pass unchecked
            return date(int(m[3]), MONTHS[m[1]], int(m[2])).isoformat(), DAMAGED_COMMA_QUALITY
        m = _NUMERIC_DATE.fullmatch(s)
        if m:
            a, b, year = int(m[1]), int(m[2]), int(m[3])
            if order is None:
                order = "mdy" if b > 12 >= a else "dmy"
                quality = 0.9 if a <= 12 and b <= 12 else 0.97
            else:
                quality = 0.97
            day, month = (a, b) if order == "dmy" else (b, a)
            return date(year, month, day).isoformat(), quality
    except ValueError:
        return None, 0.0
    return None, 0.0


def parse_amount(raw: str) -> tuple[str | None, float]:
    """The amount without its currency and without a sign, which the extractor looks for."""
    s = raw.replace(" ", " ").strip()
    s = re.sub(r"[^\d,. ]", "", s).strip()
    if not re.search(r"\d", s):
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
        # Unrecognised grouping: keep one or two digits at the end as decimals ("100.5" is
        # 100.50), drop the rest of the separators, and return it with low quality, which the
        # extractor turns into a review hint.
        m = re.fullmatch(r"(.*)[.,](\d{1,2})", s)
        whole, frac = (m[1], m[2].ljust(2, "0")) if m else (s, "00")
        normalized = f"{re.sub(r'[ ,.]', '', whole) or '0'}.{frac}"
        quality = 0.5
    try:
        return f"{Decimal(normalized):.2f}", quality
    except InvalidOperation:
        return None, 0.0


def parse_currency(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    return CURRENCY_SYMBOLS.get(raw.lower(), raw.upper() if raw.upper() in CURRENCY_CODES else None)


def normalize_iban(raw: str) -> tuple[str | None, float]:
    iban = re.sub(r"\s", "", raw).upper()
    # ISO 13616: 2-letter country + 2 check digits + 11..30 BBAN chars (15..34 total).
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return None, 0.0
    # Norway's are the only 15-character IBANs. Another country's is one cut short, for example
    # by a character misread in a scan: "SE08 7489 8647 873) 4919 2028".
    if len(iban) == 15 and not iban.startswith("NO"):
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


def clean_person_name(raw: str, reorder: bool = False) -> tuple[str | None, float]:
    """A person's name: a "Dr." before it and a credential after it ("Anna Berg, MD") are
    dropped, and so is what follows a full stop after a word; with `reorder`, "Last, First
    Middle" becomes "First Middle Last"."""
    s = re.sub(r"\s+", " ", raw).strip(" _|.,:;")
    s = re.sub(r"^(?:Dr[.,]?|Doctor) ", "", s)
    # A full stop after a word ends the name: "Ida Hedlund. Norrby Medical Clinic"
    s = re.split(r"(?<=[a-zåäöéü]{2})\. ", s)[0]
    s = re.sub(r",? (?:MD|M\.D\.|DO|D\.O\.|NP|PA-C|DDS|DMD|Ph\.?D\.?|Psy\.?D\.?)$", "", s)
    if reorder and s.count(",") == 1:
        last, first = (x.strip() for x in s.split(","))
        s = f"{first} {last}"
    if len(s) < 2:
        return None, 0.0
    return s, 0.6 if re.search(r"\d", s) else 1.0


def clean_reference(raw: str) -> tuple[str | None, float]:
    s = raw.strip(" .,:;").upper()
    if len(s) < 4:
        return None, 0.0
    quality = 1.0
    if re.search(r"[O](?=\d)|(?<=\d)[O]|[IL](?=\d{2})", s):
        quality = 0.7  # letter O / I / L between digits: OCR confusion likely
    return s, quality
