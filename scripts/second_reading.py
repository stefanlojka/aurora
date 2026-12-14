"""Read the US training forms' pages with names a second time, in several ways, and compare.

    python scripts/second_reading.py locate    # the names without a warning, from the first reading
    python scripts/second_reading.py read      # in the worker-ocr image: production's Tesseract
    python scripts/second_reading.py choose    # the first half of the forms
    python scripts/second_reading.py judge --out docs/evaluation/second-reading.json   # once

The rules are in `ml/evaluation/second_reading.py`. Intermediate files go to the git-ignored
data/external/forms/second-reading.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import forms  # noqa: E402
from ml.evaluation import second_reading as sr  # noqa: E402
from ml.preprocessing import ocr  # noqa: E402

DATA = ROOT / "data" / "external"
WORK = forms.forms_dir(DATA) / "second-reading"
NAMES, PAGES = WORK / "names.jsonl", WORK / "pages.jsonl"


def family_of() -> dict[str, dict[str, str]]:
    return {s.name: {f.key: f"{s.name}:{f.family}" for f in s.split_forms("train")}
            for s in forms.FORM_SETS.values()}


def locate() -> int:
    from ml.extraction.extractor import RuleBasedExtractor

    extractor, families, found, lost = RuleBasedExtractor(), family_of(), [], 0
    for name, form_set in forms.FORM_SETS.items():
        for d in forms.load(form_set, DATA, ("train",)).train:
            doc = d.doc_id[len(name) + 1:]
            for e in extractor.extract(d.label, d.pages):
                if not e.name.endswith("_name") or not e.value or e.review_hints or e.name not in d.fields:
                    continue
                i = e.page_number - 1
                at = sr.words_of(d.pages[i], d.page_words[i], e.span_start, e.span_end)
                if at is None:
                    lost += 1
                    continue
                found.append(sr.Name(f"{name}/{doc}", families[name][d.group], e.page_number, *at,
                                     d.fields[e.name], e.value))
    WORK.mkdir(parents=True, exist_ok=True)
    NAMES.write_text("".join(json.dumps(asdict(n)) + "\n" for n in found))
    print(f"{len(found)} names without a warning on {len({(n.document, n.page) for n in found})} pages, "
          f"{lost} without a place")
    return 0


def load_names() -> list[sr.Name]:
    rows = [json.loads(line) for line in NAMES.read_text().splitlines()]
    return [sr.Name(**{**r, "words": tuple(r["words"])}) for r in rows]


def _single_thread() -> None:
    os.environ["OMP_THREAD_LIMIT"] = "1"


def read_page(job: tuple[str, int]) -> dict:
    """One page in every variant: its words, their places and the seconds it took."""
    import shutil

    import pypdfium2 as pdfium

    document, number = job
    form_set, doc = document.split("/")
    pdf = pdfium.PdfDocument(forms.filled_dir(DATA, form_set, "train") / f"{doc}.pdf")
    image = pdf[number - 1].render(scale=forms.DPI / 72).to_pil().copy()
    pdf.close()
    prepared, out = ocr._preprocess(image), {}
    for variant, (factor, language) in sr.VARIANTS.items():
        start = time.perf_counter()
        larger = ocr._upscaled(prepared, factor) if factor > 1 else prepared
        _, tokens, _ = ocr._tesseract(shutil.which("tesseract"), larger, language=language,
                                      timeout=600, psm=ocr.DEFAULT_PSM)
        out[variant] = {"seconds": round(time.perf_counter() - start, 2),
                        "words": [[t.text, [round(c, 4) for c in t.bbox]] for t in tokens]}
    return {"document": document, "page": number, "variants": out}


def read(workers: int, limit: int | None) -> int:
    """Can be interrupted: pages that are already in the file aren't read again."""
    done = {(r["document"], r["page"]) for r in map(json.loads, PAGES.read_text().splitlines())
            } if PAGES.exists() else set()
    jobs = sorted({(n.document, n.page) for n in load_names()} - done)
    if limit:
        jobs = jobs[::max(1, len(jobs) // limit)][:limit]
    print(f"{ocr.tesseract_version()}: {len(jobs)} pages to read, {len(done)} done", flush=True)
    with ProcessPoolExecutor(workers, initializer=_single_thread) as pool, PAGES.open("a") as fh:
        for i, record in enumerate(pool.map(read_page, jobs), 1):
            fh.write(json.dumps(record) + "\n")
            fh.flush()
            if i % 100 == 0:
                print(f"{i} pages read", flush=True)
    return 0


def results(half: int, only: str | None = None) -> dict:
    names = load_names()
    chosen = sr.halves({s: list(f.values()) for s, f in family_of().items()})[half]
    names = [n for n in names if n.family in chosen]
    readings: dict[str, dict] = {v: {} for v in sr.VARIANTS if only in (None, v) or v == sr.CONTROL}
    seconds: dict[str, list[float]] = {v: [] for v in readings}
    for line in PAGES.read_text().splitlines():
        r = json.loads(line)
        for variant in readings:
            v = r["variants"][variant]
            readings[variant][r["document"], r["page"]] = [(t, tuple(b)) for t, b in v["words"]]
            seconds[variant].append(v["seconds"])
    return {"families": sorted(chosen), "variants": {
        v: {**sr.tally(names, readings[sr.CONTROL], readings[v]),
            "median_seconds_per_page": statistics.median(seconds[v])}
        for v in readings}}


def show(title: str, result: dict) -> None:
    print(title, *result["families"], sep="\n  ")
    for variant, r in result["variants"].items():
        print(f"{variant:11} right names warned {r['right']['warned']} of {r['right']['names']} "
              f"({r['right_warned_share']:.1%}); wrong names caught: accents {r['accent']['warned']} of "
              f"{r['accent']['names']}, others {r['other']['warned']} of {r['other']['names']} "
              f"({r['wrong_caught_share']:.1%}); the second reading is right for "
              f"{r['second_reading_has_the_right_name']}; {r['median_seconds_per_page']} s per page")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=["locate", "read", "choose", "judge"])
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--limit", type=int, default=None, help="read only so many pages")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.step == "locate":
        return locate()
    if args.step == "read":
        return read(args.workers, args.limit)
    first = results(0)
    show("first half:", first)
    variant = sr.choose(first["variants"])
    print(f"chosen: {variant}")
    if args.step == "choose":
        return 0
    second = results(1, only=variant) if variant else None
    if second:
        show("second half:", second)
    passed = bool(second) and sr.passes(second["variants"][variant])
    print("passes" if passed else "doesn't pass")
    if args.out:
        args.out.write_text(json.dumps({"engine": "production OCR image", "first_half": first,
                                        "chosen": variant, "second_half": second, "passes": passed},
                                       indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
