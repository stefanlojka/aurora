"""The header of an email printed above an invoice.

"From: Nora Berg nora@example.org", "Subject: ...", "Date: ...", "To: ...": who passed the invoice on,
and when. Neither is the supplier or the invoice's date, so none of an invoice's values is read there.
A letter or an invoice can start with "From:", "To:" and "Date:" too; an email also has a subject and
an email address beside "From:" or "To:".
"""

from __future__ import annotations

import re

_LABEL = re.compile(
    r"[ \t]*(?P<label>from|to|cc|bcc|date|sent|subject|reply-to|attachments?)[ \t]*:(?P<rest>[^\n]*)",
    re.IGNORECASE)
_ADDRESS = re.compile(r"[\w.+%\-]+@[\w\-]+(?:\.[\w\-]+)+")
# Lines between two labels: the rest of a long subject or of several addresses.
_BETWEEN = 1


def find(text: str) -> tuple[int, int] | None:
    """(start, end) of the first email header on a page."""
    run: list[tuple[str, str]] = []
    start = end = at = gap = 0
    for line in [*text.splitlines(keepends=True), ""]:
        m = _LABEL.match(line)
        if m and (label := m["label"].lower()) not in {seen for seen, _ in run}:
            if not run:
                start = at
            run.append((label, m["rest"]))
            end, gap = at + len(line.rstrip("\n")), 0
        elif run and line.strip():
            gap += 1
        if run and (gap > _BETWEEN or not line):
            if _is_email(run):
                return start, end
            run, gap = [], 0
        at += len(line)
    return None


def _is_email(run: list[tuple[str, str]]) -> bool:
    labels = dict(run)
    return ({"from", "subject"} <= labels.keys() and bool(labels.keys() & {"date", "sent", "to"})
            and any(_ADDRESS.search(labels.get(side, "")) for side in ("from", "to")))


def without(text: str) -> str:
    """The page with blanks in place of the headers, so that everything else stays where it was."""
    while found := find(text):
        start, end = found
        text = text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]
    return text
