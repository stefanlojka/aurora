"""Made-up shop receipts that train the check for receipts (ml/training/receipt_check.py;
docs/architecture/receipts.md, step 3).

A module of its own, so that the documents of the other types stay exactly as they are. The shops,
goods and amounts are invented; nothing is taken from SROIE's receipts, which only measure the result.
Many real receipts call themselves "tax invoice" or "cash bill", so several layouts here do too.
"""

from __future__ import annotations

import random
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from ml.datasets.synthetic import CITIES, STREETS, SyntheticDocument, Values, ocr_noise

LABEL = "receipt"
NOISE_SHARE = 0.5  # receipts are photographed or scanned, hardly ever sent as text

SHOPS = [
    "Lumora", "Tandika", "Perkiro", "Bellwick", "Oakmere", "Sunhaven", "Merrydown", "Kestrelby",
    "Harbourgate", "Tinmoor", "Marlowick", "Juniper Lane", "Copperfold", "Zentari", "Palmira Bay",
]
KINDS = [
    "Mini Market", "Supermart", "Hardware", "Stationery", "Pharmacy", "Bakery", "Cafe", "Restaurant",
    "Bookshop", "Electrical", "Pet Shop", "Gift Shop", "Seafood Restaurant", "Auto Parts", "Optical",
]
ENDINGS = ["Sdn Bhd", "Sdn. Bhd.", "Enterprise", "Trading", "Ltd", "Limited", "Co", "Pte Ltd", "Inc", ""]
GOODS = [
    "Milk 1L", "White bread", "Eggs 10s", "Rice 5kg", "Bananas", "Green tea", "Iced coffee",
    "Fried noodles", "Chicken rice", "Mineral water 500ml", "Chocolate bar", "A4 paper",
    "Ball pen blue", "Masking tape", "Paint brush 2in", "Wood screws", "LED bulb 9W", "Batteries AA",
    "Shampoo", "Toothpaste", "Hand soap", "Vitamin C", "Plasters", "Envelope", "Glue stick",
    "Hinge 3in", "PVC pipe", "Cat food", "Soup of the day", "Set lunch", "Plain water", "Cheesecake",
    "Paper towel", "Cooking oil 2kg", "Sugar 1kg", "USB cable",
]
STAFF = ["Aina", "Ben", "Cindy", "Dev", "Farah", "Grace", "Hal", "Ivy", "Joe", "Kim", "Mina", "Ravi"]
ROADS = ["Jalan Contoh", "High Street", "Market Road", "Station Lane", "Harbour Walk"]
CASH = ["CASH", "Cash", "Cash tendered", "AMOUNT PAID"]
CHANGE = ["CHANGE", "Change", "Change due", "BALANCE"]
CARDS = ["VISA", "MASTERCARD", "DEBIT CARD", "Credit card"]
MONEY = ["RM", "RM", "", "", "$", "£", "€", "USD ", "EUR ", "GBP "]
CODES = {"£": "GBP", "€": "EUR", "USD ": "USD", "EUR ": "EUR", "GBP ": "GBP"}

