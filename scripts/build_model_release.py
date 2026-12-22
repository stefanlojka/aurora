"""Build the release archive of a model package trained on third-party data.

    python scripts/build_model_release.py artifacts/models/document-classifier/1.2.1

Refuses a package that failed its gates, that doesn't match its published evidence in
docs/evaluation/, or whose word vocabulary still holds names printed in the third-party
training text (counts only are printed). Writes artifacts/releases/<name>-<version>.tar.gz,
byte-reproducible from the same package, with a NOTICE.md crediting the sources, and prints
the pins for ml/releases.py. Uploading the archive is a separate, manual step (runbook).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from ml.classification.vocabulary import names_in_vocabulary  # noqa: E402
from ml.datasets.build import build  # noqa: E402
from ml.datasets.combined import GENERATED, SWEDISH, SYNTHETIC, _load_training_split  # noqa: E402
from ml.datasets.sources import SOURCES  # noqa: E402
from ml.releases import PACKAGE_FILES  # noqa: E402

MEMBERS = [f for f in PACKAGE_FILES if f != "NOTICE.md"]
IMAGE_SOURCES = ("fatura",)  # read by `make external-ocr`


def notice(meta: dict) -> str:
    """Attribution for every third-party training source (CC BY 4.0 requires it)."""
    lines = [
        f"# {meta['name']} {meta['version']}: notice",
        "",
        "This model package was trained by the AURORA project on synthetic documents and on "
        "the training splits of the third-party datasets below. It contains a trained "
        "classifier, including a vocabulary of words and word pairs from its training text "
        "(name-like terms from third-party text excluded), and its evaluation. It contains no "
        "documents from these datasets. The datasets' authors do not endorse it.",
        "",
    ]
    for name in meta["training_sources"]:
        if name == SYNTHETIC:
            continue
        s = SOURCES[name]
        lines += [
            f"## {s.title}",
            "",
            f"- Source: {s.homepage}",
            f"- License: {s.license} ({s.license_url})",
            f"- Citation: {s.citation}",
            "- Changes: the training split was used to train a document-type classifier"
            + ("; its images were first read by OCR (Tesseract)." if name in IMAGE_SOURCES
               else "."),
            "",
        ]
    return "\n".join(lines)


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    tar.addfile(info, io.BytesIO(data))


def build_archive(package: Path, meta: dict) -> bytes:
    """A .tar.gz of the package and its notice, with fixed order, times and owners."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in MEMBERS:
            _add(tar, name, (package / name).read_bytes())
        _add(tar, "NOTICE.md", notice(meta).encode())
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, filename="") as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def check_names(package: Path, meta: dict, data_dir: Path) -> dict[str, int]:
    import joblib

    model = joblib.load(package / "model.joblib")
    vocab = model.word_vocabulary()
    texts = [d.text for name in meta["training_sources"] if name not in GENERATED
             for d in _load_training_split(name, data_dir)[0]]
    # The generator's fictional names: the synthetic training text, rebuilt as it was.
    manifest = meta["dataset_manifest"]
    synthetic = build(seed=meta["seed"], n_train=manifest["splits"]["train"]["n"],
                      n_val=manifest["splits"]["validation"]["n"],
                      n_test=manifest["splits"]["test"]["n"], template_set=manifest["template_set"])
    if synthetic.version != manifest.get("synthetic_version", manifest["version"]):
        raise ValueError(f"the synthetic dataset rebuilt as {synthetic.version} isn't the model's")
    generated = [d.text for d in synthetic.train]
    if SWEDISH in meta["training_sources"]:
        generated += [d.text for d in _load_training_split(SWEDISH, data_dir)[0]]
    return names_in_vocabulary(vocab, texts, generated)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "releases")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)

    meta = json.loads((args.package / "metadata.json").read_text())
    if not meta["quality_gates"]["passed"]:
        print(f"refused: failed gates {meta['quality_gates']['failed']}")
        return 1
    if (meta["dataset_manifest"].get("feedback") or {}).get("accepted"):
        print("refused: trained on approved documents, so the model is confidential")
        return 1
    if meta.get("training_sources", [SYNTHETIC]) == [SYNTHETIC]:
        print("refused: a synthetic-only model is rebuilt by the bootstrap; no release needed")
        return 1
    import check_evaluation

    documented = ROOT / "docs" / "evaluation" / f"{meta['name']}-{meta['version']}.json"
    if check_evaluation.main(args.package, documented) != 0:
        print("refused: the package doesn't match its published evidence")
        return 1
    counts = check_names(args.package, meta, args.data_dir)
    print("name check:", json.dumps(counts))
    if counts["likely_person_names"]:
        print("refused: the vocabulary holds names printed in the third-party text")
        return 1

    archive = build_archive(args.package, meta)
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / f"{meta['name']}-{meta['version']}.tar.gz"
    target.write_bytes(archive)
    model_sha = hashlib.sha256((args.package / "model.joblib").read_bytes()).hexdigest()
    print(f"wrote {target}")
    print("pin in ml/releases.py:")
    print(f'    "{meta["version"]}": ModelRelease("{meta["name"]}", "{meta["version"]}",\n'
          f'        sha256="{hashlib.sha256(archive).hexdigest()}",\n'
          f'        model_sha256="{model_sha}"),')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
