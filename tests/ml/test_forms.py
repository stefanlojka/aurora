"""Slice 3: filled US federal forms. Synthetic fixtures only: CI has no downloaded forms."""

from __future__ import annotations

import hashlib
import io
import json
import random
import re
from dataclasses import replace
from datetime import date

import pypdfium2 as pdfium
import pytest
from reportlab.pdfgen import canvas

from ml.datasets import forms
from ml.datasets.synthetic import Values
from scripts import build_forms


def _blank() -> bytes:
    """A two-page fillable form: a name and a date field on page 2."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    c.drawString(72, 720, "Instructions page")
    c.showPage()
    c.drawString(72, 720, "Patient name:")
    c.acroForm.textfield(name="Patient", x=170, y=712, width=250, height=18)
    c.drawString(72, 680, "Date:")
    c.acroForm.textfield(name="Signed", x=170, y=672, width=120, height=18)
    c.showPage()
    c.save()
    return buf.getvalue()


BLANK = _blank()
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")


def _fill(v: Values):
    name, signed = v.person(), v.day()
    return ({"Patient": name, "Signed": forms.us(signed)},
            {"patient_name": name, "issue_date": signed.isoformat()},
            {"patient_name": name}, {"physician_name": forms.NOT_ON_FORM})


FORM = forms.Form("TEST-1", "test-1.pdf", hashlib.sha256(BLANK).hexdigest(), "Test form",
                  "Test agency", "2026", "https://example.org/forms", (2,), "test", "test",
                  _fill)
SET = forms.FormSet("test-forms", "medical_certificate", "Test forms", "https://example.org",
                    ("patient_name", "issue_date", "physician_name"), (FORM,))


def test_values_are_typed_into_their_fields_on_the_submitted_pages_only():
    scan = forms.render(BLANK, FORM, {"Patient": "Anna Berg", "Signed": "03/14/2026"})
    pdf = pdfium.PdfDocument(scan)
    assert len(pdf) == 1  # page 1 (instructions) is not submitted
    page = pdf[0]
    assert page.get_textpage().get_text_range().strip() == ""  # a scan: no text layer
    image = page.render(scale=1).to_pil().convert("L")
    # Ink inside the name field's box, where the blank form has none.
    box = (172, 792 - 730, 420, 792 - 712)
    assert image.crop(box).getextrema()[0] < 128
    blank = pdfium.PdfDocument(BLANK)[1].render(scale=1, may_draw_forms=False).to_pil()
    assert blank.convert("L").crop(box).getextrema()[0] > 200


def test_a_field_name_the_form_does_not_have_is_refused():
    with pytest.raises(ValueError, match="no field named"):
        forms.render(BLANK, FORM, {"Patient": "Anna Berg", "Physician": "Dr. X"})


def test_blank_forms_are_refused_unless_they_match_their_pins(tmp_path):
    folder = tmp_path / "forms"
    folder.mkdir()
    with pytest.raises(build_forms.FormMismatch, match="download TEST-1 from https://"):
        build_forms.blanks(SET, tmp_path)
    (folder / "test-1.pdf").write_bytes(BLANK + b"%revised")
    with pytest.raises(build_forms.FormMismatch, match="revised TEST-1"):
        build_forms.blanks(SET, tmp_path)
    (folder / "test-1.pdf").write_bytes(BLANK)
    assert build_forms.blanks(SET, tmp_path) == {"TEST-1": BLANK}


def _ocr_cache(tmp_path, split="test", tamper=False):
    folder = forms.filled_dir(tmp_path, SET.name, split)
    _, gold = forms._read_jsonl(forms.gold_path(tmp_path, SET.name, split))
    header = {"kind": "header", "engine": "tesseract 5", "language": "eng", "psm": 3,
              "reader": "test"}
    records = []
    for g in gold:
        sha = hashlib.sha256((folder / g["doc"]).read_bytes()).hexdigest()
        records.append({"doc": g["doc"], "sha256": "0" * 64 if tamper else sha,
                        "pages": [{"text": f"Patient name: {g['fields']['patient_name']}",
                                   "confidence": 91.0, "words": [[0, 7, 91.0]]}]})
    path = forms.ocr_path(tmp_path, SET.name, split)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in [header, *records]))


def test_built_forms_load_with_their_gold_values_and_form(tmp_path, monkeypatch):
    monkeypatch.setitem(forms.INSTANCES, "test", 3)
    forms.build(SET, "test", tmp_path, {"TEST-1": BLANK})
    first = forms.gold_path(tmp_path, SET.name, "test").read_bytes()
    forms.build(SET, "test", tmp_path, {"TEST-1": BLANK})
    assert forms.gold_path(tmp_path, SET.name, "test").read_bytes() == first  # reproducible
    _ocr_cache(tmp_path)
    split = forms.load(SET, tmp_path)
    assert [d.group for d in split.test] == ["TEST-1"] * 3
    doc = split.test[0]
    assert doc.label == "medical_certificate" and doc.page_confidences == [91.0]
    assert doc.text == f"Patient name: {doc.fields['patient_name']}"
    assert doc.excluded == {"physician_name": forms.NOT_ON_FORM}
    assert split.manifest["test"]["gold"] == {"patient_name": 3, "issue_date": 3,
                                              "physician_name": 0}


def test_a_validation_split_is_built_and_loaded_on_its_own(tmp_path, monkeypatch):
    monkeypatch.setitem(forms.INSTANCES, "validation", 2)
    val_set = replace(SET, forms=(replace(FORM, split="validation"),))
    forms.build(val_set, "validation", tmp_path, {"TEST-1": BLANK})
    _ocr_cache(tmp_path, split="validation")
    split = forms.load(val_set, tmp_path, ("validation",))
    assert len(split.validation) == 2 and split.train == [] and split.test == []
    assert split.manifest["validation"]["instances_per_form"] == 2


def test_a_cache_read_from_other_files_or_forms_is_refused(tmp_path, monkeypatch):
    monkeypatch.setitem(forms.INSTANCES, "test", 2)
    forms.build(SET, "test", tmp_path, {"TEST-1": BLANK})
    _ocr_cache(tmp_path, tamper=True)
    with pytest.raises(ValueError, match="different file"):
        forms.load(SET, tmp_path)
    _ocr_cache(tmp_path)
    revised = replace(SET, forms=(replace(FORM, sha256="1" * 64),))
    with pytest.raises(ValueError, match="other forms"):
        forms.load(revised, tmp_path)


@pytest.mark.parametrize("form_set", forms.FORM_SETS.values(), ids=lambda s: s.name)
def test_every_field_is_scored_or_excluded_with_a_reason(form_set):
    for form in form_set.forms:
        for seed in range(20):
            widgets, gold, printed, excluded = form.fill(Values(random.Random(seed)))
            assert set(gold) | set(excluded) == set(form_set.fields), form.key
            assert not set(gold) & set(excluded) and all(excluded.values())
            assert set(printed) <= set(gold)
            for name, value in printed.items():
                if name.endswith(("_date", "_from", "_to")):
                    assert value == forms.us(date.fromisoformat(gold[name]))
                assert value in widgets.values() or name == "physician_name"
            assert not any(SSN.search(v) for v in widgets.values())


@pytest.mark.parametrize("form_set", forms.FORM_SETS.values(), ids=lambda s: s.name)
def test_test_forms_and_their_families_are_held_out(form_set):
    train, test = form_set.split_forms("train"), form_set.split_forms("test")
    assert train and test
    assert not {f.family for f in train} & {f.family for f in test}
    assert len({f.sha256 for f in form_set.forms}) == len(form_set.forms)


def test_validation_families_come_from_agencies_in_no_other_split():
    # Pre-registered for 1.5.0 (docs/evaluation/README.md): validation is whole families, and
    # no agency of a validation form has a form in training or test, in either set.
    sets = forms.FORM_SETS.values()
    val = [f for s in sets for f in s.split_forms("validation")]
    others = [f for s in sets for f in (*s.split_forms("train"), *s.split_forms("test"))]
    assert {s.name: len(s.split_forms("validation")) for s in sets} == {
        "us-medical-forms": 3, "us-application-forms": 3}
    assert not {f.agency for f in val} & {f.agency for f in others}
    for form_set in sets:
        families = {split: {f.family for f in form_set.split_forms(split)}
                    for split in forms.SPLITS}
        assert not families["validation"] & (families["train"] | families["test"])
        assert len(families["validation"]) == 3  # one family per form


def test_instances_are_reproducible_and_differ_from_each_other():
    form = forms.FORM_SETS["us-medical-forms"].forms[0]
    seeds = [forms.instance_seed("us-medical-forms", "train", form, i) for i in range(2)]
    a, b = (form.fill(Values(random.Random(s))) for s in seeds)
    assert form.fill(Values(random.Random(seeds[0]))) == a
    assert a[1] != b[1]
