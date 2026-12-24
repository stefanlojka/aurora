"""Made-up Swedish shop receipts for one blind check of the receipt reader.

The receipts were made up by an assistant that had not seen the rules of the reader.
They are used once, to count how many fields the reader gets right.

- Whoever writes rules for the reader must not open this file before the count is done.
- The receipts are never used for training.

All shops, people, addresses and numbers are invented. The text is clean: noise is added later.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from random import Random

SEED = 20261225
PER_LAYOUT = 25

FOOD_VAT_CUT = date(2026, 4, 1)  # VAT on food went from 12 to 6 percent on this day.

MONTHS = (
    "januari", "februari", "mars", "april", "maj", "juni",
    "juli", "augusti", "september", "oktober", "november", "december",
)
WEEKDAYS = ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag")
HOLIDAYS = {(1, 1), (1, 6), (5, 1), (6, 6), (12, 24), (12, 25), (12, 26), (12, 31)}


@dataclass(frozen=True)
class CheckReceipt:
    """One receipt and its right answers."""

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
    town: str
    org: str
    phone: str
    web: str


@dataclass(frozen=True)
class Item:
    """One sold row. Amounts are in öre and include VAT."""

    text: str
    quantity: int
    unit: int
    amount: int
    rate: int


@dataclass(frozen=True)
class Sums:
    """All sums of one sale, in öre."""

    items: tuple[Item, ...]
    gross: int
    discount: int
    due: int
    rounding: int
    pay: int
    vat: tuple[tuple[int, int, int, int], ...]  # rate, VAT, net, gross


# --- sums ---------------------------------------------------------------------------------------


def _item(text: str, quantity: int, unit: int, rate: int) -> Item:
    return Item(text, quantity, unit, quantity * unit, rate)


def _half_up(numerator: int, denominator: int) -> int:
    return (2 * numerator + denominator) // (2 * denominator)


def _sums(items: list[Item], discount: int, cash: bool) -> Sums:
    """Add up a sale. A discount on the whole sale is shared between the VAT rates."""
    gross = sum(item.amount for item in items)
    per_rate: dict[int, int] = {}
    for item in items:
        per_rate[item.rate] = per_rate.get(item.rate, 0) + item.amount
    left = discount
    rates = sorted(per_rate, key=lambda rate: (per_rate[rate], rate))
    for rate in rates[:-1]:
        share = _half_up(discount * per_rate[rate], gross)
        per_rate[rate] -= share
        left -= share
    per_rate[rates[-1]] -= left
    vat = []
    for rate in sorted(per_rate, reverse=True):
        tax = _half_up(per_rate[rate] * rate, 100 + rate)
        vat.append((rate, tax, per_rate[rate] - tax, per_rate[rate]))
    due = gross - discount
    pay = (due + 50) // 100 * 100 if cash else due
    return Sums(tuple(items), gross, discount, due, pay - due, pay, tuple(vat))


def _tendered(rng: Random, pay: int) -> int:
    """The notes and coins a customer hands over, in öre."""
    if rng.random() < 0.2:
        return pay
    steps = [step * 100 for step in (10, 20, 50, 100, 200, 500) if step * 100 <= max(pay * 2, 2000)]
    step = rng.choice(steps)
    return -(-pay // step) * step


# --- printing -----------------------------------------------------------------------------------


def _money(ore: int, style: str) -> str:
    kronor, rest = divmod(abs(ore), 100)
    sign = "-" if ore < 0 else ""
    if style == "space":
        return f"{sign}{kronor:,}".replace(",", " ") + f",{rest:02d}"
    if style == "dot":
        return f"{sign}{kronor:,}".replace(",", ".") + f",{rest:02d}"
    if style == "point":
        return f"{sign}{kronor}.{rest:02d}"
    if style == "colon":
        return f"{sign}{kronor}:{rest:02d}" if rest else f"{sign}{kronor}:-"
    return f"{sign}{kronor},{rest:02d}"


def _date(day: date, style: str) -> str:
    month = MONTHS[day.month - 1]
    weekday = WEEKDAYS[day.weekday()]
    return {
        "iso": f"{day:%Y-%m-%d}",
        "short": f"{day:%y-%m-%d}",
        "slash": f"{day:%d/%m/%Y}",
        "dot": f"{day:%d.%m.%Y}",
        "dash": f"{day:%d-%m-%Y}",
        "compact": f"{day:%Y%m%d}",
        "long": f"{day.day} {month} {day.year}",
        "abbr": f"{day.day} {month[:3]} {day.year}",
        "weekday": f"{weekday} {day.day} {month} {day.year}",
        "weekday_iso": f"{weekday[:3]} {day:%Y-%m-%d}",
        "day_month": f"{day.day}/{day.month}",
    }[style]


def _pick(rng: Random, weighted: dict[str, int]) -> str:
    return rng.choices(list(weighted), list(weighted.values()))[0]


def _digits(rng: Random, count: int) -> str:
    return str(rng.randint(1, 9)) + "".join(rng.choice("0123456789") for _ in range(count - 1))


def _row(left: str, right: str, width: int) -> list[str]:
    """Text to the left and an amount to the right, on two lines when they don't fit on one."""
    if len(left) + len(right) + 1 <= width:
        return [left + right.rjust(width - len(left))]
    return [left, right.rjust(width)]


def _centre(lines: list[str], width: int) -> list[str]:
    return [line.center(width).rstrip() for line in lines]


def _finish(lines: list[str]) -> str:
    return "\n".join(line.rstrip() for line in lines).strip("\n") + "\n"


def _answers(shop: Shop, day: date, pay: int) -> dict[str, str]:
    return {
        "vendor_name": shop.name,
        "receipt_date": day.isoformat(),
        "total_amount": f"{pay // 100}.{pay % 100:02d}",
        "currency": "SEK",
    }


def _receipt(layout: str, number: int, lines: list[str], shop: Shop, when: datetime,
             pay: int) -> CheckReceipt:
    name = f"{layout}-{number:02d}"
    return CheckReceipt(name, layout, _finish(lines), _answers(shop, when.date(), pay))


# --- parts many shops share ---------------------------------------------------------------------


def _when(
    rng: Random, hours: tuple[int, int], sundays: bool = False, months: tuple[int, ...] = ()
) -> datetime:
    """A time when the shop is open."""
    first = date(2024, 1, 1)
    last = date(2026, 12, 20)
    while True:
        day = first + timedelta(days=rng.randint(0, (last - first).days))
        if months and day.month not in months:
            continue
        if not sundays and (day.weekday() == 6 or (day.month, day.day) in HOLIDAYS):
            continue
        end = min(hours[1], 15) if day.weekday() == 5 and not sundays else hours[1]
        clock = timedelta(hours=rng.randint(hours[0], end - 1), minutes=rng.randint(0, 59))
        return datetime(day.year, day.month, day.day) + clock + timedelta(seconds=rng.randint(0, 59))


def _method(rng: Random, card: int, swish: int, cash: int) -> str:
    return _pick(rng, {"card": card, "swish": swish, "cash": cash})


def _control(rng: Random) -> str:
    """The number of the control unit, with an invented maker."""
    return rng.choice(("PHIT", "FKTV", "LTSX", "SAGN")) + _digits(rng, 13)


def _org(rng: Random, shop: Shop) -> str:
    label = _pick(rng, {"Org.nr: ": 4, "Org.nr ": 4, "Org nr: ": 3, "Orgnr ": 2, "Organisationsnr: ": 1})
    return label + shop.org


def _vat_number(shop: Shop) -> str:
    return "SE" + shop.org.replace("-", "") + "01"


def _brand(rng: Random) -> str:
    return _pick(rng, {"VISA": 4, "Visa Debit": 3, "Mastercard": 4, "Debit Mastercard": 4, "MASTERCARD": 2})


def _terminal(rng: Random, pay: int, when: datetime, width: int, style: str) -> list[str]:
    """The part a card terminal adds to the receipt."""
    kind = _pick(rng, {"none": 3, "short": 4, "long": 3, "form": 2, "bare": 2})
    brand = _brand(rng)
    last = _digits(rng, 4)
    entry = _pick(rng, {"Kontaktlöst": 6, "Chip": 2, "Chip + PIN": 2})
    aid = "A0000000031010" if brand.lower().startswith("visa") else "A0000000041010"
    if kind == "none":
        return []
    if kind == "bare":
        return [f"{brand} ************{last}"]
    if kind == "short":
        return [
            f"{brand} **** **** **** {last}",
            f"{entry}  Kontrollnr {_digits(rng, 6)}",
            f"Ref {_digits(rng, 12)}",
        ]
    if kind == "long":
        lines = [f"Term: {_digits(rng, 8)}-{_digits(rng, 6)}", brand.upper(), f"************{last}"]
        lines += _row("KÖP", "SEK " + _money(pay, style), width)
        if rng.random() < 0.4:
            lines += _row("Totalt", "SEK " + _money(pay, style), width)
        lines += [
            f"{entry.upper()}",
            f"{when:%Y-%m-%d %H:%M}  AUT.KOD {_digits(rng, 6)}",
            f"AID: {aid}",
            f"TVR: 0000008000  REF: {_digits(rng, 6)}",
            "Godkänt",
            rng.choice(("SPARA KVITTOT", "KUNDENS EXEMPLAR", "Spara kvittot - kundens ex")),
        ]
        return lines
    return [
        "Kortbetalning",
        f"Butiksnr:   {_digits(rng, 7)}",
        f"Kortnr:     **** {last} ({brand})",
        f"Belopp:     {_money(pay, style)} SEK",
        f"Läsmetod:   {entry}",
        f"Ref.nr:     {_digits(rng, 10)}",
        rng.choice(("Köp godkänt", "GODKÄNT KÖP")),
    ]


