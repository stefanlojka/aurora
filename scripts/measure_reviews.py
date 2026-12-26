"""Measure which documents are flagged for review, why, and whether something was wrong on them.

    python scripts/measure_reviews.py artifacts/models/document-classifier/1.1.20          # writes the report
    python scripts/measure_reviews.py artifacts/models/document-classifier/1.1.20 --check  # compares with it

The training report counts only the reviews the document type causes. This one runs the
inference worker's own code, the validation rules and the routing, so it counts every reason.
It reads the synthetic **validation** split, never the test split, and writes
docs/evaluation/review-load-<version>.json, and the same as text (.md, not kept in git).

It lives here because `ml` may not import the application (pyproject.toml, import-linter).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.workflows import validation  # noqa: E402
from app.workflows.processing.routing import (  # noqa: E402
    REVIEW_HINT_MESSAGES,
    Routing,
    day_first_fits,
    day_first_fits_usual_terms,
    day_first_is_certain,
    route,
)
from app.workflows.schemas import fields_for  # noqa: E402
from ml import environment as ml_environment  # noqa: E402
from ml.datasets.build import build  # noqa: E402
from ml.datasets.synthetic import LATEST_DATE, SyntheticDocument  # noqa: E402
from ml.evaluation.metrics import _eq  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION  # noqa: E402
from workers.inference.engine import LoadedModel, infer  # noqa: E402

REPORTS = ROOT / "docs" / "evaluation"
# The rules compare dates with today's. The newest date in the corpus stands in for it, so that
# the report doesn't change from one day to the next.
TODAY = LATEST_DATE
# Whether a date can only be day first depends on the day the document arrives. Unless a delay is
# given, that is TODAY, which for most of these documents is long after their date.
DELAYS = (3, 30, 90)
ISSUED = ("invoice_date", "application_date", "issue_date", "letter_date")
# A model trained on another machine can differ in the fourth decimal of a confidence, and one
# document lies that close to the threshold. The check lets every count differ by this much.
TOLERATED_DOCUMENTS = 2
HINT_OF_MESSAGE = {message: hint for hint, message in REVIEW_HINT_MESSAGES.items()}
GROUPS = {
    "all": ("All documents", lambda d: True),
    "clean": ("Clean", lambda d: not d.noisy),
    "ocr_noise": ("With simulated OCR noise", lambda d: d.noisy),
}


class NoOcrArtifact:
    """Stands in for the object storage: these documents are text, so the OCR recorded no words."""

    buckets = SimpleNamespace(derived="derived")

    def get(self, _bucket: str, _key: str) -> bytes:
        return b'{"pages": []}'


def load(package: Path, *, any_rules: bool = False) -> tuple[LoadedModel, dict]:
    """The model as the worker holds it. Only for packages trained here: loading one runs code.
    With `any_rules`, it may have been released with other extraction rules than the code has."""
    metadata = json.loads((package / "metadata.json").read_text())
    if problems := ml_environment.mismatches(metadata["environment"]):
        raise SystemExit("trained with other ML library versions: " + "; ".join(problems))
    if not any_rules and metadata["extractor_version"] != EXTRACTOR_VERSION:
        raise SystemExit(f"released with {metadata['extractor_version']}, but the code has "
                         f"{EXTRACTOR_VERSION}")
    return LoadedModel(
        id="measured", name=metadata["name"], version=metadata["version"],
        dataset_version=metadata["dataset_version"],
        classification_threshold=float(metadata["thresholds"]["classification"]),
        field_threshold=float(metadata["thresholds"]["field"]),
        classifier=joblib.load(package / "model.joblib"),
    ), metadata


def reasons(routing: Routing) -> list[tuple[str | None, str]]:
    """(field, or None for the document; reason). A doubt of the extractor's is named by its hint."""
    found = [(None, r["code"]) for r in routing.document_reasons]
    for name, entries in routing.field_reasons.items():
        for r in entries:
            hint = HINT_OF_MESSAGE.get(r["message"], "other_hint")
            found.append((name, hint if r["code"] == "extraction_uncertain" else r["code"]))
    return found


def wrong_fields(expected: dict[str, str | None], found: dict[str, str | None]) -> set[str]:
    """Fields whose value is wrong, missing, or found although the document has none."""
    return {name for name in expected.keys() | found.keys()
            if (expected.get(name) or found.get(name))
            and not (expected.get(name) and found.get(name) and _eq(expected[name], found[name]))}


def arrival(document: SyntheticDocument, delay: int | None) -> date:
    """`delay` days after the document's own date. A contract has none."""
    issued = next((document.fields[name] for name in ISSUED if document.fields.get(name)), None)
    return TODAY if delay is None or issued is None else date.fromisoformat(issued) + timedelta(days=delay)


