"""The vendor experiment's mechanics, on invented invoices (docs/evaluation/README.md)."""

from ml.training.train_vendor import Invoice, folds, limits
from ml.training.vendor_candidates import candidates


def _found(text, boxes=None):
    return {c.raw: c for c in candidates([text], [boxes] if boxes else None)}


def test_a_candidate_is_a_run_of_capitalised_words_or_its_beginning_or_end():
    text = "Nordvik Media Group Invoice\nBilling Address:\npaid by card\n"
    found = _found(text)
    assert {"Nordvik", "Nordvik Media Group", "Nordvik Media Group Invoice"} <= set(found)
    assert "Billing" not in found and not any("paid" in raw for raw in found)
    assert all(text[c.start:c.end] == raw for raw, c in found.items())


def test_the_features_never_hold_the_name():
    a, b = _found("Supplier: Nordvik Ltd\n"), _found("Supplier: Fjordby Ltd\n")
    assert a["Nordvik Ltd"].features == b["Fjordby Ltd"].features
    assert a["Nordvik Ltd"].features["left:vendor"] == 1.0


def test_a_label_is_found_by_its_place_on_the_page():
    text = "Customer\nSupplier\nFjordby\nNordvik\n"
    places = {"Customer": (0.1, 0.1), "Supplier": (0.1, 0.5), "Fjordby": (0.25, 0.1), "Nordvik": (0.25, 0.5)}
    boxes = [(text.index(w), text.index(w) + len(w), (x, y, x + 0.1, y + 0.01)) for w, (x, y) in places.items()]
    found = _found(text, boxes)
    assert found["Nordvik"].features.get("left:vendor") and not found["Nordvik"].features.get("left:customer")
    assert found["Fjordby"].features.get("left:customer")


def _invoice(source, group):
    return Invoice(source, f"{source}:{group}", {"x"}, True, None, [])


def test_a_layout_is_never_split_over_two_folds():
    docs = [_invoice("fatura", i % 25) for i in range(100)] + [_invoice("vrdu", i) for i in range(12)]
    split = folds(docs, 10, 0)
    assert set().union(*split) == {d.group for d in docs}
    assert sum(map(len, split)) == 37


def test_the_no_flag_limit_allows_one_percent_wrong_in_each_source():
    scored = [(_invoice("fatura", 0), (1 - i / 100, i not in (50, 60), 0)) for i in range(100)]
    assert round(limits(scored)[0], 2) == 0.41
    # One wrong among ten documents of another source is already too many.
    scored += [(_invoice("vrdu", i), (0.905, i > 0, 0)) for i in range(10)]
    assert limits(scored)[0] > 0.9


def test_invoices_with_the_same_score_are_let_through_together():
    scored = [(_invoice("fatura", 0), (0.9, True, 0))] * 50 + [(_invoice("fatura", 0), (0.5, True, 0))] * 48
    assert limits([*scored, (_invoice("fatura", 0), (0.5, True, 0))])[0] == 0.5
    # Two wrong of 100 at 0.5: too many, however many right ones share the score.
    assert limits([*scored, *[(_invoice("fatura", 0), (0.5, False, 0))] * 2])[0] == 0.9
