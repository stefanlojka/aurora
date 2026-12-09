"""Rule-based structured field extraction (baseline, ADR 0005).

For each document type a field has an ordered list of *label-anchored* patterns
(strong evidence) and optional fallbacks (weak evidence). Every extracted value
keeps its page number and character span so reviewers can inspect the source.

Confidence is a heuristic score, not a calibrated probability:
    pattern strength x parse quality x OCR confidence factor x agreement factor
The routing threshold on this score is selected on a validation set (see
ml/training/train_classifier.py), which is what makes it usable for routing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ml.extraction import parsers as p
from ml.extraction.parties import find_labelled, find_parties

# 1.1.0: IBANs split across lines and amounts inside ungrouped numbers (see docs/evaluation).
# 1.2.0: contract parties come from the preamble only (ml/extraction/parties.py, ADR 0011).
EXTRACTOR_VERSION = "rules-1.2.0"

D = p.DATE_PATTERN
NAME = r"[A-ZÅÄÖÉÜ][\w'’\-.]+(?: [A-ZÅÄÖÉÜ&][\w'’\-.&]+){0,6}"
ORG = r"[A-ZÅÄÖÉÜ][\w'’\-.&,()]*(?: [\w'’\-.&,()]+){0,8}"
REF = r"[A-Z0-9][A-Z0-9\-/]{3,29}"


@dataclass(frozen=True)
class Rule:
    pattern: str
    strength: float
    group: str = "v"
    flags: int = re.IGNORECASE
    # Set on rules whose match is known to be possibly incomplete. Routing turns it
    # into an explicit review reason, independent of the (learned) field threshold.
    review_hint: str | None = None


@dataclass(frozen=True)
class FieldDef:
    name: str
    kind: str  # date | money | currency | iban | name | org | reference | text | service
    rules: tuple[Rule, ...]


@dataclass
class Extraction:
    name: str
    raw_value: str | None
    value: str | None
    confidence: float
    page_number: int | None
    span_start: int | None
    span_end: int | None
    review_hints: tuple[str, ...] = ()


def R(pattern: str, strength: float, flags: int = re.IGNORECASE, review_hint: str | None = None) -> Rule:
    return Rule(pattern, strength, flags=flags, review_hint=review_hint)


SERVICES_RE = (
    r"housing allowance|parental benefit|building permit|childcare place|disability support|"
    r"sickness benefit|business license|parking permit for disabled persons|home care assistance|"
    r"student financial aid"
)

FIELDS: dict[str, tuple[FieldDef, ...]] = {
    "invoice": (
        FieldDef("invoice_number", "reference", (
            R(rf"invoice\s*(?:number|no\.?|#)\s*[:#]?\s*(?P<v>{REF})", 0.97),
            R(rf"invoice\s*#\s*(?P<v>{REF})", 0.95),
        )),
        FieldDef("invoice_date", "date", (
            R(rf"invoice date\s*[:.]?\s*(?P<v>{D})", 0.97),
            R(rf"^\s*date\s*[:.]\s*(?P<v>{D})", 0.85, re.IGNORECASE | re.MULTILINE),
            R(rf"issued\s*(?:on)?\s*(?P<v>{D})", 0.85),
        )),
        FieldDef("due_date", "date", (
            R(rf"(?:due date|payment due|pay by)\s*[:.]?\s*(?P<v>{D})", 0.96),
        )),
        FieldDef("vendor_name", "org", (
            R(rf"(?:supplier|vendor|seller)\s*:\s*(?P<v>{ORG})$", 0.95, re.IGNORECASE | re.MULTILINE),
            R(r"^(?P<v>[^\n]{3,80}?\b(?:AB|Ltd|AS|Oy|GmbH))\b(?: - billing statement)?\s*$", 0.82,
              re.MULTILINE),
        )),
        FieldDef("total_amount", "money", (
            R(rf"(?:total amount due|amount to pay|total to pay|balance payable|total due|grand total)\s*[:.]?\s*(?P<v>{p.MONEY_PATTERN})", 0.95),
            R(rf"\btotal\b[^\n\d]{{0,20}}(?P<v>{p.MONEY_PATTERN})", 0.7),
        )),
        FieldDef("currency", "currency", ()),  # derived from total_amount
        FieldDef("iban", "iban", (
            R(rf"IBAN\)?\s*[:.]?\s*(?P<v>{p.IBAN_BODY})\b", 0.97, 0),
            R(rf"\b(?P<v>{p.IBAN_BODY})\b", 0.75, 0),
        )),
    ),
    "contract": (
        FieldDef("contract_number", "reference", (
            R(rf"(?:contract|agreement)\s*(?:number|no\.?|reference)\s*[:.]?\s*:?\s*(?P<v>{REF})", 0.97),
            R(rf"^\s*ref\.?\s*(?P<v>{REF})\s*$", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        # Parties have no regex rules: "Party A: ..." labels and prose preambles ("by and
        # between X and Y") are parsed by ml/extraction/parties.py (see _parties).
        FieldDef("party_a", "org", ()),
        FieldDef("party_b", "org", ()),
        FieldDef("start_date", "date", (
            R(rf"(?:start date|effective from|effective as of|takes effect on|commences on)\s*[:.]?\s*(?P<v>{D})", 0.96),
        )),
        FieldDef("end_date", "date", (
            R(rf"(?:end date|until|expires on|terminates on)\s*[:.]?\s*(?P<v>{D})", 0.94),
        )),
        FieldDef("contract_value", "money", (
            R(rf"(?:total contract value|contract value|total consideration)\s*(?:is|of)?\s*[:.]?\s*(?P<v>{p.MONEY_PATTERN})", 0.95),
        )),
    ),
    "application": (
        FieldDef("application_number", "reference", (
            R(r"(?:application|case|request)\s*(?:number|no\.?|id|reference)?\s*[:.]?\s*(?P<v>(?:APP|CASE|REQ)[A-Z0-9\-/]{3,26})", 0.96),
        )),
        FieldDef("applicant_name", "name", (
            R(rf"(?:applicant name|name of applicant|applicant)\s*[:.]*\s*(?P<v>{NAME})\s*$", 0.96,
              re.IGNORECASE | re.MULTILINE),
            R(rf"^\s*signature\s*:\s*(?P<v>{NAME})\s*$", 0.8, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("application_date", "date", (
            R(rf"(?:date of application|submitted(?: on)?|signed on|application date)\s*[:.]*\s*(?P<v>{D})", 0.96),
            R(rf"^\s*date\s*[:.]\s*(?P<v>{D})", 0.8, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("service_requested", "service", (
            R(rf"(?:service requested|benefit\s*/\s*permit)\s*[:.]*\s*(?P<v>{SERVICES_RE})", 0.96),
            R(rf"apply for\s+(?P<v>{SERVICES_RE})", 0.9),
            R(rf"(?P<v>{SERVICES_RE})", 0.6),
        )),
    ),
    "medical_certificate": (
        FieldDef("patient_name", "name", (
            R(rf"(?:patient|name)\s*:\s*(?P<v>{NAME})\s*$", 0.95, re.IGNORECASE | re.MULTILINE),
            R(rf"certify that\s+(?P<v>{NAME})\s+(?:is|has)\b", 0.9),
        )),
        FieldDef("issue_date", "date", (
            R(rf"(?:date of issue|issued(?: on)?)\s*[:.]?\s*(?P<v>{D})", 0.96),
            R(rf"^\s*date\s*[:.]\s*(?P<v>{D})", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("incapacity_from", "date", (
            R(rf"period of incapacity\s*:\s*(?P<v>{D})", 0.96),
            R(rf"(?:unfit for work|unable to attend work)?\s*(?:from|between)\s+(?P<v>{D})\s+(?:to|until|and)\s+{D}", 0.93),
        )),
        FieldDef("incapacity_to", "date", (
            R(rf"period of incapacity\s*:\s*{D}\s*[-–]\s*(?P<v>{D})", 0.96),
            R(rf"(?:from|between)\s+{D}\s+(?:to|until|and)\s+(?P<v>{D})", 0.93),
        )),
        FieldDef("physician_name", "name", (
            R(rf"(?:physician|attending physician)\s*:\s*(?:Dr\.?\s+)?(?P<v>{NAME})\s*$", 0.95,
              re.IGNORECASE | re.MULTILINE),
            R(rf"signed,?\s+Dr\.?\s+(?P<v>{NAME}?)(?:,|\s*$)", 0.92, re.IGNORECASE | re.MULTILINE),
        )),
    ),
    "correspondence": (
        FieldDef("reference_number", "reference", (
            R(rf"(?:our reference|reference|our ref\.?|ref\.? no\.?)\s*:\s*(?P<v>{REF})", 0.96),
        )),
        FieldDef("letter_date", "date", (
            R(rf"^\s*date\s*[:.]\s*(?P<v>{D})", 0.95, re.IGNORECASE | re.MULTILINE),
            R(rf"^\s*(?P<v>{D})\s*$", 0.85, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("sender", "org", (
            R(r"^\s*from\s*:\s*(?P<v>[^\n]+?)\s*$", 0.95, re.IGNORECASE | re.MULTILINE),
            R(r"^(?P<v>[^\n]+?)\s+informs:\s*$", 0.9, re.MULTILINE),
            R(r"on behalf of\s+(?P<v>[^\n]+?)\s*$", 0.88, re.IGNORECASE | re.MULTILINE),
        )),
        FieldDef("subject", "text", (
            R(r"^\s*(?:subject|re|regarding)\s*:\s*(?P<v>[^\n]{3,120}?)\s*$", 0.95,
              re.IGNORECASE | re.MULTILINE),
        )),
    ),
}

PARSERS: dict[str, Callable[[str], tuple[str | None, float]]] = {
    "date": p.parse_date,
    "money": p.parse_amount,
    "iban": p.normalize_iban,
    "name": p.clean_name,
    "org": p.clean_name,
    "reference": p.clean_reference,
    "text": p.clean_name,
    "service": lambda s: (s.strip().capitalize(), 1.0),
}


def _ocr_factor(page_confidence: float | None) -> float:
    if page_confidence is None:
        return 1.0  # text layer: exact
    # Map mean word confidence (typ. 0.6-0.97) to a penalty in [0.75, 1].
    return max(0.75, min(1.0, 0.75 + (page_confidence - 0.6) * 0.7))


class RuleBasedExtractor:
    version = EXTRACTOR_VERSION

    def field_names(self, doc_type: str) -> list[str]:
        return [f.name for f in FIELDS.get(doc_type, ())]

    def extract(
        self,
        doc_type: str,
        pages: list[str],
        page_confidences: list[float | None] | None = None,
    ) -> list[Extraction]:
        confs = page_confidences or [None] * len(pages)
        results: dict[str, Extraction] = {}
        for fdef in FIELDS.get(doc_type, ()):
            if fdef.kind == "currency":
                continue
            results[fdef.name] = self._extract_field(fdef, pages, confs)
        if doc_type == "invoice":
            results["currency"] = self._currency(pages, confs, results.get("total_amount"))
        if doc_type == "contract":
            self._parties(pages, confs, results)
        return [results[f.name] for f in FIELDS.get(doc_type, ()) if f.name in results]

    def _extract_field(
        self, fdef: FieldDef, pages: list[str], confs: list[float | None]
    ) -> Extraction:
        parser = PARSERS[fdef.kind]
        candidates: list[tuple[float, str, str, int, int, int, str | None]] = []
        for rule_rank, rule in enumerate(fdef.rules):
            regex = re.compile(rule.pattern, rule.flags)
            for page_index, text in enumerate(pages):
                for m in regex.finditer(text):
                    raw = m.group("v") if "v" in m.groupdict() else m.group(0)
                    if raw is None:
                        continue
                    start, end = m.span("v")
                    if fdef.kind == "money":
                        num = re.search(p.AMOUNT_NUM, raw)
                        if not num:
                            continue
                        start, end = start + num.start(), start + num.end()
                        raw = num.group(0)
                    value, quality = parser(raw)
                    if value is None:
                        continue
                    score = rule.strength * quality * _ocr_factor(confs[page_index])
                    candidates.append((score - rule_rank * 1e-3, value, raw, page_index + 1, start, end,
                                       rule.review_hint))
            if candidates and rule.strength >= 0.9:
                break  # a strong anchored rule matched; do not mix in weaker evidence
        if not candidates:
            return Extraction(fdef.name, None, None, 0.0, None, None, None)
        candidates.sort(key=lambda c: c[0], reverse=True)
        best = candidates[0]
        distinct = {c[1] for c in candidates}
        agreement = 1.0 if len(distinct) == 1 else 0.8  # conflicting evidence lowers confidence
        confidence = round(max(0.0, min(1.0, best[0] * agreement)), 4)
        hints = (best[6],) if best[6] else ()
        return Extraction(fdef.name, best[2], best[1], confidence, best[3], best[4], best[5], hints)

    def _parties(
        self, pages: list[str], confs: list[float | None], results: dict[str, Extraction]
    ) -> None:
        """party_a/party_b: "Party A:" labels anywhere first, else the first preamble found."""
        def fill(finder) -> None:
            for page_index, text in enumerate(pages):
                found = finder(text)
                for name, match in zip(("party_a", "party_b"), found, strict=True):
                    if results[name].value or not match:
                        continue
                    value, quality = p.clean_name(match.raw)
                    if value is None:
                        continue
                    confidence = round(match.strength * quality * _ocr_factor(confs[page_index]), 4)
                    hints = (match.review_hint,) if match.review_hint else ()
                    results[name] = Extraction(name, match.raw, value, confidence, page_index + 1,
                                               match.start, match.end, hints)
                if finder is find_parties and found[0]:
                    return  # parties come from one preamble, not from two different pages

        fill(find_labelled)
        if not all(results[f].value for f in ("party_a", "party_b")):
            fill(find_parties)

    def _currency(
        self, pages: list[str], confs: list[float | None], total: Extraction | None
    ) -> Extraction:
        if total and total.page_number and total.span_start is not None:
            text = pages[total.page_number - 1]
            window_start = max(0, total.span_start - 6)
            window = text[window_start : total.span_end + 6]
            m = re.search(r"\b(SEK|EUR|USD|GBP|NOK|DKK|CHF)\b|€|\$|£|\bkr\b", window)
            if m:
                cur = p.parse_currency(m.group(0))
                if cur:
                    conf = round(0.97 * _ocr_factor(confs[total.page_number - 1]), 4)
                    return Extraction("currency", m.group(0), cur, conf, total.page_number,
                                      window_start + m.start(), window_start + m.end())
        for page_index, text in enumerate(pages):
            m = re.search(r"\b(SEK|EUR|USD|GBP|NOK|DKK|CHF)\b", text)
            if m:
                return Extraction("currency", m.group(0), m.group(0), 0.6, page_index + 1,
                                  m.start(), m.end())
        return Extraction("currency", None, None, 0.0, None, None, None)
