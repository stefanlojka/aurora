"""Measure a local language model that suggests values and a type (ADR 0017).

    python scripts/evaluate_language_model.py try --setting plain       # one copy of each training form
    python scripts/evaluate_language_model.py develop --setting plain   # five copies: the gate
    python scripts/evaluate_language_model.py gate                      # the second attempt: new copies
    python scripts/evaluate_language_model.py check                     # once, after the gate
    python scripts/evaluate_language_model.py trial-gate                # the new trial: 11 other forms
    python scripts/evaluate_language_model.py trial-check               # once, on 6 new forms

The rules of the measurement were written first: docs/ai-ml.md. The model
and the runner are pinned below and expected in the git-ignored data/models/. The script starts
the runner itself, without a network connection and only for this computer, and stops it again.

The second attempt restores lost marks in names from a second reading of the page, which the
worker-ocr image makes (`scripts/read_pages_again.py`), so it needs Docker. The new trial also
turns names round where the form asks for the surname first.

Answers are kept in the git-ignored data/cache/language-model/; only counts go to docs/evaluation.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import build, forms, layout_forms, trial_forms  # noqa: E402
from ml.evaluation.metrics import _eq  # noqa: E402
from ml.extraction import suggestions as sg  # noqa: E402
from ml.extraction.extractor import EXTRACTOR_VERSION, FIELDS, RuleBasedExtractor  # noqa: E402
from scripts.build_forms import blanks  # noqa: E402

MODELS = ROOT / "data" / "models"
CACHE = ROOT / "data" / "cache" / "language-model"
RESULTS = ROOT / "docs" / "evaluation"
DEVELOPMENT = RESULTS / "language-model-development.json"
CHECK = RESULTS / "language-model-check.json"
TRIAL = RESULTS / "language-model-trial.json"
PORT = 18080
CONTEXT = 20_480  # the longest development form has about 13,000 tokens

RUNNER = {"name": "llama.cpp", "version": "b13708", "archive": "llama.cpp/b13708.tar.gz",
          "sha256": "9ae6c3eceefd71c26280680c7bfe62ec4d7c881e08d54491541f85057709edf6"}
MODEL = {"name": "NuExtract3", "file": "nuextract3/NuExtract3-Q4_K_M.gguf",
         "source": "huggingface.co/numind/NuExtract3-GGUF",
         "revision": "28a1aae6288c5d50bdf999ca2e572240966d669b",
         "sha256": "7ee3c0ee9e5699a4391624ae758487f583f73b3242aa4e73dc2bb33e508d703e"}

# The pass marks and the gate, fixed on 2026-12-25 before the first run.
COPIES = 5  # of each training form, in development
SECOND_SETTING = "named-described"
SECOND_COPIES = (6, 10)  # the second attempt's gate: copies the model wasn't asked about before
TYPE_COPIES = 10  # of each validation form, for the type, which is only reported there
READERS = 3
SYNTHETIC_PER_LAYOUT = 20
MIN_RIGHT = 300
MAX_WRONG_SHARE = 0.10
MIN_TYPE_SHARE = 0.80
GATE_RIGHT_SHARE = 0.50
# The new trial's, approved on 2026-12-25 before anything of it ran.
TRIAL_GATE_COPIES = 5
TRIAL_MIN_RIGHT = 130
TRIAL_MIN_FORMS = 5  # of 6: so many forms must stay within MAX_WRONG_SHARE on their own
NOT_COUNTED = frozenset({"service_requested"})  # no right answer to compare with on these forms


@dataclass(frozen=True)
class Setting:
    described: bool = False  # a sentence about each asked field
    named: bool = False  # names that say what is meant, instead of AURORA's field names
    date_kind: str = "date"
    thinking: bool = False


GENERAL = "Use only what is filled in on the document. If a value isn't filled in, return null."
SETTINGS = {
    "plain": Setting(),
    "described": Setting(described=True),
    # NuExtract3 follows the names in the template and hardly the instructions.
    "named": Setting(named=True),
    "named-as-printed": Setting(named=True, date_kind="verbatim-string"),
    "named-described": Setting(named=True, described=True),
    "named-thinking": Setting(named=True, thinking=True),
}
NAMES = {
    "patient_name": "full_name_of_patient",
    "physician_name": "full_name_of_physician",
    "issue_date": "date_signed_by_physician",
    "incapacity_from": "first_day_unable_to_work",
    "incapacity_to": "last_day_unable_to_work",
    "application_number": "number_of_this_application",
    "applicant_name": "full_name_of_applicant",
    "application_date": "date_signed_by_applicant",
    "service_requested": "service_applied_for",
}
# What AURORA's fields mean, without naming any form.
DESCRIPTIONS = {
    "patient_name": "the person who was examined or is certified; not a family member or an employee "
                    "who cares for them",
    "physician_name": "the doctor or examiner who signs the document, without title",
    "issue_date": "the date next to the doctor's or examiner's signature; not a date of birth, of an "
                  "examination or of receipt, and not the edition date of the form",
    "incapacity_from": "the first day of the period in which the patient can't work; null if the "
                       "document states no such period",
    "incapacity_to": "the last day of that period; null if the document states no such period",
    "application_number": "the number given to this application; not the number of the form, of a "
                          "person or of an account",
    "applicant_name": "the person who applies; not a spouse, a representative or an official",
    "application_date": "the date next to the applicant's signature; not a date of birth, and not the "
                        "edition date of the form",
    "service_requested": "what is applied for",
}
TYPE_INSTRUCTIONS = (
    "document_type is what the document is: an invoice; a contract between two parties; an "
    "application, in which someone applies for or requests something; a medical_certificate, in "
    "which a doctor or other examiner states findings about a person's health; or "
    "correspondence, a letter.")


def asked_names(label: str, setting: Setting) -> dict[str, str]:
    """The name the model sees -> AURORA's field."""
    return {NAMES[f.name] if setting.named else f.name: f.name for f in FIELDS[label]}


