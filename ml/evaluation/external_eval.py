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
  An empty optional field is only flagged when its label is printed with a value after it
  (`likely_missed`): how many missed values that catches, and how often it warns although
  no value is annotated.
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
from ml.extraction import missed
from ml.extraction.extractor import FIELDS, LIKELY_MISSED, RuleBasedExtractor

DATE_FIELDS = frozenset(f.name for fields in FIELDS.values() for f in fields if f.kind == "date")
PARTY_FIELDS = ("party_a", "party_b")


def _unflagged(e, threshold: float) -> bool:
    """Would routing leave this value without a field flag (app/workflows/processing/routing.py)?"""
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


def _normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


def _field(name: str, docs, found, threshold: float) -> dict:
    """Exact match on normalized values, for any field with one gold value per document."""
    is_date = name in DATE_FIELDS
    records, hits, swaps, wrong_unflagged, predicted_without_gold = [], [], 0, 0, 0
    correct_flagged = 0  # the cost of flags: correct values a reviewer still has to check
    printed = in_text = 0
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
        correct_flagged += ok and not _unflagged(e, threshold)
        if pred is not None and not ok:
            swaps += is_date and _swapped(pred) == truth
            wrong_unflagged += _unflagged(e, threshold)
        if name in d.printed:
            printed += 1
            in_text += _normalized(d.printed[name]) in _normalized(d.text)
    scored = M.extraction_metrics(records)["per_field"].get(name) if records else None
    out = {
        "gold": len(records),
        "scores": scored,
        "recall_ci95": _ci(hits),
        "wrong_unflagged": wrong_unflagged,
        "correct_flagged": correct_flagged,
        "wrong_day_month_swapped": swaps if is_date else None,
        "predicted_on_docs_without_gold": predicted_without_gold,
    }
    if printed:
        # Separates OCR from the rules: a value the OCR text doesn't contain can't be found.
        out["printed_value_in_text"] = {"docs": printed, "found": in_text,
                                        "rate": _rate(in_text, printed)}
    return out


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


def _found(docs: Sequence[ExternalDocument], extractor: RuleBasedExtractor) -> list[dict]:
    return [{e.name: e for e in extractor.extract(d.label, d.pages, d.page_confidences,
                                                  d.page_words, d.page_boxes)}
            for d in docs]


def extract(docs: Sequence[ExternalDocument], extractor: RuleBasedExtractor,
            threshold: float, fields: Sequence[str], party_fields: Sequence[str] = ()) -> dict:
    found = _found(docs, extractor)
    out = {name: _field(name, docs, found, threshold) for name in fields}
    out |= {name: _party_field(name, docs, found, threshold) for name in party_fields}
    return {"field_threshold": threshold, "fields": out}


def likely_missed(docs: Sequence[ExternalDocument], extractor: RuleBasedExtractor) -> dict:
    """Empty optional fields, with and without the warning that a value was likely missed."""
    out = {}
    found = _found(docs, extractor)
    for name in missed.LABELS:
        counts = {"missed": 0, "missed_with_warning": 0, "no_gold_and_empty": 0,
                  "no_gold_with_warning": 0}
        for d, f in zip(docs, found, strict=True):
            e = f.get(name)
            if e is None or e.value:
                continue
            empty, warned = (("missed", "missed_with_warning") if name in d.fields
                             else ("no_gold_and_empty", "no_gold_with_warning"))
            counts[empty] += 1
            counts[warned] += LIKELY_MISSED in e.review_hints
        if any(name in f for f in found):
            out[name] = counts
    return out


