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
    "vrdu": Source(
        name="vrdu",
        title="VRDU: Visually Rich Document Understanding (ad-buy forms)",
        # The repository's last commit (2023-02-08; archived since). GitHub builds this archive
        # on request, so its checksum could change: then the download is refused, not used.
        url="https://github.com/google-research-datasets/vrdu/archive/"
            "04a4df7ac5cc694e51c48115c03fe428f0e240cc.zip",
        sha256="6e0e21582113fb74765c4cd339e29d5dd5a36162c2e559e39e1e748918e91b8a",
        archive="vrdu-04a4df7.zip",
        license="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        license_evidence="https://research.google/blog/advances-in-document-understanding/ "
                         "(links to CC BY 4.0; the GitHub repository itself has no license file)",
        homepage="https://github.com/google-research-datasets/vrdu",
        citation="Wang, Zhou, Wei, Lee and Tata (2023). VRDU: A Benchmark for Visually-rich "
                 "Document Understanding. KDD 2023. arXiv:2211.15421.",
        document_types=("contract", "invoice"),
    ),
    "sroie": Source(
        name="sroie",
        title="SROIE: scanned receipts (the 626 training receipts)",
        # Single files in the organizers' Google Drive folder, packed into one archive by hand.
        url="by hand from https://rrc.cvc.uab.es/?ch=13&com=downloads",
        sha256="b479188d52ee15b7564840e09c40ae5fa35d97b2e909e7ebe00c32f225646f20",
        archive="sroie-train.zip",
        license="CC BY 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        license_evidence="https://rrc.cvc.uab.es/?ch=13&com=downloads (read 2026-12-22)",
        homepage="https://rrc.cvc.uab.es/?ch=13",
        citation="Huang, Chen, He, Bai, Karatzas, Lu and Jawahar (2019). ICDAR2019 Competition on "
                 "Scanned Receipt OCR and Information Extraction. ICDAR 2019. arXiv:2103.10213.",
        document_types=("invoice",),
    ),
    "docile": Source(
        name="docile",
        title="DocILE: Document Information Localization and Extraction (labelled part)",
        # Given out on request, with a personal token in the address: not a URL to download from.
        url="by request from docile.rossum.ai",
        sha256="59e0a4211fa190f44159435a65038a9a3505b94a95527bfe5d1a100d2c5026fc",
        archive="annotated-trainval.zip",
        license="Non-commercial research only (DocILE's access form): no redistribution, no access "
                "for third parties, no re-identification, deletion when the permission ends; no "
                "model trained on it is published",
        license_url="https://docile.rossum.ai/",
        license_evidence="the access form on https://docile.rossum.ai/ (read 2026-12-22)",
        homepage="https://github.com/rossumai/docile",
        citation="Šimsa, Šulc, Uřičář, Patel, Hamdi, Kocián, Skalický, Matas, Doucet, Coustaty and "
                 "Karatzas (2023). DocILE Benchmark for Document Information Localization and "
                 "Extraction. ICDAR 2023. arXiv:2302.05658.",
        document_types=("invoice",),
    ),
}
