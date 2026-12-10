"""US federal blank forms filled with synthetic values (ADR 0011, slice 3).

Medical certificates and applications have no third-party dataset with usable terms, and
real ones can't be used (CLAUDE.md). US federal agencies publish blank forms for both, and
works of the US government are not protected by copyright (17 U.S.C. § 105). Each form's
text was checked for a copyright, license or trademark notice before use: none has one.

**Forms.** The blank PDFs are pinned by SHA-256 below. Several agencies' sites refuse scripted
downloads, so they are downloaded by hand from the page given for each form, into the
git-ignored `data/external/forms/`; `scripts/build_forms.py` refuses any file that doesn't
match its pin.

**Instances.** Each form is filled many times with synthetic values (names from
`ml/datasets/synthetic.py`, dates in the mm/dd/yyyy the forms ask for, fictitious 555-01xx
phone numbers, no Social Security numbers). The blank page is rendered at 200 dpi without its
form fields and the values are printed into the fields' boxes, so each instance is a clean
scan of a typed form. Only the pages someone would submit are kept (not instruction pages or
the receipt the applicant keeps). Every instance also gets values the extractor must not
take: an employer's date next to the physician's, a date of birth or of injury next to the
date of signature, an employee's name next to the patient's.

**Split.** By form family, decided before any measurement: forms of one family share a layout
and wording, so a family is held out as a whole. Medical certificates: the DOL Wage and Hour
Division's FMLA certifications and the VA's examination forms for training; the DOL Office of
Workers' Compensation Programs' reports and the DOT's commercial-driver forms for test.
Applications: SSA's SS-5, the IRS's SS-4 and W-7, OPM's retirement applications, SBA's loan
forms and CMS's Medicare Part B application for training; SSA's SSA-16, the VA's
applications, the FAA's edition of the SF-424 and USDA's FSA-2001 for test. (OPM, SBA, CMS,
SF-424 and FSA-2001 were added after model 1.3.0 had been measured, which called every
application a medical certificate; the two new test families were held out before any model
was measured on them.) The VA's forms are medical certificates in training and applications
in test, which measures whether a model learned the agency instead of the document type.
With so few forms, the classification evidence is per form, not per instance: 100 instances
of one form are 100 readings of the same layout and wording.

**Gold values** are the values printed, normalised (ISO dates, "First Last"). A field is
scored only where the form has an unambiguous place for it; otherwise it is excluded with
the reason, and any value found there counts as found without gold.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from ml.datasets.cuad import ExternalDocument, ExternalSplit
from ml.datasets.sources import Source
from ml.datasets.synthetic import CLINICS, Values

GENERATOR_VERSION = "forms-2"
DPI = 200
FORMS_DIR = "forms"
FILLED_DIR = "filled"
OCR_DIR = "ocr"
INSTANCES = {"train": 40, "test": 100}
FONT_PT = 10.0
MIN_FONT_PT = 6.0

FMLA_PAGE = "https://www.dol.gov/agencies/whd/fmla/forms"
OWCP_PAGE = "https://www.dol.gov/agencies/owcp/FECA/regs/compliance/forms"
SSA_PAGE = "https://www.ssa.gov/forms/"
PUBLIC_DOMAIN = "Public domain (work of the US government, 17 U.S.C. § 105)"
PUBLIC_DOMAIN_URL = "https://www.law.cornell.edu/uscode/text/17/105"

# (widget values by field name, gold values, values as printed, excluded field -> reason)
Filled = tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]


@dataclass(frozen=True)
class Form:
    key: str
    file: str
    sha256: str
    title: str
    agency: str
    edition: str
    page_url: str
    pages: tuple[int, ...]  # 1-based: the pages someone would submit
    family: str
    split: str
    fill: Callable[[Values], Filled] = field(repr=False, compare=False)


@dataclass(frozen=True)
class FormSet:
    name: str
    label: str
    title: str
    homepage: str
    fields: tuple[str, ...]
    forms: tuple[Form, ...]

    def split_forms(self, split: str) -> tuple[Form, ...]:
        return tuple(f for f in self.forms if f.split == split)

    @property
    def source(self) -> Source:
        """A Source record for reports: one digest over the pinned forms instead of an archive."""
        digest = hashlib.sha256("".join(f.sha256 for f in self.forms).encode()).hexdigest()
        return Source(
            name=self.name, title=self.title, url=self.homepage, sha256=digest,
            archive=FORMS_DIR, license=PUBLIC_DOMAIN, license_url=PUBLIC_DOMAIN_URL,
            license_evidence="each form's text: no copyright, license or trademark notice",
            homepage=self.homepage,
            citation="; ".join(f"{f.agency}, {f.title} ({f.key}, {f.edition})"
                               for f in self.forms),
            document_types=(self.label,))


# --- synthetic values -------------------------------------------------------------------

JOB_TITLES = ["Warehouse associate", "Accountant", "Bus driver", "Lab technician", "Teacher",
              "Customer service representative", "Electrician", "Nurse aide"]
SPECIALTIES = ["Family medicine", "Internal medicine", "Orthopedics", "Neurology",
               "Psychiatry", "Cardiology", "Occupational medicine"]
CONDITIONS = ["Fracture of the left wrist", "Lumbar disc herniation", "Pneumonia",
              "Major depressive episode", "Post-operative recovery after knee surgery"]
INJURIES = ["Slipped on a wet floor in the loading area", "Lifted a heavy box from a pallet",
            "Fell from a step ladder while stocking shelves", "Struck by a closing door"]
STATES = ["Ohio", "Oregon", "Texas", "Maine", "Iowa", "Nevada", "Vermont", "Utah"]
TOWNS = ["Springfield", "Riverton", "Fairview", "Lakewood", "Georgetown", "Milford"]


def us(d: date) -> str:
    return f"{d.month:02d}/{d.day:02d}/{d.year}"


def _names(v: Values) -> tuple[str, str]:
    first, last = v.person().split(" ", 1)
    return first, last


def _physician(v: Values) -> tuple[str, str]:
    """(gold name, name as printed): a title or degree is sometimes added."""
    name = " ".join(_names(v))
    return name, v.r.choice([name, f"{name}, MD", f"Dr. {name}", f"{name}, DO"])


def _phone(v: Values) -> str:
    return f"({v.r.randint(201, 989)}) 555-01{v.r.randint(0, 99):02d}"  # 555-0100..0199: fictitious


def _town(v: Values) -> tuple[str, str, str]:
    return v.r.choice(TOWNS), v.r.choice(STATES), f"{v.r.randint(10000, 99999)}"


def _street(v: Values) -> str:
    return f"{v.r.randint(10, 9999)} {v.r.choice(['Oak', 'Maple', 'Main', 'Cedar', 'Hill'])} " \
           f"{v.r.choice(['Street', 'Avenue', 'Road', 'Drive'])}"


def _period(v: Values) -> tuple[date, date, date]:
    """(date of signature, first and last day of incapacity)."""
    issue = v.day()
    start = issue - timedelta(days=v.r.randint(0, 10))
    return issue, start, start + timedelta(days=v.r.randint(3, 60))


def _employer(v: Values, issue: date) -> dict[str, str]:
    asked = issue - timedelta(days=v.r.randint(3, 14))
    return {"Employer name": v.company(), "Date": us(asked),
            "The medical certification must be returned by": us(asked + timedelta(days=15))}


def _provider(v: Values, printed: str, keys: tuple[str, str, str]) -> dict[str, str]:
    town, state, zip_code = _town(v)
    return {keys[0]: printed,
            keys[1]: f"{v.r.choice(CLINICS)}, {_street(v)}, {town}, {state} {zip_code}",
            keys[2]: v.r.choice(SPECIALTIES)}


NOT_ON_FORM = "no place for it on the form"


def fill_wh380e(v: Values) -> Filled:
    first, last = _names(v)
    patient = f"{first} {last}"
    doctor, doctor_printed = _physician(v)
    issue, start, end = _period(v)
    widgets = {
        "Employee name First": first, "Employee name Last": last, **_employer(v, issue),
        "4 Employees job title": v.r.choice(JOB_TITLES), "Employee Name": patient,
        **_provider(v, doctor_printed, ("Health Care Providers name Print",
                                        "Health Care Providers business address",
                                        "Type of practice  Medical specialty")),
        "Telephone": _phone(v),
        "1 State the approximate date the condition started or will start":
            us(start - timedelta(days=v.r.randint(0, 30))),
        "consecutive full calendar days from": us(start), "mmddyyyy to_2": us(end),
        "Date_2": us(issue),
    }
    gold = {"patient_name": patient, "physician_name": doctor, "issue_date": issue.isoformat(),
            "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat()}
    printed = {"patient_name": patient, "physician_name": doctor, "issue_date": us(issue),
               "incapacity_from": us(start), "incapacity_to": us(end)}
    return widgets, gold, printed, {}


def fill_wh380f(v: Values) -> Filled:
    first, last = _names(v)
    employee = f"{first} {last}"
    patient = f"{_names(v)[0]} {last}"  # a family member: often the same last name
    doctor, doctor_printed = _physician(v)
    issue, start, end = _period(v)
    care = issue + timedelta(days=v.r.randint(0, 5))
    widgets = {
        "Employee name First": first, "Employee name Last": last, **_employer(v, issue),
        "Name of the family member for whom you will provide care": patient,
        "Employee Name": employee, "From": us(care),
        "to": us(care + timedelta(days=v.r.randint(5, 60))),
        "Date_2": us(issue - timedelta(days=v.r.randint(1, 5))),  # the employee's signature
        **_provider(v, doctor_printed, ("Health Care Providers name Print",
                                        "Health Care Providers business address",
                                        "Type of practice  Medical specialty")),
        "Telephone": _phone(v), "1 Patients Name": patient,
        "2 State the approximate date the condition started or will start":
            us(start - timedelta(days=v.r.randint(0, 30))),
        "consecutive full calendar days from": us(start), "mmddyyyy to_2": us(end),
        "Date_3": us(issue),
    }
    gold = {"patient_name": patient, "physician_name": doctor, "issue_date": issue.isoformat(),
            "incapacity_from": start.isoformat(), "incapacity_to": end.isoformat()}
    printed = {"patient_name": patient, "physician_name": doctor, "issue_date": us(issue),
               "incapacity_from": us(start), "incapacity_to": us(end)}
    return widgets, gold, printed, {}


def fill_wh385(v: Values) -> Filled:
    first, last = _names(v)
    employee = f"{first} {last}"
    patient = f"{_names(v)[0]} {last}"
    doctor, doctor_printed = _physician(v)
    issue, start, end = _period(v)
    asked = issue - timedelta(days=v.r.randint(3, 14))
    widgets = {
        "1 Employee name": employee, "2 Employer name": v.company(), "Date": us(asked),
        "3 This certification must be returned by": us(asked + timedelta(days=15)),
        "1 Name of the current servicemember for whom employee is requesting leave": patient,
        **_provider(v, doctor_printed, ("Health Care Providers Name Print",
                                        "Health Care Providers business address",
                                        "Type of practiceMedical specialty")),
        "Patients Name": patient,
        "List the approximate date condition started or will start":
            us(start - timedelta(days=v.r.randint(0, 30))),
        "treatment and recovery Provide your best estimate of the beginning date": us(start),
        "end date": us(end), "Date_2": us(issue),
    }
    gold = {"patient_name": patient, "physician_name": doctor, "issue_date": issue.isoformat()}
    printed = {"patient_name": patient, "physician_name": doctor, "issue_date": us(issue)}
    why = "the form gives a period of treatment and recovery, not of incapacity for work"
    return widgets, gold, printed, {"incapacity_from": why, "incapacity_to": why}


CA17 = "form1[0].Page1[0].SideA[0]."
CA17B = "form1[0].Page1[0].SideB[0]."
CA17P2 = "form1[0].Page2[0].PhysicianAddress[0]."


def fill_ca17(v: Values) -> Filled:
    first, last = _names(v)
    issue = v.day()
    injury = issue - timedelta(days=v.r.randint(1, 40))
    town, _, zip_code = _town(v)
    widgets = {
        CA17 + "EmployeeName1[0].LastName[0]": last, CA17 + "EmployeeName1[0].FirstName[0]": first,
        CA17 + "DateofInjury2[0].DateOfInjury[0]": us(injury),
        CA17B + "Diagnosis10[0].DiagnosisDescription[0]": v.r.choice(CONDITIONS),
        CA17B + "Examination15[0].DateOfExamination15[0]": us(issue),
        CA17B + "NextAppt16[0].DateOfNextAppt16[0]": us(issue + timedelta(days=v.r.randint(7, 30))),
        CA17B + "Specialty17[0].SpecialtyField[0]": v.r.choice(SPECIALTIES),
        CA17B + "Signature19_20[0].DateOfSignature[0]": us(issue),
        CA17B + "ResumeWork[0].ResumeWorkDate[0]": us(issue + timedelta(days=v.r.randint(3, 45))),
        CA17P2 + "Street[0]": v.r.choice(CLINICS), CA17P2 + "Street[1]": _street(v),
        CA17P2 + "City[0]": town, CA17P2 + "ZIP[0]": zip_code,
    }
    gold = {"patient_name": f"{first} {last}", "issue_date": issue.isoformat()}
    printed = {"issue_date": us(issue)}  # the name is printed last name first, in two boxes
    why = "the form reports work restrictions and a return date, not a period of incapacity"
    return widgets, gold, printed, {"physician_name": "the form has a signature, no printed name",
                                    "incapacity_from": why, "incapacity_to": why}


CA20 = "form1[0].page1[0]."


def fill_ca20(v: Values) -> Filled:
    first, last = _names(v)
    doctor, doctor_printed = _physician(v)
    issue, start, end = _period(v)
    town, _, zip_code = _town(v)
    widgets = {
        CA20 + "patientsname[0]": f"{last}, {first}",
        CA20 + "dateofinitialtreatment[0]": us(start - timedelta(days=v.r.randint(0, 20))),
        CA20 + "dateofthisexam[0]": us(issue),
        CA20 + "Howdidpatientsinjuryoccur[0]": v.r.choice(INJURIES),
        CA20 + "datedisabilitycommenced[0]": us(start),
        CA20 + "dateanticipatedreturn[0]": us(end + timedelta(days=1)),
        CA20 + "Physiciansignature1date[0]": us(issue),
        CA20 + "physicianname[0]": doctor_printed, CA20 + "physiciancity[0]": town,
        CA20 + "physicianzip[0]": zip_code,
    }
    gold = {"patient_name": f"{first} {last}", "physician_name": doctor,
            "issue_date": issue.isoformat(), "incapacity_from": start.isoformat()}
    printed = {"physician_name": doctor, "issue_date": us(issue), "incapacity_from": us(start)}
    return widgets, gold, printed, {
        "incapacity_to": "the form gives the date of return to work, not the last day of "
                         "incapacity"}


SS5 = "topmostSubform[0].Page5[0]."
NO_NUMBER = "the form has no application number"


def fill_ss5(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    born = v.day(date(1940, 1, 1), date(2008, 12, 31))
    town, state, _ = _town(v)
    widgets = {
        SS5 + "P5_firstname_FLD[0]": first, SS5 + "P5_LastName_FLD[0]": last,
        SS5 + "P5_cityofbirth_FLD[0]": town, SS5 + "P5_stateatbirth_FLD[0]": state,
        SS5 + "P5_4dateofbirth_Date[0]": us(born),
        SS5 + "P5_mothersfirstname_FLD[0]": _names(v)[0], SS5 + "P5_motherslastname_FLD[0]": last,
        SS5 + "P5_fathersfirstname_FLD[0]": _names(v)[0], SS5 + "P5_fatherslastname_FLD[0]": last,
        SS5 + "P5_14date_Date[0]": us(signed),
    }
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    printed = {"application_date": us(signed)}  # first and last name are in separate boxes
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "a Social Security card is not in AURORA's list of services"}


SSA16 = "topmostSubform[0]."


def fill_ssa16(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    signed = v.day()
    born = v.day(date(1960, 1, 1), date(2000, 12, 31))
    town, state, zip_code = _town(v)
    widgets = {
        SSA16 + "Page1[0].N1FLD_FLD[0]": name, SSA16 + "Page1[0].N4A_FLD[0]": us(born),
        SSA16 + "Page1[0].N4B_FLD[0]": f"{town}, {state}",
        SSA16 + "Page1[0].N8_FLD[0]": us(signed - timedelta(days=v.r.randint(30, 400))),
        SSA16 + "Page5[0].Date_FLD[0]": us(signed), SSA16 + "Page5[0].Telephone_FLD[0]": _phone(v),
        SSA16 + "Page5[0].ApplicantsAddressFLD[0]": _street(v),
        SSA16 + "Page5[0].City_FLD[0]": f"{town}, {state}", SSA16 + "Page5[0].ZIP_FLD[0]": zip_code,
    }
    gold = {"applicant_name": name, "application_date": signed.isoformat()}
    printed = {"applicant_name": name, "application_date": us(signed)}
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "disability insurance benefits are not in AURORA's list of services"}


def _boxes(d: date) -> tuple[str, str, str]:
    """A date for forms that ask for it in three boxes: month, day, year."""
    return f"{d.month:02d}", f"{d.day:02d}", f"{d.year}"


HANDWRITTEN = "the date of signature has no field: it is written by hand"
BUSINESSES = [("Bakery", "Baked goods sold at retail"), ("Cleaning", "Office cleaning services"),
              ("Repair", "Bicycle repair and parts"), ("Catering", "Catering for small events"),
              ("Retail", "Used books and stationery")]
BIRTHPLACES = [("Mexico", "Monterrey"), ("India", "Pune"), ("Germany", "Leipzig"),
               ("Brazil", "Recife"), ("Philippines", "Cebu City"), ("Nigeria", "Ibadan")]
SS4 = "topmostSubform[0].Page1[0]."


def fill_ss4(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"  # a sole proprietor: the legal name is the owner's
    town, state, zip_code = _town(v)
    kind, line17 = v.r.choice(BUSINESSES)
    widgets = {
        SS4 + "f1_2[0]": name, SS4 + "f1_3[0]": v.company(),
        SS4 + "Line4ReadOrder[0].f1_5[0]": _street(v),
        SS4 + "Line4ReadOrder[0].f1_6[0]": f"{town}, {state} {zip_code}",
        SS4 + "f1_9[0]": f"{town} County, {state}", SS4 + "f1_11[0]": name,
        SS4 + "f1_24[0]": kind,
        SS4 + "f1_31[0]": us(v.day() - timedelta(days=v.r.randint(0, 90))),  # business started
        SS4 + "f1_32[0]": "December", SS4 + "f1_33[0]": "0", SS4 + "f1_34[0]": "0",
        SS4 + "f1_35[0]": str(v.r.randint(1, 9)), SS4 + "f1_38[0]": line17,
        SS4 + "f1_44[0]": f"{name}, Owner", SS4 + "f1_45[0]": _phone(v),
    }
    gold = {"applicant_name": name}
    return widgets, gold, {"applicant_name": name}, {
        "application_number": NO_NUMBER, "application_date": HANDWRITTEN,
        "service_requested": "an employer identification number is not in AURORA's list of "
                             "services"}


W7 = "topmostSubform[0].Page1[0]."


def fill_w7(v: Values) -> Filled:
    first, last = _names(v)
    town, state, zip_code = _town(v)
    country, city = v.r.choice(BIRTHPLACES)
    widgets = {
        W7 + "f1_07[0]": first, W7 + "f1_09[0]": last, W7 + "f1_13[0]": _street(v),
        W7 + "f1_14[0]": f"{town}, {state} {zip_code}, USA", W7 + "f1_18[0]": country,
        W7 + "f1_19[0]": city, W7 + "f1_20[0]": country, W7 + "f1_37[0]": v.company(),
        W7 + "f1_38[0]": f"{town}, {state}", W7 + "f1_40[0]": _phone(v),
    }
    if v.r.random() < 0.5:  # a parent signs for a minor: another name, printed in one piece
        widgets[W7 + "f1_41[0]"] = f"{_names(v)[0]} {last}"
    gold = {"applicant_name": f"{first} {last}"}
    return widgets, gold, {}, {  # first and last name are in separate boxes
        "application_number": NO_NUMBER, "application_date": HANDWRITTEN,
        "service_requested": "an individual taxpayer identification number is not in AURORA's "
                             "list of services"}


EZ = "F[0]."


def fill_1010ez(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    born = v.day(date(1945, 1, 1), date(2000, 12, 31))
    entry = v.day(date(1965, 1, 1), date(2015, 12, 31))
    town, state, zip_code = _town(v)
    listed = f"{last}, {first}"
    widgets = {
        EZ + "P4[0].LastFirstMiddle[0]": listed, EZ + "P4[0].DOB[0]": us(born),
        EZ + "P4[0].PlaceOfBirth[0]": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}",
        EZ + "P4[0].MailingAddress_Street[0]": _street(v), EZ + "P4[0].MailingAddress_City[0]": town,
        EZ + "P4[0].MailingAddress_State[0]": state, EZ + "P4[0].MailingAddress_ZipCode[0]": zip_code,
        EZ + "P4[0].HOMEPhone[0]": _phone(v),
        EZ + "P4[0].NextOfKinName[0]": f"{_names(v)[0]} {last}",
        EZ + "P4[0].NextOfKinRelationship[0]": v.r.choice(["Spouse", "Daughter", "Son", "Sister"]),
        EZ + "P4[0].EmergencyContactName[0]": v.person(),
        EZ + "P4[0].LASTENTRYDATE[0]": us(entry),
        EZ + "P4[0].LASTDISCHARGEDATE[0]": us(entry + timedelta(days=v.r.randint(700, 7000))),
        EZ + "P4[0].DischargeType[0]": "Honorable",
        EZ + "P5[0].LastFirstMiddle[0]": listed, EZ + "P6[0].LastFirstMiddle[0]": listed,
        EZ + "P6[0].CompanyName[0]": v.company(), EZ + "P6[0].DateSigned[0]": us(signed),
    }
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    printed = {"application_date": us(signed)}  # the name is printed last name first
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "VA health care is not in AURORA's list of services"}


VA526 = "F[0]."


def fill_526ez(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    born = v.day(date(1950, 1, 1), date(2002, 12, 31))
    entry = v.day(date(1970, 1, 1), date(2018, 12, 31))
    began = signed - timedelta(days=v.r.randint(60, 2000))
    town, state, zip_code = _town(v)
    area, rest = _phone(v)[1:].split(") ")
    p10, p11, p12, p13 = (VA526 + "Page_10[0].", VA526 + "#subform[10].", VA526 + "#subform[11].",
                          VA526 + "#subform[12].")
    bm, bd, by = _boxes(born)
    em, ed, ey = _boxes(entry)
    sm, sd, sy = _boxes(signed)
    widgets = {
        p10 + "Veteran_Service_Member_First_Name[0]": first,
        p10 + "Veteran_Service_Member_Last_Name[0]": last,
        p10 + "Date_Of_Birth_Month[0]": bm, p10 + "Date_Of_Birth_Day[0]": bd,
        p10 + "Date_Of_Birth_Year[0]": by,
        p10 + "CurrentMailingAddress_NumberAndStreet[0]": _street(v),
        p10 + "CurrentMailingAddress_City[0]": town,
        p10 + "CurrentMailingAddress_StateOrProvince[0]": state,
        p10 + "CurrentMailingAddress_ZIPOrPostalCode_FirstFiveNumbers[0]": zip_code,
        p10 + "Daytime_Phone_Number_Area_Code[0]": area,
        p10 + "Telephone_Middle_Three_Numbers[0]": rest.split("-")[0],
        p10 + "Telephone_Last_Four_Numbers[0]": rest.split("-")[1],
        p11 + "CURRENTDISABILITY[0]": v.r.choice(CONDITIONS)[:28],
        p11 + "Date_Disability_Began_Or_Worsened[0]": us(began),
        p12 + "EntryDate_Month[0]": em, p12 + "MostRecentActiveServiceEntryDate_Day[0]": ed,
        p12 + "EntryDate_Year[0]": ey,
        p13 + "Date_Signed_Month[0]": sm, p13 + "Date_Signed_Day[0]": sd,
        p13 + "Date_Signed_Year[0]": sy,
    }
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    return widgets, gold, {}, {  # name and date are both in separate boxes
        "application_number": NO_NUMBER,
        "service_requested": "disability compensation is not in AURORA's list of services"}


VA2680 = "form1[0]."
NOT_A_PERIOD = "the form gives no period of incapacity"


def fill_2680(v: Values) -> Filled:
    first, last = _names(v)
    doctor, doctor_printed = _physician(v)
    issue = v.day()
    exam = issue - timedelta(days=v.r.randint(0, 7))
    claimed = exam - timedelta(days=v.r.randint(5, 60))  # the claimant signs Section V first
    born = v.day(date(1935, 1, 1), date(1990, 12, 31))
    town, state, zip_code = _town(v)
    p1, p2, p4 = VA2680 + "Page1[0].", VA2680 + "Page2[0].", VA2680 + "#subform[3]."
    bm, bd, by = _boxes(born)
    cm, cd, cy = _boxes(claimed)
    xm, xd, xy = _boxes(exam)
    im, idd, iy = _boxes(issue)
    widgets = {
        p1 + "Veteran_Beneficiarys_FirstName[0]": first, p1 + "LastName[0]": last,
        p1 + "Veterans_DOB_Month[0]": bm, p1 + "Veterans_DOB_Day[0]": bd,
        p1 + "Veterans_DOB_Year[0]": by,
        p1 + "Claimants_FirstName[0]": _names(v)[0], p1 + "Claimants_LastName[0]": last,
        p2 + "DATE_SIGNED_Month[0]": cm, p2 + "DATE_SIGNED_Day[0]": cd, p2 + "DATE_SIGNED_Year[0]": cy,
        p2 + "DATE_OF_EXAMINATION_Month[0]": xm, p2 + "DATE_OF_EXAMINATION_Day[0]": xd,
        p2 + "DATE_OF_EXAMINATION_Year[0]": xy, p2 + "COMPLETE_DIAGNOSIS[0]": v.r.choice(CONDITIONS),
        p4 + "PRINTED_NAME_OF_EXAMINER[0]": doctor_printed,
        p4 + "TITLE_OF_EXAMINER[0]": v.r.choice(["Physician", "Staff physician"]),
        p4 + "Date_Signed_Month[0]": im, p4 + "Date_Signed_Day[0]": idd, p4 + "Date_Signed_Year[0]": iy,
        p4 + "NAME_OF_MEDICAL_FACILITY[0]": v.r.choice(CLINICS),
        p4 + "ASSRESS_OF_MEDICAL_FACILITY[0]": f"{_street(v)}, {town}, {state} {zip_code}",
    }
    gold = {"patient_name": f"{first} {last}", "physician_name": doctor,
            "issue_date": issue.isoformat()}
    printed = {"physician_name": doctor}  # names and dates are in separate boxes
    return widgets, gold, printed, {"incapacity_from": NOT_A_PERIOD, "incapacity_to": NOT_A_PERIOD}


def _dbq(name: str, exam: str, examiner: dict[str, str], claimed: str | None = None,
         diagnosed: str | None = None) -> Callable[[Values], Filled]:
    """A VA Disability Benefits Questionnaire: one template, its own field names per form."""

    def fill(v: Values) -> Filled:
        patient = v.person()
        doctor, doctor_printed = _physician(v)
        examined = v.day()
        issue = examined + timedelta(days=v.r.randint(0, 10))
        town, state, zip_code = _town(v)
        widgets = {
            name: patient, exam: us(examined),
            examiner["name"]: doctor_printed, examiner["specialty"]: v.r.choice(SPECIALTIES),
            examiner["date"]: us(issue), examiner["phone"]: _phone(v),
            examiner["address"]: f"{v.r.choice(CLINICS)}, {_street(v)}, {town}, {state} {zip_code}",
        }
        if claimed:
            widgets[claimed] = v.r.choice(CONDITIONS)
        if diagnosed:
            widgets[diagnosed] = us(examined - timedelta(days=v.r.randint(200, 5000)))
        gold = {"patient_name": patient, "physician_name": doctor, "issue_date": issue.isoformat()}
        printed = {"patient_name": patient, "physician_name": doctor, "issue_date": us(issue)}
        why = "the questionnaire reports findings, not a period of incapacity"
        return widgets, gold, printed, {"incapacity_from": why, "incapacity_to": why}

    return fill


def _examiner(prefix: str, numbers: tuple[int, int, int, int, int], tag: str) -> dict[str, str]:
    """The examiner's certification block of a questionnaire (its field names are numbered)."""
    n, s, d, ph, a = numbers
    return {"name": f"{prefix}{n}_{tag}BEXAMINERSPRINTEDNAMEANDTITLEEGMDDODDSDMDPHDPSYD",
            "specialty": f"{prefix}{s}_{tag}CEXAMINERSAREAOFPRACTICESPECIALTYEGCARDIOLOGYORT",
            "date": f"{prefix}{d}_{tag}DDATESIGNED",
            "phone": f"{prefix}{ph}_{tag}EEXAMINERSPHONEFAXNUMBERS",
            "address": f"{prefix}{a}_{tag}HEXAMINERSADDRESS"}


