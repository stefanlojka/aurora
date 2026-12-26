"""Count how AURORA did on the councils' real invoices (`scripts/evaluate_council.py`). Counts only."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from ml.datasets.council import FIELDS, LABEL
from ml.evaluation.docile_eval import CORRECT, OUTCOMES, share


def _plain(name: str, value: str) -> str:
    """Spelling that makes no difference to a person: spaces in a number, a curly apostrophe, a full
    stop at the end of a company's name."""
    value = value.replace("\u2019", "'").casefold()
    if name in ("invoice_number", "iban"):
        return re.sub(r"\s", "", value)
    return " ".join(value.split()).rstrip(".")


def outcome(name: str, truths: Sequence[str], value: str | None, flagged: bool) -> str:
    if not value:
        return "missing"
    right = _plain(name, value) in {_plain(name, t) for t in truths}
    return ("correct" if right else "wrong") + ("_flagged" if flagged else "_unflagged")


def _fields(records: Sequence[dict], names: Sequence[str]) -> dict:
    def tally(kinds: Sequence[str]) -> dict:
        return share(records, lambda r: (sum(r["fields"].get(n) in kinds for n in names),
                                         sum(n in r["fields"] for n in names)))

    return {"correct": tally(CORRECT), "wrong_unflagged": tally(("wrong_unflagged",)),
            "outcomes": {k: sum(r["fields"].get(n) == k for r in records for n in names) for k in OUTCOMES}}


def summarize(records: Sequence[dict]) -> dict:
    def right(r: dict) -> bool:
        return r["label"] == LABEL and all(v in CORRECT for v in r["fields"].values())

    return {
        "documents": len(records), "suppliers": len({r["supplier"] for r in records}),
        "scans": sum(r["scan"] for r in records),
        "fields": {"all": _fields(records, FIELDS)} | {n: _fields(records, (n,)) for n in FIELDS},
        # A value for a field the page doesn't print is wrong, but not counted above.
        "found_but_not_printed": dict(Counter(x for r in records for x in r["extra"]).most_common()),
        "every_value_right": share(records, lambda r: (all(v in CORRECT for v in r["fields"].values()), 1)),
        "recognised": share(records, lambda r: (r["label"] == LABEL, 1)),
        "predicted": dict(Counter(r["label"] for r in records).most_common()),
        "wrong_type_accepted": sum(r["accepted"] and r["label"] != LABEL for r in records),
        "sent_to_review": share(records, lambda r: (bool(r["review"]), 1)),
        "without_review_and_something_wrong": sum(not r["review"] and not right(r) for r in records),
        "reasons": dict(Counter(x for r in records for x in set(r["reasons"])).most_common()),
    }


ASKED_TYPE = "classification_low_confidence"


def summarize_others(records: Sequence[dict]) -> dict:
    """Documents that aren't invoices. One is accepted as a type if nobody is asked about the type."""
    accepted = [r for r in records if r["label"] and ASKED_TYPE not in r["reasons"]]
    return {
        "documents": len(records), "scans": sum(r["scan"] for r in records),
        "kinds": dict(Counter(r["supplier"] for r in records).most_common()),
        "predicted": dict(Counter(r["label"] or "failed" for r in records).most_common()),
        "accepted_as": dict(Counter(r["label"] for r in accepted).most_common()),
        "accepted_as_invoice": sum(r["label"] == LABEL for r in accepted),
        "accepted_as_invoice_kinds": dict(Counter(r["supplier"] for r in accepted if r["label"] == LABEL)),
        "sent_to_review": share(records, lambda r: (bool(r["review"]), 1)),
    }


def render(report: dict) -> str:
    r = report["results"]
    lines = [f"{report['split']}: {r['documents']} invoices, {r['suppliers']} suppliers, {r['scans']} scans, "
             f"{report['extractor']}, model {report['model']}", "",
             f"{'field':16}{'printed':>8}{'right':>7}{'':>8}{'missing':>9}"
             f"{'wrong, flagged':>16}{'wrong, no flag':>16}"]
    for n in ("all", *FIELDS):
        f, o = r["fields"][n], r["fields"][n]["outcomes"]
        right = f["correct"]
        lines.append(f"{n:16}{right['of']:8}{right['count']:7}{right['rate'] or 0:8.1%}"
                     f"{o['missing']:9}{o['wrong_flagged']:16}{o['wrong_unflagged']:16}")
    return "\n".join([*lines, "",
        f"every value right: {r['every_value_right']['count']}; recognised as an invoice: "
        f"{r['recognised']['count']}; predicted: {r['predicted']}; "
        f"wrong type accepted: {r['wrong_type_accepted']}",
        f"sent to review: {r['sent_to_review']['count']}; not reviewed with something wrong: "
        f"{r['without_review_and_something_wrong']}",
        f"found though not printed: {r['found_but_not_printed']}", f"reasons: {r['reasons']}",
        *([f"other documents: {report['others']}"] if "others" in report else [])])
