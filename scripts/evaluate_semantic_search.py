"""Slice 1 of semantic search: measure it outside the application (docs/architecture/semantic-search.md).

    .venv-search/bin/python -I scripts/evaluate_semantic_search.py [--attempt 1|2] dev
    .venv-search/bin/python -I scripts/evaluate_semantic_search.py [--attempt 1|2] check --model M \
        --file F --words N --floor X

`dev` scores the six pre-registered settings on the development collections (half of CUAD's
training contracts, the synthetic validation split) and applies the plan's rules for the floor and
the choice. `check` runs one setting once on the check collections (the other half of CUAD's
training contracts, the synthetic test split). CUAD's test split is never read.

Vectors and results go to the git-ignored data/search-eval/; CUAD's contracts name real people, so
only counts are printed. The models must be in the Hugging Face cache at their pinned revisions.

Attempt 1 computed every file in batches of 32 and set the floor just above the second-highest
unanswerable score. Attempt 2 (the default) computes the 8-bit files one passage at a time, sets
the floor just above the highest, and judges criterion 2 at the check on the fresh unanswerable
queries; its files go to data/search-eval/attempt-2/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ml.datasets.build import build  # noqa: E402
from ml.search.encoder import E5_SMALL, MINILM, Encoder, ModelSpec  # noqa: E402
from ml.search.passages import cut_pages  # noqa: E402

OUT = ROOT / "data" / "search-eval"
CUAD_ARCHIVE = ROOT / "data" / "external" / "cuad" / "data.zip"
QUERIES = ROOT / "ml" / "search" / "queries.json"
QUERIES_SHA256 = "ff2fb9c7948be6ef56039327b09f8927e9a45f700faa868a0ad8363024d370a2"
FRESH = ROOT / "ml" / "search" / "queries-fresh.json"
FRESH_SHA256 = "b04e5bacea9680b09897cef49f325f987d2838c6e06f16d1809d1e9836610ff3"
ATTEMPT = 2  # set by --attempt
SEED = 42
TOP = 10
MODELS = {"e5": (E5_SMALL, {"full": "onnx/model.onnx", "int8": "onnx/model_qint8_avx512_vnni.onnx"}),
          "minilm": (MINILM, {"full": "onnx/model.onnx", "int8": "onnx/model_qint8_arm64.onnx"})}
# The pre-registered settings: (model, passage words, overlap), each with both files.
SETTINGS = [("e5", 200, 40), ("e5", 80, 16), ("minilm", 80, 16)]


@dataclass
class Doc:
    doc_id: str
    pages: list[str]
    label: str | None = None
    fields: dict = field(default_factory=dict)
    clauses: set = field(default_factory=set)


def cuad_halves() -> tuple[list[Doc], list[Doc]]:
    """CUAD's training contracts in the order ml/datasets/cuad.py gives them, shuffled with seed 42."""
    with zipfile.ZipFile(CUAD_ARCHIVE) as z:
        full = json.loads(z.read("CUADv1.json"))["data"]
        test_titles = {c["title"] for c in json.loads(z.read("test.json"))["data"]}
    docs = []
    for c in full:
        if c["title"] in test_titles:
            continue
        p = c["paragraphs"][0]
        clauses = {q["id"].split("__")[-1] for q in p["qas"] if q.get("answers")}
        doc_id = "cuad-" + hashlib.sha256(c["title"].encode()).hexdigest()[:12]
        docs.append(Doc(doc_id, [p["context"]], clauses=clauses))
    docs.sort(key=lambda d: d.doc_id)
    if len(docs) != 408:
        raise SystemExit(f"expected 408 CUAD training contracts, found {len(docs)}")
    random.Random(SEED).shuffle(docs)
    return docs[:204], docs[204:]


def synthetic(split: str) -> list[Doc]:
    ds = build()
    return [Doc(d.doc_id, d.pages, d.label, d.fields) for d in getattr(ds, split)]


def relevant(doc: Doc, rule: dict) -> bool:
    if "cuad_clause" in rule:
        return rule["cuad_clause"] in doc.clauses
    if doc.label != rule["label"]:
        return False
    return all(doc.fields.get(k) in allowed for k, allowed in rule.get("field", {}).items())


