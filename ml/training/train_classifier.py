"""Reproducible training + evaluation of the document classifier and extractor.

    python -m ml.training.train_classifier --version 1.1.20 --template-set v2 --out artifacts/models

Produces a model package directory:
    model.joblib            fitted classifier (loaded by the inference worker)
    metadata.json           version, dataset version, thresholds, metrics, gates
    evaluation.json         full evaluation results
    evaluation_report.md    human-readable report

Evaluation protocol (docs/ai-ml.md):
* train on `train`, calibrate and select thresholds on `validation`,
* report everything on `test`, which also contains held-out templates.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import sklearn

from ml import environment as ml_environment
from ml.classification.baseline import CALIBRATION_METHODS, algorithm
from ml.datasets import swedish_probe, swedish_probe_2
from ml.datasets.build import Dataset, build
from ml.datasets.combined import (
    APPROVED,
    LETTERS,
    SYNTHETIC,
    TEST_SOURCES,
    TRAINING_SOURCES,
    _load_training_split,
    combine,
    load_test_split,
    source_of,
)
from ml.datasets.forms import FORM_SETS
from ml.datasets.synthetic import LABELS, NEVER_PRINTED, TEMPLATE_SETS
from ml.evaluation import external_eval
from ml.evaluation import metrics as M
from ml.evaluation.report import render_report
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor
from ml.training import (
    approved_documents,
    left_out_families,
    left_out_layouts,
    left_out_senders,
    left_out_swedish,
    receipt_check,
)
from ml.training.fitting import (
    CALIBRATIONS,
    CLASSIFICATION_TARGET_ACCURACY,
    fit,
    select_classification_threshold,
)

MODEL_NAME = "document-classifier"
FIELD_TARGET_PRECISION = 0.97
GATES_FILE = Path(__file__).with_name("quality_gates.json")


def evaluate_extraction(extractor: RuleBasedExtractor, docs, labels: list[str] | None = None):
    records = []
    for i, d in enumerate(docs):
        doc_type = labels[i] if labels else d.label
        found = {e.name: e for e in extractor.extract(doc_type, d.pages)}
        names = set(extractor.field_names(d.label)) | set(found)
        for name in names:
            truth = d.fields.get(name) if doc_type == d.label or name in d.fields else None
            e = found.get(name)
            if name in NEVER_PRINTED and not (e and e.value):
                continue
            records.append((name, truth, e.value if e else None, e.confidence if e else None))
    return records


def select_field_threshold(records) -> dict:
    scored = [(c, p is not None and t is not None and M._eq(t, p))
              for _, t, p, c in records if p is not None and c is not None]
    conf = np.array([c for c, _ in scored])
    correct = np.array([ok for _, ok in scored], dtype=float)
    return M.select_threshold(conf, correct, FIELD_TARGET_PRECISION)


def field_threshold_effect(records, threshold: float) -> dict:
    predicted = [(c, p is not None and t is not None and M._eq(t, p))
                 for _, t, p, c in records if p is not None and c is not None]
    accepted = [ok for c, ok in predicted if c >= threshold]
    return {
        "threshold": threshold,
        "predicted_fields": len(predicted),
        "auto_accepted_share": round(len(accepted) / len(predicted), 4) if predicted else None,
        "accepted_precision": round(sum(accepted) / len(accepted), 4) if accepted else None,
        "flagged_for_review": len(predicted) - len(accepted),
    }


def check_gates(values: dict, sources: tuple[str, ...] = (), unseen: tuple[str, ...] = (),
                layouts: bool = False, families: bool = False, probe: bool = False,
                senders: bool = False, probe_2: bool = False,
                swedish_layouts: bool = False, receipts: bool = False) -> dict:
    """The synthetic gates, plus each source gate for every third-party training source,
    each unseen-source gate for every external source the model wasn't trained on, and the
    left-out gates (layout, family, sender, Swedish layout), the Swedish probe gates and the
    receipt check's gates when they were run."""
    spec = json.loads(GATES_FILE.read_text())
    gates = list(spec["gates"]) + [
        {**g, "name": f"{source}_{g['name']}"} for source in sources for g in spec["source_gates"]
    ] + [
        {**g, "name": f"{source}_{g['name']}"} for source in unseen
        for g in spec["unseen_source_gates"]
    ] + (list(spec["layout_gates"]) if layouts else []) + (
        list(spec["family_gates"]) if families else []) + (
        list(spec["sender_gates"]) if senders else []) + (
        list(spec["swedish_probe_gates"]) if probe else []) + (
        list(spec["swedish_probe_2_gates"]) if probe_2 else []) + (
        list(spec["swedish_layout_gates"]) if swedish_layouts else []) + (
        list(spec["receipt_gates"]) if receipts else [])
    results, failed = [], []
    for gate in gates:
        if gate["op"] not in (">=", "<="):
            raise ValueError(f"gate {gate['name']} has an unknown comparison {gate['op']!r}")
        value = values.get(gate["name"])
        ok = value is not None and (value >= gate["value"] if gate["op"] == ">=" else value <= gate["value"])
        results.append({**gate, "actual": value, "passed": ok})
        if not ok:
            failed.append(gate["name"])
    return {"passed": not failed, "failed": failed, "results": results}


