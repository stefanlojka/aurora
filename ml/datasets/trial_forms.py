"""Six more US federal blank forms, filled with synthetic values: the one check of the language
model's second trial (docs/ai-ml.md, "Language model trial").

They are filled the way `forms.py` fills its forms: same renderer, same synthetic values, and
values that must not be taken (other people, other dates). Their split is called "trial". They
are in no other set, so nothing is trained, developed or evaluated on them but this trial.

Downloaded on 2026-12-25 from the pages below into the git-ignored `data/external/forms/` and
pinned by SHA-256: `python scripts/build_forms.py us-medical-forms-trial us-application-forms-trial`.

**Names** are written as each form asks: surname first where the label says so, otherwise "First
Last". A form that asks for "(Last, First, Middle)" in one box gets "Last, First"; on EOIR-42B
every second copy leaves the comma out. **Dates** are mm-dd-yyyy where the label asks for it,
otherwise mm/dd/yyyy.
"""

from __future__ import annotations

from datetime import date, timedelta

from ml.datasets import layout_forms
from ml.datasets.forms import (
    BIRTHPLACES,
    CONDITIONS,
    FORM_SETS,
    HANDWRITTEN,
    NO_NUMBER,
    NOT_A_PERIOD,
    STATES,
    TOWNS,
    Filled,
    Form,
    FormSet,
    _names,
    _phone,
    _physician,
    _street,
    _town,
    us,
)
from ml.datasets.synthetic import CLINICS, Values

NO_PERIOD = {"incapacity_from": NOT_A_PERIOD, "incapacity_to": NOT_A_PERIOD}


def _dashes(d: date) -> str:
    return f"{d:%m-%d-%Y}"


def _born(v: Values) -> date:
    return v.day(date(1955, 1, 1), date(2002, 12, 31))


def _medical(first: str, last: str, doctor: str, issue: date) -> dict[str, str]:
    return {"patient_name": f"{first} {last}", "physician_name": doctor, "issue_date": issue.isoformat()}


# --- medical certificates ---------------------------------------------------------------


def fill_ds1843(v: Values) -> Filled:
    first, last = _names(v)
    doctor, doctor_printed = _physician(v)
    exam = v.day()
    issue = exam + timedelta(days=v.r.randint(1, 14))
    test = _dashes(exam + timedelta(days=v.r.randint(0, 1)))
    town, state, zip_code = _town(v)
    widgets = {
        "Date1": _dashes(exam), "LName": last, "FName": first, "DOB": _dashes(_born(v)),
        "POBCity": v.r.choice(TOWNS), "POBState": v.r.choice(STATES)[:2].upper(), "POBCoun": "USA",
        "Edit71": f"{first}.{last}@example.com".lower(), "Edit74": _phone(v),
        "Edit60": v.r.choice(["Lisbon", "Nairobi", "Manila", "Ottawa"]),
        "Edit62": _dashes(issue + timedelta(days=v.r.randint(40, 200))),
        "Edit104": "0", "Date27": test, "Edit999": "Normal", "Date28": test,
        "Edit89": v.r.choice(CONDITIONS), "Edit90": "Follow-up with primary care in 6 months",
        "Edit106": doctor_printed, "Date30": _dashes(issue),
        "Edit108": f"{v.r.choice(CLINICS)}, {_street(v)}, {town}, {state} {zip_code}",
        "Edit107": _phone(v),
    }
    if v.r.random() < 0.3:  # the examinee is a family member: the employee's name too
        widgets["Edit34"] = f"{_names(v)[0]} {last}"
    return (widgets, _medical(first, last, doctor, issue),
            {"physician_name": doctor_printed, "issue_date": _dashes(issue)}, NO_PERIOD)