def model_dir(spec: ModelSpec) -> Path:
    """The pinned revision's folder in the Hugging Face cache; nothing is fetched."""
    from huggingface_hub.constants import HF_HUB_CACHE
    path = Path(HF_HUB_CACHE) / ("models--" + spec.name.replace("/", "--")) / "snapshots" / spec.revision
    if not path.is_dir():
        raise SystemExit(f"{spec.name} at {spec.revision} is not in the Hugging Face cache")
    return path


def vectors(enc: Encoder, docs: list[Doc], words: int, overlap: int, key: str):
    """Passage vectors of a collection, computed once per setting and kept in data/search-eval/."""
    cache = OUT / "vectors" / f"{key}.npz"
    passages = [(i, p) for i, d in enumerate(docs) for p in cut_pages(d.pages, words=words, overlap=overlap)]
    owners = np.array([i for i, _ in passages], dtype=np.int32)
    if cache.exists():
        v = np.load(cache)["v"]
        if len(v) == len(passages):
            return owners, v, None
    texts = [docs[i].pages[p.page - 1][p.start:p.end] for i, p in passages]
    order = sorted(range(len(texts)), key=lambda k: len(texts[k]))  # less padding per batch
    t0 = time.perf_counter()
    v_sorted = enc.passages([texts[k] for k in order])
    seconds = time.perf_counter() - t0
    v = np.empty_like(v_sorted)
    v[order] = v_sorted
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez(cache, v=v)
    pages = sum(len(d.pages) for d in docs)
    return owners, v, {"passages": len(texts), "pages": pages, "seconds": round(seconds, 1),
                       "ms_per_page": round(1000 * seconds / pages, 1)}


def ranking(qv: np.ndarray, owners: np.ndarray, v: np.ndarray, n_docs: int) -> list[tuple[int, float]]:
    """Documents by their best passage's similarity, best first."""
    best = np.full(n_docs, -1.0, dtype=np.float32)
    np.maximum.at(best, owners, v @ qv)
    order = np.argsort(-best)
    return [(int(i), float(best[i])) for i in order]


def answered(rank: list[tuple[int, float]], docs: list[Doc], rule: dict, floor: float) -> bool:
    return any(relevant(docs[i], rule) for i, s in rank[:TOP] if s >= floor)


def floor_for(best_unanswerable: list[float]) -> float:
    """Attempt 1: lowest floor at which at most 1 of the unanswerable queries has a result.
    Attempt 2: none of them."""
    top = sorted(best_unanswerable, reverse=True)
    return float(np.nextafter(np.float32(top[ATTEMPT == 1]), np.float32(2)))


def load_queries() -> dict:
    raw = QUERIES.read_bytes()
    if hashlib.sha256(raw).hexdigest() != QUERIES_SHA256:
        raise SystemExit("ml/search/queries.json differs from the pre-registered file")
    queries = json.loads(raw)
    if ATTEMPT >= 2:
        raw = FRESH.read_bytes()
        if hashlib.sha256(raw).hexdigest() != FRESH_SHA256:
            raise SystemExit("ml/search/queries-fresh.json differs from the pre-registered file")
        queries["unanswerable_fresh"] = json.loads(raw)["unanswerable_fresh"]
    return queries


def encoder(model: str, file_kind: str) -> Encoder:
    spec, files = MODELS[model]
    batch = 1 if ATTEMPT >= 2 and file_kind == "int8" else 32
    return Encoder(spec, model_dir(spec), files[file_kind], batch=batch)


def unanswerable_groups(queries: dict) -> list[str]:
    return [g for g in ("unanswerable", "unanswerable_fresh") if g in queries]


