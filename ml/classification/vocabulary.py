"""Keep names from third-party text out of a model's vocabulary (ADR 0011).

A word vocabulary is a list of the words and word pairs seen in training, readable by
anyone who opens the model file. Trained on CUAD, it held real people's names from the
contracts' signature blocks. A document-type classifier has no use for names, so terms that
look like names in third-party text are excluded before the vocabulary is chosen:

* a word the third-party text doesn't write as a plain lower-case word at least
  `MIN_LOWER_CASE` times (people, companies and places are written capitalised; a single
  lower-case use can be a typo, OCR or part of an identifier), and
* a word inside an email or web address there,

unless the synthetic training text uses the same term. The model stores only the vocabulary
it keeps, never the excluded terms.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable

from ml.preprocessing.text import normalize_for_classification

_TOKEN = re.compile(r"(?u)\b\w\w+\b")  # scikit-learn's default token pattern
_DIGITS = re.compile(r"\d")
_NON_WORD = re.compile(r"[^\w\s%]+")
_ADDRESS = re.compile(r"\S+@\S+|\b(?:https?://|www\.)\S+", re.IGNORECASE)
_EDGE_PUNCTUATION = "\"'()[]{}<>.,;:!?"
MIN_LOWER_CASE = 3


def _tokens(text: str) -> list[str]:
    """Tokens as the vectorizer sees them, before lowercasing."""
    text = _DIGITS.sub("0", unicodedata.normalize("NFKC", text))
    return _TOKEN.findall(_NON_WORD.sub(" ", text))


def name_like_tokens(texts: Iterable[str]) -> set[str]:
    """Lowercased tokens that these texts don't write as a plain lower-case word at least
    `MIN_LOWER_CASE` times, or use in an address."""
    seen: set[str] = set()
    lower: Counter[str] = Counter()
    in_address: set[str] = set()
    for text in texts:
        seen.update(t.lower() for t in _tokens(text) if not t.isdigit())
        for chunk in text.split():
            word = chunk.strip(_EDGE_PUNCTUATION)
            if word.isalpha() and word.islower():
                lower[word] += 1
        for address in _ADDRESS.findall(text):
            in_address.update(t.lower() for t in _tokens(address))
    return {t for t in seen if lower[t] < MIN_LOWER_CASE} | in_address


def word_terms(text: str, ngram_range: tuple[int, int]) -> set[str]:
    """The word n-grams the classifier's word vectorizer would extract from this text."""
    tokens = _TOKEN.findall(normalize_for_classification(text))
    lo, hi = ngram_range
    return {" ".join(tokens[i:i + n]) for n in range(lo, hi + 1)
            for i in range(len(tokens) - n + 1)}


def excluded_terms(third_party: Iterable[str], synthetic: Iterable[str],
                   ngram_range: tuple[int, int]) -> set[str]:
    """Third-party terms containing a name-like token, unless synthetic text has the term."""
    third_party = list(third_party)
    names = name_like_tokens(third_party)
    synthetic_terms: set[str] = set()
    for text in synthetic:
        synthetic_terms |= word_terms(text, ngram_range)
    out: set[str] = set()
    for text in third_party:
        for term in word_terms(text, ngram_range):
            if term not in synthetic_terms and any(t in names for t in term.split()):
                out.add(term)
    return out