def _payment(
    rng: Random, method: str, pay: int, when: datetime, width: int, style: str, upper: bool = False
) -> list[str]:
    """The means of payment, with money handed over and change for cash."""
    if method == "cash":
        given = _tendered(rng, pay)
        first, second = rng.choice(
            (
                ("Kontant", "Växel"),
                ("Kontant", "Växel"),
                ("Kontanter", "Tillbaka"),
                ("Kontant", "Åter"),
                ("Mottaget kontant", "Växel tillbaka"),
                ("Erhållet kontant", "Växel"),
                ("Betalt kontant", "Växel kontant"),
            )
        )
        rows = [(first, given)]
        if given != pay or rng.random() < 0.5:
            rows.append((second, given - pay))
        extra: list[str] = []
    elif method == "swish":
        label = _pick(rng, {"Swish": 6, "Betalt med Swish": 2, "Mobilbetalning Swish": 1, "Swish Handel": 1})
        rows = [(label, pay)]
        extra = [f"Swish-ref {_digits(rng, 10)}"] if rng.random() < 0.4 else []
    else:
        labels = {"Kort": 4, "Bankkort": 3, "Betalkort": 2, "Kortbetalning": 2, "Kontokort": 1, "Kortköp": 1}
        rows = [(_pick(rng, labels), pay)]
        extra = _terminal(rng, pay, when, width, style)
    lines: list[str] = []
    for label, amount in rows:
        lines += _row(label.upper() if upper else label, _money(amount, style), width)
    if extra and len(extra) > 3:
        lines.append("")
    return lines + extra


def _rounding_label(rng: Random) -> str:
    return _pick(rng, {"Öresavrundning": 6, "Avrundning": 4, "Öresutjämning": 2, "Kontantavrundning": 1})


def _vat_table(sums: Sums, head: tuple[str, ...], order: str, width: int, style: str) -> list[str]:
    """A table with one row per VAT rate. `order` has r, v, n and g for rate, VAT, net and gross."""
    first = 8
    other = (width - first) // (len(head) - 1)
    lines = [head[0].ljust(first) + "".join(word.rjust(other) for word in head[1:])]
    for rate, tax, net, gross in sums.vat:
        cells = {"v": tax, "n": net, "g": gross}
        lines.append(f"{rate}%".ljust(first) + "".join(_money(cells[c], style).rjust(other) for c in order))
    return lines


def _vat_rows(sums: Sums, wording: str, width: int, style: str) -> list[str]:
    """One plain line per VAT rate. `wording` may use {rate} and {net}."""
    lines: list[str] = []
    for rate, tax, net, _ in sums.vat:
        lines += _row(wording.format(rate=rate, net=_money(net, style)), _money(tax, style), width)
    return lines


def _percent_off(amount: int, percent: int) -> int:
    return _half_up(amount * percent, 100)


# --- 1. florist ---------------------------------------------------------------------------------

FLORISTS = (
    Shop("Vallmovinkelns Blommor", "", "Sagostigen 4", "991 12 Påhittsby", "556000-1207",
         "08-465 004 01", "vallmovinkeln.example"),
    Shop("BLOMSTERBODEN TUSENSKÖNAN", "Påhittade Tusenskönan AB", "Låtsasgatan 18", "992 31 Fabelvik",
         "559000-2216", "08-465 004 02", "tusenskonan.example"),
    Shop("Fröken Förgätmigej", "Rosornas Rike i Diktaryd AB", "Torget 2", "993 40 Diktaryd", "559000-3340",
         "08-465 004 03", "frokenforgatmigej.example"),
    Shop("Sagolunds Blomsterhandel AB", "", "Drömvägen 27", "994 52 Sagolund", "556000-4481",
         "08-465 004 04", "sagolundsblom.example"),
    Shop("Stjälk & Blad", "Stjälk och Blad i Fabelvik AB", "Hittepågränd 1", "992 30 Fabelvik", "559000-5512",
         "08-465 004 05", "stjalkblad.example"),
    Shop("Ateljé Blåklint", "", "Kvarngatan 9 B", "995 21 Exempelköping", "556000-6620", "08-465 004 06",
         "ateljeblaklint.example"),
)

FLOWERS = (
    ("Tulpaner 10-pack", 5900, 7900), ("Rosor röda", 3500, 4500), ("Bukett liten", 19500, 24900),
    ("Bukett mellan", 29500, 39500), ("Bukett stor", 49500, 69500), ("Orkidé Phalaenopsis", 19900, 29900),
    ("Hyacint", 2990, 3990), ("Amaryllis 3 st", 9900, 14900), ("Pelargon", 4990, 6990),
    ("Kruka keramik 15 cm", 12900, 22900), ("Blomjord 6 l", 3990, 4990), ("Eucalyptus kvist", 2900, 3900),
    ("Begravningsbukett", 45000, 65000), ("Krans tall", 34900, 44900), ("Snittblommor blandat", 4500, 8900),
    ("Lavendel", 6990, 8990), ("Glasvas", 14900, 27900),
)


def florist(rng: Random, number: int) -> CheckReceipt:
    """Small shop: centred head, sum in the middle, advice about the flowers at the end."""
    shop = rng.choice(FLORISTS)
    width = rng.choice((32, 36, 38, 40))
    when = _when(rng, (10, 18), sundays=rng.random() < 0.15)
    method = _method(rng, 68, 17, 15)
    style = _pick(rng, {"plain": 5, "space": 3, "colon": 3, "point": 1})
    items = []
    for text, low, high in rng.sample(FLOWERS, _weighted_count(rng, (4, 5, 3, 1))):
        quantity = rng.randint(3, 11) if text.startswith("Rosor") else rng.choice((1, 1, 1, 1, 2, 3))
        if text.startswith(("Bukett", "Begravning", "Krans")):
            quantity = 1
        end = low % 1000
        unit = rng.randrange(low - end, high - end + 1000, 1000) + end
        items.append(_item(text, quantity, unit, 25))
    if rng.random() < 0.2:
        items.append(_item("Chokladask", 1, 8900, _food_rate(when.date())))
    delivery = rng.random() < 0.2
    if delivery:
        items.append(_item("Budkörning", 1, rng.choice((9500, 12500, 14900)), 25))
    percent = rng.choice((10, 15, 20)) if rng.random() < 0.16 else 0
    discount = _percent_off(sum(item.amount for item in items), percent)
    sums = _sums(items, discount, method == "cash")

    head = [shop.name]
    if shop.legal and rng.random() < 0.6:
        head.append(shop.legal)
    elif rng.random() < 0.3:
        head.append(rng.choice(("Blommor för livets alla stunder", "- blommor med omtanke -")))
    head += [shop.street, shop.town, f"Tel {shop.phone}", _org(rng, shop)]
    lines = [*_centre(head, width), ""]
    stamp = _date(when.date(), _pick(rng, {"iso": 7, "short": 2, "slash": 1, "abbr": 1})) + f" {when:%H:%M}"
    register = f"Kassa {rng.randint(1, 2)}"
    receipt_number = f"Kvitto {_digits(rng, rng.choice((4, 5, 6)))}"
    if rng.random() < 0.5:
        lines += [stamp, f"{receipt_number}  {register}"]
    else:
        lines += [*_row(receipt_number, register, width), f"Datum {stamp}"]
    lines.append("-" * width)
    for item in items:
        if item.quantity > 1:
            lines.append(item.text)
            lines += _row(f"  {item.quantity} x {_money(item.unit, style)}", _money(item.amount, style),
                          width)
        else:
            lines += _row(item.text, _money(item.amount, style), width)
    lines.append("-" * width)
    if discount:
        lines += _row(rng.choice(("Delsumma", "Summa")), _money(sums.gross, style), width)
        label = rng.choice(("Rabatt", "Stamkundsrabatt", "Kampanjrabatt"))
        lines += _row(f"{label} {percent}%", _money(-discount, style), width)
    if sums.rounding:
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
    total = _pick(rng, {"Att betala": 5, "ATT BETALA": 3, "Totalt": 4, "TOTALT": 3, "Total": 2})
    unit = "" if style == "colon" else _pick(rng, {"": 5, " kr": 4, " SEK": 1})
    lines += [*_row(total, _money(sums.pay, style) + unit, width), ""]
    lines += [*_payment(rng, method, sums.pay, when, width, style), ""]
    vat_style = "plain" if style == "colon" else style
    lines += _vat_rows(sums, rng.choice(("Varav moms {rate}%", "Moms {rate}%", "Moms {rate} % på {net}")),
                       width, vat_style)
    if delivery:
        day = when.date() + timedelta(days=rng.randint(1, 6))
        lines += ["", f"Leverans: {_date(day, 'iso')} kl {rng.choice(('9-12', '12-16', '10-15'))}"]
    foot = [
        rng.choice(
            (
                "Snitta stjälkarna och byt vatten ofta",
                "Tack och välkommen åter!",
                "Tack för att du handlar lokalt!",
                "Ställ buketten svalt över natten",
            )
        )
    ]
    if rng.random() < 0.4:
        foot += ["Öppet mån-fre 10-18", "lör 10-15"]
    if rng.random() < 0.4:
        foot.append(shop.web)
    foot.append(rng.choice(("Kontrollenhet ", "KE: ")) + _control(rng))
    lines += ["", *_centre(foot, width)]
    return _receipt("florist", number, lines, shop, when, sums.pay)


