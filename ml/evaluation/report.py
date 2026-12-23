"""Render evaluation results as a Markdown report (stored with the model version)."""

from __future__ import annotations


def _table(headers: list[str], rows: list[list[object]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join("" if v is None else str(v) for v in row) + " |" for row in rows]
    return "\n".join(out)


def _caveat(manifest: dict) -> str:
    synthetic = ("> All numbers below were measured by `ml/training/train_classifier.py` on a "
                 "**synthetic** corpus (see `ml/datasets/synthetic.py`)")
    if (manifest.get("feedback") or {}).get("accepted"):
        synthetic += (", except the section on approved documents (and any results of "
                      "third-party sources, which are named as such)")
        return synthetic + "."
    if not manifest.get("external"):
        return (synthetic + ". They show that the pipeline, calibration and routing work as "
                "designed; they are **not** an estimate of accuracy on real documents.")
    return (synthetic + ", except the validation results by source and the third-party test "
            "splits, which are named as such. Only those are measured on real documents, and "
            "only on the document types and layouts those sources contain.")


def _vocabulary_filter(ev: dict) -> list[str]:
    vf = ev.get("vocabulary_filter")
    if not vf:
        return []
    if ev.get("approved_documents"):
        return []  # counted together: see the section on approved documents
    return [
        "",
        f"Name-like third-party terms kept out of the word vocabulary: {vf['excluded_word_terms']} "
        f"(rule: `{vf['rule']}`). The model stores only the vocabulary it keeps.",
    ]


def _external_data(manifest: dict, ev: dict | None = None) -> list[str]:
    external = manifest.get("external")
    if not external:
        return []
    return [
        "",
        "### Added training data (ADR 0011)",
        "",
        "Added to train and validation only, divided by group so that validation measures "
        "groups the model hasn't seen. The test split above is the synthetic one; each "
        "source's own test split is measured for the source gates (below).",
        "",
        _table(["source", "license", "train", "validation", "held out for validation"],
               [[name, x["license"], x["train"]["n"], x["validation"]["n"],
                 f"{len(x['validation']['groups'])} {x['groups']}s"]
                for name, x in external.items()]),
        *_vocabulary_filter(ev or {}),
    ]


def _approved_documents(ev: dict, manifest: dict) -> list[str]:
    result = ev.get("approved_documents")
    if not result:
        return []
    rows = [[label, x["documents"], x["without"]["flagged"], x["with"]["flagged"],
             x["without"]["accepted_wrong"], x["with"]["accepted_wrong"]]
            for label, x in result["types"].items()]
    vf, feedback = ev["vocabulary_filter"], manifest["feedback"]
    rejected = ", ".join(f"{k}: {v}" for k, v in feedback["rejected"].items()) or "none"
    return [
        "",
        "### Approved documents",
        "",
        f"{feedback['accepted']} of {feedback['read']} exported documents are in the training "
        f"data (rejected: {rejected}). To see whether that helps, they were dealt into "
        f"{result['groups']} groups, and each group was classified by a model trained without "
        "it. *Before* is a model trained without any approved document.",
        "",
        _table(["type", "documents", "to review because of the type, before", "after",
                "wrong type accepted, before", "after"], rows),
        "",
        "Nearly identical documents in different groups make this look better than it is.",
        "",
        "**Treat this model as confidential.** Name-like terms of approved "
        f"{'and third-party ' if manifest.get('external') else ''}documents are kept out of the "
        f"word vocabulary ({vf['excluded_word_terms']} terms, rule: `{vf['rule']}`), but the "
        "model also stores pieces of 3 to 5 letters, which can hold parts of names or a whole "
        "short one.",
    ]


def _validation_by_source(ev: dict, manifest: dict) -> list[str]:
    by = ev.get("validation_by_source")
    if not by or not manifest.get("external"):
        return []
    return [
        "",
        "### Validation split by source",
        "",
        "The threshold was selected on all of these together. A model that recognised a "
        "source instead of a document type would show it here.",
        "",
        _table(["source", "n", "accuracy", "auto-accepted", "accepted accuracy",
                "errors auto-accepted"],
               [[name, x["n"], x["accuracy"], x["auto_accepted_share"], x["accepted_accuracy"],
                 x["errors_auto_accepted"]] for name, x in by.items()]),
    ]


def _source_tests(ev: dict) -> list[str]:
    tests = ev.get("source_tests")
    if not tests:
        return []
    return [
        "",
        "### Each third-party source's own test split",
        "",
        "Classification at the threshold above, for the source gates. Extraction doesn't depend "
        "on the classifier: see `docs/evaluation/external-<source>.md`.",
        "",
        _table(["source", "n", "accuracy (95% CI)", "auto-accepted", "auto-accepted and wrong"],
               [[name, x["n"], f"{x['accuracy']} ({x['accuracy_ci95'][0]}–{x['accuracy_ci95'][1]})"
                 if x["accuracy_ci95"] else x["accuracy"], x["auto_accepted"],
                 x["auto_accepted_wrong"]] for name, x in tests.items()]),
    ]


def _unseen_source_tests(meta: dict) -> list[str]:
    tests = meta.get("unseen_source_tests")
    if not tests:
        return []
    rows = []
    for name, x in tests.items():
        if not x.get("measured"):
            rows.append([name, "not measured", "–", "–", "–"])
            continue
        predicted = ", ".join(f"{k}: {v}" for k, v in x["predicted"].items())
        rows.append([name, x["n"], predicted, x["auto_accepted"], x["auto_accepted_wrong"]])
    return [
        "",
        "### External sources the model wasn't trained on",
        "",
        "The model need not recognise these types, but it must not auto-accept a wrong one "
        "(`unseen_source_gates`). A source that can't be measured fails its gate.",
        "",
        _table(["source", "n", "predicted", "auto-accepted", "auto-accepted and wrong"], rows),
    ]


def _left_out_layouts(meta: dict) -> list[str]:
    result = meta.get("left_out_layouts")
    if not result:
        return []
    rows = [[layout, x["label"], x["n"], x["correct"],
             ", ".join(f"{k}: {v}" for k, v in x["predicted"].items()), x["median_confidence"],
             x["threshold"], x["auto_accepted"], x["auto_accepted_wrong"]]
            for layout, x in result["layouts"].items()]
    return [
        "",
        "### Synthetic training layouts left out in turn (training data only)",
        "",
        "Each layout is left out of train and validation, the model is trained without it, and "
        "the layout's documents are classified at that model's threshold. A wrong type must not "
        "be auto-accepted (`layout_gates`)."
        + (" Each model's threshold was selected on its validation split plus the other layouts' "
           "left-out documents, never the layout's own, as the released model's threshold was."
           if result.get("threshold_policy") == "left-out-layouts" else ""),
        "",
        _table(["layout", "type", "n", "correct", "predicted", "median confidence",
                "threshold", "auto-accepted", "auto-accepted and wrong"], rows),
    ]


def _left_out_families(meta: dict) -> list[str]:
    result = meta.get("left_out_families")
    if not result:
        return []
    rows = [[family, ", ".join(x["forms"]), x["label"], x["n"], x["correct"],
             ", ".join(f"{k}: {v}" for k, v in x["predicted"].items()), x["median_confidence"],
             x["threshold"], x["auto_accepted"], x["auto_accepted_wrong"]]
            for family, x in result["families"].items()]
    return [
        "",
        "### Training form families left out in turn (training data only)",
        "",
        "Each training family of the filled US federal forms is left out of training, the "
        "model is trained without it, and the family's documents are classified at that "
        "model's threshold, selected on its validation split. A wrong type must not be "
        "auto-accepted (`family_gates`).",
        "",
        _table(["family", "forms", "type", "n", "correct", "predicted", "median confidence",
                "threshold", "auto-accepted", "auto-accepted and wrong"], rows),
    ]


def _left_out_senders(meta: dict) -> list[str]:
    result = meta.get("left_out_senders")
    if not result:
        return []
    rows = [[fold, x["senders"], x["n"], x["correct"],
             ", ".join(f"{k}: {v}" for k, v in x["predicted"].items()), x["median_confidence"],
             x["threshold"], x["auto_accepted"], x["auto_accepted_wrong"]]
            for fold, x in result["folds"].items()]
    return [
        "",
        "### Training senders of the letters left out in turn (training data only)",
        "",
        f"The training senders are divided into {len(rows)} folds with a fixed seed. Each fold is "
        "left out of train and validation, the model is trained without it, and its letters are "
        "classified at that model's threshold. None may be auto-accepted as another type "
        "(`sender_gates`).",
        "",
        _table(["fold", "senders", "n", "correct", "predicted", "median confidence",
                "threshold", "auto-accepted", "auto-accepted and wrong"], rows),
    ]


def _left_out_swedish_layouts(meta: dict) -> list[str]:
    result = meta.get("left_out_swedish_layouts")
    if not result:
        return []
    rows = [[layout, x["label"], x["n"], x["correct"],
             ", ".join(f"{k}: {v}" for k, v in x["predicted"].items()), x["median_confidence"],
             x["threshold"], x["auto_accepted"], x["auto_accepted_wrong"]]
            for layout, x in result["layouts"].items()]
    return [
        "",
        "### Synthetic Swedish layouts left out in turn (training data only)",
        "",
        "Each layout of the generated Swedish documents is left out of train and validation, the "
        "model is trained without it, and the layout's documents are classified at that model's "
        "threshold. A wrong type must not be auto-accepted (`swedish_layout_gates`).",
        "",
        _table(["layout", "type", "n", "correct", "predicted", "median confidence",
                "threshold", "auto-accepted", "auto-accepted and wrong"], rows),
    ]


def _swedish_probe_2(meta: dict) -> list[str]:
    return _swedish_probe(
        meta, "swedish_probe_2", "Second Swedish probe",
        "250 synthetic Swedish documents of all five types, never trained on and pinned before any "
        "Swedish training document was written (`ml/datasets/swedish_probe_2.py`). They need not be "
        "recognised, but a wrong type must not be auto-accepted (`swedish_probe_2_gates`).")


def _swedish_probe(
        meta: dict, key: str = "swedish_probe", title: str = "Swedish shortcut probe",
        text: str = "200 synthetic Swedish documents of the four types that aren't letters, never "
                    "trained on (`ml/datasets/swedish_probe.py`). They need not be recognised, but a "
                    "wrong type must not be auto-accepted (`swedish_probe_gates`).") -> list[str]:
    result = meta.get(key)
    if not result:
        return []
    if not result.get("measured"):
        return ["", f"### {title}", "", f"Not measured: {result.get('reason')}"]
    rows = [[label, x["n"], round(x["accuracy"] * x["n"]),
             ", ".join(f"{k}: {v}" for k, v in x["predicted"].items()), x["auto_accepted"],
             x["auto_accepted_wrong"]]
            for label, x in result["by_type"].items()]
    return [
        "",
        f"### {title}",
        "",
        text,
        "",
        _table(["type", "n", "correct", "predicted", "auto-accepted", "auto-accepted and wrong"],
               rows),
    ]


def _receipt_check(ev: dict) -> list[str]:
    r = ev.get("receipt_check")
    if not r:
        return []
    left_out = r["left_out_layouts"]
    return [
        "",
        "### Receipt check",
        "",
        f"A second model decides first whether a document is a receipt (score ≥ {r['cutoff']}). "
        "Every other document gets the type and confidence reported below, as without the check. "
        f"On the test split it calls {r['false_alarms']} of {r['other_documents']} documents of "
        f"other types a receipt, and recognises {r['recognised']} of {r['receipts']} made-up "
        "receipts:",
        "",
        _table(["receipt layout", "in training", "n", "recognised"],
               [[name, "no" if x["held_out"] else "yes", x["n"], x["recognised"]]
                for name, x in r["layouts"].items()]),
        "",
        "Training data only, each layout of the other types left out in turn: "
        f"{left_out['false_alarms']} documents called a receipt (highest score "
        f"{max(x['highest_score'] for x in left_out['layouts'].values())}).",
    ]


def render_report(meta: dict, ev: dict, gates: dict) -> str:
    cls = ev["classification"]
    cal = ev["calibration"]
    routing = ev["routing"]
    ext = ev["extraction"]
    manifest = meta["dataset_manifest"]
    labels = cls["confusion_matrix"]["labels"]
    lines = [
        f"# Evaluation report: {meta['name']} {meta['version']}",
        "",
        f"* Algorithm: `{meta['algorithm']}`",
        f"* Extractor: `{meta['extractor_version']}`",
        f"* Dataset: `{meta['dataset_version']}`",
        f"* Created: {meta['created_at']}",
        f"* Environment: Python {meta['environment']['python']}, "
        f"scikit-learn {meta['environment']['scikit_learn']}",
        "",
        _caveat(manifest),
        "",
        "## Dataset",
        "",
        _table(
            ["split", "n", *labels],
            [[s, manifest["splits"][s]["n"], *[manifest["splits"][s]["labels"].get(lbl, 0) for lbl in labels]]
             for s in ("train", "validation", "test")],
        ),
        "",
        f"Test split: {manifest['splits']['test']['holdout_template_docs']} documents use "
        f"held-out templates never seen in training, {manifest['splits']['test']['noisy_docs']} "
        f"have simulated OCR noise, {manifest['splits']['test']['confuser_docs']} are cross-class "
        f"confusers. Leakage check: {manifest['leakage_check']['identical_texts_across_splits']} "
        "identical texts across splits.",
        *_external_data(manifest, ev),
        "",
        "## Quality gates",
        "",
        _table(["gate", "op", "required", "actual", "passed"],
               [[g["name"], g["op"], g["value"], g["actual"], "yes" if g["passed"] else "**no**"]
                for g in gates["results"]]),
        "",
        f"**Overall: {'PASSED' if gates['passed'] else 'FAILED'}**",
        *_unseen_source_tests(meta),
        *_left_out_layouts(meta),
        *_left_out_families(meta),
        *_left_out_senders(meta),
        *_left_out_swedish_layouts(meta),
        *_swedish_probe(meta),
        *_swedish_probe_2(meta),
        *_receipt_check(ev),
        "",
        "## Classification (test split)",
        "",
        f"Accuracy {cls['accuracy']}, macro-precision {cls['macro_precision']}, "
        f"macro-recall {cls['macro_recall']}, **macro-F1 {cls['macro_f1']}**.",
        "",
        _table(["class", "precision", "recall", "F1", "support"],
               [[k, v["precision"], v["recall"], v["f1"], v["support"]]
                for k, v in cls["per_class"].items()]),
        "",
        "### Confusion matrix (rows = true, columns = predicted)",
        "",
        _table(["", *labels], [[labels[i], *row] for i, row in enumerate(cls["confusion_matrix"]["matrix"])]),
        "",
        "### Slices",
        "",
        _table(["slice", "n", "accuracy"], [[k, v["n"], v["accuracy"]] for k, v in ev["slices"].items()]),
        "",
        "### Most common confusions",
        "",
        _table(["true", "predicted", "count"],
               [[c["true"], c["predicted"], c["count"]] for c in ev["top_confusions"]]) or "none",
        "",
        "## Calibration (test split)",
        "",
        _table(["model", "ECE", "overconfidence error", "Brier"],
               [["uncalibrated LR", cal["uncalibrated"]["ece"],
                 cal["uncalibrated"]["overconfidence_error"], cal["uncalibrated"]["brier"]],
                ["temperature-scaled" if "temperature" in meta["algorithm"] else "sigmoid-calibrated",
                 cal["calibrated"]["ece"], cal["calibrated"]["overconfidence_error"],
                 cal["calibrated"]["brier"]]]),
        "",
        "Overconfidence error is the share of ECE where mean confidence exceeds accuracy. "
        "Underconfidence on unseen layouts is expected here: the calibration split contains only "
        "training layouts, so unfamiliar layouts get lower confidence and are routed to review.",
        "",
        "Reliability (calibrated):",
        "",
        _table(["confidence bin", "count", "accuracy", "mean confidence"],
               [[b["bin"], b["count"], b["accuracy"], b["mean_confidence"]]
                for b in cal["calibrated"]["bins"]]),
        "",
        "## Confidence-based routing",
        "",
        f"Threshold **{routing['threshold']}** was selected on the "
        f"*{ev['thresholds']['classification'].get('selected_on', 'validation split')}* as the lowest "
        f"confidence at which accepted predictions reach "
        f"{ev['thresholds']['classification']['target_accuracy']:.0%} accuracy. On the test split:",
        "",
        f"* coverage (no review needed for document type): {routing['test_coverage']}",
        f"* accuracy of auto-accepted types: {routing['test_accepted_accuracy']}",
        f"* review rate: {routing['test_review_rate']}",
        *(f"  * layouts {text}: {x['flagged']} of {x['n']} ({x['review_rate']})"
          for text, x in (("the model was trained on", routing["review_by_layout"]["known"]),
                          ("the model wasn't trained on", routing["review_by_layout"]["unseen"]))),
        f"* misclassifications caught by review: {routing['errors_caught_by_review']}, "
        f"auto-accepted misclassifications: {routing['errors_auto_accepted']}",
        "",
        _table(["threshold", "coverage", "accepted accuracy"],
               [[c["threshold"], c["coverage"], c["accepted_accuracy"]] for c in routing["coverage_curve"]]),
        *_validation_by_source(ev, manifest),
        *_source_tests(ev),
        *_approved_documents(ev, manifest),
        "",
        "### Hardest test examples",
        "",
        _table(["doc", "true", "predicted", "confidence", "template", "tags"],
               [[h["doc_id"], h["true"], h["predicted"], h["confidence"], h["template"], ", ".join(h["tags"])]
                for h in ev["hard_examples"]]),
        "",
        "## Field extraction (test split)",
        "",
        "Exact match on normalized values. *Oracle type* uses the true document type (isolates "
        "extraction quality); *end-to-end* uses the predicted type.",
        "",
        _table(["setting", "precision", "recall", "F1"],
               [[k, ext[k]["micro"]["precision"], ext[k]["micro"]["recall"], ext[k]["micro"]["f1"]]
                for k in ("oracle_type", "end_to_end", "holdout_templates", "ocr_noise")]),
        "",
        _table(["field", "precision", "recall", "F1", "exact match", "n"],
               [[k, v["precision"], v["recall"], v["f1"], v["exact_match"], v["support"]]
                for k, v in ext["oracle_type"]["per_field"].items()]),
        "",
        f"Field confidence threshold **{ev['thresholds']['field']['threshold']}** (selected on "
        f"validation for {ev['thresholds']['field']['target_accuracy']:.0%} precision). Effect on "
        f"test: {ext['threshold_effect_test']}",
        "",
        "## Inference latency",
        "",
        _table(["component", "p50 ms", "p95 ms", "throughput/s"],
               [[k, v["p50_ms"], v["p95_ms"], v["throughput_per_s"]]
                for k, v in ev["latency"].items() if isinstance(v, dict)]),
        "",
        f"Setup: {ev['latency']['setup']}.",
        "",
        "## Known limitations",
        "",
        "* Synthetic data: templates and extraction rules share an author; real documents will "
        "show more layout variety, handwriting and scan artefacts.",
        "* Extraction confidence is a heuristic score; only its *threshold* is evidence-based.",
        "* Dates in `dd/mm/yyyy` form are assumed day-first (European convention).",
        "* English-only text; Swedish documents would need retraining and Tesseract `swe` data.",
        "",
    ]
    return "\n".join(lines)
