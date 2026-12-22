"""Synthetic Swedish training documents of all five types (phase 3 of the letters plan,
docs/evaluation/external-letters.md).

Model 1.6.0 was trained on real letters from Swedish authorities, the only Swedish text it saw,
and took every Swedish document for a letter. These documents take that shortcut away: 25
layouts, 5 per type, 40 documents each. At least two layouts per type are a public body's and
use the words of the authorities' letters (*Dnr*, *beslut*, *yttrande*, *handläggare*). Some are
long, because the real letters are: otherwise a long Swedish text could mean a letter.

* A training source of its own (`ml/datasets/combined.py`), added with `--external
  letters,swedish-synthetic`. The synthetic dataset and its test split don't change, so
  synthetic-only models don't either.
* One layout per type, drawn with a fixed seed, is only in validation: the threshold is then
  selected on Swedish layouts the model hasn't seen.
* No test split. What the model does with other Swedish documents is measured on the two probes
  (`swedish_probe.py`, `swedish_probe_2.py`). Both were pinned before this module was written,
  and a test refuses any run of 6 words that a layout here shares with one of them.
* Types only: the documents carry no field values, since the extraction rules are measured
  elsewhere and don't depend on the classifier.

Everything is fictional; personal identity numbers are masked.
"""

from __future__ import annotations

import hashlib
import random
from datetime import timedelta
from decimal import Decimal

from ml.datasets.cuad import ExternalDocument
from ml.datasets.swedish_probe import SvValues
from ml.datasets.synthetic import CITIES, COMPANY_STEMS

NAME = "swedish-synthetic"
SEED = 47
PER_LAYOUT = 40

KINDS = ["Maskin", "Fastigheter", "Energi", "Måleri", "El & Rör", "Möbler", "Redovisning", "Livs",
         "Data", "Plåt"]
TOWNS = ["Björkviken", "Östra Ryd", "Hällefors by", "Sandhamra", "Lövstabruk", "Tallmo"]
AUTHORITIES = ["Verket för samhällsdata (demo)", "Statens tillsynsinspektion (demo)",
               "Myndigheten för lokala frågor (demo)", "Landsbygdsnämnden (demo)",
               "Institutet för tillämpad forskning (demo)"]
WARDS = ["Rehabiliteringsenheten", "Neurologiska kliniken", "Smärtenheten", "Reumatologiska kliniken"]


class Sv(SvValues):
    def firm(self) -> str:
        form = self.r.choice
        return f"{form(COMPANY_STEMS)}s {form(KINDS)} {form(['AB', 'AB', 'HB', 'KB'])}"

    def town(self) -> str:
        return self.r.choice([*TOWNS, *CITIES])

    def council(self) -> str:
        return f"{self.r.choice(TOWNS)} kommun"

    def sum(self, lo: int, hi: int) -> str:
        return self.kronor(self.amount(lo, hi))

    def some(self, sentences: list[str], k: int) -> list[str]:
        """k of the sentences, in their order: the same layout doesn't always say the same."""
        chosen = set(self.r.sample(range(len(sentences)), k))
        return [s for i, s in enumerate(sentences) if i in chosen]


def _lines(*lines: str) -> str:
    return "\n".join(lines)


# --- invoices ------------------------------------------------------------------------------

def invoice_rent(v: Sv) -> list[str]:
    d = v.day()
    rent, extra = v.amount(4500, 14000), v.amount(80, 700)
    return [_lines(
        f"{v.r.choice(COMPANY_STEMS)}bostäder", "HYRESAVI", "",
        f"Hyresgäst    {v.person()}", f"Objekt       {v.r.randint(100, 999)}-{v.r.randint(1000, 9999)}, "
        f"{v.r.randint(1, 5)} rum och kök", f"Period       {v.fmt_date(d, 'long')[2:].strip()}", "",
        f"Hyra bostad            {v.kronor(rent)}",
        f"{v.r.choice(['Bilplats', 'Förråd', 'Bredband', 'Kabel-tv']):<22} {v.kronor(extra)}",
        f"SUMMA ATT BETALA       {v.kronor(rent + extra)}", "",
        f"Oss tillhanda senast   {v.fmt_date(d + timedelta(days=20))}",
        f"Bankgironummer {v.bankgiro()}   Meddelande/OCR {v.r.randint(10**8, 10**9 - 1)}",
        *v.some(["Betala gärna hyran med autogiro eller e-faktura.",
                 "Hyran betalas i förskott, senast sista vardagen före varje månads början.",
                 "Vid sen betalning tar vi ut en avgift och ränta."], 1))]


