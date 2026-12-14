"""Did training on approved documents help? (`--feedback`, docs/evaluation/approved-documents-and-names.md)

The quality gates use synthetic documents, so they can't tell. Here the approved documents are
dealt into five groups, and each group is classified by a model trained on everything except that
group. The same documents are classified by a model trained without any approved document. Every
model is fitted and its threshold selected exactly as the release's are.

The result holds counts per document type, never text, names or document numbers. Nearly
identical documents in different groups make it look better than it is.
"""

from __future__ import annotations

from ml.datasets.build import Dataset, _text_hash
from ml.datasets.combined import APPROVED, source_of
from ml.training.fitting import fit, measure, select_classification_threshold

GROUPS = 5


def deal(documents: list, groups: int = GROUPS) -> list[list]:
    """The documents in groups of about the same size, each type spread over all of them. The
    order of the export doesn't matter."""
    ordered = sorted(documents, key=lambda d: (d.label, _text_hash(d.text)))
    return [g for g in (ordered[i::groups] for i in range(groups)) if g]


def evaluate(dataset: Dataset, *, calibrate_on: str = "validation", method: str = "sigmoid",
             groups: int = GROUPS) -> dict | None:
    """Per type: how many approved documents go to review because of their type, and how many
    wrong types are accepted, without and with the other approved documents in training. None if
    there are no approved documents."""
    approved = [d for d in dataset.train if source_of(d) == APPROVED]
    if not approved:
        return None
    others = [d for d in dataset.train if source_of(d) != APPROVED]

    def fitted(train: list):
        clf, _, _ = fit(train, dataset.validation, calibrate_on=calibrate_on, method=method)
        return clf, float(select_classification_threshold(clf, dataset.validation)[0]["threshold"])

    types = {label: {"documents": 0, "without": _zero(), "with": _zero()}
             for label in sorted({d.label for d in approved})}
    without = fitted(others)
    dealt = deal(approved, groups)
    for i, held in enumerate(dealt):
        with_others = fitted(others + [d for j, g in enumerate(dealt) if j != i for d in g])
        for label, counts in types.items():
            documents = [d for d in held if d.label == label]
            if not documents:
                continue
            counts["documents"] += len(documents)
            for name, model in (("without", without), ("with", with_others)):
                result = measure(*model, documents, label)
                for key in counts[name]:
                    counts[name][key] += result[key]
    return {"documents": len(approved), "groups": len(dealt), "types": types}


def _zero() -> dict[str, int]:
    return {"flagged": 0, "right": 0, "accepted_wrong": 0}
