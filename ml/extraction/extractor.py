"""Rule-based structured field extraction (baseline, ADR 0005).

For each document type a field has an ordered list of *label-anchored* patterns
(strong evidence) and optional fallbacks (weak evidence). Every extracted value
keeps its page number and character span so reviewers can inspect the source.

Confidence is a heuristic score, not a calibrated probability:
    pattern strength x parse quality x OCR confidence factor x agreement factor
The routing threshold on this score is selected on a validation set (see
ml/training/train_classifier.py), which is what makes it usable for routing.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import accumulate

from ml.extraction import bank_account, email_header, missed, readings, receipts, spelling
from ml.extraction import parsers as p
from ml.extraction.authorities import first_authority
from ml.extraction.invoice_layout import NO_NAME, UNLABELLED_DATE, VAT_RATES, Found, Layout
from ml.extraction.opening import STRENGTH as OPENING_STRENGTH
from ml.extraction.opening import find_agreement_date
from ml.extraction.parties import find_labelled, find_parties
from ml.extraction.positions import (
    SHORT_STRENGTH,
    Boxes,
    contract_numbers,
    invoice_dates,
    invoice_numbers,
    is_call_sign,
    payees,
)

# 1.1.0: IBANs split across lines and amounts inside ungrouped numbers (see docs/evaluation).
# 1.2.0: contract parties come from the preamble only (ml/extraction/parties.py, ADR 0011).
# 1.3.0: invoices from FATURA's training sample (ADR 0011): abbreviated month names
# ("14-Apr-2022"), "Invoice ID", due-amount labels, vendor names by legal form or letterhead,
# and a review hint for values the OCR read with low word confidence.
# 1.4.0: US federal forms, from the filled forms' training splits only (ADR 0011): a person's
# name is matched case-sensitively and never contains form words; names under their label on
# the next line, "Last, First" reordered, separate first and last name boxes; US signature-date
# labels; numeric dates read in the document's own order (month first where the form says
# "mm/dd/yyyy" or a date can only be read that way), and review hints for a date whose order is
# unknown, a name from another role's label, and a name that looks incomplete or misread.
# 1.5.0: text read by Tesseract with English and Swedish data (ADR 0004), from the training
# splits only: a total is never a "SUB TOTAL", and a stray mark before an FMLA period's dates.
# 1.6.0: order contracts of US broadcasters, from VRDU's development documents only (ADR 0011):
# the number after "Contract / Revision" or "Contract #", the period after "Contract Dates" with
# two-digit years, and the gross amount after "Totals" or "Grand Total". Where the text's order
# separates "Contract #" from its number, the word boxes find it (ml/extraction/positions.py).
# 1.7.0: an invoice's vendor is never a label's words, nor the name the invoice gives to its
# customer; "REMIT TO" before a name isn't part of it; and a vendor read without a label always
# gets a review hint. From FATURA's training sample and VRDU's development invoices. It only
# removes or flags what 1.6.0 returned.
# 1.8.0: an optional date or amount that wasn't found gets a review hint when the document shows
# its label with a fitting value close behind it (ml/extraction/missed.py). Values, confidences
# and the other hints are 1.7.0's.
# 1.9.0: dates with the year first and slashes ("2024/07/26"), and with dashes ("07-26-2024").
# On the training splits and synthetic validation this changes no value. And the two dates of a
# sick-leave period are read one at a time where the pair can't be read, and dates in separate
# boxes are read on five US forms, from the filled forms' training split only.
# 1.10.0: a contract's start date from "valid from ... until ...", only with both dates, and a hint
# on people's names that a second OCR reading reads differently.
# 1.11.0: an amount with a minus sign, in brackets or with unusual decimals ("100.5") gets a
# review hint; "KR" is a currency as "kr" is; a contract period that only fits month first is read
# so; a name from two boxes no longer covers the labels between them. And the patterns don't slow
# down on pages with many empty lines. What changed on the training splits and
# synthetic validation is in docs/ai-ml.md.
# 1.12.0: the hint on an optional field that wasn't found also comes when a scan damaged the label
# or the value ("Payment. due", "June 14. 2026"), and for a letter's reference number. Values,
# confidences and the other hints are 1.11.0's.
# 1.13.0: where nothing states a contract's start date, the date in its opening sentence is
# proposed ("entered into as of March 1, 2019"), always with a review hint. From CUAD's training
# contracts (ml/extraction/opening.py).
# 1.14.0: a number the scan seems to have cut off ("REF2 7170" read as "REF2") gets a review hint.
# Values, confidences and the other hints are 1.13.0's.
# 1.15.0: an invoice, contract, application or reference number has at least one digit. Before, a
# heading "APPLICATION" or an empty "Invoice number:" made the next word the number.
# 1.16.0: where the text gives no invoice number or date, the one directly right of "Invoice #" or
# "Invoice Date" on the page is taken. From VRDU's development invoices (ml/extraction/positions.py).
# 1.17.0: where no label names an invoice's vendor, the name under "Remit To" or "Payment To" is
# taken. From VRDU's development invoices.
# 1.18.0: a Norwegian IBAN, the only kind with 15 characters, is read; a minus sign or bracket set
# apart by spaces ("- 500.00", "( 500.00 )") gets the hint on unclear amounts; a total is compared
# with the nearest subtotal above it, or the first below where there is none above; and patterns on
# long lines can't slow down. On the training splits and synthetic validation, one more hint.
# 1.19.0: a date with a month name whose comma a scan read as a semicolon or a full stop ("August
# 15; 2024") is read, with a lower quality. On the development data, 64 dates on degraded scans
# that were missing or wrong are now right.
# 1.20.0: review hints for scans with misread letters (docs/ai-ml.md): a word
# in a name, a company or a subject that the OCR's dictionary only knows with a letter read
# differently; an amount with a digit-like letter right behind it ("139 0S7,40" read as 139);
# a number that ends in a digit-like letter ("REF1200O"); and the hint on an empty
# optional field also for a damaged year ("2O24"), a damaged subject label ("Subjcct:") and a
# damaged IBAN ("5E80 9528 ..."). Values and confidences are 1.19.0's.
# 1.21.0: letters from Swedish authorities, from the development sample of the training letters
# only (docs/ai-ml.md): Swedish month names; the date by "Datum" and the
# letterhead's other places for it; the sender's own reference by "Dnr", "Diarienummer" and the
# like, not the recipient's ("Er beteckning") or one in the Government Offices' format, nor a
# placeholder date ("2021-04-XX"); a sender proposed for review from the names of Swedish public
# bodies (ml/extraction/authorities.py). Subjects are read as in 1.20.0. This is a second attempt:
# the first, with subject rules, failed its check.
# 1.25.0: the type "receipt" (ml/extraction/receipts.py), from SROIE's receipts only. The other types
# are read as in 1.22.0; 1.23.0 and 1.24.0 were never released.
# 1.26.0: on a receipt, a line with a Swedish postcode is an address, so the shop can stand above it.
# 1.27.0: on a Swedish receipt, the Swedish words for total, payment and tax, and short dates with the
# year first ("26-03-14").
# 1.28.0: a Swedish receipt's shop gets the marks of å, ä and ö from the second reading.
# 1.29.0: an invoice's number, dates, total and supplier from their places on the page
# (ml/extraction/invoice_layout.py); "11th May 2023"; the currency from the only sign on the pages.
# 1.30.0: a supplier's name over two lines of a letterhead; a name under a line that could be its
# first half is no longer taken for a whole letterhead, so a person checks it; "VAT TOTAL" isn't the
# total; "INVOICE" over "TOTAL" with the amount between them. 1.29.0 was never released.
# 1.31.0: an invoice's total labelled "Gross", if net and VAT add up to it; "Invoice Value" isn't the
# total if the VAT comes on top of it, or a person checks it. 1.30.0 was never released.
# 1.32.0: whether the document shows by itself that it is an invoice (ml/extraction/invoice_evidence.py).
# Values and confidences are 1.31.0's.
# 1.33.0: whether an invoice shows by itself that an unlabelled name is its supplier
# (Layout.shows_supplier); "Quarry and Lane" is "Quarry & Lane".
# 1.34.0: neither the rest of a sentence nor a heading beside "Remittance Address" is the supplier; a
# name at the top of the page needs a legal form or a second sign (Layout.backs_letterhead); "payable
# to ... and sent to"; "Total Invoice"; "TOTALE:"; the smaller of several totals, and an amount whose
# VAT and sum are printed too, are checked by a person. 1.33.0 was never released.
# 1.35.0: "From" on the slip that comes back with the payment is the customer, not the supplier.
# 1.36.0: a word right beside another at the same height is on its line, whatever else is printed there
# a little higher ("To: Quarry Lane Ltd" beside a due date).
# 1.37.0: the sort code and account number of an invoice (ml/extraction/bank_account.py).
# 1.38.0: an invoice's total that nothing else on it confirms is checked by a person; a time or a
# reference isn't an amount; "Incl Vat", "Total Charge" and "Amount of ... due" name the total, "Total:
# Nett" and "Total Goods" don't.
# 1.39.0: nothing of an invoice is read from the header of an email printed above it
# (ml/extraction/email_header.py).
# 1.40.0: more ways to print an invoice's date ("05-OCT-23", "2026 Sep 08", "23rd" read as marks); a
# postcode is no invoice number; two form rules for cells that are read as rows.
# 1.40.1: a line of only full stops under a supplier's name no longer ends the reading with an error.
# 1.40.2: numbers of up to 40 characters are read whole and longer ones not at all, instead of cut at
# 25 or 30; a number that ends in one hyphen or slash is questioned.
# 1.41.0: more labels of an invoice's number ("INVOICE: 1204/26", "Bill number", "Number:" under the title)
# and likely ones for a person to check; no house number is one; the supplier from "Sold by" on a
# marketplace's invoice, whole names behind "payable to" and "By BACS:", and the column beside the date.
# 1.42.0: an invoice's total whose pence stand apart from it ("£313 73"), for a person to check.
# 1.43.0: more of an invoice's own words name its supplier, for a person to check: "Please make payment to",
# "Please pay", "Account holder", a name right over the sort code, "... is a trading name of", "remains the
# property of", "agent on behalf of", "Invoice From:", a payment slip whose heading the scan pulled apart.
# Who is paid comes before a name that only stands at the top; "this address" and "Unit 2 ..." are no names.
EXTRACTOR_VERSION = "rules-1.43.0"

D = p.DATE_PATTERN
NAME = r"[A-ZÅÄÖÉÜ][\w'’\-.]+(?: [A-ZÅÄÖÉÜ&][\w'’\-.&]+){0,6}"
# Words printed on forms around a name, never part of one ("Name: Anna Berg Last 4 digits",
# "Applicant Business Legal Name", "Sara Lind Owner").
FORM_WORDS = (
    "Name|Names|First|Middle|Last|Suffix|Initial|Date|Signature|Signed|Applicant|Information|"
    "Business|Legal|Section|Part|Address|Number|Print|Printed|Title|Form|Social|Security|"
    "Telephone|Phone|Email|Employee|Patient|Physician|Provider|Examiner|Veteran|Owner|"
    "Representative|Authorized|Trustee|Joint|Card|Application|Certificate|Medical|Contact|Page|"
    "See|Instructions|Optional|Required|Birth|Sex|Male|Female|Street|City|State|County|Country|"
    "Mailing|Home|Office|Department|Agency|Supplier|Facility|Diagnosis|Condition|Leave|Of|And|The|"
    # Job titles printed after a name ("Linnea Lindgren, MD Staff physician")
    "Staff|Chief|Senior|Attending|Resident|Specialist|Nurse|Practitioner|Assistant|"
    # Titles: never a name word ("Physician: Dr, Elin Berg" with OCR's comma for the full stop)
    "Dr|Doctor|Mr|Mrs|Ms"
)
# A word of a person's name, matched case-sensitively: a capital, then at least one lower-case
# letter somewhere (not a heading in capitals), and not a form word.
_PERSON_WORD = (rf"(?!(?:{FORM_WORDS})\b)[A-ZÅÄÖÉÜ](?=[\w'’\-.]*[a-zåäöéüæø])[\w'’\-.]+")
# "Dr." before a name; OCR reads its full stop as a comma or drops it. A name may start with
# one (the parser drops it), but it is never a word of the name.
DR = r"(?:Dr[.,]?[ \t]+)"
PERSON = rf"{DR}?{_PERSON_WORD}(?:[ \t]{_PERSON_WORD}){{0,4}}"
# "Petersen, Astrid" or "Petersen, Astrid M."
LAST_FIRST = rf"{_PERSON_WORD},[ \t]*{_PERSON_WORD}(?:[ \t][A-ZÅÄÖÉÜ][\w'’\-]*\.?)?"
# The rest of a label's line, then the start of the next line (where a box's value is read).
_NEXT_LINE = r"[^\n]*\n[ \t_|]*"
# A numbered label at the start of a line: "1 Name", "18B. ", "6. "
_ITEM = r"^[ \t_|]*(?:\(?\d{1,2}[A-Za-z]?[.)]?[ \t]+)?"
MULTI = re.MULTILINE
# Not right after "sub " or "sub-": "SUB TOTAL" is a subtotal ("SUB_TOTAL" never matches \btotal).
_NOT_SUB = r"(?<!sub )(?<!sub-)"
# "VAT TOTAL 30.00", "GOODS TOTAL 150.00": a part of the total.
_NOT_PART = r"(?<!vat )(?<!tax )(?<!goods )(?<!net )(?<!nett )"
# One stray mark OCR may put before a date ("to .06/17/2026").
_STRAY = r"[.,:;'`‘’]?"
# One date of a sick-leave period, where the other can't be read. Only directly beside the wording
# of such a period, with the OCR's common misreadings of it ("Pcriod of incapacity", "unfit for
# work frorn"), and never as a part of something longer ("2025/1/1l").
_ONE_DATE = rf"(?P<v>{D})(?![^\W_])"
_SICK_PERIOD = r"p[ec]r[iíl]od[ \t]*of[ \t]*[iíl]ncapac[iíl]ty[ \t]*[:;.]?[ \t]*"
_SICK_FROM = (r"(?:unfit[ \t]*for[ \t]*work|unable[ \t]*to[ \t]*attend[ \t]*work|"
              r"incapacitated\b[^.]{0,120}?)\s*\b(?:from|frorn|between)\b:?\s*")
# A date written in separate boxes, month first, on forms that print that order. The boxes' edges
# are read as marks ("03 /21 _ / 2023", "06 - 12 — 2026") or as an "N" ("09) |[12) N2026").
_EDGE = r"(?:[^\w\n]|_){1,6}N?"
_BOXED_DATE = (rf"(?P<month>\d{{2}}){_EDGE}(?P<day>\d{{2}}){_EDGE}"
               r"(?P<year>(?:19|20)\d{2})(?![^\W_])")
# What was printed for the unreadable start date: no second "to" in it.
_UNREAD_START = r"(?:(?!\b(?:to|until|and)\b)[^\n]){4,40}?"
ORG = r"[A-ZÅÄÖÉÜ][\w'’\-.&,()]*(?: [\w'’\-.&,()]+){0,8}"
# A number has a digit. Without one, the word behind an empty label is taken for the number
# ("Invoice number:" with "Supplier: ..." under it). A run of more than 40 characters is none, and
# never cut to one.
REF = r"(?=[A-Z\-/]{0,39}\d)(?![A-Z0-9\-/]{41})[A-Z0-9][A-Z0-9\-/]{3,39}"
# Letters from Swedish authorities (ADR 0011: from the training letters' development sample only).
# The sender's own labels for its reference: "Dnr", "Diarienummer", "Vårt dnr", "Ärendenummer".
# The recipient's ("Er beteckning", "Ert dnr") come with "er"/"ert" before them and are not taken.
_SV_OWN_REF = (r"(?:vårt[ \t]+|vår[ \t]+)?(?:dnr|diarienr|diarienummer(?:/beteckning)?|ärendenummer|"
               r"ärende[ \t]?nr|ärendebeteckning|beteckning|reg\.?[ \t]?nr|ärende)(?:/ref\.?[ \t]?no\.?)?")
_SV_NOT_THEIRS = r"(?<![\w(])(?<!er )(?<!ert )"
# A page number printed beside a label: "Ärendenummer 1 (1)"
_SV_PAGE = r"(?:[ \t]+\d+[ \t]?\(\d+\))?"
# A reference in the Government Offices' format ("Ju2021/01481", "N2021/02620"): in a reply to them
# that is theirs, quoted in the letter, not the sender's own.
_SV_GOV_REF = r"(?-i:[A-ZÅÄÖ][a-zåäö]{0,2})\d{4}/\d{3,5}(?![\w/\-–])"
# A Swedish reference: digits somewhere, letters, digits and . - / : or an en dash inside, maybe a short
# prefix of capitals before a space ("IAF 2021/2", "KS 2024/112"); never a date alone, nor one
# with placeholders for the day ("2021-04-XX").
SV_REF = (r"(?!\d{4}-\d{2}-(?:\d{2}|[Xx]{2})(?![\w/]))(?:(?-i:(?!DNR\b)[A-ZÅÄÖ]{1,8})[ \t])?"
          r"(?=[\w.\-–/:]*\d)\w[\w.\-–/:]*[\w/](?![\-–/]|[.:]\w|\w)")
_SV_REF_CONTEXT = (
    rf"{_SV_NOT_THEIRS}(?:"
    # "Dnr 2024/78-4", "Diarienummer: 2024/78", "Dnr Npof: 1.4-23/0098"
    rf"{_SV_OWN_REF}(?:[ \t]+(?-i:[A-ZÅÄÖ][A-Za-zåäöÅÄÖ]{{1,9}})[ \t]*:)?[ \t]*[:.]?[ \t]*"
    # the label, then the reference on the next line
    rf"|{_SV_OWN_REF}{_SV_PAGE}[ \t]*:?[ \t]*\n[ \t]*"
    # a row "Datum  Dnr" with the date, then the reference, on the next line
    rf"|datum(?:/date)?[ \t]+{_SV_OWN_REF}[^\n]*\n[ \t]*{D}[ \t|│]+"
    # a row "Dnr  Datum": the reference first
    rf"|{_SV_OWN_REF}[ \t]+(?:dokument)?datum[^\n]*\n[ \t]*"
    # "Er ref:  Diarienummer:" with theirs, then ours, on the next line
    rf"|er(?:t)?[ \t]+(?:ref|referens|dnr|beteckning)[.:]?[ \t]+{_SV_OWN_REF}[^\n]*\n[ \t]*\S+[ \t]+"
    # unlabelled, beside the date at the start of a line: "2021-04-09  IAF 2021/2"
    rf"|(?<![^\n])[ \t]*\d{{4}}-\d{{2}}-\d{{2}}[ \t|│]+(?=[^\n]*\d)(?=\S+(?:[ \t]\S+)?[ \t]*(?![^\n]))"
    r")")
# "Datum", "Vårt datum", "Dokumentdatum", not the recipient's "Ert datum".
_SV_DATE_LABEL = r"(?<!\w)(?<!ert )(?<!er )(?:vårt[ \t]|dokument)?datum(?:/date)?"
# An American amount with cents: "1,540.00"
_CENTS = r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d,.]\d)"
# Legal forms that end a company name: Nordic, German, UK and US.
COMPANY_FORMS = (r"AB|AS|Oy|GmbH|Ltd|Limited|PLC|plc|LLC|L\.L\.C|Inc|Corp|Corporation|"
                 r"Group|(?:and|&) Sons|& Co")
# A name as printed in a letterhead: capitalised words or legal forms, joined by spaces,
# commas, "and" or "&" ("Kirk, Murphy and Daniels", "Patel-Reid", "Fernandez PLC"). Words in
# capitals are not names ("COMMERCIAL INVOICE").
_NAME_WORD = rf"(?:[A-Z][a-z][A-Za-z'’.\-]*|(?:{COMPANY_FORMS})\b)"
_NAME_REST = rf"(?:,? (?:(?:and|&) )?{_NAME_WORD})"
_NOT_A_PARTY = r"(?!(?i:buyer|bill|ship|send|sold|customer|invoice|date|due|total)\b)"
_TITLE = r"(?i:(?:tax |commercial |proforma )?invoice)"
# Words of an invoice's own labels ("Billing Address:", "Alt Order #"). A name may contain one
# ("Broadcast Partners Ltd"), but is never made of them alone.
_LABEL_WORD = re.compile(
    r"(?:account|accounts|address|alt|amount|attention|bill|billing|broadcast|cash|company|contact|"
    r"customer|date|delivery|description|due|forma|invoice|mailing|no|number|office|order|page|payable|"
    r"payment|period|phone|postal|pro|product|proforma|receipt|reference|remit|remittance|sales|send|ship|"
    r"shipping|statement|street|tax|terms|to|total|type)", re.IGNORECASE)
# The company to pay, printed on one line: "REMIT TO Nordvik Media Group". The OCR may drop the
# space after it.
_REMIT_TO = re.compile(r"(?:remit(?:tance)?|payable)[ \t]+to[ \t]*", re.IGNORECASE)
# The name an invoice gives to its customer: after the label, or alone on the line below it.
_CUSTOMER = re.compile(
    r"^[ \t]*(?i:bill(?:ed)?[ -]to|sold[ -]to|ship(?:ped)?[ -]to|billing address|buyer|customer|client|"
    r"advertiser|agency)\b(?:[ \t]*:)?[ \t]*(?:\n[ \t]*)?(?P<v>[^\n]+)", re.MULTILINE)


@dataclass(frozen=True)
class Rule:
    pattern: str
    strength: float
    group: str = "v"
    flags: int = re.IGNORECASE
    # Set on rules whose match is known to be possibly incomplete. Routing turns it
    # into an explicit review reason, independent of the (learned) field threshold.
    review_hint: str | None = None
    # Names printed "Last, First" are returned "First Last".
    reorder: bool = False


@dataclass(frozen=True)
class FieldDef:
    name: str
    kind: str  # date | money | currency | iban | sort_code | account_number | name | org | reference | text | service
    rules: tuple[Rule, ...]


@dataclass
class Extraction:
    name: str
    raw_value: str | None
    value: str | None
    confidence: float
    page_number: int | None
    span_start: int | None
    span_end: int | None
    review_hints: tuple[str, ...] = ()
    # What a second reading of the page has at the value's place, when it differs.
    second_reading: str | None = None
    # The places of a value that was read from several boxes; the span also covers what is between.
    parts: tuple[tuple[int, int], ...] = ()

    @property
    def spans(self) -> tuple[tuple[int, int], ...]:
        if self.parts or self.span_start is None or self.span_end is None:
            return self.parts
        return ((self.span_start, self.span_end),)


def R(pattern: str, strength: float, flags: int = re.IGNORECASE, review_hint: str | None = None,
      reorder: bool = False) -> Rule:
    """A rule's value is the group "v", or the groups "first" and "last" (separate boxes)."""
    return Rule(pattern, strength, flags=flags, review_hint=review_hint, reorder=reorder)