def invoice_electricity(v: Sv) -> list[str]:
    start = v.day()
    used, price = v.r.randint(120, 2600), Decimal(v.r.randint(45, 210)) / 100
    fixed = v.amount(39, 420)
    net = (used * price).quantize(Decimal("0.01")) + fixed
    vat = (net * Decimal("0.25")).quantize(Decimal("0.01"))
    return [_lines(
        f"{v.r.choice(COMPANY_STEMS)} Energi", "Elfaktura", "",
        f"Kundnr {v.r.randint(100000, 999999)}   Anläggnings-id 735999{v.r.randint(10**11, 10**12 - 1)}",
        f"Fakturanr {v.r.randint(10**7, 10**8 - 1)}   Utskriven {v.fmt_date(start + timedelta(days=36))}", "",
        f"Mätperiod {v.fmt_date(start, 'iso')} – {v.fmt_date(start + timedelta(days=30), 'iso')}",
        f"Förbrukning {used} kWh", "",
        f"Elpris       {used} kWh x {price} kr/kWh", f"Fast avgift  {fixed:.2f}",
        f"Summa före moms  {net:.2f}", f"Moms             {vat:.2f}",
        f"Belopp att betala {v.kronor(net + vat)}",
        f"Sista betalningsdag {v.fmt_date(start + timedelta(days=60))}", f"Bg {v.bankgiro()}", "",
        *v.some(["Din förbrukning är lägre än samma månad förra året.",
                 "Ditt avtal är ett rörligt elavtal utan bindningstid.",
                 "Frågor om fakturan? Logga in på Mina sidor.",
                 "Vid strömavbrott kontaktar du din nätägare."], 2))]


def invoice_tradesman(v: Sv) -> list[str]:
    firm, d = v.firm(), v.day()
    hours, rate, material = v.r.randint(4, 60), v.r.choice([520, 595, 640, 695]), v.amount(300, 25000)
    work = Decimal(hours * rate)
    deduction = (work * Decimal("0.30")).quantize(Decimal("0.01"))
    job = v.r.choice(["Renovering av badrum", "Målning av fasad", "Byte av köksblandare",
                      "Omläggning av tak", "Installation av laddbox"])
    return [_lines(
        f"{firm}                        Faktura nr {v.r.randint(100, 9999)}",
        f"{v.address()}                 Datum {v.fmt_date(d)}", "",
        f"Till {v.person()}", v.address(), "",
        f"{job} enligt offert", "",
        f"Arbete {hours} tim à {rate}:-     {work:.2f}", f"Material                 {material:.2f}",
        f"Avgår ROT-avdrag 30 %    -{deduction:.2f}",
        f"ATT BETALA               {v.kronor(work + material - deduction)}", "",
        f"Betalas inom {v.r.choice([10, 14, 20])} dagar till bankgiro {v.bankgiro()}",
        f"Företaget innehar F-skattsedel. Momsreg.nr SE556{v.r.randint(100000, 999999)}{v.r.randint(1, 9)}01",
        *v.some(["Skatteavdraget förutsätter att Skatteverket godkänner ansökan.",
                 "Dröjsmålsränta debiteras med åtta procent över referensräntan.",
                 "Anmärkning mot fakturan ska göras inom åtta dagar."], 2))]


def invoice_supervision_fee(v: Sv) -> list[str]:
    authority, d = v.r.choice(AUTHORITIES), v.day()
    return [_lines(
        authority, "Ekonomienheten", "",
        "Faktura avseende årlig tillsynsavgift", "",
        f"Ert kundnummer       {v.r.randint(1000, 9999)}",
        f"Fakturans nummer     {v.r.randint(400000, 499999)}",
        f"Utställd             {v.fmt_date(d)}",
        f"Vårt dnr             {v.r.randint(2023, 2026)}/{v.r.randint(100, 9999)}",
        f"Handläggare          {v.person()}", "",
        f"Avgiftsskyldig: {v.firm()}, {v.org_no()}", "",
        f"Tillsynsavgift enligt beslut {v.fmt_date(d - timedelta(days=40))}   {v.sum(2500, 90000)}",
        f"Betalas senast {v.fmt_date(d + timedelta(days=30))} till bankgiro {v.bankgiro()}", "",
        *v.some(["Avgiften är inte momspliktig.",
                 "Avgiften tas ut med stöd av förordningen om avgifter för tillsyn.",
                 "Synpunkter på avgiftens storlek lämnas till handläggaren före sista betalningsdag.",
                 "Myndigheten har i sitt yttrande till regeringen föreslagit att avgiften sänks.",
                 "Ange fakturans nummer när ni betalar."], 3))]


def invoice_credit_note(v: Sv) -> list[str]:
    d = v.day()
    amount = v.amount(200, 45000)
    return [_lines(
        f"Region {v.r.choice(TOWNS)}", "Ekonomiservice", "",
        "KREDITFAKTURA", "",
        f"Nr {v.r.randint(10**6, 10**7 - 1)}, {v.fmt_date(d)}",
        f"Krediterar faktura nr {v.r.randint(10**6, 10**7 - 1)} från {v.fmt_date(d - timedelta(days=25))}",
        f"Mottagare: {v.firm()}", f"Diarienr: REG {v.r.randint(2023, 2026)}/{v.r.randint(10, 999)}", "",
        f"Orsak: {v.r.choice(['felaktigt antal', 'dubbelfakturering', 'fel pris', 'utebliven leverans'])}",
        f"Belopp att kreditera: -{v.kronor(amount)}",
        f"varav moms: -{(amount / 5).quantize(Decimal('0.01'))}", "",
        *v.some(["Beloppet avräknas mot nästa faktura.", "Beloppet återbetalas till det konto ni har anmält.",
                 "Detta är inte en betalningsuppmaning.", "Handläggare finns på telefon vardagar 9–11."], 2))]


# --- contracts -----------------------------------------------------------------------------

