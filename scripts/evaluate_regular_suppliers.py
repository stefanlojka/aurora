"""Play through how AURORA gets to know the suppliers of an office (docs/ai-ml.md).

    python scripts/evaluate_regular_suppliers.py --data data/external/council-seventh-regular/council-invoices

Each council is an office of its own. Its invoices arrive in the order of the meetings, and after each
one a person approves the right supplier name and account. `regular.json` beside the readings has, for
each invoice, the office, the day, the supplier, and the account as printed. Counts only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from ml.datasets import council  # noqa: E402
from ml.evaluation import council_eval as E  # noqa: E402
from ml.extraction import bank_account  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION  # noqa: E402
from scripts.evaluate_council import PACKAGE  # noqa: E402
from scripts.evaluate_docile import GivenType, Stored, routed  # noqa: E402
from scripts.measure_reviews import load as load_model  # noqa: E402
from scripts.measure_reviews import reasons  # noqa: E402
from workers.inference.engine import LoadedModel, infer  # noqa: E402

RECEIVED = date(2026, 12, 27)
REGULAR = 3  # the memory can answer from a supplier's third invoice on
NEW_ACCOUNT = "supplier_account_new"


@dataclass
class Memory:
    """The approved invoices of one office. Compares names and accounts as the database does
    (migration 0021); tests/integration/test_known_suppliers.py holds the two against each other."""

    approved: list[tuple[str, str, str]] = field(default_factory=list)

    @staticmethod
    def _name(vendor: str) -> str:
        return " ".join(vendor.split()).lower()

    def approve(self, vendor: str, iban: str = "", account: str = "") -> None:
        self.approved.append((self._name(vendor), iban, account))

    def look_up(self, vendor: str, iban: str = "", account: str = "") -> tuple[int, bool]:
        """How many approved invoices have this vendor and account; whether the account is new."""
        earlier = [(i, a) for name, i, a in self.approved if name == self._name(vendor)]
        same = [bool((iban and i == iban and (not account or a in ("", account)))
                     or (account and a == account and (not iban or i == iban))) for i, a in earlier]
        neither = [not (iban or account or i or a) for i, a in earlier]
        return sum(same), bool(earlier) and not any(s or n for s, n in zip(same, neither, strict=True))


def _account(values: dict) -> tuple[str, str]:
    sort_code = bank_account.sort_code(values.get("sort_code") or "")
    number = bank_account.account_number(values.get("account_number") or "")
    return values.get("iban") or "", f"{sort_code} {number}" if sort_code and number else ""


def judge(model: LoadedModel, doc: council.CouncilInvoice, memory: Memory) -> dict:
    """One invoice, with and without what the office has approved so far."""
    truths = doc.fields.get("vendor_name")
    if doc.error:
        return {"name": "missing" if truths else None, "review": (True, True), "asked": (False, False),
                "account_question": False, "account_read": ("", ""), "vendor": None, "why": []}
    pages = [(p["page_number"], p["text"], p["confidence"]) for p in doc.pages]
    output = infer(model, pages, Stored(doc.pages), doc.name, "measured")
    given = infer(replace(model, classifier=GivenType()), pages, Stored(doc.pages), doc.name, "measured")
    values = {f.name: f.value for f in given.fields if f.value}
    vendor, account = values.get("vendor_name"), _account(values)
    approvals, is_new = memory.look_up(vendor, *account) if vendor else (0, False)
    if not any(account):
        approvals = 0
    known = {"supplier_approvals": approvals, "account_is_new": is_new}
    # The type decides about a review, but the questions about the name are those of an invoice.
    as_invoice = output.classification.label == council.LABEL
    first, now = routed(model, given, RECEIVED), routed(model, given, RECEIVED, **known)
    review = (routed(model, output, RECEIVED).review_required,
              routed(model, output, RECEIVED, **(known if as_invoice else {})).review_required)
    asked = tuple("vendor_name" in r.field_reasons for r in (first, now))
    right = None if truths is None else E.outcome("vendor_name", truths, vendor, asked[1]).split("_")[0]
    return {"name": right, "review": review, "asked": asked, "vendor": vendor, "account_read": account,
            "account_question": any(why == NEW_ACCOUNT for _, why in reasons(now)),
            "why": [why for name, why in reasons(now) if name == "vendor_name"]}


def play(model: LoadedModel, docs: Sequence[council.CouncilInvoice], facts: dict[str, dict]) -> list[dict]:
    offices: dict[str, Memory] = {}
    seen: Counter = Counter()
    accounts: dict[tuple[str, str], list[tuple[str, str]]] = {}
    records = []
    for doc in sorted(docs, key=lambda d: (facts[d.name]["date"], d.name)):
        fact = facts[doc.name]
        memory, who = offices.setdefault(fact["office"], Memory()), (fact["office"], fact["supplier"])
        printed = _account(fact)
        record = judge(model, doc, memory)
        seen[who] += 1
        earlier = accounts.setdefault(who, [])
        record |= {"document": doc.name, "office": fact["office"], "nth": seen[who],
                   "account_printed": any(printed), "account_right": record["account_read"] == printed,
                   "account_changed": any(printed) and bool(earlier) and printed not in earlier}
        records.append(record)
        # The person keeps a name that is right, and otherwise types the supplier's usual one.
        memory.approve(record["vendor"] if record["name"] == "correct" else fact["typed"], *printed)
        earlier.append(printed)
    return records


def summarize(records: Sequence[dict]) -> dict:
    def count(test) -> int:
        return sum(bool(test(r)) for r in records)

    regular = [r for r in records if r["nth"] >= REGULAR and r["name"] == "correct" and r["asked"][0]]
    left = [r for r in regular if r["asked"][1]]
    return {
        "documents": len(records),
        # Counts only: the reports are public and don't name the offices.
        "invoices_per_office": sorted(Counter(r["office"] for r in records).values(), reverse=True),
        "third_or_later": count(lambda r: r["nth"] >= REGULAR),
        "names": dict(Counter(r["name"] or "not printed" for r in records)),
        "wrong_name_without_question": {
            "without_memory": count(lambda r: r["name"] == "wrong" and not r["asked"][0]),
            "with_memory": count(lambda r: r["name"] == "wrong" and not r["asked"][1])},
        "wrong_name_let_through_by_memory": count(
            lambda r: r["name"] == "wrong" and r["asked"][0] and not r["asked"][1]),
        "questions_about_a_right_name": {
            "all": count(lambda r: r["name"] == "correct" and r["asked"][0]),
            "from_the_third_invoice": len(regular), "answered": len(regular) - len(left),
            "left_no_account_printed": sum(not r["account_printed"] for r in left),
            "left_account_misread": sum(r["account_printed"] and not r["account_right"] for r in left),
            "left_reasons": dict(Counter(why for r in left for why in set(r["why"])).most_common())},
        "new_question_about_a_right_name": count(
            lambda r: r["name"] == "correct" and not r["asked"][0] and r["asked"][1]),
        "sent_to_review": {"without_memory": count(lambda r: r["review"][0]),
                           "with_memory": count(lambda r: r["review"][1])},
        "skips_review_because_of_memory": count(lambda r: r["review"][0] and not r["review"][1]),
        "review_because_of_memory": count(lambda r: not r["review"][0] and r["review"][1]),
        "accounts": {"printed": count(lambda r: r["account_printed"]),
                     "read_right": count(lambda r: r["account_printed"] and r["account_right"]),
                     "changed": count(lambda r: r["account_changed"]),
                     "changed_and_asked": count(lambda r: r["account_changed"] and r["account_question"]),
                     "asked_though_unchanged": count(
                         lambda r: r["account_question"] and not r["account_changed"])},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, default=PACKAGE)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="write the counts there as JSON")
    parser.add_argument("--records", type=Path, help="write each invoice's result there; never commit it")
    args = parser.parse_args(argv)
    model, _metadata = load_model(args.package, any_rules=True)
    docs, _left_out = council.load(args.data, "test")
    facts = json.loads((args.data / "regular.json").read_text())
    records = play(model, docs, facts)
    report = {"extractor": EXTRACTOR_VERSION, "model": model.version, "received": RECEIVED.isoformat(),
              "results": summarize(records)}
    text = json.dumps(report, indent=2, sort_keys=True)
    print(text)
    if args.out:
        args.out.write_text(text + "\n")
    if args.records:
        args.records.write_text(json.dumps(records, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
