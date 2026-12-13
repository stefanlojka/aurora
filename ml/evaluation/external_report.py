"""Markdown rendering of an external-dataset evaluation (see external_eval.py)."""

from __future__ import annotations


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:.1f}%"


def _ci(ci: list[float] | None) -> str:
    return "–" if not ci else f"{ci[0] * 100:.1f}–{ci[1] * 100:.1f}%"


def _row(cells) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


# Wording that depends on the source. Everything else in the report is generic.
TEXT = {
    "cuad": {
        "fields_heading": "Dates",
        "unscored_intro": "Gold values are derived from CUAD's clause annotations only when the "
                          "annotated span is a single unambiguous date or a party name "
                          "(`ml/datasets/cuad.py`). The rest is excluded, never guessed:",
        "unscored_note": "`contract_number` and `contract_value` have no CUAD category and are "
                         "not measured here.",
        "limits": [
            "One document type, from one source: these are US commercial contracts filed with "
            "the SEC, in English, mostly long. They say nothing about the other four types.",
        ],
    },
    "fatura": {
        "fields_heading": "Fields",
        "absent_fields": ("iban",),  # not on any FATURA invoice: every value found is wrong
        "unscored_intro": "Gold values are derived from FATURA's per-class annotations only when "
                          "the annotated text has a known label form (`ml/datasets/fatura.py`). "
                          "The rest is excluded, never guessed. Not every layout prints every "
                          "field, so most exclusions are fields the invoice doesn't have:",
        "unscored_note": "FATURA has no IBANs: an IBAN found on these invoices is a false "
                         "positive. A bare `$` doesn't say which dollar, so those currencies "
                         "aren't scored.",
        "limits": [
            "One document type, from one generator: FATURA's invoices are synthetic too, made "
            "by other authors from 50 layouts, in English, one page each, rendered at about "
            "72 dpi. They are not scans, and the generated content isn't consistent (totals "
            "don't add up, due dates can precede invoice dates).",
            "10 layouts: the results per layout below show how much one layout can move the "
            "average. The confidence intervals resample documents, not layouts, so they are "
            "too narrow for a claim about unseen layouts in general.",
        ],
    },
    "us-medical-forms": {
        "fields_heading": "Fields",
        "pin": "forms",
        "unscored_intro": "Gold values are the values typed into each form. A field is scored "
                          "only where the form has an unambiguous place for it "
                          "(`ml/datasets/forms.py`); the rest is excluded, never guessed:",
        "unscored_note": "A value found for an excluded field counts as found without gold.",
        "limits": [
            "Blank US federal forms filled by this project: the values are synthetic, typed "
            "into the boxes and rendered as a clean 200 dpi scan. No handwriting, skew, stamps "
            "or ticked checkboxes; real certificates are often handwritten.",
            "Four held-out forms from two families: the classification result is evidence "
            "about these forms, not about 400 independent documents. Instances of a form "
            "differ only in the values typed into it, so the confidence intervals are far too "
            "narrow for a claim about unseen forms in general; the results per form below "
            "matter more.",
            "US forms: mm/dd/yyyy dates and US agencies' wording. AURORA's rules were written "
            "for European documents (day-first dates).",
        ],
    },
    "us-application-forms": {
        "fields_heading": "Fields",
        "pin": "forms",
        "absent_fields": ("application_number", "service_requested"),
        "unscored_intro": "Gold values are the values typed into each form. A field is scored "
                          "only where the form has an unambiguous place for it "
                          "(`ml/datasets/forms.py`); the rest is excluded, never guessed:",
        "unscored_note": "US federal applications have no AURORA-style application number, and "
                         "their benefits are not in AURORA's list of services: a value found "
                         "for either is a false positive.",
        "limits": [
            "Blank US federal forms filled by this project: the values are synthetic, typed "
            "into the boxes and rendered as a clean 200 dpi scan. No handwriting, skew, stamps "
            "or ticked checkboxes.",
            "Three held-out forms from two families: the classification result is evidence "
            "about these forms, not about 300 independent documents. Instances differ only in "
            "the values typed into them, so the confidence intervals are far too narrow for a "
            "claim about unseen forms in general; the results per form below matter more.",
            "The VA's forms are medical certificates in the training split and applications "
            "in the test split, so the VA applications also test whether a model learned the "
            "agency instead of the document type.",
            "US forms: mm/dd/yyyy dates and US agencies' wording. AURORA's rules were written "
            "for European documents (day-first dates).",
        ],
    },
}


def _ocr(split: dict) -> list[str]:
    ocr = split.get("manifest", {}).get(split.get("name", "test"), {}).get("ocr")
    if not ocr:
        return []
    return [f"- **Text:** read from the images by `{ocr['reader']}` with {ocr['engine']} "
            f"(language `{ocr['language']}`, page segmentation mode {ocr['psm']}), in the OCR "
            "worker's image: what production would read (`make external-ocr`)."]


