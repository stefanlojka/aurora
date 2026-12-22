"""The transformer comparison (pre-registered in docs/evaluation/README.md; ADR 0005).

    python -m ml.training.train_transformer --model bge-small-en-v1.5 --report-dir docs/evaluation
    python -m ml.training.train_transformer --model distilbert-base-multilingual-cased ...

Fine-tunes one pinned transformer on 1.1.3's synthetic dataset and measures it as the
pre-registration fixes, once per model:

1. the left-out-layout gate (training data only): one fine-tuning per synthetic training layout;
2. fine-tuning on the whole training split, temperature calibration and threshold selection on
   validation, then the synthetic test split with the pipeline's own evaluation and gates;
3. the four external test splits, none of which the model was trained on;
4. latency on one CPU thread, weight size and fine-tuning time;

then checks the pre-registered success criterion against 1.1.3's published results. The
fine-tuned weights go to artifacts/experiments (git-ignored), for reproduction only: nothing
is packaged for the registry. Needs the `transformer` extra, the pinned weights in
data/models/<model> and, for step 3, the third-party data (`make fetch-data external-ocr
external-forms`). Expect hours on a laptop CPU.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from ml import environment as ml_environment
from ml.classification import transformer as T
from ml.datasets.build import build
from ml.datasets.forms import FORM_SETS
from ml.evaluation import metrics as M
from ml.evaluation.report import render_report
from ml.extraction.extractor import EXTRACTOR_VERSION
from ml.training import left_out_layouts
from ml.training.train_classifier import (
    GATES_FILE,
    check_gates,
    evaluate_unseen_sources,
    train_and_evaluate,
)

NAME = "document-classifier-transformer"
# 1.1.3's dataset; the pre-registration stops the experiment if the rebuild differs.
EXPECTED_DATASET = "synthetic-1.1.0-s42-ac3c4a39eb"
BASELINE_VERSION = "1.1.3"
EVIDENCE_DIR = Path("docs/evaluation")
# The external test sources of the pre-registration. The letters came after the experiment.
TEST_SOURCES = ("cuad", "fatura", *FORM_SETS)


def baseline(evidence_dir: Path = EVIDENCE_DIR) -> dict:
    """1.1.3's published results that the criterion compares with: its synthetic test review
    rate, and what it auto-accepts on each external test split."""
    meta = json.loads((evidence_dir / f"document-classifier-{BASELINE_VERSION}.json").read_text())
    external = {}
    for source in TEST_SOURCES:
        report = json.loads((evidence_dir / f"external-{source}.json").read_text())
        if report["model"]["version"] != BASELINE_VERSION:
            raise ValueError(f"external-{source}.json is not {BASELINE_VERSION}'s report")
        c = report["results"]["classification"]
        external[source] = {k: c[k] for k in ("n", "accuracy", "auto_accepted_correct",
                                               "auto_accepted_wrong")}
    return {"version": BASELINE_VERSION,
            "test_review_rate": meta["metadata"]["metrics"]["test_review_rate"],
            "external": external}


def criterion(gates: dict, layouts_wrong: int, unseen: dict, review_rate: float,
              base: dict) -> dict:
    """The pre-registered success criterion: better than 1.1.3 only if all four hold."""
    synthetic = {g["name"] for g in json.loads(GATES_FILE.read_text())["gates"]}
    results = {r["name"]: r["passed"] for r in gates["results"]}
    measured = all(r.get("measured") for r in unseen.values()) and set(unseen) == set(TEST_SOURCES)
    more_accepted = [s for s, r in unseen.items() if r.get("measured")
                     and r["auto_accepted_correct"] > base["external"][s]["auto_accepted_correct"]]
    checks = {
        "1_synthetic_gates": all(results.get(name, False) for name in synthetic),
        "2_left_out_layouts_none_wrong": layouts_wrong == 0,
        "3_external_none_wrong": measured and all(r["auto_accepted_wrong"] == 0
                                                  for r in unseen.values()),
        "4_less_review_or_more_accepted": review_rate < base["test_review_rate"]
        or bool(more_accepted),
    }
    return {"checks": checks, "better_than_baseline": all(checks.values()),
            "review_rate": review_rate, "baseline_review_rate": base["test_review_rate"],
            "external_sources_with_more_correct_auto_accepted": more_accepted}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", choices=list(T.MODELS), required=True)
    parser.add_argument("--model-dir", type=Path, default=None,
                        help="the pinned checkpoint (default: data/models/<model>)")
    parser.add_argument("--data-dir", type=Path, default=Path("data/external"))
    parser.add_argument("--out", type=Path, default=Path("artifacts/experiments"))
    parser.add_argument("--report-dir", type=Path, default=None,
                        help="also write the report and results here (e.g. docs/evaluation)")
    args = parser.parse_args(argv)

    import torch
    import transformers

    model_dir = args.model_dir or Path("data/models") / args.model
    pin = T.verify(model_dir, args.model)
    base = baseline()
    dataset = build(seed=42, template_set="v2")
    if dataset.version != EXPECTED_DATASET:
        parser.error(f"dataset {dataset.version} is not {EXPECTED_DATASET}: the experiment stops")
    settings = T.FineTuning()
    fit = T.fitter(model_dir, settings)
    durations: list[float] = []

    def timed_fit(*a, **kw):
        start = time.perf_counter()
        result = fit(*a, **kw)
        durations.append(time.perf_counter() - start)
        return result

    print(f"{args.model}: left-out-layout gate (training data only)", flush=True)
    runs = left_out_layouts.run(dataset, fitter=timed_fit)
    layouts = {**left_out_layouts.summarize(runs), "calibration_method": "temperature"}
    print(f"{left_out_layouts.GATE}: {layouts['auto_accepted_wrong']}", flush=True)

    print(f"{args.model}: fine-tuning on the training split; synthetic test split", flush=True)
    result = train_and_evaluate(dataset, fitter=timed_fit)
    clf, ev = result["classifier"], result["evaluation"]
    threshold = ev["thresholds"]["classification"]["threshold"]
    threads = torch.get_num_threads()
    torch.set_num_threads(1)
    sample = dataset.test[0]
    ev["latency"]["classifier"] = M.latency(lambda: clf.predict(sample.text), repeats=100)
    torch.set_num_threads(threads)
    ev["latency"]["setup"] = (f"single document, {platform.machine()} {platform.system()}, "
                              f"Python {platform.python_version()}, torch {torch.__version__}, "
                              "classifier on 1 thread")

    print(f"{args.model}: external test splits (unseen sources)", flush=True)
    unseen = evaluate_unseen_sources(clf, threshold, TEST_SOURCES, args.data_dir)
    values = dict(result["gate_values"])
    values[left_out_layouts.GATE] = layouts["auto_accepted_wrong"]
    for source, r in unseen.items():
        values[f"{source}_test_auto_accepted_wrong"] = r.get("auto_accepted_wrong")
    gates = check_gates(values, (), tuple(unseen), layouts=True)
    outcome = criterion(gates, layouts["auto_accepted_wrong"], unseen,
                        ev["routing"]["test_review_rate"], base)

    weights = model_dir / "model.safetensors"
    meta = {
        "name": NAME,
        "version": args.model,
        "algorithm": (f"fine-tuned {pin.name}@{pin.revision[:12]} (first {settings.max_tokens} "
                      "tokens) + temperature-scaling"),
        "base_model": {"name": pin.name, "revision": pin.revision,
                       "weights_sha256": pin.weights_sha256, "license": pin.license,
                       "weights_bytes": weights.stat().st_size},
        "fine_tuning": settings.__dict__,
        "temperature": round(clf.temperature, 6),
        "extractor_version": EXTRACTOR_VERSION,
        "dataset_version": dataset.version,
        "dataset_manifest": dataset.manifest,
        "training_sources": ["synthetic"],
        "labels": clf.labels,
        "created_at": datetime.now(UTC).isoformat(),
        "environment": {**ml_environment.current(), "torch": torch.__version__,
                        "transformers": transformers.__version__, "torch_threads": threads},
        "fine_tuning_seconds": {"left_out_layout_runs": [round(d, 1) for d in durations[:-1]],
                                "full_training_split": round(durations[-1], 1)},
        "thresholds": {"classification": threshold},
        "metrics": {**values, "test_accuracy": ev["classification"]["accuracy"],
                    "test_review_rate": ev["routing"]["test_review_rate"],
                    "test_ece_uncalibrated": ev["calibration"]["uncalibrated"]["ece"],
                    "classifier_p50_ms": ev["latency"]["classifier"]["p50_ms"]},
        "quality_gates": gates,
        "unseen_source_tests": unseen,
        "left_out_layouts": layouts,
        "baseline": base,
        "criterion": outcome,
    }
    package = args.out / "transformer" / args.model
    clf.save(package / "model")
    report = render_report(meta, ev, gates)
    (package / "evaluation_report.md").write_text(report)
    (package / "metadata.json").write_text(json.dumps(meta, indent=2, default=str))
    (package / "evaluation.json").write_text(json.dumps(ev, indent=2, default=str))
    if args.report_dir:
        args.report_dir.mkdir(parents=True, exist_ok=True)
        (args.report_dir / f"transformer-{args.model}.md").write_text(report)
        (args.report_dir / f"transformer-{args.model}.json").write_text(
            json.dumps({"metadata": meta, "evaluation": ev}, indent=2, default=str))
    print(json.dumps({"metrics": meta["metrics"], "criterion": outcome}, indent=2, default=str))
    print(f"better than {BASELINE_VERSION}: {outcome['better_than_baseline']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
