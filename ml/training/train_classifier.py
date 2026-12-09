"""Reproducible training + evaluation of the document classifier and extractor.

    python -m ml.training.train_classifier --version 1.1.0 --template-set v2 --out artifacts/models

Produces a model package directory:
    model.joblib            fitted classifier (loaded by the inference worker)
    metadata.json           version, dataset version, thresholds, metrics, gates
    evaluation.json         full evaluation results
    evaluation_report.md    human-readable report

Evaluation protocol (docs/03-ai-ml.md):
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
from ml.classification.baseline import ALGORITHM, TextClassifier
from ml.datasets.build import Dataset, build
from ml.datasets.synthetic import LABELS
from ml.evaluation import metrics as M
from ml.evaluation.report import render_report
from ml.extraction.extractor import EXTRACTOR_VERSION, RuleBasedExtractor

MODEL_NAME = "document-classifier"
CLASSIFICATION_TARGET_ACCURACY = 0.99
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
            records.append((name, truth, e.value if e else None, e.confidence if e else None))
    return records


def select_field_threshold(records) -> dict:
    scored = [(c, p is not None and t is not None and M._eq(t, p))
              for _, t, p, c in records if p is not None and c is not None]
    conf = np.array([c for c, _ in scored])
    correct = np.array([ok for _, ok in scored], dtype=float)
    return M.select_threshold(conf, correct, FIELD_TARGET_PRECISION, default=0.9)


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


def check_gates(values: dict) -> dict:
    spec = json.loads(GATES_FILE.read_text())
    results, failed = [], []
    for gate in spec["gates"]:
        value = values.get(gate["name"])
        ok = value is not None and (value >= gate["value"] if gate["op"] == ">=" else value <= gate["value"])
        results.append({**gate, "actual": value, "passed": ok})
        if not ok:
            failed.append(gate["name"])
    return {"passed": not failed, "failed": failed, "results": results}


def train_and_evaluate(dataset: Dataset, seed: int = 13) -> dict:
    tr, va, te = dataset.train, dataset.validation, dataset.test
    clf, raw = TextClassifier.train(
        [d.text for d in tr], [d.label for d in tr], [d.text for d in va], [d.label for d in va],
        seed=seed,
    )
    labels = clf.labels

    # --- validation: threshold selection -------------------------------------
    va_proba = clf.predict_proba([d.text for d in va])
    va_pred = [labels[i] for i in va_proba.argmax(1)]
    va_conf = va_proba.max(1)
    va_correct = np.array([p == d.label for p, d in zip(va_pred, va, strict=True)], dtype=float)
    cls_threshold = M.select_threshold(va_conf, va_correct, CLASSIFICATION_TARGET_ACCURACY)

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
    va_records = evaluate_extraction(extractor, va)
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
            "routing": routing,
            "slices": slices,
            "top_confusions": [{"true": a, "predicted": b, "count": n}
                               for (a, b), n in confusions.most_common(8)],
            "hard_examples": hard,
            "extraction": extraction,
            "latency": latency,
        },
        "gates": check_gates(gate_values),
        "gate_values": gate_values,
    }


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
        mlflow.log_artifacts(str(package_dir))
        return run.info.run_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=None, help="model version (default: timestamp)")
    parser.add_argument("--out", default="artifacts/models")
    parser.add_argument("--seed", type=int, default=42, help="dataset seed")
    parser.add_argument("--feedback", type=Path, default=None,
                        help="JSONL from `app.cli export-feedback` to add to training data")
    parser.add_argument("--template-set", choices=["v1", "v2"], default="v2",
                        help="synthetic training layouts (v1 = original, v2 = more diverse)")
    parser.add_argument("--n-train", type=int, default=1800)
    parser.add_argument("--n-val", type=int, default=600)
    parser.add_argument("--n-test", type=int, default=800)
    parser.add_argument("--report-dir", type=Path, default=None,
                        help="also copy the markdown report here (e.g. docs/evaluation)")
    args = parser.parse_args(argv)

    dataset = build(seed=args.seed, n_train=args.n_train, n_val=args.n_val, n_test=args.n_test,
                    feedback=args.feedback, template_set=args.template_set)
    print(f"dataset {dataset.version}: train={len(dataset.train)} "
          f"val={len(dataset.validation)} test={len(dataset.test)}")
    result = train_and_evaluate(dataset)
    ev = result["evaluation"]
    version = args.version or datetime.now(UTC).strftime("%Y.%m.%d-%H%M")
    package_dir = Path(args.out) / MODEL_NAME / version
    package_dir.mkdir(parents=True, exist_ok=True)

    joblib.dump(result["classifier"], package_dir / "model.joblib")
    meta = {
        "name": MODEL_NAME,
        "version": version,
        "algorithm": ALGORITHM,
        "extractor_version": EXTRACTOR_VERSION,
        "dataset_version": dataset.version,
        "dataset_manifest": dataset.manifest,
        "labels": result["classifier"].labels,
        "seed": args.seed,
        "created_at": datetime.now(UTC).isoformat(),
        # Checked by the inference worker before it loads the pickle (ml/environment.py).
        "environment": ml_environment.current(),
        "thresholds": {
            "classification": ev["thresholds"]["classification"]["threshold"],
            "field": ev["thresholds"]["field"]["threshold"],
            "selection": {
                "classification_target_accuracy": CLASSIFICATION_TARGET_ACCURACY,
                "field_target_precision": FIELD_TARGET_PRECISION,
                "selected_on": "validation split",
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
    (package_dir / "evaluation.json").write_text(json.dumps(ev, indent=2, default=str))
    report = render_report(meta, ev, result["gates"])
    (package_dir / "evaluation_report.md").write_text(report)
    run_id = log_mlflow(meta, ev, package_dir)
    if run_id:
        meta["mlflow_run_id"] = run_id
    (package_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / f"{MODEL_NAME}-{version}.md").write_text(report)
        (args.report_dir / f"{MODEL_NAME}-{version}.json").write_text(
            json.dumps({"metadata": meta, "evaluation": ev}, indent=2, default=str))

    print(json.dumps(meta["metrics"], indent=2))
    print(f"quality gates passed: {result['gates']['passed']} {result['gates']['failed']}")
    print(f"package written to {package_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
