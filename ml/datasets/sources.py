"""Third-party datasets used for training and evaluation (ADR 0011).

Each source is pinned to an immutable URL and a SHA-256 checksum, so a download that
changed upstream is refused rather than silently used. The data itself is never
committed: `scripts/fetch_datasets.py` downloads it into the git-ignored `data/external/`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    name: str
    title: str
    url: str
    sha256: str
    archive: str
    license: str
    license_url: str
    license_evidence: str  # where the license statement was read
    homepage: str
    citation: str
    document_types: tuple[str, ...]


SOURCES: dict[str, Source] = {
    "cuad": Source(
        name="cuad",
        title="CUAD v1: Contract Understanding Atticus Dataset",
        # Pinned to the repository's last commit (2021-10-21), not to a branch.
        url="https://github.com/TheAtticusProject/cuad/raw/"
            "67faa0e6023b04fcaae6cc09497ab00e5d63a2a2/data.zip",
        sha256="f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a",
        archive="data.zip",
        license="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        license_evidence="https://www.atticusprojectai.org/cuad and "
                         "https://www.atticusprojectai.org/legal/ (the GitHub repository "
                         "itself has no license file)",
        homepage="https://www.atticusprojectai.org/cuad",
        citation="Hendrycks, Burns, Chen and Ball (2021). CUAD: An Expert-Annotated NLP "
                 "Dataset for Legal Contract Review. NeurIPS 2021 Datasets and Benchmarks.",
        document_types=("contract",),
    ),
    "fatura": Source(
        name="fatura",
        title="FATURA: multi-layout invoice images",
        # A Zenodo record's files can't change once published; a new upload gets a new record.
        url="https://zenodo.org/records/10371464/files/FATURA2.zip",
        sha256="984e3812b8b7c632e668a2dd92afab5ae44631face24efe53e543910e5fca474",
        archive="FATURA2.zip",
        license="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        license_evidence="https://zenodo.org/records/10371464 (record metadata: cc-by-4.0)",
        homepage="https://zenodo.org/records/10371464",
        citation="Limam, Dhiaf and Kessentini (2023). FATURA: A Multi-Layout Invoice Image "
                 "Dataset for Document Analysis and Understanding. arXiv:2311.11856.",
        document_types=("invoice",),
    ),
}