def _weighted_count(rng: Random, weights: tuple[int, ...]) -> int:
    """1, 2, 3 and so on, with the given weights."""
    return rng.choices(range(1, len(weights) + 1), weights)[0]


def _food_rate(day: date) -> int:
    return 6 if day >= FOOD_VAT_CUT else 12


# --- 2. hotel -----------------------------------------------------------------------------------

HOTELS = (
    Shop("Hotell Månskensviken", "Månskensviken Hotelldrift AB", "Strandpromenaden 1", "992 10 Fabelvik",
         "559000-1019", "08-465 004 10", "manskensviken.example"),
    Shop("Grand Hotell Låtsasköping", "Låtsasköpings Grand AB", "Järnvägsgatan 3", "996 14 Låtsasköping",
         "556000-1128", "08-465 004 11", "grandlatsas.example"),
    Shop("Pensionat Tidlösa", "", "Bygatan 44", "993 91 Diktaryd", "559000-1237", "08-465 004 12",
         "tidlosa.example"),
    Shop("Hotel Nordanskog", "Nordanskog Rum & Konferens AB", "Skogsbacken 12", "997 33 Trollånger",
         "559000-1346", "08-465 004 13", "nordanskog.example"),
    Shop("VANDRARHEMMET GRÅSUGGAN", "Gråsuggan Logi AB", "Hamnplan 6", "995 11 Exempelköping",
         "556000-1455", "08-465 004 14", "grasuggan.example"),
)
GUESTS = ("Exempelsson", "Påhittsson", "Låtsasdotter", "Testberg", "Fabelström", "Diktare", "Sagolin")


def hotel(rng: Random, number: int) -> CheckReceipt:
    """Bill at check-out: one row per night with its own date, company details at the bottom."""
    shop = rng.choice(HOTELS)
    width = rng.choice((44, 46, 48))
    when = _when(rng, (7, 12), sundays=True)
    method = _method(rng, 86, 6, 8)
    style = _pick(rng, {"space": 6, "plain": 4, "dot": 1, "point": 1})
    nights = rng.choice((1, 1, 1, 2, 2, 3, 4))
    paid_on_arrival = rng.random() < 0.2
    if paid_on_arrival:
        when = when.replace(hour=rng.randint(15, 21))
        arrival = when.date()
    else:
        arrival = when.date() - timedelta(days=nights)
    departure = arrival + timedelta(days=nights)
    room = rng.choice(("Enkelrum", "Dubbelrum", "Dubbelrum Superior", "Logi enkelrum", "Rum standard"))
    price = rng.randrange(69500, 219500, 5000)
    rows: list[tuple[date, Item]] = []
    for night in range(nights):
        day = arrival + timedelta(days=night)
        rows.append((day, _item(room, 1, price, 12)))
        if rng.random() < 0.2 and not paid_on_arrival:
            rows.append((day, _item("Restaurang mat", 1, rng.randrange(18500, 49500, 1000), 12)))
        if rng.random() < 0.2 and not paid_on_arrival:
            rows.append((day, _item("Bar", rng.randint(1, 3), rng.choice((7900, 8900, 12500)), 25)))
        if rng.random() < 0.25:
            rows.append((day, _item("Garageplats", 1, rng.choice((15000, 19500, 24500)), 25)))
    if rng.random() < 0.15:
        rows.append((arrival, _item("Husdjurstillägg", 1, 25000, 12)))
    items = [item for _, item in rows]
    percent = rng.choice((5, 10, 12)) if rng.random() < 0.2 else 0
    discount = _percent_off(sum(item.amount for item in items if item.text == room), percent)
    if discount:
        # The discount is on the room, so it is its own row at the VAT rate of the room.
        text = rng.choice(("Företagsavtal", "Medlemsrabatt", "Direktbokningsrabatt")) + f" {percent}%"
        rows.append((arrival, Item(text, 1, -discount, -discount, 12)))
        items = [item for _, item in rows]
    sums = _sums(items, 0, method == "cash")

    english = rng.random() < 0.6
    date_style = _pick(rng, {"iso": 7, "slash": 2, "dot": 1, "abbr": 1})
    lines = [shop.name, shop.street, shop.town]
    if rng.random() < 0.5:
        lines.append(f"Tel: {shop.phone}")
    lines += ["", "KVITTO / RECEIPT" if english else rng.choice(("KVITTO", "Hotellnota / Kvitto")), ""]
    facts = [
        ("Gäst / Guest" if english else "Gäst", rng.choice("ABCDEGHJKLMPRST") + ". " + rng.choice(GUESTS)),
        ("Rum / Room" if english else "Rum", str(rng.randint(1, 5)) + f"{rng.randint(1, 28):02d}"),
        ("Ankomst / Arrival" if english else "Ankomst", _date(arrival, date_style)),
        ("Avresa / Departure" if english else "Avresa", _date(departure, date_style)),
        ("Bokningsnr", _digits(rng, 7)),
        ("Kvittonr / Receipt no" if english else "Kvittonr", _digits(rng, 5)),
        ("Datum / Date" if english else rng.choice(("Kvittodatum", "Datum", "Utskrivet")),
         f"{_date(when.date(), date_style)} {when:%H:%M}"),
        ("Kassa", rng.choice(("Reception 1", "REC1", "FO-02"))),
    ]
    if rng.random() < 0.4:
        facts = facts[5:7] + facts[:5] + facts[7:]
    column = 23 if english else 14
    lines += [f"{label}:".ljust(column) + value for label, value in facts]
    lines += ["", *_row("Datum  Beskrivning", "Belopp SEK" if rng.random() < 0.5 else "Belopp", width)]
    lines.append("-" * width)
    for day, item in rows:
        text = item.text if item.quantity == 1 else f"{item.text} {item.quantity} st"
        lines += _row(f"{day:%d/%m}  {text}", _money(item.amount, style), width)
    lines.append("-" * width)
    if sums.rounding:
        lines += _row("Summa", _money(sums.due, style), width)
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
        total = rng.choice(("Att betala", "Totalt att betala"))
    elif english:
        total = rng.choice(("Totalt / Total", "Att betala / Amount due",
                            "Totalt inkl. moms / Total incl. VAT"))
    else:
        total = _pick(rng, {"Totalt inkl. moms": 3, "Summa inkl. moms": 2, "Att betala": 3, "Totalbelopp": 1})
    unit = _pick(rng, {"SEK {}": 3, "{} SEK": 3, "{} kr": 1, "{}": 3})
    lines += [*_row(total, unit.format(_money(sums.pay, style)), width), ""]
    lines += _vat_table(sums, *rng.choice(
        (
            (("Moms", "Netto", "Moms", "Brutto"), "nvg"),
            (("Moms %", "Exkl. moms", "Momsbelopp", "Inkl. moms"), "nvg"),
            (("Sats", "Underlag", "Moms"), "nv"),
        )
    ), width, style)
    lines += ["", "Betalt med / Paid by" if english else "Betalning"]
    lines += _payment(rng, method, sums.pay, when, width, style)
    lines += ["", rng.choice(("Tack för besöket och välkommen åter!", "Varmt välkommen tillbaka!",
                              "Tack för att du bodde hos oss!"))]
    if english:
        lines.append("Thank you for staying with us!")
    lines += ["-" * width]
    if shop.legal:
        lines.append(shop.legal)
    lines += [f"Org.nr {shop.org}   Momsreg.nr {_vat_number(shop)}"[:width]] if width >= 48 else [
        f"Org.nr {shop.org}", f"VAT {_vat_number(shop)}"]
    lines += ["Godkänd för F-skatt"] if rng.random() < 0.5 else []
    lines += [shop.web, f"Kontrollenhet: {_control(rng)}"]
    return _receipt("hotel", number, lines, shop, when, sums.pay)


