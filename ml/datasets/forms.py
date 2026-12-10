"""US federal blank forms filled with synthetic values (ADR 0011, slice 3).

Medical certificates and applications have no third-party dataset with usable terms, and
real ones can't be used (CLAUDE.md). US federal agencies publish blank forms for both, and
works of the US government are not protected by copyright (17 U.S.C. § 105). Each form's
text was checked for a copyright, license or trademark notice before use: none has one.

**Forms.** The blank PDFs are pinned by SHA-256 below. The agencies' sites refuse scripted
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

**Split.** By form, decided before any measurement: whole forms are held out. Two forms of
the same family share a layout and wording, so a family is held out as a whole: the DOL Wage
and Hour Division's FMLA certifications for training, the Office of Workers' Compensation
Programs' reports for test. SSA has one form per split. With so few forms, the
classification evidence is per form, not per instance: 100 instances of one form are 100
readings of the same layout and wording.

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

GENERATOR_VERSION = "forms-1"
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


DOL_WHD, DOL_OWCP = "U.S. Department of Labor, Wage and Hour Division", \
    "U.S. Department of Labor, Office of Workers' Compensation Programs"
SSA = "Social Security Administration"

FORM_SETS: dict[str, FormSet] = {
    "dol-medical": FormSet(
        name="dol-medical", label="medical_certificate",
        title="US Department of Labor medical certification forms, filled with synthetic values",
        homepage=FMLA_PAGE,
        fields=("patient_name", "issue_date", "incapacity_from", "incapacity_to",
                "physician_name"),
        forms=(
            Form("WH-380-E", "WH-380-E.pdf",
                 "9f09aac895386bd95767545012575300820d8e99140397139266c786052c5353",
                 "Certification of Health Care Provider for Employee's Serious Health Condition",
                 DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4), "WHD FMLA", "train",
                 fill_wh380e),
            Form("WH-380-F", "WH-380-F.pdf",
                 "a585a9b69c9baac97e37a82243f3efb25bd87b082bc457c28497620a60584fe6",
                 "Certification of Health Care Provider for Family Member's Serious Health "
                 "Condition", DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4),
                 "WHD FMLA", "train", fill_wh380f),
            Form("WH-385", "WH-385.pdf",
                 "a636db3d4355fcca403f1c854ff348c5e372f253473663ac4c81bcc96ad8a8db",
                 "Certification for Serious Injury or Illness of a Current Servicemember",
                 DOL_WHD, "Revised June 2020", FMLA_PAGE, (1, 2, 3, 4), "WHD FMLA", "train",
                 fill_wh385),
            Form("CA-17", "ca-17.pdf",
                 "813f564880b5f3b726908b8a329a67ff2ca17b7c98e577e80844b9760cc167ab",
                 "Duty Status Report", DOL_OWCP, "OMB No. 1240-0046", OWCP_PAGE, (1, 2),
                 "OWCP FECA", "test", fill_ca17),
            Form("CA-20", "ca-20.pdf",
                 "e0071419ee9ebe91d53bf574a120dd08d3445564134d8e198be45f12034ece5b",
                 "Attending Physician's Report", DOL_OWCP, "Revised 08/2023", OWCP_PAGE, (1,),
                 "OWCP FECA", "test", fill_ca20),
        ),
    ),
    "ssa-applications": FormSet(
        name="ssa-applications", label="application",
        title="US Social Security Administration application forms, filled with synthetic "
              "values",
        homepage=SSA_PAGE,
        fields=("application_number", "applicant_name", "application_date",
                "service_requested"),
        forms=(
            Form("SS-5", "ss-5.pdf",
                 "281da43ef49cb74103515b9a6a27c70fc429070dbf93f6758dc425d47fb8620b",
                 "Application for a Social Security Card", SSA, "12-2024", SSA_PAGE, (5,),
                 "SSA SS-5", "train", fill_ss5),
            Form("SSA-16", "ssa-16-bk.pdf",
                 "09c088cbbf688b2e14a1061d2ff31cd481344de2ba5eacfac030f61045ba548e",
                 "Application for Disability Insurance Benefits", SSA, "09-2025", SSA_PAGE,
                 (1, 2, 3, 4, 5, 6), "SSA SSA-16", "test", fill_ssa16),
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
