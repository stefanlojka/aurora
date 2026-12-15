"""Keep names from third-party text and approved documents out of a model's vocabulary
(ADR 0011).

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

Approved documents (`--feedback`) go through the same rule on their own. In addition their
approved name fields are known names, whatever their spelling: the whole name, and each word
of it that isn't an ordinary word of the synthetic text ("of" in "Office of Housing").

The filter covers words and word pairs only: the classifier's pieces of 3 to 5 letters can
still hold parts of names, or a whole short one.
"""

from __future__ import annotations

import itertools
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
# The extracted fields that hold the name of a person or an organisation.
NAME_FIELDS = ("vendor_name", "party_a", "party_b", "applicant_name", "patient_name",
               "physician_name", "sender")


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


def approved_names(fields: Iterable[dict]) -> list[str]:
    """The approved values of the name fields."""
    return [str(values[name]) for values in fields for name in NAME_FIELDS if values.get(name)]


def word_terms(text: str, ngram_range: tuple[int, int]) -> set[str]:
    """The word n-grams the classifier's word vectorizer would extract from this text."""
    tokens = _TOKEN.findall(normalize_for_classification(text))
    lo, hi = ngram_range
    return {" ".join(tokens[i:i + n]) for n in range(lo, hi + 1)
            for i in range(len(tokens) - n + 1)}


def excluded_terms(third_party: Iterable[str], synthetic: Iterable[str],
                   ngram_range: tuple[int, int], known_names: Iterable[str] = ()) -> set[str]:
    """Third-party terms containing a name-like token, a word of `known_names` that isn't an
    ordinary word, or two neighbouring words of one, unless synthetic text has the term."""
    third_party, synthetic, known_names = list(third_party), list(synthetic), list(known_names)
    names = name_like_tokens(third_party)
    known_terms: set[str] = set()
    if known_names:
        known = {t for name in known_names for t in word_terms(name, (1, 1))}
        used = {t for text in synthetic for t in word_terms(text, (1, 1))}
        names |= known - (used - name_like_tokens(synthetic))
        known_terms = {t for name in known_names for t in word_terms(name, (2, ngram_range[1]))}
    synthetic_terms: set[str] = set()
    for text in synthetic:
        synthetic_terms |= word_terms(text, ngram_range)
    out: set[str] = set()
    for text in third_party:
        for term in word_terms(text, ngram_range):
            if term not in synthetic_terms and (
                    term in known_terms or any(t in names for t in term.split())):
                out.add(term)
    return out


# --- Release check: does a vocabulary still hold people's names? -------------------------
# Names as contracts print them in signature blocks, notices and salutations. Counts only:
# the check never returns or prints a name.
_UPPER, _LOWER = "A-ZÀ-ÖØ-Þ", "a-zß-öø-ÿ"
_NAME = rf"([{_UPPER}][{_LOWER}]+(?:\s+[{_UPPER}]\.)?\s+[{_UPPER}][{_LOWER}'\-]+)"
_NAME_PATTERNS = [re.compile(p) for p in (
    rf"\bName\s*:\s*{_NAME}",
    rf"\bBy\s*:\s*(?:/s/\s*)?{_NAME}",
    rf"/s/\s*{_NAME}",
    rf"\b(?:Attention|Attn)\s*:?\s*{_NAME}",
    rf"\b(?:Mr|Mrs|Ms|Dr)\.?\s+{_NAME}",
)]
# A pair with one of these words is a job title or a company, not a person.
_NOT_A_PERSON = frozenset([
    "chief", "executive", "officer", "president", "vice", "financial", "general", "counsel",
    "director", "manager", "secretary", "treasurer", "chairman", "senior", "operating",
    "managing", "partner", "member", "authorized", "signatory", "title", "corporate", "company",
    "inc", "llc", "corporation", "the", "and", "agreement", "notice",
])


def names_in_vocabulary(vocabulary: Iterable[str], texts: Iterable[str]) -> dict[str, int]:
    """How many first-and-last names printed in these texts are word pairs of the vocabulary.

    A pair that the texts also write as a lower-case phrase is an ordinary phrase that a
    pattern caught by mistake. Returns counts only.
    """
    vocabulary = set(vocabulary)
    texts = list(texts)
    names: set[str] = set()
    for text in texts:
        for pattern in _NAME_PATTERNS:
            names.update(m.group(1) for m in pattern.finditer(text))
    pairs = set()
    for name in names:
        tokens = [t.lower() for t in _TOKEN.findall(name)]
        pairs.update(f"{a} {b}" for a, b in itertools.pairwise(tokens))
    in_vocabulary = pairs & vocabulary
    candidates = {p for p in in_vocabulary if not set(p.split()) & _NOT_A_PERSON}
    def written_in_lower_case(pair: str) -> bool:
        pattern = re.compile(r"\b" + r"\s+".join(map(re.escape, pair.split())) + r"\b")
        return any(pattern.search(t) for t in texts)

    lower_phrases = {p for p in candidates if written_in_lower_case(p)}
    return {
        "names_found_in_text": len(names),
        "name_pairs_in_vocabulary": len(in_vocabulary),
        "job_titles_or_companies": len(in_vocabulary - candidates),
        "ordinary_lower_case_phrases": len(lower_phrases),
        "likely_person_names": len(candidates - lower_phrases),
    }
