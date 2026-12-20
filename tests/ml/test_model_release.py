"""Pretrained model releases: reproducible archives, pinned hashes, safe unpacking."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile

import pytest

from ml.classification.vocabulary import names_in_vocabulary
from ml.releases import PACKAGE_FILES, ModelRelease
from scripts import build_model_release, fetch_model

META = {"name": "document-classifier", "version": "9.9.9",
        "training_sources": ["synthetic", "cuad", "fatura"]}


def _package(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "model.joblib").write_bytes(b"model bytes")
    (pkg / "metadata.json").write_text(json.dumps(META))
    (pkg / "evaluation.json").write_text("{}")
    (pkg / "evaluation_report.md").write_text("# report")
    return pkg


def _release(archive: bytes, model: bytes = b"model bytes") -> ModelRelease:
    return ModelRelease("document-classifier", "9.9.9", hashlib.sha256(archive).hexdigest(),
                        hashlib.sha256(model).hexdigest())


def test_the_archive_is_byte_reproducible_and_credits_each_source(tmp_path):
    pkg = _package(tmp_path)
    first = build_model_release.build_archive(pkg, META)
    assert build_model_release.build_archive(pkg, META) == first
    with tarfile.open(fileobj=io.BytesIO(first), mode="r:gz") as tar:
        assert sorted(tar.getnames()) == sorted(PACKAGE_FILES)
        notice = tar.extractfile("NOTICE.md").read().decode()
    assert "CUAD" in notice and "FATURA" in notice and notice.count("CC BY 4.0") == 2
    assert notice.count("read by OCR") == 1  # FATURA's images, not CUAD's text


def test_a_pinned_archive_unpacks_into_the_package_directory(tmp_path):
    archive = build_model_release.build_archive(_package(tmp_path), META)
    target = fetch_model.unpack(_release(archive), archive, tmp_path / "models")
    assert target == tmp_path / "models" / "document-classifier" / "9.9.9"
    assert (target / "model.joblib").read_bytes() == b"model bytes"
    assert sorted(p.name for p in target.iterdir()) == sorted(PACKAGE_FILES)


def test_other_bytes_are_refused_and_nothing_is_written(tmp_path):
    archive = build_model_release.build_archive(_package(tmp_path), META)
    with pytest.raises(fetch_model.FetchError, match="SHA-256"):
        fetch_model.unpack(_release(archive), archive + b"x", tmp_path / "models")
    with pytest.raises(fetch_model.FetchError, match=r"model\.joblib"):
        fetch_model.unpack(_release(archive, model=b"other"), archive, tmp_path / "models")
    assert not (tmp_path / "models").exists()


def test_an_archive_with_other_members_is_refused(tmp_path):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name in [*PACKAGE_FILES, "../escape.py"]:
            info = tarfile.TarInfo(name)
            info.size = 1
            tar.addfile(info, io.BytesIO(b"x"))
    archive = raw.getvalue()
    with pytest.raises(fetch_model.FetchError, match="unexpected archive member"):
        fetch_model.unpack(_release(archive, model=b"x"), archive, tmp_path / "models")
    assert not (tmp_path / "escape.py").exists()


def test_the_name_check_counts_names_but_not_titles_or_phrases():
    texts = ["By: Zorblat Quindle\nName: Chief Executive\nAttn: Further Assurances",
             "The parties give further assurances as needed."]
    counts = names_in_vocabulary(
        ["zorblat quindle", "chief executive", "further assurances", "agreement"], texts)
    assert counts["name_pairs_in_vocabulary"] == 3
    assert counts["job_titles_or_companies"] == 1
    assert counts["ordinary_lower_case_phrases"] == 1
    assert counts["likely_person_names"] == 1
    assert names_in_vocabulary(["agreement"], texts)["likely_person_names"] == 0


def test_a_model_trained_on_approved_documents_is_never_packed(tmp_path, capsys):
    pkg = _package(tmp_path)
    (pkg / "metadata.json").write_text(json.dumps(
        {**META, "quality_gates": {"passed": True, "failed": []},
         "dataset_manifest": {"feedback": {"read": 3, "accepted": 2, "rejected": {}}}}))
    out = tmp_path / "out"
    assert build_model_release.main([str(pkg), "--out", str(out)]) == 1
    assert "approved documents" in capsys.readouterr().out and not out.exists()


def test_with_nothing_published_fetching_says_so(monkeypatch, capsys):
    monkeypatch.setattr(fetch_model, "RELEASES", {})
    assert fetch_model.main([]) == 1
    assert "no pretrained package is published" in capsys.readouterr().out