def _by_group(groups: dict) -> list[str]:
    if not groups:
        return []
    fields = sorted({f for g in groups.values() for f in g["fields_correct"]})
    lines = [
        "",
        "## Results per layout",
        "",
        "Documents classified correctly, auto-accepted, and correct values out of the "
        "documents with a gold value for each field (– when the layout doesn't print it).",
        "",
        _row(["layout", "docs", "classified correctly", "auto-accepted",
              *[f"`{f}`" for f in fields]]),
        _row(["---"] * (4 + len(fields))),
    ]
    for name, g in groups.items():
        cells = []
        for f in fields:
            c = g["fields_correct"].get(f)
            cells.append("–" if c is None else f"{c[0]}/{c[1]}")
        lines.append(_row([name, g["n"], g["classified_correctly"], g["auto_accepted"],
                           *cells]))
    return lines


def _sources(model: dict) -> str:
    sources = model.get("training_sources", ["synthetic"])
    if sources == ["synthetic"]:
        return "synthetic data only"
    return "synthetic data and the training splits of " + ", ".join(sources[1:])


def render(report: dict) -> str:
    src, model, split = report["source"], report["model"], report["split"]
    text = TEXT[src.get("name", "cuad")]
    res = report["results"]
    cls, ext = res["classification"], res["extraction_given_type"]
    syn = report.get("synthetic_reference", {})
    label = report.get("label", "contract")
    in_text = any("printed_value_in_text" in f for f in ext["fields"].values())
    lines = [
        f"# External evaluation: {src['title']}",
        "",
        "Generated by `make external-eval` (`scripts/evaluate_external.py`). Do not edit by hand.",
        "",
        f"- **Model:** `{model['name']}:{model['version']}`, trained on `{model['dataset_version']}` "
        f"({_sources(model)}), with extractor `{model['extractor_version']}`. None of the "
        "documents in this report were used to train or tune either. Rules and training may use "
        "the source's training split only (ADR 0011).",
        f"- **Data:** {split['description']}: {split['n']} documents.",
        *_ocr(split),
        f"- **Source:** [{src['title']}]({src['homepage']}), {src['license']} "
        f"([license]({src['license_url']})). "
        + (f"Each blank form is pinned by SHA-256 in `ml/datasets/forms.py` (digest of the pins "
           f"`{src['sha256'][:16]}…`)." if text.get("pin") == "forms"
           else f"Archive SHA-256 `{src['sha256'][:16]}…`."),
        f"- **{'Forms' if text.get('pin') == 'forms' else 'Citation'}:** {src['citation']}",
        "",
        "## Classification",
        "",
        f"Every document here is {'an' if label[0] in 'aeiou' else 'a'} {label}. Auto-accepted "
        "means the confidence reached the package's classification threshold; everything else "
        "goes to a reviewer.",
        "",
        _row(["", "value"]),
        _row(["---", "---"]),
        _row([f"accuracy (predicted `{label}`)",
              f"{_pct(cls['accuracy'])} (95% CI {_ci(cls['accuracy_ci95'])})"]),
        _row(["predicted labels", ", ".join(f"{k}: {v}" for k, v in cls["predicted"].items())]),
        _row(["auto-accepted (confidence ≥ "
              f"{cls['threshold']})", f"{cls['auto_accepted']} of {cls['n']}"]),
        _row(["auto-accepted and wrong", cls["auto_accepted_wrong"]]),
        _row(["sent to review", cls["sent_to_review"]]),
        _row(["confidence p10 / p50 / p90",
              " / ".join(str(v) for v in cls["confidence_quantiles"].values())]),
    ]
    if syn.get("class_recall") is not None:
        lines.append(_row([f"synthetic test set, {label} recall (reference)",
                           _pct(syn["class_recall"])]))
    lines += [
        "",
        "## Extraction, given the correct type",
        "",
        f"Field threshold {ext['field_threshold']}. A value below it, a missing required value "
        "or a value with an extractor hint is flagged, and approval is blocked until a "
        "reviewer resolves it. *Wrong, unflagged* counts incorrect values that carry no "
        "flag: a reviewer sees them without a warning, and a document that is not routed "
        "to review passes them on with no human check. *Correct, flagged* is the price of the "
        "flags: correct values a reviewer still has to check.",
        "",
        f"### {text['fields_heading']}",
        "",
    ]
    if in_text:
        lines += [
            "*In OCR text* is the share of documents whose OCR text contains the value as "
            "printed (case and spacing ignored). A value that isn't there can't be extracted, "
            "so this separates OCR errors from rule errors.",
            "",
        ]
    header = ["field", "scored docs", "precision", "recall (95% CI)", "F1",
              "wrong, unflagged", "correct, flagged", "wrong, day/month swapped",
              "synthetic F1 (reference)"]
    if in_text:
        header.insert(5, "in OCR text")
    lines += [_row(header), _row(["---"] * len(header))]
    unscored_predictions = []
    for name, f in ext["fields"].items():
        if "gold" not in f:
            continue
        s = f["scores"]
        ref = syn.get("fields", {}).get(name)
        swapped = f["wrong_day_month_swapped"]
        if not s:
            if f["predicted_on_docs_without_gold"] and name in text.get("absent_fields", ()):
                unscored_predictions.append(f"`{name}` on {f['predicted_on_docs_without_gold']}")
            cells = [f"`{name}`", 0, "–", "not scorable", "–", "–", "–", "–",
                     "–" if ref is None else ref]
            if in_text:
                cells.insert(5, "–")
            lines.append(_row(cells))
            continue
        cells = [
            f"`{name}`", f["gold"], _pct(s["precision"]),
            f"{_pct(s['recall'])} ({_ci(f['recall_ci95'])})", s["f1"],
            f["wrong_unflagged"], f["correct_flagged"], "–" if swapped is None else swapped,
            "–" if ref is None else ref,
        ]
        if in_text:
            seen = f.get("printed_value_in_text")
            cells.insert(5, _pct(seen["rate"]) if seen else "–")
        lines.append(_row(cells))
    if unscored_predictions:
        lines += ["", "Values found for fields these documents don't have (false positives): "
                  + ", ".join(unscored_predictions) + " documents."]
    lines += [
        "",
        "Exact match after normalization: a value with one character misread by OCR counts as "
        "wrong, as it would be for whoever uses it.",
    ] if in_text else []
    if any("docs_with_gold" in f for f in ext["fields"].values()):
        lines += _parties(ext, syn)
    lines += _likely_missed(res.get("likely_missed", {}), split["n"])
    lines += _by_group(res.get("by_group", {}))
    return _tail(lines, split, text)


