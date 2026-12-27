"""Measure a packaged model on DocILE's real invoices, once (docs/ai-ml.md).

    make external-docile-ocr external-docile-eval
    python scripts/evaluate_docile.py --split trial --out-dir <dir>   # tries it on training documents

Each document takes the application's own way: the inference worker's code, the validation rules
and the routing. The fields are extracted with the type given ("invoice"), as for every other
source; the review figures use the type the model predicts. The report has counts only.

It lives here because `ml` may not import the application (pyproject.toml, import-linter).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.workflows import validation  # noqa: E402
from app.workflows.contracts import InferenceOutput  # noqa: E402
from app.workflows.processing.routing import (  # noqa: E402
    Routing,
    day_first_fits,
    day_first_fits_usual_terms,
    day_first_is_certain,
    route,
)
from app.workflows.schemas import fields_for  # noqa: E402
from ml.datasets import docile  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.evaluation import docile_eval as E  # noqa: E402
from ml.evaluation.external_eval import _normalized, _unflagged  # noqa: E402
from scripts.measure_reviews import load as load_model  # noqa: E402
from scripts.measure_reviews import reasons  # noqa: E402
from workers.inference.engine import LoadedModel, infer  # noqa: E402

PACKAGE = ROOT / "artifacts" / "models" / "document-classifier" / "1.1.20"
REPORTS = ROOT / "docs" / "evaluation"
# The rules compare dates with the day a document arrives. Fixed, so that the report can be repeated.
RECEIVED = date(2026, 12, 22)


class Stored:
    """Stands in for the object storage: the words of one document, as the OCR worker stores them."""

    buckets = SimpleNamespace(derived="derived")

    def __init__(self, pages: list[dict]) -> None:
        self.artifact = json.dumps({"pages": pages}).encode()

    def get(self, _bucket: str, _key: str) -> bytes:
        return self.artifact


class GivenType:
    """Stands in for the classifier: every document is an invoice."""

    def predict(self, _text: str) -> tuple[str, float, dict[str, float], float]:
        return docile.LABEL, 1.0, {docile.LABEL: 1.0}, 0.0


def routed(model: LoadedModel, output: InferenceOutput, received: date = RECEIVED,
           supplier_approvals: int = 0, account_is_new: bool = False) -> Routing:
    """What the application decides; without the last two, for an unknown supplier's first invoice."""
    label = output.classification.label
    by_name = {f.name: f.value for f in output.fields}
    values = {spec.name: by_name.get(spec.name) for spec in fields_for(label)}
    terms = (label, output.fields, received, output.payment_days)
    return route(output.classification, output.fields, validation.validate(label, values, received),
                 classification_threshold=model.classification_threshold,
                 field_threshold=model.field_threshold,
                 only_day_first_is_possible=not output.shows_month_first
                 and day_first_is_certain(label, output.fields, received),
                 day_first_fits_terms=day_first_fits(*terms),
                 day_first_fits_usual_terms=day_first_fits_usual_terms(*terms),
                 vendor_in_letterhead=output.vendor_in_letterhead and not account_is_new,
                 vendor_is_shown=output.vendor_is_shown and not account_is_new,
                 supplier_approvals=supplier_approvals, account_is_new=account_is_new,
                 ocr_checks_skipped=output.ocr_checks_skipped,
                 type_is_shown=output.type_is_shown)


def _picture(page: dict) -> str | None:
    return None if "picture" not in page else "failed" if "error" in page["picture"] else "read"


def judge(model: LoadedModel, doc: docile.DocileDocument, totals: tuple[set[str], set[str]]) -> dict:
    """`totals`: the values labelled as the amount due and as the gross total."""
    record = {"doc_id": doc.doc_id, "source": doc.source, "document_type": doc.document_type,
              "seconds": doc.seconds, "error": doc.error,
              "pages": [{"method": p["method"], "picture": _picture(p)} for p in doc.pages],
              "in_text": {n: _normalized(t) in _normalized(doc.text) for n, t in doc.printed.items()}}
    if doc.error:  # the run fails and a person sees why; nothing is extracted
        missing = dict.fromkeys(doc.fields, "missing")
        return record | {"label": None, "accepted": False, "review": True, "reasons": ["failed"],
                         "fields": missing, "routed": missing, "two_totals": None}
    pages = [(p["page_number"], p["text"], p["confidence"]) for p in doc.pages]
    output = infer(model, pages, Stored(doc.pages), doc.doc_id, "measured")
    given = infer(replace(model, classifier=GivenType()), pages, Stored(doc.pages), doc.doc_id, "measured")
    decision, flags = routed(model, output), routed(model, given).field_reasons
    found = {f.name: f for f in given.fields}
    value = {n: found[n].value if n in found else None for n in docile.FIELDS}
    total, (due, gross) = value["total_amount"], totals
    return record | {
        "label": output.classification.label,
        "accepted": output.classification.confidence >= model.classification_threshold,
        "review": decision.review_required,
        "reasons": [f"{name}: {why}" if name else why for name, why in reasons(decision)],
        "fields": {n: E.outcome(n, t, value[n],
                                not (value[n] and _unflagged(found[n], model.field_threshold)))
                   for n, t in doc.fields.items()},
        "routed": {n: E.outcome(n, t, value[n], n in flags) for n, t in doc.fields.items()},
        "two_totals": None if doc.excluded.get("total_amount") != "conflicting_values" else
        ("missing" if not total else "amount_due" if total in due else "gross" if total in gross else
         "neither") + ("" if "total_amount" in flags else "_unflagged"),
    }


