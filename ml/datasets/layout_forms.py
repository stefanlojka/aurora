"""More US federal blank forms, filled with synthetic values: training data for a layout-aware
extractor only (docs/evaluation/layout-extractor.md, step 3, pre-registered 2026-12-18).

Two learned extractors stopped in development because the 10 training families of
`ml/datasets/forms.py` are too few to learn which label holds which field on a form not seen
before. These 11 forms add 6 families from agencies in no other split: the federal courts'
district and bankruptcy forms, the Department of Defense's medical and claim forms, the Peace
Corps and the Coast Guard. They are filled the way `forms.py` fills its forms (same renderer,
same synthetic values, values the extractor must not take included), and only for training.

**Kept apart.** These sets are not in `forms.FORM_SETS`, so the document classifier, its
evaluations and model releases never see them. They have a training split only: nothing here
is scored.

**Forms.** Downloaded by hand in Chrome on 2026-12-18 from the pages below and pinned by
SHA-256; the text of each was checked for a copyright, licence or trademark notice (none; the
word "license" appears only in questions about professional and driver's licences). They go
into the git-ignored `data/external/forms/` next to the others:
`python scripts/build_forms.py us-medical-forms-layout us-application-forms-layout`.

**Dates** are written as each form asks: mm/dd/yyyy on most, YYYYMMDD or YYMMDD on the DoD
forms. **Names** too: "Last, First" where the label asks for it. The gold values are
normalised as in `forms.py` (ISO dates, "First Last"); `printed` holds a value only where it
is printed exactly so.
"""

from __future__ import annotations

from datetime import date, timedelta

from ml.datasets.forms import (
    CONDITIONS,
    NOT_A_PERIOD,
    STATES,
    TOWNS,
    Filled,
    Form,
    FormSet,
    _names,
    _phone,
    _street,
    _town,
    us,
)
from ml.datasets.forms import FORM_SETS as SCORED_SETS
from ml.datasets.synthetic import CLINICS, Values

NO_NUMBER = "the form has no application number"
NO_PHYSICIAN_NAME = "the medical officer only signs: the form has no printed name"
ASSESSMENT = "a medical assessment, not a period of incapacity"
DOCKET = "a court's case number is a docket number, not an application number"

DISTRICTS = ["Northern", "Southern", "Eastern", "Western", "Middle"]
BRANCHES = ["Army", "Navy", "Air Force", "Marine Corps", "Space Force"]
GRADES = ["E-4", "E-5", "E-6", "SGT", "SSG", "PO2", "1LT", "CPT", "MAJ"]
UNITS = ["2nd Battalion, 5th Infantry", "HHC, 1st Brigade", "USS Lakewood", "42nd Medical Group",
         "3rd Maintenance Squadron", "Combat Logistics Battalion 6"]
BASES = ["Fort Riverton", "Naval Station Fairview", "Milford Air Force Base", "Camp Georgetown"]
DUTY = ["Return to full duty", "Light duty, no lifting over 20 pounds",
        "Quarters, then return to sick call", "Refer to orthopedics clinic"]
COURT_DEFENDANTS = ["Commissioner of Social Security", "City of Springfield",
                    "State Department of Corrections", "Board of Education"]
CHARGES = ["Possession with intent to distribute", "Bank fraud", "Mail fraud",
           "Unlawful entry", "False statements"]
VEHICLES = [("Ford", "Focus"), ("Toyota", "Corolla"), ("Honda", "Civic"), ("Chevrolet", "Malibu")]
LICENCES = ["MD", "DO", "RN", "NP", "PA-C"]
CERTIFICATIONS = [("BLS", "American Heart Association"), ("ACLS", "American Heart Association"),
                  ("PALS", "American Heart Association"), ("Board certification",
                                                        "American Board of Family Medicine")]
SCHOOLS = ["State University School of Medicine", "College of Osteopathic Medicine",
           "University School of Nursing", "Community College"]
COUNTRIES = ["Canada", "Mexico", "Philippines", "Germany", "Kenya"]


def ymd(d: date) -> str:
    return f"{d:%Y%m%d}"


def yymmdd(d: date) -> str:
    return f"{d:%y%m%d}"


def _listed(first: str, last: str) -> str:
    return f"{last}, {first}"