def train_and_evaluate(dataset: Dataset, seed: int = 13, out_of_layout=None,
                       calibrate_on: str = "validation", method: str = "sigmoid",
                       fitter=None) -> dict:
    """`out_of_layout`: (confidence, correct) on synthetic training layouts, each predicted by
    a model trained without it (`left_out_layouts.out_of_layout_evidence`). Given, the
    classification threshold is selected on validation plus those predictions (an option
    added after 1.4.0, used by no released model). `fitter`: another classifier with `fit`'s
    signature and result (the transformer comparison); the evaluation is the same."""
    tr, va, te = dataset.train, dataset.validation, dataset.test
    clf, raw, exclude = (fitter or fit)(tr, va, seed, calibrate_on, method)
    labels = clf.labels

    # --- validation: threshold selection -------------------------------------
    cls_threshold, va_conf, va_correct = select_classification_threshold(clf, va)
    if out_of_layout is not None:
        cls_threshold = {**left_out_layouts.threshold(va_conf, va_correct, "left-out-layouts",
                                                      out_of_layout),
                         "selected_on": "validation split and left-out synthetic training layouts",
                         "out_of_layout_n": len(out_of_layout[0])}
    validation_by_source = _by_source(va, va_correct, va_conf >= cls_threshold["threshold"])

    # --- test: classification ------------------------------------------------
    te_proba = clf.predict_proba([d.text for d in te])
    te_pred = [labels[i] for i in te_proba.argmax(1)]
    te_conf = te_proba.max(1)
    y_true = [d.label for d in te]
    correct = np.array([p == t for p, t in zip(te_pred, y_true, strict=True)], dtype=float)
    cls_metrics = M.classification_metrics(y_true, te_pred, LABELS)

    raw_proba = raw.predict_proba([d.text for d in te])
    raw_correct = np.array([raw.labels[i] == t for i, t in zip(raw_proba.argmax(1), y_true, strict=True)],
                           dtype=float)
    calibration = {
        "calibrated": {**M.expected_calibration_error(te_conf, correct),
                       "brier": M.multiclass_brier(te_proba, y_true, labels)},
        "uncalibrated": {**M.expected_calibration_error(raw_proba.max(1), raw_correct),
                         "brier": M.multiclass_brier(raw_proba, y_true, raw.labels)},
    }
    t = cls_threshold["threshold"]
    accepted = te_conf >= t
    routing = {
        "threshold": t,
        "test_coverage": round(float(accepted.mean()), 4),
        "test_accepted_accuracy": round(float(correct[accepted].mean()), 4) if accepted.any() else None,
        "test_review_rate": round(float(1 - accepted.mean()), 4),
        "review_by_layout": review_by_layout(te, accepted),
        "errors_caught_by_review": int(((1 - correct) * (~accepted)).sum()),
        "errors_auto_accepted": int(((1 - correct) * accepted).sum()),
        "coverage_curve": M.coverage_curve(te_conf, correct),
    }

    def subset_acc(pred_fn) -> dict:
        idx = [i for i, d in enumerate(te) if pred_fn(d)]
        return {"n": len(idx), "accuracy": round(float(correct[idx].mean()), 4) if idx else None}

    slices = {
        "holdout_templates": subset_acc(lambda d: d.holdout_template),
        "seen_templates": subset_acc(lambda d: not d.holdout_template),
        "ocr_noise": subset_acc(lambda d: d.noisy),
        "clean": subset_acc(lambda d: not d.noisy),
        "confusers": subset_acc(lambda d: "confuser" in d.tags),
    }
    confusions = Counter((t_, p) for t_, p in zip(y_true, te_pred, strict=True) if t_ != p)
    hard = sorted(
        [
            {"doc_id": d.doc_id, "true": d.label, "predicted": p, "confidence": round(float(c), 4),
             "template": d.template, "tags": d.tags}
            for d, p, c in zip(te, te_pred, te_conf, strict=True)
            if p != d.label or c < t
        ],
        key=lambda x: x["confidence"],
    )[:15]

    # --- extraction ----------------------------------------------------------
    extractor = RuleBasedExtractor()
    # Synthetic validation only: third-party gold values are partial (a value that couldn't
    # be derived would count a correct prediction as wrong).
    va_records = evaluate_extraction(extractor, [d for d in va if source_of(d) == SYNTHETIC])
    fld_threshold = select_field_threshold(va_records)
    te_records = evaluate_extraction(extractor, te)
    e2e_records = evaluate_extraction(extractor, te, te_pred)
    extraction = {
        "oracle_type": M.extraction_metrics(te_records),
        "end_to_end": M.extraction_metrics(e2e_records),
        "threshold_effect_test": field_threshold_effect(te_records, fld_threshold["threshold"]),
        "holdout_templates": M.extraction_metrics(
            evaluate_extraction(extractor, [d for d in te if d.holdout_template])
        ),
        "ocr_noise": M.extraction_metrics(evaluate_extraction(extractor, [d for d in te if d.noisy])),
    }

    # --- latency -------------------------------------------------------------
    sample = te[0]
    latency = {
        "classifier": M.latency(lambda: clf.predict(sample.text)),
        "extractor": M.latency(lambda: extractor.extract(sample.label, sample.pages)),
        "setup": f"single document, {platform.machine()} {platform.system()}, Python "
                 f"{platform.python_version()}, scikit-learn {sklearn.__version__}, 1 thread",
    }

    gate_values = {
        "test_macro_f1": cls_metrics["macro_f1"],
        "test_min_class_recall": min(v["recall"] for v in cls_metrics["per_class"].values()),
        "test_ece": calibration["calibrated"]["ece"],
        "test_overconfidence_error": calibration["calibrated"]["overconfidence_error"],
        "test_accepted_accuracy_at_threshold": routing["test_accepted_accuracy"],
        "test_extraction_micro_f1": extraction["oracle_type"]["micro"]["f1"],
        "test_holdout_template_accuracy": slices["holdout_templates"]["accuracy"],
    }
    return {
        "classifier": clf,
        "evaluation": {
            "classification": cls_metrics,
            "calibration": calibration,
            "thresholds": {"classification": cls_threshold, "field": fld_threshold},
            "validation_by_source": validation_by_source,
            "routing": routing,
            "slices": slices,
            "top_confusions": [{"true": a, "predicted": b, "count": n}
                               for (a, b), n in confusions.most_common(8)],
            "hard_examples": hard,
            "extraction": extraction,
            "latency": latency,
            # Counts only: the excluded terms themselves are names and are never stored.
            **({"vocabulary_filter": {"excluded_word_terms": len(exclude),
                                      "rule": "ml/classification/vocabulary.py"}}
               if exclude is not None else {}),
        },
        "gates": check_gates(gate_values),
        "gate_values": gate_values,
    }