# --- 3. bookshop --------------------------------------------------------------------------------

BOOKSHOPS = (
    Shop("BOKHANDELN VILSNA ORD", "Vilsna Ord i Sagolund AB", "Bibliotekstorget 5", "994 20 Sagolund",
         "559000-2018", "08-465 004 20", "vilsnaord.example"),
    Shop("Kapitel Elva", "", "Storgatan 11", "996 20 Låtsasköping", "556000-2127", "08-465 004 21",
         "kapitelelva.example"),
    Shop("Hundörats Bok & Papper", "Hundörat Handel AB", "Gågatan 7", "991 30 Påhittsby", "556000-2236",
         "08-465 004 22", "hundorat.example"),
    Shop("Läslampan", "Läslampan Böcker HB", "Köpmangatan 23", "995 32 Exempelköping", "559000-2345",
         "08-465 004 23", "laslampan.example"),
    Shop("DIKTARYDS BOKLÅDA AB", "", "Kyrkogatan 2", "993 30 Diktaryd", "556000-2454", "08-465 004 24",
         "diktarydsboklada.example"),
)
BOOKS = (
    ("Den sjunde brevbäraren", "Inb", 24900), ("Mord i Fabelvik", "Pocket", 7900),
    ("Kokbok för trötta", "Inb", 29900), ("Vinterns sista båt", "Pocket", 8900),
    ("Räven som glömde", "Kart", 14900), ("Tolv tysta hus", "Inb", 26900),
    ("Stickat på en söndag", "Häft", 21900),
    ("Fyrvaktarens skuld", "Pocket", 7900), ("Lilla atlasen om moln", "Inb", 18900),
    ("Året 1809", "Inb", 32900), ("Kattens dagbok", "Pocket", 8500), ("Svampar i Trollånger", "Häft", 19900),
)
PAPER = (
    ("Anteckningsbok A5 linj", 8900), ("Gelpenna svart", 2990), ("Presentpapper", 4900),
    ("Pussel 1000 bitar", 17900),
    ("Gratulationskort", 3500), ("Kalender 17 mån", 19900), ("Bokmärke läder", 5950), ("Pennfodral", 9900),
)


def bookshop(rng: Random, number: int) -> CheckReceipt:
    """Two lines per book, VAT table before the payment, date and register at the very end."""
    shop = rng.choice(BOOKSHOPS)
    width = rng.choice((38, 40, 42))
    when = _when(rng, (10, 19), sundays=rng.random() < 0.25)
    method = _method(rng, 76, 10, 14)
    style = _pick(rng, {"plain": 6, "space": 3, "point": 2})
    books = rng.sample(BOOKS, _weighted_count(rng, (5, 4, 3, 1, 1)))
    papers = rng.sample(PAPER, rng.choice((0, 0, 1, 1, 2)))
    items = [_item(f"{title} ({cover})", 1, price, 6) for title, cover, price in books]
    items += [_item(text, rng.choice((1, 1, 2)), price, 25) for text, price in papers]
    pockets = [price for _, cover, price in books if cover == "Pocket"]
    deal = len(pockets) >= 2 and rng.random() < 0.6
    if deal:
        off = (pockets[0] + pockets[1]) - 14000
        items.append(Item("Kampanj 2 pocket för 140", 1, -off, -off, 6))
    member = rng.random() < 0.35
    percent = rng.choice((5, 10)) if member and rng.random() < 0.6 else 0
    sold = sum(item.amount for item in items)
    sums = _sums(items, _percent_off(sold, percent), method == "cash")

    lines = []
    if rng.random() < 0.2:
        lines += ["KASSAKVITTO".center(width).rstrip(), ""]
    lines.append(shop.name)
    if shop.legal and rng.random() < 0.7:
        lines.append(shop.legal)
    lines += [f"{shop.street}, {shop.town}", _org(rng, shop) + f"  Tel {shop.phone}"[:max(0, width - 28)]]
    if len(lines[-1]) > width or not lines[-1].endswith(shop.phone):
        lines[-1:] = [f"Org.nr {shop.org}", f"Tel {shop.phone}"]
    lines += ["=" * width]
    marks = rng.random() < 0.4
    for item in items:
        if item.amount < 0:
            lines += _row(item.text, _money(item.amount, style), width)
            continue
        lines.append(item.text)
        detail = f" {'20' + _digits(rng, 11)}  {item.quantity} st"
        if item.quantity > 1:
            detail = f" {item.quantity} st à {_money(item.unit, style)}"
        lines += _row(detail, _money(item.amount, style) + (f" {item.rate}%" if marks else ""), width)
    lines.append("=" * width)
    count = sum(item.quantity for item in items if item.amount > 0)
    if sums.discount:
        lines += _row("Delsumma", _money(sums.gross, style), width)
        lines += _row(f"Bokklubben {percent}%", _money(-sums.discount, style), width)
    if sums.rounding and rng.random() < 0.5:
        lines += _row("Summa", _money(sums.due, style), width)
    if sums.rounding:
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
    total = _pick(rng,
                  {"SUMMA": 3, "Summa": 2, "TOTALT": 3, "Totalt": 2, "Att betala": 3, "count": 3, "SEK": 3})
    if total in ("SUMMA", "Summa") and (sums.rounding or sums.discount):
        total = "Summa att betala"
    if total == "count":
        total = f"Totalt ({count} {'varor' if count > 1 else 'vara'})"
    elif total == "SEK":
        total = "Totalt SEK"
    lines += _row(total, _money(sums.pay, style), width)
    if total.find("(") < 0 and rng.random() < 0.4:
        lines.append(f"Antal artiklar: {count}")
    lines.append("")
    lines += _vat_table(sums, *rng.choice(
        (
            (("Moms%", "Moms", "Netto", "Brutto"), "vng"),
            (("Moms", "Belopp", "Netto", "Total"), "vng"),
            (("Moms%", "Netto", "Moms", "Brutto"), "nvg"),
        )
    ), width, style)
    lines.append("")
    gift = 0
    if method != "cash" and sums.pay > 30000 and rng.random() < 0.15:
        gift = rng.choice((10000, 20000))
        lines += _row("Presentkort", _money(gift, style), width)
    lines += _payment(rng, method, sums.pay - gift, when, width, style)
    lines.append("")
    if member:
        lines += [f"Medlem: {_digits(rng, 8)}", f"Poäng på köpet: {sums.pay // 100}"]
        if rng.random() < 0.5:
            points = rng.randrange(1000, 4000)
            lines.append(f"Poängsaldo: {_date(when.date(), 'iso')}  {points}")
    style_back = _pick(rng, {"iso": 3, "days": 5, "month": 2})
    if style_back == "iso":
        lines.append(f"Bytesrätt t.o.m. {_date(when.date() + timedelta(days=30), 'iso')}")
    elif style_back == "days":
        lines += ["Öppet köp i 14 dagar mot kvitto.", "Gäller ej kalendrar och spel."]
    if when.month >= 11 and rng.random() < 0.6:
        lines.append(f"Julklappar byts till och med 13/1 {when.year + 1}")
    if rng.random() < 0.5:
        lines.append(rng.choice(("Trevlig läsning!", "Tack för ditt köp!", "Läs mer. Köp fler.")))
    lines += ["-" * width]
    shown = _date(when.date(), _pick(rng, {"iso": 7, "short": 2, "dash": 1, "weekday_iso": 1}))
    clock = f"{when:%H:%M:%S}" if rng.random() < 0.4 else f"{when:%H:%M}"
    register = rng.randint(1, 4)
    cashier = rng.choice(("Kim", "Robin", "Love", "Charlie", "Alex", "Sam"))
    note = _digits(rng, rng.choice((5, 6)))
    if rng.random() < 0.5:
        lines += [f"{shown} {clock}", f"Kassa: {register}  Kvitto: {note}  Exp: {cashier}"]
    else:
        lines += [f"Kvittonummer: {note}", f"Datum: {shown}  Tid: {clock}",
                  f"Kassa: {register:03d}  Du betjänades av {cashier}"[:width]]
    lines.append(f"{rng.choice(('Kontrollenhet:', 'Kontrollenhetsnr', 'CU:'))} {_control(rng)}")
    return _receipt("bookshop", number, lines, shop, when, sums.pay)


# --- 4. optician --------------------------------------------------------------------------------

OPTICIANS = (
    Shop("Klarsynta Optik", "Klarsynta i Påhittsby AB", "Centralgatan 14", "991 20 Påhittsby", "559000-3017",
         "08-465 004 30", "klarsynta.example"),
    Shop("Ugglans Glasögon AB", "", "Nygatan 6", "992 22 Fabelvik", "556000-3126", "08-465 004 31",
         "ugglansglas.example"),
    Shop("OPTIKER DIMBLICK", "Dimblick Syn & Form AB", "Stationsgatan 31", "996 40 Låtsasköping",
         "556000-3235", "08-465 004 32", "dimblick.example"),
    Shop("Synhörnan Fyra Ögon", "", "Hörngatan 1", "997 10 Trollånger", "559000-3344", "08-465 004 33",
         "fyraogon.example"),
)


