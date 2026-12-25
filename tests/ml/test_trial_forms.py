"""The six forms of the language model's new trial. Synthetic values only: CI has no downloaded forms."""

from __future__ import annotations

import random
import re
from datetime import date

import pytest

from ml.datasets import combined, forms, layout_forms, trial_forms
from ml.datasets.synthetic import Values

FORMS = [(s, f) for s in trial_forms.TRIAL_SETS.values() for f in s.forms]


@pytest.mark.parametrize(("form_set", "form"), FORMS, ids=lambda x: getattr(x, "key", ""))
def test_every_field_is_given_or_excluded_with_a_reason(form_set, form):
    for i in range(20):
        widgets, gold, printed, excluded = forms.fill_copy(form_set.name, "trial", form, i)
        assert set(gold) | set(excluded) == set(form_set.fields)
        assert not set(gold) & set(excluded) and all(excluded.values())
        for name, value in printed.items():
            assert value in widgets.values(), name
            if name.endswith("_date"):
                day = date.fromisoformat(gold[name])
                assert value in {forms.us(day), f"{day:%m-%d-%Y}"}
        assert all(widgets.values())
        assert not any(re.search(r"\b\d{3}-\d{2}-\d{4}\b", v) for v in widgets.values())  # no SSN


def test_the_trial_has_the_registered_size_and_stands_apart():
    copies = forms.INSTANCES["trial"]
    values = sum(len(forms.fill_copy(s.name, "trial", f, i)[1]) for s, f in FORMS for i in range(copies))
    assert (len(FORMS), copies, values) == (6, 20, 260)
    old = [f for s in layout_forms.ALL_SETS.values() for f in s.forms]
    assert {f.split for _, f in FORMS} == {"trial"} and not {f.split for f in old} & {"trial"}
    for what in ("key", "sha256", "file", "family", "agency"):
        assert not {getattr(f, what) for _, f in FORMS} & {getattr(f, what) for f in old}, what
    assert not set(trial_forms.TRIAL_SETS) & {*forms.FORM_SETS, *combined.EXTERNAL_SOURCES}


def test_half_of_the_removal_forms_print_the_name_without_a_comma():
    [(form_set, form)] = [x for x in FORMS if x[1].key == "EOIR-42B"]
    names = [forms.fill_copy(form_set.name, "trial", form, i)[0]["Full name"] for i in range(20)]
    assert sum("," in n for n in names) == 10


def test_a_copy_of_the_other_forms_doesnt_depend_on_its_number():
    form = forms.FORM_SETS["us-medical-forms"].forms[0]
    seed = forms.instance_seed("us-medical-forms", "train", form, 3)
    assert forms.fill_copy("us-medical-forms", "train", form, 3) == form.fill(Values(random.Random(seed)))