BACK = "PUBLICDBQMUSCBACKTHORACOLUMBARSPINE_"
HAND = "PUBLICDBQMUSCHANDANDFINGER_"
fill_dbq_back = _dbq(BACK + "731_NAMEOFPATIENTVETERAN", BACK + "733_DATEOFEXAMINATION",
                     _examiner(BACK, (724, 725, 726, 727, 730), "18"),
                     claimed=BACK + "28_1ALISTTHECLAIMEDCONDITIONSTHATPERTAINTOTHISQUESTIO")
fill_dbq_hand = _dbq(HAND + "1338_NAMEOFPATIENTVETERAN", HAND + "1340_DATEOFEXAMINATION",
                     _examiner(HAND, (1354, 1355, 1356, 1357, 1360), "12"),
                     claimed=HAND + "23_1ALISTTHECLAIMEDCONDITIONSTHATPERTAINTOTHISQUESTIO")
fill_dbq_diabetes = _dbq(
    "CO_34_TI_0_NAMEOFPATIENTVETERAN", "CO_34_TI_2_DATEOFEXAMINATION",
    {"name": "CO_36_TI_2_8BEXAMINERSPRINTEDNAMEANDTITLEEGMDDODDSDMDPHDPSYDN",
     "specialty": "CO_36_TI_3_8CEXAMINERSAREAOFPRACTICESPECIALTYEGCARDIOLOGYORTH",
     "date": "CO_36_TI_4_8DDATESIGNED", "phone": "CO_36_TI_5_8EEXAMINERSPHONEFAXNUMBERS",
     "address": "CO_36_TI_8_8HEXAMINERSADDRESS"},
    diagnosed="TI_54_ISTHEREANOFFICIALDIAGNOSISOFDIABETESMELLITUSTYPEII_YES_DATEOFDIAGNOSIS")