def review_by_layout(docs, accepted: np.ndarray) -> dict:
    """Documents that go to review because of their type, for layouts the model was trained on
    and for those it wasn't."""
    out = {}
    for name, held_out in (("known", False), ("unseen", True)):
        chosen = np.array([d.holdout_template == held_out for d in docs], dtype=bool)
        n, flagged = int(chosen.sum()), int((chosen & ~accepted).sum())
        out[name] = {"n": n, "flagged": flagged, "review_rate": round(flagged / n, 4) if n else None}
    return out


def evaluate_sources(classifier, threshold: float, sources: tuple[str, ...],
                     data_dir: Path) -> dict[str, dict]:
    """Classification on each training source's own frozen test split, for its gates.

    The training configuration must not be tuned on these numbers (ADR 0011): they are test
    results, measured whenever a model is trained on the source.
    """
    return {name: external_eval.classify(load_test_split(name, data_dir), classifier, threshold)
            for name in sources}


def evaluate_unseen_sources(classifier, threshold: float, sources: tuple[str, ...],
                            data_dir: Path) -> dict[str, dict]:
    """Classification on the test split of each external source the model wasn't trained on,
    for the unseen-source gates. A source whose data is missing or doesn't match its pins is
    recorded as not measured, and its gate fails. Test results: nothing may be tuned on them
    (ADR 0011)."""
    out = {}
    for name in sources:
        try:
            docs = load_test_split(name, data_dir)
        except (FileNotFoundError, ValueError) as exc:
            out[name] = {"measured": False, "reason": str(exc)}
            continue
        out[name] = {"measured": True, **external_eval.classify(docs, classifier, threshold)}
    return out


