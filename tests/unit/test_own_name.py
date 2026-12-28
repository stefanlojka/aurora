"""A supplier with the name of the organisation AURORA works for gets a warning
(app/workflows/processing/own_name.py). Every name here is made up."""

import pytest

from app.core.config import Settings
from app.workflows.contracts import ClassificationOutput, FieldOutput
from app.workflows.processing.own_name import is_own_name
from app.workflows.processing.routing import route

OWN = ["Ekeby Town Council", "Nordvik Bygg AB", "EKC"]


@pytest.mark.parametrize("read", [
    "Ekeby Town Council", "EKEBY TOWN COUNCIL", "EkebyTown Council", "The Ekeby Town Council.",
    "Ekeby Town Councii",  # one letter misread,
    "Ekeby Town Counci",  # missing,
    "Ekeby Town Counncil",  # or too many
    "Ekehy Town Council", "Nordvik Bygg", "Nordvik Bygg Ltd", "ekc",
])
def test_the_own_name_is_recognised(read):
    assert is_own_name(read, OWN)


@pytest.mark.parametrize("read", [
    None, "", "Ltd", "Ekeby", "Town Council", "Ekeby County Council", "Ekeby Town Council Sports Club",
    "Association of Ekeby Town Councils", "Nordvik Media AB", "EKB", "Theatre Supplies Ltd",
    "Ekehy Tovn Council",  # two letters: that could be a neighbour
])
def test_another_name_is_not(read):
    assert not is_own_name(read, OWN)


def test_neighbours_with_similar_names_are_told_apart():
    assert not is_own_name("West Ekeby County Council", ["East Ekeby County Council"])


@pytest.mark.parametrize("own", [[], ["Ltd"], ["The"], ["..."]])
def test_a_setting_without_a_real_name_matches_nothing(own):
    assert not is_own_name("Ltd", own) and not is_own_name("Nordvik Bygg AB", own)


def routed(name, own_names=OWN, label="invoice", field="vendor_name", **settled):
    read = [FieldOutput(name=field, value=name, confidence=0.99, review_hints=["vendor_unlabelled"])]
    classification = ClassificationOutput(label=label, confidence=0.99, probabilities={label: 0.99},
                                          model_name="m", model_version="1", threshold=0.9)
    r = route(classification, read, [], classification_threshold=0.9, field_threshold=0.9,
              own_names=own_names, **settled)
    return [reason["code"] for reason in r.field_reasons.get(field, [])]


@pytest.mark.parametrize("settled", [
    {"vendor_in_letterhead": True}, {"vendor_is_shown": True}, {"supplier_approvals": 9}])
def test_nothing_else_settles_the_warning(settled):
    assert routed("Ekeby Town Council", **settled) == ["own_organisation"]
    assert routed("Ekeby Town Council", own_names=[], **settled) == []
    assert routed("Nordvik Media AB", **settled) == []


def test_it_comes_with_the_other_doubts_and_on_receipts_too():
    assert routed("Ekeby Town Council") == ["extraction_uncertain", "own_organisation"]
    assert "own_organisation" in routed("Ekeby Town Council", label="receipt")


def test_the_own_name_as_a_sender_is_no_reason_to_ask():
    assert "own_organisation" not in routed("Ekeby Town Council", label="correspondence", field="sender")


def test_names_are_separated_by_semicolons(monkeypatch):
    monkeypatch.delenv("AURORA_OWN_NAMES", raising=False)
    assert Settings(_env_file=None, profile="test").own_name_list == []
    monkeypatch.setenv("AURORA_OWN_NAMES", " Ekeby Town Council ; Ek, Holm & Co;; ")
    assert Settings(_env_file=None, profile="test").own_name_list == ["Ekeby Town Council", "Ek, Holm & Co"]
