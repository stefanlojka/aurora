"""Real letters from Swedish authorities: consultation responses (remissvar) on regeringen.se.

Plan: docs/evaluation/external-letters.md. Swedish authorities' statements have no copyright
(Copyright Act 1960:729, section 9), so these letters may train a model that is published.
Only responses whose sender is on SCB's register of state authorities are used; responses from
companies, associations and municipalities are not.

This module parses pages, makes the fixed choices (which letters, which split) and loads the
letters for the evaluation, with the text the production OCR read from them
(scripts/ocr_external.py). The network part is scripts/fetch_letters.py. Everything it reads
from the sites or the PDFs is untrusted text.
"""

from __future__ import annotations

import hashlib
import html
import json
import random
import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from ml.datasets.cuad import ExternalDocument, ExternalSplit
from ml.datasets.sources import Source

LABEL = "correspondence"
SEED = 43
YEARS = range(2021, 2026)  # consultations published 2021 to 2025
MAX_PER_SENDER = 5
TEST_SHARE = 0.25

SITE = "https://www.regeringen.se"
REGISTER_URL = "https://myndighetsregistret.scb.se/Myndighet/HamtaMynd"
# SCB's groups of state authorities. Swedish missions abroad are left out: they don't answer
# consultations.
REGISTER_GROUPS = (
    "Statliga förvaltningsmyndigheter",
    "Myndigheter under riksdagen",
    "Statliga affärsverk",
    "AP-fonder",
    "Sveriges domstolar samt Domstolsverket",
)
ALLOWED_HOSTS = frozenset({"www.regeringen.se", "myndighetsregistret.scb.se"})

