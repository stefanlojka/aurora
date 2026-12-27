"""Deterministic synthetic document generator.

AURORA must never use real personal or medical data, so the training and
evaluation corpus is generated. All names, organisations, identifiers and
amounts below are fictional.

Design choices that keep the evaluation honest:
* several templates per class, with *held-out templates* that only appear in
  the test split (measures generalisation to unseen layouts, not memorisation);
* cross-class "confuser" documents (e.g. a letter about an unpaid invoice, an
  application for sickness benefit that mentions a medical certificate);
* varied date/amount formats and simulated OCR noise on a share of documents;
* realistic class imbalance.

Known limitation: the extractor and the templates are written by the same
author, so extraction scores on this corpus are optimistic for real documents.
"""

from __future__ import annotations

import random
import string
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal

# Template sets: "v1" = original training layouts; "v2" adds more diverse
# *training* layouts (added after model 0.9.0 failed its quality gates on the
# held-out contract layout). Held-out test templates are identical in both.
TEMPLATE_SETS = {"v1": "1.0.0", "v2": "1.1.0", "v3": "1.2.0"}
GENERATOR_VERSION = TEMPLATE_SETS["v2"]

# Invoice fields that no synthetic document prints. "Nothing to find, nothing found" isn't scored for them.
NEVER_PRINTED = frozenset({"sort_code", "account_number"})
LABELS = ["invoice", "contract", "application", "medical_certificate", "correspondence"]

# Relative frequencies (realistic imbalance: invoices dominate a mailroom).
CLASS_WEIGHTS = {
    "invoice": 0.30,
    "correspondence": 0.22,
    "application": 0.20,
    "contract": 0.15,
    "medical_certificate": 0.13,
}

FIRST = [
    "Anna", "Erik", "Maja", "Lars", "Sofia", "Johan", "Elin", "Karl", "Nora", "Oskar", "Leila",
    "Ahmed", "Fatima", "Mikael", "Ingrid", "Tomas", "Hanna", "Jonas", "Amira", "Viktor", "Sara",
    "Daniel", "Emma", "Ali", "Linnea", "Patrik", "Ida", "Yusuf", "Helena", "Per", "Mei", "Rasmus",
    "Astrid", "Omar", "Kristina", "Nils", "Zainab", "Gustav", "Lena", "Felix",
]
LAST = [
    "Lindqvist", "Berg", "Holm", "Nyström", "Ekdahl", "Sandberg", "Almqvist", "Forsberg", "Hassan",
    "Karlsson", "Wikström", "Lund", "Novak", "Strand", "Engström", "Bergman", "Dahl", "Sjöberg",
    "Haddad", "Larsen", "Öberg", "Nguyen", "Falk", "Ström", "Hedlund", "Moreau", "Kowalski",
    "Petersen", "Andersson", "Lindgren",
]
COMPANY_STEMS = [
    "Nordvik", "Granlund", "Silverdal", "Ekholm", "Björkvall", "Stenfors", "Ljungby", "Solberg",
    "Västermark", "Fjällgren", "Ålund", "Kvarnby", "Hagström", "Rosendal", "Tallbacka",
]
COMPANY_KINDS = [
    "Bygg", "IT Consulting", "Office Supplies", "Facility Services", "Logistics", "Print & Media",
    "Cleaning Services", "Security Systems", "Catering", "Translation Services",
]
COMPANY_SUFFIX = ["AB", "AB", "Ltd", "AS", "Oy", "GmbH"]
AGENCIES = [
    "Municipality of Västerholm",
    "Regional Social Insurance Office (Demo)",
    "City of Norrby Building Committee",
    "Department of Public Services, Ekeby",
    "Lakeside County Administrative Board",
]
STREETS = ["Storgatan", "Kungsvägen", "Parkgatan", "Hamnvägen", "Skolgatan", "Ringvägen", "Torget"]
CITIES = ["Västerholm", "Norrby", "Ekeby", "Lakeside", "Söderviken", "Granbo"]
SERVICES = [
    "Housing allowance", "Parental benefit", "Building permit", "Childcare place",
    "Disability support", "Sickness benefit", "Business license", "Parking permit for disabled persons",
    "Home care assistance", "Student financial aid",
]
SUBJECTS = [
    "Change of address", "Request for additional information", "Confirmation of receipt",
    "Notice of meeting", "Response to your enquiry", "Update on your case",
    "Information about new opening hours", "Complaint regarding service",
]
CLINICS = ["Ekeby Health Centre", "Norrby Medical Clinic", "Lakeside Occupational Health",
           "Granbo Family Practice"]
CURRENCIES = ["SEK", "SEK", "SEK", "EUR", "EUR", "USD", "NOK"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]

