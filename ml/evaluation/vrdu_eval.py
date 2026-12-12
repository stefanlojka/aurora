"""Evaluate packaged models on VRDU's ad-buy forms, as pre-registered (ADR 0011, slice 5).

Unlike the other external sources, VRDU holds two of AURORA's types and documents that are
none of them, so results are per kind of document (`ml/datasets/vrdu.py`). The plan, with the
criteria `verdict` applies, is in docs/evaluation/README.md, "Real broadcast documents: VRDU".
"""

from __future__ import annotations

import inspect
import math
from collections import Counter
from collections.abc import Sequence

from ml.datasets.cuad import ExternalDocument
from ml.datasets.vrdu import FIELDS, KINDS
from ml.evaluation import metrics as M
from ml.evaluation.external_eval import _normalized, _rate, _unflagged, classify

TYPED = ("contract", "invoice")  # the kinds that are AURORA types
# Pre-registered: a layout-aware experiment is worth proposing only if at least MIN_FIELDS of
# the contract fields are correct in fewer than MAX_CORRECT of the documents that label them,
# although the labelled value is in the text AURORA read in at least MIN_IN_TEXT of them.
MIN_FIELDS, MAX_CORRECT, MIN_IN_TEXT = 2, 0.5, 0.9
# Fixed before the second use of the test split ("Step 2: the position of words"): with this many
# labelled contract values wrong and unflagged, the model isn't activated without the product
# owner's decision. The layout criterion is then about contract_number alone.
MAX_WRONG_UNFLAGGED = 2


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """95% interval of a share. Not a bootstrap: with no hits at all that gives 0 to 0%."""
    if not n:
        return None
    p, d = k / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (mid - half) / d), 4), round(min(1.0, (mid + half) / d), 4)]


def _classified(docs: Sequence[ExternalDocument], classifier, threshold: float) -> dict:
    out = classify(docs, classifier, threshold)
    right = out["predicted"].get(docs[0].label, 0)
    return out | {"correct": right, "accuracy_ci95": wilson(right, len(docs)),
                  "auto_accepted_as": _accepted(docs, classifier, threshold)}


def _accepted(docs: Sequence[ExternalDocument], classifier, threshold: float) -> dict:
    """What is auto-accepted, by predicted type."""
    proba = classifier.predict_proba([d.text for d in docs])
    taken = [classifier.labels[int(p.argmax())] for p in proba if p.max() >= threshold]
    return dict(Counter(taken).most_common())


def _field(name: str, docs, found, threshold: float) -> dict:
    counts: Counter = Counter()
    hits, in_text = [], 0
    for d, f in zip(docs, found, strict=True):
        e, truth = f.get(name), d.fields.get(name)
        pred = e.value if e else None
        if truth is None:
            counts["found_without_label"] += pred is not None
            continue
        ok = pred is not None and M._eq(truth, pred)
        hits.append(ok)
        in_text += _normalized(d.printed[name]) in _normalized(d.text)
        if pred is None:
            counts["missing"] += 1
        else:
            counts[("correct" if ok else "wrong")
                   + ("_unflagged" if _unflagged(e, threshold) else "_flagged")] += 1
    n = len(hits)
    return {"labelled": n, "correct": sum(hits), "correct_rate": _rate(sum(hits), n),
            "correct_ci95": wilson(sum(hits), n), "in_text": in_text, "in_text_rate": _rate(in_text, n),
            **{k: counts[k] for k in ("correct_unflagged", "correct_flagged", "wrong_flagged",
                                      "wrong_unflagged", "missing", "found_without_label")}}


def _found(docs, extractor) -> list[dict]:
    # Extractors before rules-1.6.0 don't take the words' places.
    placed = "page_boxes" in inspect.signature(extractor.extract).parameters
    return [{e.name: e for e in extractor.extract(
                d.label, d.pages, d.page_confidences, d.page_words,
                **({"page_boxes": d.page_boxes} if placed else {}))} for d in docs]


def _order_number_as_invoice_number(docs, extractor, threshold: float) -> dict:
    """The one check on invoices: VRDU labels the order's number, so finding it as the
    invoice number is certainly wrong. Other values can't be judged."""
    docs = [d for d in docs if "order_number" in d.printed]
    found = [f.get("invoice_number") for f in _found(docs, extractor)]
    taken = [e for d, e in zip(docs, found, strict=True)
             if e and e.value and M._eq(e.value, d.printed["order_number"])]
    return {"invoices_with_an_order_number": len(docs),
            "invoice_number_found": sum(bool(e and e.value) for e in found),
            "is_the_order_number": len(taken),
            "is_the_order_number_unflagged": sum(_unflagged(e, threshold) for e in taken)}


