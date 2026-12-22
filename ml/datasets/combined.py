"""Synthetic data plus third-party training data, for training only (ADR 0011, slice 4).

The synthetic dataset (`ml/datasets/build.py`) stays as it is, in every class and split.
Each third-party source adds its own *training* split, divided by group so that validation
measures groups the model hasn't seen, as the test splits do:

* FATURA: the OCR'd sample of its 40 training templates, divided by template.
* CUAD: the contracts not in `test.json`, divided by contract.
* The filled US federal forms (`ml/datasets/forms.py`): the training forms' instances. A
  form set with validation forms of its own (both, since 1.5.0's pre-registration) uses those
  as validation: whole families from agencies in no other split. Otherwise the training forms
  are divided by form family when a set has at least `MIN_FAMILIES` training families, else
  by form. Families are what the test holds out, and dividing by form within a family the
  model trains on missed 1.3.0's failure: its held-out W-7 was an IRS form like SS-4 in
  training. The test forms are other families.
* The letters from Swedish authorities (`ml/datasets/letters.py`): the training authorities'
  letters, divided by sender (phase 2 of docs/evaluation/external-letters.md). `combine` can take
  fewer letters per sender (phase 3).

One source isn't third-party: the synthetic Swedish documents
(`ml/datasets/swedish_synthetic.py`), with validation layouts of their own and no test split.

Third-party test splits are never added here: they are measured afterwards, per source,
for the source gates (`train_classifier.evaluate_sources`) and by
`scripts/evaluate_external.py`. The synthetic test split stays the test split of the
quality gates.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, replace
from pathlib import Path

from ml.datasets import cuad, fatura, forms, letters, swedish_synthetic
from ml.datasets.build import FEEDBACK_TEMPLATE, Dataset
from ml.datasets.cuad import ExternalDocument
from ml.datasets.sources import SOURCES

SYNTHETIC = "synthetic"
APPROVED = "approved"  # documents that people approved in AURORA (`--feedback`)
VALIDATION_SHARE = 0.2  # of each source's groups
LETTERS = "letters"
EXTERNAL_SOURCES = ("cuad", "fatura", *forms.FORM_SETS, LETTERS)
# Every source with a frozen test split. A model trained on third-party data is gated on each:
# the sources it was trained on by `source_gates`, the others by `unseen_source_gates`.
TEST_SOURCES = EXTERNAL_SOURCES
# AURORA's own generated Swedish documents: added to training like a source, but not third-party
# text, and without a test split (the Swedish probes stand in for one).
SWEDISH = swedish_synthetic.NAME
TRAINING_SOURCES = (*EXTERNAL_SOURCES, SWEDISH)
GENERATED = (SYNTHETIC, SWEDISH)  # text that no real person or document is in
# The form sets: see form_grouping.
GROUPED_BY = {"cuad": "contract", "fatura": "template", LETTERS: "sender", SWEDISH: "layout"}
MIN_FAMILIES = 3


def source_of(doc: object) -> str:
    if getattr(doc, "template", None) == FEEDBACK_TEMPLATE:
        return APPROVED
    return getattr(doc, "source", SYNTHETIC)


@dataclass(frozen=True)
class GroupSplit:
    train: list[ExternalDocument]
    validation: list[ExternalDocument]
    validation_groups: list[str]


def split_by_group(docs: list[ExternalDocument], seed: int,
                   share: float = VALIDATION_SHARE) -> GroupSplit:
    """Whole groups go to validation, chosen with a fixed seed; a document without a group
    is its own group."""
    groups = sorted({d.group or d.doc_id for d in docs})
    n_val = max(1, round(len(groups) * share)) if len(groups) > 1 else 0
    chosen = set(random.Random(seed).sample(groups, n_val))
    train = [d for d in docs if (d.group or d.doc_id) not in chosen]
    validation = [d for d in docs if (d.group or d.doc_id) in chosen]
    return GroupSplit(train, validation, sorted(chosen))


def form_grouping(form_set: forms.FormSet) -> str:
    families = {f.family for f in form_set.split_forms("train")}
    own_validation = bool(form_set.split_forms("validation"))
    return "family" if own_validation or len(families) >= MIN_FAMILIES else "form"


def _load_training_split(name: str, data_dir: Path) -> tuple[
        list[ExternalDocument], list[ExternalDocument] | None, dict]:
    """(training documents, the source's own validation documents or None, manifest)."""
    if name in forms.FORM_SETS:
        form_set = forms.FORM_SETS[name]
        own_validation = bool(form_set.split_forms("validation"))
        split = forms.load(form_set, data_dir,
                           ("train", "validation") if own_validation else ("train",))
        family = {f.key: f.family for f in form_set.forms}

        def grouped(docs: list[ExternalDocument]) -> list[ExternalDocument]:
            if form_grouping(form_set) == "form":
                return docs
            return [replace(d, group=family[d.group]) for d in docs]

        info = {"forms_sha256": form_set.source.sha256, "license": form_set.source.license,
                "train": split.manifest["train"],
                **({"validation_split": split.manifest["validation"]} if own_validation else {})}
        return grouped(split.train), grouped(split.validation) if own_validation else None, info
    if name == LETTERS:
        split = letters.load(data_dir, ("train",))  # never the test letters
        return split.train, None, {"manifest_sha256": split.manifest["manifest_sha256"],
                                   "license": letters.SOURCE.license,
                                   "train": split.manifest["train"]}
    if name == SWEDISH:
        train, validation = swedish_synthetic.split()
        return train, validation, {"license": "generated by AURORA",
                                   "seed": swedish_synthetic.SEED,
                                   "sha256": swedish_synthetic.fingerprint(train + validation)}
    source = SOURCES[name]
    archive = data_dir / source.name / source.archive
    if not archive.exists():
        raise FileNotFoundError(f"{archive} is missing: run `make fetch-data` (and, for "
                                "image sources, `make external-ocr`)")
    if name == "cuad":
        split = cuad.load(archive)
    elif name == "fatura":
        split = fatura.load(archive, ("train",))
    else:
        raise ValueError(f"unknown source {name}")
    return split.train, None, {"archive_sha256": source.sha256, "license": source.license,
                               "train": split.manifest["train"]}


def load_test_split(name: str, data_dir: Path) -> list[ExternalDocument]:
    """A source's frozen test split, for its gates (never for training)."""
    if name in forms.FORM_SETS:
        return forms.load(forms.FORM_SETS[name], data_dir).test
    if name == LETTERS:
        return letters.load(data_dir, ("test",)).test
    source = SOURCES[name]
    archive = data_dir / source.name / source.archive
    if not archive.exists():
        raise FileNotFoundError(f"{archive} is missing: run `make fetch-data`")
    if name == "cuad":
        return cuad.load(archive).test
    if name == "fatura":
        return fatura.load(archive, ("test",)).test
    raise ValueError(f"unknown source {name}")


def _group_names(name: str, groups: list[str]) -> list[str]:
    """The validation groups as the manifest lists them. Reports on the letters hold counts
    only, so a sender is listed as the start of its name's SHA-256."""
    if name != LETTERS:
        return groups
    return sorted(hashlib.sha256(g.encode()).hexdigest()[:12] for g in groups)


def limit_per_group(docs: list[ExternalDocument], limit: int, seed: int) -> list[ExternalDocument]:
    """At most `limit` documents of each group, drawn with a random stream per group, in their
    order. A group's draw doesn't depend on the others."""
    if limit < 1:
        raise ValueError(f"at least 1 document per group, not {limit}")
    groups: dict[str | None, list[str]] = {}
    for d in docs:
        groups.setdefault(d.group, []).append(d.doc_id)
    kept: set[str] = set()
    for group, ids in groups.items():
        kept.update(random.Random(f"{seed}:{group}").sample(ids, limit) if len(ids) > limit else ids)
    return [d for d in docs if d.doc_id in kept]


def _digest(docs: list) -> str:
    h = hashlib.sha256()
    for d in docs:
        h.update(f"{source_of(d)}:{d.doc_id}:{d.label}".encode())
        h.update(hashlib.sha256(d.text.encode()).digest())
    return h.hexdigest()


def combine(synthetic: Dataset, sources: tuple[str, ...], data_dir: Path,
            seed: int, letters_per_sender: int | None = None) -> Dataset:
    """The synthetic dataset with each source's training split added to train and
    validation. The test split is the synthetic one, unchanged. `letters_per_sender`: at most
    this many letters of each sender, before the senders are divided."""
    if len(set(sources)) != len(sources):
        # Each would be split on its own, so one's validation documents would be in the other's train.
        raise ValueError(f"a source is named twice: {', '.join(sources)}")
    train, validation = list(synthetic.train), list(synthetic.validation)
    external: dict[str, dict] = {}
    for i, name in enumerate(sources):
        docs, own_validation, info = _load_training_split(name, data_dir)
        if name == LETTERS and letters_per_sender is not None:
            docs = limit_per_group(docs, letters_per_sender, seed)
            info = {**info, "letters_per_sender": letters_per_sender}
        # Training needs the text only; values derived for evaluation stay out of training.
        docs = [replace(d, page_words=None) for d in docs]
        if own_validation is None:
            parts = split_by_group(docs, seed + 1000 * (i + 1))
        else:
            held_out = [replace(d, page_words=None) for d in own_validation]
            parts = GroupSplit(docs, held_out, sorted({d.group or d.doc_id for d in held_out}))
        train += parts.train
        validation += parts.validation
        external[name] = {
            **info,
            "groups": (form_grouping(forms.FORM_SETS[name]) if name in forms.FORM_SETS
                       else GROUPED_BY[name]),
            "train": {"n": len(parts.train), "sha256": _digest(parts.train)},
            "validation": {"n": len(parts.validation), "sha256": _digest(parts.validation),
                           "groups": _group_names(name, parts.validation_groups)},
        }
    # Prevent approved (--feedback) training documents from overlapping newly added external
    # validation splits.
    ext_val_hashes = {
        hashlib.sha256(d.text.encode()).hexdigest()
        for d in validation[len(synthetic.validation):]
    }
    if ext_val_hashes:
        train = [
            d for d in train
            if source_of(d) != APPROVED or hashlib.sha256(d.text.encode()).hexdigest() not in ext_val_hashes
        ]
    content = _digest(train) + _digest(validation)
    short = hashlib.sha256(content.encode()).hexdigest()[:10]
    version = f"{synthetic.version}+{'+'.join(sources)}-{short}"
    manifest = {
        **synthetic.manifest,
        "version": version,
        "synthetic_version": synthetic.version,
        "external": external,
        "combined": {
            "train": {"n": len(train), "sha256": _digest(train), "by_source": _count(train)},
            "validation": {"n": len(validation), "sha256": _digest(validation),
                           "by_source": _count(validation)},
            "test": {"n": len(synthetic.test), "by_source": _count(synthetic.test)},
        },
    }
    return Dataset(version, train, validation, list(synthetic.test), manifest)


def _count(docs: list) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for d in docs:
        per = out.setdefault(source_of(d), {})
        per[d.label] = per.get(d.label, 0) + 1
    return json.loads(json.dumps(out, sort_keys=True))
