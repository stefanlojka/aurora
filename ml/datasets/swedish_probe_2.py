"""The second Swedish probe: 250 synthetic Swedish documents of all five types.

Phase 3 of the letters plan (docs/evaluation/external-letters.md). Model 1.6.0 failed the first
probe (`ml/datasets/swedish_probe.py`), so whoever writes Swedish training documents afterwards
knows its layouts, and passing it shows less than it did. This one was written and pinned on
2026-12-22, before any Swedish training document, and isn't measured on any model until 1.7.0's
one final run.

Two layouts per type, 25 documents each: one from a company or a person, one from a public
body. The kinds of document are in neither the first probe nor the training documents
(`ml/datasets/swedish_synthetic.py`). Unlike the first probe it has letters, because of the
opposite shortcut: a model that sees Swedish companies only in invoices and contracts can learn
that a company's Swedish text isn't a letter.

The same rules as for the first probe: never trained on, in no split, frozen by `PROBE_SHA256`,
no OCR noise, everything fictional, nothing tuned on it. Its gate is `swedish_probe_2_gates` in
`ml/training/quality_gates.json`: no document auto-accepted as a wrong type.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from ml.datasets.swedish_probe import MUNICIPALITIES, SvValues, fingerprint
from ml.datasets.synthetic import CITIES, SyntheticDocument

SEED = 20261222
PER_LAYOUT = 25
GATE = "swedish_probe_2_auto_accepted_wrong"
# The training sources whose models must pass the probe's gate (the gates file repeats them).
APPLIES_TO = ("letters", "swedish-synthetic")
PROBE_SHA256 = "223deac4490933947459d1387238ef5d4a352f8831f78e08a5b471590cf7013c"

REGIONS = ["Region Västerholm", "Region Granbo", "Region Söderviken"]
MONTH_FEES = ["avgift för larmtjänst", "avgift för bredband", "serviceavtal för kaffemaskin",
              "medlemskort på träningsanläggning"]
STATIONS = ["Norra infarten", "Hamnbron", "Västra tullen", "Kanalgatan"]
COURSES = ["sjuksköterskeprogrammet", "socionomprogrammet", "lärarprogrammet",
           "undersköterskeutbildningen"]
SCHOOLS = ["Högskolan i Granbo", "Västerholms yrkeshögskola", "Södervikens folkhögskola"]


def invoice_reminder(v: SvValues):
    company, fee = v.company(), 60
    first_due = v.day(end=date(2026, 9, 30))
    owed = v.amount(150, 6000)
    return ["\n".join([
        company, "Kundreskontra", "",
        "BETALNINGSPÅMINNELSE", "",
        f"Kundnummer {v.r.randint(10000, 99999)}      Påminnelsedatum "
        f"{v.fmt_date(first_due + timedelta(days=12))}",
        f"Avser faktura {v.r.randint(100000, 999999)}, {v.r.choice(MONTH_FEES)}", "",
        f"Ursprungligt förfallodatum     {v.fmt_date(first_due)}",
        f"Obetalt belopp                 {v.kronor(owed)}",
        f"Påminnelseavgift               {fee},00 kr",
        f"Totalt att betala nu           {v.kronor(owed + fee)}",
        f"Ny förfallodag                 {v.fmt_date(first_due + timedelta(days=22))}", "",
        f"Plusgiro {v.r.randint(10, 99)} {v.r.randint(10, 99)} {v.r.randint(10, 99)}-{v.r.randint(1, 9)}",
        "Har du redan betalat kan du bortse från påminnelsen. Uteblir betalningen lämnas kravet",
        "vidare till inkasso.",
    ])]


def invoice_congestion_tax(v: SvValues):
    month_end = v.day(end=date(2026, 8, 31))
    passages = [(v.r.choice(STATIONS), v.r.choice([11, 15, 22, 35])) for _ in range(v.r.randint(2, 6))]
    total = sum(p for _, p in passages)
    letters = "".join(v.r.choices("ABCDEFGHJKLMNPRSTUWXYZ", k=3))
    plate = f"{letters} {v.r.randint(10, 99)}{v.r.choice('AEKX')}"
    return ["\n".join([
        "Trafikskattekontoret (demo)", "Skatteavdelningen", "",
        "AVI OM TRÄNGSELSKATT", "",
        f"Registreringsnummer: {plate}",
        f"Skattskyldig: {v.person()}", v.address(), "",
        "Passager under perioden",
        *[f"  {v.fmt_date(month_end - timedelta(days=i), 'iso')}  {place:<18} {price} kr"
          for i, (place, price) in enumerate(passages)], "",
        f"Beslutad skatt: {total} kr",
        f"Skatten ska vara bokförd senast den {v.fmt_date(month_end + timedelta(days=30), 'long')}.",
        f"Referensnummer vid betalning: {v.r.randint(10**11, 10**12 - 1)}",
        "Betalas skatten för sent tillkommer en tilläggsavgift på 500 kronor. Begäran om",
        "omprövning görs skriftligen hos myndigheten.",
    ])]


def contract_private_loan(v: SvValues):
    lender, borrower, d = v.person(), v.person(), v.day()
    interest = v.r.choice(["ingen ränta", "två procents årlig ränta", "fyra procents årlig ränta"])
    return ["\n".join([
        "SKULDEBREV", "",
        f"Långivare: {lender}, {v.personnummer()}",
        f"Låntagare: {borrower}, {v.personnummer()}", "",
        f"Låntagaren erkänner sig härmed vara skyldig långivaren {v.kronor(v.amount(5_000, 400_000))}.",
        f"Lånet löper med {interest}.",
        "Återbetalning sker med lika stora belopp varje månad med början "
        f"{v.fmt_date(d + timedelta(days=30))}",
        f"och lånet ska vara slutbetalt {v.fmt_date(d + timedelta(days=v.r.choice([365, 730, 1825])))}.", "",
        "Försummar låntagaren en betalning förfaller hela den återstående skulden omedelbart.",
        "Skuldebrevet är upprättat i två exemplar.", "",
        f"{v.r.choice(CITIES)} {v.fmt_date(d)}", "",
        f"{lender}                    {borrower}",
        "Långivarens namnteckning    Låntagarens namnteckning",
        f"Bevittnas av: {v.person()} och {v.person()}",
    ])]


def contract_study_placement(v: SvValues):
    region, school, start = v.r.choice(REGIONS), v.r.choice(SCHOOLS), v.day()
    return ["\n".join([
        f"{region}                                   Diarienummer {v.dnr('RS')}", "",
        "AVTAL OM VERKSAMHETSFÖRLAGD UTBILDNING", "",
        f"mellan {region}, nedan Regionen, och {school}, nedan Lärosätet", "",
        "§ 1 Omfattning",
        f"Regionen tar emot högst {v.r.randint(10, 120)} studenter per termin från {v.r.choice(COURSES)}.",
        "§ 2 Handledning",
        "Regionen utser en handledare för varje student. Lärosätet ansvarar för examinationen.",
        "§ 3 Kostnader",
        f"Lärosätet betalar {v.kronor(v.amount(400, 2500))} per student och vecka.",
        "§ 4 Giltighet",
        f"Avtalet träder i kraft {v.fmt_date(start)} och upphör {v.fmt_date(start + timedelta(days=1095))}",
        "utan föregående uppsägning.",
        "§ 5 Tystnadsplikt",
        "Studenten omfattas av samma regler om tystnadsplikt som Regionens anställda.", "",
        f"{v.person()}                          {v.person()}",
        "Hälso- och sjukvårdsdirektör          Prefekt",
    ])]


def application_housing_cooperative(v: SvValues):
    name, d = v.person(), v.day()
    estate = v.r.choice(["Brf Lärkan", "Brf Kvarnhjulet", "Brf Utsikten", "Brf Solgläntan"])
    return ["\n".join([
        estate, "",
        "Ansökan om medlemskap", "",
        f"Lägenhet nr: {v.r.randint(1, 140)}     Våning: {v.r.randint(1, 8)}     "
        f"Tillträde: {v.fmt_date(d + timedelta(days=60))}",
        f"Förvärvarens namn: {name}",
        f"Person-/samordningsnummer: {v.personnummer()}",
        f"Nuvarande bostad: {v.address()}",
        f"Telefon: 070-174 06 {v.r.randint(10, 99)}",  # numbers reserved for fiction
        f"Andel som förvärvas: {v.r.choice(['100 %', '50 %'])}",
        f"Årsinkomst före skatt: {v.kronor(v.amount(240_000, 900_000))}", "",
        "Undertecknad söker medlemskap i föreningen och samtycker till att kreditupplysning tas.",
        "Bilagor: överlåtelseavtal, arbetsgivarintyg",
        f"{v.r.choice(CITIES)} {v.fmt_date(d)}      {name}",
    ])]


def application_concealed_address(v: SvValues):
    name, d = v.person(), v.day()
    return ["\n".join([
        "Folkbokföringskontoret (demo)            Blankett 7843", "",
        "ANSÖKAN", "Sekretessmarkering i folkbokföringen", "",
        "1. Uppgifter om dig som ansöker",
        f"   Namn: {name}      Födelsetid: {v.fmt_date(v.birth(), 'iso')}",
        f"   Ansökan omfattar även barn: {v.r.choice(['Ja', 'Nej'])}",
        "2. Varför behöver du skyddade uppgifter?",
        "   " + v.r.choice(["Jag är utsatt för hot i samband med mitt arbete.",
                           "Jag har brutit upp från en relation där hot förekommit.",
                           "Jag har vittnat i en rättegång och känner mig förföljd."]),
        "3. Handlingar som styrker behovet",
        "   " + v.r.choice(["Polisanmälan", "Dom", "Utredning från socialtjänsten",
                           "Intyg från arbetsgivare"]),
        "4. Hur vill du bli kontaktad?",
        "   " + v.r.choice(["Via förmedlingsuppdrag", "Via ombud", "Per telefon"]),
        "5. Underskrift av sökanden",
        f"   {v.fmt_date(d)}   {name}", "",
        "Myndighetens anteckningar: ankom ________  handläggare ________",
    ])]


def medical_driving_licence(v: SvValues):
    patient, d = v.person(), v.day()
    return ["\n".join([
        f"{v.r.choice(['Kungsvägens', 'Hamnens', 'Torgets'])} Specialistmottagning AB", "",
        "Läkarintyg avseende körkort", "Högre behörighet " + v.r.choice(["C", "CE", "D", "taxi"]), "",
        f"Den undersökte: {patient}   {v.personnummer()}",
        f"Identitet styrkt genom: {v.r.choice(['körkort', 'pass', 'id-kort'])}", "",
        f"Synskärpa höger {v.r.choice(['0,8', '1,0'])}  vänster {v.r.choice(['0,8', '1,0'])}  "
        f"med korrektion: {v.r.choice(['ja', 'nej'])}",
        "Hjärt- och kärlsjukdom: nej     Diabetes: nej     Epilepsi: nej",
        f"Blodtryck: {v.r.randint(110, 145)}/{v.r.randint(65, 90)}", "",
        "Bedömning: inget medicinskt hinder för innehav av sökt behörighet har framkommit.",
        f"Undersökningsdatum {v.fmt_date(d)}",
        f"Undersökande läkare {v.person()}, specialist i allmänmedicin",
    ])]


def medical_transport_service(v: SvValues):
    patient, d = v.person(), v.day()
    impairment, cause = v.r.choice([
        ("nedsatt gångförmåga", "höftledsartros"), ("nedsatt gångförmåga", "följder av stroke"),
        ("balanssvårigheter", "Parkinsons sjukdom"), ("grav synnedsättning", "makuladegeneration")])
    return ["\n".join([
        f"{v.r.choice(REGIONS)}", f"{v.r.choice(CITIES)}s länssjukhus, geriatriska mottagningen", "",
        "UTLÅTANDE AV LÄKARE", "Underlag för prövning av färdtjänst", "",
        f"Avser: {patient}, {v.personnummer()}",
        "Funktionsnedsättning: " + impairment,
        "Orsak: " + cause,
        f"Patienten klarar att gå cirka {v.r.choice([20, 50, 100])} meter med "
        f"{v.r.choice(['rollator', 'käpp', 'stöd av annan'])}.",
        "Väsentliga svårigheter att resa med allmänna kommunikationer föreligger.",
        f"Besvären beräknas kvarstå {v.r.choice(['tills vidare', 'minst sex månader', 'minst ett år'])}.", "",
        f"Ort och tid: {v.r.choice(CITIES)}, {v.fmt_date(d)}",
        f"{v.person()}", "Biträdande överläkare",
    ])]


def letter_changed_terms(v: SvValues):
    company, d = v.company(), v.day()
    name = v.person()
    return ["\n".join([
        company, v.address(), "",
        f"{v.r.choice(CITIES)}, {v.fmt_date(d, 'long')}", "",
        name, v.address(), "",
        "Vi ändrar våra villkor", "",
        f"Hej {name.split()[0]}!", "",
        f"Från och med {v.fmt_date(d + timedelta(days=60), 'long')} gäller nya allmänna villkor "
        "för dig som är kund",
        "hos oss. Förändringen innebär att " + v.r.choice([
            "du får längre tid på dig att lämna tillbaka en vara.",
            "våra öppettider på telefon förlängs till klockan 19.",
            "vi inte längre skickar ut papperskopior om du inte ber om det."]),
        "Du behöver inte göra något. Vill du inte vara kvar hos oss kan du höra av dig före det datumet.", "",
        "Tack för att du är kund!", "",
        v.person(), v.r.choice(["Kundansvarig", "Marknadschef", "Kundtjänst"]),
    ])]


def letter_reply_to_citizen(v: SvValues):
    body, d = v.r.choice(MUNICIPALITIES), v.day()
    name = v.person()
    subject = v.r.choice(["Trafiksituationen vid skolan", "Belysningen på gångvägen",
                          "Klotter vid busstorget", "Snöröjningen på din gata"])
    return ["\n".join([
        body, "Gatu- och parkavdelningen", "",
        f"{v.fmt_date(d)}                         Vår beteckning {v.dnr('GPA')}", "",
        f"{name}", v.address(), "",
        subject, "",
        "Tack för ditt brev. Vi har varit på platsen och tittat på det du beskriver, och vi håller med om",
        "att det behöver bli bättre. " + v.r.choice([
            "Arbetet är planerat till våren.",
            "Vi har beställt åtgärden av vår entreprenör.",
            "Frågan tas upp när nästa års budget fördelas."]),
        f"Ring gärna {v.person()} på växelnumret om du undrar över något mer.", "",
        "Med vänliga hälsningar",
        v.person(), "Gatuingenjör",
    ])]


LAYOUTS = {
    "invoice": [("probe2_invoice_reminder", invoice_reminder),
                ("probe2_invoice_congestion_tax", invoice_congestion_tax)],
    "contract": [("probe2_contract_private_loan", contract_private_loan),
                 ("probe2_contract_study_placement", contract_study_placement)],
    "application": [("probe2_application_housing_cooperative", application_housing_cooperative),
                    ("probe2_application_concealed_address", application_concealed_address)],
    "medical_certificate": [("probe2_medical_driving_licence", medical_driving_licence),
                            ("probe2_medical_transport_service", medical_transport_service)],
    "correspondence": [("probe2_letter_changed_terms", letter_changed_terms),
                       ("probe2_letter_reply_to_citizen", letter_reply_to_citizen)],
}


def generate() -> list[SyntheticDocument]:
    """The 250 probe documents, always the same. Types only: no field values are scored."""
    rng = random.Random(SEED)
    docs = []
    for label, layouts in LAYOUTS.items():
        for name, fn in layouts:
            for _ in range(PER_LAYOUT):
                docs.append(SyntheticDocument(
                    doc_id=f"probe2-{label[:3]}-{len(docs):03d}", label=label, template=name,
                    pages=fn(SvValues(rng)), fields={}, holdout_template=True,
                    tags=["swedish_probe_2"]))
    return docs


def load() -> list[SyntheticDocument]:
    """The probe, checked against its pin: a changed probe can't be measured."""
    docs = generate()
    if fingerprint(docs) != PROBE_SHA256:
        raise ValueError("the second Swedish probe differs from its pinned version")
    return docs
