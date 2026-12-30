"""Record what AURORA makes of the sample documents, for the static demo (ADR 0016).

    make demo-record     (on a disposable second stack, never on one with other documents)

Uploads nothing: run scripts/demo_upload.py first. Reads the answers of the API as the demo
reviewer, with AURORA_DEMO_PASSWORD from the environment, and writes them with the page pictures
to frontend/web-app/demo/recording. Then changes each sample's type to every other type, and
records the fields the reviewer gets.

If a language model is connected to the stack, it is asked about every sample once, as a reviewer
would, and its answers are recorded as they come. Without one, the answers of the recording before are
kept for the samples whose text is the same. With --only-new the same model is asked only about the samples
that have no earlier answer. Refuses a stack that holds anything but the samples as they
came out of processing: the recording is published.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "web-app" / "demo" / "recording"
# The visitor is a reviewer. These need a server.
NOT_IN_DEMO = {"documents:upload", "documents:reprocess"}
# New for every row, so they say nothing about its content.
OF_THE_ROW = {"id", "created_at"}

sys.path.insert(0, str(ROOT / "backend"))


def labels() -> dict[str, str]:
    """The right type of each sample."""
    listed = json.loads((ROOT / "samples" / "manifest.json").read_text())["samples"]
    return {s["file"]: s["label"] for s in listed if "label" in s}


def samples() -> dict[str, str]:
    """The SHA-256 of each sample by file name."""
    listed = json.loads((ROOT / "samples" / "manifest.json").read_text())["samples"]
    files = [ROOT / "samples" / s["file"] for s in listed if not s["file"].startswith("invalid/")]
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def problems(documents: list[dict], expected: dict[str, str]) -> list[str]:
    """Why these documents must not be recorded."""
    found = {d["filename"]: d for d in documents}
    out = [f"{name} is not a sample" for name in sorted(found.keys() - expected.keys())]
    out += [f"{name} is missing" for name in sorted(expected.keys() - found.keys())]
    if len(found) != len(documents):
        out.append("a file name appears twice")
    for name in sorted(found.keys() & expected.keys()):
        if found[name]["sha256"] != expected[name]:
            out.append(f"{name} differs from the sample")
        elif found[name]["status"] != "IN_REVIEW":
            out.append(f"{name} is {found[name]['status']}, not IN_REVIEW")
        elif found[name]["document_type"] is not None:
            out.append(f"{name} has a type set by a person")
    return out


class Api:
    def __init__(self, base: str, ca: Path, password: str) -> None:
        self.base, self.token = base + "/api/v1", ""
        self.tls = ssl.create_default_context(cafile=str(ca))
        body = {"email": "reviewer@aurora.example", "password": password}
        self.token = json.loads(self.read("/auth/token", json.dumps(body).encode()))["access_token"]

    def read(self, path: str, body: bytes | None = None) -> bytes:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"}
        # main() accepts only https addresses.
        request = urllib.request.Request(self.base + path, data=body, headers=headers)  # noqa: S310
        with urllib.request.urlopen(request, timeout=30, context=self.tls) as answer:  # noqa: S310
            return answer.read()

    def get(self, path: str):
        return json.loads(self.read(path))


def as_type(results: dict) -> dict:
    """The part of a document's results that depends on its type."""
    return {"fields": results["fields"], "validation": results["validation"],
            "routing": results["run"]["routing"]}


def content(reading: dict) -> dict:
    """A reading without what is new for every row. `review_required` is always true after a person
    changed the type."""
    rows = {name: [{k: v for k, v in row.items() if k not in OF_THE_ROW} for row in reading[name]]
            for name in ("fields", "validation")}
    return rows | {"routing": {**reading["routing"], "review_required": True}}


def ask(api: Api, results: dict) -> dict | None:
    """What the connected language model answers now. None if there is nothing to ask about."""
    at = f"/documents/{results['document']['id']}/review/suggestions"
    state = api.get(at)
    if not state["asked"]:
        return None
    asked = state["asked"]
    api.read(at, b"{}")
    for _ in range(90):
        state = api.get(at)
        if state["status"] != "waiting":
            break
        time.sleep(2)
    if state["status"] != "ready":
        raise SystemExit(f"{results['document']['filename']}: no suggestions ({state['error']})")
    return {"asked": asked, "document_type": state["document_type"], "items": state["items"]}


def suggestions(first: dict | None, own_type: str, later: dict[str, dict | None]) -> dict:
    """`first`: asked before anybody decided. `later`: asked after a decision about the type."""
    if first and first["document_type"] in (None, own_type):  # it wasn't about another type
        later = {own_type: first} | later
    return {"first": first, "later": {k: v for k, v in later.items() if v}}


def kept_suggestions(before: dict, documents: list[dict]) -> int:
    """Takes over the answers of an earlier recording for the same texts. How many documents got them."""
    def texts(d: dict) -> tuple:
        return (d["detail"]["document"]["filename"], d["results"]["prediction"]["label"],
                *(p["text"] for p in d["pages"]))
    old = {texts(d): d["suggestions"] for d in before.get("documents", []) if d.get("suggestions")}
    for document in documents:
        document["suggestions"] = old.get(texts(document), {"first": None, "later": {}})
    return sum(texts(d) in old for d in documents)