def contract_premises(v: Sv) -> list[str]:
    landlord, tenant, d = v.firm(), v.firm(), v.day()
    years = v.r.choice([3, 5])
    page1 = _lines(
        "HYRESKONTRAKT FÖR LOKAL", "",
        f"Kontrakt nr {v.r.randint(100, 999)}-{v.r.randint(10, 99)}", "",
        f"Hyresvärd: {landlord} ({v.org_no()})", f"Hyresgäst: {tenant} ({v.org_no()})",
        f"Lokalens adress: {v.address()}", "",
        f"Lokalen hyrs ut för att användas till {v.r.choice(['kontor', 'butik', 'lager', 'verkstad'])}. "
        f"Ytan är cirka {v.r.randint(40, 900)} kvadratmeter.",
        f"Hyrestiden är {years} år och börjar {v.fmt_date(d)}. Kontraktet förlängs med {years} år i sänder "
        "om det",
        "inte sägs upp senast nio månader före hyrestidens utgång.",
        f"Årshyran är {v.sum(60_000, 1_500_000)} exklusive mervärdesskatt och betalas kvartalsvis i "
        "förskott.",
        "Hyran räknas om varje år efter förändringen i konsumentprisindex.")
    page2 = _lines(
        "Särskilda bestämmelser", "",
        *v.some([
            "Hyresgästen svarar för allt underhåll av golv, väggar och tak inne i lokalen. Åtgärdar "
            "hyresgästen inte "
            "brister trots uppmaning får hyresvärden utföra arbetet på hyresgästens bekostnad.",
            "Värme och vatten ingår i hyran. El till belysning och maskiner tecknar hyresgästen själv.",
            "Hyresgästen får inte upplåta lokalen till någon annan utan hyresvärdens skriftliga samtycke.",
            "Skyltar på fasaden får sättas upp först sedan hyresvärden har godkänt dem och bygglov har "
            "beviljats.",
            "Hyresgästen ansvarar för att verksamheten har de tillstånd som myndigheter kräver.",
            "Hyresgästen ska ha företagsförsäkring under hela hyrestiden. Hyresvärden försäkrar byggnaden.",
            "Vid avflyttning ska lokalen lämnas väl städad och i samma skick som vid tillträdet.",
            "Hyresgästen avstår från rätten till förlängning enligt särskild överenskommelse."], 6), "",
        f"{v.town()}, {v.fmt_date(d - timedelta(days=50))}", "",
        f"Hyresvärd                      Hyresgäst\n{v.person()}                  {v.person()}")
    return [page1, page2]


def contract_employment(v: Sv) -> list[str]:
    firm, name, d = v.firm(), v.person(), v.day()
    return [_lines(
        "Anställningsavtal", "",
        f"Arbetsgivare {firm}, {v.org_no()}", f"Arbetstagare {name}, {v.personnummer()}", "",
        "Befattning: "
        f"{v.r.choice(['ekonomiassistent', 'montör', 'säljare', 'systemutvecklare', 'lagerarbetare'])}",
        "Anställningsform: "
        f"{v.r.choice(['tillsvidareanställning', 'provanställning i sex månader', 'vikariat'])}",
        f"Första arbetsdag: {v.fmt_date(d)}", f"Månadslön: {v.sum(24_000, 62_000)}",
        f"Arbetstid: {v.r.choice([40, 38, 30, 20])} timmar i veckan",
        f"Semester: {v.r.choice([25, 28, 30])} dagar per år", "",
        *v.some([
            "Lönen betalas ut den 25:e varje månad och ses över en gång om året.",
            "För anställningen gäller det kollektivavtal som arbetsgivaren är bunden av.",
            "Arbetstagaren får inte bedriva konkurrerande verksamhet under anställningen.",
            "Uppsägningstiden följer lagen om anställningsskydd.",
            "Arbetstagaren har rätt till friskvårdsbidrag enligt företagets policy.",
            "Utrustning som arbetstagaren har fått låna lämnas tillbaka sista arbetsdagen."], 4), "",
        f"{v.town()} {v.fmt_date(d - timedelta(days=21))}", f"{v.person()}, för arbetsgivaren",
        f"{name}, arbetstagare")]


def contract_purchase(v: Sv) -> list[str]:
    seller, buyer, d = v.firm(), v.firm(), v.day()
    item = v.r.choice(["en begagnad hjullastare", "en förpackningsmaskin", "två svetsrobotar",
                       "fyra servrar med tillbehör", "en kylanläggning"])
    return [_lines(
        "KÖPEKONTRAKT", "", f"Säljare: {seller}", f"Köpare: {buyer}", "",
        f"Säljaren överlåter till köparen {item}, serienummer {v.r.randint(10**5, 10**6)}.",
        f"Köpeskilling: {v.sum(20_000, 1_800_000)}", "",
        "Betalning:",
        f"  {v.r.choice([10, 20, 25])} procent när kontraktet skrivs under, resten vid leverans.",
        f"Leverans: fritt köparens lager, vecka {v.r.randint(1, 52)}", "",
        *v.some([
            "Äganderätten går över till köparen först när hela köpeskillingen är betald.",
            "Köparen har undersökt varan och godtar dess skick.",
            "Säljaren lämnar tolv månaders garanti mot fabrikationsfel.",
            "Risken för varan övergår på köparen vid avlämnandet.",
            "Blir leveransen mer än fyra veckor försenad får köparen häva köpet.",
            "Säljaren garanterar att varan inte är belånad eller belastad med andra skulder."], 4), "",
        f"Upprättat i {v.town()} {v.fmt_date(d)} i två exemplar, ett till vardera sidan.", "",
        f"{v.person()}, säljare", f"{v.person()}, köpare")]


