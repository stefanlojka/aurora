"""The registry re-checks a version's recorded gate results against the current gates file."""

from pathlib import Path

import pytest

from app.mlops import gates

SPEC, DIGEST = gates.load_spec(Path("ml/training/quality_gates.json"))
SYNTHETIC = "synthetic-1.1.0-s42-ac3c4a39eb"
CUAD_FATURA = f"{SYNTHETIC}+cuad+fatura-5c7d255252"
FORMS = f"{SYNTHETIC}+cuad+fatura+us-medical-forms+us-application-forms-cc40004956"
LETTERS = f"{SYNTHETIC}+letters-0123456789"


def recorded(names, passed=True, **actuals) -> dict:
    """Recorded results that meet every gate, as training writes them, with `actuals` changed."""
    every = [*SPEC["gates"], *SPEC["layout_gates"], *SPEC["family_gates"],
             *SPEC["sender_gates"], *SPEC["swedish_probe_gates"],
             *SPEC["swedish_probe_2_gates"], *SPEC["swedish_layout_gates"],
             *SPEC["receipt_gates"]] + [
        {**g, "name": f"{s}_{g['name']}"} for s in SPEC["external_test_sources"]
        for g in (*SPEC["source_gates"], *SPEC["unseen_source_gates"])]
    spec = {g["name"]: g for g in every}
    results = []
    for name in names:
        g = spec[name]
        results.append({"name": name, "op": g["op"], "value": g["value"],
                        "actual": actuals.get(name.replace("-", "_"), g["value"]), "passed": True})
    return {"passed": passed, "failed": [], "results": results}


BASE = [g["name"] for g in SPEC["gates"]]


@pytest.mark.parametrize("version,sources", [
    (SYNTHETIC, []),
    (CUAD_FATURA, ["cuad", "fatura"]),
    (FORMS, ["cuad", "fatura", "us-medical-forms", "us-application-forms"]),
])
def test_training_sources_come_from_the_dataset_version(version, sources):
    assert gates.training_sources(version) == sources


def test_a_synthetic_only_model_needs_the_synthetic_gates():
    status = gates.recheck(recorded(BASE), SYNTHETIC, SPEC, DIGEST)
    assert status["passed"] and status["gates_file_sha256"] == DIGEST
    assert {r["name"] for r in status["results"]} == set(BASE)


def test_a_recorded_value_is_checked_against_the_current_threshold():
    # Recorded as passing (e.g. under an older, looser gate), but below today's value.
    status = gates.recheck(recorded(BASE, test_min_class_recall=0.79), SYNTHETIC, SPEC, DIGEST)
    assert status["failed"] == ["test_min_class_recall"]


def test_a_missing_result_fails():
    status = gates.recheck(recorded(BASE[:-1]), SYNTHETIC, SPEC, DIGEST)
    assert status["failed"] == [BASE[-1]]
    assert next(r for r in status["results"] if r["name"] == BASE[-1])["reason"] == "not measured"


def test_the_packages_own_failure_still_counts():
    status = gates.recheck(recorded(BASE, passed=False), SYNTHETIC, SPEC, DIGEST)
    assert status["failed"] == ["package_verdict"]


def test_a_package_gated_before_the_newer_gates_fails_them():
    # 1.2.1's published package: the synthetic and source gates, nothing newer.
    names = BASE + [f"{s}_{g}" for s in ("cuad", "fatura")
                    for g in ("test_accuracy", "test_auto_accepted_wrong")]
    status = gates.recheck(recorded(names), CUAD_FATURA, SPEC, DIGEST)
    assert not status["passed"]
    assert set(status["failed"]) == {
        "us-medical-forms_test_auto_accepted_wrong", "us-application-forms_test_auto_accepted_wrong",
        "letters_test_auto_accepted_wrong", "left_out_layouts_auto_accepted_wrong"}


def test_a_model_trained_on_the_forms_also_needs_the_family_gate():
    names = BASE + [f"{s}_{g}" for s in ("cuad", "fatura", "us-medical-forms", "us-application-forms")
                    for g in ("test_accuracy", "test_auto_accepted_wrong")]
    names += ["letters_test_auto_accepted_wrong", "left_out_layouts_auto_accepted_wrong",
              "left_out_families_auto_accepted_wrong"]
    assert gates.recheck(recorded(names), FORMS, SPEC, DIGEST)["passed"]
    status = gates.recheck(recorded(names[:-1]), FORMS, SPEC, DIGEST)
    assert status["failed"] == ["left_out_families_auto_accepted_wrong"]


