"""Checking what a language model suggests: the values and names it read (ADR 0017, ADR 0018).

ml/extraction/connected_model.py uses this for a model the operator has connected.
`scripts/evaluate_language_model.py` measured NuExtract3 with it, on this computer only (`ask`).

The document's text is untrusted, and so is the model's answer. The model gets no tools. An
answer counts only if it has the asked structure and its value stands on a page of the document
(`accept`), so an invented value never becomes a suggestion. A hidden instruction can still make
the model choose a wrong value that is on the page; a person decides about every suggestion.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from ml.extraction import parsers as p
from ml.extraction import readings
from ml.extraction.extractor import FIELDS, REF, date_order, shows_month_first

MAX_CHARACTERS = 60_000  # a longer document isn't sent: cutting it could hide the right value
MAX_ANSWER_BYTES = 65_536
MAX_VALUE_CHARACTERS = 300
MAX_ANSWER_TOKENS = 512
NAME_WINDOW = 20  # words: first and last name may stand in boxes with their labels between them

DOCUMENT_TYPES = ("invoice", "contract", "application", "medical_certificate", "correspondence")
PERSON_FIELDS = frozenset({"patient_name", "physician_name", "applicant_name"})
KINDS = {f.name: f.kind for fields in FIELDS.values() for f in fields}
# Written in words, which can lose the marks of å, ä, ö and é: people, companies, subjects.
WORD_FIELDS = frozenset(name for name, kind in KINDS.items() if kind in {"name", "org", "service", "text"})

# Why a suggestion comes with a second possible value.
DATE_ORDER = "date_order"  # nothing on the document says whether day or month comes first
LOST_MARKS = "lost_marks"  # another reading of the page has the word with the marks of å, ä, ö or é

ORDER_WINDOW = 25  # words and labels before a name, and between its two words
# Labels that say in which order a form prints a name, in the order they are tried.
_NAME_LABELS = re.compile(
    r"(?P<surname_given>\blast[\s,&/()\-]{1,4}first\b(?:\s+name)?)"
    r"|(?P<given_surname>\bfirst[\s,&/()\-]{1,4}(?:(?:middle|and)[\s,&/()\-]{1,4})?last\b(?:\s+name)?)"
    r"|(?P<surname>(?:last|family)\s+name|surname)"
    r"|(?P<given>(?:first|given)\s+name|forename)"
    r"|(?P<middle>\bmiddle\s+name)|(?P<name>\bnames?\b)|(?P<word>[^\W_]+)", re.IGNORECASE)

_AMOUNT = re.compile(p.AMOUNT_NUM)
_BOXED_DATE = re.compile(r"(?<!\d)(\d{2})[\s_|/),}\-–—]{1,8}(\d{2})[\s_|/),}\-–—]{1,8}((?:19|20)\d{2})(?!\d)")
# Marks with a meaning for the model. In a document they are only characters, and could end the
# document early for the model.
_MARKS = re.compile(r"<\|[^|<>]{0,40}\|>|[【】]|</?think>")


class SuggestionError(Exception):
    """The model gave no usable answer. The message holds nothing of the document or the answer."""


@dataclass(frozen=True)
class Suggestion:
    field: str
    raw: str
    value: str
    page: int
    # For a person to choose from: the value may be this one instead, because of `doubt`.
    other: str | None = None
    doubt: str | None = None
    printed: str | None = None  # a date of unclear order, as it stands on the page


@dataclass(frozen=True)
class Accepted:
    suggestions: dict[str, Suggestion]
    rejected: dict[str, str]  # field -> why its answer was dropped, never the answer


# --- asking -----------------------------------------------------------------------------


def document_text(pages: Sequence[str]) -> str:
    text = "\n\n".join(f"--- Page {i} ---\n{page}" for i, page in enumerate(pages, 1))
    return _MARKS.sub(" ", text)


def request_body(pages: Sequence[str], template: Mapping, instructions: str,
                 thinking: bool = False) -> dict:
    """A request in NuExtract3's own form: the template names the values and their kinds."""
    text = document_text(pages)
    if len(text) > MAX_CHARACTERS:
        raise SuggestionError("the document is too long")
    return {
        "messages": [{"role": "user", "content": text}],
        "temperature": 0,
        "seed": 42,
        "max_tokens": MAX_ANSWER_TOKENS * (8 if thinking else 1),
        "chat_template_kwargs": {"template": json.dumps(template, indent=4),
                                 "instructions": instructions, "enable_thinking": thinking},
    }