def optician(rng: Random, number: int) -> CheckReceipt:
    """Order form style: customer and order first, a table with columns, big sums and discounts."""
    shop = rng.choice(OPTICIANS)
    width = rng.choice((44, 46, 48))
    when = _when(rng, (10, 18))
    method = _method(rng, 85, 7, 8)
    style = _pick(rng, {"space": 7, "plain": 3, "dot": 2, "point": 1})
    glasses = rng.random() < 0.65
    items: list[Item] = []
    if glasses:
        frame = rng.randrange(79500, 299500, 10000)
        lens = rng.choice((69500, 99500, 149500, 229500))
        kind = "progressivt" if lens > 100000 else "enkelslip"
        if rng.random() < 0.5:
            items.append(_item("Synundersökning", 1, rng.choice((29500, 39500, 49500)), 25))
        items.append(_item("Båge " + rng.choice(("Fabel 12", "Dimma 7", "Tindra", "Kvist 403")), 1, frame,
                           25))
        cut = rng.choice((0, 0, 20, 30, 50))
        if cut:
            off = _percent_off(frame, cut)
            items.append(Item(f"Rabatt båge {cut}%", 1, -off, -off, 25))
        items.append(_item(f"Glas {kind}", 2, lens, 25))
        if rng.random() < 0.5:
            items.append(_item("Superantireflex", 2, 29500, 25))
    else:
        choices = [
            _item("Månadslinser 6-pack", rng.choice((1, 2, 2)), 26900, 25),
            _item("Endagslinser 30-pack", rng.choice((2, 4, 6)), 21950, 25),
            _item("Linsvätska 360 ml", rng.randint(1, 3), 12900, 25),
            _item("Glasögonfodral", 1, 14900, 25),
            _item("Putsspray 30 ml", 1, 5990, 25),
            _item("Läsglasögon +2,0", 1, 24900, 25),
            _item("Solglasögon", 1, 89500, 25),
            _item("Näskuddar byte", 1, 9500, 25),
        ]
        items = rng.sample(choices, rng.choice((1, 2, 2, 3)))
    gross = sum(item.amount for item in items)
    percent = rng.choice((10, 15, 25)) if rng.random() < 0.25 else 0
    sums = _sums(items, _percent_off(gross, percent), method == "cash")

    date_style = _pick(rng, {"iso": 8, "slash": 1, "dot": 1, "long": 1})
    lines = [shop.name]
    if shop.legal and rng.random() < 0.5:
        lines.append(shop.legal)
    lines += [shop.street, shop.town, f"Telefon {shop.phone}"]
    if rng.random() < 0.5:
        lines.append(f"Org.nr {shop.org}")
        late_org = False
    else:
        late_org = True
    lines += ["",
              *_row(rng.choice(("Kvitto", "KVITTO", "Försäljningskvitto")), f"Nr {_digits(rng, 6)}", width)]
    facts = [
        ("Datum", f"{_date(when.date(), date_style)} {when:%H:%M}"),
        ("Kassa", f"{rng.randint(1, 3)}"),
        ("Säljare", rng.choice(("Noa", "Elis", "Kim", "Mika", "Tintin"))),
        ("Kundnr", _digits(rng, 6)),
    ]
    if glasses:
        ready = when.date() + timedelta(days=rng.randint(7, 16))
        order = [("Ordernr", _digits(rng, 7)), ("Klart ca", _date(ready, date_style))]
        tested = when.date() - timedelta(days=rng.choice((0, 0, 3, 11, 40)))
        order.append(("Synundersökt", _date(tested, date_style)))
        facts = order + facts if rng.random() < 0.3 else facts + order
    lines += [f"{label}".ljust(14) + value for label, value in facts] + [""]
    lines += [f"{'Artikel':<{width - 24}}{'Ant':>4}{'Pris':>10}{'Belopp':>10}", "-" * width]
    for item in items:
        name = item.text[: width - 25]
        price = "" if item.amount < 0 else _money(item.unit, style)
        amount = _money(item.amount, style)
        count = "" if item.amount < 0 else str(item.quantity)
        lines.append(f"{name:<{width - 24}}{count:>4}{price:>10}{amount:>10}")
    lines.append("-" * width)
    if sums.discount:
        lines += _row(rng.choice(("Summa före rabatt", "Delsumma", "Ordinarie pris")),
                      _money(sums.gross, style), width)
        label = rng.choice(("Pensionärsrabatt", "Rabatt", "Företagsrabatt", "Kampanj"))
        lines += _row(f"{label} {percent} %", _money(-sums.discount, style), width)
    vat_first = rng.random() < 0.4
    vat = _vat_rows(sums, rng.choice(("Varav moms {rate}%", "Moms {rate} %", "Moms {rate}% av {net}")),
                    width, style)
    if vat_first:
        lines += _row("Netto exkl. moms", _money(sums.vat[0][2], style), width) + vat
    if sums.rounding:
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
    total = _pick(rng, {"Att betala": 5, "Totalt att betala": 2, "Total": 2, "Totalsumma": 2, "TOTALT": 2,
                        "Summa att betala": 1, "Pris inkl. moms": 1})
    unit = _pick(rng, {"{} kr": 5, "{}": 4, "{} SEK": 2, "SEK {}": 1})
    lines += _row(total, unit.format(_money(sums.pay, style)), width)
    if not vat_first:
        lines += vat
    if sums.discount and rng.random() < 0.6:
        lines += [f"Du har sparat {_money(sums.discount, style)} kr"]
    lines += ["", rng.choice(("Betalsätt", "Betalning", "Betalt"))]
    lines += [*_payment(rng, method, sums.pay, when, width, style), ""]
    if glasses:
        lines += rng.choice(
            (
                ["Nöjdhetsgaranti 60 dagar på glasen.", "Ta med kvittot när du hämtar."],
                ["Garanti båge 2 år.", "Vi ringer när glasögonen är klara."],
            )
        )
    elif rng.random() < 0.5:
        lines.append("Obrutna linsförpackningar byts inom 30 dagar.")
    if rng.random() < 0.3:
        later = date(when.year + 2, when.month, min(when.day, 28))
        lines.append(f"Dags för ny synkontroll: {MONTHS[later.month - 1]} {later.year}")
    if late_org:
        lines += [f"Org.nr: {shop.org}  Innehar F-skattsedel"]
    lines += [shop.web, f"Kontrollenhet {_control(rng)}"]
    return _receipt("optician", number, lines, shop, when, sums.pay)


# --- 5. dry cleaner -----------------------------------------------------------------------------

CLEANERS = (
    Shop("KEMTVÄTTEN VITA SVANEN", "", "Tvättargränd 3", "992 42 Fabelvik", "556000-4014", "08-465 004 40",
         "vitasvanen.example"),
    Shop("Fläckfria Fredriks Kemtvätt", "Fläckfria i Diktaryd AB", "Bruksgatan 19", "993 12 Diktaryd",
         "559000-4123", "08-465 004 41", "flackfria.example"),
    Shop("Skjortexpressen Påhitt", "Skjortexpressen Påhitt AB", "Galleria Låtsas, plan 1",
         "996 10 Låtsasköping", "559000-4232", "08-465 004 42", "skjortexpressen.example"),
    Shop("Sagolunds Tvätt & Mangel", "", "Ågatan 8", "994 11 Sagolund", "556000-4341", "08-465 004 43",
         "sagotvatt.example"),
)
GARMENTS = (
    ("Skjorta tvätt/stryk", 3900, 8), ("Kostym 2 delar", 32900, 1), ("Kavaj", 18900, 2), ("Byxor", 14900, 3),
    ("Klänning enkel", 21900, 2), ("Kappa/rock", 34900, 1), ("Dunjacka", 42500, 1),
    ("Duk per meter", 6500, 4),
    ("Slips", 8900, 3), ("Täcke dubbel", 39900, 1), ("Lakan mangling", 3250, 6), ("Brudklänning", 149500, 1),
    ("Matta tvätt per kvm", 17500, 6), ("Impregnering", 9900, 2),
)


