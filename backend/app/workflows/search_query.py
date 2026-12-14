"""What somebody typed, as queries for PostgreSQL (docs/architecture/search.md).

PostgreSQL parses the text. This module only changes single words in the result, so quotation
marks, `or` and `-word` work as `websearch_to_tsquery` defines them, and no input can break the
query.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from sqlalchemy import ColumnElement, Text, cast, func, select, text
from sqlalchemy.orm import Session

CONFIG = "aurora"  # migration 0006: like `simple`, without accents
MIN_LETTERS = 4  # shorter words would match the beginning of too many others
MIN_PIECE = 4  # the same for parts of values and file names

# A tsquery as text: quoted words (' and \ are doubled in them), operators, parentheses.
_TOKEN = re.compile(r"'(?:[^'\\]|''|\\\\)*'|<->|<\d+>|[!&|()]")
_STEMS = text("""
    SELECT word, ARRAY(SELECT unaccent(s) FROM unnest(ts_lexize('english_stem', word)) s),
                 ARRAY(SELECT unaccent(s) FROM unnest(ts_lexize('swedish_stem', word)) s)
    FROM unnest(CAST(:words AS text[])) word
""")


class SearchQuery(NamedTuple):
    exact: str  # the words as typed, apart from accents
    broad: str  # other forms of the words too; finds everything `exact` finds


def build(session: Session, typed: str) -> SearchQuery:
    typed = _clean(typed)
    exact, accented = session.execute(select(
        cast(func.websearch_to_tsquery(CONFIG, typed), Text),
        cast(func.websearch_to_tsquery("simple", typed), Text),
    )).one()
    tokens, originals = _TOKEN.findall(exact), _TOKEN.findall(accented)
    if len(tokens) != len(originals):
        return SearchQuery(exact, exact)
    # The stemmers need the accents: "ansökan" has another stem than "ansokan".
    words = {i: originals[i].strip("'") for i in range(len(tokens)) if _may_vary(tokens, i)}
    stems = {}
    if words:
        rows = session.execute(_STEMS, {"words": sorted(set(words.values()))})
        stems = {word: _stems(english, swedish) for word, english, swedish in rows}
    for i, word in words.items():
        tokens[i] = _forms(tokens[i].strip("'"), stems[word])
    return SearchQuery(exact, " ".join(tokens))


def contains(column: ColumnElement, typed: str) -> ColumnElement | None:
    """Whether the column contains the typed text as one piece, ignoring case, accents and spaces:
    "SE45 5000" is in "SE4550000000058398257466". None when the text is too short for that."""
    piece = "".join(_clean(typed).replace('"', " ").split())
    if len(piece) < MIN_PIECE:
        return None
    # Not LIKE: a typed % or _ would need escaping.
    return func.strpos(_plain(func.replace(column, " ", "")), _plain(piece)) > 0


def _plain(value) -> ColumnElement:
    return func.lower(func.unaccent(value))


def _clean(typed: str) -> str:
    return typed.replace("\0", " ")  # PostgreSQL refuses it


def _may_vary(tokens: list[str], i: int) -> bool:
    """A word of at least four letters that is neither excluded nor part of a phrase."""
    around = tokens[max(i - 1, 0):i + 2]
    return (tokens[i].strip("'").isalpha() and len(tokens[i]) - 2 >= MIN_LETTERS
            and tokens[i - 1:i] != ["!"] and not any(t.startswith("<") for t in around))


def _stems(english: list[str], swedish: list[str]) -> set[str]:
    # English stems have an i for the y of the base form: parties -> parti, party.
    stems = {*english, *swedish, *(s[:-1] + "y" for s in english if s.endswith("i"))}
    return {s for s in stems if s.isalpha() and len(s) > 1}


def _forms(word: str, stems: set[str]) -> str:
    """The word and its stems, each also as the beginning of a longer word unless it is short."""
    forms = {word, *stems}
    beginnings = {f for f in forms if len(f) >= MIN_LETTERS}
    needed = sorted(f for f in forms if not any(f != b and f.startswith(b) for b in beginnings))
    return "( " + " | ".join(f"'{f}':*" if f in beginnings else f"'{f}'" for f in needed) + " )"