def _money(v: Values, lo: int, hi: int) -> str:
    return f"{v.r.randint(lo, hi):,}"


def _district(v: Values) -> str:
    return f"{v.r.choice(DISTRICTS)} District of {v.r.choice(STATES)}"


def _email(first: str, last: str) -> str:
    return f"{first}.{last}@example.com".lower()


def _dod_id(v: Values) -> str:
    return str(v.r.randint(10**9, 10**10 - 1))


def _born(v: Values) -> date:
    return v.day(date(1955, 1, 1), date(2004, 12, 31))


# --- medical certificates ---------------------------------------------------------------

DD689 = "form1[0].page1[0]."


def fill_dd689(v: Values) -> Filled:
    first, last = _names(v)
    issue = v.day()
    widgets = {
        DD689 + "Block1[0].TextField1[0]": v.r.choice(CONDITIONS),
        DD689 + "Block2[0]": ymd(issue),
        DD689 + "Block3-5[0].PatientName[0]": _listed(first, last),
        DD689 + "Block3-5[0].DoDId[0]": _dod_id(v),
        DD689 + "Block3-5[0].Grade[0]": v.r.choice(GRADES),
        DD689 + "Block6[0]": f"{v.r.choice(UNITS)}, {v.r.choice(BASES)}",
        DD689 + "UnitCommander[0].CommanderLineDuty7[0]": "Yes",
        DD689 + "UnitCommander[0].Remarks8[0]": "Reported to sick call at 0730",
        DD689 + "medicOfficer[0].Remarks12[0]": v.r.choice(DUTY),
    }
    gold = {"patient_name": f"{first} {last}", "issue_date": issue.isoformat()}
    return widgets, gold, {"issue_date": ymd(issue)}, {
        "physician_name": NO_PHYSICIAN_NAME, "incapacity_from": NOT_A_PERIOD,
        "incapacity_to": NOT_A_PERIOD}


DD2697_1, DD2697_2 = "form1[0].p1[0].", "form1[0].p2[0]."


def fill_dd2697(v: Values) -> Filled:
    first, last = _names(v)
    doc_first, doc_last = _names(v)
    issue = v.day()
    signed = issue - timedelta(days=v.r.randint(0, 7))  # the member's part comes first
    town, state, zip_code = _town(v)
    widgets = {
        DD2697_1 + "name[0]": _listed(first, last), DD2697_1 + "rank[0]": v.r.choice(GRADES),
        DD2697_1 + "component[0]": v.r.choice(["Active", "Reserve", "National Guard"]),
        DD2697_1 + "unit_of_assignment[0]": f"{v.r.choice(UNITS)}, {v.r.choice(BASES)}",
        DD2697_1 + "street[0]": _street(v), DD2697_1 + "city[0]": town,
        DD2697_1 + "state[0]": state[:2].upper(), DD2697_1 + "zip_code[0]": zip_code,
        DD2697_1 + "phone[0]": _phone(v),
        DD2697_1 + "eight[0].date_last_physical[0]":
            yymmdd(issue - timedelta(days=v.r.randint(200, 900))),
        DD2697_1 + "date_entered_current_duty[0]":
            yymmdd(issue - timedelta(days=v.r.randint(400, 3000))),
        DD2697_1 + "fourteen[0].explain14[0]": "Ibuprofen as needed",
        DD2697_1 + "signedDate[0]": yymmdd(signed),
        DD2697_2 + "comments[0]": v.r.choice(["No significant findings",
                                              "Mild hearing loss, both ears"]),
        DD2697_2 + "medical_facility[0]": f"{v.r.choice(CLINICS)}, {v.r.choice(BASES)}",
        DD2697_2 + "date_of_assessment[0]": yymmdd(issue),
        DD2697_2 + "provider_name[0]": _listed(doc_first, doc_last),
        DD2697_2 + "provider_grade_rank[0]": v.r.choice(["MAJ", "LCDR", "CPT", "GS-13"]),
    }
    gold = {"patient_name": f"{first} {last}", "physician_name": f"{doc_first} {doc_last}",
            "issue_date": issue.isoformat()}
    return widgets, gold, {"issue_date": yymmdd(issue)}, {
        "incapacity_from": ASSESSMENT, "incapacity_to": ASSESSMENT}


# --- applications -----------------------------------------------------------------------