FITNESS = "a fitness-to-drive certification, not a period of incapacity"


def fill_mcsa5875(v: Values) -> Filled:
    first, last = _names(v)
    doctor, doctor_printed = _physician(v)
    issue = v.day()
    born = v.day(date(1955, 1, 1), date(2003, 12, 31))
    town, state, _ = _town(v)
    mtown, mstate, mzip = _town(v)
    widgets = {"driverLast": last, "driverFirst": first, "driverDOB": us(born),
               "driverAddress": _street(v), "driverCity": town, "driverState": state,
               "driverPhone": _phone(v),
               "signatureDate": us(issue - timedelta(days=v.r.randint(0, 3))),  # the driver's
               "pulseMeasure": str(v.r.randint(58, 92)), "sitSys": str(v.r.randint(110, 138)),
               "sitDias": str(v.r.randint(68, 88)),
               "examName": doctor_printed, "medicalAddress": _street(v), "medicalCity": mtown,
               "medicalState": mstate, "medicalZip": mzip, "medicalPhone": _phone(v),
               "certDate": us(issue),
               "expireDate": us(issue + timedelta(days=365 * v.r.choice([1, 2])))}
    for page in (2, 3, 4):
        widgets |= {f"driverLast{page}": last, f"driverFirst{page}": first,
                    f"dateBirth{page}": us(born), f"examDate{page}": us(issue)}
    gold = {"patient_name": f"{first} {last}", "physician_name": doctor,
            "issue_date": issue.isoformat()}
    printed = {"physician_name": doctor, "issue_date": us(issue)}  # the name is in two boxes
    return widgets, gold, printed, {"incapacity_from": FITNESS, "incapacity_to": FITNESS}