def template(label: str, setting: Setting) -> dict[str, str]:
    return {name: setting.date_kind if sg.KINDS[field] == "date" else "verbatim-string"
            for name, field in asked_names(label, setting).items()}


def instructions(label: str, setting: Setting) -> str:
    if not setting.described:
        return GENERAL
    return "\n".join([GENERAL, *(f"{name}: {DESCRIPTIONS[field]}"
                                  for name, field in asked_names(label, setting).items())])


# --- the model ----------------------------------------------------------------------------


def verified(path: Path, sha256: str) -> Path:
    if not path.exists():
        raise SystemExit(f"{path} is missing")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
            raise SystemExit(f"{path} is not the pinned file")
    return path


@contextmanager
def running_model() -> Iterator[str]:
    archive = verified(MODELS / RUNNER["archive"], RUNNER["sha256"])
    model = verified(MODELS / MODEL["file"], MODEL["sha256"])
    server = next(archive.parent.glob("**/llama-server"), None)
    if server is None:
        raise SystemExit(f"unpack {archive} beside it first")
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / "server.log").open("w") as log:
        process = subprocess.Popen(  # noqa: S603  the pinned runner, fixed arguments
            ["/usr/bin/nice", "-n", "10", str(server), "-m", str(model), "--host", "127.0.0.1",
             "--port", str(PORT), "--offline", "--no-webui", "--jinja", "-c", str(CONTEXT), "-np", "1",
             "--cache-ram", "0", "--ctx-checkpoints", "0"],
            stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(180):
                if process.poll() is not None:
                    raise SystemExit(f"the runner stopped: see {CACHE / 'server.log'}")
                if _healthy():
                    break
                time.sleep(1)
            else:
                raise SystemExit("the model didn't start within 3 minutes")
            yield f"http://127.0.0.1:{PORT}"
        finally:
            process.terminate()
            process.wait(timeout=30)


def _healthy() -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        connection.request("GET", "/health")
        return connection.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


# --- asking about one document --------------------------------------------------------------


def answer_to(ask: Callable[[dict], str], pages: Sequence[str], label: str, setting: Setting) -> dict:
    """The model's answer as it came, so that a changed check can be applied without asking again."""
    started = time.monotonic()
    try:
        content, error = ask(sg.request_body(pages, template(label, setting),
                                             instructions(label, setting), setting.thinking)), None
    except sg.SuggestionError as exc:
        content, error = None, str(exc)
    return {"content": content, "error": error, "seconds": round(time.monotonic() - started, 2)}


def judge(record: dict, pages: Sequence[str], label: str, setting: Setting) -> dict:
    """What a reviewer would be shown for this answer, and what was dropped."""
    out = {"suggested": {}, "pages": {}, "rejected": {}, "error": record["error"],
           "seconds": record["seconds"]}
    if record["error"]:
        return out
    names = asked_names(label, setting)
    try:
        answer = sg.parse_answer(record["content"], list(names))
    except sg.SuggestionError as exc:
        return out | {"error": str(exc)}
    accepted = sg.accept({field: answer[name] for name, field in names.items()}, pages)
    return out | {"suggested": {k: v.value for k, v in accepted.suggestions.items()},
                  "pages": {k: v.page for k, v in accepted.suggestions.items()},
                  "rejected": accepted.rejected}


def with_second_readings(docs: Sequence, answers: Sequence[dict], second: dict) -> list[dict]:
    """The answers with the marks that people's names lost in the first reading of their page."""
    out = []
    for doc, answer in zip(docs, answers, strict=True):
        suggested = dict(answer["suggested"])
        for field in sg.PERSON_FIELDS & set(suggested):
            words = second[doc.doc_id, answer["pages"][field]]
            suggested[field] = sg.with_lost_marks(suggested[field], words or [])
        out.append(answer | {"suggested": suggested})
    return out


def with_given_name_first(docs: Sequence, plain: Sequence[dict], answers: Sequence[dict]) -> list[dict]:
    """The answers with people's names turned round where the form prints the surname first. The
    page's own reading decides (`plain`); the restored marks stay."""
    out = []
    for doc, before, answer in zip(docs, plain, answers, strict=True):
        suggested = dict(answer["suggested"])
        for field in sg.PERSON_FIELDS & set(suggested):
            name = before["suggested"][field]
            if sg.given_name_first(name, doc.pages) != name:
                surname, *given = suggested[field].split()
                suggested[field] = " ".join([*given, surname])
        out.append(answer | {"suggested": suggested})
    return out


def suggest_type(ask: Callable[[dict], str], pages: Sequence[str]) -> str | None:
    asked = {"document_type": list(sg.DOCUMENT_TYPES)}
    try:
        answer = sg.parse_answer(ask(sg.request_body(pages, asked, TYPE_INSTRUCTIONS)), list(asked))
    except sg.SuggestionError:
        return None
    return answer["document_type"] if answer["document_type"] in sg.DOCUMENT_TYPES else None


# --- counting -------------------------------------------------------------------------------


def count(docs: Sequence, answers: Sequence[dict]) -> dict:
    """Right, wrong and missing, for each form and in all."""
    per_form: dict[str, Counter] = {}
    per_field: dict[str, Counter] = {}
    for doc, answer in zip(docs, answers, strict=True):
        for field in (f.name for f in FIELDS[doc.label] if f.name not in NOT_COUNTED):
            truth, value = doc.fields.get(field), answer["suggested"].get(field)
            if truth is None:
                kind = None if value is None else "wrong_not_on_form"
            elif value is None:
                kind = "missing"
            else:
                kind = "right" if _eq(truth, value) else "wrong"
            for counter in (per_form.setdefault(doc.group, Counter()),
                            per_field.setdefault(field, Counter())):
                counter["scored"] += truth is not None
                if kind:
                    counter[kind] += 1
    total = sum(per_form.values(), Counter())
    wrong = total["wrong"] + total["wrong_not_on_form"]
    shown = total["right"] + wrong
    return {
        "documents": len(docs),
        "scored_values": total["scored"],
        "right": total["right"],
        "wrong": wrong,
        "wrong_not_on_form": total["wrong_not_on_form"],
        "missing": total["missing"],
        "wrong_share": round(wrong / shown, 4) if shown else None,
        "rejected": dict(Counter(why for a in answers for why in a["rejected"].values())),
        "errors": dict(Counter(a["error"] for a in answers if a["error"])),
        "seconds_median": round(statistics.median(a["seconds"] for a in answers), 1),
        "seconds_longest": max(a["seconds"] for a in answers),
        "per_form": {k: dict(sorted(v.items())) for k, v in sorted(per_form.items())},
        "per_field": {k: dict(sorted(v.items())) for k, v in sorted(per_field.items())},
    }


def passes_gate(c: dict) -> bool:
    return (c["right"] >= GATE_RIGHT_SHARE * c["scored_values"]
            and c["wrong_share"] is not None and c["wrong_share"] <= MAX_WRONG_SHARE)


def choose(settings: dict[str, dict]) -> str | None:
    """The most right values among the settings that pass the gate; at a tie, the faster one."""
    passing = [k for k, c in settings.items() if passes_gate(c)]
    return max(passing, key=lambda k: (settings[k]["right"], -settings[k]["seconds_median"]),
               default=None)


def marks(values: dict, type_right: int, type_documents: int) -> dict[str, bool]:
    return {
        f"right_at_least_{MIN_RIGHT}": values["right"] >= MIN_RIGHT,
        "wrong_at_most_10%": values["wrong_share"] is not None
        and values["wrong_share"] <= MAX_WRONG_SHARE,
        "type_at_least_80%": type_right >= MIN_TYPE_SHARE * type_documents,
    }


def forms_rarely_wrong(per_form: dict[str, dict]) -> int:
    """How many forms stay within MAX_WRONG_SHARE on their own. No suggestion is no wrong one."""
    good = 0
    for c in per_form.values():
        wrong = c.get("wrong", 0) + c.get("wrong_not_on_form", 0)
        good += wrong <= MAX_WRONG_SHARE * (wrong + c.get("right", 0))
    return good


def trial_marks(values: dict) -> dict[str, bool]:
    return {
        f"right_at_least_{TRIAL_MIN_RIGHT}": values["right"] >= TRIAL_MIN_RIGHT,
        "wrong_at_most_10%": values["wrong_share"] is not None
        and values["wrong_share"] <= MAX_WRONG_SHARE,
        f"wrong_at_most_10%_on_{TRIAL_MIN_FORMS}_of_6_forms":
            forms_rarely_wrong(values["per_form"]) >= TRIAL_MIN_FORMS,
    }


def with_rules(docs: Sequence, answers: Sequence[dict]) -> list[dict]:
    """As it would be used: the rules' values, and the model's where the rules found none."""
    extractor, out = RuleBasedExtractor(), []
    for doc, answer in zip(docs, answers, strict=True):
        found = {e.name: e.value for e in extractor.extract(doc.label, doc.pages, doc.page_confidences,
                                                            doc.page_words) if e.value}
        out.append(answer | {"suggested": answer["suggested"] | found})
    return out


# --- runs -----------------------------------------------------------------------------------


def form_documents(split: str, copies: int | None = None, first: int = 1) -> list:
    """Of each form the copies from `first` to `copies`, or all."""
    docs, taken = [], Counter()
    for form_set in forms.FORM_SETS.values():
        loaded = forms.load(form_set, ROOT / "data" / "external", (split,))
        for doc in {"train": loaded.train, "validation": loaded.validation}[split]:
            taken[doc.group] += 1
            if copies is None or first <= taken[doc.group] <= copies:
                docs.append(doc)
    return docs


def set_documents(sets: dict[str, forms.FormSet], split: str, copies: int) -> list:
    """The first `copies` of each form of sets that are in no evaluation of the classifier."""
    docs, taken = [], Counter()
    for form_set in sets.values():
        for doc in forms._load_split(form_set, split, ROOT / "data" / "external")[0]:
            taken[doc.group] += 1
            if taken[doc.group] <= copies:
                docs.append(doc)
    return docs


def synthetic_documents() -> list:
    dataset, docs, taken = build.build(), [], Counter()
    for doc in dataset.train:
        taken[doc.template] += 1
        if taken[doc.template] <= SYNTHETIC_PER_LAYOUT:
            docs.append(doc)
    return docs


def answers_for(docs: Sequence, ask: Callable[[dict], str], setting: Setting, name: str) -> list[dict]:
    """Every document in turn; answers already given are read again after an interruption."""
    path = CACHE / f"{name}.jsonl"
    known = {}
    if path.exists():
        known = {r["doc"]: r for r in map(json.loads, path.read_text().splitlines())
                 if Setting(**r["setting"]) == setting and "content" in r}
    out = []
    with path.open("a") as f:
        for i, doc in enumerate(docs, 1):
            record = known.get(doc.doc_id)
            if record is None:
                record = {"doc": doc.doc_id, "setting": asdict(setting),
                          **answer_to(ask, doc.pages, doc.label, setting)}
                f.write(json.dumps(record) + "\n")
                f.flush()
            out.append(judge(record, doc.pages, doc.label, setting))
            if i % 20 == 0:
                print(f"{i} of {len(docs)}", file=sys.stderr, flush=True)
    return out


def rebuild(jobs: Sequence[tuple[str, str, str, int]]) -> None:
    """The filled forms to read again, made anew from their seeds, with the same values as before.
    The image libraries have changed since, so the files aren't the same byte for byte; how many
    pages still give the stored first reading is counted (`same_first_reading`)."""
    data = ROOT / "data" / "external"
    known = {(s, split): {r["doc"]: r["fields"] for r in map(json.loads, forms.gold_path(
        data, s, split).read_text().splitlines()[1:])} for s, split in {j[:2] for j in jobs}}
    blank = {s: blanks(trial_forms.ALL_SETS[s], data) for s in {j[0] for j in jobs}}
    for name, split, document in sorted({j[:3] for j in jobs}):
        path = CACHE / "filled" / name / split / f"{document}.pdf"
        if not path.exists():
            key, _, i = document.rpartition("-")
            form = next(f for f in trial_forms.ALL_SETS[name].forms if f.key == key)
            widgets, gold, _, _ = forms.fill_copy(name, split, form, int(i))
            if gold != known[name, split][f"{document}.pdf"]:
                raise SystemExit(f"{document} can't be rebuilt with the same values")
            blob = forms.render(blank[name][key], form, widgets)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)