def _likely_missed(fields: dict, documents: int) -> list[str]:
    if not fields:
        return []
    lines = [
        "",
        "## Warnings about likely missed values",
        "",
        "An empty optional field gets a warning when its label is printed with a fitting value "
        "close behind it. *Missed* counts documents with an annotated value that wasn't found. "
        "*No annotated value* counts documents where the field is empty and none is annotated: "
        "the annotation can be incomplete, so not every warning there is wrong.",
        "",
        _row(["field", "missed", "of these with a warning", "no annotated value",
              "of these with a warning", "documents with a warning"]),
        _row(["---"] * 6),
    ]
    for name, c in fields.items():
        warned = c["missed_with_warning"] + c["no_gold_with_warning"]

        def share(k: int, n: int) -> str:
            return f"{k} ({_pct(k / n)})" if n else "–"

        lines.append(_row([f"`{name}`", c["missed"], share(c["missed_with_warning"], c["missed"]),
                           c["no_gold_and_empty"],
                           share(c["no_gold_with_warning"], c["no_gold_and_empty"]),
                           share(warned, documents)]))
    return lines


def _parties(ext: dict, syn: dict) -> list[str]:
    lines = [
        "",
        "### Parties",
        "",
        "CUAD does not order the parties, so a predicted party counts as correct when it "
        "equals one of the annotated party spans (case and surrounding punctuation ignored). "
        "*Near misses* contain, or are contained in, an annotated party: usually a name "
        "with extra words attached.",
        "",
        _row(["field", "docs", "predicted", "correct", "found (95% CI)",
              "correct when predicted", "near misses", "wrong, unflagged",
              "synthetic F1 (reference)"]),
        _row(["---"] * 9),
    ]
    for name, f in ext["fields"].items():
        if "docs_with_gold" not in f:
            continue
        ref = syn.get("fields", {}).get(name)
        lines.append(_row([
            f"`{name}`", f["docs_with_gold"], f["predicted"], f["matches_an_annotated_party"],
            f"{_pct(f['found_rate'])} ({_ci(f['found_rate_ci95'])})",
            _pct(f["match_rate_when_predicted"]), f["near_misses"], f["wrong_unflagged"],
            "–" if ref is None else ref,
        ]))
    return lines


def _tail(lines: list[str], split: dict, text: dict) -> str:
    excluded = split.get("excluded", {})
    lines += [
        "",
        "## What could not be scored",
        "",
        text["unscored_intro"],
        "",
        _row(["field: reason", "documents"]),
        _row(["---", "---"]),
        *[_row([f"`{k}`", v]) for k, v in excluded.items()],
        "",
        text["unscored_note"],
        "",
        "## Limits",
        "",
        *[f"- {limit}" for limit in text["limits"]],
        "- Small samples for some fields: see the intervals. A difference inside them is not "
        "a measured difference.",
        "- The extractor is scored given the correct type; end-to-end routing also depends on "
        "the classification above.",
        "",
    ]
    return "\n".join(lines)
