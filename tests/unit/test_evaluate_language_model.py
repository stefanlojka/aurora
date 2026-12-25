"""How the trial of a language model counts and decides (docs/ai-ml.md)."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from ml.extraction import suggestions as sg
from scripts import evaluate_language_model as ev


def doc(**fields):
    return SimpleNamespace(doc_id="d", label="application", group="F", fields=fields, pages=["Eva Holm"],
                           page_confidences=None, page_words=None)


def answer(seconds=1.0, error=None, rejected=None, **suggested):
    return {"suggested": suggested, "rejected": rejected or {}, "error": error, "seconds": seconds}


def test_the_count():
    docs = [doc(applicant_name="Eva Holm", application_date="2025-01-02")] * 3
    c = ev.count(docs, [
        answer(applicant_name="eva holm", application_date="2025-01-03"),
        answer(applicant_name="Eva Holm", application_number="A1", service_requested="Loan"),
        answer(error="the answer isn't JSON", rejected={"applicant_name": "not on the page"}),
    ])
    assert (c["scored_values"], c["right"], c["wrong"], c["wrong_not_on_form"], c["missing"]) == (6, 2, 2, 1, 3)
    assert c["wrong_share"] == 0.5
    assert c["rejected"] == {"not on the page": 1} and c["errors"] == {"the answer isn't JSON": 1}


def values(right, share, seconds=1.0, scored=600):
    return {"right": right, "wrong_share": share, "scored_values": scored, "seconds_median": seconds}


def test_the_marks_are_the_registered_ones():
    assert all(ev.marks(values(300, 0.1), 192, 240).values())
    assert not any(ev.marks(values(299, 0.1001), 191, 240).values())
    assert not ev.marks(values(0, None), 240, 240)["wrong_at_most_10%"]


def test_the_choice_in_development():
    assert ev.choose({"a": values(299, 0.0), "b": values(500, 0.11)}) is None
    assert ev.choose({"a": values(310, 0.05), "b": values(320, 0.1), "c": values(320, 0.02, 0.5),
                      "d": values(500, 0.11)}) == "c"


def test_the_check_needs_the_gate_and_runs_once(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "CHECK", tmp_path / "check.json")
    monkeypatch.setattr(ev, "DEVELOPMENT", tmp_path / "development.json")
    with pytest.raises(SystemExit, match="gate"):
        ev.check()
    ev.DEVELOPMENT.write_text(json.dumps({"chosen": "plain", "second_attempt": {"passes_gate": False}}))
    with pytest.raises(SystemExit, match="gate"):
        ev.check()
    ev.CHECK.write_text("{}")
    with pytest.raises(SystemExit, match="once"):
        ev.check()


def test_a_file_that_is_not_the_pinned_one_is_refused(tmp_path):
    path = tmp_path / "model.gguf"
    with pytest.raises(SystemExit, match="missing"):
        ev.verified(path, "0" * 64)
    path.write_bytes(b"other")
    with pytest.raises(SystemExit, match="pinned"):
        ev.verified(path, "0" * 64)


def suggest(ask, setting):
    return ev.judge(ev.answer_to(ask, ["Eva Holm"], "application", setting), ["Eva Holm"], "application", setting)


def test_one_document():
    setting = ev.Setting(described=True)
    good = json.dumps({"application_number": None, "applicant_name": "Eva Holm", "application_date": "2025-01-02",
                       "service_requested": None})
    out = suggest(lambda body: good, setting)
    assert out["suggested"] == {"applicant_name": "Eva Holm"}
    assert out["rejected"] == {"application_date": "not on the page"}

    def down(body):
        raise sg.SuggestionError("the model can't be reached (TimeoutError)")

    assert suggest(lambda body: "poem", setting)["error"] == "the answer isn't JSON"
    assert suggest(down, setting)["error"].startswith("the model can't")


@pytest.mark.parametrize(("content", "expected"), [
    ('{"document_type": "invoice"}', "invoice"), ('{"document_type": "poem"}', None),
    ('{"document_type": null}', None), ("invoice", None),
])
def test_only_a_known_type_counts(content, expected):
    assert ev.suggest_type(lambda body: content, ["text"]) == expected


def test_every_asked_field_is_described():
    for label in ("medical_certificate", "application"):
        text = ev.instructions(label, ev.SETTINGS["described"])
        assert all(f"{name}: " in text for name in ev.template(label, ev.SETTINGS["described"]))
        assert ev.instructions(label, ev.SETTINGS["plain"]) == ev.GENERAL


def test_a_try_does_not_pass_the_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "DEVELOPMENT", tmp_path / "development.json")
    monkeypatch.setattr(ev, "form_documents", lambda split, copies: [doc(applicant_name="Eva Holm")])
    monkeypatch.setattr(ev, "running_model", lambda: nullcontext("http://127.0.0.1:1"))
    monkeypatch.setattr(ev, "answers_for", lambda *a: [answer(applicant_name="Eva Holm")])
    ev.develop("plain", copies=1)
    assert json.loads(ev.DEVELOPMENT.read_text())["chosen"] is None
    ev.develop("plain")
    assert json.loads(ev.DEVELOPMENT.read_text())["chosen"] == "plain"


def test_clearer_names_are_turned_back_into_the_fields():
    setting = ev.SETTINGS["named"]
    given = dict.fromkeys(ev.template("application", setting)) | {"full_name_of_applicant": "Eva Holm"}
    assert "applicant_name" not in given
    out = suggest(lambda body: json.dumps(given), setting)
    assert out["suggested"] == {"applicant_name": "Eva Holm"}


def test_answers_are_kept_and_not_asked_for_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "CACHE", tmp_path)
    asked = []

    def ask(body):
        asked.append(body)
        return json.dumps(dict.fromkeys(ev.template("application", ev.SETTINGS["plain"])) | {
            "applicant_name": "Eva Holm"})

    first = ev.answers_for([doc()], ask, ev.SETTINGS["plain"], "x")
    assert ev.answers_for([doc()], ask, ev.SETTINGS["plain"], "x") == first and len(asked) == 1
    ev.answers_for([doc()], ask, ev.SETTINGS["named"], "x")
    assert len(asked) == 2


def test_only_names_get_marks_from_their_own_page():
    given = answer(applicant_name="Eva Strom", service_requested="Strom") | {
        "pages": {"applicant_name": 2, "service_requested": 1}}
    (out,) = ev.with_second_readings([doc()], [given], {("d", 2): ["Ström"], ("d", 1): ["Ström"]})
    assert out["suggested"] == {"applicant_name": "Eva Ström", "service_requested": "Strom"}
    (out,) = ev.with_second_readings([doc()], [given], {("d", 2): None})  # it failed
    assert out["suggested"]["applicant_name"] == "Eva Strom"


def test_the_second_gate_is_judged_once_and_on_new_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "DEVELOPMENT", tmp_path / "development.json")
    ev.DEVELOPMENT.write_text(json.dumps({"second_attempt": {}}))
    with pytest.raises(SystemExit, match="once"):
        ev.gate()
    copies = [SimpleNamespace(group="F", doc_id=str(i)) for i in range(1, 13)]
    monkeypatch.setattr(ev.forms, "FORM_SETS", {"x": None})
    monkeypatch.setattr(ev.forms, "load", lambda *a: SimpleNamespace(train=copies, validation=[]))
    first = ev.form_documents("train", ev.COPIES)
    assert [d.doc_id for d in first] == ["1", "2", "3", "4", "5"]
    again = ev.form_documents("train", ev.SECOND_COPIES[1], ev.SECOND_COPIES[0])
    assert [d.doc_id for d in again] == ["6", "7", "8", "9", "10"]


def test_a_form_is_made_again_only_with_the_same_values(tmp_path, monkeypatch):
    form = SimpleNamespace(key="F", fill=lambda values: ([], {"applicant_name": "Eva Holm"}, None, None))
    gold = tmp_path / "gold.jsonl"
    monkeypatch.setattr(ev, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(ev, "blanks", lambda form_set, data: {"F": b"blank"})
    monkeypatch.setattr(ev.trial_forms, "ALL_SETS", {"set": SimpleNamespace(forms=[form])})
    monkeypatch.setattr(ev.forms, "gold_path", lambda data, name, split: gold)
    monkeypatch.setattr(ev.forms, "instance_seed", lambda *parts: 1)
    monkeypatch.setattr(ev.forms, "render", lambda blank, form, widgets: b"filled")
    made = tmp_path / "cache" / "filled" / "set" / "train" / "F-000.pdf"

    def stored(name):
        row = {"doc": "F-000.pdf", "fields": {"applicant_name": name}}
        gold.write_text("{}\n" + json.dumps(row) + "\n")

    stored("Per Berg")
    with pytest.raises(SystemExit, match="same values"):
        ev.rebuild([("set", "train", "F-000", 1)])
    assert not made.exists()
    stored("Eva Holm")
    ev.rebuild([("set", "train", "F-000", 1)])
    assert made.read_bytes() == b"filled"


# --- the new trial ------------------------------------------------------------------------------


def test_a_name_is_turned_round_by_its_page_and_keeps_its_marks():
    page = "Last Name: Oberg First Name: Lars"
    [out] = ev.with_given_name_first(
        [SimpleNamespace(pages=[page])], [answer(applicant_name="Oberg Lars")],
        [answer(applicant_name="Öberg Lars", application_date="2026-01-02")])
    assert out["suggested"] == {"applicant_name": "Lars Öberg", "application_date": "2026-01-02"}


def test_the_trials_marks_are_the_registered_ones():
    def values(right, wrong, bad_forms):
        # Two wrong of 20 are just allowed on a form, three aren't.
        per_form = {f"F{i}": {"right": 17, "wrong": 3} if i < bad_forms else {"right": 18, "wrong_not_on_form": 2}
                    for i in range(5)} | {"empty": {"missing": 20}}
        return {"right": right, "wrong_share": wrong, "per_form": per_form}

    assert list(ev.trial_marks(values(130, 0.10, 1)).values()) == [True, True, True]
    assert list(ev.trial_marks(values(129, 0.101, 2)).values()) == [False, False, False]


def test_the_trials_check_needs_its_gate_and_runs_once(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "TRIAL", tmp_path / "trial.json")
    monkeypatch.setattr(ev, "set_documents", lambda sets, split, copies: [(split, copies)])
    values = {"right": 200, "wrong_share": 0.5, "scored_values": 260, "per_form": {}}
    monkeypatch.setattr(ev, "_trial", lambda docs, split, name, types=False: {"values": dict(values), "asked": docs})
    with pytest.raises(SystemExit, match="hasn't been passed"):
        ev.trial_check()
    assert not ev.trial_gate()["passes_gate"]
    with pytest.raises(SystemExit, match="judged once"):
        ev.trial_gate()
    with pytest.raises(SystemExit, match="hasn't been passed"):
        ev.trial_check()

    ev.TRIAL.unlink()
    values["wrong_share"] = 0.05
    assert ev.trial_gate()["asked"] == [("train", 5)]
    result = ev.trial_check()
    assert result["asked"] == [("trial", 20)]
    assert not result["passed"]  # no form at all stayed within the limit
    with pytest.raises(SystemExit, match="counted once"):
        ev.trial_check()
