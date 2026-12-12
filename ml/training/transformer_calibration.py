"""Follow-up to the transformer comparison: a calibration that can't collapse (pre-registered in
docs/evaluation/README.md). Training data only; no test split is read.

    python -m ml.training.transformer_calibration --report-dir docs/evaluation

Repeats bge-small's 12 left-out-layout fine-tunings, saves each run's logits (so an interrupted
experiment resumes, and the variants can be recomputed without fine-tuning), and compares three
ways of turning them into routing decisions with 1.1.3's configuration. About two hours on a
laptop CPU.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from ml.classification import transformer as T
from ml.classification.baseline import fit_temperature
from ml.datasets.build import build
from ml.evaluation import metrics as M
from ml.training import left_out_layouts
from ml.training.fitting import CLASSIFICATION_TARGET_ACCURACY
from ml.training.train_transformer import EVIDENCE_DIR, EXPECTED_DATASET

MODEL = "bge-small-en-v1.5"
PRIMARY = "evidence"
VARIANTS = (PRIMARY, "evidence-strict", "raw")


def threshold(conf: np.ndarray, correct: np.ndarray, target: float) -> float:
    """The released rule, except that nothing is accepted when no threshold meets the target."""
    chosen = M.select_threshold(conf, correct, target)
    return float("inf") if chosen["fallback"] else chosen["threshold"]


def scored(logits: np.ndarray, y: np.ndarray, temperature: float) -> tuple[np.ndarray, np.ndarray]:
    """(confidence, correct) at a temperature."""
    return T.softmax(logits, temperature).max(axis=1), (logits.argmax(axis=1) == y).astype(float)


def decide(runs: list[dict], i: int, variant: str) -> tuple[float, float]:
    """(temperature, threshold) for run `i`, never using its own left-out documents."""
    logits, y = runs[i]["val_logits"], runs[i]["val_y"]
    if variant == "raw":
        return 1.0, threshold(*scored(logits, y, 1.0), CLASSIFICATION_TARGET_ACCURACY)
    others = [r for j, r in enumerate(runs) if j != i]
    logits = np.concatenate([logits, *(r["out_logits"] for r in others)])
    y = np.concatenate([y, *(r["out_y"] for r in others)])
    t = fit_temperature(logits, y)
    target = 1.0 if variant == "evidence-strict" else CLASSIFICATION_TARGET_ACCURACY
    return t, threshold(*scored(logits, y, t), target)


def totals(layouts: dict) -> dict:
    n_val = sum(r["validation_n"] for r in layouts.values())
    return {
        "auto_accepted_wrong": sum(r["auto_accepted_wrong"] for r in layouts.values()),
        "auto_accepted_correct": sum(r["auto_accepted_correct"] for r in layouts.values()),
        "correct": sum(r["correct"] for r in layouts.values()),
        "n": sum(r["n"] for r in layouts.values()),
        "validation_review_rate": round(
            sum(r["validation_reviewed"] for r in layouts.values()) / n_val, 4),
    }


def row(conf, correct, val_conf, t: float) -> dict:
    accepted = conf >= t
    return {"n": len(conf), "correct": int(correct.sum()),
            "threshold": round(float(t), 4) if np.isfinite(t) else None,
            "auto_accepted_correct": int((accepted & (correct == 1)).sum()),
            "auto_accepted_wrong": int((accepted & (correct == 0)).sum()),
            "validation_n": len(val_conf), "validation_reviewed": int((val_conf < t).sum())}


def evaluate(runs: list[dict], variant: str) -> dict:
    layouts = {}
    for i, r in enumerate(runs):
        temperature, t = decide(runs, i, variant)
        conf, correct = scored(r["out_logits"], r["out_y"], temperature)
        val_conf, _ = scored(r["val_logits"], r["val_y"], temperature)
        layouts[r["layout"]] = {"temperature": round(temperature, 4),
                                **row(conf, correct, val_conf, t)}
    return {**totals(layouts), "layouts": layouts}


def evaluate_baseline(runs: list[dict]) -> dict:
    """1.1.3's configuration (`left_out_layouts.run`), in the same terms."""
    layouts = {r["layout"]: row(r["conf"], r["correct"], r["val_conf"], left_out_layouts.threshold(
        r["val_conf"], r["val_correct"], "validation")["threshold"]) for r in runs}
    return {**totals(layouts), "layouts": layouts}


def best_with_hindsight(conf: np.ndarray, correct: np.ndarray) -> int:
    """The most correct documents any single threshold accepts without a wrong one."""
    wrong = conf[correct == 0]
    return int(((correct == 1) & (conf > (wrong.max() if len(wrong) else -np.inf))).sum())


def success(result: dict, base: dict) -> dict:
    checks = {"1_none_wrong": result["auto_accepted_wrong"] == 0,
              "2_less_review_than_baseline":
                  result["validation_review_rate"] < base["validation_review_rate"]}
    return {"checks": checks, "met": all(checks.values())}