def judge(model: LoadedModel, document: SyntheticDocument, date_order: str = "unknown",
          delay: int | None = None) -> dict:
    """One document through extraction, validation and routing, compared with the truth.
    `date_order`: the operator's setting AURORA_DATE_ORDER. `delay`: see `arrival`."""
    pages = [(i, text, None) for i, text in enumerate(document.pages, start=1)]
    output = infer(model, pages, NoOcrArtifact(), document.doc_id, "measured")
    label = output.classification.label
    by_name = {f.name: f.value for f in output.fields}
    values = {spec.name: by_name.get(spec.name) for spec in fields_for(label)}
    routing = route(output.classification, output.fields, validation.validate(label, values, TODAY),
                    classification_threshold=model.classification_threshold,
                    field_threshold=model.field_threshold,
                    dates_are_day_first=date_order == "day-first" and not output.shows_month_first,
                    only_day_first_is_possible=not output.shows_month_first
                    and day_first_is_certain(label, output.fields, arrival(document, delay)),
                    day_first_fits_terms=day_first_fits(
                        label, output.fields, arrival(document, delay), output.payment_days),
                    day_first_fits_usual_terms=day_first_fits_usual_terms(
                        label, output.fields, arrival(document, delay), output.payment_days),
                    # Without approved invoices, no supplier is known by another IBAN.
                    vendor_in_letterhead=output.vendor_in_letterhead,
                    vendor_is_shown=output.vendor_is_shown,
                    type_is_shown=output.type_is_shown)
    wrong = wrong_fields(document.fields, values)
    return {"flagged": routing.review_required, "reasons": reasons(routing), "wrong": wrong,
            "faulty": bool(wrong) or label != document.label}


def summarize(judged: list[dict]) -> dict:
    """Counts of documents, and for each reason of the flagged values that were right or wrong."""
    cells = Counter((j["flagged"], j["faulty"]) for j in judged)
    unnecessary = Counter(" + ".join(sorted({code for _, code in j["reasons"]}))
                          for j in judged if j["flagged"] and not j["faulty"])
    documents, values = {}, {}
    for j in judged:
        for code in {code for _, code in j["reasons"]}:
            documents.setdefault(code, Counter())[j["faulty"]] += 1
        for name, code in set(j["reasons"]):
            if name is not None:
                values.setdefault(code, Counter())[name in j["wrong"]] += 1
    return {
        "documents": len(judged),
        "flagged": {"nothing_wrong": cells[True, False], "something_wrong": cells[True, True]},
        "not_flagged": {"nothing_wrong": cells[False, False], "something_wrong": cells[False, True]},
        "unnecessary_by_reasons": dict(sorted(unnecessary.items(), key=lambda x: (-x[1], x[0]))),
        "reasons": {code: {
            "documents_nothing_wrong": documents[code][False],
            "documents_something_wrong": documents[code][True],
            "values_right": values.get(code, Counter())[False],
            "values_wrong": values.get(code, Counter())[True],
        } for code in sorted(documents, key=lambda c: (-documents[c].total(), c))},
    }


def measure(model: LoadedModel, metadata: dict, documents: list[SyntheticDocument]) -> dict:
    judged = [(d, judge(model, d)) for d in documents]
    return {
        "model": f"{model.name} {model.version}",
        "extractor": metadata["extractor_version"],
        "ruleset": validation.RULESET_VERSION,
        "dataset": model.dataset_version,
        "split": "validation",
        "thresholds": {"classification": model.classification_threshold, "field": model.field_threshold},
        "today": TODAY.isoformat(),
        "groups": {key: summarize([j for d, j in judged if chosen(d)])
                   for key, (_, chosen) in GROUPS.items()},
        "with_day_first_setting": summarize([judge(model, d, "day-first") for d in documents]),
        "days_until_arrival": {str(n): summarize([judge(model, d, delay=n) for d in documents])
                               for n in DELAYS},
    }


def counts(value, prefix: str = "") -> dict:
    """Every number and text of a report by its path, for comparing two of them."""
    if isinstance(value, dict):
        return {k: v for key, inner in value.items() for k, v in counts(inner, f"{prefix}/{key}").items()}
    return {prefix: value}


def differences(published: dict, measured: dict) -> list[str]:
    """What the published report says differently. A reason that one of them lacks counts as 0."""
    old, new = counts(published), counts(measured)
    found = []
    for path in sorted(old.keys() | new.keys()):
        is_count = path.startswith(("/groups/", "/with_day_first_setting/", "/days_until_arrival/"))
        a, b = (x.get(path, 0 if is_count else None) for x in (old, new))
        if abs(a - b) > TOLERATED_DOCUMENTS if is_count else a != b:
            found.append(f"{path}: published {a}, measured {b}")
    return found


def check(result: dict, data: Path, report: Path) -> list[str]:
    """Problems of the published numbers: missing, or not what the code measures. The report's
    text isn't kept in docs/evaluation; if it is there, it must be made from the numbers."""
    if not data.is_file():
        return [f"{data} is missing"]
    published = json.loads(data.read_text())
    problems = differences(published, result)
    if not problems and report.is_file() and report.read_text() != render(published):
        problems.append(f"{report} isn't the text of {data.name}")
    return problems


