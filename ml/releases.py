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

REPOSITORY = "stefanlojka/aurora-public"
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


RELEASES: dict[str, ModelRelease] = {
    "1.2.1": ModelRelease(
        "document-classifier", "1.2.1",
        sha256="20d6179295fdefd6369c363d0be328d3d3d1a10499d27c35313c458d2af2167a",
        model_sha256="2f848248bf92ac60431fc0b444fe1a0464465f9466b51e1b3597640e2b619f4b",
    ),
}
