"""Fetch Swedish authorities' consultation responses from regeringen.se (docs/evaluation/external-letters.md).

    python scripts/fetch_letters.py            # everything, resuming where it stopped
    python scripts/fetch_letters.py --no-pdfs  # pages and the choice only

Politely: at most one request a second, an honest user agent, and only the two sites the plan
names. A refusal (HTTP 403 or 429) stops the run; it is never worked around. Pages are kept, so
a second run fetches only what is missing. The choice of letters and the test split are made
from the pages' link texts and written to the manifest before any PDF is fetched.

Everything goes into the git-ignored data/external/letters/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import letters as L  # noqa: E402

OUT = ROOT / "data" / "external" / "letters"
USER_AGENT = "AURORA document-dataset fetcher (research project; at most 1 request/second)"
INTERVAL = 1.0
MAX_PDF_BYTES = 25 << 20


class Refused(RuntimeError):
    pass


class Fetcher:
    def __init__(self) -> None:
        self.last = 0.0
        self.count = 0

    def get(self, url: str, data: bytes | None = None, headers: dict | None = None,
            limit: int = MAX_PDF_BYTES) -> bytes:
        if not L.allowed(url):
            raise ValueError(f"refusing {url!r}: not one of the plan's sites")
        wait = self.last + INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(  # noqa: S310 (only https on the plan's sites, checked above)
            url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 (host checked above)
                if not L.allowed(response.geturl()):
                    raise ValueError(f"refusing redirect to {response.geturl()!r}")
                body = response.read(limit + 1)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise Refused(f"{url}: HTTP {e.code}; stopping, as the plan says") from e
            raise
        finally:
            self.last = time.monotonic()
            self.count += 1
        if len(body) > limit:
            raise ValueError(f"{url}: larger than {limit} bytes")
        return body


def cached(path: Path, fetch) -> bytes:
    if path.exists():
        return path.read_bytes()
    body = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(path)
    return body


def page_path(url: str) -> Path:
    return OUT / "pages" / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".html")


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-pdfs", action="store_true", help="stop after the choice and the split")
    args = parser.parse_args()
    f = Fetcher()
    started = datetime.now(UTC).isoformat(timespec="seconds")

    register, register_files = {}, {}
    for i, group in enumerate(L.REGISTER_GROUPS, 1):
        body = cached(OUT / "register" / f"group-{i}.html", lambda g=group: f.get(
            L.REGISTER_URL, json.dumps({"mynd": g}).encode(),
            {"Content-Type": "application/json; charset=utf-8"}))
        names = L.register_names(body.decode("utf-8"))
        if not names:
            raise SystemExit(f"the register's group {group!r} came back empty")
        register_files[group] = {"sha256": sha256(body), "authorities": len(names)}
        for name in names:
            register[L.normalize_name(name)] = group
    print(f"register: {len(register)} authorities", flush=True)

    sitemap = cached(OUT / "sitemap.xml", lambda: f.get(L.SITE + "/sitemap.xml", limit=50 << 20))
    urls = L.consultations(sitemap.decode("utf-8"))
    print(f"consultations {L.YEARS.start}-{L.YEARS.stop - 1}: {len(urls)}", flush=True)

    found, empty = [], 0
    for n, url in enumerate(urls, 1):
        page = cached(page_path(url), lambda u=url: f.get(u, limit=5 << 20)).decode("utf-8", "replace")
        listed = L.responses(url, page)
        empty += not listed
        found += listed
        if n % 100 == 0:
            print(f"  pages {n}/{len(urls)}, {f.count} requests so far", flush=True)

    chosen = L.choose(found, set(register))
    held_out = L.held_out_senders(list(chosen))
    letters = [{"sender": key, "group": register[key], "split": "test" if key in held_out else "train",
                "consultation": r.consultation, "url": r.url, "link_text": r.sender}
               for key, rs in chosen.items() for r in rs]
    manifest = {
        "plan": "docs/evaluation/external-letters.md",
        "started": started,
        "register": register_files,
        "sitemap_sha256": sha256(sitemap),
        "consultations": len(urls),
        "consultations_without_responses": empty,
        "responses": len(found),
        "responses_from_register": sum(len(v) for v in chosen.values()),
        "senders": len(chosen),
        "test_senders": len(held_out),
        "letters": letters,
    }
    path = OUT / "manifest.json"
    if path.exists():
        old = json.loads(path.read_text())
        same = [(x["url"], x["split"]) for x in old["letters"]] == [(x["url"], x["split"]) for x in letters]
        if not same:
            raise SystemExit("the choice differs from the manifest already written; not overwriting it")
        manifest = old
    else:
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"chosen: {len(letters)} letters from {len(chosen)} authorities "
          f"({len(held_out)} held out for the test split)", flush=True)

    if args.no_pdfs:
        return 0
    for n, letter in enumerate(manifest["letters"], 1):
        if "sha256" in letter:
            continue
        target = OUT / "pdf" / (hashlib.sha256(letter["url"].encode()).hexdigest()[:24] + ".pdf")
        try:
            body = cached(target, lambda u=letter["url"]: f.get(u))
        except (OSError, ValueError) as e:  # a network error (reset, timeout, HTTP) on one letter
            letter["error"] = str(e)[:200]
            continue
        if not body.startswith(b"%PDF"):
            letter["error"] = "not a PDF"
            target.unlink()
            continue
        letter.pop("error", None)
        letter.update(file=str(target.relative_to(OUT)), sha256=sha256(body), bytes=len(body))
        if n % 50 == 0:
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            print(f"  letters {n}/{len(manifest['letters'])}", flush=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    errors = sum("error" in x for x in manifest["letters"])
    print(f"done: {len(manifest['letters']) - errors} letters fetched, {errors} failed, "
          f"{f.count} requests this run", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Refused as e:
        print(e, file=sys.stderr)
        sys.exit(2)