def render(result: dict) -> str:
    groups = result["groups"]
    everything = groups["all"]
    n = everything["documents"]
    flagged = sum(everything["flagged"].values())
    lines = [
        f"# Review load: {result['model']}",
        "",
        f"Written by `scripts/measure_reviews.py`. It runs the {n} synthetic **{result['split']}** documents "
        f"(`{result['dataset']}`) through the inference worker's code (extractor `{result['extractor']}`), "
        f"the validation rules (`{result['ruleset']}`) and the routing. No test split is read. "
        "What the numbers mean for the next steps is in [AI and ML](../ai-ml.md).",
        "",
        f"**{flagged} of {n} documents ({flagged / n:.1%}) are flagged for review. On "
        f"{everything['flagged']['nothing_wrong']} of them nothing was wrong. "
        f"{everything['not_flagged']['something_wrong']} documents have an error and no flag.**",
        "",
        "## Flagged, and right or wrong",
        "",
        "| Documents | Total | Flagged, nothing wrong | Flagged, something wrong | Not flagged, nothing "
        "wrong | Not flagged, something wrong |",
        "|---|---|---|---|---|---|",
    ]
    for key, (title, _) in GROUPS.items():
        g = groups[key]
        lines.append(f"| {title} | {g['documents']} | {g['flagged']['nothing_wrong']} | "
                     f"{g['flagged']['something_wrong']} | {g['not_flagged']['nothing_wrong']} | "
                     f"{g['not_flagged']['something_wrong']} |")
    others = [(f"All, received {days} days after their date", g)
              for days, g in result["days_until_arrival"].items()]
    others.append(("All, with `AURORA_DATE_ORDER=day-first`", result["with_day_first_setting"]))
    for title, g in others:
        lines.append(f"| {title} | {g['documents']} | {g['flagged']['nothing_wrong']} | "
                     f"{g['flagged']['something_wrong']} | {g['not_flagged']['nothing_wrong']} | "
                     f"{g['not_flagged']['something_wrong']} |")
    lines += [
        "",
        "\"Something wrong\" means a wrong document type, or a field whose value is wrong, missing or "
        "found although the document has none.",
        "",
        "An unclear date has no warning when only one order is possible, for example because the document "
        "would otherwise be dated after it arrived, or when only day first fits the payment terms or a "
        f"contract of whole years. All other rows take {result['today']} as the day of "
        "arrival, so they show this too rarely. Contracts have no date of their own and arrive on that day "
        "in every row.",
        "",
        "The last row is what the setting would change on these documents, which are all day first. It is "
        "off by default, and all other numbers here are without it.",
        "",
        "## Why documents were flagged although nothing was wrong",
        "",
        "| Reasons on the document | Documents |",
        "|---|---|",
        *(f"| {' + '.join(f'`{c}`' for c in combination.split(' + '))} | {count} |"
          for combination, count in everything["unnecessary_by_reasons"].items()),
        "",
        "## Every reason",
        "",
        "A document can have several. The last two columns count the flagged fields themselves.",
        "",
        "| Reason | Documents, nothing wrong | Documents, something wrong | Flagged field right "
        "| Flagged field wrong or missing |",
        "|---|---|---|---|---|",
        *(f"| `{code}` | {r['documents_nothing_wrong']} | {r['documents_something_wrong']} | "
          f"{r['values_right']} | {r['values_wrong']} |" for code, r in everything["reasons"].items()),
        "",
        "## Limits",
        "",
        "- The documents are synthetic, and their layouts are the ones the model was trained on. A layout "
        "it hasn't seen goes to review because of its type (`python -m ml.training.left_out_layouts`).",
        "- They are text, not scans, so reasons that need the OCR's word confidence or the words' places "
        "can't occur.",
        f"- The rules take {result['today']}, the newest date in the corpus, as today's date.",
        "- The field threshold and the classification threshold were selected on the same documents.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path, help="model package directory, trained on this machine")
    parser.add_argument("--out", type=Path, default=REPORTS)
    parser.add_argument("--check", action="store_true",
                        help="compare with the published report; write nothing")
    args = parser.parse_args(argv)

    model, metadata = load(args.package)
    dataset = build(template_set="v2")
    if dataset.version != model.dataset_version:
        raise SystemExit(f"the code builds {dataset.version}, but the model was trained on "
                         f"{model.dataset_version}")
    result = measure(model, metadata, dataset.validation)
    data, report = (args.out / f"review-load-{model.version}.{kind}" for kind in ("json", "md"))
    if args.check:
        problems = check(result, data, report)
        for problem in problems:
            print(problem)
        print(f"{len(problems)} difference(s) against {data}")
        if problems:
            print("Run this script without --check, and explain the change in "
                  "docs/ai-ml.md")
        return 1 if problems else 0
    args.out.mkdir(parents=True, exist_ok=True)
    for path, text in ((data, json.dumps(result, indent=2) + "\n"), (report, render(result))):
        path.write_text(text)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
