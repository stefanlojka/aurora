"""A Swedish shortcut probe: 200 synthetic Swedish documents that are not letters.

Phase 2 of the letters plan (docs/evaluation/external-letters.md, step 2) trains a model on
Swedish authorities' letters. All other training text is English, so the easiest thing for
that model to learn is *Swedish means correspondence*, and then it would auto-accept a Swedish
invoice or contract as a letter. No external test source can show this: they are all English.

The probe stands in for real Swedish documents of the other four types: an invoice, a
contract, an application and a medical certificate, in two layouts each, 25 documents per
layout. One layout of each type is a company's document. The other comes from or goes to a
public body and uses its words (*Dnr*, *beslut*, *nämnd*, *myndigheten*), because those are
what a model trained on authorities' letters is most likely to take for a letter.

Rules (fixed 2026-12-20, before any model is trained on the letters):

* Never trained on, and not part of any split: `ml/datasets/combined.py` doesn't read it.
* Its gate (`swedish_probe_gates` in `ml/training/quality_gates.json`): a model trained on
  the letters auto-accepts none of these documents as a wrong type. They need not be
  recognised; English training can't teach a Swedish invoice.
* Frozen: `PROBE_SHA256` pins every document, and a test checks it. The documents aren't
  changed after a model has been measured on them.
* No OCR noise: the letters are mostly born-digital, and noise would mix a second question
  into this one.

Everything is fictional: names, places, bodies, numbers. Personal identity numbers are shown
with the last four digits masked, as in the synthetic generator.

Limit: the same author writes the probe, the rules and the generator. It can show a language
shortcut; it can't show that none exists for real Swedish documents.
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import date, timedelta
from decimal import Decimal

from ml.datasets.synthetic import COMPANY_STEMS, LATEST_DATE, SyntheticDocument, Values

SEED = 20261220
PER_LAYOUT = 25
GATE = "swedish_probe_auto_accepted_wrong"
# The training sources whose models must pass the probe's gate (the gates file repeats them).
APPLIES_TO = ("letters", "swedish-synthetic")
PROBE_SHA256 = "87bbd7b49924c1e6bfd4f5ad40c0ac709eb64d129c38d06ecc2cde3f3bd8eb16"

MONTHS_SV = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti",
             "september", "oktober", "november", "december"]
KINDS_SV = ["Bygg", "IT-konsult", "Kontorsvaror", "Fastighetsservice", "Logistik", "Tryck & Media",
            "Städ", "Säkerhet", "Catering", "Översättningar"]
MUNICIPALITIES = ["Västerholms kommun", "Norrby kommun", "Ekeby kommun", "Södervikens kommun",
                  "Granbo kommun"]
COUNTY_BOARDS = ["Länsstyrelsen i Granbo län", "Länsstyrelsen i Västerholms län"]
SERVICES_SV = ["konsulttjänster inom IT", "städning av kontorslokaler", "översättning av handlingar",
               "transporter", "tryckning av informationsmaterial", "bevakning av fastigheter"]
ITEMS_SV = ["Konsulttimmar", "Städtjänst", "Kontorsmaterial", "Transport", "Översättning",
            "Lokalhyra", "Tonerkassetter", "Kontorsstolar"]
CLINICS_SV = ["Vårdcentralen Ekeby", "Norrby vårdcentral", "Västerholms hälsocentral",
              "Företagshälsan Söderviken"]
HOSPITAL_UNITS = ["Ortopedkliniken, Södervikens sjukhus", "Medicinkliniken, Granbo lasarett",
                  "Kirurgkliniken, Västerholms sjukhus"]
DIAGNOSES = ["Lumbago", "Akut bronkit", "Stressreaktion", "Fraktur på handleden",
             "Knäskada efter fall"]


class SvValues(Values):
    def company(self) -> str:
        return f"{self.r.choice(COMPANY_STEMS)} {self.r.choice(KINDS_SV)} AB"

    def org_no(self) -> str:
        return f"556{self.r.randint(100, 999)}-{self.r.randint(1000, 9999)}"

    def bankgiro(self) -> str:
        return f"{self.r.randint(100, 9999)}-{self.r.randint(1000, 9999)}"

    def birth(self) -> date:
        return self.day(date(1950, 1, 1), date(2004, 12, 31))

    def personnummer(self) -> str:
        return f"{self.birth():%Y%m%d}-XXXX"

    def fmt_date(self, d: date, style: str | None = None) -> str:
        style = style or self.r.choice(["iso", "iso", "long"])
        return d.isoformat() if style == "iso" else f"{d.day} {MONTHS_SV[d.month - 1]} {d.year}"

    def kronor(self, value: Decimal) -> str:
        whole, frac = f"{value:.2f}".split(".")
        body = f"{int(whole):,}".replace(",", " ") + f",{frac}"
        return self.r.choice([f"{body} kr", f"{body} SEK", f"SEK {body}"])

    def dnr(self, prefix: str) -> str:
        return f"{prefix} {self.r.randint(2023, 2026)}-{self.r.randint(1, 2999)}"


# ---------------------------------------------------------------------------
# layouts: each returns (pages, fields)
# ---------------------------------------------------------------------------


def invoice_company(v: SvValues):
    vendor, buyer = v.company(), v.company()
    inv_date = v.day()
    days = v.r.choice([10, 15, 30, 30])
    due = inv_date + timedelta(days=days)
    lines, total = [], Decimal(0)
    for _ in range(v.r.randint(1, 4)):
        qty, price = v.r.randint(1, 20), v.amount(50, 9000)
        total += qty * price
        lines.append(f"{v.r.choice(ITEMS_SV):<22} {qty:>3} st  {price:>10.2f}  {qty * price:>12.2f}")
    vat = (total * Decimal("0.25")).quantize(Decimal("0.01"))
    grand, no = total + vat, str(v.r.randint(10000, 99999))
    text = "\n".join([
        vendor, v.address(), f"Org.nr {v.org_no()}", "",
        "FAKTURA", "",
        f"Fakturanummer: {no}",
        f"Fakturadatum: {v.fmt_date(inv_date)}",
        f"Förfallodatum: {v.fmt_date(due)}",
        f"Betalningsvillkor: {days} dagar netto",
        f"Kund: {buyer}",
        f"Er referens: {v.person()}",
        f"Vår referens: {v.person()}", "",
        "Benämning              Antal      À-pris        Belopp",
        *lines, "",
        f"Summa exkl. moms: {total:.2f}",
        f"Moms 25 %: {vat:.2f}",
        f"Att betala: {v.kronor(grand)}", "",
        f"Bankgiro: {v.bankgiro()}",
        "Vid betalning efter förfallodagen debiteras dröjsmålsränta enligt räntelagen.",
    ])
    return [text], {"invoice_number": no, "invoice_date": inv_date.isoformat(),
                    "due_date": due.isoformat(), "vendor_name": vendor,
                    "total_amount": f"{grand:.2f}", "currency": "SEK"}


def invoice_public_body(v: SvValues):
    body, customer = v.r.choice(MUNICIPALITIES), v.company()
    inv_date = v.day()
    due = inv_date + timedelta(days=30)
    hours, rate = v.r.randint(1, 12), Decimal(v.r.choice([1040, 1180, 1290, 1350]))
    grand, no = hours * rate, str(v.r.randint(7000000, 7999999))
    matter = v.r.choice(["tillsyn enligt miljöbalken", "offentlig kontroll av livsmedel",
                         "prövning av ansökan om tillstånd", "handläggning av anmälan"])
    text = "\n".join([
        body, v.r.choice(["Miljö- och hälsoskyddsnämnden", "Bygg- och miljönämnden"]), "",
        "FAKTURA", "",
        f"Fakturanr: {no}",
        f"Fakturadatum: {v.fmt_date(inv_date)}",
        f"Förfallodag: {v.fmt_date(due)}",
        f"Dnr: {v.dnr('MHN')}", "",
        f"Kund: {customer}", v.address(), "",
        f"Avgift för {matter}, {hours} timmar à {rate} kr",
        f"Att betala: {v.kronor(grand)}",
        f"OCR-nummer: {v.r.randint(10**9, 10**10 - 1)}",
        f"Bankgiro: {v.bankgiro()}", "",
        "Avgiften är beslutad med stöd av kommunfullmäktiges taxa. Beslutet kan överklagas hos",
        "länsstyrelsen. Överklagandet ska ha kommit in inom tre veckor från den dag ni fick del",
        "av beslutet.",
    ])
    return [text], {"invoice_number": no, "invoice_date": inv_date.isoformat(),
                    "due_date": due.isoformat(), "vendor_name": body,
                    "total_amount": f"{grand:.2f}", "currency": "SEK"}


def contract_company(v: SvValues):
    a, b = v.company(), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([364, 729, 1094]))
    value, no = v.amount(50_000, 2_000_000), f"AVT-{v.r.randint(1000, 9999)}"
    page1 = "\n".join([
        "KONSULTAVTAL", "",
        f"Avtalsnummer: {no}", "",
        "1. Parter",
        f"Beställare: {a}, org.nr {v.org_no()}",
        f"Leverantör: {b}, org.nr {v.org_no()}", "",
        "2. Uppdrag",
        f"Leverantören ska utföra {v.r.choice(SERVICES_SV)} åt Beställaren enligt bilaga 1.",
        "3. Avtalstid",
        f"Avtalet gäller från och med {v.fmt_date(start)} till och med {v.fmt_date(end)}.",
        "4. Ersättning",
        f"Ersättning utgår med {v.kronor(value)} exklusive moms. Fakturering sker månadsvis i efterskott.",
    ])
    page2 = "\n".join([
        "5. Sekretess",
        "Parterna förbinder sig att inte röja konfidentiell information som de tar del av.",
        "6. Uppsägning",
        "Vardera parten kan säga upp avtalet med tre (3) månaders skriftlig uppsägningstid.",
        "7. Tvist",
        "Tvist med anledning av avtalet ska avgöras av allmän domstol med tillämpning av svensk rätt.", "",
        "Detta avtal har upprättats i två likalydande exemplar, av vilka parterna tagit var sitt.", "",
        f"{v.r.choice(['Västerholm', 'Norrby', 'Ekeby', 'Granbo'])} den "
        f"{v.fmt_date(start - timedelta(days=7))}",
        f"För Beställaren: {v.person()}            För Leverantören: {v.person()}",
    ])
    return [page1, page2], {"contract_number": no, "party_a": a, "party_b": b,
                            "start_date": start.isoformat(), "end_date": end.isoformat(),
                            "contract_value": f"{value:.2f}"}


def contract_public_body(v: SvValues):
    a, b = v.r.choice(COUNTY_BOARDS), v.company()
    start = v.day()
    end = start + timedelta(days=v.r.choice([729, 1094]))
    value, no = v.amount(200_000, 5_000_000), v.dnr("LST")
    text = "\n".join([
        "RAMAVTAL", "",
        f"Dnr: {no}", "",
        f"Avtal mellan {a} (nedan kallad Myndigheten) och {b}, org.nr {v.org_no()}",
        f"(nedan kallad Leverantören) avseende {v.r.choice(SERVICES_SV)}.", "",
        "Avtalet har tecknats efter upphandling enligt lagen (2016:1145) om offentlig upphandling.",
        f"Avtalsperiod: {v.fmt_date(start)} till {v.fmt_date(end)}, med möjlighet till förlängning",
        "i högst tolv månader.",
        f"Avtalets uppskattade värde: {v.kronor(value)}.", "",
        "Myndigheten har rätt att häva avtalet om Leverantören väsentligen brister i sina åtaganden.",
        "Ändringar och tillägg till avtalet ska göras skriftligen och undertecknas av båda parter.", "",
        "Underskrifter",
        f"För Myndigheten: {v.person()}, avdelningschef",
        f"För Leverantören: {v.person()}, verkställande direktör",
    ])
    return [text], {"contract_number": no, "party_a": a, "party_b": b,
                    "start_date": start.isoformat(), "end_date": end.isoformat(),
                    "contract_value": f"{value:.2f}"}


def application_building_permit(v: SvValues):
    name, d = v.person(), v.day()
    city = v.r.choice(["Norrby", "Ekeby", "Granbo"])
    no = v.dnr("BN")
    measure = v.r.choice(["nybyggnad av garage", "nybyggnad av carport",
                          "tillbyggnad av enbostadshus", "nybyggnad av komplementbyggnad"])
    text = "\n".join([
        f"Till: Byggnadsnämnden, {city} kommun", "",
        "ANSÖKAN OM BYGGLOV", "",
        f"Ärendenummer: {no}",
        f"Sökande: {name}",
        f"Personnummer: {v.personnummer()}",
        f"Adress: {v.address()}",
        f"Fastighetsbeteckning: {city} {v.r.choice(['Eken', 'Linden', 'Rönnen', 'Björken'])} "
        f"{v.r.randint(1, 30)}:{v.r.randint(1, 99)}",
        f"Åtgärd: {measure.capitalize()}",
        "Bifogade handlingar: situationsplan, fasadritningar, planritning", "",
        f"Datum: {v.fmt_date(d)}",
        f"Underskrift: {name}",
    ])
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(), "service_requested": "Bygglov"}


def application_housing_grant(v: SvValues):
    name, d = v.person(), v.day()
    body = v.r.choice(MUNICIPALITIES)
    no = v.dnr("SBN")
    text = "\n".join([
        body, "Samhällsbyggnadsförvaltningen", "",
        "ANSÖKAN OM BOSTADSANPASSNINGSBIDRAG", "",
        f"Diarienummer: {no}", "",
        f"Sökande: {name}",
        f"Personnummer: {v.personnummer()}",
        f"Adress: {v.address()}", "",
        "Jag ansöker om bidrag för: " + v.r.choice([
            "borttagning av trösklar", "installation av ramp vid entrén",
            "anpassning av badrum", "montering av stödhandtag"]),
        f"Beräknad kostnad: {v.kronor(v.amount(5_000, 150_000))}",
        "Intyg från arbetsterapeut bifogas.", "",
        "Jag försäkrar att uppgifterna i ansökan är riktiga och fullständiga.",
        f"Ort och datum: {v.r.choice(['Västerholm', 'Norrby', 'Söderviken'])}, {v.fmt_date(d)}",
        f"Namnteckning: {name}",
    ])
    return [text], {"application_number": no, "applicant_name": name,
                    "application_date": d.isoformat(),
                    "service_requested": "Bostadsanpassningsbidrag"}


def medical_sick_pay(v: SvValues):
    patient, doctor = v.person(), v.person()
    issue = v.day()
    start = issue - timedelta(days=v.r.randint(0, 5))
    end = start + timedelta(days=v.r.randint(6, 60))
    text = "\n".join([
        v.r.choice(CLINICS_SV), "",
        "LÄKARINTYG", "för sjukpenning", "",
        f"Patient: {patient}",
        f"Personnummer: {v.personnummer()}", "",
        f"Diagnos: {v.r.choice(DIAGNOSES)}",
        "Aktivitetsbegränsning: Patienten kan inte utföra sina ordinarie arbetsuppgifter.",
        f"Arbetsförmågan bedöms vara nedsatt med {v.r.choice([100, 75, 50])} %",
        f"från och med {v.fmt_date(start)} till och med {v.fmt_date(end)}.",
        "Prognos: Patienten förväntas kunna återgå i arbete efter sjukskrivningsperioden.", "",
        f"Datum: {v.fmt_date(issue)}",
        f"Läkare: {doctor}, legitimerad läkare",
    ])
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}


def medical_care_statement(v: SvValues):
    patient, doctor = v.person(), v.person()
    start = v.day(end=LATEST_DATE - timedelta(days=90))
    end = start + timedelta(days=v.r.randint(2, 30))
    issue = end + timedelta(days=v.r.randint(0, 10))
    text = "\n".join([
        v.r.choice(HOSPITAL_UNITS), "",
        "INTYG", "",
        f"Härmed intygas att {patient}, född {v.fmt_date(v.birth())}, har vårdats vid kliniken",
        f"under tiden {v.fmt_date(start)} till {v.fmt_date(end)} och under denna period varit",
        "förhindrad att arbeta.", "",
        "Patienten har fortsatt behov av behandling i öppenvård.",
        "Intyget utfärdas på patientens begäran.", "",
        f"{v.r.choice(['Söderviken', 'Granbo', 'Västerholm'])} den {v.fmt_date(issue)}", "",
        doctor, "Överläkare",
    ])
    return [text], {"patient_name": patient, "issue_date": issue.isoformat(),
                    "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat(),
                    "physician_name": doctor}


LAYOUTS = {
    "invoice": [("probe_invoice_company", invoice_company),
                ("probe_invoice_public_body", invoice_public_body)],
    "contract": [("probe_contract_company", contract_company),
                 ("probe_contract_public_body", contract_public_body)],
    "application": [("probe_application_building_permit", application_building_permit),
                    ("probe_application_housing_grant", application_housing_grant)],
    "medical_certificate": [("probe_medical_sick_pay", medical_sick_pay),
                            ("probe_medical_care_statement", medical_care_statement)],
}


def generate() -> list[SyntheticDocument]:
    """The 200 probe documents, always the same."""
    rng = random.Random(SEED)
    docs = []
    for label, layouts in LAYOUTS.items():
        for name, fn in layouts:
            for _ in range(PER_LAYOUT):
                pages, fields = fn(SvValues(rng))
                docs.append(SyntheticDocument(
                    doc_id=f"probe-{label[:3]}-{len(docs):03d}", label=label, template=name,
                    pages=pages, fields=fields, holdout_template=True, tags=["swedish_probe"]))
    return docs


def fingerprint(docs: list[SyntheticDocument]) -> str:
    raw = json.dumps([d.to_dict() for d in docs], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def load() -> list[SyntheticDocument]:
    """The probe, checked against its pin: a changed probe can't be measured."""
    docs = generate()
    if fingerprint(docs) != PROBE_SHA256:
        raise ValueError("the Swedish probe differs from its pinned version")
    return docs
