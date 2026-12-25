"""How well does the language model connected in .env read documents? (ADR 0018, `make llm-check`)

    python scripts/check_language_model.py [--copies 2]

Sends made-up documents only, and counts what a reviewer would be shown: which suggestions are right,
which are wrong, and what is missing. Two kinds of documents:

- layouts AURORA's rules know (ml/datasets, always there);
- forms the rules don't know, if they were prepared on this computer (`make trial-forms`). They
  matter more, because suggestions are for documents like these.

A date that can be read in two ways counts as a choice, neither right nor wrong. The warning about names
with lost letters needs a second reading of the page, which these documents don't have here.

NuExtract3 had 15.7% wrong suggestions on such forms, where 10% was allowed (docs/ai-ml.md). A
service outside this computer may charge for the requests. Nothing is stored.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]

from app.core.config import Settings, is_this_computer  # noqa: E402
from ml.datasets import build, trial_forms  # noqa: E402
from ml.extraction import connected_model  # noqa: E402
from ml.extraction.suggestions import SuggestionError  # noqa: E402
from scripts import evaluate_language_model as ev  # noqa: E402

STOP_AFTER = 3  # failures in a row: a wrong key or address fails every time


def connection(settings: Settings) -> connected_model.Connection:
    return connected_model.Connection(
        # Docker's name for this computer isn't known outside its containers.
        url=settings.llm_url.replace("//host.docker.internal", "//localhost"), model=settings.llm_model,
        api_key=settings.llm_api_key, style=settings.llm_style, options=settings.llm_option_values,
        timeout=settings.llm_timeout_seconds)


def known_layouts(copies: int) -> list:
    taken: Counter = Counter()
    out = []
    for d in build.build().validation:
        if taken[d.template] < copies and connected_model.known_fields(d.label):
            taken[d.template] += 1
            out.append(SimpleNamespace(label=d.label, pages=d.pages, fields=d.fields, group=d.template))
    return out


def unknown_forms(copies: int) -> list:
    try:
        return ev.set_documents(trial_forms.TRIAL_SETS, "trial", copies)
    except (OSError, SystemExit):
        return []


def ask_all(to: connected_model.Connection, docs: list) -> list[dict]:
    answers, failed = [], 0
    for n, doc in enumerate(docs, 1):
        started = time.monotonic()
        try:
            kind = connected_model.suggest_type(to, doc.pages)
            accepted = connected_model.suggest(to, doc.pages, connected_model.known_fields(doc.label))
            suggested = {f: s.value for f, s in accepted.suggestions.items() if not s.doubt}
            choices = {f: (s.value, s.other) for f, s in accepted.suggestions.items() if s.doubt}
            rejected, error = accepted.rejected, None
            failed = 0
        except SuggestionError as exc:
            kind, suggested, choices, rejected, error = None, {}, {}, {}, str(exc)
            failed += 1
        answers.append({"type": kind, "suggested": suggested, "choices": choices, "rejected": rejected,
                        "error": error, "seconds": round(time.monotonic() - started, 2)})
        print(f"\r{n} of {len(docs)}", end="", file=sys.stderr, flush=True)
        if failed == STOP_AFTER:
            raise SystemExit(f"\nstopped: {error}")
    print(file=sys.stderr)
    return answers


def choices(docs: list, answers: list[dict]) -> tuple[int, int]:
    """How many values the reviewer would choose from two, and how often the right one is there."""
    offered = [(doc.fields.get(f), two) for doc, a in zip(docs, answers, strict=True)
               for f, two in a["choices"].items() if doc.fields.get(f)]
    return len(offered), sum(truth in two for truth, two in offered)


def summary(name: str, counts: dict, offered: int = 0, with_right: int = 0) -> str:
    share = "none suggested" if counts["wrong_share"] is None else (
        f"{counts['wrong']} wrong ({counts['wrong_share']:.1%} of the suggestions)")
    text = (f"{name}: {counts['right']} of {counts['scored_values']} values right, {share}, "
            f"{counts['missing'] - offered} missing; {counts['seconds_median']} s per document")
    if offered:
        text += f"\n  {offered} dates offered in two readings, {with_right} of them with the right one"
    for error, times in counts["errors"].items():
        text += f"\n  {times} without an answer: {error}"
    return text


def types(docs: list, answers: list[dict]) -> str:
    right = sum(a["type"] == d.label for d, a in zip(docs, answers, strict=True))
    none = sum(a["type"] is None for a in answers)
    wrong = len(docs) - right - none
    return f"  Document type: {right} of {len(docs)} right, {wrong} wrong, {none} not named"


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--copies", type=int, default=2, help="documents of each layout (default 2)")
    args = parser.parse_args(argv)
    settings = settings or Settings()
    if not settings.llm_url:
        raise SystemExit("No language model is connected: set AURORA_LLM_URL in .env first")
    settings.check_language_model()
    where = "on this computer" if is_this_computer(settings.llm_url) else "outside this computer"
    print(f"{settings.llm_model} at {settings.llm_service} ({where}); made-up documents only")

    to = connection(settings)
    for name, docs in (("Known layouts", known_layouts(args.copies)),
                       ("Unknown forms", unknown_forms(args.copies))):
        if not docs:
            print(f"{name}: not prepared on this computer (make trial-forms), so not checked")
            continue
        answers = ask_all(to, docs)
        print(summary(name, ev.count(docs, answers), *choices(docs, answers)))
        print(types(docs, answers))
    return 0


if __name__ == "__main__":
    sys.exit(main())