def evaluate(docs: Sequence[ExternalDocument], classifier, extractor, thresholds: dict) -> dict:
    by_kind = {k: [d for d in docs if d.label == k] for k in KINDS}
    contracts = by_kind["contract"]
    found = _found(contracts, extractor)
    return {
        "classification": {
            k: _classified(ds, classifier, thresholds["classification"])
            for k, ds in by_kind.items() if ds},
        "contract_fields": {f: _field(f, contracts, found, thresholds["field"]) for f in FIELDS},
        "invoice_number_check": _order_number_as_invoice_number(
            by_kind["invoice"], extractor, thresholds["field"]),
    }


def verdict(results: dict) -> dict:
    """The pre-registered conclusions from one model's results."""
    wrong = sum(results["classification"][k]["auto_accepted_wrong"]
                for k in TYPED if k in results["classification"])
    blocked = [f for f, r in results["contract_fields"].items()
               if r["labelled"] and r["correct_rate"] < MAX_CORRECT
               and r["in_text_rate"] >= MIN_IN_TEXT]
    return {"wrong_types_auto_accepted": wrong, "safety_finding": wrong > 0,
            "fields_in_text_but_mostly_not_found": blocked,
            "layout_experiment_worth_proposing": len(blocked) >= MIN_FIELDS}


def second_verdict(results: dict) -> dict:
    """The conclusions of the second use, for rules written because of the first."""
    fields = results["contract_fields"]
    wrong = sum(f["wrong_unflagged"] for f in fields.values())
    number = fields["contract_number"]
    return {"labelled_values": sum(f["labelled"] for f in fields.values()),
            "values_wrong_unflagged": wrong, "needs_a_decision": wrong >= MAX_WRONG_UNFLAGGED,
            "layout_experiment_worth_proposing": bool(
                number["labelled"] and number["correct_rate"] < MAX_CORRECT
                and number["in_text_rate"] >= MIN_IN_TEXT)}


# --- report -----------------------------------------------------------------------------


def _row(cells) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:.1f}%"


def _share(k: int, n: int, ci: list[float] | None) -> str:
    interval = f" ({ci[0] * 100:.0f}–{ci[1] * 100:.0f}%)" if ci else ""
    return f"{k} of {n}{interval}"


def _counts(c: dict) -> str:
    return ", ".join(f"{k}: {v}" for k, v in c.items()) or "–"


def _first_conclusions(v: dict) -> list[str]:
    return [
        "", "### Pre-registered conclusions", "",
        f"- Invoices and contracts auto-accepted with a wrong type: "
        f"**{v['wrong_types_auto_accepted']}**"
        + (" (a safety finding)." if v["safety_finding"] else "."),
        f"- Contract fields correct in fewer than half of the documents although the value is "
        f"in the text in at least {MIN_IN_TEXT:.0%}: "
        + (", ".join(f"`{f}`" for f in v["fields_in_text_but_mostly_not_found"]) or "none")
        + f". At least {MIN_FIELDS} are needed for a layout-aware experiment to be worth "
        f"proposing: **{'yes' if v['layout_experiment_worth_proposing'] else 'no'}**.",
    ]


def _second_conclusions(v: dict) -> list[str]:
    return [
        "", "### Conclusions fixed beforehand", "",
        f"- Labelled contract values wrong and unflagged: **{v['values_wrong_unflagged']}** of "
        f"{v['labelled_values']}. From {MAX_WRONG_UNFLAGGED} on, the model isn't activated "
        f"without the product owner's decision: **{'needed' if v['needs_a_decision'] else 'not needed'}**.",
        f"- `contract_number` correct in fewer than half of the contracts although it is in the "
        f"text in at least {MIN_IN_TEXT:.0%}, so that a layout-aware experiment is worth proposing: "
        f"**{'yes' if v['layout_experiment_worth_proposing'] else 'no'}**.",
    ]