# The first name of a Swedish public body in a letter (ml/extraction/authorities.py): below every
# field threshold, so a person always checks it. On the development letters it was another body
# the letter mentions in 10 of 81.
AUTHORITY_STRENGTH = 0.45

# Review hints this extractor sets (messages in backend/app/workflows/processing/routing.py).
# "Employee name:" on an FMLA certification is the patient only when the employee is.
NAME_ROLE_UNCLEAR = "name_role_unclear"
# No "Vendor:", "Supplier:" or "Seller:" label: a company name, or a line where a letterhead is
# often printed. On VRDU's real invoices these were mostly the customer or its agency.
VENDOR_UNLABELLED = "vendor_unlabelled"
# One word ("Jonas": the surname is in another box) or a digit inside ("Wikstr6m": misread).
NAME_IMPLAUSIBLE = "name_implausible"
# "03/04/2025" with nothing on the document saying whether the day or the month is first.
DATE_ORDER_UNKNOWN = "date_order_unknown"
# A minus sign or brackets ("-500.00", "(500.00)", "500.00-") or digits that don't group as an
# amount's do ("100.5", "1,23,456.78"). The value is without the sign: it needs a person.
AMOUNT_UNCLEAR = "amount_unclear"
# An empty field whose label is on the document with a fitting value after it. The place is the
# label's, and there is no value.
LIKELY_MISSED = "likely_missed"
# A contract's start date that is only the date the agreement was made.
START_IS_AGREEMENT_DATE = "start_date_is_agreement_date"
# A name the form's box was too narrow for, wrapped onto the next line ("Amira Fal" / "k, MD",
# "Dr. Anna" / "Hedlund"): the rest of the line is empty and the next line is only a fragment.
_CONTINUES = re.compile(r"[ \t]*\n[ \t]*(?:[a-zåäöéü]+|[A-ZÅÄÖÉÜ][a-zåäöéü]+)(?:,[ \t]*[A-Z.]{2,5})?[ \t]*$",
                        re.MULTILINE)