def keep_and_ask_the_rest(before: dict, documents: list[dict], model: dict) -> list[dict]:
    """Takes over the earlier answers, and returns the documents that have none: they are to be asked about.
    Both must be the same model's, because the demo names one."""
    earlier = before.get("language_model") or {}
    if any(earlier.get(k) != model[k] for k in ("model", "service", "external")):
        raise SystemExit(f"--only-new needs the model of the recording before: {earlier.get('model')}")
    kept_suggestions(before, documents)
    return [d for d in documents if not (d["suggestions"]["first"] or d["suggestions"]["later"])]


def read_as_other_types(api: Api, results: dict, types: list[str], ask_as: set[str]) -> tuple[dict, dict]:
    """What a reviewer gets for each other type, and what the language model answers for the types in
    `ask_as`. Changes the document, and leaves it with its type."""
    answers = {}
    at, first = f"/documents/{results['document']['id']}", results["prediction"]["label"]
    readings = {}
    for document_type in [*(t for t in types if t != first), first]:
        api.read(f"{at}/review/classification", json.dumps({"document_type": document_type}).encode())
        readings[document_type] = as_type(api.get(f"{at}/results"))
        if document_type in ask_as:
            answers[document_type] = ask(api, results)
    if content(readings.pop(first)) != content(as_type(results)):
        raise SystemExit(f"{results['document']['filename']}: not the same after changing the type back")
    return readings, answers


def asked_and_read(api: Api, results: dict, types: list[str], right: str) -> tuple[dict, dict]:
    """The readings as every other type, and the model's answers wherever the demo can ask: about the
    untouched document, and about the values of the type a reviewer then takes over or keeps."""
    own, first, later = results["prediction"]["label"], ask(api, results), {}
    named = first["document_type"] if first else None
    if named not in (None, own):
        # Keeping the type against the model's: the values can be asked for only after that.
        api.read(f"/documents/{results['document']['id']}/review/classification",
                 json.dumps({"document_type": own}).encode())
        later[own] = ask(api, results)
    readings, others = read_as_other_types(api, results, types, {named, right} - {None, own})
    return readings, suggestions(first, own, later | others)


def main() -> int:
    from app.workflows.schemas import SCHEMA_VERSION
    from app.workflows.validation import RULESET_VERSION

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--ca", type=Path, required=True, help="the stack's certificate authority (PEM)")
    parser.add_argument("--only-new", action="store_true",
                        help="ask the language model only about samples without an earlier answer")
    args = parser.parse_args()
    if urllib.parse.urlsplit(args.base_url).scheme != "https":
        raise SystemExit("--base-url must be an https URL")
    api = Api(args.base_url, args.ca, os.environ["AURORA_DEMO_PASSWORD"])

    listed = api.get("/documents?limit=100")
    wrong = problems(listed["items"], samples())
    if wrong or listed["total"] != len(listed["items"]):
        raise SystemExit("Not recorded: " + ("; ".join(wrong) or "too many documents"))

    me = api.get("/auth/me")
    me["permissions"] = [p for p in me["permissions"] if p not in NOT_IN_DEMO]
    documents, pictures = [], {}
    for item in sorted(listed["items"], key=lambda d: d["filename"]):
        at = f"/documents/{item['id']}"
        pages = api.get(f"{at}/pages")
        for number in (p["page_number"] for p in pages if p["has_image"]):
            pictures[f"{item['filename']}-{number}.png"] = api.read(f"{at}/pages/{number}/image")
        detail, history = api.get(at), api.get(f"{at}/history")
        for stages in (detail["stages"], *history["stages"].values()):
            stages.sort(key=lambda s: s["started_at"])  # the API gives them in any order
        documents.append({"detail": detail, "results": api.get(f"{at}/results"), "pages": pages,
                          "history": history})
    recording = {
        "recorded_on": documents[0]["detail"]["document"]["created_at"][:10],
        "ruleset_version": RULESET_VERSION,
        "schema_version": SCHEMA_VERSION,
        "me": me,
        "document_types": api.get("/document-types"),
        "models": [api.get(f"/models/{m['id']}") for m in api.get("/models")],
        "overview": api.get("/overview"),
        "documents": documents,
    }
    model = api.get(f"/documents/{listed['items'][0]['id']}/review/suggestions")
    before = json.loads((OUT / "recording.json").read_text()) if (OUT / "recording.json").exists() else {}
    if model["available"]:
        recording["language_model"] = {k: model[k] for k in ("model", "service", "external")}
        recording["language_model"]["recorded_on"] = recording["recorded_on"]
        to_ask = documents
        if args.only_new:
            to_ask = keep_and_ask_the_rest(before, documents, recording["language_model"])
            recording["language_model"]["recorded_on"] = before["language_model"]["recorded_on"]
    else:
        recording["language_model"], to_ask = before.get("language_model"), []
        print(f"no language model connected: earlier answers kept for "
              f"{kept_suggestions(before, documents)} of {len(documents)} documents")
    # Last, because it changes the documents.
    right = labels()
    for document in documents:
        results = document["results"]
        types = sorted(recording["document_types"])
        if any(document is d for d in to_ask):
            document["readings"], document["suggestions"] = asked_and_read(
                api, results, types, right[results["document"]["filename"]])
            if document["suggestions"]["first"]:
                document["suggestions"]["recorded_on"] = recording["recorded_on"]
        else:
            document["readings"], _ = read_as_other_types(api, results, types, set())
    (OUT / "pages").mkdir(parents=True, exist_ok=True)
    for old in (OUT / "pages").glob("*.png"):
        old.unlink()
    for name, data in pictures.items():
        (OUT / "pages" / name).write_bytes(data)
    (OUT / "recording.json").write_text(json.dumps(recording, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(documents)} documents and {len(pictures)} pages recorded in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
