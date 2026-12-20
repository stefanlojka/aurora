"""Pretrained model packages published as GitHub release assets (ADR 0006, ADR 0011).

A model trained on third-party data can't be rebuilt by CI or a fresh install, because the
data is never committed. Its package is published once, as built and checked by
`scripts/build_model_release.py`, and pinned here: `scripts/fetch_model.py` (`make
fetch-model`) refuses an archive or a model file with other bytes. Loading a model runs code
(joblib/pickle), so the pins in this file are what makes a downloaded model as trustworthy as
the repository.

Training isn't byte-reproducible: a rebuild gives the same metrics in a different file, so a
pin identifies one build, the one whose evidence is in `docs/evaluation/`.
"""

from __future__ import annotations

from dataclasses import dataclass

REPOSITORY = "stefanlojka/aurora"
PACKAGE_FILES = ("model.joblib", "metadata.json", "evaluation.json", "evaluation_report.md",
                 "NOTICE.md")


@dataclass(frozen=True)
class ModelRelease:
    name: str
    version: str
    sha256: str  # of the archive
    model_sha256: str  # of model.joblib, as the registry records it

    @property
    def tag(self) -> str:
        return f"model-{self.name}-{self.version}"

    @property
    def asset(self) -> str:
        return f"{self.name}-{self.version}.tar.gz"

    @property
    def url(self) -> str:
        return f"https://github.com/{REPOSITORY}/releases/download/{self.tag}/{self.asset}"


# Empty since 2026-12-20: 1.2.1 was pinned here, but its release never reached the public
# repository, and it was removed rather than uploaded (ADR 0006). The tooling stays for a model
# trained only on data that may be published.
RELEASES: dict[str, ModelRelease] = {}