def contract_authorities(v: Sv) -> list[str]:
    a, b = v.r.sample(AUTHORITIES, 2)
    d = v.day()
    page1 = _lines(
        f"Dnr {v.r.randint(2023, 2026)}/{v.r.randint(100, 9999)}", "",
        "ÖVERENSKOMMELSE OM SAMVERKAN", "", f"{a} och {b} har träffat följande överenskommelse.", "",
        "Bakgrund", *v.some([
            "Myndigheterna har var för sig ansvar för uppgifter som berör samma företag och kommuner.",
            "Regeringen har i regleringsbreven gett myndigheterna i uppdrag att samarbeta närmare.",
            "En förstudie visade att samma uppgifter samlas in två gånger och att det belastar "
            "uppgiftslämnarna.",
            "I sina yttranden över utredningens förslag ställde sig båda myndigheterna bakom ett gemensamt "
            "register."], 3), "",
        "Syfte och mål", "Samverkan ska ge kortare handläggningstider och bättre underlag för beslut.",
        "Ansvar", f"{a} driver det gemensamma systemet. {b} bidrar med personal motsvarande "
        f"{v.r.randint(1, 6)} årsarbetskrafter.")
    page2 = _lines(
        "Styrning", "En styrgrupp med två företrädare för varje myndighet möts fyra gånger om året.",
        "Kostnader", f"Kostnaderna beräknas till {v.sum(300_000, 6_000_000)} per år och delas lika.",
        "Handlingar och sekretess", *v.some([
            "Varje myndighet prövar själv en begäran om att få ta del av allmänna handlingar.",
            "Uppgifter som omfattas av sekretess lämnas bara ut när en sekretessbrytande bestämmelse "
            "medger det.",
            "Personuppgiftsansvaret regleras i en särskild bilaga."], 2),
        "Giltighetstid", f"Överenskommelsen gäller från {v.fmt_date(d)} till och med "
        f"{v.fmt_date(d + timedelta(days=v.r.choice([365, 730, 1095])))}. Den kan sägas upp med sex "
        "månaders varsel.",
        "Tvister löses genom förhandling mellan myndigheternas ledningar.", "",
        f"{a}\n{v.person()}\nGeneraldirektör", "", f"{b}\n{v.person()}\nGeneraldirektör")
    return [page1, page2]


def contract_grant(v: Sv) -> list[str]:
    authority, receiver, d = v.r.choice(AUTHORITIES), v.firm(), v.day()
    return [_lines(
        authority, f"Diarienummer {v.r.randint(2023, 2026)}-{v.r.randint(1000, 99999)}", "",
        "Bidragsavtal", "",
        f"Avtalet reglerar det bidrag som {authority} (bidragsgivaren) har beslutat att ge",
        f"{receiver} (bidragsmottagaren), org.nr {v.org_no()}.", "",
        "Projekt: "
        + v.r.choice(["Grönare transporter", "Digital bygd", "Cirkulära material",
                      "Trygga mötesplatser"]),
        f"Beviljat belopp: högst {v.sum(100_000, 4_000_000)}",
        f"Projekttid: {v.fmt_date(d)} – {v.fmt_date(d + timedelta(days=v.r.choice([365, 540, 730])))}", "",
        "Villkor", *[f"{i}. {s}" for i, s in enumerate(v.some([
            "Bidraget får bara användas till kostnader som finns i den godkända budgeten.",
            "Bidragsmottagaren lämnar en lägesrapport varje halvår och en slutrapport inom två månader.",
            "En godkänd revisor granskar den ekonomiska redovisningen.",
            "Ändringar i projektet ska godkännas av handläggaren innan de genomförs.",
            "Bidrag som inte har använts betalas tillbaka.",
            "Bidragsgivaren får hålla inne utbetalningar om villkoren inte följs.",
            "Resultaten ska vara fritt tillgängliga för allmänheten."], 5), 1)], "",
        "Avtalet börjar gälla när båda parter har skrivit under det.",
        f"För bidragsgivaren: {v.person()}, enhetschef",
        f"För bidragsmottagaren: {v.person()}, projektägare")]


# --- applications --------------------------------------------------------------------------

def application_preschool(v: Sv) -> list[str]:
    child, parent, d = v.person(), v.person(), v.day()
    return [_lines(
        v.council(), "Barn- och utbildningsförvaltningen", "", "ANSÖKAN OM PLATS I FÖRSKOLA", "",
        "Barnets uppgifter", f"Namn {child}",
        f"Född {v.fmt_date(d - timedelta(days=v.r.randint(300, 1500)), 'iso')}", "",
        "Vårdnadshavare", f"Namn {parent}", f"Bostadsadress {v.address()}",
        f"Sysselsättning {v.r.choice(['arbete', 'studier', 'föräldraledighet', 'arbetssökande'])}", "",
        f"Önskat startdatum {v.fmt_date(d + timedelta(days=120))}",
        f"Förstahandsval {v.r.choice(['Myran', 'Solrosen', 'Pärlan', 'Trollskogen'])}   "
        f"Andrahandsval {v.r.choice(['Kotten', 'Blåklinten', 'Regnbågen'])}",
        f"Syskon med plats {v.r.choice(['ja', 'nej'])}   Omsorgsbehov {v.r.randint(15, 45)} timmar/vecka", "",
        "Jag har läst kommunens regler och avgifter.", f"{v.fmt_date(d)} {parent}")]


