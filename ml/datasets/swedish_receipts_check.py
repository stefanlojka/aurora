"""Made-up Swedish shop receipts for one blind check of the receipt reader.

An assistant that had not seen the rules of the reader made these receipts up. They are to be
used once. Whoever writes rules for the reader must not open this file, and the receipts must
never be used for training: either would make the check worthless.

Every shop, address, number and purchase is invented. The organisation numbers have a wrong
check digit on purpose, so none of them can belong to a real company. The postcodes are not in
use, the phone numbers are reserved for fiction and the web addresses end in .example.

All money is counted in whole ören (integers), so no sum depends on floating point.
"""

import hashlib
import json
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

SEED = 20261224
PER_LAYOUT = 25

FIRST_DAY = date(2024, 1, 1)
LAST_DAY = date(2026, 12, 20)
# From this day food that is not served on the spot has 6 % VAT instead of 12 %.
FOOD_VAT_CUT = date(2026, 4, 1)

MONTHS = (
    "januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober",
    "november", "december",
)  # fmt: skip
WEEKDAYS = ("Mån", "Tis", "Ons", "Tors", "Fre", "Lör", "Sön")

STREETS = (
    "Sagogatan", "Låtsasvägen", "Drömgränd", "Påhittsgatan", "Trollstigen", "Fabelgatan", "Molntorget",
    "Gåtgränd", "Älvdansvägen", "Kvastgatan", "Enhörningsgatan", "Tomteplan",
)  # fmt: skip
TOWNS = (
    "Sagostad", "Fabelköping", "Drömsala", "Norrfabel", "Tänkeby", "Lillhittan", "Väderhult", "Påhittsund",
    "Trollvik", "Månstrand",
)  # fmt: skip
LEGAL_FIRST = (
    "Snedtak", "Tretton Troll", "Blå Dimman", "Kvasten", "Halvmånen", "Gråkappan", "Lyktgubben",
    "Sjumilastöveln", "Näckrosen Fyra", "Pepparkvarn",
)  # fmt: skip
LEGAL_LAST = ("Handel AB", "i {town} AB", "Invest AB", "Förvaltning AB", "HB", "Drift AB")


@dataclass(frozen=True)
class CheckReceipt:
    """One receipt as text, with the right answers."""

    name: str
    layout: str
    text: str
    fields: dict[str, str]


@dataclass(frozen=True)
class Shop:
    """An invented shop."""

    name: str
    legal: str
    street: str
    postcode: str
    town: str
    phone: str
    org: str
    web: str


@dataclass(frozen=True)
class Line:
    """One bought thing. Prices include VAT; `off` is the discount on the whole line."""

    name: str
    qty: int
    unit: int
    rate: int
    off: int = 0

    @property
    def full(self) -> int:
        return self.qty * self.unit

    @property
    def gross(self) -> int:
        return self.full - self.off


@dataclass(frozen=True)
class Payment:
    """How the purchase was paid. `due` is before the cash rounding, `total` after it."""

    kind: str
    due: int
    total: int
    tender: int

    @property
    def rounding(self) -> int:
        return self.total - self.due

    @property
    def change(self) -> int:
        return self.tender - self.total


def pick(rng: random.Random, options: Sequence[tuple[object, float]]):
    """Choose one value from pairs of value and weight."""
    return rng.choices([value for value, _ in options], [weight for _, weight in options])[0]


def ore(kronor: float) -> int:
    """Kronor to ören."""
    return round(kronor * 100)


def digits(rng: random.Random, count: int) -> str:
    """A number of a fixed length that does not start with zero."""
    return str(rng.randrange(10 ** (count - 1), 10**count))


def org_number(rng: random.Random) -> str:
    """An organisation number that fails the check digit test."""
    body = rng.choice(("556000", "559000")) + f"{rng.randrange(1000):03d}"
    total = 0
    for position, char in enumerate(body):
        product = int(char) * (2 if position % 2 == 0 else 1)
        total += product // 10 + product % 10
    right = -total % 10
    wrong = (right + rng.randrange(1, 10)) % 10
    return f"{body[:6]}-{body[6:]}{wrong}"


def make_shop(rng: random.Random, name: str) -> Shop:
    """Invent the details around a shop name."""
    town = rng.choice(TOWNS)
    legal = f"{rng.choice(LEGAL_FIRST)} {rng.choice(LEGAL_LAST).format(town=town)}"
    if name.endswith((" AB", " HB")) or rng.random() < 0.5:
        legal = ""
    plain = name.lower().translate(str.maketrans("åäöé", "aaoe"))
    host = "".join(char for char in plain if char.isalnum())[:20]
    return Shop(
        name=name.upper() if rng.random() < 0.33 else name,
        legal=legal,
        street=f"{rng.choice(STREETS)} {rng.randrange(1, 90)}{pick(rng, [('', 8), ('A', 1), ('B', 1)])}",
        postcode=f"99{rng.randrange(10)} {rng.randrange(10, 99)}",
        town=town,
        phone=f"08-465 004 {rng.randrange(100):02d}",
        org=org_number(rng),
        web=f"www.{host}.example",
    )


def moment(rng: random.Random, opens: int, closes: int, sundays: bool = True) -> datetime:
    """A time of purchase within the opening hours."""
    while True:
        day = FIRST_DAY + timedelta(days=rng.randrange((LAST_DAY - FIRST_DAY).days + 1))
        if sundays or day.weekday() != 6:
            break
    return datetime(
        day.year, day.month, day.day, rng.randrange(opens, closes), rng.randrange(60), rng.randrange(60)
    )


DATE_STYLES = (
    ("iso", 70), ("short", 6), ("dots", 5), ("slashes", 5), ("words", 5), ("weekday", 4), ("packed", 2),
    ("yearslash", 3),
)  # fmt: skip


def show_date(day: date, style: str) -> str:
    """Print a date in one of the ways tills do it."""
    match style:
        case "short":
            return day.strftime("%y-%m-%d")
        case "dots":
            return day.strftime("%d.%m.%Y")
        case "slashes":
            return day.strftime("%d/%m/%Y")
        case "words":
            return f"{day.day} {MONTHS[day.month - 1]} {day.year}"
        case "weekday":
            return f"{WEEKDAYS[day.weekday()]} {day:%Y-%m-%d}"
        case "packed":
            return day.strftime("%Y%m%d")
        case "yearslash":
            return day.strftime("%Y/%m/%d")
    return day.strftime("%Y-%m-%d")


class Slip:
    """The paper: collects lines and remembers how this till prints money and dates."""

    def __init__(self, rng: random.Random, widths: Sequence[int] = (38, 40, 42, 48)) -> None:
        self.rng = rng
        self.width = rng.choice(widths)
        self.point, self.group = pick(
            rng,
            [
                ((",", " "), 44),
                ((",", ""), 36),
                ((",", "."), 5),
                ((".", ""), 11),
                ((".", " "), 3),
                ((":", " "), 1),
            ],
        )
        self.date_style = pick(rng, DATE_STYLES)
        self.time_style = pick(rng, [("%H:%M", 60), ("%H:%M:%S", 33), ("%H.%M", 7)])
        self.centred = rng.random() < 0.6
        self.lines: list[str] = []

    def amt(self, value: int) -> str:
        """An amount in ören as this till prints it."""
        kronor, rest = divmod(abs(value), 100)
        whole = f"{kronor:,}".replace(",", self.group)
        return f"{'-' if value < 0 else ''}{whole}{self.point}{rest:02d}"

    def day(self, when: date) -> str:
        return show_date(when, self.date_style)

    def time(self, when: datetime) -> str:
        return when.strftime(self.time_style)

    def add(self, *texts: str) -> None:
        self.lines.extend(texts)

    def head(self, *texts: str) -> None:
        """Lines of the header or footer: centred or not, as the till is set up."""
        self.lines.extend(text.center(self.width).rstrip() if self.centred else text for text in texts)

    def row(self, left: str, right: str) -> None:
        """Text to the left and an amount to the right. A long name is cut, as tills do."""
        left = left[: self.width - len(right) - 1].rstrip()
        self.lines.append(left + right.rjust(self.width - len(left)))

    def rule(self, char: str = "-") -> None:
        self.lines.append(char * self.width)

    def gap(self) -> None:
        self.lines.append("")

    def text(self) -> str:
        return "\n".join(line.rstrip() for line in self.lines).strip("\n") + "\n"


