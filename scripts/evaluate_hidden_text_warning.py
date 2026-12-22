#!/usr/bin/env python
"""Would a warning notice a scan whose text layer doesn't match its picture, and at what cost?

    make hidden-layers        # once: reads the training documents (scripts/evaluate_hidden_layers.py)
    python scripts/evaluate_hidden_text_warning.py

The development step of docs/evaluation/hidden-text-warning.md: the labelled values of training
documents that are right and pass without a flag today. Each is compared with our own reading at
its place as it is, replaced by another document's value, and with one digit changed. Prints and
writes counts only.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import zipfile
from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import vrdu  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation.external_eval import _found, _unflagged  # noqa: E402
from ml.evaluation.metrics import _eq  # noqa: E402
from ml.extraction import readings  # noqa: E402
from ml.extraction.extractor import RuleBasedExtractor  # noqa: E402
from scripts import evaluate_hidden_layers as hidden  # noqa: E402

SEED = 45
NOTICED = 0.95  # of the replaced values, and of the changed digits
EXTRA = 0.10  # of the right values may get a flag


def any_difference(layer: str, page: str) -> bool:
    """Candidate 1: other letters or digits, as for misread names today."""
    return readings.differs(layer, page)


def digits_or_much(layer: str, page: str) -> bool:
    """Candidate 2: other digits, or less than half of the longer text's characters agree."""
    a, b = readings.letters(layer), readings.letters(page)
    if [c for c in a if c.isdigit()] != [c for c in b if c.isdigit()]:
        return True
    agree = sum(m.size for m in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return agree < max(len(a), len(b)) / 2


CANDIDATES: dict[str, Callable[[str, str], bool]] = {
    "1: any difference": any_difference, "2: any digit, or much of the text": digits_or_much}


def both_texts(extraction, record: dict) -> tuple[str, str] | None:
    """A value's words in the layer, and what our own reading has at their place.

    None when the value isn't on a page with a hidden layer; a failed reading has nothing there.
    """
    i = (extraction.page_number or 1) - 1
    own = record["own"].get(str(i))
    if own is None or not extraction.spans:
        return None
    page = record["pages"][i]
    words = [(page["text"][s:e], tuple(box))
             for (s, e, _), box in zip(page["words"], page["boxes"], strict=True)
             if any(s < end and e > start for start, end in extraction.spans)]
    if not words:
        return None
    there = [(own["text"][s:e], tuple(box)) for (s, e, _), box in
             zip(own.get("words", []), own.get("boxes", []), strict=True)]
    return (" ".join(t for t, _ in words),
            readings.read_at(*readings.place([box for _, box in words]), there))


def right_unflagged(docs: list, records: list[dict], extractor, threshold: float) -> list[dict]:
    """The labelled values that are right and that nobody would be asked to check today."""
    out = []
    for d, found, r in zip(docs, _found(docs, extractor), records, strict=True):
        for name, truth in d.fields.items():
            e = found.get(name)
            if e is not None and e.value is not None and _eq(truth, e.value) and _unflagged(e, threshold):
                texts = both_texts(e, r)
                out.append({"field": name, "layer": texts and texts[0], "page": texts and texts[1]})
    return out


def one_digit_changed(text: str, rng: random.Random) -> str | None:
    places = [i for i, c in enumerate(text) if c.isdigit()]
    if not places:
        return None
    i = rng.choice(places)
    return text[:i] + rng.choice([d for d in "0123456789" if d != text[i]]) + text[i + 1:]


def judge(values: list[dict], rule: Callable[[str, str], bool]) -> dict:
    """Flags on the values as they are, replaced, and with one digit changed."""
    rng = random.Random(SEED)
    compared = [v for v in values if v["layer"] is not None]
    fields: dict[str, Counter] = {}
    for v in compared:
        c = fields.setdefault(v["field"], Counter())
        c["values"] += 1
        c["flagged"] += rule(v["layer"], v["page"])
        others = sorted({o["layer"] for o in compared
                         if o["field"] == v["field"] and readings.differs(o["layer"], v["layer"])})
        if others:
            c["replaced"] += 1
            c["replaced_noticed"] += rule(rng.choice(others), v["page"])
        changed = one_digit_changed(v["layer"], rng)
        if changed is not None:
            c["digit_changed"] += 1
            c["digit_noticed"] += rule(changed, v["page"])
    keys = ("values", "flagged", "replaced", "replaced_noticed", "digit_changed", "digit_noticed")
    total = {k: sum(c[k] for c in fields.values()) for k in keys}
    checks = {"replaced_values_noticed": total["replaced_noticed"] >= NOTICED * total["replaced"] > 0,
              "changed_digits_noticed": total["digit_noticed"] >= NOTICED * total["digit_changed"] > 0,
              "few_extra_reviews": total["flagged"] <= int(EXTRA * len(values))}
    return {"right_unflagged_values": len(values), "not_compared": len(values) - len(compared), **total,
            "by_field": {f: {k: c[k] for k in keys} for f, c in sorted(fields.items())},
            "criteria": checks, "passes": all(checks.values())}


def develop(data_dir: Path, model_dir: Path) -> dict:
    meta = json.loads((model_dir / "metadata.json").read_text())
    extractor, threshold = RuleBasedExtractor(), meta["thresholds"]["field"]
    with zipfile.ZipFile(data_dir / "vrdu" / SOURCES["vrdu"].archive) as z:
        ads = vrdu._rows(z)
    sources = {}
    for name in ("letters", "ad-buy"):
        records = [hidden.apply(r, lambda today, own: False) for r in hidden.load(name, data_dir)[1]]
        docs = (hidden._letters(records, "before", data_dir) if name == "letters" else
                [vrdu.to_document(r["doc"], ads[r["doc"]], {"pages": r["before"]}) for r in records])
        # Documents without labels are for the check: their differences aren't looked at here.
        kept = [(d, r) for d, r in zip(docs, records, strict=True) if d.fields]
        sources[name] = right_unflagged([d for d, _ in kept], [r for _, r in kept], extractor, threshold)
    values = [v for found in sources.values() for v in found]
    return {"model": meta["version"], "values": {name: len(v) for name, v in sources.items()},
            "candidates": {name: judge(values, rule) for name, rule in CANDIDATES.items()}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--model-dir", type=Path,
                        default=ROOT / "artifacts" / "models" / "document-classifier" / "1.1.19")
    parser.add_argument("--out", type=Path,
                        default=ROOT / "docs" / "evaluation" / "hidden-text-warning.json")
    args = parser.parse_args(argv)
    text = json.dumps(develop(args.data_dir, args.model_dir), indent=2)
    args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