def _cents(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


class Receipt(Values):
    def __init__(self, rng: random.Random) -> None:
        super().__init__(rng)
        pick = self.r.choice
        self.shop = " ".join(filter(None, (pick(SHOPS), pick(KINDS), pick(ENDINGS))))
        if self.r.random() < 0.6:
            self.shop = self.shop.upper()
        self.on = self.day()
        self.money = pick(MONEY)

    def digits(self, n: int) -> str:
        return "".join(self.r.choices("0123456789", k=n))

    def some(self, *lines: str, share: float = 0.6) -> list[str]:
        """Each line or not: no receipt prints everything."""
        return [line for line in lines if self.r.random() < share]

    def time(self) -> str:
        clock = f"{self.r.randint(8, 21):02d}:{self.r.randint(0, 59):02d}"
        return self.r.choice([clock, f"{clock}:{self.r.randint(0, 59):02d}", f"{clock} PM"])

    def short_date(self) -> str:
        d: date = self.on
        return self.r.choice([f"{d:%d/%m/%Y}", f"{d:%d/%m/%y}", f"{d:%d-%m-%Y}", f"{d:%Y-%m-%d}",
                              f"{d:%d %b %Y}", f"{d:%d.%m.%Y}"])

    def goods(self, names: list[str], lo: int = 1, hi: int = 60) -> list[tuple[str, int, Decimal]]:
        count = self.r.choice([1, 1, 2, 3, 4, 5, 6, 8, 12])
        return [(name, self.r.choice([1, 1, 1, 2, 3, 6]),
                 Decimal(self.r.randint(lo * 20, hi * 20)) / 20) for name in self.r.sample(names, count)]

    def items(self, goods: list[tuple[str, int, Decimal]]) -> list[str]:
        style = self.r.randrange(4)
        out = []
        for name, n, price in goods:
            line = _cents(n * price)
            if style == 0:
                out.append(f"{name} {n} x {price:.2f} {line:.2f}")
            elif style == 1:
                out += [f"{self.digits(13)} {name}", f"{n} X {price:.2f} {line:.2f} SR"]
            elif style == 2:
                out.append(f"{n} {name.upper()} {line:.2f}")
            else:
                out += [name.upper(), f"  {n}.00 PCS @ {price:.2f}   {line:.2f}"]
        return out

    def header(self) -> list[str]:
        return [self.shop, *self.some(f"({self.digits(6)}-{self.r.choice('AHKTX')})", share=0.4),
                f"{self.r.choice(['No.', 'Lot', 'Unit', ''])} {self.r.randint(1, 180)}, "
                f"{self.r.choice(ROADS)}",
                *self.some(f"{self.digits(5)} {self.r.choice(['Bandar Contoh', 'Eastport', 'Millbrook'])}",
                           f"Tel: 0{self.digits(2)}-{self.digits(7)}", f"GST ID: {self.digits(12)}",
                           f"VAT Reg No {self.digits(9)}", share=0.5)]

    def footer(self) -> list[str]:
        return self.some("THANK YOU", "Please come again", "Goods sold are not returnable",
                         "Have a nice day!", "Keep this receipt for exchange within 7 days",
                         "Follow us online", share=0.35)

    def paid(self, total: Decimal) -> list[str]:
        if self.r.random() < 0.6:
            note = self.r.choice([5, 10, 20, 50, 100])
            cash = Decimal((int(total) // note + 1) * note)
            return [f"{self.r.choice(CASH)} {self.money}{cash:.2f}",
                    f"{self.r.choice(CHANGE)} {self.money}{cash - total:.2f}"]
        return [f"{self.r.choice(CARDS)} {self.money}{total:.2f}",
                *self.some(f"Card No: XXXX XXXX XXXX {self.digits(4)}", f"Approval code {self.digits(6)}")]

    def answer(self, total: Decimal) -> dict[str, str]:
        currency = CODES.get(self.money)
        return {"vendor_name": self.shop, "receipt_date": self.on.isoformat(), "total_amount": f"{total:.2f}",
                **({"currency": currency} if currency else {})}


def _sum(goods: list[tuple[str, int, Decimal]]) -> Decimal:
    return _cents(sum((n * price for _, n, price in goods), Decimal(0)))


def supermarket(v: Receipt):
    goods = v.goods(GOODS)
    total = _sum(goods)
    return [*v.header(), "", *v.some("RECEIPT", "OFFICIAL RECEIPT", share=0.3),
            f"Date: {v.short_date()} {v.time()}",
            f"Cashier: {v.r.choice(STAFF)}  Counter {v.r.randint(1, 9)}  Bill {v.digits(6)}", *v.items(goods),
            *v.some(f"Total qty: {sum(n for _, n, _ in goods)}", f"Sub total {total:.2f}"),
            f"{v.r.choice(['TOTAL', 'Total', 'GRAND TOTAL', 'TOTAL SALES (INCL GST)'])} {v.money}{total:.2f}",
            *v.paid(total),
            *v.some(f"Member points earned: {int(total)}", "GST summary  Amount  Tax"),
            *v.footer()], v.answer(total)


def restaurant(v: Receipt):
    goods = v.goods(GOODS)
    net = _sum(goods)
    service, tax = _cents(net * Decimal("0.10")), _cents(net * Decimal("0.06"))
    total = net + service + tax
    return [*v.header(), f"Table: {v.r.randint(1, 40)}  Pax: {v.r.randint(1, 8)}",
            f"Server: {v.r.choice(STAFF)}", f"{v.short_date()} {v.time()}",
            v.r.choice(["DINE IN", "TAKE AWAY", ""]),
            *v.items(goods), f"Subtotal {net:.2f}", f"Service charge 10% {service:.2f}", f"GST 6% {tax:.2f}",
            f"{v.r.choice(['TOTAL', 'Total due', 'Nett total', 'BILL TOTAL'])} {v.money}{total:.2f}",
            *v.paid(total), *v.footer()], v.answer(total)


def tax_invoice(v: Receipt):
    """A till receipt that calls itself an invoice, as many do."""
    goods = v.goods(GOODS, 2, 150)
    net = _sum(goods)
    tax = _cents(net * Decimal("0.06"))
    total = net + tax
    number = f"{v.r.choice(['CS', 'INV', 'SI', 'A', 'POS'])}{v.digits(v.r.choice([5, 6, 8]))}"
    return [*v.header(), v.r.choice(["TAX INVOICE", "SIMPLIFIED TAX INVOICE", "CASH SALES", "INVOICE"]),
            f"{v.r.choice(['Invoice No', 'Inv no.', 'Doc No', 'Receipt #'])}: {number}",
            f"Date: {v.short_date()}  Time: {v.time()}", *v.some(f"Cashier: {v.r.choice(STAFF)}",
                                                                 f"Salesperson: {v.r.choice(STAFF)}"),
            "Description  Qty  U/Price  Amount", *v.items(goods),
            f"Total excluding GST {net:.2f}", f"GST @6% {tax:.2f}",
            f"{v.r.choice(['Total inclusive of GST', 'TOTAL', 'Total Amount Payable'])} {v.money}{total:.2f}",
            *v.paid(total), *v.footer()], v.answer(total)


def cash_bill(v: Receipt):
    """The slip of a small shop: few words, filled in by hand or by a simple till."""
    goods = v.goods(GOODS, 1, 90)
    total = _sum(goods)
    return [*v.header(), v.r.choice(["CASH BILL", "CASH SALE", "RECEIPT"]), f"No. {v.digits(5)}",
            f"Date {v.short_date()}", *v.some("M/S: Cash", "Qty  Particulars  Amount"), *v.items(goods),
            f"Total {v.money}{total:.2f}",
            *v.some("Goods sold are not returnable and refundable", "Received by", "E. & O. E."),
            ], v.answer(total)


def fuel(v: Receipt):
    price = Decimal(v.r.randint(180, 230)) / 100
    total = Decimal(v.r.choice([20, 30, 40, 50, 60, 80, 100]))
    return [*v.header(), *v.some("Self service station", f"Site {v.digits(4)}"),
            f"{v.short_date()} {v.time()}", f"Receipt No {v.digits(7)}", f"Pump {v.r.randint(1, 12)}",
            f"{v.r.choice(['UNLEADED 95', 'DIESEL', 'SUPER 97'])} {total / price:.2f} litre @ {price:.2f}",
            f"TOTAL {v.money}{total:.2f}", *v.paid(total),
            *v.some("Loyalty card no. " + v.digits(10), "Drive safely"), *v.footer()], v.answer(total)


def rounded(v: Receipt):
    goods = v.goods(GOODS)
    before = _sum(goods) + Decimal(v.r.choice([1, 2, 3, 4])) / 100
    total = Decimal(round(before * 20)) / 20
    return [*v.header(), f"Trans: {v.digits(8)}  Reg: {v.r.randint(1, 9)}  {v.short_date()}  {v.time()}",
            *v.items(goods), f"{v.r.choice(['Total', 'Amount'])} {before:.2f}",
            f"Rounding adjustment {total - before:.2f}",
            f"{v.r.choice(['Rounded total', 'Total rounded', 'NET TOTAL'])} {v.money}{total:.2f}",
            *v.paid(total), f"Items: {len(goods)}", *v.footer()], v.answer(total)


def parking(v: Receipt):
    """No goods, hardly any of the others' words. Held out for 1.8.0, which missed most of them."""
    total = Decimal(v.r.randint(2, 60)) / 2
    return [v.shop, f"{v.r.choice(CITIES)} {v.r.choice(STREETS)}", f"Ticket {v.digits(9)}",
            f"Entry {v.on:%d/%m/%Y} 08:{v.r.randint(10, 59)}",
            f"Exit {v.on:%d/%m/%Y} 17:{v.r.randint(10, 59)}",
            f"Duration {v.r.randint(1, 8)} h {v.r.randint(1, 59)} min", f"Fee {v.money}{total:.2f}",
            f"Total {v.money}{total:.2f}", f"{v.r.choice(['VISA', 'CASH'])} {v.money}{total:.2f}",
            "Payment received"], v.answer(total)


def taxi(v: Receipt):
    """Held out since 1.9.0."""
    fare = Decimal(v.r.randint(60, 900)) / 10
    extra = Decimal(v.r.choice([0, 0, 1, 2, 5]))
    total = fare + extra
    v.shop = f"{v.r.choice(SHOPS)} {v.r.choice(['Taxi', 'Cabs', 'Taxi Service', 'Radio Cars'])}"
    start = v.r.randint(6, 22)
    return [v.shop, v.r.choice(["Trip receipt", "Passenger receipt", "Fare receipt"]),
            f"Cab no. {v.digits(4)}  Driver {v.digits(5)}", f"{v.short_date()}",
            f"Start {start:02d}:{v.r.randint(0, 29):02d}  End {start:02d}:{v.r.randint(30, 59)}",
            f"From {v.r.choice(STREETS)}", f"To {v.r.choice(STREETS)}, {v.r.choice(CITIES)}",
            f"Distance {v.r.randint(10, 300) / 10} km", f"Fare {v.money}{fare:.2f}",
            f"{v.r.choice(['Extras', 'Tolls', 'Booking fee'])} {v.money}{extra:.2f}",
            f"{v.r.choice(['Total fare', 'Total', 'Amount paid'])} {v.money}{total:.2f}",
            *v.some(f"Paid by {v.r.choice(['card', 'cash'])}", "Thank you for riding with us",
                    f"Lost property: 0{v.digits(2)}-{v.digits(7)}")], v.answer(total)


def card_slip(v: Receipt):
    """Held out since 1.9.0: what a card terminal prints, without the shop's own receipt."""
    total = Decimal(v.r.randint(300, 40000)) / 100
    return [v.shop, v.r.choice(CITIES), f"Merchant ID {v.digits(10)}", f"Terminal ID {v.digits(8)}",
            f"{v.short_date()} {v.time()}", f"Batch {v.digits(6)}  Trace {v.digits(6)}",
            v.r.choice(["SALE", "PURCHASE"]), f"{v.r.choice(CARDS)} **** **** **** {v.digits(4)}",
            v.r.choice(["Contactless", "Chip", "Chip and PIN"]), f"AMOUNT {v.money}{total:.2f}",
            f"APPROVED  Auth code {v.digits(6)}",
            *v.some("No signature required", "Please keep this copy for your records", "CUSTOMER COPY"),
            ], v.answer(total)


# (name, layout, held out). In training, each layout is as likely as the others.
LAYOUTS = [("receipt_supermarket", supermarket, False), ("receipt_restaurant", restaurant, False),
           ("receipt_tax_invoice", tax_invoice, False), ("receipt_cash_bill", cash_bill, False),
           ("receipt_fuel", fuel, False), ("receipt_rounded", rounded, False),
           ("receipt_parking", parking, False), ("receipt_taxi", taxi, True),
           ("receipt_card_slip", card_slip, True)]


def generate(n: int, seed: int, *, allow_holdout: bool, id_offset: int = 0) -> list[SyntheticDocument]:
    """As generate_corpus: with `allow_holdout`, a third use a layout that isn't in training."""
    rng = random.Random(f"receipts {seed}")
    docs = []
    for i in range(n):
        held_out = allow_holdout and rng.random() < 0.33
        name, layout, _ = rng.choice([x for x in LAYOUTS if x[2] == held_out])
        lines, fields = layout(Receipt(rng))
        text, tags = "\n".join(lines), []
        noisy = rng.random() < NOISE_SHARE
        if noisy:
            text, tags = ocr_noise(text, rng, rng.uniform(0.01, 0.05)), ["ocr_noise"]
        docs.append(SyntheticDocument(f"rec-{id_offset + i:05d}", LABEL, name, [text], fields, noisy=noisy,
                                      holdout_template=held_out, tags=tags))
    return docs