def fill_ds6546(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    doctor, doctor_printed = _physician(v)
    issue = v.day()
    town, state, zip_code = _town(v)
    condition = v.r.choice(CONDITIONS)
    widgets = {
        "Employee's Name": name, "Employee's Name printed": name,
        "Date of Signature mmddyyyy": _dashes(issue - timedelta(days=v.r.randint(2, 20))),
        "Employee ID Number": f"{v.r.randint(100000, 999999)}", "Employee Work Phone": _phone(v),
        "Employee Email Address": f"{first}.{last}@example.com".lower(),
        "Employee Home Phone": _phone(v), "Employee Home Address": _street(v),
        "Employee City": v.r.choice(TOWNS), "Employee State": v.r.choice(STATES),
        "Employee ZIP Code": f"{v.r.randint(10000, 99999)}",
        "a) Describe the nature severity and duration of this patients medical conditionimpairment "
        "Please include objective findings relevant to this medical conditionimpairment": condition,
        "b) Describe which work related activities the medical condition limits and the extent to "
        "which the condition limits the ability to perform these activities":
            "Lifting and standing for more than one hour",
        "Medical Provider's Name": doctor,
        "Medical provider Signature date (mm-dd-yyyy)": _dashes(issue),
        "Medical Provider's Printed or Typed Name and Degree": doctor_printed,
        "Medical Provider Address": f"{v.r.choice(CLINICS)}, {_street(v)}",
        "Medical Provider City": town, "Medical Provider State": state,
        "Medical Provider ZIP Code": zip_code,
    }
    return (widgets, _medical(first, last, doctor, issue),
            {"patient_name": name, "physician_name": doctor, "issue_date": _dashes(issue)}, NO_PERIOD)


def fill_uspp130a(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    doctor, doctor_printed = _physician(v)
    issue = v.day()
    widgets = {
        "Applicant": name, "Date": us(issue), "Name of Licensed Health Practitioner": doctor_printed,
        "Office Phone": _phone(v),
        "Pulse 1": f"{v.r.randint(55, 90)}", "Sys": f"{v.r.randint(105, 135)}",
        "Dia": f"{v.r.randint(65, 88)}", "RR": f"{v.r.randint(12, 18)}", "Distant OU 20/": "20",
        "Color Vision follow passfail criteria specified by the test used": "Normal",
        "Date_2": us(issue - timedelta(days=v.r.randint(1, 7))),  # the applicant's own signature
    }
    return (widgets, _medical(first, last, doctor, issue),
            {"patient_name": name, "physician_name": doctor_printed, "issue_date": us(issue)}, NO_PERIOD)


# --- applications -----------------------------------------------------------------------


def fill_eoir42b(v: Values) -> Filled:
    first, last = _names(v)
    comma = ", " if v.copy % 2 == 0 else " "  # both are common where the label says (Last, First)

    def listed(given: str, family: str) -> str:
        return f"{family}{comma}{given}"

    country, city = v.r.choice(BIRTHPLACES)
    arrived = v.day(date(2005, 1, 1), date(2012, 12, 31))
    town, state, zip_code = _town(v)
    widgets = {
        "Full name": listed(first, last),
        "Anumber": f"A{v.r.randint(200, 219)}-555-{v.r.randint(100, 999)}",
        "Birth Name": listed(first, last if v.r.random() < 0.6 else _names(v)[1]),
        "Birth Place": f"{city}, {country}", "Birth Date": us(_born(v)), "Nationality": country,
        "Home Phone": _phone(v), "CurrentlyReside1": _street(v),
        "CurrenltyReside2": f"{town}, {state} {zip_code}",
        "Resided1": f"{_street(v)}, {town}, {state} {zip_code}",
        "ResidedDate1": us(v.day(date(2016, 1, 1), date(2022, 12, 31))), "Residedsince": us(arrived),
        "18 I first arrived in the United States under the name of Last First Middle":
            listed(first, last),
        "19 I first arrived in the United States on Month Day Year": us(arrived),
        "21 I": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}",
    }
    if v.r.random() < 0.6:
        widgets |= {
            "26 If married the name of my spouse is Last First Middle": listed(_names(v)[0], last),
            "28 The marriage took place in City and Country": f"{v.r.choice(TOWNS)}, USA",
            "29 Date of marriage Month Day Year": us(v.day(date(2013, 1, 1), date(2019, 12, 31))),
        }
    if v.r.random() < 0.5:  # a lawyer filled it in
        widgets |= {"Print Name": v.person(), "Date": us(v.day()), "Daytime Telephone": _phone(v),
                    "Address of Preparer Number and Street City State Zip Code":
                        f"{_street(v)}, {v.r.choice(TOWNS)}, {v.r.choice(STATES)}"}
    return widgets, {"applicant_name": f"{first} {last}"}, {}, {
        "application_number": NO_NUMBER,
        "application_date": "the date stands under the immigration judge's signature",
        "service_requested": "cancellation of removal is not in AURORA's list of services"}


def fill_nps10930(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    signed = v.day()
    start = signed + timedelta(days=v.r.randint(30, 200))
    company, contact = v.company(), v.person()
    town, state, zip_code = _town(v)
    widgets = {
        "Applicant Name": name, "CompanyOrganization Name": company, "Street Address": _street(v),
        "Street Address_2": _street(v), "City": town, "City_2": v.r.choice(TOWNS), "State": state,
        "State_2": v.r.choice(STATES), "Zip Code": zip_code,
        "Zip Code_2": f"{v.r.randint(10000, 99999)}", "Country": "USA", "Country_2": "USA",
        "Telephone Number": _phone(v), "Telephone Number_2": _phone(v), "Contact Name": contact,
        "Email Address": f"{first}.{last}@example.com".lower(),
        "Description of Proposed Activity attach diagram andor additional pages if necessaryRow1":
            v.r.choice(["Beach wedding with about 40 guests", "Charity run on the bicycle path",
                        "Photography workshop at sunrise", "Memorial gathering at the pavilion"]),
        "Requested LocationRow1": v.r.choice(["North Ocean Beach", "Bayside picnic area", "Toms Cove"]),
        "Date Time AM PM": us(start), "Date Time AM PM_2": us(start), "Date Time AM PM_3": us(start),
        "Date Time AM PM_4": us(start + timedelta(days=1)),
        "Maximum NumberParticipants best estimate": f"{v.r.randint(10, 90)}",
        "NameRow1": v.person(), "Cell Phone NumberRow1": _phone(v),
        "NameRow1_2": contact, "Cell Phone NumberRow1_2": _phone(v),
        "Name": name, "Title": v.r.choice(["Event manager", "Director", "Owner"]),
        "Company Name": company, "Date": us(signed),
    }
    gold = {"applicant_name": name, "application_date": signed.isoformat()}
    return widgets, gold, {"applicant_name": name, "application_date": us(signed)}, {
        "application_number": NO_NUMBER,
        "service_requested": "a special use permit is not in AURORA's list of services"}


def fill_ds5504(v: Values) -> Filled:
    first, last = _names(v)
    born, issued = _born(v), v.day()
    town, state, zip_code = _town(v)
    leaving = issued + timedelta(days=v.r.randint(200, 330))
    phone = (f"{v.r.randint(201, 989)}", "555", f"01{v.r.randint(0, 99):02d}")
    before = last
    widgets = {
        "App Name Last": last, "App First": first, "App DOB MM": f"{born:%m}",
        "App DOB DD": f"{born:%d}", "App DOB YYYY": f"{born:%Y}",
        "App Place of Birth": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}",
        "App Email": f"{first}.{last}@example.com".lower(),
        "App Phone 1": phone[0], "App Phone 2": phone[1], "App Phone 3": phone[2],
        "App Mailing Address Line 1 Street RFD PO Box or URB": _street(v), "App Mailing City": town,
        "App Mailing State": state[:2].upper(), "App Mailing Zip": zip_code,
        "Most recent U.S. passport book number": f"{v.r.randint(500000000, 699999999)}",
        "Book Issue Date mm/dd/yyyy": us(issued),
        "Name of Applicant 2": f"{last}, {first}", "Date of Birth": us(born),
        "Emergency Contact Name": v.person(), "Emergency Contact Address": _street(v),
        "Emergency Contact City": v.r.choice(TOWNS), "Emergency Contact Phone": _phone(v),
        "Relationship to Applicant": v.r.choice(["Parent", "Friend", "Sibling"]),
        "Travel Departure Date": us(leaving),
        "Travel Return Date": us(leaving + timedelta(days=v.r.randint(5, 30))),
        "Countries to be visited": v.r.choice(layout_forms.COUNTRIES),
    }
    if v.r.random() < 0.5:  # a new surname since the passport: the earlier name stands there too
        before = _names(v)[1]
        widgets |= {"App List all other name you have used": f"{first} {before}",
                    "Changed Last Name": last, "Changed First": first}
    widgets["Your name as printed on your most recent U.S. passport book and/or passport card"] = (
        f"{first} {before}")
    return widgets, {"applicant_name": f"{first} {last}"}, {}, {
        "application_number": NO_NUMBER, "application_date": HANDWRITTEN,
        "service_requested": "a corrected passport is not in AURORA's list of services"}


# --- the sets ---------------------------------------------------------------------------

STATE = "U.S. Department of State"
STATE_FORMS = "https://eforms.state.gov/Forms/"
NPS = "U.S. Department of the Interior, National Park Service"

TRIAL_SETS: dict[str, FormSet] = {
    "us-medical-forms-trial": FormSet(
        name="us-medical-forms-trial", label="medical_certificate",
        title="US federal medical forms, filled with synthetic values (a trial's one check only)",
        homepage=layout_forms.HOMEPAGE, fields=FORM_SETS["us-medical-forms"].fields,
        forms=(
            Form("DS-1843", "dos-ds1843.pdf",
                 "d0ff7c66436d50ae3edcdc1eb0c93a8042ba361f449b077fdc9cba4a60ccead3",
                 "Medical History and Examination for Individuals Age 12 and Older", STATE, "05-2026",
                 STATE_FORMS + "ds1843.pdf", (1, 2, 3, 4, 5), "State, medical", "trial", fill_ds1843),
            Form("DS-6546", "dos-ds6546.pdf",
                 "09e28d16671f2fcc7c62921d2b81dc4e70e408ff00c5bc4edf33b7aade9b9439",
                 "Medical Questionnaire for Assessment of Disability/Reasonable Accommodation", STATE,
                 "03-2026", STATE_FORMS + "ds6546.PDF", (1, 2, 3, 4, 5), "State, medical", "trial",
                 fill_ds6546),
            Form("USPP-130-A", "nps-uspp-130-a.pdf",
                 "5902e4d97ab33474c022f1d1e2a4ee046071bdab514d70ec3b1e4542d069f714",
                 "Law Enforcement Medical Clearance",
                 "U.S. Department of the Interior, U.S. Park Police", "8/25",
                 "https://www.nps.gov/subjects/uspp/upload/USPP-Exam-Form-130-A-2025-Fillable.pdf",
                 (1, 2), "Park Police", "trial", fill_uspp130a),
        ),
    ),
    "us-application-forms-trial": FormSet(
        name="us-application-forms-trial", label="application",
        title="US federal application forms, filled with synthetic values (a trial's one check only)",
        homepage=layout_forms.HOMEPAGE, fields=FORM_SETS["us-application-forms"].fields,
        forms=(
            Form("EOIR-42B", "doj-eoir-42b.pdf",
                 "b219a36a5d4d1cc81540f1aa13a73b8ca5fbc8ebd030e860e8468bd1f7830fcf",
                 "Application for Cancellation of Removal and Adjustment of Status for Certain "
                 "Nonpermanent Residents",
                 "U.S. Department of Justice, Executive Office for Immigration Review", "Feb. 2025",
                 "https://www.justice.gov/eoir/page/file/904291/dl", (6, 7, 8, 9, 10, 11, 12, 13),
                 "Immigration review", "trial", fill_eoir42b),
            Form("NPS-10-930", "nps-10-930.pdf",
                 "e8e6d3f61375c595b0fb3ca7cd07576807b675e2ceeebb8de3eb6b00ca4b0281",
                 "Application for Special Use Permit", NPS, "07/2024",
                 "https://www.nps.gov/asis/planyourvisit/upload/"
                 "NPS-10-930-Application-for-SUP-2024-OMB-Approved-ASIS-2.pdf", (1, 2, 3),
                 "Park Service", "trial", fill_nps10930),
            Form("DS-5504", "dos-ds5504.pdf",
                 "ee704c08b2c52772644a2e6a40a6827e1301febaee0562f0020a65ef813805a1",
                 "Application for a U.S. Passport for Eligible Individuals: Correction, Name Change "
                 "to Passport Issued 1 Year Ago or Less, and Limited Passport Replacement", STATE,
                 "04-2025", STATE_FORMS + "ds5504_pdf.PDF", (5, 6), "State, passports", "trial",
                 fill_ds5504),
        ),
    ),
}

ALL_SETS: dict[str, FormSet] = {**layout_forms.ALL_SETS, **TRIAL_SETS}