def fill_mcsa5876(v: Values) -> Filled:
    first, last = _names(v)
    doctor, doctor_printed = _physician(v)
    issue = v.day()
    town, state, zip_code = _town(v)
    widgets = {"cmvLast": last, "cmvFirst": first, "examDate": us(issue),
               "expDate": us(issue + timedelta(days=365 * v.r.choice([1, 2]))),
               "examPhone": _phone(v), "examName": doctor_printed, "cmvStreet": _street(v),
               "cmvCity": town, "cmvState": state, "cmvZip": zip_code}
    gold = {"patient_name": f"{first} {last}", "physician_name": doctor,
            "issue_date": issue.isoformat()}
    printed = {"physician_name": doctor, "issue_date": us(issue)}  # the name is in two boxes
    return widgets, gold, printed, {"incapacity_from": FITNESS, "incapacity_to": FITNESS}



# --- applications from further agencies (added for the second application attempt) ------

FEDERAL_EMPLOYERS = ["Department of the Interior, Bureau of Land Management",
                     "Department of Agriculture, Forest Service",
                     "Department of Commerce, National Weather Service",
                     "Department of Health and Human Services, Indian Health Service",
                     "Department of Transportation, Federal Highway Administration"]
LOAN_USES = ["Purchase of equipment", "Working capital", "Purchase of inventory",
             "Renovation of business premises"]
