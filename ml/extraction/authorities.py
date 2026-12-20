"""The name of a Swedish public body in a letter: its sender, when no label names one.

Names of Swedish authorities follow a few forms: a word ending in "-myndigheten", "-verket",
"-nämnden" and the like, "Statens ...", "Myndigheten för ...", "Länsstyrelsen i ... län",
"... tingsrätt", "... universitet". The first such name on the first page is proposed as the sender,
for review only (it may be another body the letter mentions). The forms are general Swedish
naming, not a list of names. Developed on the development sample of the training letters only
(ADR 0011, docs/evaluation/external-letters.md, "rules-1.21.0").
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_U = "A-ZÅÄÖ"
_L = "a-zåäöéü"
_CAP = rf"[{_U}][{_L}]+"
# Words that end the name of a Swedish public body.
_END = (r"myndigheten|verket|nämnden|inspektionen|styrelsen|rådet|kollegium|kollegiet|kontoret|"
        r"institutet|domstolen|förvaltningen|revisionen|ämbetet|ombudsmannen|ombudsmän|delegationen|"
        r"kommissionen|centret|centralen|akademin|vården|anstalt|fond|beredning|servicecenter|"
        r"universitet|universitetet|högskola|högskolan|biblioteket|museet|museer|arkivet|tingsrätt|hovrätt")
# Where a name ends inside a line: a comma, a gap, a bullet or bracket, or "har" ("X har fått ...").
_NAME_ENDS = r"(?=[ \t]*(?:,|$|[ \t]{2}|[•(|–]|har\b))"
_FOR = rf"[ ]för(?:[ ][{_L}\-]+){{1,6}}?{_NAME_ENDS}"
_NAME = re.compile(
    r"(?:"
    rf"(?:Statens|Sveriges|Kungliga|Svenska)[ ](?:[{_L}{_U}\-]+[ ]){{0,3}}?[{_L}{_U}\-]*"
    rf"(?i:{_END}|\w+(?:anstalt|fond|kommission|verk|institut))\b"
    rf"|(?:Myndigheten|Inspektionen|Institutet|Nämnden|Styrelsen|Centrum|Forum){_FOR}"
    rf"|Länsstyrelsen[ ]i[ ]{_CAP}(?:[ ]län)?"
    rf"|(?:Förvaltningsrätten|Kammarrätten|Hovrätten|Högskolan)[ ]i[ ]{_CAP}"
    rf"|{_CAP}[ ](?i:tingsrätt|universitet|högskola|kommun|region|tekniska[ ]högskola)\b"
    rf"|[{_U}][{_L}\-]*(?:{_END})\b"
    rf")(?:{_FOR})?")
# Not a sender: the Government Offices (the usual recipient), a head office, a "-området" (area).
_NOT = re.compile(r"departementet|regeringskansliet|regeringen|^huvudkontoret$|området$", re.IGNORECASE)


@dataclass(frozen=True)
class Found:
    value: str
    start: int
    end: int


def _title_case(line: str) -> str:
    """A line in capitals, as a name is written, with the same length ("STATENS VERK" -> "Statens Verk")."""
    letters = sum(c.isalpha() for c in line)
    if not letters or sum(c.isupper() for c in line) <= 0.6 * letters:
        return line
    return re.sub(r"\w+", lambda m: m[0].capitalize() if len(m[0]) > 2 else m[0].lower(), line)


def authority_names(text: str) -> list[Found]:
    out, pos = [], 0
    for line in text.split("\n"):
        for m in _NAME.finditer(_title_case(line)):
            value = re.sub(r"\s+", " ", m[0]).strip()
            if not _NOT.search(value):
                out.append(Found(value, pos + m.start(), pos + m.end()))
        pos += len(line) + 1
    return out


def first_authority(text: str) -> Found | None:
    """The first name on the page; written out in full later ("Statens beredning" and then
    "Statens beredning för medicinsk och social utvärdering"), the longer one."""
    names = authority_names(text)
    if not names:
        return None
    first = names[0]
    return max((x for x in names if x.value.startswith(first.value)), key=lambda x: len(x.value))