LATEST_DATE = date(2026, 11, 30)
EARLIEST_DATE = date(2023, 1, 1)


@dataclass
class SyntheticDocument:
    doc_id: str
    label: str
    template: str
    pages: list[str]
    fields: dict[str, str]  # ground truth, normalized
    noisy: bool = False
    holdout_template: bool = False
    tags: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(self.pages)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# value helpers
# ---------------------------------------------------------------------------


class Values:
    copy = 0  # which copy of a form this is (ml/datasets/forms.py)

    def __init__(self, rng: random.Random) -> None:
        self.r = rng

    def person(self) -> str:
        return f"{self.r.choice(FIRST)} {self.r.choice(LAST)}"

    def company(self) -> str:
        return f"{self.r.choice(COMPANY_STEMS)} {self.r.choice(COMPANY_KINDS)} {self.r.choice(COMPANY_SUFFIX)}"

    def agency(self) -> str:
        return self.r.choice(AGENCIES)

    def address(self) -> str:
        return f"{self.r.choice(STREETS)} {self.r.randint(1, 120)}, {self.r.randint(100, 999)} {self.r.randint(10, 99)} {self.r.choice(CITIES)}"

    def day(self, start: date = EARLIEST_DATE, end: date = LATEST_DATE) -> date:
        return start + timedelta(days=self.r.randint(0, max(0, (end - start).days)))

    def fmt_date(self, d: date, style: str | None = None) -> str:
        style = style or self.r.choice(["iso", "iso", "long", "us_long", "dots", "slash"])
        if style == "iso":
            return d.isoformat()
        if style == "long":
            return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
        if style == "us_long":
            return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"
        if style == "dots":
            return f"{d.day:02d}.{d.month:02d}.{d.year}"
        return f"{d.day:02d}/{d.month:02d}/{d.year}"  # European day/month order

    def amount(self, lo: int = 200, hi: int = 250_000) -> Decimal:
        cents = self.r.choice([0, 0, 0, 50, self.r.randint(1, 99)])
        return Decimal(self.r.randint(lo, hi)) + Decimal(cents) / 100

    def fmt_amount(self, value: Decimal, currency: str) -> str:
        style = self.r.choice(["en", "en", "se", "plain"])
        whole, frac = f"{value:.2f}".split(".")
        if style == "en":
            body = f"{int(whole):,}.{frac}"
        elif style == "se":
            body = f"{int(whole):,}".replace(",", " ") + f",{frac}"
        else:
            body = f"{whole}.{frac}"
        return self.r.choice([f"{body} {currency}", f"{currency} {body}"])

    def ref(self, prefix: str, digits: int = 6) -> str:
        year = self.r.randint(2023, 2026)
        number = "".join(self.r.choices(string.digits, k=digits))
        return self.r.choice([f"{prefix}-{year}-{number}", f"{prefix}{number}", f"{prefix}/{year}/{number}"])

    def iban(self, valid: bool = True) -> str:
        bban = "".join(self.r.choices(string.digits, k=20))
        country = "SE"
        rearranged = bban + "".join(str(int(c, 36)) for c in country) + "00"
        check = 98 - int(rearranged) % 97
        if not valid:
            check = (check + self.r.randint(1, 50)) % 97 or 2
        return f"{country}{check:02d}{bban}"

    @staticmethod
    def spaced_iban(iban: str) -> str:
        return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


# ---------------------------------------------------------------------------
# templates: each returns (pages, fields, tags)
# ---------------------------------------------------------------------------


def invoice_a(v: Values):
    vendor, buyer = v.company(), v.agency()
    inv_date = v.day()
    due = inv_date + timedelta(days=v.r.choice([10, 14, 30, 30, 45]))
    cur = v.r.choice(CURRENCIES)
    lines, total = [], Decimal(0)
    for _ in range(v.r.randint(1, 5)):
        qty = v.r.randint(1, 20)
        price = v.amount(50, 9000)
        total += qty * price
        item = v.r.choice(["Consulting hours", "Printer toner", "Office chairs", "Cleaning service",
                           "Software license", "Translation of documents", "Catering for meeting",
                           "Security inspection", "Transport", "Paper supplies"])
        lines.append(f"{item:<28} {qty:>3} x {price:>10.2f} = {qty * price:>12.2f}")
    vat = (total * Decimal("0.25")).quantize(Decimal("0.01"))
    grand = total + vat
    inv_no = v.ref("INV")
    iban_valid = v.r.random() > 0.04
    iban = v.iban(iban_valid)
    text = "\n".join(
        [
            vendor,
            v.address(),
            f"VAT reg. no: SE{v.r.randint(10**11, 10**12 - 1)}",
            "",
            "INVOICE",
            "",
            f"Invoice number: {inv_no}",
            f"Invoice date: {v.fmt_date(inv_date)}",
            f"Due date: {v.fmt_date(due)}",
            f"Customer: {buyer}",
            f"Customer reference: {v.person()}",
            "",
            "Description                  Qty   Unit price        Amount",
            *lines,
            "",
            f"Subtotal: {total:.2f}",
            f"VAT 25%: {vat:.2f}",
            f"Total amount due: {v.fmt_amount(grand, cur)}",
            "",
            f"Please pay to IBAN: {v.spaced_iban(iban)}",
            f"Payment terms: {(due - inv_date).days} days net. Late payment interest applies.",
        ]
    )
    fields = {
        "invoice_number": inv_no, "invoice_date": inv_date.isoformat(), "due_date": due.isoformat(),
        "vendor_name": vendor, "total_amount": f"{grand:.2f}", "currency": cur, "iban": iban,
    }
    return [text], fields, [] if iban_valid else ["invalid_iban"]