def dry_cleaner(rng: Random, number: int) -> CheckReceipt:
    """Ticket number and pick-up day on top, quantity first on each row, terms at the end."""
    shop = rng.choice(CLEANERS)
    width = rng.choice((32, 34, 36, 40))
    when = _when(rng, (8, 18))
    method = _method(rng, 66, 14, 20)
    style = _pick(rng, {"plain": 6, "space": 2, "point": 3})
    upper = rng.random() < 0.5
    items = []
    for text, price, most in rng.sample(GARMENTS, _weighted_count(rng, (4, 5, 3, 1))):
        items.append(_item(text, rng.randint(1, most), price, 25))
    if rng.random() < 0.15:
        extra = _percent_off(sum(item.amount for item in items), 50)
        items.append(_item("Expresstillägg 50%", 1, extra, 25))
    percent = rng.choice((10, 15, 20)) if rng.random() < 0.22 else 0
    sums = _sums(items, _percent_off(sum(item.amount for item in items), percent), method == "cash")
    ready = when.date() + timedelta(days=rng.randint(1, 8))
    if ready.weekday() == 6:
        ready += timedelta(days=1)

    head = [shop.name]
    if shop.legal and shop.legal != shop.name + " AB":
        head.append(shop.legal)
    head += [shop.street, shop.town, shop.org if rng.random() < 0.3 else f"Org.nr {shop.org}",
             f"Tfn {shop.phone}"]
    lines = _centre(head, width) if rng.random() < 0.6 else head
    title = rng.choice(("INLÄMNINGSKVITTO", "KVITTO", "BETALT KVITTO"))
    ticket = f"{rng.choice('ABCDEF')}{_digits(rng, 4)}"
    pick_up = rng.choice(
        (
            f"HÄMTAS {WEEKDAYS[ready.weekday()].upper()} {_date(ready, 'day_month')}",
            f"Klart {_date(ready, 'iso')} efter kl 16",
            f"Klart: {WEEKDAYS[ready.weekday()][:3]} {_date(ready, 'day_month')} kl 15",
        )
    )
    stamp_style = _pick(rng, {"iso": 6, "short": 3, "slash": 1, "compact": 1})
    received = _date(when.date(), stamp_style)
    clock = f"{when:%H:%M}" if rng.random() < 0.8 else f"{when:%H.%M}"
    lines += ["", title, f"Märknr: {ticket}"]
    stamp_late = rng.random() < 0.4
    if stamp_late:
        lines.append(pick_up)
    else:
        lines += [rng.choice(("Inlämnat ", "Inl.datum ", "")) + f"{received} {clock}", pick_up]
    lines.append("")
    for item in items:
        text = item.text.upper() if upper else item.text
        if item.quantity > 1 and rng.random() < 0.7:
            lines += [f"{item.quantity} {text}"]
            lines += _row(f"   à {_money(item.unit, style)}", _money(item.amount, style), width)
        else:
            lines += _row(f"{item.quantity} {text}", _money(item.amount, style), width)
    lines.append("")
    if sums.discount:
        label = rng.choice(("Rabatt", "Klippkort", "Veckans erbjudande", "Pensionär"))
        lines += _row(f"{label} -{percent}%", _money(-sums.discount, style), width)
    total = _pick(rng, {"TOTAL": 4, "TOTALT": 3, "SUMMA": 4, "ATT BETALA": 4, "Totalt SEK": 1, "SUMMA KR": 2,
                        "TOTAL SEK": 2})
    if sums.rounding:
        if total.startswith("SUMMA"):
            total = "ATT BETALA"
        lines += _row("SUMMA", _money(sums.due, style), width)
        lines += _row(_rounding_label(rng).upper(), _money(sums.rounding, style), width)
    lines += _row(total, _money(sums.pay, style), width)
    vat = _vat_rows(sums, rng.choice(("Moms {rate}%", "varav moms {rate},00%", "MOMS {rate}%")), width, style)
    pay_lines = _payment(rng, method, sums.pay, when, width, style, upper=upper)
    lines += [*vat, "", *pay_lines] if rng.random() < 0.5 else [*pay_lines, "", *vat]
    lines.append("")
    register = f"Kassa {rng.randint(1, 2)}"
    if stamp_late:
        lines += [f"{received} {clock}  {register}", f"Kvittonr {_digits(rng, 6)}"]
    else:
        lines += [f"{register}  Kvittonr {_digits(rng, 6)}"]
    terms = [
        ["Plagg som ej hämtats inom 3 månader", "skänks till välgörenhet."],
        ["Medtag kvittot vid avhämtning!", "Vi ansvarar ej för knappar."],
        ["Reklamation inom 8 dagar."],
        ["Öppettider:", "Mån-Fre 8.00-18.00  Lör 10-14"],
    ]
    for block in rng.sample(terms, rng.choice((1, 2, 2))):
        for line in block:
            lines += [line] if len(line) <= width else [line[: line.rfind(" ", 0, width)],
                                                        line[line.rfind(" ", 0, width) + 1:]]
    lines.append(f"{rng.choice(('KONTROLLENHET', 'Kontr.enh', 'KE'))} {_control(rng)}")
    return _receipt("dry_cleaner", number, lines, shop, when, sums.pay)


# --- 6. veterinary clinic -----------------------------------------------------------------------

VETS = (
    Shop("Fabelviks Djurklinik AB", "", "Ladugårdsvägen 15", "992 60 Fabelvik", "556000-5013",
         "08-465 004 50", "fabeldjur.example"),
    Shop("Veterinärerna Tass & Klo", "Tass och Klo i Exempelköping AB", "Industrigatan 40",
         "995 60 Exempelköping", "559000-5122", "08-465 004 51", "tassklo.example"),
    Shop("Smådjurskliniken Igelkotten", "Igelkotten Veterinärvård AB", "Parkvägen 2", "991 50 Påhittsby",
         "559000-5231", "08-465 004 52", "igelkotten.example"),
    Shop("DISTRIKTSKLINIKEN ENHÖRNINGEN", "", "Sockenvägen 101", "997 70 Trollånger", "556000-5340",
         "08-465 004 53", "enhorningen.example"),
)
ANIMALS = (
    ("Morris", "katt"), ("Sessan", "hund"), ("Bamsefar", "hund"), ("Pepsi", "kanin"), ("Gurkan", "katt"),
    ("Greve", "hund"), ("Nöff", "marsvin"), ("Tussen", "katt"), ("Zelda", "hund"),
)
TREATMENTS = (
    ("Konsultation veterinär", 74000, 1), ("Vaccination kombi", 42000, 1), ("Klippning klor", 22000, 1),
    ("Blodprov stort paket", 118000, 1), ("Röntgen 2 bilder", 156000, 1),
    ("Tandrengöring i narkos", 328000, 1),
    ("Avmaskningstablett", 4840, 4), ("Smärtstillande 10 ml", 21460, 1), ("Specialfoder 2 kg", 23920, 2),
    ("ID-märkning chip", 36000, 1), ("Kastrering hankatt", 124000, 1), ("Förband", 8640, 2),
    ("Öronrengöring", 17500, 1), ("Återbesök", 39000, 1), ("Fästingmedel 3-pack", 27920, 1),
)


