"""Made-up Swedish shop receipts to write rules on (docs/architecture/swedish-receipts.md, A).

Written before the rules for Swedish totals. The shops, goods and amounts are invented. They show
whether the rules do what they should, not how well AURORA reads real Swedish receipts, and they are not
for training. The check receipts, by other authors, are in swedish_receipts_check.py and
swedish_receipts_check_2.py.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

SEED = 20261224
PER_LAYOUT = 25

SHOPS = ["Hittepå", "Lingonlunden", "Åsgläntan", "Björkbacken", "Östansjö", "Kvarnhjulet", "Ängsladan",
         "Tallkotten", "Fyrtornet", "Sälgbo", "Norrskogen", "Mårtensro"]
FORMS = ["AB", "AB", "AB", "HB", "", ""]
STREETS = ["Exempelgatan", "Påhittsvägen", "Storgatan", "Kvarngränd", "Södra Hamnplan", "Åkervägen"]
TOWNS = ["Exempelstad", "Björkviken", "Östra Ryd", "Lövstabruk", "Tallmo"]
FOOD = ["Mjölk 1,5L", "Grahamsbröd", "Ägg 12-pack", "Bananer", "Smör 500g", "Kaffe mellanrost", "Falukorv",
        "Äpplen Ingrid", "Yoghurt vanilj", "Knäckebröd", "Ost lagrad", "Blåbärssylt", "Pasta", "Pant burk"]
DISHES = ["Dagens lunch", "Köttbullar", "Räksmörgås", "Fisk- och skaldjursgryta", "Kaffe", "Lättöl",
          "Efterrätt", "Pannkakor", "Mineralvatten"]
MEDICINE = ["Alvedon 500mg", "Nässpray", "Handkräm", "Plåster", "Solkräm SPF30", "C-vitamin", "Tandkräm"]
TOOLS = ["Skruvdragare 18V", "Träskruv 5x70", "Väggfärg vit 10L", "Trallbräda", "Arbetshandskar", "Spackel",
         "Slipmaskin", "Dörrhandtag", "Takpannor pall"]
STAFF = ["Anna", "Erik", "Maja", "Olle", "Sara", "Åke"]
MONTHS = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober",
          "november", "december"]


@dataclass(frozen=True)
class SwedishReceipt:
    name: str
    layout: str
    text: str
    fields: dict[str, str]


def _cents(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


class Values:
    """One receipt's choices: it prints all its amounts, and all its dates, in one way."""

    def __init__(self, rng: random.Random, kinds: list[str]) -> None:
        self.r = rng
        pick = rng.choice
        self.shop = " ".join(filter(None, (pick(SHOPS), pick(kinds), pick(FORMS))))
        if rng.random() < 0.35:
            self.shop = self.shop.upper()
        self.on = date(2024, 1, 1) + timedelta(days=rng.randrange(1080))
        self.group = pick([" ", " ", "", "."])
        self.mark = pick([",", ",", ",", ",", "."]) if self.group != "." else ","
        self.before, self.behind = pick([("", ""), ("", ""), ("", " kr"), ("", " SEK"), ("SEK ", "")])
        self.capitals = rng.random() < 0.3
        self.date_style = rng.randrange(9)

    def digits(self, n: int) -> str:
        return "".join(self.r.choices("0123456789", k=n))

    def some(self, *lines: str, share: float = 0.6) -> list[str]:
        return [line for line in lines if self.r.random() < share]

    def amount(self, x: Decimal) -> str:
        whole, cents = f"{x:,.2f}".split(".")
        return f"{whole.replace(',', self.group)}{self.mark}{cents}"

    def money(self, x: Decimal) -> str:
        return f"{self.before}{self.amount(x)}{self.behind}"

    def label(self, *names: str) -> str:
        name = self.r.choice(names)
        return name.upper() if self.capitals else name

    def day(self, on: date | None = None) -> str:
        d = on or self.on
        return [f"{d:%Y-%m-%d}", f"{d:%Y-%m-%d}", f"{d:%Y-%m-%d}", f"{d:%y-%m-%d}", f"{d:%Y%m%d}",
                f"{d.day} {MONTHS[d.month - 1]} {d.year}", f"{d.day}/{d.month}-{d:%y}", f"{d:%d.%m.%Y}",
                f"{d:%y%m%d}"][self.date_style]

    def clock(self) -> str:
        return f"{self.r.randint(7, 22):02d}:{self.r.randint(0, 59):02d}"

    def when(self) -> str:
        word = self.r.choice(["Datum", "Datum:", ""])
        between = self.r.choice([" ", " ", " Tid: ", " kl "])
        return f"{word} {self.day()}{between}{self.clock()}".strip()

    def header(self) -> list[str]:
        r = self.r
        street = f"{r.choice(STREETS)} {r.randint(1, 90)}"
        town = f"{self.digits(3)} {self.digits(2)} {r.choice(TOWNS)}"
        org = f"{r.choice(['Org.nr', 'Org nr', 'Orgnr:', 'Org.nr:'])} 556000-{self.digits(4)}"
        phone = f"Tel {r.choice(['08-465 004', '08-46 500 4'])}{self.digits(2)}"
        lines = [org, *self.some(phone, share=0.5)]
        r.shuffle(lines)
        return [self.shop, *([street, town] if r.random() < 0.6 else [f"{street}, {town}"]), *lines]

    def goods(self, names: list[str], lo: int, hi: int) -> list[tuple[str, int, Decimal]]:
        count = min(len(names), self.r.choice([1, 2, 2, 3, 4, 5, 7]))
        return [(n, self.r.choice([1, 1, 1, 2, 3]), Decimal(self.r.randint(lo * 10, hi * 10)) / 10)
                for n in self.r.sample(names, count)]

    def items(self, goods: list[tuple[str, int, Decimal]]) -> list[str]:
        style, out = self.r.randrange(3), []
        for name, n, price in goods:
            line = self.amount(n * price)
            if style == 0:
                out.append(f"{name}   {line}" if n == 1 else f"{name} {n}st*{self.amount(price)}   {line}")
            elif style == 1:
                out.append(f"{n} x {name}   {line}")
            else:
                out += [name, f"  {n} st à {self.amount(price)}   {line}"]
        return out

    def vat(self, total: Decimal, *rates: int) -> list[str]:
        """The tax inside the total, split at random when there are two rates."""
        parts = [total] if len(rates) == 1 else [_cents(total * self.r.randint(2, 8) / 10)]
        parts += [total - parts[0]] if len(rates) == 2 else []
        rows = [(rate, part, _cents(part * rate / (100 + rate)))
                for rate, part in zip(rates, parts, strict=True)]
        style = self.r.randrange(4)
        if style == 0:
            return [self.r.choice(["Moms%  Moms  Netto  Brutto", "Moms %   Moms   Netto   Brutto"]),
                    *(f"{rate},00  {self.amount(tax)}  {self.amount(part - tax)}  {self.amount(part)}"
                      for rate, part, tax in rows)]
        if style == 1:
            name = self.r.choice(["Varav moms", "Moms"])
            return [f"{name} {rate}%  {self.amount(tax)}" for rate, _, tax in rows]
        if style == 2:
            return [f"Moms {rate}% ({self.amount(part)})  {self.amount(tax)}" for rate, part, tax in rows]
        taxes = sum(tax for _, _, tax in rows)
        return [f"Netto  {self.amount(total - taxes)}",
                *(f"Moms {rate}%  {self.amount(tax)}" for rate, _, tax in rows),
                *self.some(f"Total moms  {self.amount(taxes)}", share=0.5)]

    def pay(self, total: Decimal, by_cash: float = 0.3) -> tuple[list[str], Decimal]:
        """The lines from the total to the change, and what the customer paid: cash is rounded to whole
        kronor."""
        names = self.label("Totalt", "Total", "Summa", "Att betala", "Summa att betala", "Totalt att betala")
        if self.r.random() >= by_cash:
            how = self.label("Kontokort", "Bankkort", "Kort", "Betalkort", "Swish", "VISA", "Mastercard")
            line = self.r.choice([how, how, f"Mottaget {how}", f"Betalt {how}", f"Betalt med {how}"])
            return [f"{names}   {self.money(total)}", f"{line}   {self.amount(total)}",
                    *self.some(f"Kort: ************{self.digits(4)}", f"Ref: {self.digits(12)}",
                               "Kontaktlös", f"Terminal: {self.digits(8)}", share=0.4)], total
        paid = total.quantize(Decimal(1), ROUND_HALF_UP).quantize(Decimal("0.01"))
        note = self.r.choice([20, 50, 100, 200, 500, 1000])
        given = Decimal((int(paid) // note + 1) * note)
        out = [f"{names}   {self.money(total)}"]
        if paid != total:
            rounding = self.label("Öresavrundning", "Avrundning", "Öresutjämning")
            out += [f"{rounding}   {self.amount(paid - total)}",
                    f"{self.label('Att betala', 'Totalt', 'Avrundat')}   {self.money(paid)}"]
        cash = self.label("Kontant", "Kontanter", "Mottaget Kontant", "Erhållet")
        change = self.label("Växel", "Tillbaka", "Växel tillbaka")
        return [*out, f"{cash}   {self.amount(given)}", f"{change}   {self.amount(given - paid)}"], paid

    def footer(self) -> list[str]:
        later = self.on + timedelta(days=self.r.choice([14, 30, 60]))
        return self.some("Välkommen åter!", "Spara kvittot", "TACK FÖR BESÖKET",
                         f"Öppet köp t.o.m. {self.day(later)}",
                         "Byten endast mot kvitto",
                         f"Kontrollenhet: {self.r.choice('ABCD')}{self.digits(15)}",
                         "Öppet alla dagar 8-21", f"Medlemsnr {self.digits(8)}",
                         share=0.35)

    def answer(self, total: Decimal) -> dict[str, str]:
        return {"vendor_name": self.shop, "receipt_date": self.on.isoformat(),
                "total_amount": f"{total:.2f}", "currency": "SEK"}


def _sum(goods: list[tuple[str, int, Decimal]]) -> Decimal:
    return _cents(sum((n * price for _, n, price in goods), Decimal(0)))


Layout = tuple[list[str], dict[str, str]]


def supermarket(v: Values) -> Layout:
    goods = v.goods(FOOD, 8, 140)
    pay, total = v.pay(_sum(goods))
    count = sum(n for _, n, _ in goods)
    return [*v.header(), f"{v.when()}", f"Kassa {v.r.randint(1, 9)}  Kvitto {v.digits(5)}", *v.items(goods),
            *v.some(f"Totalt {count} varor", f"Antal varor {count}", share=0.4), *pay,
            *v.vat(total, *v.r.choice([(12,), (12, 25)])), *v.footer()], v.answer(total)


def restaurant(v: Values) -> Layout:
    goods = v.goods(DISHES, 25, 260)
    before = _sum(goods)
    tip = Decimal(v.r.choice([0, 0, 0, 10, 20, 50]))
    extra = [f"Delsumma   {v.amount(before)}", f"Dricks   {v.amount(tip)}"] if tip else []
    pay, total = v.pay(before + tip, by_cash=0.15)
    return [*v.header(), v.r.choice(["KVITTO", "Kvitto nr " + v.digits(4)]), f"Bord {v.r.randint(1, 30)}",
            f"Servitör: {v.r.choice(STAFF)}", v.when(), *v.items(goods), *extra, *pay,
            *v.vat(total - tip, *v.r.choice([(12,), (12, 25)])), *v.footer()], v.answer(total)


def fuel(v: Values) -> Layout:
    litres, price = Decimal(v.r.randint(800, 7000)) / 100, Decimal(v.r.randint(1500, 2200)) / 100
    pay, total = v.pay(_cents(litres * price), by_cash=0.05)
    return [*v.header(), v.when(), f"Pump {v.r.randint(1, 12)}",
            f"{v.r.choice(['Bensin 95', 'Diesel', 'Etanol E85'])}",
            f"{v.amount(litres)} L à {v.amount(price)} kr/l   {v.amount(_cents(litres * price))}", *pay,
            *v.vat(total, 25), f"Kvittonr {v.digits(6)}", *v.footer()], v.answer(total)


def pharmacy(v: Values) -> Layout:
    goods = v.goods(MEDICINE, 25, 300)
    before = _sum(goods)
    off = _cents(before / 10) if v.r.random() < 0.4 else Decimal(0)
    cut = [f"Delsumma   {v.amount(before)}",
           f"{v.r.choice(['Rabatt 10%', 'Medlemsrabatt'])}   -{v.amount(off)}"]
    pay, total = v.pay(before - off, by_cash=0.2)
    return [*v.header(), f"Kvittonummer: {v.digits(7)}", f"Expedierad av {v.r.choice(STAFF)}",
            v.when(), *v.items(goods), *(cut if off else []), *pay,
            *v.some(f"Total rabatt   {v.amount(off)}" if off else "Bonus registreras"),
            *v.vat(total, 25), *v.footer()], v.answer(total)


def parking(v: Values) -> Layout:
    """Whole kronor, and often no payment line."""
    total = Decimal(v.r.randint(10, 240))
    whole = v.r.choice(["{} kr", "{}:-", "{},-", "{} SEK", "SEK {}"]).format(int(total))
    tax = v.amount(_cents(total / 5))
    return [*v.header(), "PARKERINGSKVITTO", f"Område {v.digits(4)}", f"Reg.nr ABC {v.digits(3)}",
            f"Start {v.day()} {v.clock()}", f"Giltig till {v.day()} 23:59",
            f"{v.label('Summa', 'Totalt', 'Att betala', 'Avgift')} {whole}", f"Varav moms 25% {tax}",
            *v.some(f"{v.r.choice(['Kort', 'Swish', 'Betalt'])} {whole}", share=0.6)], v.answer(total)


def taxi(v: Values) -> Layout:
    start, driven = Decimal(v.r.choice([45, 49, 55])), Decimal(v.r.randint(60, 1400))
    pay, total = v.pay(start + driven, by_cash=0.1)
    return [*v.header(), f"Bil {v.digits(3)}  Förare {v.digits(5)}", v.when(), f"Från {v.r.choice(STREETS)}",
            f"Till {v.r.choice(STREETS)}", f"Körsträcka {v.r.randint(20, 400) / 10} km".replace(".", ","),
            f"Startavgift   {v.amount(start)}", f"Resa   {v.amount(driven)}", *pay, *v.vat(total, 6),
            f"Jämförpris {v.r.randint(290, 520)} kr", f"Kvitto {v.digits(6)}"], v.answer(total)


def card_slip(v: Values) -> Layout:
    total = Decimal(v.r.randint(2000, 900000)) / 100
    money = v.r.choice([f"SEK {v.amount(total)}", f"{v.amount(total)} SEK", f"{v.amount(total)} kr"])
    return [*v.header(), v.when(), f"Butiksnr {v.digits(7)}", f"Term: {v.digits(8)}-{v.digits(6)}",
            v.r.choice(["KÖP", "KORTKÖP", "Köp"]), f"{v.label('Belopp', 'Totalt', 'Total', 'Summa')} {money}",
            f"{v.r.choice(['Visa', 'Mastercard Debit'])} ************{v.digits(4)}",
            v.r.choice(["Kontaktlös", "Personlig kod", "Chip"]), f"Ref.nr {v.digits(12)}",
            f"Godkänd {v.digits(6)}", "SPARA KVITTOT", "KUNDENS EX."], v.answer(total)


def building(v: Values) -> Layout:
    goods = v.goods(TOOLS, 60, 8000)
    before = _sum(goods)
    off = Decimal(v.r.choice([0, 0, 50, 100]))
    if off >= before:
        off = Decimal(0)
    pay, total = v.pay(before - off, by_cash=0.1)
    cut = [f"Summa före rabatt   {v.amount(before)}", f"Rabatt   -{v.amount(off)}"] if off else []
    return [*v.header(), "KASSAKVITTO", f"Säljare {v.r.choice(STAFF)}", v.when(),
            "Artikel  Antal  Pris  Belopp", *v.items(goods), *cut, *pay, *v.vat(total, 25),
            *v.footer()], v.answer(total)


LAYOUTS: dict[str, Callable[[Values], Layout]] = {
    "supermarket": supermarket, "restaurant": restaurant, "fuel": fuel, "pharmacy": pharmacy,
    "parking": parking, "taxi": taxi, "card_slip": card_slip, "building": building}
KINDS = {"supermarket": ["Livs", "Matmarknad", "Handel"], "restaurant": ["Krog", "Kök & Bar", "Värdshus"],
         "fuel": ["Bensin", "Drivmedel"], "pharmacy": ["Apotek", "Hälsa"], "parking": ["Parkering"],
         "taxi": ["Taxi", "Åkeri"], "card_slip": ["Butik", "Sport", "Skor"],
         "building": ["Bygg", "Järn & Färg", "Trävaror"]}


def _aligned(line: str, width: int) -> str:
    """The part behind three spaces at the right edge."""
    left, gap, right = line.rpartition("   ")
    return f"{left}{right.rjust(max(width - len(left), len(right) + 1))}" if gap else line


def generate() -> list[SwedishReceipt]:
    out = []
    for name, layout in LAYOUTS.items():
        rng = random.Random(f"swedish receipts {SEED} {name}")
        for i in range(PER_LAYOUT):
            lines, fields = layout(Values(rng, KINDS[name]))
            width = rng.choice([32, 36, 40, 44])  # the amounts stand at the right edge
            text = "\n".join(_aligned(line, width) for line in lines)
            out.append(SwedishReceipt(f"{name}-{i:02d}", name, text, fields))
    return out


def fingerprint(receipts: list) -> str:
    rows = (f"{r.name}\1{r.text}\1{sorted(r.fields.items())}" for r in receipts)
    return hashlib.sha256("\0".join(rows).encode()).hexdigest()