def invoice_b(v: Values):
    vendor, buyer = v.company(), v.agency()
    inv_date = v.day()
    due = inv_date + timedelta(days=30)
    cur = v.r.choice(CURRENCIES)
    grand = v.amount(500, 90_000)
    inv_no = v.ref("F", 7)
    text = "\n".join(
        [
            f"Supplier: {vendor}",
            f"Bill to: {buyer}, {v.address()}",
            "",
            f"Invoice No. {inv_no}",
            f"Date: {v.fmt_date(inv_date)}",
            f"Payment due: {v.fmt_date(due)}",
            "",
            f"Services rendered during {MONTHS[(inv_date.month - 2) % 12]} according to framework agreement.",
            f"Amount to pay: {v.fmt_amount(grand, cur)}",
            "",
            "Thank you for your business. Questions about this invoice can be sent to our accounts team.",
        ]
    )
    fields = {
        "invoice_number": inv_no, "invoice_date": inv_date.isoformat(), "due_date": due.isoformat(),
        "vendor_name": vendor, "total_amount": f"{grand:.2f}", "currency": cur,
    }
    return [text], fields, []


def invoice_c_holdout(v: Values):
    """Held-out layout: receipt-like, labels in a different order and wording."""
    vendor = v.company()
    inv_date = v.day()
    cur = v.r.choice(CURRENCIES)
    grand = v.amount(100, 20_000)
    inv_no = v.ref("RC", 5)
    iban = v.iban()
    text = "\n".join(
        [
            f"{vendor} - billing statement",
            f"Statement for: {v.agency()}",
            f"Issued {v.fmt_date(inv_date)} / Invoice # {inv_no}",
            "",
            f"Balance payable {v.fmt_amount(grand, cur)}",
            f"Bank account (IBAN) {iban}",
            "Payable immediately on receipt.",
        ]
    )
    fields = {
        "invoice_number": inv_no, "invoice_date": inv_date.isoformat(), "vendor_name": vendor,
        "total_amount": f"{grand:.2f}", "currency": cur, "iban": iban,
    }
    return [text], fields, ["holdout"]


def contract_a(v: Values):
    a, b = v.agency(), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([365, 730, 1095]))
    value = v.amount(50_000, 2_000_000)
    cur = v.r.choice(["SEK", "SEK", "EUR"])
    no = v.ref("CTR")
    page1 = "\n".join(
        [
            "SERVICE AGREEMENT",
            "",
            f"Contract number: {no}",
            "",
            f"This agreement is made between {a} (the \"Client\") and {b} (the \"Supplier\").",
            "",
            "1. Scope",
            f"The Supplier shall provide {v.r.choice(COMPANY_KINDS).lower()} to the Client as described in Appendix A.",
            "2. Term",
            f"The agreement is effective from {v.fmt_date(start)} and remains in force until {v.fmt_date(end)}.",
            "3. Compensation",
            f"The total contract value is {v.fmt_amount(value, cur)}, invoiced monthly in arrears.",
        ]
    )
    page2 = "\n".join(
        [
            "4. Confidentiality",
            "Each party shall keep confidential any information received from the other party.",
            "5. Termination",
            "Either party may terminate this agreement with three months' written notice.",
            "6. Governing law",
            "This agreement is governed by the laws of the Kingdom of Sweden.",
            "",
            "Signatures",
            f"For the Client: {v.person()}            For the Supplier: {v.person()}",
        ]
    )
    fields = {
        "contract_number": no, "party_a": a, "party_b": b, "start_date": start.isoformat(),
        "end_date": end.isoformat(), "contract_value": f"{value:.2f}",
    }
    return [page1, page2], fields, []