def evaluate_swedish_probe(classifier, threshold: float, probe=swedish_probe) -> dict:
    """Classification of a Swedish shortcut probe (`ml/datasets/swedish_probe.py` or
    `swedish_probe_2.py`), for its gate. A probe that doesn't match its pin is recorded as not
    measured, and the gate fails. Like a test split, nothing may be tuned on it."""
    try:
        docs = probe.load()
    except ValueError as exc:
        return {"measured": False, "reason": str(exc)}
    out = {"measured": True, "sha256": probe.PROBE_SHA256,
           **external_eval.classify(docs, classifier, threshold)}
    out["by_type"] = {label: external_eval.classify([d for d in docs if d.label == label],
                                                    classifier, threshold)
                      for label in probe.LAYOUTS}
    return out


def _by_source(docs, correct: np.ndarray, accepted: np.ndarray) -> dict:
    """Validation results per data source (ADR 0011: a model must not score by source)."""
    out = {}
    for name in sorted({source_of(d) for d in docs}):
        idx = [i for i, d in enumerate(docs) if source_of(d) == name]
        ok, acc = correct[idx], accepted[idx]
        out[name] = {
            "n": len(idx),
            "accuracy": round(float(ok.mean()), 4),
            "auto_accepted_share": round(float(acc.mean()), 4),
            "accepted_accuracy": round(float(ok[acc].mean()), 4) if acc.any() else None,
            "errors_auto_accepted": int(((1 - ok) * acc).sum()),
        }
    return out


def log_mlflow(meta: dict, evaluation: dict, package_dir: Path) -> str | None:
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        return None
    try:
        import mlflow
    except ImportError:
        print("MLFLOW_TRACKING_URI set but mlflow is not installed; skipping tracking")
        return None
    mlflow.set_experiment("aurora-document-classifier")
    with mlflow.start_run(run_name=f"{meta['name']}-{meta['version']}") as run:
        mlflow.log_params({"algorithm": meta["algorithm"], "dataset_version": meta["dataset_version"],
                           "seed": meta["seed"], "extractor_version": EXTRACTOR_VERSION})
        mlflow.log_metrics({k: v for k, v in meta["metrics"].items() if isinstance(v, int | float)})
        meta["mlflow_run_id"] = run.info.run_id
        _write_metadata(meta, package_dir)  # so the logged package is complete
        mlflow.log_artifacts(str(package_dir))
        return run.info.run_id


