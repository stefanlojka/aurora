import numpy as np
import pytest

from ml.classification.embedding_guard import NoveltyGuard
from ml.training import novelty_guard


def _unit(*xs):
    v = np.array(xs, dtype=np.float32)
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def _guard():
    refs = _unit([1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [0.1, 0.9, 0])
    val = _unit([0.95, 0.05, 0], [0.05, 0.95, 0])
    return NoveltyGuard.fit(refs, ["contract", "contract", "invoice", "invoice"], val,
                            ["contract", "invoice"], percentile=0)


def test_a_document_unlike_the_references_is_held_and_one_like_them_passes():
    g = _guard()
    docs = _unit([1, 0.02, 0], [0, 0, 1])
    for variant in ("one-cutoff", "per-type"):
        assert g.passes(docs, ["contract", "contract"], variant).tolist() == [True, False]


def test_per_type_compares_with_the_predicted_types_references_only():
    g = _guard()
    invoice_like = _unit([0.02, 1, 0])
    assert g.passes(invoice_like, ["invoice"], "per-type").tolist() == [True]
    assert g.passes(invoice_like, ["contract"], "per-type").tolist() == [False]
    assert g.passes(invoice_like, ["contract"], "one-cutoff").tolist() == [True]


def test_a_type_never_predicted_on_validation_never_passes():
    g = _guard()
    assert g.passes(_unit([1, 0, 0]), ["letter"], "per-type").tolist() == [False]


def test_the_cut_off_is_the_validation_percentile():
    refs = _unit([1, 0], [0, 1])
    val = _unit(*[[1, x] for x in np.linspace(0, 1, 101)])
    g = NoveltyGuard.fit(refs, ["a", "b"], val, ["a"] * 101, percentile=50)
    scores = g.scores(val, ["a"] * 101, "one-cutoff")
    assert g.cutoffs["one-cutoff"]["*"] == pytest.approx(float(np.percentile(scores, 50)))
    assert g.passes(val, ["a"] * 101, "one-cutoff").mean() == pytest.approx(0.5, abs=0.02)


def test_the_guard_only_ever_removes_auto_accepted_documents():
    g = _guard()
    vectors = _unit([1, 0, 0], [0, 0, 1], [0, 1, 0])
    pred, labels = ["contract", "contract", "contract"], ["contract", "application", "invoice"]
    out = novelty_guard.outcome(g, vectors, pred, np.array([0.99, 0.99, 0.5]), 0.9, labels,
                                ["c", "app", "inv"])
    assert out["auto_accepted_without"] == 2 and out["auto_accepted_wrong_without"] == 1
    for v in ("one-cutoff", "per-type"):
        assert out[f"auto_accepted_wrong_{v}"] == 0 and out[f"auto_accepted_{v}"] == 1


def test_the_experiment_never_offers_the_test_split():
    assert "test" not in novelty_guard.STAGES.values()


def test_only_the_1_2_1_with_published_evidence_is_unpickled(tmp_path):
    (tmp_path / "model.joblib").write_bytes(b"another model")
    with pytest.raises(SystemExit, match=r"not the 1\.2\.1 whose evidence is published"):
        novelty_guard.load_model(tmp_path, {})


def test_the_cache_is_kept_for_the_next_run(tmp_path):
    class Embedder:
        def embed(self, texts):
            return np.ones((len(texts), 3))

    novelty_guard.CachedEmbedder(Embedder(), tmp_path).embed(["a", "b"])
    assert len(novelty_guard.CachedEmbedder(None, tmp_path).embed(["a", "b"])) == 2
    assert len(list(tmp_path.iterdir())) == 1


def test_per_type_guard_fails_closed_for_type_without_references():
    refs = _unit([1, 0, 0], [0, 1, 0])
    g = NoveltyGuard.fit(refs, ["invoice", "contract"], _unit([1, 0, 0], [0, 0, 1]),
                         ["invoice", "application"])
    assert "application" not in g.cutoffs["per-type"]
    assert not g.passes(_unit([0, 0, 1]), ["application"], "per-type")[0]
