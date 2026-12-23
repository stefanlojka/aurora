"""Re-check a model version's recorded gate results against the current quality gates.

A package records the gates it was checked against when it was trained. Gates are added
and tightened later (the unseen-source, left-out-layout and left-out-family gates came after
1.2.1 was published), so a package's own verdict can't be trusted on its own: before a
version reaches production, its recorded measurements are checked against the gates file as
it is now. A gate that applies to the model but has no recorded measurement fails.

This reads the gates file as data and imports nothing from `ml` (ADR 0001).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SYNTHETIC = "synthetic"
RECEIPTS_MARK = "-receipts-"  # in the dataset version of a model with the receipt check
# The gates file's lists of sources, each with the gates that a model trained on one of them needs.
BY_SOURCE = (
    ("sender_sources", "sender_gates"),
    ("swedish_probe_sources", "swedish_probe_gates"),
    ("swedish_probe_2_sources", "swedish_probe_2_gates"),
    ("swedish_layout_sources", "swedish_layout_gates"),
)


def load_spec(path: Path) -> tuple[dict, str]:
    """The gates file and its SHA-256. A missing or unreadable file raises: no check, no promotion."""
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def training_sources(dataset_version: str) -> list[str]:
    """Third-party sources a model was trained on, from its dataset version.

    `ml/datasets/combined.py` writes `<synthetic version>+<source>+<source>-<hash>`; a synthetic
    dataset version has no "+".
    """
    if "+" not in dataset_version:
        return []
    rest = dataset_version.split("+", 1)[1].rsplit("-", 1)[0]
    return [s for s in rest.split("+") if s]


def required_gates(spec: dict, sources: list[str], recorded: set[str],
                   receipts: bool = False) -> list[dict]:
    """The gates that apply to a model trained on `sources` (third-party only), with the receipt
    check or without, as training applies them (`ml/training/train_classifier.py`), plus any
    other gate of the file that the package recorded (e.g. the left-out-layout gate of a
    synthetic-only model)."""
    gates = list(spec["gates"]) + (list(spec["receipt_gates"]) if receipts else [])
    optional = [g for key in ("layout_gates", "family_gates", "receipt_gates",
                              *(k for _, k in BY_SOURCE))
                for g in spec.get(key, [])]
    if sources:
        gates += [{**g, "name": f"{s}_{g['name']}"}
                  for s in sources if s not in spec.get("sources_without_test", [])
                  for g in spec["source_gates"]]
        gates += [{**g, "name": f"{s}_{g['name']}"}
                  for s in spec["external_test_sources"] if s not in sources
                  for g in spec["unseen_source_gates"]]
        gates += list(spec["layout_gates"])
        if set(sources) & set(spec["form_sources"]):
            gates += list(spec["family_gates"])
        for named, key in BY_SOURCE:
            if set(sources) & set(spec.get(named, [])):
                gates += list(spec[key])
    names = {g["name"] for g in gates}
    gates += [g for g in optional if g["name"] in recorded and g["name"] not in names]
    return gates


def _passes(actual, op: str, value: float) -> bool:
    if not isinstance(actual, int | float) or isinstance(actual, bool):
        return False
    if op == ">=":
        return actual >= value
    if op == "<=":
        return actual <= value
    return False  # an operator this code doesn't know can't be passed


def recheck(recorded: dict, dataset_version: str, spec: dict, spec_sha256: str) -> dict:
    """The current verdict for a version whose package recorded `recorded` (its
    `quality_gates`). Same shape as the recorded one, plus what it was checked against."""
    results_in = {r["name"]: r.get("actual") for r in recorded.get("results", []) if "name" in r}
    sources = [s for s in training_sources(dataset_version) if s != SYNTHETIC]
    results, failed = [], []
    for gate in required_gates(spec, sources, set(results_in),
                               RECEIPTS_MARK in dataset_version):
        name = gate["name"]
        measured = name in results_in
        ok = measured and _passes(results_in[name], gate["op"], gate["value"])
        results.append({"name": name, "op": gate["op"], "value": gate["value"],
                        "actual": results_in.get(name), "passed": ok,
                        **({} if measured else {"reason": "not measured"})})
        if not ok:
            failed.append(name)
    if not recorded.get("passed"):
        # The package's own verdict still counts: a gate it failed may since have been
        # removed from the file, which is not a reason to promote it.
        failed.append("package_verdict")
    return {
        "passed": not failed,
        "failed": failed,
        "results": results,
        "recorded_passed": bool(recorded.get("passed")),
        "training_sources": sources,
        "gates_file_sha256": spec_sha256,
    }