def settle(rng: random.Random, due: int, cash: float, mobile: float) -> Payment:
    """Decide how the customer pays. Cash is rounded to whole kronor."""
    kind = pick(rng, [("cash", cash), ("mobile", mobile), ("card", 1 - cash - mobile)])
    if kind != "cash":
        return Payment(kind, due, due, due)
    total = (due + 50) // 100 * 100
    tender = total
    if rng.random() > 0.15:
        step = pick(rng, [(2000, 2), (5000, 2), (10000, 4), (20000, 2), (50000, 3)])
        if total > 50000:
            step = rng.choice((10000, 50000))
        tender = -(-total // step) * step
    return Payment(kind, due, total, tender)


def vat_of(gross: int, rate: int) -> int:
    """The VAT that is part of an amount with VAT included."""
    return (2 * gross * rate + 100 + rate) // (2 * (100 + rate))


def by_rate(lines: Sequence[Line]) -> dict[int, int]:
    """The amount with VAT per rate, highest rate first."""
    sums: dict[int, int] = {}
    for line in lines:
        sums[line.rate] = sums.get(line.rate, 0) + line.gross
    return dict(sorted(sums.items(), reverse=True))


def choose(
    rng: random.Random, goods: Sequence[tuple[str, float, int]], count: int, many: float = 0.2
) -> list[Line]:
    """Pick some different goods, now and then two or three of the same."""
    return [
        Line(name, pick(rng, [(1, 1 - many), (2, many * 0.8), (3, many * 0.2)]), ore(price), rate)
        for name, price, rate in rng.sample(goods, count)
    ]


def vat_table(slip: Slip, sums: dict[int, int], order: str, titles: dict[str, str], rate_form: str) -> None:
    """VAT per rate as columns. `order` holds r (rate), v (VAT), n (net) and g (gross)."""
    size = slip.width // len(order)
    first = slip.width - size * (len(order) - 1)

    def cells(values: list[str]) -> str:
        return values[0].ljust(first) + "".join(value.rjust(size) for value in values[1:])

    slip.add(cells([titles[key] for key in order]))
    for rate, gross in sums.items():
        vat = vat_of(gross, rate)
        shown = {
            "r": rate_form.format(rate=rate),
            "v": slip.amt(vat),
            "n": slip.amt(gross - vat),
            "g": slip.amt(gross),
        }
        slip.add(cells([shown[key] for key in order]))


def control_unit(rng: random.Random) -> str:
    """A line with the number of the control unit."""
    label = pick(
        rng,
        [
            ("Kontrollenhet: ", 3),
            ("Kontrollenhetsnr: ", 2),
            ("Kontrollenhet ", 2),
            ("Kontr.enhet: ", 2),
            ("Ktrl.enhet: ", 1),
            ("Kontrollenhets-ID: ", 1),
            ("KE: ", 1),
        ],
    )
    number = pick(rng, [(digits(rng, 10), 2), ("PHTX" + digits(rng, 11), 3), ("KX" + digits(rng, 8), 2)])
    return label + number


CARDS = (
    ("Visa", "A0000000031010", 4), ("Mastercard", "A0000000041010", 4),
    ("Debit Mastercard", "A0000000041010", 4), ("Visa Debit", "A0000000031010", 3),
)  # fmt: skip


def card_details(slip: Slip, amount: int, when: datetime, size: str) -> None:
    """What the card terminal adds to the receipt: nothing, a few lines or a whole block."""
    rng = slip.rng
    brand, aid = pick(rng, [((brand, aid), weight) for brand, aid, weight in CARDS])
    last = f"{rng.randrange(10000):04d}"
    entry = pick(rng, [("Kontaktlös", 6), ("Chip", 3), ("Kontaktlöst chip", 1)])
    if size == "none":
        return
    if size == "short":
        shape = rng.randrange(3)
        if shape == 0:
            slip.add(f"{brand} ************{last}", f"Kontrollnr: {digits(rng, 6)}  {entry}")
        elif shape == 1:
            slip.add(f"Korttyp: {brand}", f"Kortnr: **** **** **** {last}", f"Ref: {digits(rng, 12)}")
        else:
            slip.add(f"{brand.upper()} XXXX{last}", f"Auktorisation {digits(rng, 6)}")
        return
    # The terminal has its own clock and its own way of printing.
    clock = when - timedelta(seconds=rng.randrange(5, 50))
    if clock.date() != when.date():
        clock = when
    stamp = clock.strftime(pick(rng, [("%Y-%m-%d %H:%M", 6), ("%Y-%m-%d %H:%M:%S", 2), ("%y%m%d %H:%M", 1)]))
    verified = pick(rng, [("Personlig kod", 5), ("Ingen verifiering", 3), ("PIN OK", 1)])
    shape = rng.randrange(3)
    if shape == 0:
        slip.add(brand.upper(), f"************{last}")
        slip.row("KÖP", f"SEK {slip.amt(amount)}")
        slip.add(f"{entry}  {verified}", f"Term: {digits(rng, 8)}  Butik: {digits(rng, 6)}")
        slip.add(f"{stamp}  Ref: {digits(rng, 6)}", f"AID: {aid}", "TVR: 0000008000  TSI: E800")
        slip.add("Godkänt")
    elif shape == 1:
        slip.add(f"Terminal-ID: {digits(rng, 8)}", stamp, f"Kort: {brand}")
        slip.add(f"Nr: **** **** **** {last}", f"Läsning: {entry}")
        slip.row("Köp belopp", f"{slip.amt(amount)} SEK")
        slip.add(
            f"Auktoriseringskod: {digits(rng, 6)}", f"AID {aid}", "KÖPET GODKÄNT", "Spara kundens exemplar"
        )
    else:
        slip.add("*** Kundens kvitto ***", f"{brand}  {entry}", f"xxxx xxxx xxxx {last}")
        slip.row("Belopp SEK", slip.amt(amount))
        slip.add(f"Kontrollnr {digits(rng, 6)}  Svarskod 00", f"Butiksnr {digits(rng, 7)}  {stamp}")


def total_row(slip: Slip, label: str, value: int, currency: str) -> None:
    """The sum line, with the currency in one of the usual places or nowhere."""
    amount = slip.amt(value)
    match currency:
        case "label":
            slip.row(f"{label} SEK", amount)
        case "before":
            slip.row(label, f"SEK {amount}")
        case "after":
            slip.row(label, f"{amount} SEK")
        case "kr":
            slip.row(label, f"{amount} kr")
        case _:
            slip.row(label, amount)


def cash_rows(slip: Slip, paid: Payment, given: str, back: str) -> None:
    """The cash the customer gave and got back."""
    slip.row(given, slip.amt(paid.tender))
    if paid.change or slip.rng.random() < 0.5:
        slip.row(back, slip.amt(paid.change))


def sums_with_rounding(slip: Slip, paid: Payment, label: str, currency: str, before: str, word: str) -> None:
    """The sum line, and around it what the cash rounding adds."""
    if paid.kind != "cash" or not paid.rounding:
        total_row(slip, label, paid.total, currency)
        return
    if slip.rng.random() < 0.75:
        slip.row(before, slip.amt(paid.due))
    slip.row(word, slip.amt(paid.rounding))
    total_row(slip, label, paid.total, currency)


Result = tuple[Slip, str, date, int]


# ---------------------------------------------------------------------------------------------
# 1. Café and bakery
# ---------------------------------------------------------------------------------------------

CAFE_NAMES = (
    "Kafé Månskäran", "Degdrömmar Bageri", "Konditori Sockertrollet", "Bagarstugan Tre Moln",
    "Café Nattugglan & Co", "Smulans Hembageri", "Den Sömniga Bullen", "Surdegsmakarna i Sagostad",
    "Fikarummet Trollskogen", "Konditori Vetekransen Åtta", "Café Blå Kannan", "Knäckebagarens Kaffebar",
    "Rosteriet Rökpelaren", "Mormor Mandels Café", "Kanelkompaniet HB", "Kaffe & Kringlor",
    "Kafé Sjunde Himlen Norrfabel", "Bageri Gryningsljus", "Tant Tyras Tebjudning", "Café Paraplyet",
    "Limpan och Lyktan", "Kaffestugan Älvan", "Brödboden Jäsmästarn", "Espressobaren Igelkott",
    "Trollvik Bakverk AB",
)  # fmt: skip
CAFE_GOODS = (
    ("Bryggkaffe", 35, 12), ("Cappuccino", 48, 12), ("Caffe latte", 52, 12), ("Dubbel espresso", 36, 12),
    ("Te kanna", 42, 12), ("Varm choklad", 49, 12), ("Kanelbulle", 34, 12), ("Kardemummabulle", 36, 12),
    ("Semla", 55, 12), ("Prinsessbakelse", 59, 12), ("Chokladboll stor", 32, 12), ("Morotskaka", 48, 12),
    ("Ostfralla", 45, 12), ("Räksmörgås", 139, 12), ("Ciabatta mozzarella", 89, 12), ("Surdegslimpa", 68, 12),
    ("Rågbröd 800g", 62.5, 12), ("Pastasallad", 119, 12), ("Mineralvatten 33cl", 28, 12),
    ("Äppeljuice", 34, 12), ("Havregrynskaka", 27.5, 12), ("Wienerbröd", 36, 12), ("Croissant", 32, 12),
    ("Smörgåstårta bit", 98, 12),
)  # fmt: skip
CAFE_EXTRAS = (
    ("Kaffebönor 250g", 95, 12),
    ("Keramikmugg", 169, 25),
    ("Papperskasse", 5, 25),
    ("Tygkasse", 79, 25),
)


def cafe(rng: random.Random, index: int) -> Result:
    """Order number and eat-in or take-away; short item lines; the VAT after the payment."""
    slip = Slip(rng, (32, 38, 40, 42))
    shop = make_shop(rng, CAFE_NAMES[index])
    when = moment(rng, 7, 18)
    away = rng.random() < 0.5
    bought = choose(rng, CAFE_GOODS, pick(rng, [(1, 2), (2, 5), (3, 4), (4, 2), (5, 1)]), 0.25)
    if rng.random() < 0.2:
        bought += choose(rng, CAFE_EXTRAS, 1, 0)
    if when.date() >= FOOD_VAT_CUT:
        shelf = {name for name, _, _ in CAFE_EXTRAS}
        bought = [
            Line(
                item.name,
                item.qty,
                item.unit,
                6 if item.rate == 12 and (away or item.name in shelf) else item.rate,
            )
            for item in bought
        ]
    share = pick(rng, [(0, 85), (10, 11), (20, 4)])
    before = sum(item.gross for item in bought)
    if share:
        bought = [Line(x.name, x.qty, x.unit, x.rate, (x.full * share + 50) // 100) for x in bought]
    due = sum(item.gross for item in bought)
    paid = settle(rng, due, 0.14, 0.18)

    slip.head(shop.name)
    if shop.legal and rng.random() < 0.6:
        slip.head(shop.legal)
    slip.head(shop.street, f"{shop.postcode} {shop.town}")
    if rng.random() < 0.5:
        slip.head(pick(rng, [(f"Tel {shop.phone}", 2), (shop.phone, 1), (f"Tel: {shop.phone}", 2)]))
    org = pick(rng, [("Org.nr {}", 3), ("Org nr: {}", 3), ("Orgnr {}", 2), ("Org.nummer: {}", 1)]).format(
        shop.org
    )
    org_last = rng.random() < 0.3
    if not org_last:
        slip.head(org)
    slip.gap()
    place = pick(rng, [(("ÄTA HÄR", "TA MED"), 3), (("Sitta här", "Ta med"), 2), (("Äta här", "Hämta"), 2)])[
        away
    ]
    order = digits(rng, pick(rng, [(2, 3), (3, 2)]))
    if rng.random() < 0.6:
        slip.head(pick(rng, [(f"Order {order}", 2), (f"Ordernr: {order}", 2), (f"Ditt nummer: {order}", 1)]))
    if rng.random() < 0.65:
        slip.head(place)
    number = digits(rng, 5)
    stamp = f"{slip.day(when)} {slip.time(when)}"
    shape = rng.randrange(3)
    if shape == 0:
        slip.add(stamp, f"Kvitto {number}  Kassa {rng.randrange(1, 4)}")
    elif shape == 1:
        slip.row(f"Kvittonr: {number}", f"Kassa: {rng.randrange(1, 4)}")
        slip.add(f"Datum: {stamp}")
    else:
        slip.row(f"Kassa {rng.randrange(1, 3)} #{number}", stamp)
    slip.rule()
    currency_on_items = rng.random() < 0.15
    for item in bought:
        amount = slip.amt(item.full) + (" kr" if currency_on_items else "")
        if shape == 1:
            slip.row(f"{item.qty} st {item.name}", amount)
        elif shape == 2 and item.qty == 1:
            slip.row(item.name, amount)
        else:
            slip.row(f"{item.qty} x {item.name}" if shape == 2 else f"{item.qty} {item.name}", amount)
    if share:
        if rng.random() < 0.6:
            slip.row("Delsumma", slip.amt(before))
        reason = pick(
            rng, [("Rabatt", 2), ("Stammisrabatt", 1), ("Studentrabatt", 1), ("Personalrabatt", 0.5)]
        )
        slip.row(f"{reason} {share}%", slip.amt(due - before))
    slip.rule()
    label = pick(
        rng, [("Totalt", 6), ("Att betala", 5), ("Summa", 4), ("TOTALT", 3), ("Total", 3), ("SUMMA", 2)]
    )
    currency = pick(rng, [("", 5), ("label", 2), ("kr", 3), ("after", 1), ("before", 0.5)])
    sums_with_rounding(
        slip, paid, label, currency, "Delsumma", pick(rng, [("Öresavrundning", 3), ("Avrundning", 2)])
    )
    slip.gap()
    if paid.kind == "cash":
        cash_rows(
            slip, paid, pick(rng, [("Kontant", 4), ("Kontanter", 2)]), pick(rng, [("Växel", 2), ("Åter", 2)])
        )
    elif paid.kind == "mobile":
        slip.row("Swish", slip.amt(paid.total))
    else:
        slip.row(pick(rng, [("Kort", 5), ("Kortbetalning", 2), ("Betalkort", 1)]), slip.amt(paid.total))
        card_details(slip, paid.total, when, pick(rng, [("none", 3), ("short", 4), ("full", 2)]))
    slip.gap()
    sums = by_rate(bought)
    if rng.random() < 0.5:
        for rate, gross in sums.items():
            slip.row(f"{'Varav moms' if shape else 'Moms'} {rate}%", slip.amt(vat_of(gross, rate)))
    else:
        titles = {"r": "Moms%", "v": "Moms", "n": "Netto", "g": "Brutto"}
        vat_table(
            slip, sums, rng.choice(("rvng", "rnvg", "rnv")), titles, rng.choice(("{rate}%", "{rate},00"))
        )
    slip.gap()
    if org_last:
        slip.head(org)
    slip.head(control_unit(rng))
    if rng.random() < 0.3:
        slip.head("Öppet mån-fre 7-18", "lör-sön 9-17")
    if rng.random() < 0.2:
        slip.head("Var tionde kaffe bjuder vi på!", f"Du har nu {rng.randrange(1, 10)} stämplar")
    slip.head(
        *pick(
            rng,
            [
                (("Tack för besöket!",), 4),
                (("Tack och välkommen åter!",), 4),
                (("Ha en fin dag!",), 1),
                (("Gratis wifi: fikapaus", "Tack för att du fikar hos oss"), 1),
                ((shop.web,), 1),
            ],
        )
    )
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 2. Clothes shop
# ---------------------------------------------------------------------------------------------

CLOTHES_NAMES = (
    "Snöugglan Kläder AB", "Garderoben Narnika", "Kofta & Krage", "Trikåtrollet", "Modehuset Silverräven",
    "Spegelvända Plagg", "Lilla Luddet Barnkläder", "Herr Hattmans Ekipering", "Damernas Dimma",
    "Knappt & Nätt", "Ylle & Åska", "Sömmerskan i Månstrand", "Butik Papegojan", "Strumplandet Åttiosju",
    "Jeansgrottan Fabelköping", "Kappsäcken Mode", "Regnbågsboden", "Tyll och Tweed", "Blixtlåset Tänkeby",
    "Vantmakeriet", "Rock'n Kjol", "Linnéa Låtsas Design", "Fjäderlätt Friluft", "Skjortfabriken Nr 5",
    "Mössan Handels AB",
)  # fmt: skip
CLOTHES_GOODS = (
    ("T-shirt bomull", 149, 25), ("Skjorta Oxford", 499, 25), ("Jeans Slim", 799, 25),
    ("Stickad tröja", 599, 25), ("Klänning Viola", 699, 25), ("Kjol plisserad", 449, 25),
    ("Strumpor 3-pack", 129, 25), ("Halsduk ull", 349, 25), ("Regnjacka", 1299, 25),
    ("Vinterkappa", 2499, 25), ("Chinos", 649, 25), ("Boxer 2-pack", 199, 25), ("Bälte skinn", 399, 25),
    ("Linne ribbat", 99.5, 25), ("Kavaj", 1799, 25), ("Pyjamas", 399, 25), ("Barnoverall", 899, 25),
    ("Mössa merino", 249, 25), ("Blus viskos", 459, 25), ("Tights", 299, 25), ("Cardigan", 549, 25),
    ("Handskar läder", 499.5, 25),
)  # fmt: skip
COLOURS = ("Svart", "Vit", "Marin", "Grå", "Röd", "Beige", "Grön")


def clothes(rng: random.Random, index: int) -> Result:
    """Article numbers and sizes under each garment, discounts, a VAT table and a last return date."""
    slip = Slip(rng)
    shop = make_shop(rng, CLOTHES_NAMES[index])
    when = moment(rng, 10, 19)
    bought = []
    for item in choose(rng, CLOTHES_GOODS, pick(rng, [(1, 5), (2, 5), (3, 3), (4, 1)]), 0.08):
        share = pick(rng, [(0, 68), (20, 7), (30, 11), (40, 4), (50, 10)])
        bought.append(Line(item.name, item.qty, item.unit, item.rate, item.full * share // 100))
    subtotal = sum(item.gross for item in bought)
    member = rng.random() < 0.4
    club = subtotal // 10 if member and rng.random() < 0.4 else 0
    if rng.random() < 0.3:
        fee = ore(rng.choice((2, 5, 7)))
        bought.append(Line(rng.choice(("Papperskasse", "Bärkasse papper")), 1, fee, 25))
        subtotal += fee
    due = subtotal - club
    paid = settle(rng, due, 0.07, 0.1)

    company_first = bool(shop.legal) and rng.random() < 0.08
    vendor = shop.legal if company_first else shop.name
    slip.head(vendor)
    if company_first:
        slip.head(shop.name)
    slip.head(f"{shop.street}, {shop.postcode} {shop.town}")
    slip.head(f"{rng.choice(('Tel.', 'Telefon', 'Tel:'))} {shop.phone}")
    if shop.legal and not company_first:
        slip.head(f"{shop.legal}")
    slip.head(f"{rng.choice(('Org.nr:', 'Org.nr', 'Organisationsnr', 'Org.nr.'))} {shop.org}")
    if rng.random() < 0.25:
        slip.head(f"Momsreg.nr SE{shop.org.replace('-', '')}01")
    slip.gap()
    number = digits(rng, pick(rng, [(6, 3), (8, 1)]))
    till = rng.randrange(1, 5)
    seller = rng.randrange(10, 99)
    date_last = rng.random() < 0.25
    if rng.random() < 0.35:
        slip.head(rng.choice(("KVITTO", "Kassakvitto", "K V I T T O")))
    if not date_last:
        slip.row(slip.day(when), slip.time(when))
    slip.add(
        pick(
            rng,
            [
                (f"Kvittonr {number}  Kassa {till}  Säljare {seller}", 2),
                (f"Kassa: {till}  Kvitto: {number}", 2),
                (f"Kv.nr {number} / Kassa {till} / Exp {seller}", 1),
            ],
        )
    )
    slip.rule("=" if rng.random() < 0.3 else "-")
    code_first = rng.random() < 0.35
    discount_word = rng.choice(("Rabatt", "REA", "Prisnedsättning", "Kampanj"))
    for item in bought:
        code = digits(rng, 7)
        looks = f"Stl {rng.choice(('XS', 'S', 'M', 'L', 'XL', '38', '42'))} {rng.choice(COLOURS)}"
        if "kasse" in item.name:
            slip.row(item.name, slip.amt(item.full))
            continue
        if code_first:
            slip.row(f"{code} {item.name}", slip.amt(item.full))
            slip.add(f"  {looks}")
        else:
            slip.row(item.name, slip.amt(item.full))
            slip.add(f"  Art {code}  {looks}")
        if item.qty > 1:
            slip.add(f"  {item.qty} st à {slip.amt(item.unit)}")
        if item.off:
            slip.row(f"  {discount_word} {item.off * 100 // item.full}%", slip.amt(-item.off))
    slip.rule()
    saved = sum(item.off for item in bought) + club
    if club:
        slip.row(rng.choice(("Delsumma", "Summa varor")), slip.amt(subtotal))
        slip.row(rng.choice(("Medlemsrabatt 10%", "Klubbrabatt 10%")), slip.amt(-club))
    pieces = sum(item.qty for item in bought)
    if rng.random() < 0.4:
        slip.add(rng.choice((f"Antal artiklar: {pieces}", f"Antal varor {pieces}")))
    label = pick(
        rng,
        [
            ("Att betala", 6),
            ("Totalt", 5),
            ("TOTALT", 4),
            ("Summa", 2),
            ("ATT BETALA", 3),
            ("Total", 2),
            ("Totalsumma", 1),
            ("SUMMA ATT BETALA", 1),
        ],
    )
    currency = pick(rng, [("", 4), ("label", 4), ("before", 1), ("after", 2), ("kr", 1)])
    sums_with_rounding(
        slip, paid, label, currency, "Summa", pick(rng, [("Öresavrundning", 2), ("Avrundning", 2)])
    )
    if saved and rng.random() < 0.55:
        slip.row(rng.choice(("Du har sparat", "Total rabatt", "Varav rabatt")), slip.amt(saved))
    slip.gap()

    def vat() -> None:
        titles = pick(
            rng,
            [
                ({"r": "Moms%", "v": "Moms", "n": "Exkl.moms", "g": "Inkl.moms"}, 2),
                ({"r": "Moms", "v": "Belopp", "n": "Netto", "g": "Brutto"}, 2),
                ({"r": "Momssats", "v": "Moms", "n": "Underlag", "g": "Totalt"}, 1),
            ],
        )
        vat_table(
            slip,
            {25: due},
            rng.choice(("rnvg", "rvng", "rnv")),
            titles,
            rng.choice(("{rate}%", "{rate},00%")),
        )
        slip.gap()

    vat_first = rng.random() < 0.5
    if vat_first:
        vat()
    if paid.kind == "cash":
        given = pick(rng, [("Kontant", 3), ("KONTANT", 1), ("Betalt kontant", 1)])
        cash_rows(slip, paid, given, pick(rng, [("Tillbaka", 2), ("Åter", 2), ("Växel", 1)]))
    elif paid.kind == "mobile":
        slip.row(rng.choice(("Swish", "Betalt med Swish")), slip.amt(paid.total))
    else:
        rest = paid.total
        if due > 60000 and rng.random() < 0.15:
            gift = ore(rng.choice((100, 200, 300, 500)))
            rest -= gift
            slip.row("Presentkort", slip.amt(gift))
        slip.row(
            pick(rng, [("Kort", 3), ("Bankkort", 2), ("Kontokort", 1), ("Betalkort", 1)]), slip.amt(rest)
        )
        card_details(slip, rest, when, pick(rng, [("none", 2), ("short", 3), ("full", 4)]))
    slip.gap()
    if not vat_first:
        vat()
    if member:
        slip.add(f"{rng.choice(('Medlemsnr', 'Kundnr', 'Klubbmedlem'))}: {digits(rng, 7)}")
        points = due // 100
        slip.add(rng.choice((f"Poäng på detta köp: {points}", f"Intjänade poäng: {points}")))
    until = when.date() + timedelta(days=rng.choice((14, 30, 30, 30, 60)))
    days = (until - when.date()).days
    policy = pick(
        rng,
        [
            ((f"Öppet köp t.o.m. {slip.day(until)}", "mot uppvisande av kvitto"), 4),
            ((f"Öppet köp {days} dagar.", "Prislapp ska sitta kvar."), 3),
            ((f"Bytes senast {slip.day(until)}", "Rea-varor bytes ej"), 2),
            (("Spara kvittot vid byte eller", "reklamation."), 1),
        ],
    )
    slip.head(*policy)
    if date_last:
        slip.head(f"{slip.day(when)} {slip.time(when)}")
    slip.head(control_unit(rng))
    if rng.random() < 0.4:
        slip.head(shop.web)
    if rng.random() < 0.7:
        slip.head(
            rng.choice(
                ("Tack för ditt köp!", "Välkommen åter!", "Tack för besöket", "TACK OCH VÄLKOMMEN ÅTER")
            )
        )
    if rng.random() < 0.3:
        slip.head(f"*{digits(rng, 13)}*")
    return slip, vendor, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 3. Hairdresser
# ---------------------------------------------------------------------------------------------

HAIR_NAMES = (
    "Salong Snedlugg", "Hårmagikern", "Klipp & Klang", "Frisör Fantasia", "Lockarnas Hus",
    "Saxofonen Hårvård", "Barberare Skäggstubb", "Studio Hårstrå 1000", "Salong Näckens Lockar",
    "Kam & Kaos HB", "Den Glada Mittbenan", "Hårstudion i Trollvik", "Salong Luggslitet", "Page & Polisong",
    "Hår av Ödla", "Toppen Frisörer Lillhittan", "Virvelvinden Hår AB", "Salong Morgonrufs",
    "Schampo & Sagor", "Herrfrisör Hättan", "Salong Silkestråd", "Frisyrverkstan", "Papiljotten",
    "Slingor och Sånt", "Rufs Barbershop",
)  # fmt: skip
HAIR_WORK = (
    ("Klippning dam", 595, 25), ("Klippning herr", 445, 25), ("Klippning barn", 320, 25),
    ("Skäggtrimning", 250, 25), ("Klippning + skägg", 625, 25), ("Slingor halvt hår", 1250, 25),
    ("Slingor helt hår", 1695, 25), ("Helfärgning", 1150, 25), ("Toning", 650, 25),
    ("Tvätt och fön", 395, 25), ("Klippning lång", 695, 25), ("Balayage inkl. klippning", 2395, 25),
    ("Bryn och fransfärg", 290, 25), ("Uppsättning", 950, 25), ("Luggklippning", 120, 25),
    ("Pensionär herr", 380, 25),
)  # fmt: skip
HAIR_GOODS = (
    ("Schampo 250 ml", 229, 25), ("Balsam 200 ml", 239, 25), ("Hårvax", 189, 25),
    ("Hårspray 300 ml", 199, 25), ("Skäggolja", 179, 25), ("Inpackning", 295, 25), ("Paddelborste", 249, 25),
    ("Saltvattenspray", 215, 25),
)  # fmt: skip
STYLISTS = ("Vilja", "Tindra", "Folke", "Ylva", "Sixten", "Saga", "Loke", "Embla")


def hairdresser(rng: random.Random, index: int) -> Result:
    """A small shop's plain receipt: labelled facts, treatments by a named person, next visit."""
    slip = Slip(rng, (32, 36, 40, 42))
    shop = make_shop(rng, HAIR_NAMES[index])
    when = moment(rng, 9, 19, sundays=False)
    work = choose(rng, HAIR_WORK, pick(rng, [(1, 8), (2, 2)]), 0)
    goods = choose(rng, HAIR_GOODS, pick(rng, [(0, 6), (1, 3), (2, 1)]), 0.05)
    bought = work + goods
    before = sum(item.gross for item in bought)
    share = pick(rng, [(0, 83), (10, 11), (15, 4), (20, 2)])
    due = before - before * share // 100
    paid = settle(rng, due, 0.1, 0.32)
    person = rng.choice(STYLISTS)
    number = digits(rng, rng.choice((3, 4, 5)))

    title_first = rng.random() < 0.2
    if title_first:
        slip.head(rng.choice(("KVITTO", "Kvitto", "Kassakvitto")))
        slip.gap()
    slip.head(shop.name)
    facts_last = rng.random() < 0.45
    facts = [shop.street, f"{shop.postcode} {shop.town}", f"Tel: {shop.phone}"]
    if shop.legal:
        facts.insert(0, shop.legal)
    facts.append(f"{rng.choice(('Org.nr:', 'Org.nr', 'Org. nr:'))} {shop.org}")
    if rng.random() < 0.4:
        facts.append(rng.choice(("Godkänd för F-skatt", "Innehar F-skattsedel")))
    if not facts_last:
        slip.head(*facts)
    slip.gap()
    shape = rng.randrange(3)
    if shape == 0:
        slip.add(f"Datum: {slip.day(when)}", f"Tid: {slip.time(when)}", f"Kvittonummer: {number}")
        slip.add(f"Kassa: {rng.randrange(1, 3)}", f"Behandlare: {person}")
    elif shape == 1:
        slip.row(f"Kvitto nr {number}", f"{slip.day(when)} {when:%H:%M}")
        slip.row("Kassa 1", f"Du klipptes av {person}" if rng.random() < 0.3 else f"Frisör {person}")
    else:
        slip.row("Kvittonr", number)
        slip.row("Datum", slip.day(when))
        slip.row("Klockan", slip.time(when))
        slip.row("Kassa", rng.choice(("1", "2", "Reception")))
    slip.gap()
    unit = " kr" if rng.random() < 0.35 else ""
    if shape == 2:
        slip.add("Behandling")
    for item in work:
        slip.row(item.name if shape else f"1 {item.name}", slip.amt(item.full) + unit)
        if shape == 2 and rng.random() < 0.6:
            slip.add(f"  ({person}, {rng.choice((30, 45, 60, 90))} min)")
    if goods and shape == 2:
        slip.add("Produkter")
    for item in goods:
        many = f"{item.qty} " if shape == 0 or item.qty > 1 else ""
        slip.row(f"{many}{item.name}", slip.amt(item.full) + unit)
    if share:
        reason = rng.choice(("Rabatt", "Studentrabatt", "Ny kund", "Rabatt"))
        slip.row(f"{reason} {share}%" if shape else f"{reason} (-{share} %)", slip.amt(due - before) + unit)
    slip.rule(rng.choice("-_="))
    label = pick(
        rng,
        [
            ("Summa", 5),
            ("Att betala", 5),
            ("Totalt", 5),
            ("Totalt inkl. moms", 2),
            ("SUMMA", 2),
            ("Summa inkl moms", 1),
            ("Belopp", 1),
            ("Total", 1),
        ],
    )
    mark = ":" if rng.random() < 0.3 else ""
    currency = (
        "kr" if unit else pick(rng, [("", 4), ("kr", 2), ("after", 1), ("label", 1 if not mark else 0)])
    )
    sums_with_rounding(slip, paid, label + mark, currency, "Summa före avrundning", "Öresavrundning")
    vat = vat_of(due, 25)
    if rng.random() < 0.65:
        wording = pick(rng, [("Varav moms 25%", 4), ("Moms 25 %", 3), ("varav moms (25%)", 2)])
        slip.row(wording, slip.amt(vat) + unit)
        if rng.random() < 0.3:
            slip.row("Exkl. moms", slip.amt(due - vat) + unit)
    else:
        slip.row("Netto", slip.amt(due - vat) + unit)
        slip.row("Moms 25%", slip.amt(vat) + unit)
    slip.gap()
    way = {"cash": "Kontant", "mobile": "Swish", "card": pick(rng, [("Kort", 5), ("Kortbetalning", 2)])}[
        paid.kind
    ]
    if paid.kind == "cash":
        cash_rows(
            slip, paid, rng.choice(("Kontant", "Erhållet kontant")), rng.choice(("Åter", "Växel tillbaka"))
        )
    elif rng.random() < 0.5:
        slip.add(f"{rng.choice(('Betalsätt', 'Betalningssätt', 'Betalt med'))}: {way}")
    else:
        slip.row(way, slip.amt(paid.total) + unit)
    if paid.kind == "card":
        card_details(slip, paid.total, when, pick(rng, [("none", 5), ("short", 3), ("full", 1)]))
    slip.gap()
    if rng.random() < 0.3:
        visit = when + timedelta(days=7 * rng.randrange(4, 9))
        clock = f"{rng.randrange(9, 18)}:{rng.choice(('00', '15', '30', '45'))}"
        slip.head(rng.choice(("Din nästa tid:", "Nästa besök:")) + f" {slip.day(visit)} {clock}")
    if rng.random() < 0.3:
        slip.head(*rng.choice((("Avboka senast 24 timmar innan",), ("Boka nästa tid på", shop.web))))
    slip.head(
        rng.choice(
            ("Tack för besöket!", "Välkommen åter!", f"Tack! Hälsar {person}", "Tack och välkommen åter")
        )
    )
    if facts_last:
        slip.gap()
        slip.head(*facts)
    slip.head(control_unit(rng))
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 4. Kiosk
# ---------------------------------------------------------------------------------------------

KIOSK_NAMES = (
    "Kiosken Gråsparven", "Torgkiosken Fabelköping", "Tobak & Tidning Lyktan", "Godisgrottan Spelhörnan",
    "Hörnkiosken Tomteplan", "Svängens Kiosk", "Kiosk Tre Kråkor", "Stationskiosken Väderhult",
    "Närbutiken Humlan", "Glasskiosken Isbiten", "Lakritsluckan", "Kiosk 47:an", "Pärons Tobak",
    "Kvartersboden Nattlampan", "Strandkiosken Måsen", "Kioskbolaget Trollet HB", "Tidningsluckan",
    "Lilla Luckan Drömsala", "Korv-Kalles Kusin", "Busskurens Kiosk", "Tuggummiträdet", "Midnattskiosken",
    "Snabba Snoken", "Bryggans Kiosk & Glass", "Kioskhörnet Elva",
)  # fmt: skip
KIOSK_GOODS = (
    ("COLA ZERO 50CL", 24.9, 12), ("MINERALVATTEN CITRON", 19.9, 12), ("ENERGIDRYCK 25CL", 22.9, 12),
    ("CHOKLADKAKA 100G", 29.9, 12), ("LÖSGODIS", 38.45, 12), ("LÖSGODIS", 52.7, 12),
    ("TUGGUMMI MINT", 17.9, 12), ("CHIPS GRILL 175G", 34.9, 12), ("GLASSTRUT", 32, 12),
    ("KORV MED BRÖD", 35, 12), ("KAFFE STOR", 28, 12), ("BANAN", 7, 12), ("TÄNDARE", 20, 25),
    ("CIGARETTER 20-P", 79, 25), ("SNUS PORTION VIT", 57.9, 25), ("SNUS LÖS", 64.9, 25),
    ("KVÄLLSTIDNING", 35, 6), ("KORSORDSTIDNING", 59.9, 6), ("VECKOTIDNING", 49.9, 6),
    ("BATTERI AA 4-P", 49.9, 25), ("PAPPERSNÄSDUKAR", 12.9, 25), ("POCKETBOK", 79, 6), ("PARAPLY", 99, 25),
    ("LADDKABEL USB-C", 129, 25), ("MACKA OST SKINKA", 45, 12),
)  # fmt: skip
BOTTLES = {"COLA ZERO 50CL": 200, "MINERALVATTEN CITRON": 200, "ENERGIDRYCK 25CL": 200}


def kiosk(rng: random.Random, index: int) -> Result:
    """Short and compact: deposits, several VAT rates, often cash, and the date at the very end."""
    slip = Slip(rng, (30, 32, 36, 38))
    shop = make_shop(rng, KIOSK_NAMES[index])
    when = moment(rng, 6, 23)
    food = 6 if when.date() >= FOOD_VAT_CUT else 12
    bought = []
    for item in choose(rng, KIOSK_GOODS, pick(rng, [(1, 4), (2, 5), (3, 4), (4, 2), (5, 1)]), 0.15):
        rate = food if item.rate == 12 else item.rate
        off = 0
        if item.name == "CHOKLADKAKA 100G" and item.qty == 2:
            off = item.full - 5000
        bought.append(Line(item.name, item.qty, item.unit, rate, off))
        if item.name in BOTTLES:
            bought.append(Line("PANT", item.qty, BOTTLES[item.name], rate))
    capital = rng.random() < 0.65
    due = sum(item.gross for item in bought)
    paid = settle(rng, due, 0.3, 0.1)

    slip.head(shop.name)
    if shop.legal:
        slip.head(shop.legal)
    if rng.random() < 0.5:
        slip.head(f"{shop.street} {shop.town}")
    else:
        slip.head(shop.street, f"{shop.postcode} {shop.town.upper()}")
    slip.head(f"{rng.choice(('ORG.NR', 'Org.nr', 'Orgnr:', 'ORG NR:'))} {shop.org}")
    if rng.random() < 0.3:
        slip.head(f"TEL {shop.phone}")
    date_first = rng.random() < 0.35
    number = digits(rng, rng.choice((4, 5, 6)))
    clerk = rng.randrange(1, 9)
    till = f"{rng.choice(('KASSA', 'Kassa', 'KA'))} {rng.randrange(1, 3):02d}"
    if date_first:
        slip.add(f"{slip.day(when)} {slip.time(when)}", f"{till} NR {number}")
    slip.gap()
    tag_rate = rng.random() < 0.2
    for item in bought:
        name = item.name if capital else item.name.capitalize()
        tag = f" {chr(64 + [25, 12, 6].index(item.rate) + 1)}" if tag_rate else ""
        if item.qty > 1 and rng.random() < 0.5:
            slip.add(name)
            slip.row(f"  {item.qty} X {slip.amt(item.unit)}", slip.amt(item.full) + tag)
        elif item.qty > 1:
            slip.row(f"{item.qty} {name}", slip.amt(item.full) + tag)
        else:
            slip.row(name, slip.amt(item.full) + tag)
        if item.off:
            slip.row("  2 FÖR 50" if capital else "  2 för 50", slip.amt(-item.off) + tag)
    slip.rule()
    words = [("TOTALT", 5), ("SUMMA", 5), ("ATT BETALA", 3), ("TOTAL", 3), ("SUMMA SEK", 1), ("TOTALT KR", 1)]
    label = pick(rng, words)
    if not capital:
        label = label.capitalize().replace("sek", "SEK")
    currency = pick(
        rng, [("", 6), ("label", 2 if " " not in label else 0), ("kr", 1 if " " not in label else 0)]
    )
    before, word = ("DELSUMMA", "AVRUNDNING") if capital else ("Delsumma", "Öresavrundning")
    sums_with_rounding(slip, paid, label, currency, before, word)
    if paid.kind == "cash":
        given = pick(rng, [("KONTANT", 4), ("MOTTAGET", 1), ("KONTANTER", 1)])
        back = pick(rng, [("ÅTER", 3), ("TILLBAKA", 2), ("VÄXEL", 2)])
        cash_rows(slip, paid, *((given, back) if capital else (given.capitalize(), back.capitalize())))
    elif paid.kind == "mobile":
        slip.row("SWISH" if capital else "Swish", slip.amt(paid.total))
    else:
        slip.row("KORT" if capital else rng.choice(("Kort", "Bankkort")), slip.amt(paid.total))
        card_details(slip, paid.total, when, pick(rng, [("none", 4), ("short", 3), ("full", 2)]))
    slip.gap()
    sums = by_rate(bought)
    form = rng.randrange(3)
    if form == 0:
        titles = {"r": "MOMS%", "v": "MOMS", "n": "NETTO", "g": "BRUTTO"}
        vat_table(slip, sums, "rvn" if slip.width < 36 else "rvng", titles, "{rate}")
    elif form == 1:
        for rate, gross in sums.items():
            slip.row(f"MOMS {rate}%" if capital else f"Moms {rate}%", slip.amt(vat_of(gross, rate)))
    else:
        for rate, gross in sums.items():
            slip.add(f"{rate}% moms {slip.amt(vat_of(gross, rate))} av {slip.amt(gross)}")
    slip.gap()
    if any(item.name.startswith(("CIGARETTER", "SNUS")) for item in bought) and rng.random() < 0.5:
        slip.head("Ålder kontrollerad 18 år")
    if rng.random() < 0.75:
        slip.head(rng.choice(("TACK FÖR BESÖKET", "VÄLKOMMEN ÅTER", "Tack & hej!", "TACK! VÄLKOMMEN ÅTER!")))
    if rng.random() < 0.25:
        slip.head(rng.choice(("ÖPPET ALLA DAGAR 06-23", "Öppet 6-23 alla dagar")))
    slip.head(control_unit(rng))
    if not date_first:
        stamp = f"{slip.day(when)} {slip.time(when)}"
        shape = rng.randrange(3)
        if shape == 0:
            slip.add(f"{till} KVITTO {number}", stamp)
        elif shape == 1:
            slip.add(stamp, f"{till} KVITTONR {number} EXP {clerk}")
        else:
            slip.add(f"#{number} {till}", f"{stamp} EXP {clerk}")
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 5. Electronics
# ---------------------------------------------------------------------------------------------

ELECTRONICS_NAMES = (
    "Sladdlandet", "Volt & Vals Elektronik", "Pixelgrottan", "Glappkontakt AB", "Skärmhuset Norrfabel",
    "Datorhörnan Binärsson", "Ljud & Låtsas", "Teknikborgen", "Kilowatt-Kajsa", "Robotboden i Tänkeby",
    "Högtalarhallen", "Prylpalatset Månstrand", "Elektronikladan Gnistan", "Megabitarna",
    "Antennspecialisten Snurr", "Kameraskrinet", "Kretskortet Handel AB", "Spelkonsollen & Vänner",
    "Vitvaruvinden", "Batteriboden Plus Minus", "Mobilstallet", "Transistorn i Drömsala", "Skärmskrapan",
    "Tangent & Töcken", "Fjärrkontrollen HB",
)  # fmt: skip
ELECTRONICS_BIG = (
    ('TV 55" Nordlys Q55', 7990, 25), ("Laptop Granit 14 16GB/512GB", 10990, 25),
    ("Mobiltelefon Älv 9 128GB", 6495, 25), ("Surfplatta Skiffer 11", 4290, 25),
    ("Hörlurar Tyst Pro", 2499, 25), ("Robotdammsugare Dammråtta 3", 3990, 25),
    ("Soundbar Eko 300", 1995, 25), ("Skärm 27 tum QHD", 2790, 25), ("Kaffebryggare Morgon", 1190, 25),
    ("Systemkamera Blick M2", 12990, 25), ("Skrivare Bläckfisk 210", 899, 25),
    ("Trådlös router AX", 1149, 25), ("Smartklocka Puls 4", 1890, 25), ("Högtalare Mini BT", 599, 25),
    ("Tvättmaskin Virvel 8kg", 5490, 25),
)  # fmt: skip
ELECTRONICS_SMALL = (
    ("HDMI-kabel 2 m", 149, 25), ("USB-C laddare 30W", 249, 25), ("Skärmskydd härdat glas", 199, 25),
    ("Mobilskal silikon", 179, 25), ("Batteri AAA 10-pack", 79.9, 25), ("Trådlös mus", 299, 25),
    ("Minneskort 128GB", 199.9, 25), ("Grenuttag 6-vägs", 129, 25), ("Nätverkskabel 5 m", 99.9, 25),
    ("LED-lampa E27", 59.9, 25), ("Tangentbord", 449, 25),
)  # fmt: skip


def electronics(rng: random.Random, index: int) -> Result:
    """Wide and wordy: article and serial numbers, warranty, tax notes and sums above a thousand."""
    slip = Slip(rng, (42, 44, 48))
    shop = make_shop(rng, ELECTRONICS_NAMES[index])
    when = moment(rng, 10, 20)
    big = choose(rng, ELECTRONICS_BIG, pick(rng, [(0, 3), (1, 7), (2, 1)]), 0)
    small = choose(rng, ELECTRONICS_SMALL, rng.randrange(0 if big else 1, 3), 0.2)
    bought = []
    for item in big:
        cut = ore(rng.choice((100, 200, 300, 500))) if rng.random() < 0.3 and item.unit > 150000 else 0
        bought.append(Line(item.name, 1, item.unit, 25, cut))
    bought += small
    due = sum(item.gross for item in bought)
    paid = settle(rng, due, 0.05, 0.05)
    number = f"{rng.randrange(100, 999)}-{digits(rng, 6)}"
    till, seller = rng.randrange(1, 9), rng.randrange(100, 999)

    slip.head(shop.name)
    if shop.legal:
        slip.head(f"{shop.legal}, org.nr {shop.org}")
    else:
        slip.head(f"Organisationsnummer {shop.org}")
    slip.head(shop.street, f"{shop.postcode} {shop.town}")
    slip.head(f"Kundtjänst: {shop.phone}", shop.web)
    slip.rule("=")
    shape = rng.randrange(3)
    if shape == 0:
        slip.row("Kvittonummer:", number)
        slip.row("Köpdatum:", f"{slip.day(when)} {slip.time(when)}")
        slip.row("Kassa / Säljare:", f"{till} / {seller}")
    elif shape == 1:
        slip.row(f"Kvitto: {number}", f"Kassa: {till}")
        slip.row(f"Datum: {slip.day(when)}", f"Tid: {slip.time(when)}")
        slip.add(f"Du fick hjälp av: {seller}")
    else:
        slip.add(
            "KASSAKVITTO / GARANTIBEVIS",
            f"{slip.day(when)} {slip.time(when)}  K{till}  S{seller}  Nr {number}",
        )
    if rng.random() < 0.3:
        slip.add(f"Kundnummer: {digits(rng, 8)}")
    slip.rule("=")
    if shape != 2:
        slip.row(rng.choice(("Artikel", "Benämning")), rng.choice(("Belopp", "Summa", "Pris")))
        slip.rule()
    for item in bought:
        slip.row(item.name, slip.amt(item.full))
        if item.qty > 1 or shape == 0:
            slip.add(f"  Art.nr {digits(rng, 6)}  {item.qty} st x {slip.amt(item.unit)}")
        else:
            slip.add(f"  Art.nr {digits(rng, 6)}")
        if item.unit > 100000:
            slip.add(f"  {rng.choice(('Serienr', 'S/N', 'SN:'))} {rng.choice('ABCDEFGH')}{digits(rng, 10)}")
        if item.off:
            slip.row(f"  {rng.choice(('Kampanjrabatt', 'Rabatt', 'Prisavdrag'))}", slip.amt(-item.off))
    slip.rule()
    label = pick(
        rng,
        [
            ("Totalt", 4),
            ("Att betala", 5),
            ("TOTALT ATT BETALA", 2),
            ("Totalbelopp", 2),
            ("SUMMA", 2),
            ("Totalt inkl. moms", 2),
            ("Summa att betala", 2),
        ],
    )
    currency = pick(rng, [("", 3), ("label", 3), ("after", 2), ("kr", 2), ("before", 1)])
    before_total = rng.random() < 0.35
    vat = vat_of(due, 25)
    if before_total:
        slip.row(rng.choice(("Summa exkl. moms", "Belopp exkl. moms")), slip.amt(due - vat))
        slip.row("Moms 25%", slip.amt(vat))
    sums_with_rounding(slip, paid, label, currency, "Summa inkl. moms", "Öresavrundning")
    if not before_total:
        if rng.random() < 0.5:
            slip.row(rng.choice(("Varav moms 25%", "varav moms 25,00 %")), slip.amt(vat))
        else:
            titles = {"r": "Moms", "v": "Momsbel.", "n": "Netto", "g": "Brutto"}
            vat_table(slip, {25: due}, rng.choice(("rnvg", "rgnv")), titles, "{rate},0%")
    if big and rng.random() < 0.45:
        tax = sum(item.unit * rng.randrange(2, 8) // 100 for item in big)
        slip.row(rng.choice(("Varav kemikalieskatt", "Kemikalieskatt ingår med")), slip.amt(tax))
    saved = sum(item.off for item in bought)
    if saved and rng.random() < 0.6:
        slip.row("Du sparade idag", slip.amt(saved))
    slip.gap()
    slip.add(rng.choice(("BETALNING", "Betalningssätt", "Betalat med:")))
    if paid.kind == "cash":
        cash_rows(slip, paid, "Kontanter", "Växel tillbaka")
    elif paid.kind == "mobile":
        slip.row("Swish", slip.amt(paid.total))
    else:
        rest = paid.total
        if due > 100000 and rng.random() < 0.08:
            slip.row("Presentkort", slip.amt(50000))
            rest -= 50000
        slip.row(rng.choice(("Kort", "Kortbetalning", "Bank-/kreditkort")), slip.amt(rest))
        card_details(slip, rest, when, pick(rng, [("none", 1), ("short", 3), ("full", 5)]))
    slip.gap()
    if rng.random() < 0.65:
        back = when.date() + timedelta(days=rng.choice((14, 30, 50)))
        policy = rng.choice(("Öppet köp till och med", "Öppet köp t.o.m.", "Returneras senast"))
        slip.head(f"{policy} {slip.day(back)}")
        slip.head("Varan ska vara oanvänd och i originalskick.")
    if big and rng.random() < 0.5:
        years = rng.choice((1, 2, 3))
        ends = when.date().replace(day=min(when.day, 28), year=when.year + years)
        slip.head(rng.choice((f"Garanti {years} år", f"Garanti till {slip.day(ends)}")))
    if rng.random() < 0.5:
        slip.head("Reklamationsrätt 3 år enligt", "konsumentköplagen")
    else:
        slip.head("Kvittot gäller som garantibevis")
    if rng.random() < 0.5:
        slip.head("Öppettider: Mån-Fre 10-20 Lör-Sön 10-18"[: slip.width])
    slip.head(control_unit(rng))
    if rng.random() < 0.5:
        slip.head(f"{digits(rng, 18)}")
    slip.head(rng.choice(("Tack för att du handlar hos oss!", "Tack för ditt köp!", "Välkommen åter")))
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 6. Train or bus ticket
# ---------------------------------------------------------------------------------------------

TRAVEL_NAMES = (
    "Fabelbanan", "Trollskogens Buss AB", "Dimtåget", "Norrfabels Lokaltrafik", "Sagolinjen",
    "Månstrands Trafik AB", "Snigelexpressen", "Tåg i Tänkeby", "Väderhultsbussarna", "Kråkbanan AB",
    "Drömtrafiken", "Blåbärslinjen", "Älvkusten Resor", "Smalspåret Lillhittan", "Pilbussarna HB",
    "Järnvägen Gråben", "Påhittsunds Båt & Buss", "Stjärntrafik", "Lyktans Nattbuss", "Mossebanan",
    "Silverspåret AB", "Bussbolaget Tranan", "Långsamma Linjen", "Kustpilen Fantasi", "Regionresan Fabel",
)  # fmt: skip
STOPS = (
    "Sagostad C", "Fabelköping C", "Drömsala", "Norrfabel", "Tänkeby", "Lillhittan", "Väderhult",
    "Påhittsund", "Trollvik", "Månstrand",
)  # fmt: skip


def ticket(rng: random.Random, index: int) -> Result:
    """A ticket that is also the receipt: the journey first, with its own dates, then the price."""
    slip = Slip(rng, (32, 38, 40, 42))
    shop = make_shop(rng, TRAVEL_NAMES[index])
    when = moment(rng, 5, 23)
    kind = pick(rng, [("single", 5), ("return", 3), ("period", 3)])
    start, goal = rng.sample(STOPS, 2)
    local = rng.random() < 0.4
    ahead = 0 if local else pick(rng, [(0, 3), (1, 2), (rng.randrange(2, 45), 5)])
    leave = datetime(when.year, when.month, when.day, 5) + timedelta(
        days=ahead, minutes=rng.randrange(19 * 60)
    )
    if leave < when:
        leave = when + timedelta(minutes=rng.randrange(6, 55))
    if kind == "period":
        days, price = rng.choice(((30, 795), (30, 1040), (90, 2290), (7, 345), (365, 8940)))
        first = when.date() + timedelta(days=rng.choice((0, 0, 1, 3)))
        zone = rng.choice(("Zon AB", "Hela länet", "Tätort"))
        bought = [Line(f"Periodbiljett {days} dagar", 1, ore(price), 6)]
    else:
        fare = (
            rng.choice((32, 39, 43, 54.50, 68))
            if local
            else rng.randrange(95, 795, 5) - rng.choice((0, 0, 0.5))
        )
        fare = ore(fare) * (2 if kind == "return" else 1)
        adults = pick(rng, [(1, 7), (2, 3)])
        bought = [Line(rng.choice(("Vuxen", "Vuxen 26-64 år")), adults, fare, 6)]
        if rng.random() < 0.3:
            other = rng.choice(("Ungdom 7-19 år", "Student", "Pensionär"))
            bought.append(Line(other, pick(rng, [(1, 3), (2, 1)]), fare * 7 // 1000 * 100, 6))
        if not local and rng.random() < 0.25:
            bought.append(Line("Platsbiljett", adults, ore(35), 6))
        if not local and rng.random() < 0.15:
            bought.append(Line("Cykel", 1, ore(75), 6))
    due = sum(item.gross for item in bought)
    paid = settle(rng, due, 0.07, 0.12)
    where = pick(rng, [("Biljettautomat", 3), ("Automat", 2), ("Resecentrum kassa", 2), ("Buss", 1)])
    machine = rng.randrange(100, 999)

    slip.head(shop.name)
    if rng.random() < 0.5:
        slip.head(rng.choice(("BILJETT OCH KVITTO", "BILJETT / KVITTO", "Biljett", "Resebevis och kvitto")))
    seller_first = rng.random() < 0.45
    seller = [shop.legal] if shop.legal else []
    seller += [rng.choice((f"Org.nr {shop.org}", f"Org.nr: {shop.org}"))]
    seller += [f"{shop.street}, {shop.postcode} {shop.town}"]
    stamp = f"{slip.day(when)} {slip.time(when)}"
    sold = [
        rng.choice(("Köpt", "Köpt:", "Utfärdad", "Inköpsdatum:", "Köpdatum")) + f" {stamp}",
        f"{where} {machine}",
        f"{rng.choice(('Kvittonr', 'Kvitto nr', 'Löpnr'))} {digits(rng, 7)}",
    ]
    if seller_first:
        slip.head(*seller)
        slip.gap()
        slip.add(*sold)
    slip.rule(rng.choice("-="))
    if kind == "period":
        last = first + timedelta(days=days - 1)
        slip.add(f"PERIODBILJETT {days} DAGAR", zone)
        if rng.random() < 0.5:
            slip.add(f"Giltig fr.o.m. {slip.day(first)}", f"Giltig t.o.m. {slip.day(last)}")
        else:
            slip.row("Gäller från", slip.day(first))
            slip.row("Gäller till", f"{slip.day(last)} 23:59")
    else:
        trip = "ENKEL RESA" if kind == "single" else "TUR OCH RETUR"
        slip.add(trip)
        if rng.random() < 0.5:
            slip.add(f"{start} - {goal}")
        else:
            slip.add(f"Från: {start}", f"Till: {goal}")
        slip.add(f"{rng.choice(('Avresa', 'Avgång', 'Utresa'))} {slip.day(leave)} {leave:%H:%M}")
        if not local and rng.random() < 0.6:
            vehicle = (
                f"Tåg {rng.randrange(100, 999)}" if rng.random() < 0.6 else f"Linje {rng.randrange(1, 90)}"
            )
            slip.add(f"{vehicle}  Vagn {rng.randrange(1, 9)}  Plats {rng.randrange(1, 80)}")
        if kind == "return":
            home = leave + timedelta(days=rng.randrange(0, 9), hours=5)
            slip.add(f"{rng.choice(('Återresa', 'Hemresa'))} {slip.day(home)} {home:%H:%M}")
        elif local:
            slip.add(f"Giltig till {leave + timedelta(minutes=90):%H:%M}")
    slip.rule()
    unit = " kr" if rng.random() < 0.3 else ""
    for item in bought:
        slip.row(f"{item.qty} {item.name}", slip.amt(item.full) + unit)
    label = pick(
        rng,
        [
            ("Totalt", 4),
            ("Pris", 3),
            ("Att betala", 3),
            ("Totalpris", 2),
            ("Summa", 2),
            ("TOTALT", 1),
            ("Betalt belopp", 1),
            ("Pris inkl. moms", 1),
        ],
    )
    currency = "kr" if unit else pick(rng, [("", 2), ("after", 3), ("before", 2), ("label", 1), ("kr", 2)])
    sums_with_rounding(slip, paid, label, currency, "Biljettpris", "Avrundning")
    vat = vat_of(due, 6)
    wording = pick(rng, [("varav moms 6%", 4), ("Moms 6 %", 3), ("Varav moms (6%)", 2)])
    if rng.random() < 0.3:
        slip.add(f"{wording} {slip.amt(vat)} {'kr' if unit else 'SEK'}")
    else:
        slip.row(wording, slip.amt(vat) + unit)
    if rng.random() < 0.25:
        slip.row("Netto", slip.amt(due - vat) + unit)
    slip.gap()
    if paid.kind == "cash":
        cash_rows(slip, paid, rng.choice(("Kontant", "Inbetalt")), rng.choice(("Växel", "Åter")))
    elif paid.kind == "mobile":
        slip.add(rng.choice(("Betalt med Swish", "Betalsätt: Swish")))
    else:
        slip.add(rng.choice(("Betalt med kort", "Betalsätt: Kort", "Kortköp")))
        card_details(slip, paid.total, when, pick(rng, [("none", 2), ("short", 5), ("full", 2)]))
    slip.gap()
    if not seller_first:
        slip.add(*sold)
        slip.head(*seller)
    if rng.random() < 0.5:
        code = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVXYZ") for _ in range(3)) + digits(rng, 4)
        slip.add(f"{rng.choice(('Bokningsnr', 'Bokning', 'Biljettnr'))}: {code}")
    slip.head(control_unit(rng))
    if rng.random() < 0.7:
        slip.head(
            *pick(
                rng,
                [
                    (("Biljetten är personlig och", "återlöses ej"), 2),
                    (("Visa biljetten vid kontroll",), 3),
                    ((f"Frågor? Ring {shop.phone}",), 2),
                    (("Trevlig resa!",), 4),
                ],
            )
        )
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 7. Museum
# ---------------------------------------------------------------------------------------------

MUSEUM_NAMES = (
    "Museet för Borttappade Vantar", "Trollmuseet", "Månstrands Sjöfartsmuseum", "Dimmornas Hus",
    "Konsthall Kråkan", "Knappmuseet i Tänkeby", "Stiftelsen Sagoslottet", "Paraplymuseet",
    "Fabelköpings Stadsmuseum", "Museum Halva Månen", "Molnobservatoriet", "Leksaksmuseet Trähästen",
    "Drakmuseet Norrfabel", "Ljudmuseet Ekot", "Gruvmuseet Lillhittan", "Tekniska Tornet Drömsala",
    "Silhuettmuseet", "Glasblåsarmuseet Bubblan", "Sagostads Konstmuseum", "Tidsmaskinen Museum AB",
    "Fjärilshuset Fladder", "Spökslottet Suckarö", "Kartmuseet Vilse", "Väderhults Hembygdsmuseum",
    "Nyckelmuseet",
)  # fmt: skip
MUSEUM_ENTRY = (
    ("Entré vuxen", 160, 6), ("Entré student", 120, 6), ("Entré pensionär", 130, 6), ("Entré ungdom", 80, 6),
    ("Familjebiljett", 390, 6), ("Årskort", 395, 6), ("Guidad visning", 60, 6),
)  # fmt: skip
MUSEUM_SHOP = (
    ("Utställningskatalog", 295, 6), ("Vykort", 15, 25), ("Affisch 50x70", 249, 25), ("Barnbok", 159, 6),
    ("Kylskåpsmagnet", 59, 25), ("Tygkasse", 129, 25), ("Anteckningsbok", 119.5, 25),
    ("Pussel 500 bitar", 229, 25), ("Mugg", 149, 25), ("Fika kaffe + bulle", 69, 12),
    ("Dagens soppa", 125, 12), ("Audioguide", 40, 25), ("Silkesscarf", 895, 25),
)  # fmt: skip


def museum(rng: random.Random, index: int) -> Result:
    """Columns for number, price and sum; three VAT rates; half of them also in English."""
    slip = Slip(rng, (40, 42, 44, 48))
    shop = make_shop(rng, MUSEUM_NAMES[index])
    when = moment(rng, 10, 18)
    english = rng.random() < 0.45
    where = pick(rng, [("Entré", 6), ("Museibutik", 3), ("Museibutiken", 1)])
    if where == "Entré":
        bought = choose(rng, MUSEUM_ENTRY, pick(rng, [(1, 4), (2, 4), (3, 1)]), 0.55)
        bought += choose(rng, MUSEUM_SHOP, pick(rng, [(0, 6), (1, 3), (2, 1)]), 0.1)
    else:
        bought = choose(rng, MUSEUM_SHOP, pick(rng, [(1, 3), (2, 4), (3, 3), (4, 1)]), 0.25)
    member = rng.random() < 0.18 and where != "Entré"
    if member:
        bought = [Line(x.name, x.qty, x.unit, x.rate, x.full // 10) for x in bought]
    due = sum(item.gross for item in bought)
    paid = settle(rng, due, 0.09, 0.11)

    if rng.random() < 0.15:
        slip.head("Välkommen till" + (" / Welcome to" if english else ""))
    slip.head(shop.name)
    if shop.legal and rng.random() < 0.5:
        slip.head(f"Drivs av {shop.legal}")
    slip.head(f"{shop.street}, {shop.town}")
    slip.head(f"Org.nr {shop.org}  Tel {shop.phone}" if rng.random() < 0.4 else f"Org.nr: {shop.org}")
    slip.gap()
    number = digits(rng, 5)
    shape = rng.randrange(2)
    if shape == 0:
        slip.row(where, f"{'Kvitto/Receipt' if english else 'Kvitto'} {number}")
        slip.row(f"Kassa {rng.randrange(1, 4)}", f"{slip.day(when)} {slip.time(when)}")
    else:
        word = "Datum/Date" if english else "Datum"
        slip.add(f"{word}: {slip.day(when)} {slip.time(when)}")
        slip.add(f"{'Kvittonr/Receipt no' if english else 'Kvittonr'}: {number}")
        slip.add(f"Kassa: {where} {rng.randrange(1, 4)}")
    slip.gap()
    columns = rng.random() < 0.7
    wide = slip.width - 24

    def cells(name: str, qty: str, price: str, total: str) -> str:
        return name[:wide].ljust(wide) + qty.rjust(4) + price.rjust(10) + total.rjust(10)

    if columns:
        slip.add(cells("Artikel" if not english else "Artikel/Item", "Ant", "Pris", "Summa"))
        slip.rule()
        for item in bought:
            slip.add(cells(item.name, str(item.qty), slip.amt(item.unit), slip.amt(item.full)))
    else:
        for item in bought:
            slip.row(f"{item.qty} x {item.name} à {slip.amt(item.unit)}", slip.amt(item.full))
    if member:
        full = sum(item.full for item in bought)
        slip.row("Summa före rabatt", slip.amt(full))
        slip.row(rng.choice(("Museivän 10%", "Rabatt årskort 10%")), slip.amt(due - full))
    slip.rule()
    label = pick(rng, [("Totalt", 5), ("Att betala", 4), ("Summa", 3), ("TOTALT", 2), ("Total", 2)])
    if english:
        label = {
            "Totalt": "Totalt / Total",
            "Att betala": "Att betala / To pay",
            "Summa": "Summa / Total",
            "TOTALT": "TOTALT / TOTAL",
            "Total": "Total",
        }[label]
    currency = pick(rng, [("", 3), ("label", 2), ("after", 3), ("before", 2), ("kr", 0 if english else 3)])
    sums_with_rounding(slip, paid, label, currency, "Delsumma", "Avrundning" if english else "Öresavrundning")
    slip.gap()

    def payment() -> None:
        if paid.kind == "cash":
            both = ("Kontant / Cash", "Växel / Change") if english else ("Kontant", "Växel")
            cash_rows(slip, paid, *both)
        elif paid.kind == "mobile":
            slip.row("Swish", slip.amt(paid.total))
        else:
            slip.row(
                "Kort / Card" if english else rng.choice(("Kort", "Kortbetalning")), slip.amt(paid.total)
            )
            card_details(slip, paid.total, when, pick(rng, [("none", 3), ("short", 4), ("full", 2)]))
        slip.gap()

    vat_last = rng.random() < 0.6
    if vat_last:
        payment()
    titles = {"r": "Moms/VAT" if english else "Moms", "v": "Moms", "n": "Netto/Net" if english else "Netto"}
    titles["g"] = "Totalt" if not english else "Brutto"
    sums = by_rate(bought)
    vat_table(slip, sums, rng.choice(("rnvg", "rnv", "rvng")), titles, rng.choice(("{rate}%", "{rate} %")))
    if len(sums) > 1 and rng.random() < 0.5:
        slip.row("Summa moms", slip.amt(sum(vat_of(gross, rate) for rate, gross in sums.items())))
    slip.gap()
    if not vat_last:
        payment()
    if any(item.name == "Årskort" for item in bought):
        ends = when.date() + timedelta(days=364)
        slip.head(f"Årskort giltigt t.o.m. {slip.day(ends)}")
    elif where == "Entré":
        slip.head(
            rng.choice(
                ("Biljetten gäller hela dagen", "Gäller endast inköpsdagen", "Spara biljetten under besöket")
            )
        )
    if rng.random() < 0.4:
        slip.head(rng.choice(("Öppet tis-sön 11-17", "Öppet alla dagar 10-18", "Måndagar stängt")))
    if rng.random() < 0.25:
        opening = when.date() + timedelta(days=rng.randrange(20, 90))
        slip.head("Ny utställning öppnar", f"{opening.day} {MONTHS[opening.month - 1]}!")
    if where != "Entré" and rng.random() < 0.4:
        slip.head("Bytesrätt 14 dagar mot kvitto")
    slip.head(control_unit(rng))
    slip.head("Tack för besöket! / Thank you!" if english else rng.choice(("Tack för ditt besök!", shop.web)))
    return slip, shop.name, when.date(), paid.total


# ---------------------------------------------------------------------------------------------
# 8. Bicycle workshop
# ---------------------------------------------------------------------------------------------

BIKE_NAMES = (
    "Kedjehoppets Cykelverkstad", "Punka & Son", "Cykeldoktor Ekerspik", "Pedalpiraterna", "Tramp i Trollvik",
    "Velocipedverkstan Sagostad", "Styret Cykel AB", "Hjulmakarn Snurre", "Vinglans Cykelservice",
    "Cykelstallet Åsnan", "Ringklockan Cykel & Service", "Två Hjul i Fabelköping", "Växelhuset HB",
    "Slanglöst AB", "Bromsklossen", "Cykelsmedjan Rosten", "Tandemteamet", "Ekerhjulet Månstrand",
    "Oljekannan Verkstad", "Sadelmakarens Cyklar", "Navet Norrfabel", "Fälgen & Vännerna",
    "Cykelkliniken Medvind", "Pumphuset Drömsala", "Verkstad Uppförsbacken",
)  # fmt: skip
BIKE_WORK = (
    ("Grundservice", 695, 25), ("Stor service", 1295, 25), ("Punktering bak", 295, 25),
    ("Punktering fram", 245, 25), ("Byte kedja", 200, 25), ("Justering växlar", 249, 25),
    ("Rikta hjul", 349, 25), ("Byte bromsbelägg", 220, 25), ("Elcykel felsökning", 495, 25),
    ("Montering barnstol", 150, 25), ("Byte vevlager", 450, 25),
)  # fmt: skip
BIKE_PARTS = (
    ("Slang 28 tum", 99, 25), ("Däck 700x35C", 329, 25), ("Kedja 8-delad", 279, 25),
    ("Bromsbelägg par", 149, 25), ("Kassett 8-delad", 399, 25), ("Växelvajer", 59.5, 25),
    ("Pedaler", 299, 25), ("Bakljus LED", 189.9, 25), ("Kedjeolja", 129, 25),
    ("Lås godkänt klass 3", 699, 25), ("Vevlager", 349, 25), ("Handtag par", 159, 25),
    ("Batteri elcykel 400Wh", 5490, 25), ("Hjälm vuxen", 599.9, 25),
)  # fmt: skip


def workshop(rng: random.Random, index: int) -> Result:
    """A paid work order: work and parts with a sum each, net and VAT before the sum to pay."""
    slip = Slip(rng, (40, 42, 46, 48))
    shop = make_shop(rng, BIKE_NAMES[index])
    when = moment(rng, 9, 18, sundays=False)
    work = choose(rng, BIKE_WORK, pick(rng, [(1, 6), (2, 4), (3, 1)]), 0)
    parts = choose(rng, BIKE_PARTS, pick(rng, [(0, 1), (1, 4), (2, 4), (3, 2)]), 0.15)
    hourly = rng.random() < 0.2
    if hourly:
        # Four quarters of an hour are printed as 1,0.
        quarters = rng.randrange(2, 11)
        rate = rng.choice((640, 720, 760))
        work.append(Line("Arbetstid", quarters, ore(rate) // 4, 25))
    before = sum(item.gross for item in work + parts)
    cut = (before + 5) // 10 if rng.random() < 0.14 else 0
    due = before - cut
    paid = settle(rng, due, 0.08, 0.25)
    order = digits(rng, 5)
    left_in = when.date() - timedelta(days=rng.randrange(1, 15))

    slip.head(shop.name)
    if shop.legal:
        slip.head(shop.legal)
    slip.head(shop.street, f"{shop.postcode} {shop.town}")
    details_last = rng.random() < 0.4
    details = [
        f"Tel {shop.phone}",
        f"Org.nr {shop.org}",
        rng.choice(("Godkänd för F-skatt", "Innehar F-skatt")),
    ]
    if not details_last:
        slip.head(*details)
    slip.gap()
    shape = rng.randrange(3)
    number = digits(rng, 4)
    if shape == 0:
        slip.add(f"KVITTO nr {number}", f"Arbetsorder: {order}")
        slip.add(f"Inlämnad: {slip.day(left_in)}", f"Utlämnad/betald: {slip.day(when)} {slip.time(when)}")
        slip.add("Kassa: 1")
    elif shape == 1:
        slip.row(f"Kvitto {number}", f"Kassa {rng.randrange(1, 3)}")
        slip.row("Datum", f"{slip.day(when)} {slip.time(when)}")
        slip.row("Avser arbetsorder", order)
    else:
        slip.add(f"{slip.day(when)} {slip.time(when)}  Kvittonr {number}  Ka 1")
        slip.add(f"Order {order}, inlämnad {show_date(left_in, 'iso')}")
    if rng.random() < 0.6:
        bike = rng.choice(
            ("Damcykel 28 tum", "Mountainbike", "Elcykel", "Racer", "Barncykel 20 tum", "Lådcykel")
        )
        slip.add(f"{rng.choice(('Cykel', 'Avser'))}: {bike} {rng.choice(COLOURS).lower()}")
    grouped = rng.random() < 0.65 and bool(parts)
    slip.gap()

    def part(title: str, lines: list[Line], sum_label: str) -> None:
        if grouped:
            slip.add(title)
        for item in lines:
            if item.name == "Arbetstid":
                whole, rest = divmod(item.qty, 4)
                hours = f"{whole},{rest * 25:02d}"
                slip.row(f"Arbetstid {hours} tim à {slip.amt(item.unit * 4)}", slip.amt(item.full))
            elif item.qty > 1:
                slip.row(f"{item.name}  {item.qty} st à {slip.amt(item.unit)}", slip.amt(item.full))
            else:
                slip.row(item.name, slip.amt(item.full))
        if grouped:
            slip.row(sum_label, slip.amt(sum(item.gross for item in lines)))
            slip.gap()

    names = rng.choice((("ARBETE", "MATERIAL"), ("Arbete", "Reservdelar"), ("Utfört arbete", "Delar")))
    part(names[0], work, f"Summa {names[0].lower()}" if names[0] != "Utfört arbete" else "Summa arbete")
    part(names[1], parts, f"Summa {names[1].lower()}")
    if cut:
        slip.row(rng.choice(("Rabatt 10%", "Avgår rabatt", "Medlem cykelklubb")), slip.amt(-cut))
    slip.rule(rng.choice("-="))
    vat = vat_of(due, 25)
    label = pick(
        rng,
        [
            ("Att betala", 6),
            ("Totalt", 3),
            ("Summa att betala", 2),
            ("ATT BETALA", 2),
            ("Totalt inkl. moms", 2),
            ("Summa inkl. moms", 2),
            ("Slutsumma", 1),
            ("SUMMA", 1),
        ],
    )
    currency = pick(rng, [("", 4), ("kr", 4), ("after", 1), ("label", 2)])
    net_first = rng.random() < 0.65
    if net_first:
        slip.row(rng.choice(("Summa exkl. moms", "Netto", "Belopp exkl. moms")), slip.amt(due - vat))
        slip.row(rng.choice(("Moms 25%", "Moms 25,00 %", "Moms (25 %)")), slip.amt(vat))
    sums_with_rounding(slip, paid, label, currency, "Summa", "Öresavrundning")
    if not net_first:
        slip.row(rng.choice(("Varav moms 25%", "Moms 25% ingår med")), slip.amt(vat))
    slip.gap()
    if paid.kind == "cash":
        cash_rows(slip, paid, rng.choice(("Kontant", "Betalt kontant")), rng.choice(("Åter", "Tillbaka")))
    elif paid.kind == "mobile":
        if rng.random() < 0.5:
            slip.row("Swish", slip.amt(paid.total))
        else:
            slip.add(f"Betalt med Swish {slip.day(when)}")
    else:
        if rng.random() < 0.6:
            slip.row(rng.choice(("Kort", "Betalt med kort")), slip.amt(paid.total))
        else:
            slip.add("Betalsätt: kort")
        card_details(slip, paid.total, when, pick(rng, [("none", 4), ("short", 3), ("full", 2)]))
    slip.gap()
    if rng.random() < 0.5:
        slip.add(
            *pick(
                rng,
                [
                    ((f"Garanti på utfört arbete: {rng.choice((3, 6))} mån",), 3),
                    (("Efterdra ekrar och skruvar efter 10 mil.",), 1),
                    ((f"Nästa service: {MONTHS[rng.randrange(12)]} {when.year + 1}",), 2),
                    (("Cyklar som ej hämtas inom 3 månader säljs",), 1),
                ],
            )
        )
    if rng.random() < 0.35:
        slip.head("Mån-fre 9-18  Lör 10-14")
    if details_last:
        slip.head(*details)
    slip.head(control_unit(rng))
    slip.head(rng.choice(("Trampa lugnt!", "Tack för förtroendet!", "Välkommen åter!", "Tack!")))
    return slip, shop.name, when.date(), paid.total


LAYOUTS: dict[str, Callable[[random.Random, int], Result]] = {
    "cafe": cafe,
    "clothes": clothes,
    "hairdresser": hairdresser,
    "kiosk": kiosk,
    "electronics": electronics,
    "ticket": ticket,
    "museum": museum,
    "workshop": workshop,
}


def generate() -> list[CheckReceipt]:
    """All receipts, the same ones every time."""
    receipts = []
    for layout, build in LAYOUTS.items():
        rng = random.Random(f"{SEED}:{layout}")
        for index in range(PER_LAYOUT):
            slip, vendor, day, total = build(rng, index)
            fields = {
                "vendor_name": vendor,
                "receipt_date": day.isoformat(),
                "total_amount": f"{total // 100}.{total % 100:02d}",
                "currency": "SEK",
            }
            receipts.append(CheckReceipt(f"{layout}-{index + 1:02d}", layout, slip.text(), fields))
    return receipts


def fingerprint(receipts: list[CheckReceipt]) -> str:
    """A hash that changes if any name, text or answer changes."""
    content = [{"name": item.name, "text": item.text, "fields": item.fields} for item in receipts]
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