def application_alcohol_licence(v: Sv) -> list[str]:
    firm, d = v.firm(), v.day()
    return [_lines(
        f"{v.council()}, tillståndsenheten", "", "Ansökan om stadigvarande serveringstillstånd",
        "enligt 8 kap. alkohollagen", "",
        f"Sökandebolag: {firm}   Org.nr: {v.org_no()}",
        "Serveringsställets namn: "
        f"{v.r.choice(['Krogen Ankaret', 'Bistro Lönnen', 'Matsalen', 'Café Kajen'])}",
        f"Besöksadress: {v.address()}", f"Kontaktperson: {v.person()}", "",
        "[x] Servering till allmänheten    Drycker: "
        f"{v.r.choice(['vin och öl', 'alla alkoholdrycker', 'starköl'])}",
        f"Serveringstid: {v.r.choice(['11.00–01.00', '11.00–23.00', '16.00–02.00'])}",
        f"Antal sittplatser: {v.r.randint(20, 220)}", "",
        "Följande handlingar bifogas:", *[f"- {x}" for x in v.some([
            "registreringsbevis", "hyresavtal för lokalen", "meny", "planskiss över serveringsytan",
            "bokslut för de två senaste åren", "intyg från kunskapsprov"], 4)],
        f"Ansökningsavgift {v.r.choice(['8 000', '9 500', '11 200'])} kr är betald "
        f"{v.fmt_date(d - timedelta(days=3))}.", "",
        f"Firmatecknare {v.person()}, {v.fmt_date(d)}")]


def application_research(v: Sv) -> list[str]:
    name, d = v.person(), v.day()
    topic = v.r.choice(["Vattenkvalitet i små sjöar", "Äldres resvanor på landsbygden",
                        "Språkinlärning hos vuxna", "Återvinning av byggmaterial"])
    page1 = _lines(
        f"{v.r.choice(AUTHORITIES)}",
        f"Utlysning {v.r.randint(2023, 2026)}:{v.r.randint(1, 9)}   Ansökans dnr "
        f"{v.r.randint(2023, 2026)}-{v.r.randint(10000, 99999)}", "",
        "ANSÖKAN OM FORSKNINGSMEDEL", "", f"Huvudsökande: {name}", f"Projekttitel: {topic}",
        f"Sökt belopp: {v.sum(400_000, 6_000_000)}   Antal år: {v.r.randint(1, 4)}", "",
        "Sammanfattning", *v.some([
            "Projektet undersöker frågor som hittills har fått liten uppmärksamhet i svensk forskning.",
            "Vi kombinerar intervjuer med registerdata från tre län och följer deltagarna under två år.",
            "Tidigare studier har byggt på små urval, och resultaten går inte att överföra till andra "
            "regioner.",
            "Resultaten väntas vara till nytta för kommuner och myndigheter som ska fatta beslut på området.",
            "En referensgrupp med praktiker följer arbetet och lämnar synpunkter på slutsatserna."], 4))
    page2 = _lines(
        "Arbetsplan", *v.some([
            "År 1: insamling av data, etikprövning och rekrytering av doktorand.",
            "År 2: analys och två vetenskapliga artiklar.",
            "År 3: syntes, slutkonferens och populärvetenskaplig rapport.",
            "Ett utkast skickas till referensgruppen för yttrande innan rapporten trycks."], 3), "",
        "Budget", f"Löner {v.sum(200_000, 3_000_000)}", f"Resor {v.sum(10_000, 200_000)}",
        f"Lokaler {v.sum(20_000, 400_000)}", "",
        "Sökanden intygar att uppgifterna stämmer och att prefekten har godkänt ansökan.",
        f"{v.town()} {v.fmt_date(d)}", name)
    return [page1, page2]


def application_leave(v: Sv) -> list[str]:
    name, d = v.person(), v.day()
    start = d + timedelta(days=v.r.randint(30, 120))
    return [_lines(
        v.firm(), "Personalavdelningen", "", "Ledighetsansökan", "",
        f"Anställd: {name}", f"Anställningsnummer: {v.r.randint(100, 9999)}", f"Närmaste chef: {v.person()}",
        "",
        "Typ av ledighet: "
        + v.r.choice(["tjänstledighet för studier", "föräldraledighet", "semester",
                      "ledighet för enskild angelägenhet"]),
        f"Första dag: {v.fmt_date(start)}",
        f"Sista dag: {v.fmt_date(start + timedelta(days=v.r.randint(5, 300)))}",
        f"Omfattning: {v.r.choice(['heltid', 'halvtid', '25 procent'])}", "",
        "Skäl: "
        f"{v.r.choice(['Jag har kommit in på en utbildning.', 'Vi väntar barn.', 'Längre utlandsresa.'])}",
        "",
        f"Inlämnad {v.fmt_date(d)} av {name}", "Chefens beslut:  beviljas / avslås   Signatur ____________")]