FARM_USES = ["Purchase of livestock", "Purchase of farm machinery", "Annual operating expenses",
             "Purchase of seed and fertilizer"]
NOT_A_PERSON = ("the applicant is an organization, named by its legal name; the people on the "
                "form are its contact and its authorized representative")


def _opm(v: Values, phone: dict[str, str], service: str) -> Filled:
    """SF 3107 and SF 2801 share their layout and field names."""
    first, last = _names(v)
    signed = v.day()
    born = v.day(date(1955, 1, 1), date(1968, 12, 31))
    town, state, zip_code = _town(v)
    widgets = {
        "Name": f"{last}, {first}", "Address": _street(v), "Address line 2": f"{town}, {state}",
        "Address line 3": zip_code, "time to call": v.r.choice(["Mornings", "Afternoons"]),
        "DOB": us(born), "dept": v.r.choice(FEDERAL_EMPLOYERS),
        "sep date": us(signed + timedelta(days=v.r.randint(14, 90))),
        "title": v.r.choice(JOB_TITLES), "financial inst name": f"{town} Federal Credit Union",
        "date signed I": us(signed), **phone,
    }
    if v.r.random() < 0.6:  # married: the spouse's name and two more dates
        widgets |= {"Spouse's Name": f"{last}, {_names(v)[0]}",
                    "Spouse's DOB": us(v.day(date(1955, 1, 1), date(1975, 12, 31))),
                    "Place of marriage": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}",
                    "marriage date": us(v.day(date(1978, 1, 1), date(2005, 12, 31)))}
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    printed = {"application_date": us(signed)}  # the name is printed last name first
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": f"{service} is not in AURORA's list of services"}


def fill_sf3107(v: Values) -> Filled:
    return _opm(v, {"phone number": _phone(v)}, "a FERS retirement annuity")


def fill_sf2801(v: Values) -> Filled:
    area, rest = _phone(v)[1:].split(") ")
    return _opm(v, {"area code": area, "phone number": rest}, "a CSRS retirement annuity")


def _split_phone(v: Values) -> tuple[str, str, str]:
    area, rest = _phone(v)[1:].split(") ")
    middle, last4 = rest.split("-")
    return area, middle, last4


def fill_sba5c(v: Values) -> Filled:
    first, last = _names(v)
    signed = v.day()
    born = v.day(date(1945, 1, 1), date(2000, 12, 31))
    town, state, zip_code = _town(v)
    street = _street(v)
    bm, bd, by = _boxes(born)
    sm, sd, sy = _boxes(signed)
    area, middle, last4 = _split_phone(v)
    number = f"{state[:2].upper()}{v.r.randint(10000, 99999)}"  # the disaster's number
    widgets = {
        **{f"Which disaster event affected you? Disaster Number (e.g. TX-01234) - Character "
           f"{i + 1} of 7": c for i, c in enumerate(number)},
        "What is the address for the home impacted by this disaster? ADDRESS LINE 1": street,
        "CITY 1": town, "STATE": state[:2].upper(), "ZIP CODE 2": zip_code,
        "NAME OF HOMEOWNERS OR RENTERS INSURANCE COMPANY": f"{v.company()} Insurance",
        "FIRST NAME": first, "LAST NAME": last, "MONTH": bm, "DAY": bd, "YEAR": by,
        "Primary Applicant - What is your primary phone number? Enter area code": area,
        "Primary Applicant - What is your primary phone number? Enter next 3 digits": middle,
        "Primary Applicant - What is your primary phone number? Enter last 4 digits": last4,
        "ADDRESS LINE 1_2": street, "CITY_2": town, "STATE_2": state[:2].upper(),
        "ZIP CODE_2": zip_code,
        "ANNUAL INCOME  SINGLE INDIVIDUAL": f"{v.r.randint(28, 140)},000",
        "NUMBER OF DEPENDENTS  SINGLE INDIVIDUAL": str(v.r.randint(0, 4)),
        "MONTH_3": sm, "DAY_3": sd, "YEAR_3": sy,
    }
    if v.r.random() < 0.5:  # a joint applicant: another name and date of birth, signing too
        jm, jd, jy = _boxes(v.day(date(1945, 1, 1), date(2000, 12, 31)))
        widgets |= {"FIRST NAME_2": _names(v)[0], "LAST NAME_2": last, "MONTH_2": jm,
                    "DAY_2": jd, "YEAR_2": jy, "MONTH_4": sm, "DAY_4": sd, "YEAR_4": sy}
    gold = {"applicant_name": f"{first} {last}", "application_date": signed.isoformat()}
    return widgets, gold, {}, {  # name and date are both in separate boxes
        "application_number": "the form has no application number (the disaster number is "
                              "the disaster's)",
        "service_requested": "a disaster home loan is not in AURORA's list of services"}


SBA1919 = "form1[0].Page1[0]."


def fill_sba1919(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"  # a sole proprietorship: the legal name is the owner's
    signed = v.day()
    born = v.day(date(1950, 1, 1), date(2000, 12, 31))
    town, state, zip_code = _town(v)
    address = f"{_street(v)}, {town}, {state} {zip_code}"
    p2, p5, p6, p8 = (SBA1919 + "P2[0].ApplicantDetails[0].", SBA1919 + "P5[0].SecISignature"
                      "Details[0].", SBA1919 + "P6[0].IndOwnerDetails[0].",
                      SBA1919 + "P8[0].SecIISignatureDetails[0].")
    owner = SBA1919 + "P2[0].OwnershipofApp[0].Row1[0]."
    widgets = {
        p2 + "AppBusLegalName[0].appBusLegalName[0]": name,
        p2 + "DBAOrTradeName[0].dbaOrTradeName[0]": v.company(),
        p2 + "PrimaryBusInformation[0].Row2[0].primaryBusAddress[0]": address,
        p2 + "PrimaryBusInformation[0].Row2[0].primaryBusPhone[0]": _phone(v),
        p2 + "ProjectInformation[0].Row2[0].brokerAddress[0]": name,
        p2 + "LoanRequest[0].tangibleNetWorth[0]": f"{v.r.randint(2, 35) * 10},000",
        p2 + "LoanRequest[0].numofEmp[0]": str(v.r.randint(1, 12)),
        p2 + "PurposeofLoan[0].purposeofLoan1[0]": v.r.choice(LOAN_USES),
        owner + "ownerLegalName[0]": name, owner + "title[0]": "Owner", owner + "owned[0]": "100",
        p5 + "date[0]": us(signed), p5 + "printName[0]": name, p5 + "title[0]": "Owner",
        p6 + "indOwnerFullLegalName[0]": name, p6 + "dob[0]": us(born),
        p6 + "placeofBirth[0]": f"{v.r.choice(TOWNS)}, {v.r.choice(STATES)}, USA",
        p6 + "homeAddress[0]": address, p6 + "homePhone[0]": _phone(v),
        p6 + "ownership[0]": "100", p6 + "appLegalName[0]": name,
        p8 + "date[0]": us(signed), p8 + "printNameTitle[0]": f"{name}, Owner",
    }
    gold = {"applicant_name": name, "application_date": signed.isoformat()}
    printed = {"applicant_name": name, "application_date": us(signed)}
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "an SBA 7(a) business loan is not in AURORA's list of services"}


def fill_cms40b(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    signed = v.day()
    town, state, zip_code = _town(v)
    area, middle, last4 = _split_phone(v)
    sm, sd, sy = _boxes(signed)
    widgets = {"1-2": name, "1-3-1": _street(v), "1-3-2": town, "1-3-3": state[:2].upper(),
               "1-3-4": zip_code, "1-4-1": area, "1-4-2": middle, "1-4-3": last4,
               "2-3-2-1": sm, "2-3-2-2": sd, "2-3-2-3": sy}
    if v.r.random() < 0.6:  # employer coverage ended: a month and year on either side
        start = v.day(date(1995, 1, 1), date(2018, 12, 31))
        end = signed - timedelta(days=v.r.randint(10, 200))
        widgets |= {"1-2-3-1": f"{start.month:02d}", "1-2-3-2": f"{start.year}",
                    "1-2-3-3": f"{end.month:02d}", "1-2-3-4": f"{end.year}"}
    if v.r.random() < 0.5:  # a witness signs too: another name and the same date
        widgets |= {"2-3-3": v.person(), "2-5-1": sm, "2-5-2": sd, "2-5-3": sy}
    gold = {"applicant_name": name, "application_date": signed.isoformat()}
    printed = {"applicant_name": name}  # the date is in three boxes
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "Medicare Part B is not in AURORA's list of services"}