def _write_metadata(meta: dict, package_dir: Path) -> None:
    (package_dir / "metadata.json").write_text(json.dumps(meta, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=None, help="model version (default: timestamp)")
    parser.add_argument("--out", default="artifacts/models")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--feedback", type=Path, default=None,
                        help="JSONL from `app.cli export-feedback` to add to training data")
    parser.add_argument("--template-set", choices=list(TEMPLATE_SETS), default="v2",
                        help="synthetic training layouts (v1 = original, v2 = more diverse, "
                             "v3 = two more per type, added after 1.4.0)")
    parser.add_argument("--n-train", type=int, default=1800)
    parser.add_argument("--n-val", type=int, default=600)
    parser.add_argument("--n-test", type=int, default=800)
    parser.add_argument("--external", default="",
                        help="comma-separated third-party sources to add to training and "
                             f"validation ({', '.join(TRAINING_SOURCES)}; ADR 0011). Needs "
                             "`make fetch-data external-ocr`")
    parser.add_argument("--letters-per-sender", type=int, default=None,
                        help="train on at most this many letters of each sender (phase 3 of "
                             "docs/ai-ml.md)")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--receipts", action="store_true",
                        help="put the receipt check in front of the classifier, which stays "
                             "the same (docs/ai-ml.md); synthetic data only")
    parser.add_argument("--left-out-layouts", action="store_true",
                        help="also run the left-out-layout gate for a synthetic-only model "
                             "(always run for a model trained on third-party data)")
    parser.add_argument("--threshold-on", choices=left_out_layouts.THRESHOLD_POLICIES,
                        default="validation",
                        help="select the classification threshold on the validation split, or "
                             "on it plus each synthetic training layout predicted by a model "
                             "trained without it (added after 1.4.0; no released model "
                             "uses it)")
    parser.add_argument("--calibrate-on", choices=CALIBRATIONS, default="validation",
                        help="calibrate the probabilities on the whole validation split, or on "
                             "its synthetic documents only (added after 1.4.0; no released "
                             "model uses it); thresholds are selected on "
                             "the whole split either way")
    parser.add_argument("--calibration", choices=CALIBRATION_METHODS, default="sigmoid",
                        help="one sigmoid per class, or one temperature for every class "
                             "(added after 1.4.0; no released model uses it)")
    parser.add_argument("--report-dir", type=Path, default=None,
                        help="also copy the markdown report here (e.g. docs/evaluation)")
    args = parser.parse_args(argv)

    if args.feedback and args.threshold_on != "validation":
        parser.error("--feedback needs --threshold-on validation: its report selects every "
                     "threshold there")
    dataset = build(seed=args.seed, n_train=args.n_train, n_val=args.n_val, n_test=args.n_test,
                    feedback=args.feedback, template_set=args.template_set)
    if args.feedback:
        report = dataset.manifest["feedback"]
        print(f"approved documents: {report['accepted']} of {report['read']} used, "
              f"rejected: {report['rejected'] or 'none'}")
    external = tuple(dict.fromkeys(s for s in args.external.split(",") if s))
    unknown = set(external) - set(TRAINING_SOURCES)
    if unknown:
        parser.error(f"unknown source(s): {', '.join(sorted(unknown))}")
    if external and args.receipts:
        parser.error("--receipts was only measured on synthetic training data, without --external")
    if external:
        dataset = combine(dataset, external, args.data_dir, args.seed, args.letters_per_sender)
    made = receipt_check.receipts(args.seed) if args.receipts else None
    if made is not None:
        dataset = receipt_check.described(dataset, made)
    print(f"dataset {dataset.version}: train={len(dataset.train)} "
          f"val={len(dataset.validation)} test={len(dataset.test)}")
    # Training data only: each synthetic training layout left out in turn (no test split).
    policy = args.threshold_on
    runs = (left_out_layouts.run(dataset, calibrate_on=args.calibrate_on, method=args.calibration)
            if external or args.left_out_layouts or policy != "validation" else None)
    result = train_and_evaluate(
        dataset, out_of_layout=(left_out_layouts.out_of_layout_evidence(runs)
                                if policy != "validation" else None),
        calibrate_on=args.calibrate_on, method=args.calibration)
    ev = result["evaluation"]
    approved = approved_documents.evaluate(dataset, calibrate_on=args.calibrate_on,
                                           method=args.calibration)
    if approved is not None:
        ev["approved_documents"] = approved
    tested = tuple(s for s in external if s in TEST_SOURCES)
    if external:
        ev["source_tests"] = evaluate_sources(
            result["classifier"], ev["thresholds"]["classification"]["threshold"], tested,
            args.data_dir)
        for name, r in ev["source_tests"].items():
            result["gate_values"][f"{name}_test_accuracy"] = r["accuracy"]
            result["gate_values"][f"{name}_test_auto_accepted_wrong"] = r["auto_accepted_wrong"]
        # Kept in the metadata, not in evaluation.json: this gate came after 1.2.1 was released,
        # and its evidence must stay reproducible. The registry reads the gates from here.
        unseen = tuple(s for s in TEST_SOURCES if s not in external)
        unseen_tests = evaluate_unseen_sources(
            result["classifier"], ev["thresholds"]["classification"]["threshold"], unseen,
            args.data_dir)
        for name, r in unseen_tests.items():
            result["gate_values"][f"{name}_test_auto_accepted_wrong"] = r.get("auto_accepted_wrong")
    else:
        unseen_tests = {}
    layouts = ({**left_out_layouts.summarize(runs, policy), "calibrated_on": args.calibrate_on,
                "calibration_method": args.calibration}
               if runs is not None else None)
    if layouts is not None:
        result["gate_values"][left_out_layouts.GATE] = layouts["auto_accepted_wrong"]
    # Training data only: each training form family left out in turn (1.5.0's pre-registration).
    families = (left_out_families.evaluate(dataset, calibrate_on=args.calibrate_on,
                                           method=args.calibration)
                if set(external) & set(FORM_SETS) else None)
    if families is not None:
        result["gate_values"][left_out_families.GATE] = families["auto_accepted_wrong"]
    # Training data only: the letters' training senders left out in 5 folds.
    senders = (left_out_senders.evaluate(dataset, calibrate_on=args.calibrate_on,
                                         method=args.calibration,
                                         letters=_load_training_split(LETTERS, args.data_dir)[0])
               if set(external) & set(left_out_senders.APPLIES_TO) else None)
    if senders is not None:
        result["gate_values"][left_out_senders.GATE] = senders["auto_accepted_wrong"]
    # Training data only: each synthetic Swedish layout left out in turn (phase 3).
    swedish = (left_out_swedish.evaluate(dataset, calibrate_on=args.calibrate_on,
                                         method=args.calibration)
               if set(external) & set(left_out_swedish.APPLIES_TO) else None)
    if swedish is not None:
        result["gate_values"][left_out_swedish.GATE] = swedish["auto_accepted_wrong"]
    # The Swedish shortcut probes, for a model trained on Swedish text (phases 2 and 3).
    probe_2 = (evaluate_swedish_probe(result["classifier"],
                                      ev["thresholds"]["classification"]["threshold"],
                                      swedish_probe_2)
               if set(external) & set(swedish_probe_2.APPLIES_TO) else None)
    if probe_2 is not None:
        result["gate_values"][swedish_probe_2.GATE] = probe_2.get("auto_accepted_wrong")
    probe = (evaluate_swedish_probe(result["classifier"],
                                    ev["thresholds"]["classification"]["threshold"])
             if set(external) & set(swedish_probe.APPLIES_TO) else None)
    if probe is not None:
        result["gate_values"][swedish_probe.GATE] = probe.get("auto_accepted_wrong")
    # The check is trained apart, so everything measured above holds for the classifier behind it.
    model, receipts = result["classifier"], None
    if made is not None:
        options = {"calibrate_on": args.calibrate_on, "method": args.calibration}
        model = receipt_check.put_first(model, dataset, made, **options)
        receipts = receipt_check.measure(model, dataset, made)
        receipts["left_out_layouts"] = receipt_check.left_out_layouts(dataset, made, **options)
        ev["receipt_check"] = receipts
        result["gate_values"].update(
            receipt_check.gate_values(receipts, receipts["left_out_layouts"]))
    if external or layouts is not None or receipts is not None:
        result["gates"] = check_gates(result["gate_values"], tested,
                                      tuple(unseen_tests), layouts is not None,
                                      families is not None, probe is not None,
                                      senders is not None, probe_2 is not None,
                                      swedish is not None, receipts is not None)
    version = args.version or datetime.now(UTC).strftime("%Y.%m.%d-%H%M")
    package_dir = Path(args.out) / MODEL_NAME / version
    package_dir.mkdir(parents=True, exist_ok=True)

    joblib.dump(model, package_dir / "model.joblib")
    meta = {
        "name": MODEL_NAME,
        "version": version,
        "algorithm": ("receipt check, then " if receipts else "") + algorithm(args.calibration),
        **({"calibrated_on": "synthetic validation documents"}
           if args.calibrate_on == "synthetic" else {}),
        "extractor_version": EXTRACTOR_VERSION,
        "dataset_version": dataset.version,
        "dataset_manifest": dataset.manifest,
        "training_sources": [SYNTHETIC, *([APPROVED] if approved else []), *external],
        "labels": model.labels,
        "seed": args.seed,
        "created_at": datetime.now(UTC).isoformat(),
        # Checked by the inference worker before it loads the pickle (ml/environment.py).
        "environment": ml_environment.current(),
        "thresholds": {
            "classification": ev["thresholds"]["classification"]["threshold"],
            "field": ev["thresholds"]["field"]["threshold"],
            **({"receipt": receipts["cutoff"]} if receipts else {}),
            "selection": {
                "classification_target_accuracy": CLASSIFICATION_TARGET_ACCURACY,
                "field_target_precision": FIELD_TARGET_PRECISION,
                "selected_on": ev["thresholds"]["classification"].get("selected_on",
                                                                      "validation split"),
            },
        },
        "metrics": {
            **result["gate_values"],
            "test_accuracy": ev["classification"]["accuracy"],
            "test_ece_uncalibrated": ev["calibration"]["uncalibrated"]["ece"],
            "test_review_rate": ev["routing"]["test_review_rate"],
            "test_extraction_e2e_micro_f1": ev["extraction"]["end_to_end"]["micro"]["f1"],
            "classifier_p50_ms": ev["latency"]["classifier"]["p50_ms"],
        },
        "quality_gates": result["gates"],
    }
    if unseen_tests:
        meta["unseen_source_tests"] = unseen_tests
    if layouts is not None:
        meta["left_out_layouts"] = layouts
    if families is not None:
        meta["left_out_families"] = families
    if senders is not None:
        meta["left_out_senders"] = senders
    if swedish is not None:
        meta["left_out_swedish_layouts"] = swedish
    if probe is not None:
        meta["swedish_probe"] = probe
    if probe_2 is not None:
        meta["swedish_probe_2"] = probe_2
    (package_dir / "evaluation.json").write_text(json.dumps(ev, indent=2, default=str))
    report = render_report(meta, ev, result["gates"])
    (package_dir / "evaluation_report.md").write_text(report)
    _write_metadata(meta, package_dir)
    log_mlflow(meta, ev, package_dir)
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / f"{MODEL_NAME}-{version}.md").write_text(report)
        (args.report_dir / f"{MODEL_NAME}-{version}.json").write_text(
            json.dumps({"metadata": meta, "evaluation": ev}, indent=2, default=str))

    print(json.dumps(meta["metrics"], indent=2))
    for label, x in (approved or {"types": {}})["types"].items():
        print(f"approved {label} documents that go to review because of their type: "
              f"{x['without']['flagged']} of {x['documents']} without this training, "
              f"{x['with']['flagged']} with it; wrong types accepted: "
              f"{x['without']['accepted_wrong']} and {x['with']['accepted_wrong']}")
    print(f"quality gates passed: {result['gates']['passed']} {result['gates']['failed']}")
    print(f"package written to {package_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