def _court_case(v: Values, kind: str = "cv") -> str:
    return f"{v.r.randint(1, 9)}:{v.r.randint(20, 26)}-{kind}-{v.r.randint(10, 9999):05d}"


def _application(first: str, last: str, signed: date, printed_name: bool) -> tuple[dict, dict]:
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    printed = {"application_date": us(signed)}
    if printed_name:
        printed["applicant_name"] = f"{first} {last}"
    return gold, printed


def fill_ao239(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    town, state, _ = _town(v)
    wage = v.r.randint(0, 2400)
    widgets = {
        "Dist.Info": _district(v), "Plaintiff": f"{first} {last}",
        "Defendant": v.r.choice([*COURT_DEFENDANTS, v.company(), v.person()]),
        "RepParty.Date.1": us(signed),
        "Your average 12 month income.0": str(wage), "Your income expected next month.0": str(wage),
        "Your Total average 12 month income.9.3": str(wage),
        "Your Total income expected next month.9.3": str(wage),
        "Employment History_Employer_Name": v.company(),
        "Employment History_Employer_Address": f"{_street(v)}, {town}",
        "Employment History_Employment_Dates":
            f"{us(signed - timedelta(days=900))} - {us(signed - timedelta(days=v.r.randint(30, 300)))}",
        "Employment History_Monthly_Salary": _money(v, 900, 3200),
        "Total_Cash_You_Both_Have": str(v.r.randint(0, 400)),
        "Other_Finances_Institution_Name.0": f"{town} Federal Credit Union",
        "Other_Finances_Account_Type.0": "Checking",
        "Other_Finances_Amount_You_Have.0": str(v.r.randint(0, 900)),
        "Those_Who_Rely_Name.0": f"{_names(v)[0]} {last}",
        "Those_Who_Rely_Name_Relationship.0": v.r.choice(["Son", "Daughter", "Spouse"]),
        "Those_Who_Rely_Name_Age.0": str(v.r.randint(2, 40)),
        "City_State_of_residence": f"{town}, {state}", "Phone_Number": _phone(v),
        "Age": str(v.r.randint(19, 70)), "Years_of_School": str(v.r.randint(8, 16)),
        "Why_you_can't_pay": "I lost my job and have no savings",
    }
    if v.r.random() < 0.5:
        widgets["Case_Num"] = _court_case(v)
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": DOCKET,
        "service_requested": "a court fee waiver is not in AURORA's list of services"}


def fill_ao240(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    town, state, zip_code = _town(v)
    widgets = {
        "District Information": _district(v), "Plaintiff": f"{first} {last}",
        "Defendant": v.r.choice([*COURT_DEFENDANTS, v.company(), v.person()]),
        "Employer's name and address":
            f"{v.company()}, {_street(v)}, {town}, {state} {zip_code}",
        "Gross pay amount": _money(v, 900, 3000), "Take-home pay amount": _money(v, 700, 2500),
        "Specify pay period": v.r.choice(["monthly", "every two weeks"]),
        "Amount of money in cash/checking/savings": str(v.r.randint(0, 600)),
        "Value of property owned": f"{' '.join(v.r.choice(VEHICLES))}, value $1,500",
        "Monthly expenses": f"Rent ${v.r.randint(500, 1400)}, utilities ${v.r.randint(60, 200)}",
        "Dependents, and how much paid for support":
            f"{_names(v)[0][0]}. {last[0]}., child, $200 per month",
        "Other financial debts or obligations": f"Medical bills owed to {v.r.choice(CLINICS)}",
        "Date2": us(signed), "Applican'tsNameTitle": f"{first} {last}",
    }
    if v.r.random() < 0.5:
        widgets["Case_Num"] = _court_case(v)
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": DOCKET,
        "service_requested": "a court fee waiver is not in AURORA's list of services"}


def fill_cja23(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    widgets = {
        "Plaintiff": "United States", "Defendant": f"{first} {last}",
        "Client Name": f"{first} {last}", "Charge": v.r.choice(CHARGES),
        "District Court": _court_case(v, "cr"),
        "IF YES how much do you earn per month": f"${_money(v, 600, 2800)}",
        "Car": _money(v, 800, 9000),
        "DESCRIPTION AMOUNT OWED 2": f"{' '.join(v.r.choice(VEHICLES))}, owes $0",
        "Date": us(signed),
    }
    if v.r.random() < 0.4:  # the case was before a magistrate judge first: another number
        widgets["Magistrate Judge"] = _court_case(v, "mj")
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": DOCKET,
        "service_requested": "appointed counsel is not in AURORA's list of services"}