def contract_b(v: Values):
    a, b = v.agency(), v.company()
    start = v.day()
    no = v.ref("AGR", 5)
    text = "\n".join(
        [
            "LEASE AGREEMENT",
            f"Agreement no.: {no}",
            f"Party A: {a}",
            f"Party B: {b}",
            f"Start date: {v.fmt_date(start)}",
            "End date: until further notice",
            "",
            "The parties agree that Party B leases the premises described below to Party A.",
            f"Premises: {v.address()}. Monthly rent is invoiced quarterly in advance.",
            "Termination requires six months' written notice.",
        ]
    )
    fields = {"contract_number": no, "party_a": a, "party_b": b, "start_date": start.isoformat()}
    return [text], fields, []


def contract_c_holdout(v: Values):
    a, b = v.agency(), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([180, 365]))
    no = v.ref("MOU", 4)
    text = "\n".join(
        [
            "Memorandum of Understanding",
            f"Ref {no}",
            f"Between {a} and {b}",
            f"This memorandum takes effect on {v.fmt_date(start)} and expires on {v.fmt_date(end)}.",
            "The signatories agree to cooperate on the digitalisation of public services.",
            "Obligations, deliverables and governance are set out in the annex.",
        ]
    )
    fields = {"contract_number": no, "party_a": a, "party_b": b, "start_date": start.isoformat(),
              "end_date": end.isoformat()}
    return [text], fields, ["holdout"]