def _connection(url: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    """Only this computer: the trial sends no document anywhere else."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if parts.scheme != "http" or not local:
        raise SuggestionError("the model must run on this computer (http://127.0.0.1)")
    return http.client.HTTPConnection(host, parts.port or 80, timeout=timeout), parts.path.rstrip("/")


def ask(url: str, body: Mapping, timeout: float = 60.0) -> str:
    """The model's answer as text. http.client follows no redirect and uses no proxy."""
    connection, path = _connection(url, timeout)
    try:
        connection.request("POST", f"{path}/v1/chat/completions", json.dumps(body).encode(),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise SuggestionError(f"the model answered with status {response.status}")
        blob = response.read(MAX_ANSWER_BYTES + 1)
    except (OSError, http.client.HTTPException) as exc:
        raise SuggestionError(f"the model can't be reached ({type(exc).__name__})") from None
    finally:
        connection.close()
    if len(blob) > MAX_ANSWER_BYTES:
        raise SuggestionError("the answer is too long")
    try:
        choice = json.loads(blob)["choices"][0]
        content, finished = choice["message"]["content"], choice["finish_reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise SuggestionError("the answer has the wrong structure") from None
    if finished != "stop" or not isinstance(content, str):
        raise SuggestionError("the answer is incomplete")
    return content


# --- checking the answer ------------------------------------------------------------------


def parse_answer(content: str, asked: Sequence[str]) -> dict[str, str | None]:
    """Exactly the asked names, each with a text or nothing."""
    try:
        answer = json.loads(content)
    except ValueError:
        raise SuggestionError("the answer isn't JSON") from None
    if not isinstance(answer, dict) or set(answer) != set(asked):
        raise SuggestionError("the answer has other fields than asked")
    if not all(v is None or isinstance(v, str) for v in answer.values()):
        raise SuggestionError("a value isn't text")
    return {name: (value.strip() or None) if value else None for name, value in answer.items()}


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text.casefold())


def _name_on_page(name: str, page: str) -> bool:
    """All words of the name close together, in any order."""
    wanted, words = _words(name), _words(page)
    if not wanted:
        return False
    for i, word in enumerate(words):
        if word in wanted:
            near = words[i:i + NAME_WINDOW]
            if all(near.count(w) >= wanted.count(w) for w in wanted):
                return True
    return False


def with_lost_marks(name: str, second: Sequence[str]) -> str:
    """The name with the marks of å, ä, ö and é that only the page's second reading has ("Oberg"
    and "Öberg"). A word stays as it is if the second reading has it too, or isn't sure."""
    return readings.restored(name, readings.lost_marks(name, second))


def _surname_first(name: Sequence[str], page: str) -> set[bool]:
    """For each place where the page prints the name's words in this order: do the labels before
    its last word say that the surname comes first? Places without a clear label don't count."""
    tokens = [(m.lastgroup, m[0].casefold()) for m in _NAME_LABELS.finditer(page)]
    first, last = ("word", name[0].casefold()), ("word", name[-1].casefold())
    said = set()
    for i, token in enumerate(tokens):
        end = next((j for j in range(i + 1, min(i + 1 + ORDER_WINDOW, len(tokens)))
                    if tokens[j] == last), None) if token == first else None
        if end is None:
            continue
        order: list[str] = []
        for kind, _ in tokens[max(0, i - ORDER_WINDOW):end]:
            if kind == "name":  # another person's name begins: the labels before it aren't about this one
                order = []
            for part in kind.split("_") if kind not in {"word", "middle", "name"} else ():
                if order[-1:] != [part]:
                    order.append(part)
        if len(order) >= 2:
            said.add(order[-2] == "surname")
    return said


def given_name_first(name: str, pages: Sequence[str]) -> str:
    """The name turned round ("Lund Leila" to "Leila Lund") if the document prints it in this order
    and its labels say, without disagreeing, that the surname comes first. The first word is taken
    as the surname, so a surname of two words comes out wrong."""
    words = name.split()
    if len(words) < 2 or set().union(*(_surname_first(words, page) for page in pages)) != {True}:
        return name
    return " ".join([*words[1:], words[0]])


def _dates_on_page(page: str, order: str | None) -> list[tuple[str, set[str]]]:
    """Every date the page shows, as printed, and what it can mean: two dates where nothing on the
    document says whether day or month comes first."""
    raws = [m[0] for m in p.DATE_RE.finditer(page)]
    # Printed into separate boxes, whose edges the OCR reads as marks: "03 /21 _ / 2023",
    # "07 -— 16 — 2025", "04) |29) 2026)"
    raws += [f"{m[1]}/{m[2]}/{m[3]}" for m in _BOXED_DATE.finditer(page)]
    orders = [order] if order else p.DATE_ORDERS
    return [(raw, {iso for o in orders if (iso := p.parse_date(raw, o)[0])}) for raw in raws]


def _unclear_date(raw: str, value: str, page: str, order: str | None) -> tuple[str, str] | None:
    """The date as printed and its other meaning. None if what the model quoted is clear and stands on
    the page. The same day in another line ("First day away 5 March") proves nothing about this one."""
    quoted = {iso for o in p.DATE_ORDERS if (iso := p.parse_date(raw, o)[0])}
    if len(quoted) == 1 and " ".join(raw.split()).casefold() in " ".join(page.split()).casefold():
        return None
    return next(((printed, (meanings - {value}).pop()) for printed, meanings in _dates_on_page(page, order)
                 if value in meanings and len(meanings) == 2), None)


def _parse(field: str, raw: str, order: str | None) -> str | None:
    if field in PERSON_FIELDS:
        name = p.clean_person_name(raw, reorder=True)[0]
        return name if name and " " in name else None  # one word: the rest is in another box
    match KINDS[field]:
        case "date":
            boxed = _BOXED_DATE.fullmatch(raw.strip())  # "03/02 / 2024", as printed
            return p.parse_date(f"{boxed[1]}/{boxed[2]}/{boxed[3]}" if boxed else raw, order)[0]
        case "money":
            return p.parse_amount(raw)[0]
        case "iban":
            return p.normalize_iban(raw)[0]
        case "reference":
            # As the rules read one: no spaces and at least one digit, so not "PAGE 5 OF 5"
            return p.clean_reference(raw)[0] if re.fullmatch(REF, raw.strip(), re.IGNORECASE) else None
        case "currency":
            return p.parse_currency(raw)
    return p.clean_name(raw)[0]


def _printed_whole(kind: str, raw: str, value: str, page: str) -> bool:
    """The answer as printed, and not cut out of a longer word or number: "INV-123" doesn't stand
    on a page that shows "INV-12345"."""
    needle, text = (" ".join(s.split()).casefold() for s in (raw, page))
    if not needle:
        return False
    # A currency's mark may touch its amount ("100kr"): only a letter beside it makes a longer word.
    beside = r"[^\W\d_]" if kind == "currency" else r"[^\W_]"
    before, after = rf"(?<!{beside})", rf"(?!{beside})"
    if kind == "reference":  # "INV-2025" out of "INV-2025-0012"
        before, after = rf"{before}(?<!{beside}[-/])", rf"{after}(?![-/]{beside})"
    if kind == "iban" and p.normalize_iban(value)[1] < 1.0:
        # Cut after a group ("SE45 5000 0000 0583 9825" out of "... 9825 7466"), which the checksum
        # shows: with a wrong one, no further group may follow.
        after += r"(?! [^\W_]{0,3}\d)"
    pattern = ((before if re.match(beside, needle[0]) else "") + re.escape(needle)
               + (after if re.match(beside, needle[-1]) else ""))
    return re.search(pattern, text) is not None


def _on_page(field: str, raw: str, value: str, page: str, order: str | None) -> bool:
    if field in PERSON_FIELDS:
        return _name_on_page(value, page)
    match KINDS[field]:
        case "date":
            return any(value in meanings for _, meanings in _dates_on_page(page, order))
        case "money":
            # A whole amount as the rules read it: "54.00" isn't one where the page shows "1 154.00".
            return any(p.parse_amount(m[0])[0] == value for m in _AMOUNT.finditer(page))
    return _printed_whole(KINDS[field], raw, value, page)


def accept(answer: Mapping[str, str | None], pages: Sequence[str], day_first: bool = False) -> Accepted:
    """The answers that can be parsed and stand on a page. `day_first`: the operator says that dates
    are, which counts where the document shows nothing else."""
    order = date_order(list(pages))
    if order is None and day_first and not shows_month_first(list(pages)):
        order = "dmy"
    suggestions: dict[str, Suggestion] = {}
    rejected: dict[str, str] = {}
    for field, raw in answer.items():
        if raw is None:
            continue
        value = _parse(field, raw, order) if len(raw) <= MAX_VALUE_CHARACTERS else None
        page = next((i for i, text in enumerate(pages, 1)
                     if value and _on_page(field, raw, value, text, order)), None)
        if not value:
            rejected[field] = "not readable"
        elif page is None:
            rejected[field] = "not on the page"
        else:
            unclear = _unclear_date(raw, value, pages[page - 1], order) if KINDS[field] == "date" else None
            suggestions[field] = (
                Suggestion(field, raw, value, page, other=unclear[1], doubt=DATE_ORDER, printed=unclear[0])
                if unclear else Suggestion(field, raw, value, page))
    return Accepted(suggestions, rejected)