def _debtors(v: Values, last: str) -> tuple[str, str | None]:
    """(debtor 1, debtor 2 or None): a spouse sometimes files too."""
    first = _names(v)[0]
    return f"{first} {last}", (f"{_names(v)[0]} {last}" if v.r.random() < 0.3 else None)


def fill_b103a(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    spouse = f"{_names(v)[0]} {last}" if v.r.random() < 0.3 else None
    total = v.r.choice([338, 338, 313])
    parts = [total // 4] * 3 + [total - 3 * (total // 4)]
    widgets = {
        "Debtor 1": f"{first} {last}", "Bankruptcy District Information": _district(v),
        "Application.Fee.Amt.Ttl.0": str(total), "Debtor date.1": us(signed),
    }
    for n, (ordinal, amount) in enumerate(zip(("1st", "2nd", "3rd", "4th"), parts, strict=True), start=1):
        widgets[f"Application.Fee.Amt.Install.{n}.0"] = str(amount)
        if n > 1:  # the first is paid with the petition
            widgets[f"Application.Fee.Amt.{ordinal}.Date.0"] = \
                us(signed + timedelta(days=30 * (n - 1)))
    if spouse:
        widgets |= {"Debtor 2": spouse, "Debtor date.2": us(signed)}
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "paying a court fee in instalments is not in AURORA's list of "
                             "services"}


def fill_b103b(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    spouse = f"{_names(v)[0]} {last}" if v.r.random() < 0.3 else None
    make, model = v.r.choice(VEHICLES)
    income = v.r.randint(600, 1800)
    widgets = {
        "Debtor 1": f"{first} {last}", "Debtor.Name1": f"{first} {last}",
        "Bankruptcy District Information": _district(v),
        "How many dependents": str(v.r.randint(0, 3)),
        "Total number of people": str(v.r.randint(1, 5)),
        "undefined_2": str(income), "undefined_4": str(income), "undefined_6": str(income),
        "undefined_11": str(v.r.randint(0, 200)),
        "undefined_13": f"{v.r.choice(TOWNS)} Savings Bank",
        "undefined_14": str(v.r.randint(0, 500)),
        "Make": make, "Model": model, "Year": str(v.r.randint(2004, 2018)),
        "Mileage": f"{v.r.randint(60, 220)},000", "undefined_21": _money(v, 500, 4000),
        "Date": us(signed),
    }
    if spouse:
        widgets |= {"Debtor 2": spouse, "Date_2": us(signed)}
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "a court fee waiver is not in AURORA's list of services"}


DD2293_1, DD2293_2 = "form1[0].Page1[0].", "form1[0].Page2[0].four[0]."


def fill_dd2293(v: Values) -> Filled:
    first, last = _names(v)
    member_first, member_last = _names(v)
    signed = v.day()
    town, state, zip_code = _town(v)
    widgets = {
        DD2293_1 + "one[0].oneA[0]": _listed(first, last),
        DD2293_1 + "one[0].oneD[0]": f"{_street(v)}, {town}, {state} {zip_code}",
        DD2293_1 + "one[0].oneE[0]": _phone(v),
        DD2293_1 + "one[0].oneF[0]": _email(first, last),
        DD2293_1 + "two[0].twoA[0]": _listed(member_first, member_last),
        DD2293_1 + "two[0].twoB[0]": f"{v.r.choice(BRANCHES)} (Active)",
        DD2293_1 + "two[0].twoE[0]": _phone(v),
        "form1[0].Page2[0].fiveB[0]": ymd(signed),
    }
    for n in range(1, v.r.randint(1, 3) + 1):
        widgets[DD2293_2 + f"four_childname{n}[0]"] = _listed(_names(v)[0], member_last)
        widgets[DD2293_2 + f"four_childdob{n}[0]"] = ymd(v.day(date(2008, 1, 1),
                                                                date(2024, 12, 31)))
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    return widgets, gold, {"application_date": ymd(signed)}, {
        "application_number": NO_NUMBER,
        "service_requested": "payments from a former spouse's retired pay are not in AURORA's "
                             "list of services"}


DD2642 = "form1[0].Page2[0]."


def fill_dd2642(v: Values) -> Filled:
    first, last = _names(v)
    sponsor = _names(v)[0]
    signed = v.day()
    town, state, zip_code = _town(v)
    widgets = {
        DD2642 + "No1-4[0].Personal[0].Name[0]": _listed(first, last),
        DD2642 + "No1-4[0].Personal[0].Phone[0].primary2[0]": _phone(v),
        DD2642 + "No1-4[0].Address[0].PAddress[0]": f"{_street(v)}, {town}, {state} {zip_code}",
        DD2642 + "No1-4[0].Address[0].overseas[0]": v.r.choice([state, *COUNTRIES]),
        DD2642 + "No5[0].patient_dob[0]": ymd(_born(v)),
        DD2642 + "No8A[0].describe[0]": f"Treated at {v.r.choice(CLINICS)} for "
                                        f"{v.r.choice(CONDITIONS).lower()}",
        DD2642 + "No9[0].sponsor_fs_name[0]": _listed(sponsor, last),
        DD2642 + "No12-13[0].No12[0].signedDate[0]": ymd(signed),
        DD2642 + "No12-13[0].No12[0].Relationship[0]": "Self",
    }
    if v.r.random() < 0.4:  # other insurance: its own dates
        widgets |= {DD2642 + "No11C[0].SecondRow[0].insurance1_name[0]": v.company(),
                    DD2642 + "No11C[0].ThirdRow[0].insurance1_id[0]": f"{v.r.randint(10**7, 10**8)}",
                    DD2642 + "No11C[0].FourthRow[0].insurance1_date[0]":
                        ymd(signed - timedelta(days=v.r.randint(90, 900)))}
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    return widgets, gold, {"application_date": ymd(signed)}, {
        "application_number": NO_NUMBER,
        "service_requested": "a claim for medical payment is not in AURORA's list of services"}


def fill_pcmo(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    town, state, zip_code = _town(v)
    issued = signed - timedelta(days=v.r.randint(300, 3000))
    widgets = {
        "Name": f"{first} {last}", "Date of birth": us(_born(v)),
        "Place of birth": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}",
        "Citizenship": "United States", "Address": f"{_street(v)}, {town}, {state} {zip_code}",
        "Email address": _email(first, last), "Telephone Day": _phone(v),
        "Available Date": us(signed + timedelta(days=v.r.randint(30, 120))),
        "Passport Issuing Country": "United States",
        "Passport Issue Date": us(issued),
        "Passport Expiration Date": us(issued + timedelta(days=3652)),
        "Date": us(signed), "Name_2": f"{first} {last}",
    }
    for row in range(1, v.r.randint(1, 3) + 1):
        start = signed - timedelta(days=v.r.randint(400, 5000))
        widgets |= {f"Professional Title and License numberRow{row}":
                    f"{v.r.choice(LICENCES)} {v.r.randint(10000, 99999)}",
                    f"State CountryRow{row}": v.r.choice(STATES),
                    f"Issue DateRow{row}": us(start)}
    for row in range(1, v.r.randint(1, 3) + 1):
        title, authority = v.r.choice(CERTIFICATIONS)
        start = signed - timedelta(days=v.r.randint(100, 700))
        widgets |= {f"Professional TitleRow{row}": title,
                    f"Certifying AuthorityRow{row}": authority,
                    f"Issue DateRow{row}_2": us(start),
                    f"Expiration DateRow{row}": us(start + timedelta(days=730))}
    awarded = signed - timedelta(days=v.r.randint(1500, 9000))
    widgets |= {"NAME AND ADDRESS OF INSTITUTIONRow1": f"{v.r.choice(SCHOOLS)}, {town}",
                "FROMTORow1": f"{awarded.year - 4}-{awarded.year}",
                "DEGREERow1": v.r.choice(["MD", "DO", "BSN", "MSN"]),
                "DATE AWARDEDRow1": us(awarded)}
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "a job application is not in AURORA's list of services"}