def application_a(v: Values):
    name, service = v.person(), v.r.choice(SERVICES)
    d = v.day()
    no = v.ref("APP")
    text = "\n".join(
        [
            v.agency(),
            "APPLICATION FORM",
            "",
            f"Application number: {no}",
            f"Service requested: {service}",
            f"Applicant name: {name}",
            f"Address: {v.address()}",
            f"Personal identity number: {v.r.randint(19500101, 20051231)}-XXXX",
            f"Date of application: {v.fmt_date(d)}",
            "",
            "I hereby apply for the service stated above and confirm that the information provided is correct.",
            "Attachments: proof of income, copy of identification.",
            "",
            f"Signature: {name}",
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, []


def application_b(v: Values):
    name = v.person()
    service = v.r.choice(["Sickness benefit", "Disability support", "Home care assistance"])
    d = v.day()
    no = v.ref("CASE", 5)
    text = "\n".join(
        [
            f"To: {v.agency()}",
            f"Case number: {no}",
            f"Submitted: {v.fmt_date(d)}",
            "",
            f"Applicant: {name}",
            f"I wish to apply for {service.lower()}. A medical certificate from my physician is attached,",
            "stating my period of incapacity for work. Please contact me if further documents are needed.",
            "",
            "Kind regards,",
            name,
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, ["confuser"]


def application_c_holdout(v: Values):
    name, service = v.person(), v.r.choice(SERVICES)
    d = v.day()
    no = v.ref("REQ", 6)
    text = "\n".join(
        [
            f"Request {no}",
            f"Name of applicant ........ {name}",
            f"Benefit / permit ......... {service}",
            f"Signed on ................ {v.fmt_date(d)}",
            "Declaration: I certify that the statements in this request are true.",
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, ["holdout"]


def medical_a(v: Values):
    patient, doctor = v.person(), v.person()
    issue = v.day()
    start = issue - timedelta(days=v.r.randint(0, 5))
    end = start + timedelta(days=v.r.randint(3, 60))
    text = "\n".join(
        [
            v.r.choice(CLINICS),
            "MEDICAL CERTIFICATE",
            "",
            f"Patient: {patient}",
            f"Date of issue: {v.fmt_date(issue)}",
            "",
            f"I certify that the patient has been examined and is unfit for work from {v.fmt_date(start)} to {v.fmt_date(end)}.",
            "Diagnosis code withheld at the request of the patient.",
            "",
            f"Physician: Dr. {doctor}",
            "Licensed physician, synthetic registry no. 000000",
        ]
    )
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}, []


def medical_b(v: Values):
    patient, doctor = v.person(), v.person()
    issue = v.day()
    start = issue
    end = start + timedelta(days=v.r.randint(7, 120))
    text = "\n".join(
        [
            "Certificate of incapacity for work",
            f"Name: {patient}",
            f"Issued: {v.fmt_date(issue)}",
            f"Period of incapacity: {v.fmt_date(start)} - {v.fmt_date(end)}",
            "Degree of incapacity: " + v.r.choice(["100%", "75%", "50%", "25%"]),
            "The patient should avoid heavy lifting. Follow-up appointment recommended.",
            f"Signed, Dr. {doctor}, {v.r.choice(CLINICS)}",
        ]
    )
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}, []


def medical_c_holdout(v: Values):
    patient, doctor = v.person(), v.person()
    issue = v.day()
    start = issue + timedelta(days=1)
    end = start + timedelta(days=v.r.randint(2, 30))
    text = "\n".join(
        [
            f"Statement from {v.r.choice(CLINICS)}",
            f"This is to certify that {patient} is unable to attend work",
            f"between {v.fmt_date(start)} and {v.fmt_date(end)} for medical reasons.",
            f"Date: {v.fmt_date(issue)}",
            f"Attending physician: {doctor}",
        ]
    )
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}, ["holdout"]


def letter_a(v: Values):
    sender, recipient = v.agency(), v.person()
    d = v.day()
    ref = v.ref("REF", 5)
    subject = v.r.choice(SUBJECTS)
    body = v.r.choice(
        [
            "We have received your letter and will process it within four weeks.",
            "Please note that our office will be closed during the holiday period.",
            "We would like to invite you to a meeting to discuss your case.",
            "Your request has been forwarded to the responsible department.",
        ]
    )
    text = "\n".join(
        [
            sender,
            v.address(),
            "",
            f"Date: {v.fmt_date(d)}",
            f"Our reference: {ref}",
            "",
            f"To: {recipient}",
            f"Subject: {subject}",
            "",
            f"Dear {recipient},",
            body,
            "If you have any questions, please contact us quoting the reference above.",
            "",
            "Yours sincerely,",
            v.person(),
            f"on behalf of {sender}",
        ]
    )
    return [text], {"reference_number": ref, "letter_date": d.isoformat(), "sender": sender,
                    "subject": subject}, []


def letter_b_confuser(v: Values):
    """Letter about an invoice or an application: vocabulary overlaps other classes."""
    sender = v.agency()
    d = v.day()
    ref = v.ref("REF", 5)
    topic = v.r.choice(["invoice", "application", "contract"])
    if topic == "invoice":
        subject = "Reminder: unpaid invoice"
        body = (f"According to our records, invoice {v.ref('INV')} with a total amount due of "
                f"{v.fmt_amount(v.amount(), 'SEK')} has not been paid. Please pay within 10 days.")
    elif topic == "application":
        subject = "Decision on your application"
        body = (f"Your application {v.ref('APP')} for {v.r.choice(SERVICES).lower()} has been "
                "reviewed. The decision and how to appeal are described in the enclosed annex.")
    else:
        subject = "Notice of contract renewal"
        body = (f"The agreement {v.ref('CTR')} between our organisation and your company will be "
                "renewed for another year unless terminated in writing.")
    text = "\n".join(
        [
            f"From: {sender}",
            f"Date: {v.fmt_date(d)}",
            f"Reference: {ref}",
            f"Subject: {subject}",
            "",
            "Dear Sir or Madam,",
            body,
            "",
            "Kind regards,",
            v.person(),
        ]
    )
    return [text], {"reference_number": ref, "letter_date": d.isoformat(), "sender": sender,
                    "subject": subject}, ["confuser", f"about_{topic}"]


def letter_c_holdout(v: Values):
    sender = v.agency()
    d = v.day()
    subject = v.r.choice(SUBJECTS)
    text = "\n".join(
        [
            f"{sender} informs:",
            f"{v.fmt_date(d)}",
            f"Re: {subject}",
            "Thank you for contacting us. We confirm that your message has been registered "
            "and a case officer will reply as soon as possible.",
            f"Best regards, {v.person()}",
        ]
    )
    return [text], {"letter_date": d.isoformat(), "sender": sender, "subject": subject}, ["holdout"]


def contract_d_v2(v: Values):
    """Short framework agreement (training layout added in template set v2)."""
    a, b = v.agency(), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([365, 730]))
    no = v.ref("FA", 5)
    text = "\n".join(
        [
            "Framework agreement",
            f"Agreement reference: {no}",
            f"Parties: {a} and {b}",
            f"Valid from {v.fmt_date(start)} until {v.fmt_date(end)}.",
            "The parties undertake to fulfil the obligations set out in the call-off terms.",
            "Signed by authorised signatories of both parties.",
        ]
    )
    return [text], {"contract_number": no, "party_a": a, "party_b": b,
                    "start_date": start.isoformat(), "end_date": end.isoformat()}, []


def application_d_v2(v: Values):
    """Compact web-form application (training layout added in template set v2)."""
    name, service = v.person(), v.r.choice(SERVICES)
    d = v.day()
    no = v.ref("APP", 5)
    text = "\n".join(
        [
            f"E-service application {no}",
            f"Applicant: {name}",
            f"Service requested: {service}",
            f"Date of application: {v.fmt_date(d)}",
            "The applicant confirms the information is complete and correct.",
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, []


# Template set v3 (added after 1.4.0's results, ADR 0011): two more training layouts per type.
# Diagnosing 1.4.0 on training data showed a model trained without one layout confidently
# misreading it when that layout alone carried a confusion: health-related vocabulary in an
# application, or a letter about another document type. These layouts spread those confusions
# over several layouts of several types. None of them is used in the test split.


def invoice_e_v3(v: Values):
    """E-invoice summary with a payment reference."""
    vendor, buyer = v.company(), v.agency()
    inv_date = v.day()
    due = inv_date + timedelta(days=v.r.choice([14, 20, 30]))
    cur = v.r.choice(CURRENCIES)
    net = v.amount(300, 80_000)
    vat = (net * Decimal("0.25")).quantize(Decimal("0.01"))
    grand = net + vat
    inv_no = v.ref("EI", 6)
    iban = v.iban()
    text = "\n".join(
        [
            "E-INVOICE",
            f"Seller: {vendor}",
            f"Buyer: {buyer}",
            f"Invoice number: {inv_no}",
            f"Invoice date: {v.fmt_date(inv_date)}",
            f"Due date: {v.fmt_date(due)}",
            f"Net amount: {net:.2f}",
            f"VAT 25%: {vat:.2f}",
            f"Total amount due: {v.fmt_amount(grand, cur)}",
            f"IBAN: {v.spaced_iban(iban)}",
            f"Payment reference: {v.r.randint(10**9, 10**10 - 1)}",
        ]
    )
    fields = {
        "invoice_number": inv_no, "invoice_date": inv_date.isoformat(), "due_date": due.isoformat(),
        "vendor_name": vendor, "total_amount": f"{grand:.2f}", "currency": cur, "iban": iban,
    }
    return [text], fields, []


def invoice_f_v3(v: Values):
    """A clinic invoicing an agency for medical examinations: health vocabulary in an invoice."""
    vendor, buyer = v.r.choice(CLINICS), v.agency()
    inv_date = v.day()
    due = inv_date + timedelta(days=30)
    cur = v.r.choice(["SEK", "SEK", "EUR"])
    count = v.r.randint(1, 25)
    price = v.amount(400, 3_000)
    grand = count * price
    inv_no = v.ref("INV")
    text = "\n".join(
        [
            vendor,
            f"Invoice to: {buyer}",
            f"Invoice number: {inv_no}",
            f"Invoice date: {v.fmt_date(inv_date)}",
            f"Due date: {v.fmt_date(due)}",
            "",
            v.r.choice(["Occupational health examinations", "Medical assessments for sick leave cases",
                        "Physician consultations"]) + f": {count} x {price:.2f}",
            "Patient details are not shown on invoices.",
            f"Total amount due: {v.fmt_amount(grand, cur)}",
        ]
    )
    fields = {
        "invoice_number": inv_no, "invoice_date": inv_date.isoformat(), "due_date": due.isoformat(),
        "vendor_name": vendor, "total_amount": f"{grand:.2f}", "currency": cur,
    }
    return [text], fields, ["confuser"]


def contract_e_v3(v: Values):
    """Employment agreement."""
    a, b = v.agency(), v.person()
    start = v.day()
    no = v.ref("EMP", 5)
    text = "\n".join(
        [
            "EMPLOYMENT AGREEMENT",
            f"Agreement no.: {no}",
            f"Employer: {a}",
            f"Employee: {b}",
            f"Start date: {v.fmt_date(start)}",
            f"Position: {v.r.choice(['Case officer', 'Administrator', 'Engineer', 'Accountant'])}",
            "Employment is permanent with a six-month probationary period.",
            "Salary, working hours and holiday entitlement follow the collective agreement.",
            "Signed by the employer and the employee.",
        ]
    )
    fields = {"contract_number": no, "party_a": a, "party_b": b, "start_date": start.isoformat()}
    return [text], fields, []


def contract_f_v3(v: Values):
    """Care services agreement: health vocabulary in a contract."""
    a, b = v.agency(), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([365, 730]))
    no = v.ref("CTR")
    text = "\n".join(
        [
            "AGREEMENT ON CARE SERVICES",
            f"Contract number: {no}",
            f"between {a} (the Purchaser) and {b} (the Provider)",
            f"Term: {v.fmt_date(start)} to {v.fmt_date(end)}",
            "",
            "The Provider shall deliver home care assistance and rehabilitation support to residents",
            "referred by the Purchaser. Medical decisions remain with each resident's physician.",
            "Remuneration is paid per delivered hour against monthly invoices.",
        ]
    )
    fields = {"contract_number": no, "party_a": a, "party_b": b, "start_date": start.isoformat(),
              "end_date": end.isoformat()}
    return [text], fields, ["confuser"]


def application_e_v3(v: Values):
    """Application form for a health-related benefit."""
    name = v.person()
    service = v.r.choice(["Rehabilitation allowance", "Sickness benefit", "Disability support",
                          "Home care assistance"])
    d = v.day()
    start = d - timedelta(days=v.r.randint(5, 40))
    no = v.ref("APP")
    text = "\n".join(
        [
            v.agency(),
            f"APPLICATION FOR {service.upper()}",
            f"Application number: {no}",
            f"Applicant name: {name}",
            f"Date of application: {v.fmt_date(d)}",
            f"Unable to work since: {v.fmt_date(start)}",
            "Medical certificate attached: " + v.r.choice(["Yes", "Yes", "Will be sent later"]),
            "Treating physician or clinic: " + v.r.choice(CLINICS),
            "I apply for the benefit above and consent to the office contacting my physician.",
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, ["confuser"]


def application_f_v3(v: Values):
    """Application written as a letter, for a service that isn't health-related."""
    name = v.person()
    service = v.r.choice(["Building permit", "Childcare place", "Business license",
                          "Housing allowance", "Student financial aid"])
    d = v.day()
    no = v.ref("APP", 5)
    text = "\n".join(
        [
            f"{name}",
            v.address(),
            f"{v.fmt_date(d)}",
            "",
            f"To {v.agency()}",
            f"Application for {service.lower()} (application number {no})",
            "",
            "Dear Sir or Madam,",
            f"I hereby apply for {service.lower()}. The required documents are enclosed.",
            "",
            "Yours faithfully,",
            name,
        ]
    )
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": service}, []


def medical_e_v3(v: Values):
    """Sick note."""
    patient, doctor = v.person(), v.person()
    issue = v.day()
    start = issue
    end = start + timedelta(days=v.r.randint(2, 21))
    text = "\n".join(
        [
            "SICK NOTE",
            f"{v.r.choice(CLINICS)}, {v.fmt_date(issue)}",
            f"Patient: {patient}",
            f"Sick leave from {v.fmt_date(start)} to {v.fmt_date(end)}.",
            "Reason: illness (details confidential).",
            f"Dr. {doctor}",
        ]
    )
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}, []


def medical_f_v3(v: Values):
    """Medical certificate supporting an application: application vocabulary in a certificate."""
    patient, doctor = v.person(), v.person()
    issue = v.day()
    service = v.r.choice(["Parking permit for disabled persons", "Disability support",
                          "Home care assistance"])
    text = "\n".join(
        [
            v.r.choice(CLINICS),
            f"Medical certificate in support of an application for {service.lower()}",
            f"Patient: {patient}",
            f"Date of issue: {v.fmt_date(issue)}",
            "",
            "The patient has a lasting impairment that limits mobility and daily activities.",
            "The applicant's need is confirmed by examination; the decision rests with the agency.",
            f"Physician: Dr. {doctor}",
        ]
    )
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "physician_name": doctor}, ["confuser"]


def letter_e_v3(v: Values):
    """Clinic letter about an appointment: health vocabulary in correspondence."""
    sender, recipient = v.r.choice(CLINICS), v.person()
    d = v.day()
    ref = v.ref("REF", 5)
    subject = "Appointment confirmation"
    text = "\n".join(
        [
            sender,
            f"Date: {v.fmt_date(d)}",
            f"Our reference: {ref}",
            f"Subject: {subject}",
            "",
            f"Dear {recipient},",
            f"Your appointment with Dr. {v.person()} is confirmed for {v.fmt_date(v.day())}.",
            "Please bring any previous medical certificates and arrive ten minutes early.",
            "",
            "Kind regards,",
            "Patient services",
        ]
    )
    return [text], {"reference_number": ref, "letter_date": d.isoformat(), "sender": sender,
                    "subject": subject}, ["confuser"]


def letter_f_v3(v: Values):
    """E-mail reply about an invoice, a contract or an application."""
    sender = v.agency()
    d = v.day()
    topic = v.r.choice(["invoice", "contract", "application"])
    subject = {"invoice": "Re: question about your invoice",
               "contract": "Re: draft agreement for review",
               "application": "Re: missing documents for your application"}[topic]
    body = {"invoice": f"Thank you for your e-mail. Invoice {v.ref('INV')} has been forwarded to "
                       "our accounts payable team, who will reply within five working days.",
            "contract": "Please find our comments on the draft agreement below. We propose to "
                        "shorten the notice period and to add a clause on data protection.",
            "application": "We are still missing a copy of your identification. Your application "
                           "will be processed once it has been received."}[topic]
    text = "\n".join(
        [
            f"From: {v.person()} <case.officer@example.org>",
            f"Sent: {v.fmt_date(d)}",
            f"Subject: {subject}",
            "",
            "Hello,",
            body,
            "",
            "Best wishes,",
            sender,
        ]
    )
    return [text], {"letter_date": d.isoformat(), "sender": sender, "subject": subject}, [
        "confuser", f"about_{topic}"]


TEMPLATES: dict[str, list[tuple[str, object, bool]]] = {
    "invoice": [("invoice_a", invoice_a, False), ("invoice_b", invoice_b, False),
                ("invoice_c", invoice_c_holdout, True), ("invoice_e", invoice_e_v3, False),
                ("invoice_f", invoice_f_v3, False)],
    "contract": [("contract_a", contract_a, False), ("contract_b", contract_b, False),
                 ("contract_c", contract_c_holdout, True), ("contract_d", contract_d_v2, False),
                 ("contract_e", contract_e_v3, False), ("contract_f", contract_f_v3, False)],
    "application": [("application_a", application_a, False), ("application_b", application_b, False),
                    ("application_c", application_c_holdout, True),
                    ("application_d", application_d_v2, False),
                    ("application_e", application_e_v3, False),
                    ("application_f", application_f_v3, False)],
    "medical_certificate": [("medical_a", medical_a, False), ("medical_b", medical_b, False),
                            ("medical_c", medical_c_holdout, True), ("medical_e", medical_e_v3, False),
                            ("medical_f", medical_f_v3, False)],
    "correspondence": [("letter_a", letter_a, False), ("letter_b", letter_b_confuser, False),
                       ("letter_c", letter_c_holdout, True), ("letter_e", letter_e_v3, False),
                       ("letter_f", letter_f_v3, False)],
}
# The template set each layout was added in; the others are in every set. New layouts are
# appended to TEMPLATES, so an earlier set draws exactly the documents it always did.
ADDED_IN = {"contract_d": "v2", "application_d": "v2",
            **dict.fromkeys(("invoice_e", "invoice_f", "contract_e", "contract_f", "application_e",
                             "application_f", "medical_e", "medical_f", "letter_e", "letter_f"),
                            "v3")}


def in_template_set(name: str, template_set: str) -> bool:
    sets = list(TEMPLATE_SETS)
    return sets.index(ADDED_IN.get(name, "v1")) <= sets.index(template_set)


# ---------------------------------------------------------------------------
# noise
# ---------------------------------------------------------------------------

OCR_CONFUSIONS = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "e": "c",
                  "m": "rn", "i": "í", ",": ".", ".": ","}


def ocr_noise(text: str, rng: random.Random, rate: float) -> str:
    out = []
    for ch in text:
        roll = rng.random()
        if roll < rate and ch in OCR_CONFUSIONS:
            out.append(OCR_CONFUSIONS[ch])
        elif roll < rate * 0.3 and ch == " ":
            continue  # merged words
        else:
            out.append(ch)
    lines = "".join(out).split("\n")
    if len(lines) > 6 and rng.random() < 0.3:
        del lines[rng.randrange(len(lines))]  # dropped line
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# corpus
# ---------------------------------------------------------------------------


def generate_document(rng: random.Random, label: str, *, allow_holdout: bool, idx: int,
                      noise_share: float = 0.25, template_set: str = "v2") -> SyntheticDocument:
    if template_set not in TEMPLATE_SETS:
        raise ValueError(f"unknown template set {template_set}")
    options = [t for t in TEMPLATES[label] if allow_holdout or not t[2]]
    # Held-out evaluation documents use only the v1 layouts, so the test split is identical
    # across template sets.
    options = [t for t in options if in_template_set(t[0], "v1" if allow_holdout else template_set)]
    if allow_holdout:
        # In the test split roughly a third of documents use the held-out layout.
        holdouts = [t for t in options if t[2]]
        name, fn, holdout = rng.choice(holdouts) if rng.random() < 0.33 else rng.choice(
            [t for t in options if not t[2]])
    else:
        name, fn, holdout = rng.choice(options)
    pages, fields, tags = fn(Values(rng))
    noisy = rng.random() < noise_share
    if noisy:
        rate = rng.uniform(0.01, 0.05)
        pages = [ocr_noise(p, rng, rate) for p in pages]
        tags = [*tags, "ocr_noise"]
    return SyntheticDocument(
        doc_id=f"{label[:3]}-{idx:05d}", label=label, template=name, pages=pages, fields=fields,
        noisy=noisy, holdout_template=holdout, tags=tags,
    )


def generate_corpus(n: int, seed: int, *, allow_holdout: bool, id_offset: int = 0,
                    noise_share: float = 0.25, template_set: str = "v2") -> list[SyntheticDocument]:
    rng = random.Random(seed)
    labels = list(CLASS_WEIGHTS)
    weights = [CLASS_WEIGHTS[label] for label in labels]
    return [
        generate_document(rng, rng.choices(labels, weights)[0], allow_holdout=allow_holdout,
                          idx=id_offset + i, noise_share=noise_share, template_set=template_set)
        for i in range(n)
    ]
