"""The play-through of an office's regular suppliers, on made-up invoices."""

from types import SimpleNamespace

from scripts import evaluate_regular_suppliers as ev

SORT, NUMBER = "10-20-30", "12345678"
ACCOUNT = f"{SORT} {NUMBER}"


def fact(day, supplier="nordvik", office="north", number=NUMBER):
    return {"date": day, "supplier": supplier, "office": office, "typed": "Nordvik Bygg",
            "sort_code": "102030" if number else None, "account_number": number, "iban": None}


def played(monkeypatch, facts, results):
    """`results`: (name read, right?, account read) of each invoice; every name is asked about."""
    looked_up = []

    def judge(_model, doc, memory):
        name, right, account = results[doc.name]
        approvals, is_new = memory.look_up(name, "", account)
        looked_up.append((doc.name, approvals, is_new))
        asked = approvals < 2
        return {"name": "correct" if right else "wrong", "vendor": name, "account_read": ("", account),
                "asked": (True, asked), "review": (True, asked), "why": ["vendor_unlabelled"] * asked,
                "account_question": is_new and bool(account)}

    monkeypatch.setattr(ev, "judge", judge)
    records = ev.play(None, [SimpleNamespace(name=n) for n in results], facts)
    return records, looked_up


def test_names_match_whatever_the_spaces_and_capitals():
    memory = ev.Memory()
    memory.approve("Nordvik  Bygg AB ", "", ACCOUNT)
    assert memory.look_up("NORDVIK Bygg AB", "", ACCOUNT) == (1, False)
    assert memory.look_up("Nordvik Bygg AB", "", "10-20-30 87654321") == (0, True)
    assert memory.look_up("Nordvik Bygg") == (0, False)  # an unknown supplier's account isn't new


def test_no_account_on_either_is_no_change_but_vouches_for_nothing():
    memory = ev.Memory()
    memory.approve("Nordvik Bygg AB")
    assert memory.look_up("Nordvik Bygg AB") == (0, False)


def test_invoices_arrive_by_day_and_only_their_own_office_remembers(monkeypatch):
    facts = {"d": fact("2026-03-01"), "c": fact("2026-02-01"), "b": fact("2026-01-01"),
             "a": fact("2026-04-01", office="south")}
    records, looked_up = played(monkeypatch, facts, dict.fromkeys(facts, ("Nordvik Bygg", True, ACCOUNT)))
    assert looked_up == [("b", 0, False), ("c", 1, False), ("d", 2, False), ("a", 0, False)]
    assert [r["nth"] for r in records] == [1, 2, 3, 1]
    summary = ev.summarize(records)
    assert summary["questions_about_a_right_name"]["from_the_third_invoice"] == 1
    assert summary["questions_about_a_right_name"]["answered"] == 1
    assert summary["skips_review_because_of_memory"] == 1
    assert summary["accounts"] == {"printed": 4, "read_right": 4, "changed": 0, "changed_and_asked": 0,
                                   "asked_though_unchanged": 0}


def test_the_approved_name_is_remembered_not_a_wrong_one(monkeypatch):
    facts = {"a": fact("2026-01-01"), "b": fact("2026-02-01"), "c": fact("2026-03-01")}
    records, looked_up = played(monkeypatch, facts, dict.fromkeys(facts, ("Bygg", False, ACCOUNT)))
    assert [approvals for _, approvals, _ in looked_up] == [0, 0, 0]
    assert ev.summarize(records)["wrong_name_let_through_by_memory"] == 0


def test_a_changed_account_is_told_from_a_misread_one(monkeypatch):
    facts = {"a": fact("2026-01-01"), "b": fact("2026-02-01"), "c": fact("2026-03-01", number="87654321")}
    results = {"a": ("Nordvik Bygg", True, ACCOUNT), "b": ("Nordvik Bygg", True, "10-20-30 12345679"),
               "c": ("Nordvik Bygg", True, "10-20-30 87654321")}
    accounts = ev.summarize(played(monkeypatch, facts, results)[0])["accounts"]
    assert accounts == {"printed": 3, "read_right": 2, "changed": 1, "changed_and_asked": 1,
                        "asked_though_unchanged": 1}
