"""Could Swedish only replace English and Swedish as the OCR's language? An experiment on training
splits and synthetic pages (docs/evaluation/approved-documents-and-names.md, part B).
`scripts/compare_languages.py` runs it. The limits were fixed before any page was read for it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from ml.datasets.cuad import ExternalDocument
from ml.evaluation import metrics as M
from ml.evaluation.external_eval import _unflagged
from ml.evaluation.ocr_eval import NON_ASCII
from ml.extraction.extractor import FIELDS, RuleBasedExtractor

MAX_WRONG_NAMES_LEFT = 0.5
MAX_RIGHT_LOST = 0.01
MAX_WRONG_ADDED = 0.005  # of the documents
MAX_ACCURACY_LOST = 0.01
MAX_CER_ADDED = 0.001
MAX_RECALL_LOST = 0.005
NAME_FIELDS = {"applicant_name", "patient_name", "physician_name"}
EPSILON = 1e-9


def field_counts(docs: Sequence[ExternalDocument], extractor: RuleBasedExtractor,
                 threshold: float) -> dict[str, dict[str, int]]:
    """Per field: values annotated, right, and wrong without a warning. A value without a warning
    where nothing is annotated counts as wrong. Fields that can't be scored are left out."""
    out: dict[str, Counter] = {}
    annotated = {(d.label, name) for d in docs for name in d.fields}
    for d in docs:
        if d.label not in FIELDS:
            continue
        for e in extractor.extract(d.label, d.pages, d.page_confidences, d.page_words, d.page_boxes):
            unclear = d.excluded.get(e.name, "no_annotation") != "no_annotation"
            if unclear or (d.label, e.name) not in annotated:
                continue
            count = out.setdefault(e.name, Counter(annotated=0, right=0, wrong_unflagged=0))
            gold = d.fields.get(e.name)
            right = gold is not None and e.value is not None and M._eq(gold, e.value)
            count["annotated"] += gold is not None
            count["right"] += right
            count["wrong_unflagged"] += bool(e.value) and not right and _unflagged(e, threshold)
    return {name: dict(c) for name, c in sorted(out.items())}


def type_counts(docs: Sequence[ExternalDocument], classifier, threshold: float) -> dict:
    """The type of the documents that have one of AURORA's. Any other that is accepted is wrong."""
    proba = classifier.predict_proba([d.text for d in docs])
    best = [(classifier.labels[int(p.argmax())], float(p.max())) for p in proba]
    typed = [(d, label) for d, (label, _) in zip(docs, best, strict=True) if d.label in classifier.labels]
    return {"documents": len(typed), "right": sum(d.label == label for d, label in typed),
            "accepted_wrong": sum(score >= threshold and d.label != label
                                  for d, (label, score) in zip(docs, best, strict=True))}


def text_counts(summary: dict, recall: dict[str, dict]) -> dict:
    """Of synthetic pages: the share of wrong characters, and of words found, with and without a
    letter outside ASCII."""
    plain = [r for name, r in recall.items() if name != NON_ASCII]
    words = sum(r["words"] for r in plain)
    return {"cer": summary["cer"],
            "plain_words_found": round(sum(r["words"] * r["recall"] for r in plain) / words, 4),
            "non_ascii_words_found": recall.get(NON_ASCII, {}).get("recall")}


def _sum(fields: dict, what: str, names: bool) -> int:
    return sum(c[what] for f, c in fields.items() if (f in NAME_FIELDS) == names)


def problems(today: dict, swedish: dict) -> list[str]:
    """Every limit that Swedish only breaks; empty if it can replace today's reading."""
    out = []
    forms = [name for name in today["sets"] if name.startswith("us-")]
    for what in ("right", "wrong_unflagged"):
        a, b = (sum(_sum(r["sets"][s]["fields"], what, True) for s in forms) for r in (today, swedish))
        if (b < a) if what == "right" else (b > a * MAX_WRONG_NAMES_LEFT):
            out.append(f"1. names, {what}: {a} -> {b}")
    for s, before in today["sets"].items():
        after, n = swedish["sets"][s], before["documents"]
        a, b = (_sum(r["fields"], "right", False) for r in (before, after))
        if b < a * (1 - MAX_RIGHT_LOST) - EPSILON:
            out.append(f"2. {s}, other fields, right: {a} -> {b}")
        a, b = (_sum(r["fields"], "wrong_unflagged", False) for r in (before, after))
        if b - a > n * MAX_WRONG_ADDED + EPSILON:
            out.append(f"2. {s}, other fields, wrong without a warning: {a} -> {b}")
        a, b = before["type"], after["type"]
        if a["right"] - b["right"] > a["documents"] * MAX_ACCURACY_LOST + EPSILON:
            out.append(f"3. {s}, type right: {a['right']} -> {b['right']} of {a['documents']}")
        if b["accepted_wrong"] > a["accepted_wrong"]:
            out.append(f"3. {s}, accepted with the wrong type: "
                       f"{a['accepted_wrong']} -> {b['accepted_wrong']}")
    for name, a in today["pages"].items():
        b = swedish["pages"][name]
        if b["cer"] - a["cer"] > MAX_CER_ADDED + EPSILON:
            out.append(f"4. {name}, wrong characters: {a['cer']:.2%} -> {b['cer']:.2%}")
        if a["plain_words_found"] - b["plain_words_found"] > MAX_RECALL_LOST + EPSILON:
            out.append(f"4. {name}, words found: "
                       f"{a['plain_words_found']:.2%} -> {b['plain_words_found']:.2%}")
    return out