def _percent(s: dict) -> str:
    if not s["of"]:
        return "–"
    ci = f" ({s['ci95'][0]:.1%} to {s['ci95'][1]:.1%})" if s["ci95"] else ""
    return f"{s['count']} of {s['of']} = {s['rate']:.1%}{ci}"


def render(report: dict) -> str:
    r, m, read = report["results"], report["model"], report["results"]["reading"]
    parts = [("All", r), *((s.upper(), r["by_source"][s]) for s in docile.DOCUMENT_SOURCES)]
    lines = [
        f"# DocILE's real invoices: model {m['version']}", "",
        f"Written by `scripts/evaluate_docile.py`; the plan and the reading of these figures are in "
        f"[AI and ML](../ai-ml.md). {report['split']['n']} documents in "
        f"{report['split']['layouts']} layouts, extractor `{m['extractor_version']}`. Counts only: "
        "nothing read from a document is quoted. Brackets: 95% intervals, resampling documents.", "",
        "## Type and reviews", "", "| | " + " | ".join(n for n, _ in parts) + " |",
        "|---|" + "---|" * len(parts),
    ]
    for title, path in (("Recognised as an invoice", ("type", "recognised")),
                        ("Type accepted as an invoice", ("type", "accepted_as_invoice")),
                        ("**Type accepted as something else**", ("type", "accepted_as_another_type")),
                        ("Sent to review", ("reviews", "sent_to_review")),
                        ("Sent to review with every labelled value right", ("reviews", "unnecessary"))):
        lines.append(f"| {title} | " + " | ".join(_percent(p[path[0]][path[1]]) for _, p in parts) + " |")
    straight = r["reviews"]
    lines += ["", f"Without any review: {straight['without_review']} documents; on "
              f"{straight['without_review_and_something_labelled_wrong']} of them the type or a labelled "
              "value is wrong or missing.", "", "## Fields, with the type given", "",
              "| Field | Labelled | Correct | **Wrong and unflagged** | Wrong, flagged | Correct, flagged | "
              "Missing | Printed value in the text |", "|---|---|---|---|---|---|---|---|"]
    for n, f in r["fields"].items():
        o = f["outcomes"]
        lines.append(f"| {'**All**' if n == 'all' else f'`{n}`'} | {f['labelled']} | "
                     f"{_percent(f['correct'])} | {_percent(f['wrong_unflagged'])} | {o['wrong_flagged']} | "
                     f"{o['correct_flagged']} | {o['missing']} | {f['printed_value_in_text']} |")
    lines += ["", "With the application's validation rules and routing on top, wrong and unflagged: "
              f"{_percent(r['fields_with_all_flags']['all']['wrong_unflagged'])}.", "",
              "| By source | Correct | Wrong and unflagged |", "|---|---|---|"]
    lines += [f"| {n} | {_percent(p['fields']['all']['correct'])} | "
              f"{_percent(p['fields']['all']['wrong_unflagged'])} |" for n, p in parts]
    lines += ["", "Amount due and gross total both labelled and different (not scored), by what was taken: "
              + (", ".join(f"{k} {v}" for k, v in r["two_different_totals"].items()) or "none") + ".", "",
              "## Reading", "",
              f"{read['pages']} pages: " + ", ".join(f"{k} {v}" for k, v in read["by_method"].items())
              + f". Text checked against the picture on {read['text_checked_against_picture']} pages, "
              f"failed on {read['picture_not_read']}. "
              f"{sum(read['failed_documents'].values())} documents failed. "
              f"{read['seconds_per_page']} s per page with {report['split']['ocr']['workers']} at once.",
              "", "## By DocILE's document type", "",
              "| Type | Documents | Predicted | Accepted without a check |", "|---|---|---|---|"]
    def listed(counts: dict) -> str:
        return ", ".join(f"{k} {n}" for k, n in counts.items()) or "–"

    lines += [f"| {t} | {v['documents']} | {listed(v['predicted'])} | {listed(v['accepted'])} |"
              for t, v in r["type_by_document_type"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, default=PACKAGE)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    parser.add_argument("--split", choices=("test", "trial"), default="test")
    parser.add_argument("--out-dir", type=Path, default=REPORTS)
    parser.add_argument("--audit", type=Path, help="write the drawn errors there, outside the repository")
    args = parser.parse_args(argv)
    if args.split == "trial" and args.out_dir.resolve() == REPORTS:
        parser.error("the trial's results are not published: pass --out-dir")
    archive = args.data_dir / "docile" / SOURCES["docile"].archive
    model, metadata = load_model(args.package)
    docs, manifest = docile.load(archive, args.split)
    totals = docile.totals(archive, args.split)
    records = [judge(model, d, totals[d.doc_id]) for d in docs]
    report = {
        "source": asdict(SOURCES["docile"]), "split": {"name": args.split} | manifest,
        "model": {"name": model.name, "version": model.version, "dataset_version": model.dataset_version,
                  "extractor_version": metadata["extractor_version"], "thresholds": metadata["thresholds"]},
        "received": RECEIVED.isoformat(), "results": E.summarize(records),
    }
    out = args.out_dir / f"external-docile-{model.version}"
    args.out_dir.mkdir(parents=True, exist_ok=True)
    Path(f"{out}.json").write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    Path(f"{out}.md").write_text(render(report))
    if args.audit:
        args.audit.write_text("".join(f"{' '.join(x)}\n" for x in E.audit_sample(records)))
    print(f"wrote {out}.json and {out}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
