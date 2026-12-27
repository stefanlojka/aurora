"""rules-1.4.0: US federal form layouts (names under their labels, US dates). The text below is
written for these tests, in the layouts the filled forms' training splits showed."""

import pytest

from ml.extraction import parsers
from ml.extraction.extractor import (
    DATE_ORDER_UNKNOWN,
    NAME_IMPLAUSIBLE,
    NAME_ROLE_UNCLEAR,
    RuleBasedExtractor,
    date_order,
    shows_month_first,
)

ex = RuleBasedExtractor()


def _get(doc_type: str, text: str, name: str):
    return {e.name: e for e in ex.extract(doc_type, [text])}[name]


# --- dates -------------------------------------------------------------------------------

@pytest.mark.parametrize("pages,expected", [
    (["Date: 10/29/2025 (mm/dd/yyyy)"], "mdy"),
    (["Signed 04/03/2025 (mmidd/yyyy)"], "mdy"),          # an OCR misreading of the format
    (["11. Date (Month, Day, Year)"], "mdy"),
    (["Expires 09/30/2023"], "mdy"),                        # only valid month first
    (["Datum 30.09.2023"], "dmy"),
    (["Date of birth: 98/07/1987"], None),                  # misread: no evidence either way
    (["from 30/09/2023 to 10/29/2023"], None),              # both orders: unknown
    (["Date: 03/04/2025"], None),
])
def test_the_documents_date_order_comes_from_the_document(pages, expected):
    assert date_order(pages) == expected


@pytest.mark.parametrize("pages,expected", [
    (["Date: 03/04/2025"], False),
    (["Datum 30.09.2023", "Date: 03/04/2025"], False),
    (["4 March 2025, then 03/04/2025"], False),
    (["Ref 98/07/1987"], False),                            # misread: no evidence
    (["Expires 09/30/2023"], True),
    (["04.18.2018"], True),                                 # full stops too (a CUAD contract)
    (["Signed 04/03/2025 (mm/dd/yyyy)"], True),
    (["Date: 03/04/2025", "Flight 05/28/20"], True),        # on another page, with a short year
    (["from 30/09/2023 to 10/29/2023"], True),              # also when something is day first
    (["March 4, 2025"], True),
    (["Sept. 4, 2025"], True),
])
def test_anything_month_first_on_the_document_is_noticed(pages, expected):
    assert shows_month_first(pages) is expected


def test_a_numeric_date_is_read_in_the_order_given_or_the_only_valid_one():
    assert parsers.parse_date("08/02/2026", "mdy") == ("2026-08-02", 0.97)
    assert parsers.parse_date("08/02/2026", "dmy") == ("2026-02-08", 0.97)
    assert parsers.parse_date("10/29/2025")[0] == "2025-10-29"
    assert parsers.parse_date("29/10/2025")[0] == "2025-10-29"
    assert parsers.parse_date("03/04/2025") == ("2025-04-03", 0.9)   # day first, less sure
    assert parsers.parse_date("10/29/2025", "dmy")[0] is None
    with pytest.raises(ValueError):
        parsers.parse_date("01/02/2025", "ymd")


def test_a_us_form_date_is_read_month_first():
    text = ("Signature of Health Care Provider Date: 08/02/2026 (mm/dd/yyyy)\n")
    e = _get("medical_certificate", text, "issue_date")
    assert e.value == "2026-08-02" and DATE_ORDER_UNKNOWN not in e.review_hints


def test_a_date_whose_order_nothing_shows_is_flagged():
    e = _get("application", "Date of application: 03/04/2025\n", "application_date")
    assert e.value == "2025-04-03" and DATE_ORDER_UNKNOWN in e.review_hints
    e = _get("application", "Date of application: 23/04/2025\n", "application_date")
    assert DATE_ORDER_UNKNOWN not in e.review_hints


def test_the_examiners_date_signed_not_the_claimants():
    text = ("15A. CLAIMANT'S SIGNATURE 15B. DATE SIGNED (MM/DD/YYYY)\n01/05/2023\n"
            "18C. Examiner's area of practice 18D. Date Signed:\nCardiology 01/09/2023\n")
    assert _get("medical_certificate", text, "issue_date").value == "2023-01-09"


def test_the_physicians_date_under_a_label_split_over_two_lines():
    text = ("10. Signature of Examining Physician\n11. Date (Month, Day, Year)\n11/18/2023\n"
            "Name: Elin Berg Last 4 digits of Social Security Number: Date: 11/12/2023\n")
    assert _get("medical_certificate", text, "issue_date").value == "2023-11-18"


def test_fmla_incapacity_dates_around_format_hints():
    text = ("is expected to be) incapacitated for more than three\nconsecutive, full calendar days "
            "from: 10/28/2025 (mm/dd/yyyy) to 12/17/2025 (mm/dd/yyyy).\n")
    assert _get("medical_certificate", text, "incapacity_from").value == "2025-10-28"
    assert _get("medical_certificate", text, "incapacity_to").value == "2025-12-17"