def application_parking_permit(v: Sv) -> list[str]:
    name, d = v.person(), v.day()
    return [_lines(
        v.council(), "Tekniska kontoret", "", "Parkeringstillstånd för rörelsehindrade – ansökan", "",
        f"Dnr (ifylls av kommunen): TK {v.r.randint(2023, 2026)}/{v.r.randint(10, 999)}", "",
        f"Sökandens namn     {name}", f"Personnummer       {v.personnummer()}",
        f"Bostadsort         {v.town()}",
        f"Ansökan gäller     {v.r.choice(['nytt tillstånd', 'förlängning av tillstånd'])}",
        f"Söker som          {v.r.choice(['förare', 'passagerare'])}", "",
        "Beskriv dina svårigheter att förflytta dig:",
        v.r.choice(["Jag har svårt att gå längre sträckor och behöver vila ofta.",
                    "Jag använder rullstol och behöver plats bredvid bilen.",
                    "Efter en operation kan jag bara gå korta sträckor."]), "",
        "Läkarintyg och foto bifogas. Handläggaren får kontakta läkaren för kompletterande uppgifter.",
        f"Datum {v.fmt_date(d)}  Sökandens underskrift {name}")]


# --- medical certificates ------------------------------------------------------------------

def medical_insurance(v: Sv) -> list[str]:
    patient, d = v.person(), v.day()
    return [_lines(
        f"{v.r.choice(TOWNS)} läkarhus", "", "LÄKARINTYG TILL FÖRSÄKRINGSBOLAG", "",
        f"Skadad person: {patient}, {v.personnummer()}",
        f"Skadedatum: {v.fmt_date(d - timedelta(days=v.r.randint(20, 300)))}",
        f"Skadenummer hos bolaget: {v.r.randint(10**6, 10**7)}", "",
        "Diagnos på svenska: "
        + v.r.choice(["stukad fot", "nyckelbensbrott", "whiplashskada", "hjärnskakning",
                      "korsbandsskada"]),
        f"Behandling: {v.r.choice(['gips', 'operation', 'sjukgymnastik', 'vila och smärtlindring'])}",
        f"Kvarstående besvär: {v.r.choice(['nej', 'ja, lindriga', 'ja, måttliga'])}",
        "Finns samband mellan olycksfallet och besvären? Ja, enligt min bedömning.", "",
        f"Intyget baseras på undersökning {v.fmt_date(d)} och journalanteckningar.",
        f"{v.person()}", "Leg. läkare, ortoped")]


def medical_sports(v: Sv) -> list[str]:
    patient, d = v.person(), v.day()
    return [_lines(
        f"Idrottsmedicinska kliniken i {v.town()}", "", "Friskintyg för idrottsutövare", "",
        f"Idrott: {v.r.choice(['sportdykning', 'boxning', 'motorsport', 'längdskidåkning'])}",
        f"Utövare: {patient}", f"Födelsedatum: {v.fmt_date(v.birth(), 'iso')}", "",
        f"Längd {v.r.randint(155, 200)} cm, vikt {v.r.randint(50, 105)} kg, vilopuls {v.r.randint(42, 78)}",
        "Hjärta och lungor: utan anmärkning", "Öron och bihålor: utan anmärkning",
        f"Arbets-EKG: {v.r.choice(['normalt', 'ej utfört', 'normalt för åldern'])}", "",
        "Utövaren bedöms frisk och kan delta i träning och tävling.",
        f"Intyget är giltigt i {v.r.choice(['ett', 'två'])} år från {v.fmt_date(d)}.",
        f"Läkarens namn: {v.person()}")]


def medical_parking_permit(v: Sv) -> list[str]:
    patient, d = v.person(), v.day()
    return [_lines(
        f"Region {v.r.choice(TOWNS)}", v.r.choice(WARDS), "",
        "Medicinskt underlag för parkeringstillstånd",
        f"Till kommunens handläggare, dnr TK {v.r.randint(2023, 2026)}/{v.r.randint(10, 999)}", "",
        f"Patientens namn: {patient}", f"Personnummer: {v.personnummer()}",
        "Sjukdom eller skada: "
        f"{v.r.choice(['multipel skleros', 'reumatoid artrit', 'ryggmärgsskada', 'kronisk smärta'])}",
        f"Gångsträcka på plan mark: {v.r.choice([30, 75, 100, 150])} meter, därefter vilopaus",
        f"Hjälpmedel: {v.r.choice(['rullstol', 'kryckor', 'gåbord', 'inga'])}", "",
        *v.some(["Patienten har undersökts vid besök på kliniken.",
                 "Tillståndet är varaktigt och någon förbättring väntas inte.",
                 "Rörelseförmågan varierar från dag till dag.",
                 "Underlaget lämnas inför kommunens beslut och är inget yttrande över rätten till "
                 "tillstånd."], 3), "",
        f"{v.fmt_date(d)}", f"{v.person()}, specialistläkare")]