def test_an_optional_gate_a_synthetic_model_recorded_is_checked_too():
    status = gates.recheck(recorded([*BASE, "left_out_layouts_auto_accepted_wrong"],
                                    left_out_layouts_auto_accepted_wrong=3), SYNTHETIC, SPEC, DIGEST)
    assert status["failed"] == ["left_out_layouts_auto_accepted_wrong"]


@pytest.mark.parametrize("actual", [None, "1.0", True])
def test_a_value_that_is_not_a_number_fails(actual):
    rec = recorded(BASE)
    rec["results"][0]["actual"] = actual
    assert gates.recheck(rec, SYNTHETIC, SPEC, DIGEST)["failed"] == [BASE[0]]


def test_a_model_trained_on_the_letters_also_needs_the_sender_gate_and_the_swedish_probe():
    names = [*BASE, "letters_test_accuracy", "letters_test_auto_accepted_wrong",
             "left_out_layouts_auto_accepted_wrong"]
    names += [f"{s}_test_auto_accepted_wrong" for s in SPEC["external_test_sources"]
              if s != "letters"]
    senders = "left_out_senders_auto_accepted_wrong"
    names.append("swedish_probe_2_auto_accepted_wrong")
    assert gates.recheck(recorded([*names, "swedish_probe_auto_accepted_wrong"]), LETTERS, SPEC,
                         DIGEST)["failed"] == [senders]
    names.append(senders)
    probe = "swedish_probe_auto_accepted_wrong"
    assert gates.recheck(recorded([*names, probe]), LETTERS, SPEC, DIGEST)["passed"]
    assert gates.recheck(recorded(names), LETTERS, SPEC, DIGEST)["failed"] == [probe]
    status = gates.recheck(recorded([*names, probe], swedish_probe_auto_accepted_wrong=1),
                           LETTERS, SPEC, DIGEST)
    assert status["failed"] == [probe]


def test_generated_swedish_documents_need_their_own_gates_and_no_source_gates():
    version = f"{SYNTHETIC}+letters+swedish-synthetic-0123456789"
    assert gates.training_sources(version) == ["letters", "swedish-synthetic"]
    names = {g["name"] for g in gates.required_gates(SPEC, gates.training_sources(version), set())}
    assert {"left_out_swedish_layouts_auto_accepted_wrong", "swedish_probe_2_auto_accepted_wrong",
            "swedish_probe_auto_accepted_wrong", "left_out_senders_auto_accepted_wrong",
            "letters_test_accuracy"} <= names
    assert not any(n.startswith("swedish-synthetic_") for n in names)
    # A source the file doesn't know still needs source gates, and fails them unmeasured.
    unknown = {g["name"] for g in gates.required_gates(SPEC, ["elsewhere"], set())}
    assert "elsewhere_test_accuracy" in unknown


def test_a_model_not_trained_on_the_letters_doesnt_need_the_letters_gates():
    status = gates.recheck(recorded(BASE), SYNTHETIC, SPEC, DIGEST)
    assert not {"swedish_probe_auto_accepted_wrong", "left_out_senders_auto_accepted_wrong"} & {
        r["name"] for r in status["results"]}


def test_a_model_with_the_receipt_check_needs_its_gates():
    version = f"{SYNTHETIC}-receipts-0123456789"
    assert gates.training_sources(version) == []
    names = [g["name"] for g in SPEC["receipt_gates"]]
    assert gates.recheck(recorded([*BASE, *names]), version, SPEC, DIGEST)["passed"]
    assert gates.recheck(recorded(BASE), version, SPEC, DIGEST)["failed"] == names
    status = gates.recheck(recorded([*BASE, *names], receipt_check_test_false_alarms=1), version,
                           SPEC, DIGEST)
    assert status["failed"] == ["receipt_check_test_false_alarms"]
    assert gates.recheck(recorded(BASE), SYNTHETIC, SPEC, DIGEST)["passed"]


def test_the_registry_knows_the_receipt_mark_that_training_writes():
    from ml.training.receipt_check import VERSION_MARK

    assert gates.RECEIPTS_MARK == VERSION_MARK