SERVICES_RE = (
    r"housing allowance|parental benefit|building permit|childcare place|disability support|"
    r"sickness benefit|business license|parking permit for disabled persons|home care assistance|"
    r"student financial aid"
)

FIELDS: dict[str, tuple[FieldDef, ...]] = {
    "invoice": (
        FieldDef("invoice_number", "reference", (
            R(rf"invoice\s*(?:number|no\.?|#|id)\s*[:#]?\s*(?P<v>{REF})", 0.97),
            R(rf"invoice\s*#\s*(?P<v>{REF})", 0.95),
        )),
        FieldDef("invoice_date", "date", (
            R(rf"invoice date\s*[:.]?\s*(?P<v>{D})", 0.97),
            R(rf"^[^\S\n]*date\s*[:.]\s*(?P<v>{D})", 0.85, re.IGNORECASE | re.MULTILINE),
            R(rf"issued\s*(?:on)?\s*(?P<v>{D})", 0.85),
            # "Tel:+(033)917-7946 Date: 25-Oct-2018": OCR joins a column to the line beside it.
            R(rf"(?<!due )(?<!due_)(?<!ship )(?<!order )(?<!delivery )(?<!expiry )\bdate\s*:\s*"
              rf"(?P<v>{D})", 0.8, re.IGNORECASE),
        )),
        FieldDef("due_date", "date", (
            R(rf"(?:due date|payment due|pay by)\s*[:.]?\s*(?P<v>{D})", 0.96),
        )),
        FieldDef("vendor_name", "org", (
            R(rf"(?:supplier|vendor|seller)\s*:\s*(?P<v>{ORG})$", 0.95, re.IGNORECASE | re.MULTILINE),
            # A line that is a company name: it ends in a legal form and has no label (no colon,
            # so "Bill to: Jensen Group" is not the vendor).
            R(rf"^(?![^\n]*:){_NOT_A_PARTY}(?P<v>[^\n]{{3,80}}?\b(?:{COMPANY_FORMS}))\.?(?: - billing statement)?[^\S\n]*$",
              0.82, re.MULTILINE, VENDOR_UNLABELLED),
            # Letterhead: the line right above the sender's "Address:" line. Weaker, since the
            # line above an address is not always a name. Only name characters; not a heading
            # in capitals, not a line that names the document ("Jensen Group INVOICE", where the
            # OCR joined the title to the name) or another party ("Buyer John Black").
            R(r"^(?![^\n]*:)(?!(?:[A-Z]|[^\S\n])+$)(?![^\n]*(?i:invoice))(?!(?i:buyer|bill|ship|send|sold|customer)\b)"
              r"(?P<v>[A-Z][A-Za-z'’&.,\- ]{3,60}?)\s*\n\W{0,2}(?i:address)\s*:", 0.75, re.MULTILINE,
              VENDOR_UNLABELLED),
            # Letterhead under the title: the name alone on the line after "INVOICE" (OCR may
            # add a few stray marks after it).
            R(rf"^[ \t]*{_TITLE}[ \t]*\n{_NOT_A_PARTY}(?P<v>[A-Z][a-z][A-Za-z'’.\-]*{_NAME_REST}{{0,8}})"
              r"(?:[ \t]+\S{1,2}){0,4}[ \t]*$", 0.78, re.MULTILINE, VENDOR_UNLABELLED),
            # The OCR joined the letterhead to the column beside it: a name at the start of a
            # line, followed by the title, an "Address:" or the buyer's block.
            R(rf"^{_NOT_A_PARTY}(?P<v>[A-Z][a-z][A-Za-z'’.\-]*{_NAME_REST}*?)[ \t]+"
              rf"(?={_TITLE}\b|(?i:address)\s*:|(?i:buyer)\s*:?)", 0.76, re.MULTILINE, VENDOR_UNLABELLED),
        )),
        FieldDef("total_amount", "money", (
            R(rf"(?:total amount due|amount to pay|total to pay|balance payable|(?:balance|amount)[ _]due|"
              rf"due[ _]amount|total due|grand total)\s*[:.]?\s*(?P<v>{p.MONEY_PATTERN})", 0.95),
            # "TOTAL : 870.74 USD": the word on its own as a label ("SUB_TOTAL", "SUB TOTAL" as
            # OCR with Swedish data reads it, and "Total in words:" don't match).
            R(rf"{_NOT_SUB}{_NOT_PART}\btotal\s*:\s*(?P<v>{p.MONEY_PATTERN})", 0.92),
            # Anything else near "total", but not a subtotal, a number of days or a percentage
            # ("Total payment due in 14 days").
            R(rf"{_NOT_SUB}{_NOT_PART}\btotal\b(?!\s*:?\s*(?:nett?|vat|tax|goods)\b)"
              rf"[^\n\d]{{0,20}}(?P<v>{p.MONEY_PATTERN})(?!\s*(?:days?\b|%))", 0.7),
        )),
        FieldDef("currency", "currency", ()),  # derived from total_amount
        FieldDef("iban", "iban", (
            R(rf"IBAN\)?\s*[:.]?\s*(?P<v>{p.IBAN_BODY})\b", 0.97, 0),
            R(rf"\b(?P<v>{p.IBAN_BODY})\b", 0.75, 0),
        )),
        FieldDef("sort_code", "sort_code", ()),  # both by ml/extraction/bank_account.py
        FieldDef("account_number", "account_number", ()),
    ),
    "contract": (
        FieldDef("contract_number", "reference", (
            R(rf"(?:contract|agreement)\s*(?:number|no\.?|reference)\s*[:.]?\s*:?\s*(?P<v>{REF})", 0.97),
            # "Contract / Revision" with "2005382 /" after it, not a house number, which a word
            # follows ("2960 North Street"). OCR may read the "/" as "I" or "l".
            R(r"\bcontract[ \t]*/[ \t]*revision\s+(?P<v>\d{4,12})\b(?![/-]\d)"
              r"(?![ \t]+(?![il]\b)[^\W\d_])", 0.95),
            # Two column headings, then their values: "Contract / Revision Alt Order #",
            # "150594 / 06308637"
            R(r"\bcontract[ \t]*/[ \t]*revision[ \t]+alt\.?[ \t]*order[^\n]*\n[ \t]*(?P<v>\d{4,12})\b"
              r"[^\n\w]*/", 0.92),
            R(r"\bcontract[ \t]*#[ \t]*:?\s*(?P<v>\d{4,12})\b(?![/-]\d)", 0.93),
            R(rf"^[^\S\n]*ref\.?\s*(?P<v>{REF})[^\S\n]*$", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        # Parties have no regex rules: "Party A: ..." labels and prose preambles ("by and
        # between X and Y") are parsed by ml/extraction/parties.py (see _parties).
        FieldDef("party_a", "org", ()),
        FieldDef("party_b", "org", ()),
        FieldDef("start_date", "date", (
            R(rf"(?:start date|effective from|effective as of|takes effect on|commences on)\s*[:.]?\s*(?P<v>{D})", 0.96),
            # "Valid from 23/06/2024 until 23/06/2026". Only with both dates: an attachment's "Valid
            # from" isn't the contract's, and without the end date a person should look.
            R(rf"\bvalid\s+from\s+(?P<v>{D})\s+until\s+(?:{D})", 0.93),
        )),
        FieldDef("end_date", "date", (
            R(rf"(?:end date|until|expires on|terminates on)\s*[:.]?\s*(?P<v>{D})", 0.94),
        )),
        FieldDef("contract_value", "money", (
            R(rf"(?:total contract value|contract value|total consideration)\s*(?:is|of)?\s*[:.]?\s*(?P<v>{p.MONEY_PATTERN})", 0.95),
            # "Grand Total: 24 $1,540.00", "$1,540.00 Grand Total", and "Totals 68 $70,275.00":
            # a number of spots (after a rating, on some), then the gross amount
            R(rf"\b(?:grand|gross) total[ \t]*:?[ \t]*(?:\d{{1,5}}[ \t]+)?\$?[ \t]?(?P<v>{_CENTS})", 0.93),
            R(rf"\$[ \t]?(?P<v>{_CENTS})[ \t]+grand total\b", 0.91),
            R(rf"^[ \t]*totals[ \t]+(?:\d{{1,5}}\.\d{{1,2}}[ \t]+)?\d{{1,5}}[ \t]+\$?[ \t]?(?P<v>{_CENTS})", 0.92, MULTI | re.IGNORECASE),
        )),
    ),
    "application": (
        FieldDef("application_number", "reference", (
            R(r"(?:application|case|request)\s*(?:number|no\.?|id|reference)?\s*[:.]?\s*(?P<v>(?=[A-Z\-/]{0,28}\d)(?:APP|CASE|REQ)[A-Z0-9\-/]{3,26})", 0.96),
        )),
        FieldDef("applicant_name", "name", (
            R(rf"(?i:applicant name|name of applicant|applicant legal name)[ \t.]*:?[ \t.]*"
              rf"(?P<v>{PERSON})", 0.96, MULTI),
            R(rf"(?i:applicant)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.95, MULTI),
            # SS-5: "NAME ... TO BE SHOWN ON CARD Erik Larsen"
            R(rf"(?i:to be shown on card)[ \t]+(?P<v>{PERSON})", 0.95, MULTI),
            # "1 Name (last, first, middle)" with "Bergman, Erik" under it
            R(rf"{_ITEM}(?i:name)[ \t]*\((?i:last),[ \t]*(?i:first){_NEXT_LINE}(?P<v>{LAST_FIRST})",
              0.93, MULTI, reorder=True),
            # SS-4: the entity's legal name, for an individual the applicant
            R(rf"(?i:legal name of entity \(or individual\)){_NEXT_LINE}(?P<v>{PERSON})", 0.93, MULTI),
            # Column headers "First name Middle name Last name" with the name under them
            R(rf"{_ITEM}(?i:first)(?: (?i:full))?(?: (?i:name))?[^\n]*(?i:last)(?: (?i:name))?[ \t]*"
              rf"(?:(?i:suffix)[ \t]*)?\n[ \t_|]*(?:\([^)\n]*\)[ \t]*)?(?P<v>{PERSON})", 0.9, MULTI),
            # Separate boxes: "FIRST NAME" / value / ... / "LAST NAME" / value
            R(rf"^[ \t]*(?i:first name)[ \t]*\n[ \t_|]*(?P<first>{_PERSON_WORD})[ \t]*\n"
              rf"(?:[^\n]*\n){{0,3}}?[ \t]*(?i:last name)[ \t]*\n[ \t_|]*(?P<last>{_PERSON_WORD})",
              0.9, MULTI),
            R(rf"^[ \t]*(?i:name)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.88, MULTI),
            R(rf"^[ \t]*(?i:signature)[ \t]*:[ \t]*(?P<v>{PERSON})[ \t]*$", 0.8, MULTI),
        )),
        FieldDef("application_date", "date", (
            R(rf"(?:date of application|submitted(?: on)?|signed on|application date)\s*[:.]*\s*(?P<v>{D})", 0.96),
            # ED-TPD: "Applicant's or Representative's Signature Date 10/27/2023"
            R(rf"applicant[’'`]?s?(?: or representative[’'`]?s?)? signature[ \t]+date[ \t]*:?[ \t]*"
              rf"(?P<v>{D})", 0.93),
            # SBA 1919: the date is written above "Signature of Authorized Representative ... Date:"
            R(rf"(?P<v>{D})[ \t]*\n[ \t]*signature of authorized representative of applicant", 0.92),
            # SS-5: "14 TODAY'S DATE 10/03/2026" (OCR: "TODAY'S 10/03/2026")
            R(rf"today[’'`]?s(?:[ \t]+date)?[ \t]*:?[ \t]*(?P<v>{D})", 0.93),
            # SF 2801, SF 3107: "Date (mm/dd/yyyy)" with the date under it
            R(rf"^[ \t]*date[ \t]*\(mm/dd/yyyy\)[ \t]*\n[ \t_|]*(?P<v>{D})", 0.88,
              re.IGNORECASE | re.MULTILINE),
            # The same forms with their cells read as rows: the date ends the second or third line
            R(rf"signature[ \t]*\(do not print\)[ \t|]*date[ \t]*\(mm/dd/yy(?:yy)?\)[ \t]*\n"
              rf"(?:[^\n]*\n){{0,2}}?[^\n]*?(?P<v>{D})[ \t]*$", 0.88, re.IGNORECASE | re.MULTILINE),
            # SBA-5C: "SIGNATURE OF JOINT APPLICANT", the boxes' names for both signers, and the
            # applicant's date first
            R(rf"joint applicant[ \t]*\n[ \t]*month day year(?: month day year)?[ \t]*\n[ \t_|]*{_BOXED_DATE}",
              0.93),
            # CMS-40B; its second "Date signed" is the witness's
            R(rf"signature of applicant[^\n]*date signed[ \t]*\(mm[^\n]*\n[ \t_|]*{_BOXED_DATE}", 0.93),
            R(rf"^[^\S\n]*date\s*[:.]\s*(?P<v>{D})", 0.8, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("service_requested", "service", (
            R(rf"(?:service requested|benefit\s*/\s*permit)\s*[:.]*\s*(?P<v>{SERVICES_RE})", 0.96),
            R(rf"apply for\s+(?P<v>{SERVICES_RE})", 0.9),
            R(rf"(?P<v>{SERVICES_RE})", 0.6),
        )),
    ),
    "medical_certificate": (
        FieldDef("patient_name", "name", (
            R(rf"(?i:patient[’'`]?s name)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.96, MULTI),
            R(rf"(?i:\bpatient)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.95, MULTI),
            R(rf"^[ \t]*(?i:name)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.95, MULTI),
            # The patient's box with the name on the next line: VA examination questionnaires,
            # CMS certificates of medical necessity ("PATIENT NAME, ADDRESS, ...")
            R(rf"{_ITEM}(?i:name of patient(?:/veteran)?|patient name|veteran/beneficiary[’'`]?s name)"
              rf"{_NEXT_LINE}(?P<v>{PERSON})", 0.93, MULTI),
            # OF 178: "1. Name (Last, First, Middle Initial)" with "Petersen, Astrid" under it
            R(rf"{_ITEM}(?i:name)[ \t]*\((?i:last),[ \t]*(?i:first){_NEXT_LINE}(?P<v>{LAST_FIRST})",
              0.93, MULTI, reorder=True),
            R(rf"(?i:certify that)\s+(?P<v>{PERSON})\s+(?:is|has)\b", 0.9, MULTI),
            # FMLA forms: the employee is the patient on WH-380-E, not on WH-380-F or WH-385
            R(rf"(?i:employee name)[ \t]*:[ \t]*(?P<v>{PERSON})", 0.85, MULTI,
              review_hint=NAME_ROLE_UNCLEAR),
        )),
        FieldDef("issue_date", "date", (
            R(rf"(?:date of issue|issued(?: on)?)\s*[:.]?\s*(?P<v>{D})", 0.96),
            # FMLA: "Signature of Health Care Provider Date: 10/29/2025"
            R(rf"signature of\s+health care provider\s+date[ \t]*:?[ \t]*(?P<v>{D})", 0.95),
            # VA questionnaires: "18D. Date Signed:" with the date on the next line
            # (on VA 21-2680 "DATE SIGNED" is also the veteran's, so it must follow "examiner")
            R(rf"examiner[^\n]*date signed[ \t]*:?[ \t]*(?:\n[^\n]*?)?(?P<v>{D})", 0.93),
            # OF 178: "10. Signature of Examining Physician 11. Date (Month, Day, Year)"
            R(rf"signature of (?:the )?examining physician[^\n]{{0,40}}(?:\n[^\n]{{0,40}})?date[^\n]*\n"
              rf"[ \t_|]*(?P<v>{D})", 0.93),
            # VA 21-2680: "40. SIGNATURE OF EXAMINER (REQUIRED) 41. DATE SIGNED (MM/DD/YYYY)"
            R(rf"signature of examiner[^\n]*date signed[ \t]*\(mm[^\n]*\n[ \t_|]*{_BOXED_DATE}", 0.93),
            # CMS certificates of medical necessity, known by the sentence under the date
            R(rf"physician[’'`]?s signature date[ \t]*{_BOXED_DATE}[^\n]{{0,5}}\n[ \t]*signature and date stamps",
              0.93),
            R(rf"^[^\S\n]*date\s*[:.]\s*(?P<v>{D})", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("incapacity_from", "date", (
            R(rf"period of incapacity\s*:\s*(?P<v>{D})", 0.96),
            R(rf"(?:from|between)\s+(?P<v>{D})\s+(?:to|until|and)\s+{D}", 0.93),
            # FMLA: "incapacitated for more than three consecutive, full calendar days
            # from: 10/28/2025 (mm/dd/yyyy) to 12/17/2025 (mm/dd/yyyy)"
            # (OCR sometimes puts a stray mark before a date: "to .06/17/2026")
            R(rf"incapacitated\b[\s\S]{{0,120}}?from:?\s*{_STRAY}(?P<v>{D})[^\n]{{0,30}}?\bto\s+{_STRAY}{D}",
              0.93),
            R(rf"(?:{_SICK_PERIOD}|{_SICK_FROM}){_STRAY}{_ONE_DATE}", 0.88),
        )),
        FieldDef("incapacity_to", "date", (
            R(rf"period of incapacity\s*:\s*{D}\s*[-–]\s*(?P<v>{D})", 0.96),
            R(rf"(?:from|between)\s+{D}\s+(?:to|until|and)\s+(?P<v>{D})", 0.93),
            R(rf"incapacitated\b[\s\S]{{0,120}}?from:?\s*{_STRAY}{D}[^\n]{{0,30}}?\bto\s+{_STRAY}(?P<v>{D})",
              0.93),
            R(rf"{_SICK_PERIOD}[^\n]{{4,30}}?(?:[ \t][-–]|[-–][ \t])[ \t]*{_ONE_DATE}", 0.88),
            R(rf"{_SICK_FROM}{_UNREAD_START}\s(?:to|until|and)\s+{_STRAY}{_ONE_DATE}", 0.88),
        )),
        FieldDef("physician_name", "name", (
            R(rf"(?i:physician)[ \t]*:[ \t]*{DR}?(?P<v>{PERSON})", 0.95, MULTI),
            R(rf"(?i:health care provider[’'`]?s name)[ \t]*:[ \t]*(?:\((?i:print)\)[ \t]*)?"
              rf"(?P<v>{PERSON})", 0.95, MULTI),
            R(rf"(?i:signed),?\s+{DR}(?P<v>{PERSON})", 0.92, MULTI),
            # The examiner's box with the name on the next line (VA, OF 178)
            R(rf"{_ITEM}(?i:printed name of examiner|examining physician[’'`]?s name|physician name)"
              rf"{_NEXT_LINE}{DR}?(?P<v>{PERSON})", 0.93, MULTI),
            # VA questionnaires: "18B. Examiner's printed name and title (...)" mid-line
            R(rf"(?i:examiner[’'`]?s printed name)[^\n]*\n[ \t_|]*{DR}?(?P<v>{PERSON})", 0.93,
              MULTI),
            # CMS certificates of medical necessity: two lines under "PHYSICIAN NAME, ADDRESS, ..."
            R(rf"(?i:physician name, address)[^\n]*\n(?:[^\n]*(?i:if applicable)[^\n]*\n)?[ \t_|.]*"
              rf"{DR}?(?P<v>{PERSON})", 0.9, MULTI),
            R(rf"^[ \t_|]*{DR}(?P<v>{PERSON})", 0.9, MULTI),
        )),
    ),
    "correspondence": (
        FieldDef("reference_number", "reference", (
            R(rf"(?:our reference|reference|our ref\.?|ref\.? no\.?)\s*:\s*(?P<v>{REF})", 0.96),
            # The Swedish labels in one pattern, so the first on the page wins.
            R(rf"{_SV_REF_CONTEXT}(?!{_SV_GOV_REF})(?P<v>{SV_REF})", 0.95),
            # Only a reference in the Government Offices' format: perhaps the recipient's.
            R(rf"{_SV_REF_CONTEXT}(?P<v>{SV_REF})", 0.45),
        )),
        FieldDef("letter_date", "date", (
            R(rf"^[^\S\n]*date\s*[:.]\s*(?P<v>{D})", 0.95, re.IGNORECASE | re.MULTILINE),
            R(r"^[^\S\n]*sent\s*:[^\n]*?(?P<v>" + D + ")", 0.93, re.IGNORECASE | re.MULTILINE),
            # "Datum: 2024-05-27", "Vårt datum 2024-05-27"
            R(rf"{_SV_DATE_LABEL}[ \t]*[:.]?[ \t]*(?P<v>{D})", 0.95),
            # "Ert datum ... Datum" in a row of labels: our date is the second one on the next line
            R(rf"(?<!\w)ert[ \t]+datum\b[^\n]*?(?<!ert )(?<!\w)datum\b[^\n]*\n[^\n]*?{D}[^\n]*?(?P<v>{D})", 0.94),
            # A row of labels with "Datum" in it, the date on the next line
            R(rf"^(?:(?!(?:dokument)?datum)[^\n]){{0,50}}{_SV_DATE_LABEL}\b[^\n]{{0,50}}\n[^\n]{{0,40}}?"
              rf"(?P<v>{D})", 0.93, re.IGNORECASE | re.MULTILINE),
            # The date with a reference label after it on its line: "2024-05-27  Dnr 2024/78"
            R(rf"(?P<v>{D})[ \t]+(?:{_SV_OWN_REF})\b", 0.92),
            # The date at the start of a line with a reference after it: "2021-04-09  IAF 2021/2",
            # "2022-02-21 FRA beteckning"
            R(r"^[ \t]*(?P<v>\d{4}-\d{2}-\d{2})[ \t|│]+(?=[^\n]*\d|[^\n]*\bbeteckning\b)", 0.9,
              re.IGNORECASE | re.MULTILINE),
            # A place and the date: "Stockholm 2024-05-27", "Lund den 3 maj 2023"
            R(rf"^[ \t]*(?:\d{{3}}[ \t]?\d{{2}}[ \t]+)?(?-i:[A-ZÅÄÖ][a-zåäö]+)(?:,|[ \t]den)?[ \t]+"
              rf"(?P<v>{D})[ \t]*$", 0.9, re.IGNORECASE | re.MULTILINE),
            # A document type in capitals, maybe the page number, then the date: "REMISSVAR 2024-05-27",
            # "YTTRANDE 1 (7) 2023-10-30"
            R(rf"(?<!\w)(?-i:[A-ZÅÄÖ]{{4,}}(?:[ \t]+[A-ZÅÄÖ]{{2,}})*){_SV_PAGE}[ \t]+"
              r"(?P<v>\d{4}-\d{2}-\d{2})(?![\w-])", 0.88),
            R(rf"^[^\S\n]*(?P<v>{D})[^\S\n]*$", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("sender", "org", (
            R(r"^[^\S\n]*from\s*:\s*(?P<v>[^\n]*\S)[^\S\n]*$", 0.95, re.IGNORECASE | re.MULTILINE),
            R(r"^(?P<v>[^\n]*\S)\s+informs:[^\S\n]*$", 0.9, re.MULTILINE),
            R(r"on behalf of\s+(?P<v>[^\n]*\S)[^\S\n]*$", 0.88, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("subject", "text", (
            R(r"^[^\S\n]*(?:subject|re|regarding)\s*:\s*(?P<v>[^\n]{2,119}\S)[^\S\n]*$", 0.95,
              re.IGNORECASE | re.MULTILINE),
        )),
    ),
    # Read by ml/extraction/receipts.py.
    "receipt": (
        FieldDef("vendor_name", "org", ()),
        FieldDef("receipt_date", "date", ()),
        FieldDef("total_amount", "money", ()),
        FieldDef("currency", "currency", ()),
    ),
}

PARSERS: dict[str, Callable[[str], tuple[str | None, float]]] = {
    "date": p.parse_date,
    "money": p.parse_amount,
    "iban": p.normalize_iban,
    "sort_code": lambda s: (bank_account.sort_code(s), 1.0),
    "account_number": lambda s: (bank_account.account_number(s), 1.0),
    "name": p.clean_person_name,
    "org": p.clean_name,
    "reference": p.clean_reference,
    "text": p.clean_name,
    "service": lambda s: (s.strip().capitalize(), 1.0),
}


# A value with any word the OCR read below this confidence gets a review hint, whatever its
# score. Chosen on FATURA's training sample (ADR 0011): misread invoice numbers had a median
# lowest word confidence of 0.41, correctly read ones 0.78. Amounts are left out: there the
# misread values were read as confidently as the correct ones (median 0.95 and 0.92), so the
# hint flagged 105 correct totals to catch 15 wrong ones.
LOW_WORD_CONFIDENCE = 0.6
# On a receipt nothing else confirms the shop's name, often printed in large or decorated letters, or a
# digit of the date (docs/ai-ml.md).
LOW_RECEIPT_CONFIDENCE = {"vendor_name": 0.9, "receipt_date": 0.8}
WORD_CONFIDENCE_KINDS = {"date", "currency", "iban", "sort_code", "account_number", "name", "org", "reference",
                         "text", "service"}
OCR_LOW_CONFIDENCE = "ocr_low_confidence"
# "TOTAL : $22.34 EUR": a symbol before the amount and a code after it. On FATURA's training
# sample this was the OCR reading a leading "5" as "$" (522.34 EUR), so a digit is missing.
CURRENCY_MARKS_DOUBLED = "currency_marks_doubled"
# A total under half or over twice the invoice's subtotal: on FATURA's training sample, the
# OCR had dropped or changed the total's first digit ("795.13" read as "95.13") or read a
# trailing "$" as a digit ("197.10 $" as "197.108"). Discounts and tax stay well inside.
TOTAL_FAR_FROM_SUBTOTAL = "total_far_from_subtotal"
# A total this sure stands right beside a label that means nothing else.
CLEAR_LABEL = 0.9
# The VAT printed beside the total isn't in it ("Invoice Value 200.00", "VAT 40.00").
TOTAL_BEFORE_VAT = "total_before_vat"
# A second reading of a scanned page, with Swedish data only, has other letters where a person's
# name was read. On the US forms' training splits it caught 70 of 77 misread names
# and warned on 3 of 913 right ones (docs/ai-ml.md).
# Only names of people were measured.
OCR_READINGS_DIFFER = "ocr_readings_differ"
SECOND_READING_KINDS = {"name"}
# A scan can bring its own text, which nobody sees: what the picture shows at a value's place is
# something else. Every kind of value, because the text can differ on purpose. On documents set
# aside for the check it flagged 12 of 150 values that passed before, and all 149 that were
# replaced (docs/ai-ml.md).
TEXT_DIFFERS_FROM_PAGE = "text_differs_from_page"
# The same page, but its picture couldn't be read, so nothing was compared.
PAGE_NOT_COMPARED = "page_not_compared"
# Digits right behind a number, after a space or a misread separator: "REF2 7170", "INV-2024.097876",
# "REF-202 3-66002". Not a date, an amount or a word ("INV-123 10/12/2024"). On the training data it
# fits behind none of the numbers that were read right (docs/ai-ml.md).
NUMBER_CUT_OFF = "number_cut_off"
_MORE_DIGITS = re.compile(r"[.:,]\d|[ \t]{1,2}\d{1,6}(?:-\d+)?(?![\d.,/:]\d)(?!\w)")
# "INV-GB-1234567890-2024-": the end is on the next line or was lost. Two hyphens are filling
# ("00000731--").
_ENDS_OPEN = re.compile(r"[^\W_][-/]$")
# In a letter, a line of only a few digits right under the reference: its end, wrapped
# ("0054/TGG" over "2025").
_DIGITS_LINE_BELOW = re.compile(r"[ \t]*\n[ \t]*\d{1,6}[ \t]*(?:\n|$)")
# A digit misread as a letter stops an amount early: "SEK 139 0S7,40" is read as 139, "1l4174.38"
# as 1. Behind the amount comes a run of digits and digit-like letters with at least one of each.
_MORE_MISREAD_DIGITS = re.compile(
    r"[ \t]?[.,]?(?=[\dOoIlSB]*[OoIlSB])(?=[\dOoIlSB.,]*\d)[\dOoIlSB][\dOoIlSB.,]*(?![^\W\d_])")
# A word in a name, a company or a subject that the OCR's dictionary knows only with a letter
# read differently: "Lakeside County Adrninistrative Board" (ml/extraction/spelling.py).
WORD_MISREAD = "word_misread"
WORD_MISREAD_KINDS = {"name", "org", "text"}
# A letter that looks like a digit at the end of a long run of digits: "REF1200O", "INV-2024-3668l".
# Between two digits ("INV5S8636856") the validation rules already warn (number_characters), so
# that isn't repeated here. On the training splits' real invoice and contract numbers it is behind
# none of the 753 that were read right.
DIGIT_MISREAD = "digit_misread"
_LETTER_ENDS_DIGITS = re.compile(r"(?<=\d{3})[OoSlI]$")
_SUBTOTAL_RE = re.compile(rf"\bsub[ _-]?total\s*[:.]?\s*(?P<v>{p.MONEY_PATTERN})", re.IGNORECASE)
_CODE = r"\b(?:SEK|EUR|USD|GBP|NOK|DKK|CHF)\b"
_SYMBOL = r"€|\$|£"

# (start, end, confidence) of each word the OCR read on a page, as offsets into its text.
Words = list[tuple[int, int, float | None]]


_MARK = rf"(?:{'|'.join(p.CURRENCY_CODES)}|€|\$|£|kr)"
_MINUS_BEFORE = re.compile(rf"[-−][ \t]*(?:{_MARK}[ \t]*)?$", re.IGNORECASE)
_MINUS_AFTER = re.compile(rf"(?:[ \t]?{_MARK})?[-−](?!\w)", re.IGNORECASE)
_BRACKET_BEFORE = re.compile(rf"\([ \t]*(?:{_MARK}[ \t]*)?$", re.IGNORECASE)
_BRACKET_AFTER = re.compile(rf"(?:[ \t]*{_MARK})?[ \t]*\)", re.IGNORECASE)


def _whole_amount(text: str, start: int, end: int) -> tuple[int, bool]:
    """Where the amount at start:end really ends, and whether it can be read as it is printed."""
    if re.match(r"[.,]\d(?!\d)", text[end:end + 3]) and not re.search(r"[.,]\d\d$", text[start:end]):
        return end + 2, False  # "100.5"
    before, after = text[max(0, start - 8):start], text[end:end + 8]
    # "El ,212.95": what stands before the comma are digits read as letters.
    unclear = (re.match(r"[.,]\d", after) or before.endswith(",") or _MINUS_BEFORE.search(before) or _MINUS_AFTER.match(after)
               or (_BRACKET_BEFORE.search(before) and _BRACKET_AFTER.match(after)))
    return end, not unclear


# "£313 73": the pence in a column of their own, or the scan lost the point. Only at the end of the line:
# "£6,680 22 $6,680" and "£10,000 12 Months" count something else.
_PENCE_APART = re.compile(r"[ \t]*[ \t|][ \t]*(?P<pence>\d{2})(?=[ \t|°*'’.]*(?:\n|$))")
_CURRENCY_BEFORE = re.compile(rf"(?:{_SYMBOL}|{_CODE})[ \t]*$")


# The first line of an address: "Unit 2 Quarry Farm".
_PLACE = re.compile(r"(?:unit|suite|floor|flat|p\.?o\.? box)\b[ ]?\d", re.IGNORECASE)


def _with_pence(total: Extraction, text: str) -> Extraction:
    """An invoice's total with the pence that stand apart from it, for a person to check."""
    start, end = total.span_start, total.span_end
    if (start is None or end is None or not total.value.endswith(".00")
            or re.search(r"[.,]\d\d$", text[start:end])
            or not _CURRENCY_BEFORE.search(text[max(0, start - 6):start])
            or not (m := _PENCE_APART.match(text, end)) or m["pence"] == "00"):
        return total
    return replace(total, raw_value=text[start:m.end("pence")], span_end=m.end("pence"),
                   value=f"{total.value[:-2]}{m['pence']}",
                   parts=(*total.parts, m.span("pence")) if total.parts else (),
                   review_hints=tuple(dict.fromkeys((*total.review_hints, AMOUNT_UNCLEAR))))


def _not_money(text: str, start: int, end: int, printed: str) -> bool:
    """A time ("Total Hours:Minutes 12:00"), or a reference: eight digits in a row without a currency."""
    return bool(re.match(r":\d\d(?!\d)", text[end:end + 4]) or (printed.strip().isdigit() and end - start >= 8))


def _confirmed(total: str, pages: list[str]) -> bool:
    """Whether something else on the invoice speaks for its total: it is printed again, or another
    amount is it without its VAT, or two others add up to it."""
    value = Decimal(total)
    printed = Counter(Decimal(v) for text in pages for m in re.finditer(p.MONEY_PATTERN, text)
                      if (m["cur1"] or m["cur2"] or re.search(r"[.,]\d\d$", m["num1"] or m["num2"]))
                      and (v := p.parse_amount(m["num1"] or m["num2"])[0]))
    if printed[value] > 1:
        return True
    parts = {v for v in printed if 0 < v < value}
    return any((value - v in parts and (value - v != v or printed[v] > 1))
               or any(abs(value - v * (1 + rate)) <= Decimal("0.01") for rate in VAT_RATES) for v in parts)


def _in_spans(start: int, end: int, spans: tuple[tuple[int, int], ...]) -> bool:
    return any(start < e and end > s for s, e in spans)


def _lowest_word_confidence(words: Words, spans: tuple[tuple[int, int], ...]) -> float | None:
    confs = [c for s, e, c in words if c is not None and _in_spans(s, e, spans)]
    return min(confs) if confs else None


def _compared(e: Extraction, pages: list[str], page_boxes: list[Boxes | None],
              second_readings: Sequence[Sequence[tuple[str, readings.Box]] | None],
              hint: str = OCR_READINGS_DIFFER) -> Extraction:
    """The value with `hint` if the second reading has other letters at its place."""
    if not e.value or not e.page_number or not e.spans:
        return e
    i = e.page_number - 1
    boxes = page_boxes[i] if i < len(page_boxes) else None
    second = second_readings[i] if i < len(second_readings) else None
    if not boxes or second is None:
        return e
    words = [(s, end, box) for s, end, box in boxes if _in_spans(s, end, e.spans)]
    if not words:
        return e
    first = " ".join(pages[i][s:end] for s, end, _ in words)
    there = readings.read_at(*readings.place([box for _, _, box in words]), second)
    if not readings.differs(first, there):
        return e
    return replace(e, review_hints=(*e.review_hints, hint), second_reading=there)


def _with_marks(e: Extraction, page_boxes: list[Boxes | None],
                second_readings: Sequence[Sequence[tuple[str, readings.Box]] | None]) -> Extraction:
    """The value with the marks that only the second reading has, always with a hint."""
    if not e.value or not e.page_number or not e.spans:
        return e
    i = e.page_number - 1
    second = second_readings[i] if i < len(second_readings) else None
    places = [box for s, end, box in (page_boxes[i] if i < len(page_boxes) else None) or ()
              if _in_spans(s, end, e.spans)]
    if not second or not places:
        return e
    value = readings.with_marks(e.value, readings.read_at(*readings.place(places), second))
    if value is None:
        return e
    return replace(e, value=value, review_hints=(*e.review_hints, receipts.MARKS_RESTORED))


def _checked_against_picture(e: Extraction, pages: list[str], page_boxes: list[Boxes | None],
                             pictures: Sequence[readings.Picture | None]) -> Extraction:
    """A value from a text that came with a scan, with a hint unless the picture shows it too."""
    i = (e.page_number or 0) - 1
    picture = pictures[i] if e.value and 0 <= i < len(pictures) else None
    if picture is None:
        return e
    if picture.words is None:
        return replace(e, review_hints=(*e.review_hints, PAGE_NOT_COMPARED))
    return _compared(e, pages, page_boxes, [p and p.words for p in pictures], TEXT_DIFFERS_FROM_PAGE)


def _name_key(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.casefold()))


def _checked_vendor(e: Extraction, pages: list[str]) -> Extraction:
    """The vendor without "REMIT TO" in front, or no vendor when the value is only a label's
    words or the customer's name. No other candidate takes its place: what is left would be
    weaker evidence than what was just found wrong."""
    if not e.value:
        return e
    prefix = _REMIT_TO.match(e.raw_value)
    if prefix:
        raw = e.raw_value[prefix.end():]
        e = replace(e, raw_value=raw, value=p.clean_name(raw)[0], span_start=e.span_start + prefix.end())
    customers = {_name_key(m["v"]) for text in pages for m in _CUSTOMER.finditer(text)}
    if (not e.value or all(_LABEL_WORD.fullmatch(w) for w in re.findall(r"\w+", e.value))
            or _name_key(e.value) in customers):
        return Extraction(e.name, None, None, 0.0, None, None, None)
    return e


def _far_from_subtotal(total: str, text: str, total_pos: int | None = None) -> bool:
    matches = list(_SUBTOTAL_RE.finditer(text))
    above = [m for m in matches if total_pos is not None and m.start() < total_pos]
    # The nearest subtotal above the total. Without one, the first below it: a "total" above every
    # subtotal is often no total at all, such as a word in an item's description.
    m = above[-1] if above else (matches[0] if matches else None)
    subtotal = p.parse_amount(m.group("v"))[0] if m else None
    if not subtotal or float(subtotal) <= 0:
        return False
    ratio = float(total) / float(subtotal)
    return ratio < 0.5 or ratio > 2


# Evidence of a document's numeric date order: a format printed on the form, OCR misreadings
# included ("(mmidd/yyyy)", "MM/DDIYYYY", "Date (Month, Day, Year)"), or a date that can only
# be read one way ("10/29/2025", "29/10/2025").
_MDY_HINT = re.compile(r"\bmm[\s/|il1y.\-]{0,2}dd[\s/|il1y.\-]{0,2}yy(?:yy)?\b|"
                       r"\bmonth[ ,/]+day[ ,/]+year\b", re.IGNORECASE)
_DMY_HINT = re.compile(r"\bdd[\s/|il1.\-]{0,2}mm[\s/|il1.\-]{0,2}yy(?:yy)?\b|"
                       r"\bday[ ,/]+month[ ,/]+year\b", re.IGNORECASE)
_NUMERIC_DATE = re.compile(rf"(?<!\d)\d{{1,2}}[./]\d{{1,2}}[./]\d{{4}}(?!\d)|{p.DASHED_DATE}")


def _order_votes(pages: list[str]) -> dict[str, bool]:
    text = "\n".join(pages)
    votes = {"mdy": bool(_MDY_HINT.search(text)), "dmy": bool(_DMY_HINT.search(text))}
    for m in _NUMERIC_DATE.finditer(text):
        a, b, _ = map(int, re.split(r"[./-]", m[0]))
        if 12 < a <= 31 and 1 <= b <= 12:  # an OCR misreading ("98/07/1987") is no evidence
            votes["dmy"] = True
        elif 12 < b <= 31 and 1 <= a <= 12:
            votes["mdy"] = True
    return votes


def date_order(pages: list[str]) -> str | None:
    """The document's numeric date order, "mdy" or "dmy", or None when nothing on it says, or
    it says both."""
    found = [k for k, v in _order_votes(pages).items() if v]
    return found[0] if len(found) == 1 else None


# A contract's period as a range: "Contract Dates 05/28/20 - 06/01/20". The PDF's text may put
# other columns' headings between this label and the range.
_SHORT_DATE = p.SHORT_DATE_PATTERN
_RANGE = rf"(?<![\d/])(?P<a>{_SHORT_DATE})[ \t]*-[ \t]*(?P<b>{_SHORT_DATE})(?![\d/])"
_PERIODS = (
    (re.compile(rf"\b(?:contract|schedule|flight) dates[ \t]*:?\s*{_RANGE}", re.IGNORECASE), 0.95),
    (re.compile(rf"\bflight[ \t]*:\s*{_RANGE}", re.IGNORECASE), 0.95),
    (re.compile(rf"\bcontract dates\b[^\n]*\n(?:[^\n]*\n){{0,4}}?[^\n]*?{_RANGE}", re.IGNORECASE), 0.9),
)


def _with_long_years(pages: list[str]) -> list[str]:
    short = re.compile(rf"(?<![\d/-]){_SHORT_DATE}(?![\d/-])")
    return [short.sub(lambda m: p.expand_short_year(m[0]) or m[0], t) for t in pages]


def _short_date_order(pages: list[str]) -> str | None:
    """date_order, with two-digit years as evidence too: "05/28/20" has its month first."""
    return date_order(_with_long_years(pages))


_WRITTEN_MONTH_FIRST = re.compile(rf"\b(?:{p.MONTH_ALT})\.?\s+\d{{1,2}},\s*\d{{4}}\b", re.IGNORECASE)


def shows_month_first(pages: list[str]) -> bool:
    """Whether anything on the document puts the month first, also when something else puts the
    day first: a numeric date or a printed format, with two-digit years too, or "March 4, 2026".
    Not used to read a date. It keeps `date_order_unknown` where an operator's setting would
    otherwise answer it (backend/app/workflows/processing/routing.py)."""
    return (_order_votes(_with_long_years(pages))["mdy"]
            or any(_WRITTEN_MONTH_FIRST.search(t) for t in pages)
            or any(_month_first_range(m["a"], m["b"]) for regex, _ in _PERIODS for t in pages
                   for m in regex.finditer(t)))


_PAYMENT_DAYS = re.compile(r"\b(\d{1,3})\s+days\s+net\b|\bnet\s+(\d{1,3})\s+days\b|"
                           r"\bwithin\s+(\d{1,3})\s+days\b", re.IGNORECASE)


def payment_days(pages: list[str]) -> int | None:
    """The days an invoice gives for paying it ("45 days net"), or None when it names none or
    different ones. Not used to read a value: the routing compares it with the dates."""
    found = {int(next(filter(None, m.groups()))) for t in pages for m in _PAYMENT_DAYS.finditer(t)}
    return found.pop() if len(found) == 1 else None


# Not "20-10-12": that can be a bank's sort code.
_DATE_LINE = re.compile(rf"^[ \t]*(?P<v>{D}|{p.WRITTEN_DATE_PATTERN})[ \t]*$", re.IGNORECASE | re.MULTILINE)
_COMPANY_LINE = re.compile(rf"^(?![^\n]*:)(?P<v>[^\n]{{3,80}}?\b(?:{COMPANY_FORMS}))\.?[^\S\n]*$", re.MULTILINE)


# Words, not a number, a date or the document's title.
_COULD_START_A_NAME = re.compile(rf"(?!\s*{_TITLE}\s*$)[^\d\n:]*[A-Za-zÅÄÖåäöÉéÜü]{{2}}[^\d\n:]*")


def is_letterhead(pages: list[str], name: str | None) -> bool:
    """Whether a company stands alone on one of the first three lines of the document, where an
    invoice names its sender. Not when another company has a line of its own, which could be the
    sender, with the customer's address at the top, when the name starts with a stray mark, or when
    the line above could be its first half ("Quarry Lane Ground" / "Maintenance Ltd").
    Not used to read a name: the routing asks less about such a vendor."""
    if not name or not name[0].isalnum():
        return False
    lines = [line for line in pages[0].splitlines() if line.strip()][:3] if pages else []
    key = _name_key(name)
    at = next((i for i, line in enumerate(lines) if _name_key(line) == key), None)
    return (at is not None and not (at and _COULD_START_A_NAME.fullmatch(lines[at - 1]))
            and all(_name_key(m["v"]) == key for t in pages for m in _COMPANY_LINE.finditer(t)))


def _month_first_range(a: str, b: str) -> bool:
    """"05/06/20 - 06/01/20" ends before it starts, unless the month comes first."""
    raw = [p.expand_short_year(d) for d in (a, b)]
    if not all(raw):
        return False
    (start, end), (us_start, us_end) = ([p.parse_date(r, order)[0] for r in raw] for order in p.DATE_ORDERS)
    return not (start and end and start <= end) and bool(us_start and us_end and us_start <= us_end)


def _ocr_factor(page_confidence: float | None) -> float:
    if page_confidence is None:
        return 1.0  # text layer: exact
    # Map mean word confidence (typ. 0.6-0.97) to a penalty in [0.75, 1].
    return max(0.75, min(1.0, 0.75 + (page_confidence - 0.6) * 0.7))


class RuleBasedExtractor:
    version = EXTRACTOR_VERSION

    def field_names(self, doc_type: str) -> list[str]:
        return [f.name for f in FIELDS.get(doc_type, ())]

    def extract(
        self,
        doc_type: str,
        pages: list[str],
        page_confidences: list[float | None] | None = None,
        page_words: list[Words | None] | None = None,
        page_boxes: list[Boxes | None] | None = None,
        second_readings: list[list[tuple[str, readings.Box]] | None] | None = None,
        pictures: list[readings.Picture | None] | None = None,
    ) -> list[Extraction]:
        """`page_words` (optional) are the OCR's words per page: values read from a word with
        low OCR confidence get the `ocr_low_confidence` review hint. `page_boxes` (optional) are
        the words' places on the page, for values the text's order separates from their label.
        `second_readings` (optional) are the words of a second reading of each page with their
        places: a person's name that reads differently there gets `ocr_readings_differ`, and a
        Swedish receipt's shop the marks of å, ä and ö that only they have.
        `pictures` (optional) are our own readings of the pages whose text came with the file:
        any value the picture doesn't show at its place gets `text_differs_from_page`."""
        confs = page_confidences or [None] * len(pages)
        if doc_type == "invoice":
            pages = [email_header.without(text) for text in pages]
        order = date_order(pages)
        results: dict[str, Extraction] = {}
        for fdef in FIELDS.get(doc_type, ()):
            if fdef.kind == "currency":
                continue
            results[fdef.name] = self._extract_field(fdef, pages, confs, order)
        if doc_type == "invoice":
            results["vendor_name"] = _checked_vendor(results["vendor_name"], pages)
            self._iban(pages, confs, results)
            self._british_account(pages, confs, results)
            if p.parse_date(results["invoice_number"].raw_value or "")[0]:  # "Invoice Number" over a date
                results["invoice_number"] = Extraction("invoice_number", None, None, 0.0, None, None, None)
            if page_boxes:
                self._from_layout(pages, confs, page_boxes, results)
            total = results.get("total_amount")
            if total and total.value and total.page_number and total.span_start is not None:
                text = pages[total.page_number - 1]
                total = results["total_amount"] = _with_pence(total, text)
                if (re.search(rf"(?:{_SYMBOL})[ \t]*$", text[max(0, total.span_start - 3):total.span_start])
                        and re.match(rf"[ \t]*{_CODE}", text[total.span_end:])):
                    total.review_hints = (*total.review_hints, CURRENCY_MARKS_DOUBLED)
                if _far_from_subtotal(total.value, text, total.span_start):
                    total.review_hints = (*total.review_hints, TOTAL_FAR_FROM_SUBTOTAL)
                # Digits are misread on scans. A clear label in a PDF's own text needs no second proof.
                # A bare whole number can be a count ("Total: 2 hours").
                if ((confs[total.page_number - 1] is not None or total.confidence < CLEAR_LABEL
                     or text[total.span_start:total.span_end].isdigit())
                        and not _confirmed(total.value, pages)):
                    total.review_hints = (*total.review_hints, receipts.TOTAL_NOT_CONFIRMED)
            results["currency"] = self._currency(pages, confs, total)
            if page_boxes:
                self._placed_beside_invoice(pages, confs, page_boxes, results)
                self._placed_payee(pages, confs, page_boxes, results)
        if doc_type == "receipt":
            self._receipt(pages, confs, page_boxes, results)
            if page_boxes and second_readings and receipts.is_swedish("\n".join(pages)):
                results["vendor_name"] = _with_marks(results["vendor_name"], page_boxes, second_readings)
        if doc_type == "correspondence" and pages and not results["sender"].value:
            found = first_authority(pages[0])
            if found:
                value, quality = p.clean_name(found.value)
                if value:
                    confidence = round(AUTHORITY_STRENGTH * quality * _ocr_factor(confs[0]), 4)
                    results["sender"] = Extraction("sender", pages[0][found.start:found.end], value,
                                                   confidence, 1, found.start, found.end)
        if doc_type == "contract":
            self._parties(pages, confs, results)
            if page_boxes and not results["contract_number"].value:
                self._placed_contract_number(pages, confs, page_boxes, results)
            if not results["start_date"].value and not results["end_date"].value:
                self._period(pages, confs, results)
            if not results["start_date"].value:
                self._agreement_date(pages, confs, results)
        for fdef in FIELDS.get(doc_type, ()):
            e = results[fdef.name]
            if (fdef.kind == "reference" and e.value and e.page_number and e.span_end is not None
                    and (_MORE_DIGITS.match(pages[e.page_number - 1], e.span_end)
                         or _ENDS_OPEN.search(pages[e.page_number - 1][e.span_start:e.span_end])
                         or (doc_type == "correspondence"
                             and _DIGITS_LINE_BELOW.match(pages[e.page_number - 1], e.span_end)))):
                e.review_hints = (*e.review_hints, NUMBER_CUT_OFF)
            if (fdef.kind == "money" and e.value and e.page_number and e.span_end is not None
                    and NUMBER_CUT_OFF not in e.review_hints
                    and _MORE_MISREAD_DIGITS.match(pages[e.page_number - 1], e.span_end)):
                e.review_hints = (*e.review_hints, NUMBER_CUT_OFF)
            if (fdef.kind == "reference" and e.value
                    and _LETTER_ENDS_DIGITS.search(e.raw_value or e.value)):
                e.review_hints = (*e.review_hints, DIGIT_MISREAD)
            if fdef.kind in WORD_MISREAD_KINDS and e.value and spelling.misread_word(e.value):
                e.review_hints = (*e.review_hints, WORD_MISREAD)
        if page_words:
            kinds = {f.name: f.kind for f in FIELDS.get(doc_type, ())}
            for e in results.values():
                if kinds.get(e.name) not in WORD_CONFIDENCE_KINDS:
                    continue
                words = page_words[e.page_number - 1] if e.value and e.page_number else None
                if words and e.spans:
                    lowest = _lowest_word_confidence(words, e.spans)
                    limit = LOW_RECEIPT_CONFIDENCE.get(e.name) if doc_type == "receipt" else None
                    if lowest is not None and lowest < (limit or LOW_WORD_CONFIDENCE):
                        e.review_hints = (*e.review_hints, OCR_LOW_CONFIDENCE)
        if page_boxes and second_readings:
            kinds = {f.name: f.kind for f in FIELDS.get(doc_type, ())}
            for name, e in results.items():
                if kinds.get(name) in SECOND_READING_KINDS:
                    results[name] = _compared(e, pages, page_boxes, second_readings)
        if page_boxes and pictures:
            for name, e in results.items():
                results[name] = _checked_against_picture(e, pages, page_boxes, pictures)
        self._likely_missed(pages, results)
        return [results[f.name] for f in FIELDS.get(doc_type, ()) if f.name in results]

    def _extract_field(
        self, fdef: FieldDef, pages: list[str], confs: list[float | None], order: str | None = None
    ) -> Extraction:
        parser = PARSERS[fdef.kind]
        candidates: list[tuple[float, str, str, int, int, int, tuple[str, ...],
                               tuple[tuple[int, int], ...]]] = []
        strong_found = False
        for rule_rank, rule in enumerate(fdef.rules):
            regex = re.compile(rule.pattern, rule.flags)
            for page_index, text in enumerate(pages):
                for m in regex.finditer(text):
                    groups = m.groupdict()
                    parts: tuple[tuple[int, int], ...] = ()
                    if groups.get("first") and groups.get("last"):
                        raw = f"{m['first']} {m['last']}"
                        start, end = m.start("first"), m.end("last")
                        parts = (m.span("first"), m.span("last"))
                    elif groups.get("month"):
                        raw = text[m.start("month"):m.end("year")]
                        start, end = m.start("month"), m.end("year")
                    elif groups.get("v") is not None:
                        raw = m["v"]
                        start, end = m.span("v")
                    else:
                        continue
                    if fdef.kind == "money":
                        num = re.search(p.AMOUNT_NUM, raw)
                        if not num:
                            continue
                        start, end = start + num.start(), start + num.end()
                        if _not_money(text, start, end, m["v"]):
                            continue
                        end, clear = _whole_amount(text, start, end)
                        raw = text[start:end]
                    hints = (rule.review_hint,) if rule.review_hint else ()
                    plausible = True
                    if groups.get("month"):
                        value, quality = p.parse_date(f"{m['month']}/{m['day']}/{m['year']}", "mdy")
                    elif fdef.kind == "date":
                        value, quality = p.parse_date(raw, order)
                        if order is None and p.date_order_ambiguous(raw):
                            hints = (*hints, DATE_ORDER_UNKNOWN)
                    elif fdef.kind == "name":
                        value, quality = p.clean_person_name(raw, rule.reorder)
                        if value and (" " not in value or re.search(r"\d", value)
                                      or _CONTINUES.match(text, end)):
                            hints = (*hints, NAME_IMPLAUSIBLE)
                            plausible = False
                            if not re.search(r"\d", value):  # a digit already lowered the quality
                                quality *= 0.6
                    else:
                        value, quality = parser(raw)
                        if fdef.kind == "money" and (quality < 1 or not clear):
                            hints = (*hints, AMOUNT_UNCLEAR)
                    if value is None:
                        continue
                    score = rule.strength * quality * _ocr_factor(confs[page_index])
                    candidates.append((score - rule_rank * 1e-3, value, raw, page_index + 1, start, end,
                                       hints, parts))
                    strong_found = strong_found or plausible
            if strong_found and rule.strength >= 0.9:
                # A strong anchored rule matched; do not mix in weaker evidence. An implausible name
                # ("Leila" from "Leila 5jöberg") does not count: a weaker rule may still read it whole.
                break
        if not candidates:
            return Extraction(fdef.name, None, None, 0.0, None, None, None)
        candidates.sort(key=lambda c: c[0], reverse=True)
        best = candidates[0]
        distinct = {c[1] for c in candidates}
        agreement = 1.0 if len(distinct) == 1 else 0.8  # conflicting evidence lowers confidence
        confidence = round(max(0.0, min(1.0, best[0] * agreement)), 4)
        return Extraction(fdef.name, best[2], best[1], confidence, best[3], best[4], best[5], best[6],
                          parts=best[7])

    def _receipt(
        self, pages: list[str], confs: list[float | None], page_boxes: list[Boxes | None] | None,
        results: dict[str, Extraction],
    ) -> None:
        """A receipt's fields. Its pages are read as one text, because the total can stand on the last."""
        text = "\n".join(pages)
        starts = [0, *accumulate(len(page) + 1 for page in pages)]
        rows = receipts.Rows(text)
        if receipts.in_swedish(text):
            rows = receipts.rows(text, starts[:-1], page_boxes)
        total = receipts.read_total(rows.text)
        if total and (not _whole_amount(rows.text, total.start, total.end)[1] or receipts.cut_at_a_space(
                rows.text[max(0, total.start - 2):total.start], rows.text[total.start:total.end])):
            total = replace(total, hints=(*total.hints, AMOUNT_UNCLEAR))
        currency = receipts.read_currency(rows.text, total)
        day = receipts.read_date(text, _short_date_order(pages), DATE_ORDER_UNKNOWN)
        for name, read in (("vendor_name", receipts.read_shop(text)),
                           ("receipt_date", day), ("total_amount", rows.place(total)),
                           ("currency", rows.place(currency))):
            if read is None:
                results[name] = Extraction(name, None, None, 0.0, None, None, None)
                continue
            page_index = bisect_right(starts, read.start) - 1
            start, end = read.start - starts[page_index], read.end - starts[page_index]
            confidence = round(read.strength * _ocr_factor(confs[page_index]), 4)
            results[name] = Extraction(name, text[read.start:read.end], read.value, confidence,
                                       page_index + 1, start, end, read.hints,
                                       parts=tuple((s - starts[page_index], e - starts[page_index])
                                                   for s, e in read.parts))

    def _parties(
        self, pages: list[str], confs: list[float | None], results: dict[str, Extraction]
    ) -> None:
        """party_a/party_b: "Party A:" labels anywhere first, else the first preamble found."""
        def fill(finder) -> None:
            for page_index, text in enumerate(pages):
                found = finder(text)
                for name, match in zip(("party_a", "party_b"), found, strict=True):
                    if results[name].value or not match:
                        continue
                    value, quality = p.clean_name(match.raw)
                    if value is None:
                        continue
                    confidence = round(match.strength * quality * _ocr_factor(confs[page_index]), 4)
                    hints = (match.review_hint,) if match.review_hint else ()
                    results[name] = Extraction(name, match.raw, value, confidence, page_index + 1,
                                               match.start, match.end, hints)
                if finder is find_parties and found[0]:
                    return  # parties come from one preamble, not from two different pages

        fill(find_labelled)
        if not all(results[f].value for f in ("party_a", "party_b")):
            fill(find_parties)

    def _placed_contract_number(
        self, pages: list[str], confs: list[float | None], page_boxes: list[Boxes | None],
        results: dict[str, Extraction]
    ) -> None:
        """contract_number from its place beside the label. The stronger label decides where it
        has a number, and different numbers beside the same label give none."""
        found = [(i, contract_numbers(text, boxes))
                 for i, (text, boxes) in enumerate(zip(pages, page_boxes, strict=True)) if boxes]
        for kind in (0, 1):
            placed = [(i, value) for i, values in found for value in values[kind]]
            if not placed:
                continue
            if len({v.raw for _, v in placed}) == 1:
                page_index, v = placed[0]
                value, quality = p.clean_reference(v.raw)
                if value is not None:
                    confidence = round(v.strength * quality * _ocr_factor(confs[page_index]), 4)
                    results["contract_number"] = Extraction(
                        "contract_number", v.raw, value, confidence, page_index + 1, v.start, v.end)
            return

    def _from_layout(
        self, pages: list[str], confs: list[float | None], page_boxes: list[Boxes | None],
        results: dict[str, Extraction]
    ) -> None:
        """An invoice's values from their places (ml/extraction/invoice_layout.py). A value beside or
        under its label replaces one that the text's order gave."""
        layout, order = Layout(pages, page_boxes), _short_date_order(pages)

        def put(name: str, found: Found, hints: tuple[str, ...] = ()) -> None:
            confidence = round(found.strength * _ocr_factor(confs[found.page]), 4)
            start, end = found.parts[0][0], found.parts[-1][1]
            results[name] = Extraction(name, found.raw, found.value, confidence, found.page + 1,
                                       min(start, end), max(start, end), hints, parts=found.parts)

        def date_hints(raw: str) -> tuple[str, ...]:
            return (DATE_ORDER_UNKNOWN,) if order is None and p.date_order_ambiguous(p.usual_date(raw)) else ()

        old = results["invoice_number"]
        in_place = old.value and any(_in_spans(s, e, old.spans) for s, e, _ in page_boxes[old.page_number - 1] or ())
        if (number := layout.number()) and number.value != old.value and (in_place or not old.value):
            put("invoice_number", number)
        for name, day in (("invoice_date", layout.invoice_date(order)), ("due_date", layout.due_date(order))):
            if day and day.value != results[name].value and (
                    not results[name].value or day.strength > results[name].confidence):
                put(name, day, date_hints(day.raw))
        if not results["invoice_date"].value:
            self._date_alone(pages, confs, results, order)

        total, known = layout.total()
        old = results["total_amount"]
        if total and (not old.value or old.confidence < 0.9 or known) and total.value != old.value:
            put("total_amount", total, (AMOUNT_UNCLEAR,) if total.unclear else ())
        if not known and (gross := layout.with_vat(results["total_amount"].value)):
            put("total_amount", gross)
        elif known and (more := layout.more_than(results["total_amount"].value)):
            put("total_amount", more)
        if not results["total_amount"].value and (only := layout.only_amount()):
            put("total_amount", only)
        if (found := results["total_amount"]).value and layout.before_vat(found.value):
            found.review_hints = (*found.review_hints, TOTAL_BEFORE_VAT)

        vendor = results["vendor_name"]
        if vendor.value and VENDOR_UNLABELLED not in vendor.review_hints:
            return
        supplier, labelled = layout.supplier()
        if supplier:
            put("vendor_name", supplier, () if labelled else (VENDOR_UNLABELLED,))
        elif vendor.value and (whole := layout.completed(vendor.value)):
            put("vendor_name", whole, (VENDOR_UNLABELLED,))

    @staticmethod
    def _iban(pages: list[str], confs: list[float | None], results: dict[str, Extraction]) -> None:
        """No IBAN that starts with no country's code ("VF77BBHW6HJ754724", a vehicle's number). One that
        goes on in the next line, if its check digits are right."""
        found = results["iban"]
        if found.value and found.value[:2] not in p.IBAN_LENGTHS:
            results["iban"] = found = Extraction("iban", None, None, 0.0, None, None, None)
        if found.value:
            return
        for page_index, text in enumerate(pages):
            for m in re.finditer(r"\bIBAN\b[\s:.]*(?P<v>[A-Z]{2}\d{2}[A-Z0-9 \n]{11,45})", text):
                at = [i for i, c in enumerate(m["v"]) if not c.isspace()][:p.IBAN_LENGTHS.get(m["v"][:2], 0)]
                value, quality = p.normalize_iban(m["v"][:at[-1] + 1]) if at else (None, 0.0)
                if value and quality == 1 and len(value) == p.IBAN_LENGTHS[value[:2]]:
                    start, end = m.start("v"), m.start("v") + at[-1] + 1
                    confidence = round(0.95 * _ocr_factor(confs[page_index]), 4)
                    results["iban"] = Extraction("iban", text[start:end], value, confidence, page_index + 1, start, end)
                    return

    @staticmethod
    def _british_account(
        pages: list[str], confs: list[float | None], results: dict[str, Extraction]
    ) -> None:
        if (found := bank_account.find(pages)) is None:
            return
        text, confidence = pages[found.page], round(0.95 * _ocr_factor(confs[found.page]), 4)
        for name, (start, end) in (("sort_code", found.sort_code), ("account_number", found.account_number)):
            raw = text[start:end]
            results[name] = Extraction(name, raw, PARSERS[name](raw)[0], confidence, found.page + 1, start, end)

    def _date_alone(
        self, pages: list[str], confs: list[float | None], results: dict[str, Extraction], order: str | None
    ) -> None:
        """The only date that has a line of the first page to itself, for a person to check."""
        found = {}
        for m in _DATE_LINE.finditer(pages[0] if pages else ""):
            value, quality = p.parse_date(p.usual_date(m["v"]), order)
            if value:
                found.setdefault(value, (m, quality))
        if len(found) == 1:
            value, (m, quality) = found.popitem()
            confidence = round(UNLABELLED_DATE * quality * _ocr_factor(confs[0]), 4)
            results["invoice_date"] = Extraction("invoice_date", m["v"], value, confidence, 1, *m.span("v"))

    def _placed_beside_invoice(
        self, pages: list[str], confs: list[float | None], page_boxes: list[Boxes | None],
        results: dict[str, Extraction]
    ) -> None:
        """invoice_number and invoice_date from their place beside the label, where the text gave
        none. Different values beside the same label give none."""
        order = _short_date_order(pages)
        for name, find in (("invoice_number", invoice_numbers), ("invoice_date", invoice_dates)):
            if results[name].value:
                continue
            placed = [(i, v) for i, (text, boxes) in enumerate(zip(pages, page_boxes, strict=True)) if boxes
                      for v in find(text, boxes)]
            if len({v.raw for _, v in placed}) != 1:
                continue
            page_index, v = placed[0]
            hints: tuple[str, ...] = ()
            if name == "invoice_date":
                raw = p.expand_short_year(v.raw)
                value, quality = p.parse_date(raw, order) if raw else (None, 0.0)
                if raw and order is None and p.date_order_ambiguous(raw):
                    hints = (DATE_ORDER_UNKNOWN,)
            else:
                value, quality = p.clean_reference(v.raw)
            if value is not None:
                confidence = round(v.strength * quality * _ocr_factor(confs[page_index]), 4)
                results[name] = Extraction(name, v.raw, value, confidence, page_index + 1, v.start, v.end, hints)

    def _placed_payee(
        self, pages: list[str], confs: list[float | None], page_boxes: list[Boxes | None],
        results: dict[str, Extraction]
    ) -> None:
        """vendor_name from the name under "Remit To" or "Payment To", where no label named the
        vendor. A company's name beats its station's call sign beside it. A single word that is no
        call sign is questioned. Different names give no
        vendor: a person decides. The text's order isn't asked whether the name is the customer's:
        it can put "Billing Address:" right before the name that stands under "Remit To"."""
        vendor = results["vendor_name"]
        if vendor.value and VENDOR_UNLABELLED not in vendor.review_hints:
            return
        placed = [(i, v) for i, (text, boxes) in enumerate(zip(pages, page_boxes, strict=True)) if boxes
                  for v in payees(text, boxes)
                  if not all(_LABEL_WORD.fullmatch(w) for w in re.findall(r"\w+", v.raw))
                  and not NO_NAME.match(v.raw) and not _PLACE.match(v.raw)
                  # A single word doesn't replace a name that another sign gave.
                  and not (vendor.value and v.strength == SHORT_STRENGTH and not is_call_sign(v.raw))]
        names = [(i, v) for i, v in placed if v.strength != SHORT_STRENGTH] or placed
        if not names:
            return
        if len({_name_key(v.raw) for _, v in names}) != 1:
            results["vendor_name"] = Extraction("vendor_name", None, None, 0.0, None, None, None)
            return
        page_index, v = names[0]
        value, quality = p.clean_name(v.raw)
        if value is None:
            return
        hints: tuple[str, ...] = ()
        if is_call_sign(value):
            quality = 1.0  # a call sign may have a channel number
        elif v.strength == SHORT_STRENGTH or v.raw.count("(") != v.raw.count(")"):
            hints = (NAME_IMPLAUSIBLE,)
        confidence = round(v.strength * quality * _ocr_factor(confs[page_index]), 4)
        results["vendor_name"] = Extraction("vendor_name", v.raw, value, confidence, page_index + 1, v.start,
                                            v.end, hints, parts=v.parts)

    def _period(
        self, pages: list[str], confs: list[float | None], results: dict[str, Extraction]
    ) -> None:
        """start_date and end_date from one labelled range; a range that ends before it starts
        was misread and is left out."""
        order = _short_date_order(pages)
        for regex, strength in _PERIODS:
            for page_index, text in enumerate(pages):
                for m in regex.finditer(text):
                    raw = [p.expand_short_year(m[g]) for g in ("a", "b")]
                    month_first = order is None and _month_first_range(m["a"], m["b"])
                    read = [p.parse_date(r, "mdy" if month_first else order) if r else (None, 0.0) for r in raw]
                    (start, _), (end, _) = read
                    if start is None or end is None or start > end:
                        continue
                    unclear = order is None and any(p.date_order_ambiguous(r) for r in raw)
                    hints = (DATE_ORDER_UNKNOWN,) if unclear else ()
                    for name, g, (value, quality) in zip(("start_date", "end_date"), "ab", read,
                                                         strict=True):
                        confidence = round(strength * quality * _ocr_factor(confs[page_index]), 4)
                        results[name] = Extraction(name, m[g], value, confidence, page_index + 1,
                                                   m.start(g), m.end(g), hints)
                    return

    def _agreement_date(
        self, pages: list[str], confs: list[float | None], results: dict[str, Extraction]
    ) -> None:
        """start_date from the contract's opening sentence, for a person to check."""
        if found := find_agreement_date(pages):
            confidence = round(OPENING_STRENGTH * found.quality * _ocr_factor(confs[found.page_index]), 4)
            results["start_date"] = Extraction("start_date", found.raw, found.value, confidence,
                                               found.page_index + 1, found.start, found.end,
                                               (START_IS_AGREEMENT_DATE,))

    def _likely_missed(self, pages: list[str], results: dict[str, Extraction]) -> None:
        read = {(e.page_number, e.span_start) for e in results.values() if e.value}
        for name in (missed.LABELS.keys() | missed.DAMAGED_FIELDS) & results.keys():
            if results[name].value:
                continue
            label = missed.find_label(name, pages, read) if name in missed.LABELS else None
            if label := label or missed.find_damaged(name, pages, read):
                results[name] = replace(results[name], page_number=label.page_number, span_start=label.start,
                                        span_end=label.end,
                                        review_hints=(*results[name].review_hints, LIKELY_MISSED))

    def _currency(
        self, pages: list[str], confs: list[float | None], total: Extraction | None
    ) -> Extraction:
        if total and total.page_number and total.span_start is not None:
            text = pages[total.page_number - 1]
            window_start = max(0, total.span_start - 6)
            window = text[window_start : total.span_end + 6]
            # A written code before a symbol: the OCR misreads digits as "$" and "S" but
            # doesn't invent a code.
            m = re.search(_CODE, window) or re.search(rf"{_SYMBOL}|\b(?i:kr)\b", window)
            if m:
                cur = p.parse_currency(m.group(0))
                if cur:
                    conf = round(0.97 * _ocr_factor(confs[total.page_number - 1]), 4)
                    return Extraction("currency", m.group(0), cur, conf, total.page_number,
                                      window_start + m.start(), window_start + m.end())
        for page_index, text in enumerate(pages):
            m = re.search(r"\b(SEK|EUR|USD|GBP|NOK|DKK|CHF)\b", text)
            if m:
                return Extraction("currency", m.group(0), m.group(0), 0.6, page_index + 1,
                                  m.start(), m.end())
        # "£" at the lines' amounts but not at the total: the only sign on the document.
        signs = [(i, m) for i, text in enumerate(pages) for m in re.finditer(_SYMBOL, text)]
        if len({m[0] for _, m in signs}) == 1:
            page_index, m = signs[0]
            return Extraction("currency", m[0], p.parse_currency(m[0]), 0.6, page_index + 1, m.start(), m.end())
        return Extraction("currency", None, None, 0.0, None, None, None)
