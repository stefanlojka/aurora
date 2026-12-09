"""Evaluate a packaged model and the rule-based extractor on an external dataset (ADR 0011).

Everything here measures; nothing tunes. The numbers answer three questions:

* Classification: does the model recognise these documents, and how many would it accept
  automatically (confidence at or above the package's threshold) versus send to review?
* Extraction: given the right type, how often are the fields we can score correct, and how
  many *wrong* values would carry no review flag? That last number is the one that matters
  for safety. A missing required value or a value below the field threshold is flagged, and
  approval is blocked until a reviewer resolves it. A wrong value at or above the threshold,
  with no extractor hint, is shown unflagged, so it is approved unless a reviewer happens
  to notice it (and accepted with no human at all when the document is not routed to
  review).
* Coverage: what could not be scored, and why.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import date

import numpy as np

from ml.datasets.cuad import ExternalDocument, normalize_party
from ml.evaluation import metrics as M
from ml.evaluation.metrics import bootstrap_ci
from ml.extraction.extractor import RuleBasedExtractor

PARTY_FIELDS = ("party_a", "party_b")


def _unflagged(e, threshold: float) -> bool:
    """Would routing leave this value without a field flag (backend/app/workflows/routing.py)?"""
    return e.confidence is not None and e.confidence >= threshold and not e.review_hints


def _rate(k: int, n: int) -> float | None:
    return round(k / n, 4) if n else None


def _ci(hits: Sequence[bool]) -> list[float] | None:
    if not hits:
        return None
    lo, hi = bootstrap_ci(np.array(hits, dtype=float), np.ones(len(hits)))
    return [round(lo, 4), round(hi, 4)]


def classify(docs: Sequence[ExternalDocument], classifier, threshold: float) -> dict:
    proba = classifier.predict_proba([d.text for d in docs])
    labels = classifier.labels
    preds = [labels[int(i)] for i in proba.argmax(axis=1)]
    conf = proba.max(axis=1)
    correct = [p == d.label for p, d in zip(preds, docs, strict=True)]
    accepted = conf >= threshold
    n = len(docs)
    return {
        "n": n,
        "accuracy": _rate(sum(correct), n),
        "accuracy_ci95": _ci(correct),
        "predicted": dict(Counter(preds).most_common()),
        "threshold": threshold,
        "auto_accepted": int(accepted.sum()),
        "auto_accepted_correct": int(sum(a and c for a, c in zip(accepted, correct, strict=True))),
        "auto_accepted_wrong": int(sum(a and not c for a, c in zip(accepted, correct, strict=True))),
        "sent_to_review": int((~accepted).sum()),
        "confidence_quantiles": {
            q: round(float(np.quantile(conf, q / 100)), 4) for q in (10, 50, 90)
        } if n else {},
    }


def _swapped(iso: str) -> str | None:
    d = date.fromisoformat(iso)
    try:
        return date(d.year, d.day, d.month).isoformat() if d.day <= 12 else None
    except ValueError:
        return None


def _date_field(name: str, docs, found, threshold: float) -> dict:
    records, hits, swaps, wrong_unflagged, predicted_without_gold = [], [], 0, 0, 0
    for d, f in zip(docs, found, strict=True):
        e = f.get(name)
        pred = e.value if e else None
        truth = d.fields.get(name)
        if truth is None:
            predicted_without_gold += pred is not None
            continue
        records.append((name, truth, pred, e.confidence if e else None))
        ok = pred is not None and M._eq(truth, pred)
        hits.append(ok)
        if pred is not None and not ok:
            swaps += _swapped(pred) == truth
            wrong_unflagged += _unflagged(e, threshold)
    scored = M.extraction_metrics(records)["per_field"].get(name) if records else None
    return {
        "gold": len(records),
        "scores": scored,
        "recall_ci95": _ci(hits),
        "wrong_unflagged": wrong_unflagged,
        "wrong_day_month_swapped": swaps,
        "predicted_on_docs_without_gold": predicted_without_gold,
    }


def _party_field(name: str, docs, found, threshold: float) -> dict:
    predicted = exact = overlap = wrong_unflagged = 0
    hits = []
    for d, f in zip(docs, found, strict=True):
        if not d.parties:
            continue
        e = f.get(name)
        if not e or not e.value:
            hits.append(False)
            continue
        predicted += 1
        p = normalize_party(e.value)
        ok = p in d.parties
        exact += ok
        hits.append(ok)
        overlap += ok or any(g in p or p in g for g in d.parties if len(g) > 3)
        wrong_unflagged += (not ok) and _unflagged(e, threshold)
    n = len(hits)
    return {
        "docs_with_gold": n,
        "predicted": predicted,
        "matches_an_annotated_party": exact,
        "match_rate_when_predicted": _rate(exact, predicted),
        "found_rate": _rate(exact, n),
        "found_rate_ci95": _ci(hits),
        "near_misses": overlap - exact,
        "wrong_unflagged": wrong_unflagged,
    }


def extract(docs: Sequence[ExternalDocument], extractor: RuleBasedExtractor,
            threshold: float, date_fields: Sequence[str]) -> dict:
    found = [{e.name: e for e in extractor.extract(d.label, d.pages)} for d in docs]
    out = {name: _date_field(name, docs, found, threshold) for name in date_fields}
    out |= {name: _party_field(name, docs, found, threshold) for name in PARTY_FIELDS}
    return {"field_threshold": threshold, "fields": out}


def evaluate(docs: Sequence[ExternalDocument], classifier, extractor: RuleBasedExtractor,
             thresholds: dict, date_fields: Sequence[str]) -> dict:
    return {
        "classification": classify(docs, classifier, thresholds["classification"]),
        "extraction_given_type": extract(docs, extractor, thresholds["field"], date_fields),
    }
