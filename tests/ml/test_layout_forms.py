"""More filled forms, as training data for a layout-aware extractor only. Synthetic values only:
CI has no downloaded forms."""

from __future__ import annotations

import gzip
import json
import random
import re
import zipfile
from dataclasses import replace
from datetime import date

import pytest

from ml.datasets import combined, forms, layout_forms, trial_forms, vrdu
from ml.datasets.synthetic import Values
from scripts import build_forms
from tests.ml.test_forms import BLANK, FORM, SET

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
SETS = layout_forms.LAYOUT_SETS.values()
DATE_STYLES = (forms.us, layout_forms.ymd, layout_forms.yymmdd)


@pytest.mark.parametrize("form_set", SETS, ids=lambda s: s.name)
def test_every_field_is_given_or_excluded_with_a_reason(form_set):
    for form in form_set.forms:
        for seed in range(20):
            widgets, gold, printed, excluded = form.fill(Values(random.Random(seed)))
            assert set(gold) | set(excluded) == set(form_set.fields), form.key
            assert not set(gold) & set(excluded) and all(excluded.values())
            assert set(printed) <= set(gold)
            for name, value in printed.items():
                assert value in widgets.values(), (form.key, name)
                if name.endswith("_date"):
                    day = date.fromisoformat(gold[name])
                    assert value in {style(day) for style in DATE_STYLES}
            assert all(widgets.values()), form.key
            assert not any(SSN.search(v) for v in widgets.values())


def test_the_layout_sets_are_training_data_only_and_apart_from_the_scored_sets():
    scored = forms.FORM_SETS.values()
    assert not set(layout_forms.LAYOUT_SETS) & set(forms.FORM_SETS)
    assert not set(layout_forms.LAYOUT_SETS) & set(combined.EXTERNAL_SOURCES)
    new = [f for s in SETS for f in s.forms]
    assert len(new) == 11 and {f.split for f in new} == {"train"}
    assert len({f.family for f in new}) == 6
    old = [f for s in scored for f in s.forms]
    assert not {f.family for f in new} & {f.family for f in old}
    assert not {f.agency for f in new} & {f.agency for f in old}
    assert not {f.key for f in new} & {f.key for f in old}
    assert len({f.sha256 for f in new + old}) == len(new + old)
    for name, form_set in layout_forms.LAYOUT_SETS.items():
        assert form_set.fields == forms.FORM_SETS[name.removesuffix("-layout")].fields


def test_the_build_script_builds_the_layout_sets_only_when_named(tmp_path, monkeypatch, capsys):
    assert build_forms.main(["--data-dir", str(tmp_path)]) == 2
    missing = capsys.readouterr().err
    assert "ss-5.pdf" in missing and "dod-dd0689.pdf" not in missing
    form = replace(FORM, split="train")
    layout = forms.FormSet("test-layout", "medical_certificate", "Test", "https://example.org",
                           SET.fields, (form,))
    monkeypatch.setitem(trial_forms.ALL_SETS, "test-layout", layout)
    monkeypatch.setitem(forms.INSTANCES, "train", 2)
    (tmp_path / "forms").mkdir()
    (tmp_path / "forms" / FORM.file).write_bytes(BLANK)
    assert build_forms.main(["test-layout", "--data-dir", str(tmp_path)]) == 0
    built = sorted(p.name for p in (tmp_path / "forms" / "filled" / "test-layout").iterdir())
    assert built == ["train"]


# --- VRDU's registration forms ----------------------------------------------------------


def _row(name: str) -> dict:
    text = "Registration No. 123 Registrant Acme Lobby Group"
    tokens = []
    for i, word in enumerate(text.split()):
        start = text.index(word, tokens[-1]["segments"][0][1] if tokens else 0)
        tokens.append({"text": word, "segments": [[start, start + len(word)]],
                       "bbox": [0, 0.1 * i, 0.2, 0.1 * i + 0.05, 0.25]})
    tokens.append({"text": " ", "segments": [], "bbox": [0, 0, 0, 0, 0]})
    span = text.index("Acme"), len(text)
    return {"filename": name, "ocr": {"text": text, "pages": [{"tokens": tokens}]},
            "annotations": [["registrant_name", [["Acme Lobby Group", [0, 0, 0, 1, 1], [span]]]],
                            ["registration_num", [["123", [0, 0, 0, 1, 1], [[17, 20]]]]],
                            ["not_a_field", [["Registrant", [0, 0, 0, 1, 1], [[21, 31]]]]]]}


def _registration_archive(tmp_path, per_layout=120):
    path = tmp_path / "vrdu.zip"
    names = {layout: [f"{layout}-{i}.pdf" for i in range(per_layout)]
             for layout in vrdu.REGISTRATION_LAYOUTS}
    with zipfile.ZipFile(path, "w") as z:
        rows = [json.dumps(_row(n)) for ns in names.values() for n in ns]
        z.writestr(vrdu.REGISTRATION_DATASET, gzip.compress("\n".join(rows).encode()))
        for layout, ns in names.items():
            split = {"train": ns[:50], "valid": ns[50:70], "test": ns[70:],
                     "train_entity_number_dict": {"registrant_name": 50}}
            z.writestr(f"{vrdu.REGISTRATION}few_shot-splits/FARA-lv1-single_{layout}-train_200-"
                       f"test_300-valid_100-SD_0.json", json.dumps(split))
    return path


def test_the_registration_sample_is_fixed_and_drawn_from_each_layout(tmp_path):
    with zipfile.ZipFile(_registration_archive(tmp_path)) as z:
        layouts = vrdu.registration_layouts(z)
        sample = vrdu.registration_sample(z)
        assert sample == vrdu.registration_sample(z) and len(set(sample)) == 300
    for layout, names in layouts.items():
        assert len(names) == 120 and sum(n in names for n in sample) == 100, layout


def test_registration_words_are_tagged_with_the_field_whose_label_holds_them(tmp_path):
    docs = vrdu.registration_documents(_registration_archive(tmp_path))
    assert len(docs) == 300 and len({d for d, _ in docs}) == 300
    page = docs[0][1][0]
    assert " ".join(page["words"]) == "Registration No. 123 Registrant Acme Lobby Group"
    assert page["tags"] == [None, None, "registration_num", None, "registrant_name",
                            "registrant_name", "registrant_name"]
    assert page["boxes"][1] == (100, 200, 150, 250)
    assert all(0 <= c <= 1000 for b in page["boxes"] for c in b)