def fill_sf424(v: Values) -> Filled:
    signed = v.day()
    town, state, zip_code = _town(v)
    contact, signer = _names(v), _names(v)
    start = signed + timedelta(days=v.r.randint(30, 180))
    widgets = {
        "LegalName": v.r.choice([f"City of {town}", f"{town} Regional Airport Authority",
                                 f"{town} County"]),
        "Street1": _street(v), "City": town, "County": f"{town} County", "State": state[:2].upper(),
        "Province": "USA", "ZIPcode": zip_code, "DeptName": "Public Works",
        "DivName": "Airport Division", "POCFirstName": contact[0], "POCLastName": contact[1],
        "POCTitle": "Airport Manager", "POCphone": _phone(v),
        "ApplicantType1": v.r.choice(["C. City or Township Government",
                                      "B. County Government"]),
        "FedAgencyName": "Federal Aviation Administration",
        "TitleDescript": v.r.choice(["Rehabilitate runway 4/22", "Construct taxiway B",
                                     "Acquire aircraft rescue and firefighting vehicle"]),
        "ProjStartDate": us(start),
        "ProjEndDate": us(start + timedelta(days=v.r.randint(120, 720))),
        "FundFedShare": f"{v.r.randint(200, 4000)},000",
        "AuthRepFirstName": signer[0], "AuthRepLastName": signer[1],
        "AuthRepTitle": v.r.choice(["Mayor", "Airport Director", "County Administrator"]),
        "AuthRepPhoneNum": _phone(v), "AuthRepSignDate": us(signed),
    }
    gold = {"application_date": signed.isoformat()}
    return widgets, gold, {"application_date": us(signed)}, {
        "applicant_name": NOT_A_PERSON, "application_number": NO_NUMBER,
        "service_requested": "a federal airport grant is not in AURORA's list of services"}


FSA = "form1[0].#subform["


def fill_fsa2001(v: Values) -> Filled:
    first, last = _names(v)
    name = f"{first} {last}"
    signed = v.day()
    born = v.day(date(1950, 1, 1), date(2002, 12, 31))
    town, state, zip_code = _town(v)
    a, b, f = FSA + "2].PartA[0].", FSA + "2].PartB[0].", FSA + "12].PartE[0]."
    sign = FSA + "39].PartJ2[0]."
    widgets = {
        a + "ExactFullLegalName1[0]": name, a + "StreetAddress2A[0]": _street(v),
        a + "City2B[0]": town, a + "State2C[0]": state[:2].upper(), a + "Zio2D[0]": zip_code,
        a + "PhoneNumber3[0]": _phone(v), b + "Birthday2[0]": us(born),
        b + "County3[0]": f"{town} County",
        f + "Number1AE[0]": "1", f + "TextField19[0]": v.r.choice(FARM_USES),
        f + "AmountRequestedE1BE[0]": f"{v.r.randint(15, 300)},000",
        FSA + "12].PartF[0].yearstarted[0]": str(v.r.randint(1985, 2022)),
        sign + "p10-2_printedName[0]": name, sign + "p10-3_date[0]": us(signed),
    }
    initials = f"{first[0]}{last[0]}"
    for page, field_name in (("2].Page1Footer[0].", "DateField1[0]"),
                             ("8].Page2Footer[0].", "DateField2[0]"),
                             ("12].Page3Footer[0].", "DateField3[0]"),
                             ("35].Page9Footer[0].", "p9-2_date[0]")):
        initials_field = "p9-1_Initials[0]" if page.startswith("35") else "TextField1[0]"
        widgets |= {FSA + page + initials_field: initials, FSA + page + field_name: us(signed)}
    if v.r.random() < 0.5:  # the spouse signs too: another name, the same date
        widgets |= {sign + "p10-6_printedName[0]": f"{_names(v)[0]} {last}",
                    sign + "p10-7_date[0]": us(signed)}
    gold = {"applicant_name": name, "application_date": signed.isoformat()}
    printed = {"applicant_name": name, "application_date": us(signed)}
    return widgets, gold, printed, {
        "application_number": NO_NUMBER,
        "service_requested": "a farm loan is not in AURORA's list of services"}


DOL_WHD, DOL_OWCP = "U.S. Department of Labor, Wage and Hour Division", \
    "U.S. Department of Labor, Office of Workers' Compensation Programs"
SSA = "Social Security Administration"
IRS = "U.S. Department of the Treasury, Internal Revenue Service"
VHA = "U.S. Department of Veterans Affairs, Veterans Health Administration"
VBA = "U.S. Department of Veterans Affairs, Veterans Benefits Administration"
FMCSA = "U.S. Department of Transportation, Federal Motor Carrier Safety Administration"
IRS_PAGE = "https://www.irs.gov/forms-instructions"
VA_PAGE = "https://www.va.gov/find-forms/"
DBQ_PAGE = "https://www.benefits.va.gov/compensation/dbq_publicdbqs.asp"
FMCSA_PAGE = "https://www.fmcsa.dot.gov/medical/driver-medical-requirements"
HOMEPAGE = "https://www.usa.gov/federal-agencies"
OPM = "U.S. Office of Personnel Management"
SBA = "U.S. Small Business Administration"
CMS = "U.S. Department of Health and Human Services, Centers for Medicare & Medicaid Services"
FAA = "U.S. Department of Transportation, Federal Aviation Administration"
USDA_FSA = "U.S. Department of Agriculture, Farm Service Agency"
OPM_PAGE = "https://www.opm.gov/forms/"
SBA5C_PAGE = "https://www.sba.gov/document/sba-form-5c-disaster-home-loan-application"
SBA1919_PAGE = "https://www.sba.gov/document/sba-form-1919-borrower-information-form"
CMS_PAGE = "https://www.cms.gov/medicare/cms-forms/cms-forms/downloads/cms40b-e.pdf"
FAA_PAGE = "https://www.faa.gov/airports/resources/forms/media/SF424"
FSA_PAGE = "https://www.fsa.usda.gov/resources/programs/direct-loan-application-fsa2001-instructions"