CG = "form1[0].#subform["


def fill_cg719b(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    town, state, zip_code = _town(v)
    kin_first, kin_last = _names(v)
    p3, p4, p5 = CG + "2].", CG + "4].", CG + "5]."
    widgets = {
        p3 + "LastName[0]": last, p3 + "FirstName[0]": first,
        p3 + "Birthdate[0]": us(_born(v)), p3 + "Citizenship[0]": "USA",
        p3 + "BirthPlace[0]": v.r.choice(TOWNS), p3 + "State[0]": state[:2].upper(),
        p3 + "Country[0]": "USA", p3 + "ColorofEyes[0]": v.r.choice(["Brown", "Blue", "Green"]),
        p3 + "ColorofHair[0]": v.r.choice(["Brown", "Black", "Blond", "Gray"]),
        p3 + "StreetAddrApplicant[0]": _street(v), p3 + "CityApplicant[0]": town,
        p3 + "StateApplicant[0]": state[:2].upper(), p3 + "ZipApplicant[0]": zip_code,
        p3 + "PrimaryPhoneNumber[0]": _phone(v),
        # The boxes named AlternatePhoneNumber and EmailAddress sit under each other's labels.
        p3 + "AlternatePhoneNumber[0]": _email(first, last),
        p3 + "MailingStreetAddr[2]": f"{kin_first} {kin_last}",
        p3 + "KinRelationship[0]": v.r.choice(["Spouse", "Mother", "Brother"]),
        p3 + "KinPrimePh[0]": _phone(v),
        "form1[0].#pageSet[0].Page3[0].TextField2[0]": f"{first} {last}",
        "form1[0].#pageSet[0].Page4[0].TextField2[0]": f"{first} {last}",
        p4 + "DateSigned[0]": us(signed),
        p4 + "DateSigned[1]": us(signed + timedelta(days=v.r.randint(0, 3))),  # the oath
        p4 + "OrgCity[0]": f"Regional Exam Center, {v.r.choice(TOWNS)}",
        p5 + "DateSigned[2]": us(signed),
    }
    if v.r.random() < 0.4:  # a third party may see the application: its contact's name
        widgets |= {p5 + "OrganizatoinName3RDPty[0]": v.company(),
                    p5 + "OrganizationPOC[0]": v.person()}
    gold, printed = _application(first, last, signed, True)
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "a merchant mariner credential is not in AURORA's list of services"}


