"""Measure AURORA on real supplier invoices that parish councils publish (docs/ai-ml.md).

    python scripts/evaluate_council.py --split development --show   # while writing rules
    python scripts/evaluate_council.py --split test                 # once, after the rules are finished

Each invoice takes the application's own way, as in scripts/evaluate_docile.py: the inference
worker's code, the validation rules and the routing. The fields are extracted with the type given;
the review figures use the type the model predicts. Reports have counts only; `--show` prints values
to the terminal, for the development split alone.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from ml.datasets import council  # noqa: E402
from ml.evaluation import council_eval as E  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION  # noqa: E402
from scripts.evaluate_docile import GivenType, Stored, routed  # noqa: E402
from scripts.measure_reviews import load as load_model  # noqa: E402
from scripts.measure_reviews import reasons  # noqa: E402
from workers.inference.engine import LoadedModel, infer  # noqa: E402

PACKAGE = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.20"
DATA = ROOT / "data" / "external" / council.NAME
# The rules compare dates with the day a document arrives. Fixed, so that the report can be repeated.
RECEIVED = date(2026, 12, 26)


def judge(model: LoadedModel, doc: council.CouncilInvoice) -> dict:
    record = {"name": doc.name, "supplier": doc.supplier,
              "scan": any(p["method"] != "text_layer" for p in doc.pages)}
    if doc.error:  # the run fails and a person sees why; nothing is extracted
        return record | {"label": None, "accepted": False, "review": True, "reasons": ["failed"],
                         "values": {}, "fields": dict.fromkeys(doc.fields, "missing"), "extra": []}
    pages = [(p["page_number"], p["text"], p["confidence"]) for p in doc.pages]
    output = infer(model, pages, Stored(doc.pages), doc.name, "measured")
    given = infer(replace(model, classifier=GivenType()), pages, Stored(doc.pages), doc.name, "measured")
    decision, flags = routed(model, output, RECEIVED), routed(model, given, RECEIVED).field_reasons
    values = {f.name: f.value for f in given.fields if f.value}
    return record | {
        "label": output.classification.label,
        "accepted": output.classification.confidence >= model.classification_threshold,
        "review": decision.review_required,
        "reasons": [f"{name}: {why}" if name else why for name, why in reasons(decision)],
        "values": values,
        "fields": {n: E.outcome(n, truths, values.get(n), n in flags) for n, truths in doc.fields.items()},
        "extra": sorted(n if n in flags else f"{n} (unflagged)" for n in values.keys() - doc.fields.keys()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, default=PACKAGE)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--others", type=Path, help="a folder of documents that aren't invoices")
    parser.add_argument("--split", choices=council.SPLITS, required=True)
    parser.add_argument("--out", type=Path, help="write the counts there as JSON")
    parser.add_argument("--show", action="store_true", help="print every value that isn't right")
    args = parser.parse_args(argv)
    if args.show and args.split != "development":
        parser.error("--show is for the development split: nobody looks at the test invoices")
    model, _metadata = load_model(args.package, any_rules=True)
    docs, left_out = council.load(args.data, args.split)
    records = [judge(model, d) for d in docs]
    report = {"source": council.NAME, "split": args.split, "extractor": EXTRACTOR_VERSION,
              "model": model.version, "received": RECEIVED.isoformat(), "left_out": len(left_out),
              "results": E.summarize(records)}
    if args.others:
        report["others"] = E.summarize_others([judge(model, d) for d in council.load_others(args.others)])
    if args.show:
        for record, doc in zip(records, docs, strict=True):
            for n, o in record["fields"].items():
                if not o.startswith("correct"):
                    print(f"{doc.supplier:12} {n:15} {o:16} right={doc.fields[n][0]!r} "
                          f"found={record['values'].get(n)!r}")
            if record["extra"]:
                print(f"{doc.supplier:12} not printed, found: "
                      + ", ".join(f"{x}={record['values'][x.split()[0]]!r}" for x in record["extra"]))
    print(E.render(report))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