FORM_SETS: dict[str, FormSet] = {
    "us-medical-forms": FormSet(
        name="us-medical-forms", label="medical_certificate",
        title="US federal medical certification forms (DOL, VA, DOT), filled with synthetic "
              "values",
        homepage=HOMEPAGE,
        fields=("patient_name", "issue_date", "incapacity_from", "incapacity_to",
                "physician_name"),
        forms=(
            Form("WH-380-E", "WH-380-E.pdf",
                 "9f09aac895386bd95767545012575300820d8e99140397139266c786052c5353",
                 "Certification of Health Care Provider for Employee's Serious Health Condition",
                 DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4), "DOL WHD FMLA", "train",
                 fill_wh380e),
            Form("WH-380-F", "WH-380-F.pdf",
                 "a585a9b69c9baac97e37a82243f3efb25bd87b082bc457c28497620a60584fe6",
                 "Certification of Health Care Provider for Family Member's Serious Health "
                 "Condition", DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4),
                 "DOL WHD FMLA", "train", fill_wh380f),
            Form("WH-385", "WH-385.pdf",
                 "a636db3d4355fcca403f1c854ff348c5e372f253473663ac4c81bcc96ad8a8db",
                 "Certification for Serious Injury or Illness of a Current Servicemember",
                 DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4), "DOL WHD FMLA", "train",
                 fill_wh385),
            Form("VA-21-2680", "VBA-21-2680-ARE.pdf",
                 "d3dbc27c5efbba801c11ac444f95897a7d30e29d8fd8243f63de569520ccfbfa",
                 "Examination for Housebound Status or Permanent Need for Regular Aid and "
                 "Attendance", VBA, "June 2026", VA_PAGE, (1, 2, 3, 4), "VA VBA", "train",
                 fill_2680),
            Form("DBQ-BACK", "dbq-Back_Thoracolumbar_Spine.pdf",
                 "fa60a23a4cc0a0ba6119363169f06346ae750f8248f3541ad44f19716890611e",
                 "Back (Thoracolumbar Spine) Conditions Disability Benefits Questionnaire", VBA,
                 "Updated on: 2024-12-20 ~v24_4", DBQ_PAGE, tuple(range(1, 15)), "VA VBA", "train",
                 fill_dbq_back),
            Form("DBQ-DIABETES", "dbq-Diabetes_Mellitus.pdf",
                 "ab8e2d60fadd05a74b43b3c3c56701099c8f7961c53b96029548897ff74b1ec6",
                 "Diabetes Mellitus Disability Benefits Questionnaire", VBA,
                 "Updated on: 2026-03-16 ~v26_1", DBQ_PAGE, tuple(range(1, 7)), "VA VBA", "train",
                 fill_dbq_diabetes),
            Form("DBQ-HAND", "dbq-Hand_and_Finger.pdf",
                 "ee3a3c5be7a2160480b8b85b0c421766588ef12b144fd18d4b219c66d859d8d8",
                 "Hand and Fingers Disability Benefits Questionnaire", VBA,
                 "Updated on: 2024-09-27 ~v24_2", DBQ_PAGE, tuple(range(1, 18)), "VA VBA", "train",
                 fill_dbq_hand),
            Form("CA-17", "ca-17.pdf",
                 "813f564880b5f3b726908b8a329a67ff2ca17b7c98e577e80844b9760cc167ab",
                 "Duty Status Report", DOL_OWCP, "OMB No. 1240-0046", OWCP_PAGE, (1, 2),
                 "DOL OWCP FECA", "test", fill_ca17),
            Form("CA-20", "ca-20.pdf",
                 "e0071419ee9ebe91d53bf574a120dd08d3445564134d8e198be45f12034ece5b",
                 "Attending Physician's Report", DOL_OWCP, "Revised 08/2023", OWCP_PAGE, (1,),
                 "DOL OWCP FECA", "test", fill_ca20),
            Form("MCSA-5875", "Medical Examination Report Form MCSA-5875 508pdf.pdf",
                 "d63d4444dd74d65926e4a5bd1563a0d7e52a3ebc0a7a1167a0a54e8d352958a0",
                 "Medical Examination Report Form (for Commercial Driver Medical Certification)",
                 FMCSA, "Rev 3/27/2025", FMCSA_PAGE, (1, 2, 3, 4), "DOT FMCSA", "test",
                 fill_mcsa5875),
            Form("MCSA-5876", "Medical Examiner's Certificate Form MCSA-5876 508.pdf",
                 "9b699b7954371f40a72e71c9251c931dfbf1e80ac2973fe2a94692114e3c0813",
                 "Medical Examiner's Certificate (for Commercial Driver Medical Certification)",
                 FMCSA, "Rev 3/27/25", FMCSA_PAGE, (1,), "DOT FMCSA", "test", fill_mcsa5876),
        ),
    ),
    "us-application-forms": FormSet(
        name="us-application-forms", label="application",
        title="US federal application forms (SSA, IRS, OPM, SBA, CMS, VA, FAA, USDA), filled "
              "with synthetic values",
        homepage=HOMEPAGE,
        fields=("application_number", "applicant_name", "application_date",
                "service_requested"),
        forms=(
            Form("SS-5", "ss-5.pdf",
                 "281da43ef49cb74103515b9a6a27c70fc429070dbf93f6758dc425d47fb8620b",
                 "Application for a Social Security Card", SSA, "12-2024", SSA_PAGE, (5,),
                 "SSA SS-5", "train", fill_ss5),
            Form("SS-4", "fss4.pdf",
                 "99ab6c63f717b1b99fa12e40f83b3658516526f2dfaf260304be0484afc4da84",
                 "Application for Employer Identification Number", IRS, "Rev. December 2026",
                 IRS_PAGE, (1,), "IRS", "train", fill_ss4),
            Form("W-7", "fw7.pdf",
                 "0917902b7fd3caaf63a4562fea3d23765fdfd4715f3b2470adb56a930556a943",
                 "Application for IRS Individual Taxpayer Identification Number", IRS,
                 "Rev. December 2024", IRS_PAGE, (1,), "IRS", "train", fill_w7),
            Form("SSA-16", "ssa-16-bk.pdf",
                 "09c088cbbf688b2e14a1061d2ff31cd481344de2ba5eacfac030f61045ba548e",
                 "Application for Disability Insurance Benefits", SSA, "09-2025", SSA_PAGE,
                 (1, 2, 3, 4, 5, 6), "SSA SSA-16", "test", fill_ssa16),
            Form("VA-10-10EZ", "VA_Form_10-10EZ.pdf",
                 "67e6953032aec94166fa9e5aec560821a7f76163de3d76e3432375d4dd0f1501",
                 "Application for Health Benefits", VHA, "FEB 2025", VA_PAGE, (4, 5, 6), "VA",
                 "test", fill_1010ez),
            Form("VA-21-526EZ", "VBA-21-526EZ-ARE.pdf",
                 "48d87f2b679f61e4857b2cd1ad3354f46e68ed347897ff0a8fb7c23c5068a0e4",
                 "Application for Disability Compensation and Related Compensation Benefits", VBA,
                 "JAN 2026", VA_PAGE, (9, 10, 11, 12, 13), "VA", "test", fill_526ez),
            # Added after 1.3.0's measurement: more training families, and two test
            # families held out before any model was measured on them.
            Form("SF-3107", "sf3107.pdf",
                 "849fb67a65a37171a19fbed9a68fa950e653e71a66d3d1ff1504ab225f0ec023",
                 "Application for Immediate Retirement, Federal Employees Retirement System",
                 OPM, "Revised May 2014", OPM_PAGE, (5, 6, 7), "OPM retirement", "train",
                 fill_sf3107),
            Form("SF-2801", "sf2801.pdf",
                 "ef3ca6d97c51ec12985f5a7824b49b9f9e98b304f548258b4c290b7206853a04",
                 "Application for Immediate Retirement, Civil Service Retirement System", OPM,
                 "Revised June 2013", OPM_PAGE, (12, 13, 14), "OPM retirement", "train",
                 fill_sf2801),
            Form("SBA-5C", "SBA-Disaster-Form-5c.pdf",
                 "98034ba716e10a602596e39384f8b01817d02eb3b088ce0c90cfe4b431e9a3e0",
                 "Disaster Home Loan Application", SBA, "05/23", SBA5C_PAGE,
                 tuple(range(1, 21)), "SBA", "train", fill_sba5c),
            Form("SBA-1919", "Form1919_Borrower_Information.pdf",
                 "db85db3c70f0bbaea38766569ee212693f2ec5952cc8c8aa171af235a116d01f",
                 "Borrower Information Form (7(a) loans)", SBA, "Revised 09/20", SBA1919_PAGE,
                 tuple(range(2, 9)), "SBA", "train", fill_sba1919),
            Form("CMS-40B", "cms40b-e.pdf",
                 "c991595989dafd5bff332bef16bc8f18bf2263db0799b738bdb9c528d51cf470",
                 "Application for Enrollment in Medicare Part B (Medical Insurance)", CMS,
                 "07/2025", CMS_PAGE, (2, 3), "CMS", "train", fill_cms40b),
            Form("SF-424", "sf424.pdf",
                 "9c675c8c048e763258ac1c70f8a74aae4382c36623b1331b3c6273af0f111798",
                 "Application for Federal Assistance (SF-424), FAA airport grants edition", FAA,
                 "OMB 2120-0569, expires 12/31/2026", FAA_PAGE, (1, 2, 3), "SF-424", "test",
                 fill_sf424),
            Form("FSA-2001", "Form_FSA_2001_Request_For_Direct_Loan_Assistance.pdf",
                 "5e6c8b8af351c166e442dad334ad73cc7a940312bb47224df98c828003771848",
                 "Request for Direct Loan Assistance", USDA_FSA, "1/13/2023", FSA_PAGE,
                 tuple(range(3, 13)), "USDA FSA", "test", fill_fsa2001),
        ),
    ),
}


# --- rendering --------------------------------------------------------------------------


def _font(size_px: int):
    from pathlib import Path as _P

    import reportlab
    from PIL import ImageFont

    # Bitstream Vera, shipped with the pinned reportlab: the same glyphs on every machine.
    return ImageFont.truetype(str(_P(reportlab.__file__).parent / "fonts" / "Vera.ttf"), size_px)