def by_group(docs: Sequence[ExternalDocument], classifier, extractor: RuleBasedExtractor,
             thresholds: dict, fields: Sequence[str]) -> dict:
    """Per layout: a source with few layouts can look good on average and fail on one."""
    groups: dict[str, list[int]] = {}
    for i, d in enumerate(docs):
        groups.setdefault(d.group, []).append(i)
    proba = classifier.predict_proba([d.text for d in docs])
    labels = classifier.labels
    found = _found(docs, extractor)
    out = {}
    for g, idx in sorted(groups.items(), key=lambda kv: (len(kv[0]), kv[0])):
        right = [labels[int(proba[i].argmax())] == docs[i].label for i in idx]
        accepted = [bool(proba[i].max() >= thresholds["classification"]) for i in idx]
        per_field = {}
        for name in fields:
            scored = [i for i in idx if name in docs[i].fields]
            if scored:
                correct = sum(1 for i in scored if found[i].get(name) and found[i][name].value
                              and M._eq(docs[i].fields[name], found[i][name].value))
                per_field[name] = [correct, len(scored)]
        out[g] = {"n": len(idx), "classified_correctly": sum(right),
                  "auto_accepted": int(sum(accepted)), "fields_correct": per_field}
    return out


def _group_ci(hits: Sequence[bool], groups: Sequence[str], *, n: int = 2000,
              seed: int = 0) -> list[float] | None:
    """95% interval of the share of hits, resampling whole groups (all of a sender's letters
    together): documents from one sender share a layout, so they aren't independent."""
    if not hits:
        return None
    names = sorted(set(groups))
    k = np.array([sum(h for h, g in zip(hits, groups, strict=True) if g == name) for name in names],
                 dtype=float)
    m = np.array([sum(1 for g in groups if g == name) for name in names], dtype=float)
    idx = np.random.default_rng(seed).integers(0, len(names), (n, len(names)))
    ratio = k[idx].sum(axis=1) / m[idx].sum(axis=1)
    lo, hi = np.percentile(ratio, [2.5, 97.5])
    return [round(float(lo), 4), round(float(hi), 4)]


def by_group_intervals(docs: Sequence[ExternalDocument], classifier,
                       extractor: RuleBasedExtractor, thresholds: dict,
                       fields: Sequence[str]) -> dict:
    """The main figures with intervals that resample groups instead of documents.

    A count of 0 gives a bootstrap interval of 0 to 0, which says nothing; for it,
    `zero_upper_95` is the one-sided 95% bound on the rate if the groups were independent
    draws with one document each: 1 - 0.05^(1/groups). It is a rough bound, not a measured one.
    """
    proba = classifier.predict_proba([d.text for d in docs])
    labels = classifier.labels
    groups = [d.group for d in docs]
    right = [labels[int(p.argmax())] == d.label for p, d in zip(proba, docs, strict=True)]
    accepted = [bool(p.max() >= thresholds["classification"]) for p in proba]
    wrong_accepted = [a and not r for a, r in zip(accepted, right, strict=True)]
    found = _found(docs, extractor)
    n_groups = len(set(groups))
    out = {
        "groups": n_groups,
        "accuracy_ci95": _group_ci(right, groups),
        "auto_accepted_ci95": _group_ci(accepted, groups),
        "auto_accepted_wrong_ci95": _group_ci(wrong_accepted, groups),
        "zero_upper_95": round(1 - 0.05 ** (1 / n_groups), 4) if n_groups else None,
        "fields": {},
    }
    for name in fields:
        idx = [i for i, d in enumerate(docs) if name in d.fields]
        hits = [bool(found[i].get(name) and found[i][name].value
                     and M._eq(docs[i].fields[name], found[i][name].value)) for i in idx]
        out["fields"][name] = {"recall_ci95": _group_ci(hits, [groups[i] for i in idx])}
    return out


def evaluate(docs: Sequence[ExternalDocument], classifier, extractor: RuleBasedExtractor,
             thresholds: dict, fields: Sequence[str], party_fields: Sequence[str] = (),
             group_intervals: bool = False) -> dict:
    out = {
        "classification": classify(docs, classifier, thresholds["classification"]),
        "extraction_given_type": extract(docs, extractor, thresholds["field"], fields,
                                         party_fields),
        "likely_missed": likely_missed(docs, extractor),
    }
    if all(d.group for d in docs):
        out["by_group"] = by_group(docs, classifier, extractor, thresholds, fields)
        if group_intervals:
            out["group_intervals"] = by_group_intervals(docs, classifier, extractor, thresholds,
                                                        fields)
    return out
