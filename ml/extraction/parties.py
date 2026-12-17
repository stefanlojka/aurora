"""Find the contracting parties in a contract's preamble (extractor rules-1.2.0).

Contracts name their parties once, near the start, in a few recurring shapes:

    ... is made by and between Alpha Inc., a Delaware corporation ("Alpha"), and Beta LLC ...
    ... entered into by and among (1) Alpha AB ("Alpha") and (2) Beta Oy ...
    This agreement is made between Alpha AB (the "Client") and Beta Ltd (the "Supplier").
    Between Alpha AB and Beta Ltd
    Parties: Alpha AB and Beta Ltd

The earlier rules matched "between X and Y" anywhere, so boilerplate such as "the entire
agreement between the parties with respect to ..." produced confident sentence fragments
(measured on CUAD, ADR 0011). Here:

* only the start of the document is searched, and a "between"/"among" counts only when an
  agreement word precedes it in the same opening text;
* a name ends where its description starts (", a Delaware corporation", "(the ...)");
* a candidate must look like a name, otherwise the field stays empty, which routing flags
  as missing: a missing value costs a reviewer a moment, a wrong confident one is approved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PREAMBLE_CHARS = 6000
SEGMENT_CHARS = 1500

_SUFFIX = (r"(?:inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|lp|"
           r"l\.p|llp|l\.l\.p|s\.a|s\.a\.s|n\.v|b\.v|gmbh|ag|ab|oy|as|a/s|s\.p\.a|pte|pty)")
# A name starts with a capital or digit and may carry ", Inc." style suffixes or
# ", Capitalised Word" parts ("Department of Public Services, Ekeby"). It ends where a
# description starts: a comma before a lower-case word, "(", a quote, "and", a full stop.
# A capitalised parenthetical belongs to the name ("Acme (UK) Ltd", "Office (Demo)");
# "(the "Client")", "("Alpha")" and "(as Company)" start a description.
_PAREN = r"\([A-ZÅÄÖÉÜ][^()\n\"“”]{0,30}\)"
_CHUNK = rf"(?:[^\n,(\"“”;]|{_PAREN})"
_BODY = rf"(?:[Tt]he\s+)?(?:[A-ZÅÄÖÉÜ0-9]|{_PAREN}){_CHUNK}*?"
# ", Inc." or one capitalised word ("Services, Ekeby"); a longer ", Capitalised words"
# run is the next party in a list ("Among A, B and C") or a clause.
_PARTS = rf"(?:,\s*(?:(?i:{_SUFFIX})\b\.?|[A-ZÅÄÖÉÜ][\w'’\-.&]*))*"
# A full stop does not end a name after an initial or title ("Michael T. Murray",
# "Dr. Green", "U.S. Treasury Fund") or before a further suffix ("Co. Ltd.").
_NOT_ABBREVIATION = (r"(?<!\b[A-Z])(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bSt)(?<!\bMrs)(?<!\bProf)"
                     rf"(?!\.\s*(?i:{_SUFFIX})\b)")
_END = (rf"(?=\s*(?:,|\((?!{_PAREN[2:]})|\"|“|;|(?i:\band\b)|$)"
        rf"|{_NOT_ABBREVIATION}\.(?:\s|$)"
        r"|(?<=\.)(?<!\b[A-Z]\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bSt\.)(?<!\bMrs\.)"
        rf"(?=\s)(?!\s*(?i:{_SUFFIX})\b))")
_ENUM = r"(?:\(\s*(?:\d{1,2}|[a-z]|[ivx]{1,4})\s*\)\s*)?"
ONE_LINE = re.compile(_ENUM + rf"(?P<v>{_BODY}{_PARTS})" + _END, re.MULTILINE)
# A name wrapped onto a second line is accepted only when a definition follows it
# ("... and Nordvik\nBygg AB (the "Supplier")"); otherwise the next line is a new sentence.
WRAPPED = re.compile(_ENUM + rf"(?P<v>{_BODY}\n{_CHUNK}+?{_PARTS})" + r"(?=\s*(?:\(|\"|“))")

# "between" may be glued to the name by OCR ("BetweenRegional ...").
ANCHOR = re.compile(
    r"(?P<prose>\b(?:by\s+and\s+between|by\s+and\s+among|between|among)"
    r"(?:\b|(?=(?-i:[A-ZÅÄÖÉÜ])))\s*:?\s*)"
    r"|(?P<label>\bparties\s*:\s*)",
    re.IGNORECASE,
)
_AGREEMENT_WORD = re.compile(
    r"\b(?:agreement|contract|memorandum|understanding|lease|amendment|entered|made|dated|"
    r"executed)\b", re.IGNORECASE)
_SEGMENT_END = re.compile(r"\b(?:whereas|recitals|now,?\s+therefore|background|witnesseth)\b",
                          re.IGNORECASE)
LABEL = re.compile(r"\bparty\s+(?P<which>a|b)\b(?:\s*\([^()\n]{0,30}\))?\s*:[ \t]*",
                   re.IGNORECASE)
# After a company suffix, a lower-case word or "of" starts a description or an address:
# "LEO PHARMA A/S of Industriparken 55", "BicycleTx Limited a company incorporated ...".
_DESCRIPTION_AFTER_SUFFIX = re.compile(rf"\b(?i:{_SUFFIX})\b\.?(?=\s+(?:[a-z]|(?i:of)\b))")
_AFTER_DESCRIPTION = re.compile(r"\)\s*,?\s*(?i:and)\s+|,\s*(?i:and)\s+")
_DIRECT_AND = re.compile(r"\s*,?\s*(?i:and)\s+")
_NOT_A_NAME = re.compile(
    r"\b(?:with respect to|regarding|shall|will|may|hereof|herein|hereto|hereunder|whereas|"
    r"pursuant|which|such|that|this agreement|subject matter|in respect of|including)\b",
    re.IGNORECASE)
_ROLE_ONLY = {"parties", "party", "each other", "them", "us", "you", "we", "both parties"}


@dataclass(frozen=True)
class PartyMatch:
    raw: str
    start: int
    end: int
    strength: float
    review_hint: str | None = None


def looks_like_a_party(raw: str) -> bool:
    s = re.sub(r"\s+", " ", raw).strip(" .,;:\"'")
    bare = re.sub(r"^the\s+", "", s, flags=re.IGNORECASE)
    if not 2 <= len(bare) <= 100 or len(bare.split()) > 12:
        return False
    if bare.casefold() in _ROLE_ONLY or _NOT_A_NAME.search(bare):
        return False
    return bare[0].isupper() or bare[0].isdigit()


def _at_line_end(text: str, pos: int) -> bool:
    rest = text[pos:pos + 200].lstrip(" \t")
    return rest[:1] in ("\n", "")


@dataclass(frozen=True)
class _Name:
    raw: str
    start: int
    end: int  # where the matched text ends; separators are searched from here


def _name_at(text: str, pos: int) -> _Name | None:
    # A valid party name is <= 100 chars; bounding the match window prevents quadratic backtracking
    # over long whitespace or text runs.
    window = text[pos:pos + 300]
    m = ONE_LINE.match(window)
    if m and _at_line_end(text, pos + m.end("v")):
        wrapped = WRAPPED.match(window)
        if wrapped and looks_like_a_party(wrapped["v"]):
            m = wrapped
    if not m or not looks_like_a_party(m["v"]):
        return None
    end = pos + m.end("v")
    if re.match(r"\s*\(as defined", text[end:end + 40]):
        return None  # a defined term ("Support Services (as defined below)"), not a party
    raw = m["v"].rstrip()
    cut = _DESCRIPTION_AFTER_SUFFIX.search(raw)
    if cut:
        raw = raw[:cut.end()]
    return _Name(raw, pos + m.start("v"), end)


def _segment_end(text: str, start: int) -> int:
    m = _SEGMENT_END.search(text, start, start + SEGMENT_CHARS)
    return m.start() if m else min(len(text), start + SEGMENT_CHARS)


def _second_party(text: str, first: _Name, limit: int) -> _Name | None:
    direct = _DIRECT_AND.match(text, first.end)
    if direct:
        m = _name_at(text, direct.end())
        if m:
            return m
    for sep in _AFTER_DESCRIPTION.finditer(text, first.end, limit):
        m = _name_at(text, sep.end())
        if m and m.raw != first.raw:
            return m
    return None


def _match(m: _Name, strength: float, hint: str | None = None) -> PartyMatch:
    return PartyMatch(m.raw, m.start, m.start + len(m.raw), strength, hint)


def find_labelled(text: str) -> tuple[PartyMatch | None, PartyMatch | None]:
    """"Party A: <name>" / "Party B: <name>", anywhere in the text (first of each)."""
    found: dict[str, PartyMatch] = {}
    for label in LABEL.finditer(text):
        which = label["which"].lower()
        if which in found:
            continue
        m = _name_at(text, label.end())
        if m:
            found[which] = _match(m, 0.96)
    return found.get("a"), found.get("b")


def find_parties(text: str) -> tuple[PartyMatch | None, PartyMatch | None]:
    """(party_a, party_b) from the first preamble that yields a plausible first party."""
    head = text[:PREAMBLE_CHARS]
    for anchor in ANCHOR.finditer(head):
        if anchor["prose"] and not _AGREEMENT_WORD.search(head, max(0, anchor.start() - 300),
                                                         anchor.start()):
            continue
        first = _name_at(text, anchor.end())
        if not first:
            continue
        limit = _segment_end(text, first.end)
        second = _second_party(text, first, limit)
        party_a = _match(first, 0.9)
        if not second:
            return party_a, None
        # A prose sentence that stops at a line end may have cut the name off.
        if anchor["prose"] and _at_line_end(text, second.end):
            return party_a, _match(second, 0.6, "possibly_truncated")
        strength = 0.88 if text[second.end:].lstrip(" \t").startswith(".") else 0.9
        return party_a, _match(second, strength)
    return None, None