def second_readings(docs: Sequence, answers: Sequence[dict], split: str) -> tuple[dict, dict]:
    """(document, page) -> the words of its second reading, for the pages with a suggested name;
    and how many pages that were, and gave the stored first reading again."""
    jobs = sorted({(d.source, split, d.doc_id.removeprefix(f"{d.source}-"), a["pages"][f])
                   for d, a in zip(docs, answers, strict=True)
                   for f in sg.PERSON_FIELDS & set(a["suggested"])})
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "jobs.json").write_text(json.dumps(jobs))
    rebuild(jobs)
    subprocess.run(  # noqa: S603  fixed arguments
        ["docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",  # noqa: S607
         "--security-opt", "no-new-privileges:true", "-v", f"{ROOT}/ml:/src/ml:ro",
         "-v", f"{ROOT}/scripts:/src/scripts:ro",
         "-v", f"{CACHE}:/work", "-w", "/src", "--entrypoint", "python", "aurora/worker-ocr:local", "-I",
         "scripts/read_pages_again.py", "/work", str(READERS)], check=True, stdout=sys.stderr)
    rows = [json.loads(line) for line in (CACHE / "second-readings.jsonl").read_text().splitlines()]
    read = {tuple(r["job"]): r for r in rows}
    stored = {d.doc_id: d.pages for d in docs}
    same = sum(read[job]["text"] == stored[f"{job[0]}-{job[2]}"][job[3] - 1] for job in jobs)
    return ({(f"{j[0]}-{j[2]}", j[3]): read[j]["second"] for j in jobs},
            {"pages": len(jobs), "same_first_reading": same,
             "failed": sum(read[j]["second"] is None for j in jobs)})