_CONSULTATION = re.compile(r"^https://www\.regeringen\.se/remisser/(\d{4})/\d{2}/[a-z0-9\-_.]+/?$")
_TAG = re.compile(r"<[^>]+>")
_PDF_SUFFIX = re.compile(r"\s*\(pdf[^)]*\)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Response:
    consultation: str
    url: str
    sender: str  # the link text, as regeringen.se names the organisation


def text(fragment: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", fragment)).split())


def normalize_name(name: str) -> str:
    """Compare organisation names by letters only: case, dashes and spacing don't matter."""
    name = _PDF_SUFFIX.sub("", name)
    name = re.sub(r"\.pdf$", "", name.strip(), flags=re.IGNORECASE)
    name = name.replace("\u2013", "-").replace("\u2014", "-")
    return " ".join(name.casefold().split())


def register_names(page: str) -> list[str]:
    """Names in one group of SCB's register (the HTML table its site returns)."""
    names = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if cells and (name := text(cells[0])):
            names.append(name)
    return names


def consultations(sitemap: str) -> list[str]:
    """Consultation pages published in YEARS, from regeringen.se's sitemap."""
    found = set()
    for loc in re.findall(r"<loc>([^<]+)</loc>", sitemap):
        loc = html.unescape(loc.strip())
        if (m := _CONSULTATION.match(loc)) and int(m[1]) in YEARS:
            found.add(loc)
    return sorted(found)


def responses(consultation: str, page: str) -> list[Response]:
    """The PDFs listed under the page's "Remissvar" heading, one per sender.

    Only that section: the letter of referral and the list of bodies asked come before it.
    """
    start = re.search(r"<h2[^>]*>\s*Remissvar\s*:?\s*</h2>", page)
    if not start:
        return []
    rest = page[start.end():]
    end = re.search(r"<h2[^>]*>", rest)
    section = rest[:end.start()] if end else rest
    found, seen = [], set()
    for href, label in re.findall(r"<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", section, re.S):
        url = urljoin(SITE + "/", html.unescape(href))
        if not url.lower().endswith(".pdf") or not allowed(url):
            continue
        sender = _PDF_SUFFIX.sub("", text(label))
        sender = re.sub(r"\.pdf$", "", sender, flags=re.IGNORECASE).strip()
        key = normalize_name(sender)
        if sender and key not in seen:
            seen.add(key)
            found.append(Response(consultation, url, sender))
    return found


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname in ALLOWED_HOSTS


def choose(found: list[Response], register: set[str]) -> dict[str, list[Response]]:
    """At most MAX_PER_SENDER letters per authority on the register, drawn per authority.

    Each authority gets its own random stream, so adding or losing another authority's letters
    doesn't change its choice.
    """
    by_sender: dict[str, list[Response]] = {}
    for r in found:
        key = normalize_name(r.sender)
        if key in register:
            by_sender.setdefault(key, []).append(r)
    chosen = {}
    for key, letters in sorted(by_sender.items()):
        letters = sorted(letters, key=lambda r: (r.consultation, r.url))
        if len(letters) > MAX_PER_SENDER:
            letters = sorted(random.Random(f"{SEED}:{key}").sample(letters, MAX_PER_SENDER),
                             key=lambda r: (r.consultation, r.url))
        chosen[key] = letters
    return chosen


def held_out_senders(senders: list[str]) -> set[str]:
    """A quarter of the authorities, drawn by name before any letter is opened."""
    names = sorted(set(senders))
    return set(random.Random(SEED).sample(names, round(len(names) * TEST_SHARE)))


# --- loading, for the evaluation (plan: phase 1) -----------------------------------------

SPLITS = ("train", "test")
OCR_DIR = "ocr"
GOLD_DIR = "gold"
# Hand labels of the test letters (docs/evaluation/external-letters.md, step 2).
GOLD_FIELDS = ("letter_date", "reference_number", "subject")
LABELLER = "the AI assistant that wrote the extraction rules, 2026-12-20"
# Phase 2, step 1: training letters labelled by hand for developing and checking Swedish rules,
# one per sender, drawn before any training letter was read.
SAMPLE_SEED = 44
SAMPLES = {"development": 100, "check": 50}
# The first check failed; a second attempt is checked on letters from 50 other training senders.
SECOND_CHECK_SEED = 45
SECOND_CHECK = 50
SOURCE = Source(
    name="letters",
    title="Swedish authorities' consultation responses (regeringen.se)",
    url=SITE + "/remisser/",
    sha256="",  # set by load(): the manifest's SHA-256, which pins every letter
    archive="manifest.json",
    license="no copyright (Copyright Act 1960:729, section 9: statements of Swedish authorities)",
    license_url="https://lagen.nu/1960:729",
    license_evidence="the Copyright Act on riksdagen.se, read 2026-12-19 "
                     "(docs/evaluation/external-letters.md)",
    homepage=SITE + "/remisser/",
    citation="Consultation responses published by the Government Offices of Sweden on "
             "regeringen.se, 2021 to 2025, from authorities on Statistics Sweden's register of "
             "state authorities",
    document_types=(LABEL,),
)


def letters_dir(data_dir: Path) -> Path:
    return data_dir / "letters"


def ocr_path(data_dir: Path, split: str) -> Path:
    return letters_dir(data_dir) / OCR_DIR / f"{split}.jsonl"


def gold_path(data_dir: Path, split: str) -> Path:
    return letters_dir(data_dir) / GOLD_DIR / f"{split}.jsonl"


def _gold(data_dir: Path, split: str, names: list[str]) -> tuple[dict[str, dict], str | None]:
    """Hand labels by file name, and the file's SHA-256; ({}, None) where none were written.

    Labels must cover every letter of the split, each once, and only the hand-labelled fields.
    """
    path = gold_path(data_dir, split)
    if not path.exists():
        return {}, None
    blob = path.read_bytes()
    labels: dict[str, dict] = {}
    for line in blob.decode().splitlines():
        rec = json.loads(line)
        if rec["doc"] in labels:
            raise ValueError(f"{path}: {rec['doc']} is labelled twice")
        named = set(rec["fields"]) | set(rec["excluded"])
        if named != set(GOLD_FIELDS) or set(rec["fields"]) & set(rec["excluded"]):
            raise ValueError(f"{path}: {rec['doc']} must give or leave out each of "
                             f"{', '.join(GOLD_FIELDS)} once")
        labels[rec["doc"]] = rec
    if sorted(labels) != sorted(names):
        raise ValueError(f"{path} doesn't cover the {split} letters")
    return labels, hashlib.sha256(blob).hexdigest()


def manifest(data_dir: Path) -> tuple[dict, str]:
    path = letters_dir(data_dir) / "manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run make fetch-letters")
    blob = path.read_bytes()
    return json.loads(blob), hashlib.sha256(blob).hexdigest()


def split_letters(data_dir: Path, split: str) -> tuple[list[dict], int]:
    """The split's letters, each file once (in manifest order), and how many were duplicates.

    An authority sometimes sent the same file to two consultations; it counts once.
    """
    m, _ = manifest(data_dir)
    chosen, seen, duplicates = [], set(), 0
    for letter in m["letters"]:
        if letter["split"] != split:
            continue
        if letter["sha256"] in seen:
            duplicates += 1
            continue
        seen.add(letter["sha256"])
        chosen.append(letter)
    return chosen, duplicates


def label_samples(data_dir: Path) -> dict[str, list[dict]]:
    """The training letters to label by hand: one letter from each of 150 training senders.

    The first 100 drawn are for developing rules, the other 50 for checking them once.
    """
    letters, _ = split_letters(data_dir, "train")
    by_sender: dict[str, list[dict]] = {}
    for letter in letters:
        by_sender.setdefault(letter["sender"], []).append(letter)
    rng = random.Random(SAMPLE_SEED)
    senders = rng.sample(sorted(by_sender), sum(SAMPLES.values()))
    drawn = [rng.choice(by_sender[s]) for s in senders]
    out, start = {}, 0
    for name, n in SAMPLES.items():
        out[name] = drawn[start:start + n]
        start += n
    return out


def second_check_sample(data_dir: Path) -> list[dict]:
    """A fresh check sample for a second attempt, after the first check was used up.

    One letter from each of 50 training senders that label_samples() didn't draw, drawn
    before any of their letters was read.
    """
    used = {x["sender"] for drawn in label_samples(data_dir).values() for x in drawn}
    letters, _ = split_letters(data_dir, "train")
    by_sender: dict[str, list[dict]] = {}
    for letter in letters:
        if letter["sender"] not in used:
            by_sender.setdefault(letter["sender"], []).append(letter)
    rng = random.Random(SECOND_CHECK_SEED)
    senders = rng.sample(sorted(by_sender), SECOND_CHECK)
    return [rng.choice(by_sender[s]) for s in senders]


def doc_name(letter: dict) -> str:
    return Path(letter["file"]).name


def documents(data_dir: Path, split: str) -> list[tuple[str, bytes]]:
    """(name, PDF bytes) of a split, for the OCR; refuses a file that isn't the pinned one."""
    out = []
    for letter in split_letters(data_dir, split)[0]:
        blob = (letters_dir(data_dir) / letter["file"]).read_bytes()
        if hashlib.sha256(blob).hexdigest() != letter["sha256"]:
            raise ValueError(f"{letter['file']} isn't the file pinned in the manifest")
        out.append((doc_name(letter), blob))
    return out


def _read_jsonl(path: Path) -> tuple[dict, list[dict]]:
    lines = path.read_text().splitlines()
    header = json.loads(lines[0])
    if header.get("kind") != "header":
        raise ValueError(f"{path} has no header line")
    return header, [json.loads(line) for line in lines[1:]]


def _load_split(data_dir: Path, split: str) -> tuple[list[ExternalDocument], dict, int]:
    path = ocr_path(data_dir, split)
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run make external-letters-ocr")
    letters, duplicates = split_letters(data_dir, split)
    header, records = _read_jsonl(path)
    by_doc = {r["doc"]: r for r in records}
    if sorted(by_doc) != sorted(doc_name(x) for x in letters):
        raise ValueError(f"{path} doesn't cover the {split} letters: read them again")
    gold, gold_sha = _gold(data_dir, split, [doc_name(x) for x in letters])
    docs = []
    for letter in letters:
        rec = by_doc[doc_name(letter)]
        if rec["sha256"] != letter["sha256"]:
            raise ValueError(f"{path}: {letter['file']} was read from a different file")
        pages = rec["pages"]
        # Known without reading the letter: who sent it, as regeringen.se names the
        # organisation, and the type, from the source. The rest is hand-labelled, where it is.
        labels = gold.get(doc_name(letter), {"fields": {}, "excluded": {}})
        docs.append(ExternalDocument(
            f"letters-{doc_name(letter)[:-4]}", "letters", LABEL, [p["text"] for p in pages],
            {"sender": letter["link_text"], **labels["fields"]}, [], dict(labels["excluded"]),
            page_confidences=[p["confidence"] for p in pages],
            page_words=[[tuple(w) for w in p["words"]] for p in pages],
            group=letter["sender"]))
    methods = Counter(p.get("method", "none") for r in records for p in r["pages"])
    excluded: Counter = Counter()
    for d in docs:
        excluded.update(f"{k}: {v}" for k, v in d.excluded.items())
    summary = {
        "n": len(docs),
        "senders": len({d.group for d in docs}),
        "duplicate_files": duplicates,
        "failed": sum("error" in r for r in records),
        "pages": dict(sorted(methods.items())),
        "excluded": dict(sorted(excluded.items())),
        "ocr": {k: header[k] for k in ("engine", "language", "psm", "reader")},
    }
    if gold_sha:
        summary["hand_labels"] = {
            "sha256": gold_sha, "labeller": LABELLER,
            "gold": {f: sum(f in d.fields for d in docs) for f in GOLD_FIELDS},
        }
    return docs, summary, duplicates


def load(data_dir: Path, splits: tuple[str, ...] = ("test",)) -> ExternalSplit:
    m, digest = manifest(data_dir)
    loaded = {s: _load_split(data_dir, s) for s in splits}
    info = {
        "source": "letters",
        "split": f"by sender: {m['test_senders']} authorities held out, drawn by name "
                 "before any letter was fetched",
        "manifest_sha256": digest,
        **{s: loaded[s][1] for s in splits},
    }

    def docs(split: str) -> list[ExternalDocument]:
        return loaded[split][0] if split in loaded else []

    return ExternalSplit("letters", docs("train"), docs("test"), info)


def source(data_dir: Path) -> Source:
    return replace(SOURCE, sha256=manifest(data_dir)[1])