def render(report: dict) -> str:
    src, split = report["source"], report["split"]
    second = report.get("use") == 2
    summary = split["manifest"][split["name"]]
    ocr = summary["ocr"]
    dropped = split["manifest"]["dropped_from_test"]
    lines = [
        f"# External evaluation: {src['title']}",
        "",
        "Generated by `scripts/evaluate_vrdu.py`. Do not edit by hand. The question, the split, "
        "the type rule, the field mapping and the criteria were "
        "[fixed beforehand](README.md#real-broadcast-documents-vrdu-pre-registered).",
        "",
        f"- **Data:** {split['description']}: {summary['n']} documents ({_counts(summary['kinds'])}"
        + (f"; {dropped} dropped because they share a contract number with a development "
           "document" if split["name"] == "test" else "") + ").",
        f"- **Text:** `{ocr['reader']}` with {ocr['engine']} (language `{ocr['language']}`) in the "
        f"OCR worker's image. Pages: {_counts(ocr['pages'])}; documents that failed: "
        f"{ocr['failed']}.",
        f"- **Source:** [{src['title']}]({src['homepage']}), {src['license']} "
        f"([license]({src['license_url']})). Archive SHA-256 `{src['sha256'][:16]}…`.",
        f"- **Citation:** {src['citation']}",
        "- None of these documents were used to train or tune a model or a rule.",
    ]
    if second:
        lines.append(
            "- **This is the second use of these documents.** The contract rules measured here were "
            "written because of the [first result](external-vrdu.md), on VRDU's development "
            "documents only, with [a plan and criteria](README.md#step-2-the-position-of-words-planned) "
            "fixed before this run.")
    for m in report["models"]:
        model, res, v = m["model"], m["results"], m["verdict"]
        lines += [
            "", f"## Model {model['version']}, extractor `{model['extractor_version']}`", "",
            f"Trained on: {', '.join(model['training_sources'])}. Auto-accepted means a "
            f"confidence of at least {model['thresholds']['classification']}.", "",
            _row(["documents", "n", "type recognised (95% CI)", "predicted", "auto-accepted",
                  "of those, wrong type"]),
            _row(["---"] * 6)]
        for kind, c in res["classification"].items():
            typed = kind in TYPED
            lines.append(_row([
                kind, c["n"], _share(c["correct"], c["n"], c["accuracy_ci95"]) if typed else "no type fits",
                _counts(c["predicted"]), _counts(c["auto_accepted_as"]),
                c["auto_accepted_wrong"] if typed else "–"]))
        lines += [
            "", "### Contract fields, given the right type", "",
            f"Field threshold {model['thresholds']['field']}. *In text*: the labelled value, as "
            "printed, is in the text AURORA read (case and spacing ignored). *Flagged*: a "
            "reviewer has to resolve the value before approval. A missing required value is "
            "flagged too.", "",
            _row(["field", "labelled", "in text", "correct (95% CI)", "correct, flagged",
                  "wrong, flagged", "**wrong, unflagged**", "missing", "found without a label"]),
            _row(["---"] * 9)]
        for name, f in res["contract_fields"].items():
            lines.append(_row([f"`{name}`", f["labelled"], _pct(f["in_text_rate"]),
                               _share(f["correct"], f["labelled"], f["correct_ci95"]),
                               f["correct_flagged"], f["wrong_flagged"], f["wrong_unflagged"],
                               f["missing"], f["found_without_label"]]))
        i = res["invoice_number_check"]
        lines += [
            "", "### Invoice numbers", "",
            f"Of {i['invoices_with_an_order_number']} invoices with a labelled order number, the "
            f"rules found an invoice number on {i['invoice_number_found']}. On "
            f"{i['is_the_order_number']} it was the order's number, which is certainly wrong "
            f"({i['is_the_order_number_unflagged']} unflagged). Whether the others are right "
            "can't be told from the labels.",
            *(_second_conclusions(v) if second else _first_conclusions(v)),
        ]
    lines += [
        "", "## What could not be scored", "",
        "Labels that aren't one complete date, amount or number, on contracts. Many of VRDU's "
        "flight dates are cut off (`02/21/`):", "",
        _row(["field: reason", "contracts"]), _row(["---", "---"]),
        *[_row([f"`{k}`", n]) for k, n in summary["excluded"].items()],
        "",
        "Parties, invoice totals and invoice dates aren't scored at all; the plan says why.",
        "", "## Limits", "",
        "- One industry, US English, mostly documents from 2020, and few kinds of billing "
        "software: there are fewer independent layouts than documents, so the intervals are too "
        "narrow for a claim about unseen layouts in general.",
        "- The type comes from a rule on VRDU's text, not from VRDU's annotators.",
        "- Fields are scored given the right type. In production a document classified as "
        "another type gets that type's fields instead.",
        "",
    ]
    return "\n".join(lines)