def types_for(docs: Sequence, ask: Callable[[dict], str], group: Callable) -> dict:
    per_group: dict[str, Counter] = {}
    for doc in docs:
        per_group.setdefault(group(doc), Counter())[suggest_type(ask, doc.pages) or "none"] += 1
    labels = {group(d): d.label for d in docs}
    return {"documents": len(docs), "right": sum(c[labels[g]] for g, c in per_group.items()),
            "answers": {g: dict(c) for g, c in sorted(per_group.items())}}


def _write(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n")


def develop(name: str, copies: int = COPIES) -> dict:
    """With one copy of each form, a setting is only tried; the gate needs all COPIES."""
    setting, docs = SETTINGS[name], form_documents("train", copies)
    with running_model() as url:
        answers = answers_for(docs, lambda body: sg.ask(url, body, 600), setting, f"develop-{name}")
    result = json.loads(DEVELOPMENT.read_text()) if DEVELOPMENT.exists() else {"settings": {}}
    result |= {"model": MODEL, "runner": RUNNER}
    counted = count(docs, answers) | {"setting": asdict(setting)}
    result.setdefault("settings" if copies == COPIES else "tried", {})[name] = counted
    result["chosen"] = choose(result["settings"])
    _write(DEVELOPMENT, result)
    return counted


def gate() -> dict:
    """The second attempt's gate, on copies the model hasn't been asked about."""
    result = json.loads(DEVELOPMENT.read_text())
    if "second_attempt" in result:
        raise SystemExit("the second attempt's gate is judged once")
    setting, docs = SETTINGS[SECOND_SETTING], form_documents("train", SECOND_COPIES[1], SECOND_COPIES[0])
    with running_model() as url:
        answers = answers_for(docs, lambda body: sg.ask(url, body, 600), setting, "gate")
    second, pages = second_readings(docs, answers, "train")
    marked = with_second_readings(docs, answers, second)
    counted = count(docs, marked)
    result["second_attempt"] = counted | {"setting": SECOND_SETTING, "copies": list(SECOND_COPIES),
                                          "read_again": pages,
                                          "without_second_reading": count(docs, answers),
                                          "passes_gate": passes_gate(counted)}
    _write(DEVELOPMENT, result)
    return result["second_attempt"]


def check() -> dict:
    if CHECK.exists():
        raise SystemExit(f"{CHECK} exists: the check is counted once")
    development = json.loads(DEVELOPMENT.read_text()) if DEVELOPMENT.exists() else {}
    if not development.get("second_attempt", {}).get("passes_gate"):
        raise SystemExit("no setting has passed the gate in development")
    name = SECOND_SETTING
    docs, synthetic = form_documents("validation"), synthetic_documents()
    with running_model() as url:
        def ask(body: dict) -> str:
            return sg.ask(url, body, 600)

        answers = answers_for(docs, ask, SETTINGS[name], f"check-{name}")
        type_synthetic = types_for(synthetic, ask, lambda d: d.template)
        type_forms = types_for(form_documents("validation", TYPE_COPIES), ask, lambda d: d.group)
    second, pages = second_readings(docs, answers, "validation")
    marked = with_second_readings(docs, answers, second)
    values = count(docs, marked)
    none = [{"suggested": {}, "rejected": {}, "error": None, "seconds": 0} for _ in docs]
    result = {"model": MODEL, "runner": RUNNER, "extractor_version": EXTRACTOR_VERSION,
              "setting": name, "values": values, "type_synthetic": type_synthetic,
              "type_forms": type_forms,
              "read_again": pages,
              "values_without_second_reading": count(docs, answers),
              "rules_alone": count(docs, with_rules(docs, none)),
              "rules_and_model": count(docs, with_rules(docs, marked)),
              "marks": marks(values, type_synthetic["right"], type_synthetic["documents"])}
    _write(CHECK, result)
    return result


def _trial(docs: Sequence, split: str, name: str, types: bool = False) -> dict:
    setting = SETTINGS[SECOND_SETTING]
    with running_model() as url:
        def ask(body: dict) -> str:
            return sg.ask(url, body, 600)

        plain = answers_for(docs, ask, setting, name)
        judged = types_for(docs, ask, lambda d: d.group) if types else None
    second, pages = second_readings(docs, plain, split)
    marked = with_second_readings(docs, plain, second)
    turned = with_given_name_first(docs, plain, marked)
    none = [{"suggested": {}, "rejected": {}, "error": None, "seconds": 0} for _ in docs]
    return {"setting": SECOND_SETTING, "values": count(docs, turned), "read_again": pages,
            "without_name_rule": count(docs, marked), "rules_alone": count(docs, with_rules(docs, none)),
            "rules_and_model": count(docs, with_rules(docs, turned)),
            **({"type_forms": judged} if types else {})}


def trial_gate() -> dict:
    if TRIAL.exists():
        raise SystemExit("the trial's gate is judged once")
    docs = set_documents(layout_forms.LAYOUT_SETS, "train", TRIAL_GATE_COPIES)
    result = _trial(docs, "train", "trial-gate")
    result["passes_gate"] = passes_gate(result["values"])
    _write(TRIAL, {"model": MODEL, "runner": RUNNER, "extractor_version": EXTRACTOR_VERSION,
                   "gate": result})
    return result


def trial_check() -> dict:
    trial = json.loads(TRIAL.read_text()) if TRIAL.exists() else {}
    if "check" in trial:
        raise SystemExit("the trial's check is counted once")
    if not trial.get("gate", {}).get("passes_gate"):
        raise SystemExit("the trial's gate hasn't been passed")
    docs = set_documents(trial_forms.TRIAL_SETS, "trial", forms.INSTANCES["trial"])
    result = _trial(docs, "trial", "trial-check", types=True)
    result["marks"] = trial_marks(result["values"])
    result["passed"] = all(result["marks"].values())
    _write(TRIAL, trial | {"check": result})
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", choices=("try", "develop", "gate", "check", "trial-gate", "trial-check"))
    parser.add_argument("--setting", choices=sorted(SETTINGS))
    args = parser.parse_args(argv)
    if args.run in {"try", "develop"} and not args.setting:
        parser.error(f"{args.run} needs --setting")
    once = {"gate": gate, "check": check, "trial-gate": trial_gate, "trial-check": trial_check}
    if args.run in once:
        result = once[args.run]()
    else:
        result = develop(args.setting, 1 if args.run == "try" else COPIES)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