def _widgets(pdf, page) -> list[tuple[str, tuple[float, float, float, float]]]:
    import ctypes

    import pypdfium2.raw as raw

    out = []
    for j in range(raw.FPDFPage_GetAnnotCount(page)):
        annot = raw.FPDFPage_GetAnnot(page, j)
        try:
            if raw.FPDFAnnot_GetSubtype(annot) != raw.FPDF_ANNOT_WIDGET:
                continue
            n = raw.FPDFAnnot_GetFormFieldName(pdf.formenv, annot, None, 0)
            buf = (ctypes.c_ushort * (n // 2 + 1))()
            raw.FPDFAnnot_GetFormFieldName(pdf.formenv, annot, buf, n)
            name = bytes(buf)[:n].decode("utf-16-le").rstrip("\x00")
            r = raw.FS_RECTF()
            raw.FPDFAnnot_GetRect(annot, r)
            out.append((name, (min(r.left, r.right), min(r.bottom, r.top),
                               max(r.left, r.right), max(r.bottom, r.top))))
        finally:
            raw.FPDFPage_CloseAnnot(annot)
    return out


def render(blank: bytes, form: Form, values: dict[str, str]) -> bytes:
    """A scan of the form with `values` typed into their fields: an image-only PDF."""
    import logging

    import pypdfium2 as pdfium
    from PIL import ImageDraw

    scale = DPI / 72
    pdf = pdfium.PdfDocument(blank)
    # Four forms also carry an XFA layer, which this pdfium build can't run; their AcroForm
    # fields are what is filled, so its warning about XFA is expected.
    xfa_log = logging.getLogger("pypdfium2._helpers.document")
    level = xfa_log.level
    xfa_log.setLevel(logging.ERROR)
    try:
        pdf.init_forms()
    finally:
        xfa_log.setLevel(level)
    used: set[str] = set()
    images = []
    try:
        for number in form.pages:
            page = pdf[number - 1]
            height_pt = page.get_height()
            image = page.render(scale=scale, may_draw_forms=False, grayscale=True).to_pil()
            image = image.convert("L")
            draw = ImageDraw.Draw(image)
            for name, (x0, y0, x1, y1) in _widgets(pdf, page):
                text = values.get(name)
                if not text:
                    continue
                used.add(name)
                box_w, box_h = (x1 - x0 - 4) * scale, (y1 - y0) * scale
                size = min(FONT_PT * scale, box_h * 0.75)
                font = _font(round(size))
                while font.getlength(text) > box_w and size > MIN_FONT_PT * scale:
                    size -= 1
                    font = _font(round(size))
                top = (height_pt - y1) * scale
                draw.text((x0 * scale + 2 * scale, top + box_h / 2), text, fill=0, font=font,
                          anchor="lm")
            images.append(image)
            page.close()
    finally:
        pdf.close()
    missing = sorted(set(values) - used)
    if missing:
        raise ValueError(f"{form.key}: no field named {missing} on pages {form.pages}")
    buf = io.BytesIO()
    images[0].save(buf, "PDF", resolution=DPI, save_all=True, append_images=images[1:],
                   creationDate=None, modDate=None)
    return buf.getvalue()


def instance_seed(set_name: str, split: str, form: Form, i: int) -> str:
    return f"{GENERATOR_VERSION}:{set_name}:{split}:{form.key}:{i}"


# --- files ------------------------------------------------------------------------------


def forms_dir(data_dir: Path) -> Path:
    return data_dir / FORMS_DIR


def filled_dir(data_dir: Path, set_name: str, split: str) -> Path:
    return forms_dir(data_dir) / FILLED_DIR / set_name / split


def gold_path(data_dir: Path, set_name: str, split: str) -> Path:
    return filled_dir(data_dir, set_name, split) / "gold.jsonl"


def ocr_path(data_dir: Path, set_name: str, split: str) -> Path:
    return forms_dir(data_dir) / OCR_DIR / f"{set_name}-{split}.jsonl"


def _read_jsonl(path: Path) -> tuple[dict, list[dict]]:
    lines = path.read_text().splitlines()
    header = json.loads(lines[0])
    if header.get("kind") != "header":
        raise ValueError(f"{path} has no header line")
    return header, [json.loads(line) for line in lines[1:]]


def build(form_set: FormSet, split: str, data_dir: Path, blanks: dict[str, bytes]) -> Path:
    """Fill each form of the split INSTANCES[split] times; write the PDFs and gold.jsonl."""
    out = filled_dir(data_dir, form_set.name, split)
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for form in form_set.split_forms(split):
        for i in range(INSTANCES[split]):
            v = Values(random.Random(instance_seed(form_set.name, split, form, i)))
            widgets, gold, printed, excluded = form.fill(v)
            blob = render(blanks[form.key], form, widgets)
            name = f"{form.key}-{i:03d}.pdf"
            (out / name).write_bytes(blob)
            records.append({"doc": name, "form": form.key,
                            "sha256": hashlib.sha256(blob).hexdigest(), "fields": gold,
                            "printed": printed, "excluded": excluded})
    header = {"kind": "header", "set": form_set.name, "split": split,
              "generator": GENERATOR_VERSION, "dpi": DPI, "label": form_set.label,
              "forms": {f.key: f.sha256 for f in form_set.split_forms(split)}}
    path = gold_path(data_dir, form_set.name, split)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in [header, *records]))
    return path


def documents(form_set: FormSet, split: str, data_dir: Path) -> list[tuple[str, bytes]]:
    """(name, PDF bytes) of a built split, for the OCR."""
    _, records = _read_jsonl(gold_path(data_dir, form_set.name, split))
    folder = filled_dir(data_dir, form_set.name, split)
    return [(r["doc"], (folder / r["doc"]).read_bytes()) for r in records]


# --- loading ----------------------------------------------------------------------------


def _digest(docs: list[ExternalDocument]) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(json.dumps([d.doc_id, d.fields, d.excluded], sort_keys=True).encode())
        h.update(hashlib.sha256(d.text.encode()).digest())
    return h.hexdigest()


def _load_split(form_set: FormSet, split: str, data_dir: Path) -> tuple[list, dict]:
    gpath, opath = gold_path(data_dir, form_set.name, split), ocr_path(data_dir, form_set.name,
                                                                        split)
    for path, how in ((gpath, "scripts/build_forms.py"), (opath, "make external-forms")):
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing: run {how}")
    gold_header, gold = _read_jsonl(gpath)
    expected = {f.key: f.sha256 for f in form_set.split_forms(split)}
    if gold_header.get("forms") != expected or gold_header.get("generator") != GENERATOR_VERSION:
        raise ValueError(f"{gpath} was built from other forms or another generator: rebuild it")
    ocr_header, ocr_records = _read_jsonl(opath)
    by_doc = {r["doc"]: r for r in ocr_records}
    if sorted(by_doc) != sorted(r["doc"] for r in gold):
        raise ValueError(f"{opath} doesn't cover the {split} documents: read them again")
    docs = []
    for g in gold:
        rec = by_doc[g["doc"]]
        if rec["sha256"] != g["sha256"]:
            raise ValueError(f"{opath}: {g['doc']} was read from a different file")
        pages = rec["pages"]
        docs.append(ExternalDocument(
            f"{form_set.name}-{g['doc'][:-4]}", form_set.name, form_set.label,
            [p["text"] for p in pages], g["fields"], [], g["excluded"],
            page_confidences=[p["confidence"] for p in pages],
            page_words=[[tuple(w) for w in p["words"]] for p in pages],
            printed=g["printed"], group=g["form"]))
    return docs, ocr_header


def load(form_set: FormSet, data_dir: Path, splits: tuple[str, ...] = ("test",)) -> ExternalSplit:
    loaded = {s: _load_split(form_set, s, data_dir) for s in splits}

    def summary(split: str) -> dict:
        docs, header = loaded[split]
        excluded: Counter = Counter()
        for d in docs:
            excluded.update(f"{k}: {v}" for k, v in d.excluded.items())
        return {
            "n": len(docs),
            "forms": {f.key: f"{f.agency}, {f.title} ({f.edition})"
                      for f in form_set.split_forms(split)},
            "instances_per_form": INSTANCES[split],
            "sha256": _digest(docs),
            "gold": {f: sum(f in d.fields for d in docs) for f in form_set.fields},
            "excluded": dict(sorted(excluded.items())),
            "ocr": {k: header[k] for k in ("engine", "language", "psm", "reader")},
        }

    manifest = {"source": form_set.name, "split": "by form, whole form families held out",
                **{s: summary(s) for s in splits}}
    return ExternalSplit(form_set.name, loaded["train"][0] if "train" in loaded else [],
                         loaded["test"][0] if "test" in loaded else [], manifest)