def collect(dataset, model_dir: Path, cache: Path) -> list[dict]:
    """Each run's logits, fine-tuned or read back from an interrupted experiment."""
    cache.mkdir(parents=True, exist_ok=True)
    runs = []
    for label, layout, train, validation, left_out in left_out_layouts.splits(dataset):
        path = cache / f"{layout}.npz"
        if not path.exists():
            clf = T.fine_tune(model_dir, [d.text for d in train], [d.label for d in train])
            index = {c: i for i, c in enumerate(clf.labels)}
            partial = cache / f"{layout}.partial.npz"
            np.savez(partial, labels=np.array(clf.labels),
                     val_logits=clf.logits([d.text for d in validation]),
                     val_y=np.array([index[d.label] for d in validation]),
                     out_logits=clf.logits([d.text for d in left_out]),
                     out_y=np.array([index[d.label] for d in left_out]))
            partial.rename(path)
        with np.load(path, allow_pickle=False) as data:
            runs.append({"layout": layout, "label": label, **{k: data[k] for k in data.files}})
        print(f"{layout}: done", flush=True)
    return runs


def differences(runs: list[dict], published: dict) -> list[str]:
    """Layouts whose predicted types differ from the published comparison's."""
    out = []
    for r in runs:
        names, counts = np.unique(r["labels"][r["out_logits"].argmax(axis=1)], return_counts=True)
        if dict(zip(names.tolist(), counts.tolist(), strict=True)) != \
                published[r["layout"]]["predicted"]:
            out.append(r["layout"])
    return out


def render(result: dict) -> str:
    lines = [f"# Transformer calibration follow-up: {MODEL}", "",
             "Generated by `ml/training/transformer_calibration.py`. Training data only: each "
             "synthetic training layout is classified by a model fine-tuned without it. The method "
             "and the success criterion were [fixed in advance](README.md#follow-up-a-calibration-"
             "that-cant-collapse-bge-small-training-data-only).", "",
             "| | correct type | auto-accepted, correct | auto-accepted, wrong | validation sent to "
             "review | criterion |", "|---|---|---|---|---|---|"]
    for name, r in [("1.1.3's configuration", result["baseline"]), *result["variants"].items()]:
        met = result["criterion"].get(name)
        verdict = "–" if met is None else ("met" if met["met"] else "not met")
        shown = f"`{name}` (primary)" if name == PRIMARY else name if met is None else f"`{name}`"
        lines.append(f"| {shown} | {r['correct']} of {r['n']} | {r['auto_accepted_correct']} | "
                     f"{r['auto_accepted_wrong']} | {r['validation_review_rate']:.2%} | {verdict} |")
    h = result["best_with_hindsight"]
    lines += ["", "Most correct left-out documents any single threshold could accept without a wrong "
              f"one, chosen with hindsight: {h['transformer_raw']} for the transformer (raw "
              f"confidence), {h['baseline']} for 1.1.3's configuration.", "",
              "Layouts whose predicted types differ from the published comparison: "
              f"{', '.join(result['differs_from_published']) or 'none'}."]
    for name, r in result["variants"].items():
        lines += ["", f"## `{name}`", "", "| layout | n | correct | temperature | threshold | "
                  "auto-accepted, correct | auto-accepted, wrong |", "|---|---|---|---|---|---|---|"]
        lines += [f"| {k} | {x['n']} | {x['correct']} | {x['temperature']} | "
                  f"{'nothing accepted' if x['threshold'] is None else x['threshold']} | "
                  f"{x['auto_accepted_correct']} | {x['auto_accepted_wrong']} |"
                  for k, x in r["layouts"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-dir", type=Path, default=Path("data/models") / MODEL)
    parser.add_argument("--out", type=Path, default=Path("artifacts/experiments/calibration"))
    parser.add_argument("--report-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    T.verify(args.model_dir, MODEL)
    dataset = build(seed=42, template_set="v2")
    if dataset.version != EXPECTED_DATASET:
        parser.error(f"dataset {dataset.version} is not {EXPECTED_DATASET}: the experiment stops")
    published = json.loads((EVIDENCE_DIR / f"transformer-{MODEL}.json").read_text())
    runs = collect(dataset, args.model_dir, args.out / MODEL)
    base_runs = left_out_layouts.run(dataset)
    base = evaluate_baseline(base_runs)
    variants = {v: evaluate(runs, v) for v in VARIANTS}
    raw = [scored(r["out_logits"], r["out_y"], 1.0) for r in runs]
    result = {
        "model": MODEL, "dataset_version": dataset.version, "primary": PRIMARY,
        "baseline": base, "variants": variants,
        "criterion": {v: success(r, base) for v, r in variants.items()},
        "best_with_hindsight": {
            "transformer_raw": best_with_hindsight(*(np.concatenate(x) for x in zip(*raw, strict=True))),
            "baseline": best_with_hindsight(np.concatenate([r["conf"] for r in base_runs]),
                                            np.concatenate([r["correct"] for r in base_runs]))},
        "differs_from_published": differences(
            runs, published["metadata"]["left_out_layouts"]["layouts"]),
    }
    target = args.report_dir or args.out
    target.mkdir(parents=True, exist_ok=True)
    (target / f"transformer-calibration-{MODEL}.json").write_text(json.dumps(result, indent=2) + "\n")
    (target / f"transformer-calibration-{MODEL}.md").write_text(render(result))
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