# --- the sets ---------------------------------------------------------------------------

COURTS = "Administrative Office of the U.S. Courts"
DOD = "U.S. Department of Defense"
PEACE_CORPS = "Peace Corps"
USCG = "U.S. Department of Homeland Security, U.S. Coast Guard"
COURTS_FILES = "https://www.uscourts.gov/sites/default/files/"
DD_FILES = "https://www.esd.whs.mil/Portals/54/Documents/DD/forms/dd/"
PCMO_PAGE = "https://files.peacecorps.gov/documents/PCMO_Application_Form_2026.pdf"
CG719B_PAGE = "https://media.defense.gov/2018/May/22/2001920377/-1/-1/0/CG_719B.PDF"
HOMEPAGE = "https://www.usa.gov/federal-agencies"
COURT_DISTRICT, COURT_BANKRUPTCY = "US Courts, district", "US Courts, bankruptcy"

LAYOUT_SETS: dict[str, FormSet] = {
    "us-medical-forms-layout": FormSet(
        name="us-medical-forms-layout", label="medical_certificate",
        title="US Department of Defense medical forms, filled with synthetic values (training "
              "data for a layout-aware extractor only)",
        homepage=HOMEPAGE,
        fields=SCORED_SETS["us-medical-forms"].fields,
        forms=(
            Form("DD-689", "dod-dd0689.pdf",
                 "32aacd097e9250e469adcbdb5b312e3de520d228f8ed3706a1ff2f9c1d3a85c3",
                 "Individual Sick Slip", DOD, "AUG 2017", DD_FILES + "dd0689.pdf", (1,),
                 "DoD, medical", "train", fill_dd689),
            Form("DD-2697", "dod-dd2697.pdf",
                 "612b9661ed8a2b1c96cc3f3eab4f0510a011643a4e112995bcddbaf7ff0bade7",
                 "Report of Medical Assessment", DOD, "FEB 95", DD_FILES + "dd2697.pdf", (1, 2),
                 "DoD, medical", "train", fill_dd2697),
        ),
    ),
    "us-application-forms-layout": FormSet(
        name="us-application-forms-layout", label="application",
        title="US federal court, Department of Defense, Peace Corps and Coast Guard application "
              "forms, filled with synthetic values (training data for a layout-aware extractor "
              "only)",
        homepage=HOMEPAGE,
        fields=SCORED_SETS["us-application-forms"].fields,
        forms=(
            Form("AO-239", "uscourts-ao239_1.pdf",
                 "0cdae0d781be15c99d327ccf015dc97d5a8d219e39c3517f2bac6098ac46a393",
                 "Application to Proceed in District Court Without Prepaying Fees or Costs "
                 "(Long Form)", COURTS, "Rev. 01/15", COURTS_FILES + "ao239_1.pdf",
                 (1, 2, 3, 4, 5), COURT_DISTRICT, "train", fill_ao239),
            Form("AO-240", "uscourts-ao240.pdf",
                 "7842bdfb86dd34f575ab12bc8636a94d82d10bcdc9f23c991e05dd7ec54e098e",
                 "Application to Proceed in District Court Without Prepaying Fees or Costs "
                 "(Short Form)", COURTS, "Rev. 07/10", COURTS_FILES + "ao240.pdf", (1, 2),
                 COURT_DISTRICT, "train", fill_ao240),
            Form("CJA-23", "uscourts-cja23.pdf",
                 "65992a84aff1022f14339f288024a1fa960d336b56df463fae8a7452625215d4",
                 "Financial Affidavit in Support of Request for Attorney, Expert, or Other Court "
                 "Services without Payment of Fee", COURTS, "Rev 3/21",
                 COURTS_FILES + "cja23.pdf", (1,), COURT_DISTRICT, "train", fill_cja23),
            Form("B-103A", "uscourts-form_b103a.pdf",
                 "0f25f8fc11c6b562c551c3efdf326672f9dc3c8f9c4ec5cb51ba38651ea6ba5b",
                 "Application for Individuals to Pay the Filing Fee in Installments (Official "
                 "Form 103A)", COURTS, "12/15", COURTS_FILES + "form_b103a.pdf", (1,),
                 COURT_BANKRUPTCY, "train", fill_b103a),
            Form("B-103B", "uscourts-form_b103b.pdf",
                 "87ff07050b06f648370a911183ae68daba982706f786d9b32211264e02586ba0",
                 "Application to Have the Chapter 7 Filing Fee Waived (Official Form 103B)",
                 COURTS, "12/15", COURTS_FILES + "form_b103b.pdf", (1, 2, 3),
                 COURT_BANKRUPTCY, "train", fill_b103b),
            Form("DD-2293", "dod-dd2293.pdf",
                 "db148c8142501a5b30f990604ec60b092dbfbcc010c28facf28aea3045ea6f47",
                 "Application for Former Spouse Payments from Retired Pay", DOD, "APR 2018",
                 DD_FILES + "dd2293.pdf", (1, 2), "DoD, claims", "train", fill_dd2293),
            Form("DD-2642", "dod-dd2642.pdf",
                 "5dddfc0c9a0237d61bde5582a5259cfc131533721e24dc86b293ac416a4d8910",
                 "TRICARE DoD/CHAMPUS Medical Claim, Patient's Request for Medical Payment", DOD,
                 "SEP 2024", DD_FILES + "dd2642.pdf", (2,), "DoD, claims", "train",
                 fill_dd2642),
            Form("PCMO-APP", "pc-pcmo-application.pdf",
                 "fca3686cc061fcdc37a759298f4e806ebfed5812892ad424d1222369365baece",
                 "Peace Corps Medical Officer Application Form", PEACE_CORPS, "May 2026",
                 PCMO_PAGE, (1, 2, 3, 4, 5), "Peace Corps", "train", fill_pcmo),
            Form("CG-719B", "uscg-cg719b.pdf",
                 "bd7edfca5d1d4312e37a1265e136dda24135f460f343dcef046fb18940ebd630",
                 "Application for Merchant Mariner Credential", USCG, "12/25", CG719B_PAGE,
                 (3, 4, 5), "Coast Guard", "train", fill_cg719b),
        ),
    ),
}

ALL_SETS: dict[str, FormSet] = {**SCORED_SETS, **LAYOUT_SETS}