def vet(rng: Random, number: int) -> CheckReceipt:
    """Invoice-like: patient, treatments with prices without VAT, VAT added, then the sum to pay."""
    shop = rng.choice(VETS)
    width = rng.choice((44, 46, 48))
    when = _when(rng, (8, 18))
    method = _method(rng, 80, 10, 10)
    style = _pick(rng, {"space": 7, "plain": 4, "dot": 1})
    net_prices = rng.random() < 0.55
    chosen = rng.sample(TREATMENTS, _weighted_count(rng, (2, 4, 4, 2)))
    items = []
    for text, net, most in chosen:
        # The prices without VAT can be divided by four, so the prices with VAT are exact too.
        items.append(_item(text, rng.randint(1, most), net * 125 // 100, 25))
    percent = 10 if rng.random() < 0.12 else 0
    sums = _sums(items, _percent_off(sum(item.amount for item in items), percent), method == "cash")
    _, tax, net_sum, _ = sums.vat[0]

    animal, species = rng.choice(ANIMALS)
    date_style = _pick(rng, {"iso": 9, "long": 1, "slash": 1, "dot": 1})
    shown = _date(when.date(), date_style)
    lines = [shop.name]
    if shop.legal and rng.random() < 0.4:
        lines.append(shop.legal)
    lines += [f"{shop.street}, {shop.town}", f"Tel. {shop.phone}", ""]
    note = f"{when.year}-{_digits(rng, 4)}" if rng.random() < 0.3 else _digits(rng, 5)
    lines += [f"{rng.choice(('Kvitto nr', 'KVITTO', 'Kontantkvitto nr'))} {note}"]
    lines += [
        f"{rng.choice(('Besöksdatum', 'Datum', 'Kvittodatum'))}: {shown}  kl. {when:%H:%M}",
        f"Djurägare: {rng.choice('ABCDEFGHJKLMS')} {rng.choice(GUESTS)}",
        f"Patient: {animal}, {species}, född {rng.randint(2010, 2023)}",
        f"Journalnr: {_digits(rng, 6)}",
    ]
    if rng.random() < 0.5:
        lines.append(f"Beh. veterinär: leg. vet. {rng.choice('ABCKLM')}. {rng.choice(GUESTS)}")
    lines += ["", *_row("Behandling / vara", "Exkl. moms" if net_prices else "Inkl. moms", width),
              "-" * width]
    for item in items:
        amount = item.amount * 100 // 125 if net_prices else item.amount
        text = item.text if item.quantity == 1 else f"{item.text} x {item.quantity}"
        lines += _row(text, _money(amount, style), width)
    if sums.discount:
        off = sum(item.amount for item in items) * 100 // 125 - net_sum if net_prices else sums.discount
        lines += _row(f"Rabatt friskvårdsplan {percent}%", _money(-off, style), width)
    lines.append("-" * width)
    if net_prices or rng.random() < 0.5:
        lines += _row(rng.choice(("Summa exkl. moms", "Netto", "Belopp före moms")), _money(net_sum, style),
                      width)
        lines += _row(rng.choice(("Moms 25%", "Moms 25,00 %", "Mervärdesskatt 25 %")), _money(tax, style),
                      width)
        vat_done = True
    else:
        vat_done = False
    if sums.rounding:
        lines += _row(rng.choice(("Summa inkl. moms", "Brutto")), _money(sums.due, style), width)
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
        total = "Att betala"
    else:
        total = _pick(rng, {"Att betala": 5, "Summa inkl. moms": 3, "Totalt inkl. moms": 2,
                            "Att betala SEK": 2, "Belopp att betala": 1, "Summa att erlägga": 1})
    unit = "" if total.endswith("SEK") else _pick(rng, {"": 4, " kr": 5, " SEK": 2})
    lines += _row(total, _money(sums.pay, style) + unit, width)
    if not vat_done:
        lines += _vat_rows(sums, "Varav moms {rate}%", width, style)
    lines.append("")
    lines += [*_payment(rng, method, sums.pay, when, width, style), ""]
    if any(item.text.startswith("Vaccination") for item in items):
        lines.append(f"Nästa vaccination: {_date(when.date() + timedelta(days=365), date_style)}")
    elif rng.random() < 0.3:
        back = when + timedelta(days=rng.randint(10, 21))
        lines.append(f"Bokat återbesök {_date(back.date(), date_style)} kl. {rng.randint(8, 16)}:30")
    if rng.random() < 0.4:
        lines += ["Spara kvittot till ditt försäkringsbolag."]
    if rng.random() < 0.4:
        lines += [f"Akut dygnet runt: {shop.phone}"]
    lines += [f"Kassa {rng.choice(('01', '02', 'Reception'))}  Kontrollenhet {_control(rng)}"]
    if len(lines[-1]) > width:
        register, unit_number = lines.pop().split("  ")
        lines += [register, unit_number]
    lines += [f"Org.nr {shop.org}", f"Momsreg.nr {_vat_number(shop)}", "Godkänd för F-skatt"]
    return _receipt("vet", number, lines, shop, when, sums.pay)


# --- 7. farm shop -------------------------------------------------------------------------------

FARMS = (
    Shop("Trollängens Gårdsbutik", "", "Trollängen 1", "997 91 Trollånger", "559000-6012", "08-465 004 60",
         "trollangen.example"),
    Shop("Stora Hittepå Gård", "Hittepå Lantbruk AB", "Hittepå 114", "993 95 Diktaryd", "556000-6121",
         "08-465 004 61", "hittepagard.example"),
    Shop("Gröna Grindens Självplock", "Gröna Grinden HB", "Åkervägen 77", "994 93 Sagolund", "559000-6230",
         "08-465 004 62", "gronagrinden.example"),
    Shop("Bi & Getost", "Bi och Getost i Påhittsby AB", "Backen 3", "991 94 Påhittsby", "556000-6349",
         "08-465 004 63", "bigetost.example"),
    Shop("Farmor Fiktivas Lada", "", "Kvarnbacken 20", "995 92 Exempelköping", "559000-6458", "08-465 004 64",
         "fiktivaslada.example"),
)
BY_WEIGHT = (
    ("Potatis", 1890, 1200, 5200), ("Morötter", 2290, 500, 2100), ("Getost lagrad", 38900, 140, 420),
    ("Lammstek", 28900, 1300, 2600), ("Nötfärs", 17900, 480, 1600), ("Äpplen", 2990, 700, 3100),
    ("Rödbetor", 2490, 500, 1900), ("Jordgubbar", 7900, 500, 2500), ("Hushållsost", 21900, 300, 900),
)
BY_PIECE = (
    ("Ägg 30-pack", 9500), ("Honung 500 g", 8900), ("Äppelmust 3 l", 11900), ("Rapsolja 0,5 l", 7950),
    ("Lingonsylt", 6500), ("Surdegsbröd", 5800), ("Knäckebröd", 4950), ("Saft fläder", 6900),
)
CRAFTS = (("Bivaxljus", 7900), ("Fårskinn", 129500), ("Korg flätad", 34900), ("Tygkasse", 4900),
          ("Ullgarn", 8500))


def farm_shop(rng: Random, number: int) -> CheckReceipt:
    """Receipt from a small tablet register: the sum often stands at the top, before the goods."""
    shop = rng.choice(FARMS)
    width = rng.choice((36, 38, 40, 42))
    when = _when(rng, (10, 17), sundays=True)
    method = _method(rng, 48, 27, 25)
    style = _pick(rng, {"plain": 6, "space": 4, "point": 1})
    food = _food_rate(when.date())
    items = []
    for text, price, low, high in rng.sample(BY_WEIGHT, rng.choice((0, 1, 1, 2, 3))):
        grams = rng.randrange(low, high, 5)
        kilos = f"{grams // 1000},{grams % 1000:03d} kg"
        items.append(Item(f"{text}|{kilos} x {_money(price, style)} kr/kg", 1, price,
                          _half_up(price * grams, 1000), food))
    for text, price in rng.sample(BY_PIECE, rng.choice((1, 1, 2, 2, 3))):
        items.append(_item(text, rng.choice((1, 1, 1, 2, 3)), price, food))
    if rng.random() < 0.35:
        text, price = rng.choice(CRAFTS)
        items.append(_item(text, 1, price, 25))
    rng.shuffle(items)
    gross = sum(item.amount for item in items)
    discount = 0
    if rng.random() < 0.12:
        discount = rng.choice((1000, 2000, 2500)) if gross > 15000 else 500
    sums = _sums(items, discount, method == "cash")
    unit = _pick(rng, {"{} kr": 5, "{} SEK": 1, "SEK {}": 2, "{}": 3})

    lines = [shop.name]
    if shop.legal and rng.random() < 0.6:
        lines.append(shop.legal)
    lines += [shop.street, shop.town, _org(rng, shop)]
    if rng.random() < 0.6:
        lines.append(shop.phone)
    lines.append("")
    shown = _date(when.date(), _pick(rng, {"iso": 4, "long": 3, "abbr": 3, "weekday": 1, "slash": 1}))
    stamp = shown + rng.choice((" ", " kl ", ", ")) + f"{when:%H:%M}"
    top = rng.random() < 0.45
    stamp_top = top or rng.random() < 0.6
    if top:
        head = unit if unit != "{}" else "{} kr"
        lines += [head.format(_money(sums.pay, style)).center(width).rstrip(),
                  rng.choice(("Betalt", "Köp", "Totalbelopp")).center(width).rstrip(), ""]
    number_line = f"Kvittonr {_digits(rng, 4)}"
    if stamp_top:
        lines += [stamp, number_line, ""]
    for item in items:
        name, _, weight = item.text.partition("|")
        if weight:
            lines += [*_row(name, _money(item.amount, style), width), f"  {weight}"]
        elif item.quantity > 1:
            lines += _row(f"{item.quantity} x {name}", _money(item.amount, style), width)
            lines += [f"  {_money(item.unit, style)}/st"]
        else:
            lines += _row(name, _money(item.amount, style), width)
    lines.append("")
    if discount:
        lines += _row(rng.choice(("Rabatt", "Avdrag", "Prisnedsättning")), _money(-discount, style), width)
    if sums.rounding:
        if rng.random() < 0.6:
            lines += _row(rng.choice(("Delsumma", "Summa", "Exakt belopp")), _money(sums.due, style), width)
        lines += _row(rng.choice((_rounding_label(rng), "Avrundat")), _money(sums.rounding, style), width)
    total = _pick(rng, {"Totalt": 6, "Total": 3, "Att betala": 3, "Totalsumma": 1, "Summa": 2})
    if total == "Summa" and sums.rounding:
        total = "Totalt"
    lines += _row(total, unit.format(_money(sums.pay, style)), width)
    if rng.random() < 0.5:
        lines += _vat_rows(sums,
                           rng.choice(("Varav moms ({rate} %)", "Moms {rate}%",
                                       "Moms {rate}% ({net})")), width, style)
    else:
        lines += ["", *_vat_table(sums, ("Moms", "Netto", "Moms", "Totalt"), "nvg", width, style)]
    lines += ["", *_payment(rng, method, sums.pay, when, width, style), ""]
    if not stamp_top:
        lines += [number_line, stamp]
    label = rng.choice(("Kassa", "Kassaenhet", "Kassaregister"))
    lines.append(f"{label}: {rng.choice(('Ladan', 'iPad 1', 'K1'))}")
    lines.append(f"Kontrollenhet: {_control(rng)}")
    foot = [
        "Självplock juni-augusti, ring först!", "Tack för att du stöttar småbönder!", "Välkommen åter!",
        "Öppet lör-sön 10-16", "Nästa gårdsdag: lördag 10-15", shop.web,
    ]
    lines += ["", *rng.sample(foot, rng.choice((1, 2, 3)))]
    return _receipt("farm_shop", number, lines, shop, when, sums.pay)


# --- 8. equipment rental ------------------------------------------------------------------------

RENTALS = (
    (Shop("Snöflingans Skiduthyrning", "", "Liftvägen 1", "998 30 Låtsasfjäll", "559000-7011",
          "08-465 004 70", "latsasfjall.example"), "winter"),
    (Shop("SKIDSHOPEN SNÖGUBBEN", "Snögubben i Låtsasfjäll AB", "Dalstationen", "998 31 Låtsasfjäll",
          "556000-7120", "08-465 004 71", "snogubben.example"), "winter"),
    (Shop("Fabelviks Kanot & Kajak", "Fabelviks Friluft AB", "Gästhamnen 4", "992 15 Fabelvik", "559000-7239",
          "08-465 004 72", "fabelkanot.example"), "summer"),
    (Shop("Trampolinas Cykeluthyrning", "", "Färjeläget 2", "992 17 Fabelvik", "556000-7348", "08-465 004 73",
          "trampolinas.example"), "summer"),
)
WINTER = (
    ("Skidpaket vuxen", 36500), ("Skidpaket barn", 21500), ("Snowboardpaket", 39500), ("Hjälm", 7500),
    ("Längdskidor paket", 24500), ("Pjäxor", 16500), ("Pulka", 9500),
)
SUMMER = (
    ("Kanot 2-pers", 44500), ("Kajak enkel", 39500), ("Cykel 7-vxl", 17500), ("Elcykel", 42500),
    ("Flytväst", 4500), ("Barncykel", 11500), ("Cykelkärra", 14500), ("Paddel extra", 5000),
)
GOODS = {
    "winter": (("Skidvalla blå", 12900), ("Slipning + vallning", 34900), ("Goggles", 49900)),
    "summer": (("Vattentät påse 20 l", 24900), ("Karta skärgård", 17900), ("Lagningssats", 8950)),
}


def rental(rng: Random, number: int) -> CheckReceipt:
    """Agreement and receipt in one: rental days, a deposit that is not charged, a line to sign."""
    shop, season = rng.choice(RENTALS)
    width = rng.choice((40, 42, 44, 48))
    months = (1, 2, 3, 4, 12) if season == "winter" else (5, 6, 7, 8, 9)
    when = _when(rng, (8, 18), sundays=True, months=months)
    method = _method(rng, 78, 12, 10)
    style = _pick(rng, {"plain": 5, "space": 5, "point": 1, "dot": 1})
    days = rng.choice((1, 1, 2, 3, 3, 6, 7))
    items = []
    for text, price in rng.sample(WINTER if season == "winter" else SUMMER,
                                  _weighted_count(rng, (3, 4, 3, 1))):
        # Each day after the first costs 60 percent of the first day.
        unit = price + (days - 1) * _percent_off(price, 60)
        items.append(_item(text, rng.choice((1, 1, 2, 2, 3)), unit, 25))
    hired = len(items)
    if rng.random() < 0.3:
        text, price = rng.choice(GOODS[season])
        items.append(_item(text, 1, price, 25))
    percent = rng.choice((10, 15, 20)) if rng.random() < 0.3 else 0
    sums = _sums(items, _percent_off(sum(item.amount for item in items), percent), method == "cash")
    start = when.date()
    if when.hour >= 15 and rng.random() < 0.5:
        start += timedelta(days=1)  # Fetched the evening before the first day.
    end = start + timedelta(days=days - 1)

    date_style = _pick(rng, {"iso": 6, "slash": 2, "short": 2, "dash": 1})
    lines = _centre([shop.name] + ([shop.legal] if shop.legal and rng.random() < 0.5 else []), width)
    lines += _centre([f"{shop.street}, {shop.town}"], width)
    if rng.random() < 0.5:
        lines += _centre([f"{shop.phone} | {shop.web}"[:width]] if width >= 42 else [shop.phone], width)
    lines += ["*" * width]
    lines += [f"{rng.choice(('HYRESAVTAL / KVITTO', 'Uthyrningskvitto', 'KVITTO UTHYRNING'))}"]
    lines += [f"Avtalsnr {_digits(rng, 6)}", f"Hyrestagare: {rng.choice('ABEFHIKLNOS')} {rng.choice(GUESTS)}"]
    period = rng.choice(
        (
            [f"Hyrestid: {_date(start, date_style)} - {_date(end, date_style)}"],
            [f"Ut:   {_date(start, date_style)} 09:00", f"Åter: {_date(end, date_style)} 17:00"],
            [f"Från {_date(start, date_style)}", f"Till {_date(end, date_style)}"],
        )
    )
    lines += [*period, f"Antal dagar: {days}", ""]
    for index, item in enumerate(items):
        text = f"{item.quantity} st {item.text}"
        if index < hired:
            text += f" {days} {'dag' if days == 1 else 'dgr'}"
        if item.quantity > 1 and rng.random() < 0.5:
            lines += [text,
                      *_row(f"     {item.quantity} * {_money(item.unit, style)}", _money(item.amount, style),
                            width)]
        else:
            lines += _row(text, _money(item.amount, style), width)
    lines.append("")
    if sums.discount:
        lines += _row(rng.choice(("Hyra totalt", "Bruttobelopp", "Summa hyra")), _money(sums.gross, style),
                      width)
        label = rng.choice(("Familjerabatt", "Webbrabatt", "Grupprabatt", "Boenderabatt"))
        lines += _row(f"{label} {percent} %", _money(-sums.discount, style), width)
    if sums.rounding:
        lines += _row(_rounding_label(rng), _money(sums.rounding, style), width)
    total = _pick(rng, {"Att betala": 4, "TOTALT": 3, "Summa": 3, "Totalt": 3, "SUMMA ATT BETALA": 2,
                        "Totalpris": 1, "Total SEK": 2})
    if total == "Summa" and (sums.discount or sums.rounding):
        total = "Att betala"
    unit = "" if total.endswith("SEK") else _pick(rng, {"": 5, " kr": 4, " SEK": 2})
    lines += _row(total, _money(sums.pay, style) + unit, width)
    wording = rng.choice(("varav moms {rate}%", "Moms ingår med ({rate}%)", "Moms {rate}% (netto {net})"))
    lines += [*_vat_rows(sums, wording, width, style), ""]
    lines += [*_payment(rng, method, sums.pay, when, width, style), ""]
    if rng.random() < 0.45:
        deposit = rng.choice((50000, 100000, 200000))
        lines += _row(rng.choice(("Deposition (reserverad, ej dragen)", "Deposition mot ID, återfås")),
                      _money(deposit, style), width)
    if rng.random() < 0.5:
        lines += [f"Försenad återlämning: {rng.choice((100, 150, 200))} kr per tim"]
    lines += ["Hyresgästen ansvarar för utrustningen."]
    if rng.random() < 0.5:
        lines += ["", "." * (width - 8), "Hyrestagarens underskrift"]
    clock = f"{when:%H:%M:%S}" if rng.random() < 0.3 else f"{when:%H:%M}"
    lines += ["*" * width]
    label = rng.choice(("Betaldatum: ", "Datum: ", "Utskrivet ", ""))
    lines += [f"{label}{_date(when.date(), date_style)} {clock}"]
    lines += [f"Kassa {rng.randint(1, 3)}   Kvitto {_digits(rng, 5)}", f"Org.nr {shop.org}",
              f"Kontrollenhet {_control(rng)}"]
    return _receipt("rental", number, lines, shop, when, sums.pay)


# --- all receipts -------------------------------------------------------------------------------

LAYOUTS: dict[str, Callable[[Random, int], CheckReceipt]] = {
    "florist": florist,
    "hotel": hotel,
    "bookshop": bookshop,
    "optician": optician,
    "dry_cleaner": dry_cleaner,
    "vet": vet,
    "farm_shop": farm_shop,
    "rental": rental,
}


def generate() -> list[CheckReceipt]:
    """The same 200 receipts every time."""
    receipts = []
    for layout, make in LAYOUTS.items():
        rng = Random(f"{SEED}:{layout}")  # A string seed does not depend on hash randomisation.
        receipts += [make(rng, number) for number in range(1, PER_LAYOUT + 1)]
    return receipts


def fingerprint(receipts: list[CheckReceipt]) -> str:
    """A hash over names, texts and right answers, to show that nothing changed."""
    rows = [{key: asdict(receipt)[key] for key in ("name", "text", "fields")} for receipt in receipts]
    data = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()