def test_fmla_incapacity_dates_after_a_stray_mark():
    """Tesseract with Swedish data reads WH-380-F's "to 06/17/2026" as "to .06/17/2026"."""
    text = ("is expected to be) incapacitated for more than three\nconsecutive, full calendar days "
            "from: 05/16/2026 __ (mm/dd/yyyy) to .06/17/2026 (mmiddlyyyy).\n")
    assert _get("medical_certificate", text, "incapacity_from").value == "2026-05-16"
    assert _get("medical_certificate", text, "incapacity_to").value == "2026-06-17"


# --- names -------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,reorder,expected", [
    ("Dr. Anna Berg", False, "Anna Berg"),
    ("Linnea Lund, MD", False, "Linnea Lund"),
    ("Karlsson, Daniel", True, "Daniel Karlsson"),
    ("Karlsson, Daniel", False, "Karlsson, Daniel"),
])
def test_a_persons_name_is_cleaned(raw, reorder, expected):
    assert parsers.clean_person_name(raw, reorder)[0] == expected


def test_headings_and_form_words_are_never_names():
    text = ("Applicant Information\nApplicant Business Legal Name (OC [] EPC): Business\n"
            "SIGNATURE OF JOINT APPLICANT\n")
    assert _get("application", text, "applicant_name").value is None


def test_a_name_stops_at_the_next_label_on_its_line():
    text = "Name: Astrid Berg Last 4 digits of Social Security Number: Date: 08/02/2026\n"
    assert _get("medical_certificate", text, "patient_name").value == "Astrid Berg"


def test_a_name_under_its_label_last_name_first():
    text = "Section A - Identifying Information\n1 Name (last, first, middle)\nBergman, Erik\n"
    assert _get("application", text, "applicant_name").value == "Erik Bergman"


def test_a_name_under_column_headers():
    text = "2. First name Middle name Last name Suffix\nHelena Haddad\n3. Mailing address\n"
    assert _get("application", text, "applicant_name").value == "Helena Haddad"


def test_a_name_in_separate_first_and_last_name_boxes():
    text = "FIRST NAME\nOmar\nMIDDLE NAME (Optional)\nLAST NAME\nLindgren\n"
    assert _get("application", text, "applicant_name").value == "Omar Lindgren"


def test_the_patients_label_wins_over_the_employees():
    text = ("Employee Name: Fatima Strand\n(1) Patient's Name: Linnea Strand\n")
    e = _get("medical_certificate", text, "patient_name")
    assert e.value == "Linnea Strand" and NAME_ROLE_UNCLEAR not in e.review_hints


def test_the_employee_alone_is_the_patient_only_with_a_review_hint():
    e = _get("medical_certificate", "Employee Name: Helena Lind\n", "patient_name")
    assert e.value == "Helena Lind" and NAME_ROLE_UNCLEAR in e.review_hints


@pytest.mark.parametrize("text", [
    "1. VETERAN/BENEFICIARY'S NAME (First, Middle Initial, Last)\nJonas\n",   # surname elsewhere
    "Name of Patient/Veteran Patient/Veteran's Social Security Number\nOmar Str6m 04/16/2026\n",
])
def test_an_incomplete_or_misread_patient_name_is_flagged(text):
    e = _get("medical_certificate", text, "patient_name")
    assert e.value and NAME_IMPLAUSIBLE in e.review_hints


def test_a_name_wrapped_onto_the_next_line_is_flagged():
    text = "Health Care Provider's name: (Print) Amira Fal\nk, MD\n"
    e = _get("medical_certificate", text, "physician_name")
    assert e.value == "Amira Fal" and NAME_IMPLAUSIBLE in e.review_hints


@pytest.mark.parametrize("text,expected", [
    ("18B. Examiner's printed name and title (e.g. MD, DO):\nTomas Strand, MD\n", "Tomas Strand"),
    ("38. PRINTED NAME OF EXAMINER 39. TITLE OF EXAMINER\nLinnea Lund, MD Staff physician\n",
     "Linnea Lund"),
    ("PHYSICIAN NAME, ADDRESS, TELEPHONE and NPI #\nif applicable (see reverse)\n"
     "Dr. Omar Falk, Norrby Medical Clinic, 9755 Oak Road\n", "Omar Falk"),
])
def test_physician_names_under_their_labels(text, expected):
    assert _get("medical_certificate", text, "physician_name").value == expected


# --- OCR noise (found on fresh noisy documents from the synthetic training templates) ----------

def test_a_title_read_with_a_comma_is_not_the_name():
    e = _get("medical_certificate", "Physician: Dr, Elin Berg\n", "physician_name")
    assert e.value == "Elin Berg"


def test_a_name_cut_short_by_a_misread_letter_does_not_hide_a_whole_one():
    text = "Applicant name: Leila 5jöberg\nSignature: Leila Sjöberg\n"
    e = _get("application", text, "applicant_name")
    assert e.value == "Leila Sjöberg"