def medical_rehabilitation(v: Sv) -> list[str]:
    patient, d = v.person(), v.day()
    start = d + timedelta(days=v.r.randint(3, 20))
    page = _lines(
        f"Region {v.r.choice(TOWNS)}", v.r.choice(WARDS),
        f"Diarienr: HS {v.r.randint(2023, 2026)}/{v.r.randint(100, 9999)}", "",
        "LÄKARUTLÅTANDE OM REHABILITERING", "", f"Patient {patient}   Pnr {v.personnummer()}",
        "Mottagare: arbetsgivare och försäkringskassa", "",
        "Sjukhistoria", *v.some([
            "Patienten insjuknade hastigt och vårdades först på akutmottagningen.",
            "Besvären började smygande och har tilltagit under det senaste året.",
            "Patienten har tidigare varit frisk och tar inga läkemedel regelbundet.",
            "Undersökning med magnetkamera har gjorts och förklarar besvären.",
            "Smärtan förvärras av tunga lyft och långvarigt stillasittande."], 3), "",
        "Status", *v.some([
            "Vid undersökningen ses nedsatt styrka i höger arm.", "Balansen är osäker och gången bredspårig.",
            "Minne och koncentration är påverkade vid längre samtal.", "Rörligheten i axeln är inskränkt."],
            2), "",
        "Bedömning", f"Patienten är helt sjukskriven till {v.fmt_date(start)} och kan sedan arbetsträna "
        f"{v.r.choice([25, 50])} procent.", *v.some([
            "Arbetsgivaren bör anpassa arbetsplatsen med höj- och sänkbart bord.",
            "Fortsatt träning hos fysioterapeut två gånger i veckan rekommenderas.",
            "Ett avstämningsmöte bör hållas inom sex veckor.",
            "Full arbetsförmåga väntas inom ett halvår."], 2), "",
        f"{v.town()} {v.fmt_date(d)}", v.person(), "Specialist i rehabiliteringsmedicin")
    return [page]


def medical_child_diet(v: Sv) -> list[str]:
    child, d = v.person(), v.day()
    return [_lines(
        f"Barnmottagningen {v.town()}", "", "Intyg om specialkost i skola och förskola", "",
        f"Barnets namn: {child}",
        f"Barnet är fött: {v.fmt_date(d - timedelta(days=v.r.randint(700, 5000)), 'iso')}", "",
        "Barnet har "
        f"{v.r.choice(['celiaki', 'komjölksallergi', 'äggallergi', 'nötallergi', 'laktosintolerans'])}, "
        f"fastställd genom {v.r.choice(['blodprov', 'pricktest', 'provokation', 'biopsi'])}.",
        f"Kosten ska vara fri från {v.r.choice(['gluten', 'mjölkprotein', 'ägg', 'nötter', 'laktos'])}.",
        f"Risk för svår allergisk reaktion: {v.r.choice(['ja, adrenalinpenna finns', 'nej'])}", "",
        f"Nytt intyg behövs efter {v.r.choice(['ett läsår', 'två läsår'])}.",
        f"Utfärdat {v.fmt_date(d)}", f"{v.person()}, barnläkare")]


# --- letters -------------------------------------------------------------------------------

def letter_complaint(v: Sv) -> list[str]:
    name, d = v.person(), v.day()
    goods = v.r.choice(["tvättmaskinen", "soffan", "cykeln", "diskmaskinen", "vinterjackan"])
    return [_lines(
        name, v.address(), "", v.firm(), "Kundservice", "", f"{v.town()} den {v.fmt_date(d, 'long')}", "",
        f"Reklamation av {goods}", "",
        f"För tre veckor sedan köpte jag {goods} i er butik. " + v.r.choice([
            "Redan efter några dagar slutade den att fungera som den ska.",
            "När jag packade upp den hemma såg jag att den var skadad.",
            "Den stämmer inte med det säljaren berättade för mig."]),
        *v.some(["Jag har ringt er två gånger men inte fått något svar.",
                 "Kvittot ligger med i en kopia.", "Jag har sparat förpackningen och tagit bilder av felet.",
                 "Det här är andra gången jag har problem med något jag köpt hos er."], 2),
        v.r.choice(["Jag vill att ni reparerar den eller byter ut den mot en ny.",
                    "Jag vill lämna tillbaka den och få pengarna tillbaka."]),
        "Jag hoppas att ni hör av er så snart som möjligt.", "", "Hälsningar", name)]


def letter_complaint_answer(v: Sv) -> list[str]:
    firm, name, d = v.firm(), v.person(), v.day()
    return [_lines(
        firm, "Kundservice", "", f"Datum: {v.fmt_date(d)}", f"Ärende: K{v.r.randint(10000, 99999)}", "",
        name, v.address(), "", "Svar på din reklamation", "",
        f"Bästa {name}", "",
        "Vi beklagar att du inte är nöjd med ditt köp och att du har fått vänta på besked.",
        *v.some(["Vår verkstad har gått igenom varan och hittat ett fel i styrkortet.",
                 "Vi kan tyvärr inte se att felet fanns när varan såldes.",
                 "Felet omfattas av garantin och reparationen kostar dig ingenting.",
                 "Som plåster på såren bjuder vi på frakten."], 2),
        v.r.choice(["Du får ett sms när varan är klar att hämta.",
            "Pengarna sätts in på ditt konto inom fem bankdagar.",
                    "En ny vara skickas hem till dig i början av nästa vecka."]),
        "", "Vänligen", v.person(), "Kundservicechef")]


