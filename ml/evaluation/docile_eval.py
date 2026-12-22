"""Count how AURORA did on DocILE's real invoices, as fixed in docs/evaluation/external-docile.md.

`scripts/evaluate_docile.py` runs every document through the application and hands one record per
document to `summarize`. Nothing here has a value read from a document: the results are counts.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Sequence

import numpy as np

from ml.datasets.docile import DOCUMENT_SOURCES, FIELDS, LABEL
from ml.evaluation.metrics import _eq

DRAWS, SEED = 2000, 43
AUDIT, AUDIT_SEED = 40, 43
CORRECT = ("correct_unflagged", "correct_flagged")
OUTCOMES = (*CORRECT, "wrong_flagged", "wrong_unflagged", "missing")


def matches(name: str, truth: str, value: str) -> bool:
    if name == "invoice_number":  # the gold value has no spaces
        value = "".join(value.split())
    return _eq(truth, value)


def outcome(name: str, truth: str, value: str | None, flagged: bool) -> str:
    if not value:
        return "missing"
    return ("correct" if matches(name, truth, value) else "wrong") + ("_flagged" if flagged else "_unflagged")


def _rate(k: int, n: int) -> float | None:
    return round(k / n, 4) if n else None


def _interval(hits: Sequence[int], totals: Sequence[int]) -> list[float] | None:
    """95% interval of a share, resampling whole documents. With no hit, or only hits, it would be
    empty, so then there is none."""
    if not 0 < sum(hits) < sum(totals):
        return None
    h, t = np.array(hits, dtype=float), np.array(totals, dtype=float)
    idx = np.random.default_rng(SEED).integers(0, len(h), (DRAWS, len(h)))
    lo, hi = np.percentile(h[idx].sum(axis=1) / np.maximum(t[idx].sum(axis=1), 1), [2.5, 97.5])
    return [round(float(lo), 4), round(float(hi), 4)]


def share(records: Sequence[dict], counts: Callable[[dict], tuple[int, int]]) -> dict:
    pairs = [counts(r) for r in records]
    k, n = sum(h for h, _ in pairs), sum(t for _, t in pairs)
    return {"count": k, "of": n, "rate": _rate(k, n), "ci95": _interval(*zip(*pairs, strict=True)) if pairs
            else None}


def _type(records: Sequence[dict]) -> dict:
    accepted = [r for r in records if r["accepted"]]
    return {
        "documents": len(records),
        "failed": sum(r["label"] is None for r in records),
        "predicted": dict(Counter(r["label"] for r in records if r["label"]).most_common()),
        "recognised": share(records, lambda r: (r["label"] == LABEL, 1)),
        "accepted_as_invoice": share(records, lambda r: (r["accepted"] and r["label"] == LABEL, 1)),
        "accepted_as_another_type": share(records, lambda r: (r["accepted"] and r["label"] != LABEL, 1)),
        "accepted": dict(Counter(r["label"] for r in accepted).most_common()),
    }


def _fields(records: Sequence[dict], key: str = "fields") -> dict:
    def one(names: Sequence[str]) -> dict:
        def tally(kinds: Sequence[str]) -> Callable[[dict], tuple[int, int]]:
            return lambda r: (sum(r[key].get(n) in kinds for n in names), sum(n in r[key] for n in names))

        return {"labelled": sum(n in r[key] for r in records for n in names),
                "correct": share(records, tally(CORRECT)),
                "wrong_unflagged": share(records, tally(("wrong_unflagged",))),
                "printed_value_in_text": sum(bool(r["in_text"].get(n)) for r in records for n in names),
                "outcomes": {k: sum(r[key].get(n) == k for r in records for n in names) for k in OUTCOMES}}

    return {"all": one(tuple(FIELDS)), **{n: one((n,)) for n in FIELDS}}


def _reviews(records: Sequence[dict]) -> dict:
    """The whole way through the application: who has to look at a document, and was it needed?"""
    def right(r: dict) -> bool:
        return r["label"] == LABEL and all(v in CORRECT for v in r["routed"].values())

    straight = [r for r in records if r["label"] and not r["review"]]
    return {
        "sent_to_review": share(records, lambda r: (bool(r["review"]), 1)),
        "unnecessary": share(records, lambda r: (bool(r["review"]) and right(r), 1)),
        "without_review": len(straight),
        "without_review_and_something_labelled_wrong": sum(not right(r) for r in straight),
        "reasons": dict(Counter(x for r in records for x in set(r["reasons"])).most_common()),
        "reasons_of_unnecessary": dict(Counter(
            x for r in records if r["review"] and right(r) for x in set(r["reasons"])).most_common()),
    }


def _reading(records: Sequence[dict]) -> dict:
    pages = [p for r in records for p in r["pages"]]
    seconds = sorted(r["seconds"] for r in records)
    return {
        "pages": len(pages),
        "by_method": dict(Counter(p["method"] for p in pages).most_common()),
        "text_checked_against_picture": sum(p["picture"] == "read" for p in pages),
        "picture_not_read": sum(p["picture"] == "failed" for p in pages),
        "failed_documents": dict(Counter(r["error"] for r in records if r["error"]).most_common()),
        "seconds_per_document": {f"p{q}": round(float(np.percentile(seconds, q)), 2) for q in (50, 95)}
        | {"max": round(seconds[-1], 2)} if seconds else {},
        "seconds_per_page": round(sum(seconds) / len(pages), 2) if pages else None,
    }


def _two_totals(records: Sequence[dict]) -> dict:
    """Documents where the amount due and the gross total differ. Which one is right isn't fixed, so
    they aren't scored; this counts which one was taken."""
    return dict(Counter(r["two_totals"] for r in records if r["two_totals"]).most_common())


def summarize(records: Sequence[dict]) -> dict:
    """`records`: one per document, with `label` (None if the reading failed), `accepted`, `fields`
    and `routed` (labelled field -> outcome; the flags of the extractor, and those of the whole
    application), `in_text`, `review`, `reasons`, `pages`, `seconds`, `error`, `source`,
    `document_type`, `two_totals`."""
    def part(chosen: Sequence[dict]) -> dict:
        return {"type": _type(chosen), "fields": _fields(chosen), "reviews": _reviews(chosen)}

    return part(records) | {
        "fields_with_all_flags": _fields(records, "routed"),
        "two_different_totals": _two_totals(records),
        "reading": _reading(records),
        "by_source": {s: part([r for r in records if r["source"] == s]) for s in DOCUMENT_SOURCES},
        "type_by_document_type": {
            t: {k: v for k, v in _type([r for r in records if r["document_type"] == t]).items()
                if k in ("documents", "failed", "predicted", "accepted")}
            for t in sorted({r["document_type"] for r in records})},
    }


def audit_sample(records: Sequence[dict]) -> list[tuple[str, str, str]]:
    """(document, field, outcome) of the wrong-and-unflagged and missing values to look at by hand."""
    found = sorted((r["doc_id"], n, v) for r in records for n, v in r["fields"].items()
                   if v in ("wrong_unflagged", "missing"))
    return sorted(random.Random(AUDIT_SEED).sample(found, min(AUDIT, len(found))))
