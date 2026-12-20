"""Real letters from Swedish authorities: consultation responses (remissvar) on regeringen.se.

Plan: docs/evaluation/external-letters.md. Swedish authorities' statements have no copyright
(Copyright Act 1960:729, section 9), so these letters may train a model that is published.
Only responses whose sender is on SCB's register of state authorities are used; responses from
companies, associations and municipalities are not.

This module only parses pages and makes the fixed choices (which letters, which split). The
network part is scripts/fetch_letters.py. Everything it reads from the sites is untrusted text.
"""

from __future__ import annotations

import html
import random
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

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