def test_a_name_ends_at_a_full_stop():
    assert parsers.clean_person_name("Ida Hedlund. Norrby Medical Clinic")[0] == "Ida Hedlund"
    assert parsers.clean_person_name("Anna B. Smith")[0] == "Anna B. Smith"


# --- dates in separate boxes (rules-1.9.0) -----------------------------------------------

CMN = "PHYSICIAN’S SIGNATURE DATE {}\nSignature and Date Stamps Are Not Acceptable.\n"
VA = "40. SIGNATURE OF EXAMINER (REQUIRED) 41. DATE SIGNED (MM/DD/YYYY)\n{}\n42. NUMBER\n"
SBA = "SIGNATURE OF JOINT APPLICANT\nMONTH DAY YEAR MONTH DAY YEAR\n{}\nForm 5C\n"
CMS_40B = "1. Signature of applicant 2. Date signed (mm/dd/yyyy)\n{}\nIf this form has been signed by mark\n"
ISSUED, APPLIED = ("medical_certificate", "issue_date"), ("application", "application_date")


@pytest.mark.parametrize(("field", "form", "printed", "value"), [
    (ISSUED, CMN, "04 /05 _ / 2026", "2026-04-05"),
    (ISSUED, CMN, "04 /05 __/ 2026", "2026-04-05"),
    (ISSUED, CMN, "04/05/2026", "2026-04-05"),
    (ISSUED, VA, "04 - 05 — 2026", "2026-04-05"),
    (ISSUED, VA, "04 —- 05 — 2026", "2026-04-05"),
    (APPLIED, SBA, "04 05 2026", "2026-04-05"),
    (APPLIED, SBA, "04 05 2026 06 07 2026", "2026-04-05"),      # the applicant's, then the joint one's
    (APPLIED, CMS_40B, "04) |05) 2026) |", "2026-04-05"),
    (APPLIED, CMS_40B, "04) |[05) N2026) |", "2026-04-05"),
    (APPLIED, CMS_40B, "04, |/05) |/2026) |", "2026-04-05"),
])
def test_a_date_in_boxes_is_read_month_first(field, form, printed, value):
    text = "Form\n" + form.format(printed)
    e = _get(field[0], text, field[1])
    # The form prints the order, so it isn't in doubt.
    assert (e.value, e.review_hints) == (value, ())
    assert text[e.span_start:e.span_end] == e.raw_value == printed[:printed.index("2026") + 4]


@pytest.mark.parametrize(("field", "text"), [
    # A part is misread or missing.
    (APPLIED, CMS_40B.format("04) |o5) 2026) |")),
    (APPLIED, CMS_40B.format("04) |05) \\2o26) |")),
    (APPLIED, SBA.format("04 2026")),
    (ISSUED, CMN.format("04 /05 _ / 20267")),
    (ISSUED, VA.format("04 - 05 — 2026l")),
    # No such month: never turned into day first.
    (ISSUED, VA.format("25 - 04 — 2026")),
    # Another person's signature, or another date.
    (APPLIED, "4. Signature of witness 5. Date signed (mm/dd/yyyy)\n04) |05) 2026) |\n"),
    (ISSUED, "15A. VETERAN'S SIGNATURE (Required) 15B. DATE SIGNED (MM/DD/YYYY)\n04 - 05 — 2026\n"),
    (ISSUED, "16. DATE OF EXAMINATION (MM/DD/YYYY)\n04 - 05 — 2026\n"),
    (APPLIED, "What is your date of birth? MONTH DAY YEAR\n04 05 1980\n"),
    # Not one of these forms, so the order isn't known.
    (ISSUED, "Physician's signature date 04 / 05 / 2026\nLund Clinic\n"),
    (ISSUED, "Signature of examiner, date signed\n04 - 05 - 2026\n"),
])
def test_other_dates_in_parts_are_not_read(field, text):
    assert _get(field[0], "Form\n" + text, field[1]).value is None


# --- cells read as rows (since the upright lines are erased before a page is read) ---------------

@pytest.mark.parametrize("year", ["yy", "yyyy"])
def test_the_date_at_the_end_of_the_lines_beside_it(year):
    text = (f"Any false statement is punishable by a Signature (Do not print) Date (mm/dd/{year})\n"
            "fine of not more than $10,000 or imprisonment of\n"
            "not more than 5 years, or both. (18 U.S.C. 1001) 08/15/2026\nApplicant's Checklist\n")
    assert _get("application", text, "application_date").value == "2026-08-15"


def test_a_line_left_beside_the_label_is_no_part_of_it():
    text = "| PATIENT NAME, ADDRESS, TELEPHONE and MEDICARE ID\nFatima Strand, 2457 Main Avenue, Riverton, OR 81271\n"
    assert _get("medical_certificate", text, "patient_name").value == "Fatima Strand"