def run_setting(model: str, file_kind: str, words: int, overlap: int, collections: dict, queries: dict,
                floor: float | None):
    spec, files = MODELS[model]
    enc = encoder(model, file_kind)
    result = {"model": spec.name, "revision": spec.revision, "file": files[file_kind], "words": words,
              "overlap": overlap, "attempt": ATTEMPT, "batch": enc.batch, "timing": {},
              "best_unanswerable": {}, "best_unanswerable_fresh": {}, "queries": {}}
    ranks = {}
    for name, docs in collections.items():
        key = f"{model}-{file_kind}-{words}-{name}"
        owners, v, timing = vectors(enc, docs, words, overlap, key)
        if timing:
            result["timing"][name] = timing
        group = "cuad" if name.startswith("cuad") else "synthetic"
        t0 = time.perf_counter()
        for q in queries[group]:
            ranks[(name, q["id"])] = ranking(enc.query(q["query"]), owners, v, len(docs))
        result["timing"].setdefault(name, {})["ms_per_query"] = round(
            1000 * (time.perf_counter() - t0) / len(queries[group]), 1)
        for g in unanswerable_groups(queries):
            result["best_" + g][name] = [ranking(enc.query(q["query"]), owners, v, len(docs))[0][1]
                                         for q in queries[g]]
    if floor is None:
        floor = max(floor_for(b) for b in result["best_unanswerable"].values())
    result["floor"] = floor
    for name, docs in collections.items():
        group = "cuad" if name.startswith("cuad") else "synthetic"
        for q in queries[group]:
            rank = ranks[(name, q["id"])]
            result["queries"][q["id"]] = {
                "answered": answered(rank, docs, q["relevant"], floor),
                "top": [docs[i].doc_id for i, s in rank[:TOP] if s >= floor],
                "relevant_total": sum(relevant(d, q["relevant"]) for d in docs)}
        for g in unanswerable_groups(queries):
            result.setdefault(g + "_with_result", {})[name] = sum(
                s >= floor for s in result["best_" + g][name])
    combine(result, collections, queries)
    result["score"] = sum(r["answered"] for r in result["queries"].values())
    result["score_by_collection"] = {
        name: sum(r["answered"] for qid, r in result["queries"].items()
                  if qid.startswith("cuad") == name.startswith("cuad"))
        for name in collections}
    return result


def combine(result: dict, collections: dict, queries: dict) -> None:
    """Today's search and both together, where scripts/search_baseline.py has written its results.

    Together means as the user would see them: today's documents in its order, then the semantic
    ones it didn't find, cut at TOP."""
    for name, docs in collections.items():
        path = OUT / f"fulltext-{name}.json"
        if not path.exists():
            continue
        fulltext = json.loads(path.read_text())
        by_id = {d.doc_id: d for d in docs}
        group = "cuad" if name.startswith("cuad") else "synthetic"
        counts = {"fulltext": 0, "semantic": 0, "together": 0, "answerable": 0}
        for q in queries[group]:
            r = result["queries"][q["id"]]
            together = (fulltext[q["id"]] + [d for d in r["top"] if d not in fulltext[q["id"]]])[:TOP]
            r["fulltext"] = any(relevant(by_id[d], q["relevant"]) for d in fulltext[q["id"]])
            r["together"] = any(relevant(by_id[d], q["relevant"]) for d in together)
            counts["answerable"] += 1
            counts["fulltext"] += r["fulltext"]
            counts["semantic"] += r["answered"]
            counts["together"] += r["together"]
        for g in unanswerable_groups(queries):
            counts[g + "_quiet_together"] = sum(
                not fulltext[q["id"]] and s < result["floor"]
                for q, s in zip(queries[g], result["best_" + g][name], strict=True))
        result.setdefault("compared", {})[name] = counts