def letter_meeting_notice(v: Sv) -> list[str]:
    body, d = v.council(), v.day()
    when = d + timedelta(days=v.r.randint(10, 40))
    return [_lines(
        body, "Kommunledningskontoret", "",
        f"{v.fmt_date(d)}     Dnr KS {v.r.randint(2023, 2026)}/{v.r.randint(10, 999)}",
        f"Handläggare {v.person()}", "", "Till fastighetsägare och boende i området", "",
        "Inbjudan till samråd om "
        f"{v.r.choice(['ny detaljplan', 'ombyggnad av torget', 'ny cykelväg', 'framtidens skolor'])}", "",
        f"Kommunen bjuder in till ett möte {v.fmt_date(when, 'long')} klockan "
        f"{v.r.choice([17, 18, 19])}.00 i "
        f"{v.r.choice(['Folkets hus', 'biblioteket', 'gymnasiets aula'])}.",
        *v.some(["Tjänstemän från kommunen berättar om förslaget och svarar på frågor.",
                 "Du kan också lämna ett skriftligt yttrande under samrådstiden.",
                 "Kommunstyrelsen fattar beslut under hösten.",
                 "Handlingarna finns på kommunens webbplats och i receptionen.",
                 "Vi bjuder på kaffe. Säg till i förväg om du behöver tolk eller hörslinga."], 3),
        "", "Välkommen!", "", v.person(), "Samhällsplanerare")]


def letter_covering(v: Sv) -> list[str]:
    firm, d = v.firm(), v.day()
    enclosed = v.r.choice(["avtalet i två exemplar", "den faktura du frågade efter",
        "blanketten för din ansökan",
                           "årets försäkringsbrev", "kopior av ritningarna"])
    return [_lines(
        firm, f"{v.town()} {v.fmt_date(d)}", "", v.firm(), f"Att: {v.person()}", "", "Översänder handlingar",
        "",
        "Hej,", "", f"Som vi kom överens om på telefon skickar jag med {enclosed}.",
        *v.some(["Läs igenom papperen i lugn och ro.",
            "Skriv under där jag har satt en markering och skicka tillbaka det ena.",
                 "Säg till om något saknas eller ser konstigt ut.",
                 "Jag är på kontoret hela veckan utom på fredag.",
                 "Det brådskar inte, men det vore bra att ha allt på plats före månadsskiftet."], 3),
        "", v.r.choice(["Hälsningar", "Allt gott", "Ha en fin dag"]), v.person(), firm)]


def letter_more_information(v: Sv) -> list[str]:
    body, name, d = v.council(), v.person(), v.day()
    matter = v.r.choice(["din ansökan om ekonomiskt bistånd", "din anmälan om värmepump", "din faktura",
                         "din ansökan om stöd till föreningslivet", "ditt arrendeavtal"])
    return [_lines(
        body, v.r.choice(["Socialkontoret", "Miljökontoret", "Kultur och fritid"]), "",
        f"Handläggare: {v.person()}", f"Diarienummer: {v.r.randint(2023, 2026)}-{v.r.randint(100, 9999)}",
        f"Datum: {v.fmt_date(d)}", "", name, v.address(), "", "Begäran om komplettering", "",
        f"Vi har börjat gå igenom {matter} men behöver veta mer för att kunna komma vidare.",
        "Skicka därför in följande:", *[f"• {x}" for x in v.some([
            "kontoutdrag för de tre senaste månaderna", "en karta där platsen är markerad",
            "namn på den som ska vara vår kontakt", "underskrift av båda ägarna",
            "en beskrivning av hur pengarna ska användas"], 2)],
        f"Vi behöver ditt svar senast {v.fmt_date(d + timedelta(days=21))}. Hör vi inget kan ärendet "
        "avgöras ändå.",
        *v.some(["Du kan skicka uppgifterna med post eller lämna dem i receptionen.",
                 "Behöver du mer tid är det viktigt att du kontaktar oss.",
                 "När vi har fått allt fattar nämnden beslut inom fyra veckor."], 1),
        "", "Vänlig hälsning", v.person())]


LAYOUTS = {
    "invoice": [invoice_rent, invoice_electricity, invoice_tradesman, invoice_supervision_fee,
                invoice_credit_note],
    "contract": [contract_premises, contract_employment, contract_purchase, contract_authorities,
                 contract_grant],
    "application": [application_preschool, application_alcohol_licence, application_research,
                    application_leave, application_parking_permit],
    "medical_certificate": [medical_insurance, medical_sports, medical_parking_permit,
                            medical_rehabilitation, medical_child_diet],
    "correspondence": [letter_complaint, letter_complaint_answer, letter_meeting_notice,
                       letter_covering, letter_more_information],
}


def validation_layouts() -> list[str]:
    """One layout per type, drawn with the seed: only in validation."""
    rng = random.Random(SEED)
    return [rng.choice(layouts).__name__ for layouts in LAYOUTS.values()]


def generate() -> list[ExternalDocument]:
    """Every document, always the same; each layout has its own random stream."""
    docs = []
    for label, layouts in LAYOUTS.items():
        for fn in layouts:
            rng = random.Random(f"{SEED}:{fn.__name__}")
            docs += [ExternalDocument(f"{NAME}-{fn.__name__}-{i:02d}", NAME, label, fn(Sv(rng)), {},
                                      group=fn.__name__)
                     for i in range(PER_LAYOUT)]
    return docs


def split() -> tuple[list[ExternalDocument], list[ExternalDocument]]:
    """(training, validation) documents, divided by layout."""
    docs, held_out = generate(), set(validation_layouts())
    return ([d for d in docs if d.group not in held_out], [d for d in docs if d.group in held_out])


def fingerprint(docs: list[ExternalDocument]) -> str:
    return hashlib.sha256("\0".join(f"{d.doc_id}\1{d.label}\1{d.text}" for d in docs).encode()).hexdigest()
