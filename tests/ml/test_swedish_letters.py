"""rules-1.21.0: letters from Swedish authorities (made-up letters in their conventions).

Dates, references and sender proposals; subjects are read as in rules-1.20.0."""

import pytest

from ml.extraction import parsers
from ml.extraction.authorities import first_authority
from ml.extraction.extractor import NUMBER_CUT_OFF, RuleBasedExtractor


def _letter(*pages, boxes=None):
    found = RuleBasedExtractor().extract("correspondence", list(pages), [None] * len(pages),
                                        page_boxes=boxes)
    return {e.name: e for e in found}


@pytest.mark.parametrize(("raw", "iso"), [
    ("27 maj 2024", "2024-05-27"), ("3 okt. 2023", "2023-10-03"), ("1 mars 2021", "2021-03-01"),
    ("12 augusti 2022", "2022-08-12"), ("2 May 2024", "2024-05-02"),
])
def test_swedish_month_names_are_read(raw, iso):
    assert parsers.parse_date(raw)[0] == iso


@pytest.mark.parametrize(("text", "date"), [
    ("Datum: 2024-05-27\nErt datum: 2024-03-20\n", "2024-05-27"),
    ("Ert datum 2024-03-20\nVårt datum 2024-05-27\n", "2024-05-27"),
    ("Dokumentdatum 2024-05-27\n", "2024-05-27"),
    # A row of labels, the dates under them: ours is the second
    ("Ert datum   Datum\n2024-03-20   2024-05-27\n", "2024-05-27"),
    ("BESLUT  Datum  Sida\n  2024-05-27  1 (2)\n", "2024-05-27"),
    ("2024-05-27   Dnr 2024/78-4\n", "2024-05-27"),
    ("2022-02-21 ABC beteckning\n", "2022-02-21"),
    ("Stockholm 2024-05-27\n", "2024-05-27"),
    ("Lund den 3 maj 2023\n", "2023-05-03"),
    ("YTTRANDE 1 (7) 2023-10-30 ABC-1.4.2-0108-2023\n", "2023-10-30"),
])
def test_the_date_is_found_by_swedish_conventions(text, date):
    assert _letter(text)["letter_date"].value == date


@pytest.mark.parametrize(("text", "ref"), [
    ("Dnr 2024/78-4\n", "2024/78-4"),
    ("Diarienummer: KS 2024/112\n", "KS 2024/112"),
    ("Vår beteckning\nABC-2023-0173\n", "ABC-2023-0173"),
    ("Ärendenummer 1 (1)\nAD 6371/2025\n", "AD 6371/2025"),
    # The recipient's is not ours, and comes first here
    ("Er beteckning: Fi2024/01327\nDnr 2025-16\n", "2025-16"),
    ("Er ref: Diarienummer:\nFö2023/01478 ABC-2023-0173\n", "ABC-2023-0173"),
    ("Datum/Date Dnr/Ref.no.\n2021-06-22 KB 2021-407\n", "KB 2021-407"),
    ("Dnr Datum\n2024/78 2024-05-27\n", "2024/78"),
    ("Dnr Abc: 1.4-23/0098\n", "1.4-23/0098"),
    # Unlabelled, beside the date in the letterhead
    ("2021-04-09 ABC 2021/2\n", "ABC 2021/2"),
    # A reference in the Government Offices' format quoted earlier in the text loses to ours
    ("Promemoria (SOU 2021:81)\nDnr: N2021/02620\n2022-03-01 Dnr ABC 2021/887\n", "ABC 2021/887"),
])
def test_the_senders_own_reference_is_found(text, ref):
    assert _letter(text)["reference_number"].value == ref.upper()


def test_only_a_government_offices_reference_is_proposed_for_review():
    e = _letter("Remiss\nDnr: N2021/02620\n")["reference_number"]
    assert e.value == "N2021/02620"
    assert e.confidence < 0.475


def test_the_recipients_reference_alone_is_not_taken():
    assert _letter("Er beteckning: ABC 2024/9\nErt dnr: 2024/10\n")["reference_number"].value is None


def test_a_date_is_not_read_as_the_reference():
    assert _letter("Dnr\n2024-05-27\n")["reference_number"].value is None


def test_a_placeholder_date_is_not_read_as_the_reference():
    assert _letter("Datum: 2021-04-XX\nDiarienummer: 2021-04-XX\n")["reference_number"].value is None


def test_subjects_are_read_as_before():
    text = "Subject: Update on your case\nDear Anna Berg,\nPlease note: we have moved.\n"
    assert _letter(text)["subject"].value == "Update on your case"
    assert _letter("Yttrande över promemorian\nDatum 2024-05-27\n")["subject"].value is None


def test_a_reference_wrapped_onto_the_next_line_is_flagged():
    e = _letter("Dnr 0054/ABC\n2025\nRegeringskansliet\n")["reference_number"]
    assert e.value == "0054/ABC"
    assert NUMBER_CUT_OFF in e.review_hints


@pytest.mark.parametrize(("text", "name"), [
    ("Boverket\nBox 534\n", "Boverket"),
    ("STATENS VETERINÄRMEDICINSKA ANSTALT\n", "Statens Veterinärmedicinska Anstalt"),
    ("Myndigheten för kulturanalys\n", "Myndigheten för kulturanalys"),
    ("Länsstyrelsen i Uppsala län\n", "Länsstyrelsen i Uppsala län"),
    ("Mora tingsrätt\n", "Mora tingsrätt"),
    ("Kammarrätten i Göteborg\n", "Kammarrätten i Göteborg"),
    ("Statens beredning\nStatens beredning för medicinsk utvärdering • www.example.se\n",
     "Statens beredning för medicinsk utvärdering"),
    ("Ansvarsnämnden för djurens hälsa har fått möjlighet att svara.\n", "Ansvarsnämnden för djurens hälsa"),
])
def test_the_first_name_of_a_swedish_public_body_is_found(text, name):
    assert first_authority(text).value == name


def test_the_recipient_is_not_the_sender():
    assert first_authority("Finansdepartementet\nRegeringskansliet\n") is None


def test_the_sender_from_a_bodys_name_is_always_reviewed():
    e = _letter("Boverket\nDatum 2024-05-27\n")["sender"]
    assert e.value == "Boverket"
    assert e.confidence < 0.475


def test_a_labelled_sender_is_kept():
    e = _letter("From: Example Agency\nBoverket informerar\n")["sender"]
    assert e.value == "Example Agency"