def summary(r: dict) -> str:
    t = "; ".join(f"{k}: {v.get('ms_per_page', '-')} ms/page, {v['ms_per_query']} ms/query"
                  for k, v in r["timing"].items())
    return (f"{r['model'].split('/')[-1]} {r['file'].split('/')[-1]} {r['words']} words: "
            f"score {r['score']} of 70 {r['score_by_collection']}, floor {r['floor']:.4f}, "
            f"unanswerable with a result {r['unanswerable_with_result']}"
            + (f", fresh {r['unanswerable_fresh_with_result']}"
               if "unanswerable_fresh_with_result" in r else "")
            + f" | {t}"
            + (f" | compared with today's search: {r['compared']}" if "compared" in r else ""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--attempt", type=int, choices=[1, 2], default=2)
    sub = ap.add_subparsers(dest="phase", required=True)
    sub.add_parser("dev")
    c = sub.add_parser("check")
    c.add_argument("--model", choices=sorted(MODELS), required=True)
    c.add_argument("--file", choices=["full", "int8"], required=True)
    c.add_argument("--words", type=int, required=True)
    c.add_argument("--floor", type=float, required=True)
    args = ap.parse_args()
    set_attempt(args.attempt)
    queries = load_queries()
    cuad_dev, cuad_check = cuad_halves()
    OUT.mkdir(parents=True, exist_ok=True)

    if args.phase == "dev":
        collections = {"cuad-dev": cuad_dev, "synthetic-dev": synthetic("validation")}
        results = []
        for model, words, overlap in SETTINGS:
            for kind in ("full", "int8"):
                r = run_setting(model, kind, words, overlap, collections, queries, None)
                results.append(r)
                print(summary(r), flush=True)
                (OUT / "dev-results.json").write_text(json.dumps(results, indent=1))
        full = [r for r in results if r["file"].endswith("/model.onnx")]
        speed = {id(r): sum(t.get("ms_per_page", 0) for t in r["timing"].values()) for r in full}
        best = max(full, key=lambda r: (r["score"], -speed[id(r)]))
        small = next(r for r in results if r["model"] == best["model"] and r["words"] == best["words"]
                     and r is not best)
        chosen = small if small["score"] >= best["score"] - 2 else best
        print("chosen:", summary(chosen))
        return

    marker = OUT / "check-done.json"
    if marker.exists():
        raise SystemExit(f"the check has run once already ({marker})")
    overlap = {w: o for _, w, o in SETTINGS}[args.words]
    collections = {"cuad-check": cuad_check, "synthetic-check": synthetic("test")}
    for name in collections:
        if not (OUT / f"fulltext-{name}.json").exists():
            raise SystemExit(f"run scripts/search_baseline.py check first: no fulltext-{name}.json")
    r = run_setting(args.model, args.file, args.words, overlap, collections, queries, args.floor)
    r["stand_in_search_ms"] = stand_in_search(args.model, args.file, args.words, collections, queries)
    r["verdict"] = verdict(r)
    marker.write_text(json.dumps(r, indent=1))
    print(summary(r))
    print("verdict:", json.dumps(r["verdict"], indent=1))


def set_attempt(attempt: int) -> None:
    global ATTEMPT, OUT
    ATTEMPT = attempt
    OUT = ROOT / "data" / "search-eval" / ("" if attempt == 1 else f"attempt-{attempt}")


def stand_in_search(model: str, file_kind: str, words: int, collections: dict, queries: dict) -> dict:
    """Criterion 4's stand-in: the synthetic check documents' passage vectors repeated up to 20,000
    documents, searched exactly in memory (embed the query, score every passage, best per document,
    top 10). Not the database: slice 3 measures the real search with pgvector."""
    enc = encoder(model, file_kind)
    overlap = {w: o for _, w, o in SETTINGS}[words]
    docs = collections["synthetic-check"]
    owners, v, _ = vectors(enc, docs, words, overlap, f"{model}-{file_kind}-{words}-synthetic-check")
    copies = -(-20_000 // len(docs))
    big = np.tile(v, (copies, 1))
    big_owners = np.concatenate([owners + k * len(docs) for k in range(copies)])
    n_docs = copies * len(docs)
    times = []
    for q in queries["synthetic"] + [q for g in unanswerable_groups(queries) for q in queries[g]]:
        t = time.perf_counter()
        ranking(enc.query(q["query"]), big_owners, big, n_docs)
        times.append((time.perf_counter() - t) * 1000)
    return {"documents": n_docs, "passages": len(big), "median": round(float(np.median(times)), 1),
            "max": round(max(times), 1), "bytes_per_passage_float32": int(v.shape[1] * 4),
            "passages_per_document": round(len(v) / len(docs), 2)}


def verdict(r: dict) -> dict:
    out = {}
    # Criterion 2 counts semantic results only; today's search is what it is either way.
    deciding = "unanswerable_fresh" if r["attempt"] >= 2 else "unanswerable"
    for name, c in r["compared"].items():
        gain = (c["together"] - c["fulltext"]) / c["answerable"] * 100
        quiet = 20 - r[deciding + "_with_result"][name]
        out[name] = {"points_gained": round(gain, 1), "useful": gain >= 25, "quiet": quiet,
                     "quiet_enough": quiet >= 18}
    out["criteria_1_and_2"] = all(x["useful"] and x["quiet_enough"] for x in out.values())
    out["criterion_4_stand_in_under_500_ms"] = r["stand_in_search_ms"]["max"] <= 500
    return out


if __name__ == "__main__":
    main()
