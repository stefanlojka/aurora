"""The OCR evaluation harness, and regression tests for what it found in the OCR path."""

import random
import shutil
from dataclasses import replace

import numpy as np
import pytest

from ml.datasets.synthetic import generate_corpus
from ml.evaluation import ocr_eval as E
from ml.preprocessing import ocr

needs_tesseract = pytest.mark.skipif(
    shutil.which("tesseract") is None or None in ocr.language_data(ocr.DEFAULT_LANGUAGE).values(),
    reason=f"tesseract with {ocr.DEFAULT_LANGUAGE} language data not installed")


@pytest.fixture(scope="module")
def font():
    return E.load_font()


# --- metrics ---------------------------------------------------------------------------------


def _naive_distance(a, b):
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    return d[-1][-1]


def test_edit_distance_known_values():
    assert E.edit_distance("kitten", "sitting") == 3
    assert E.edit_distance("", "abc") == 3
    assert E.edit_distance("abc", "") == 3
    assert E.edit_distance("same", "same") == 0
    assert E.edit_distance(["a", "b", "c"], ["a", "c"]) == 1  # works on word lists too


def test_edit_distance_matches_a_brute_force_implementation():
    rng = random.Random(1)
    for _ in range(300):
        a = "".join(rng.choice("abc ") for _ in range(rng.randint(0, 16)))
        b = "".join(rng.choice("abc ") for _ in range(rng.randint(0, 16)))
        assert E.edit_distance(a, b) == _naive_distance(a, b), (a, b)


def test_scoring_ignores_whitespace_layout_but_not_characters():
    exact = E.score_page("d", 1, "Total  due:\n 10.00 SEK", "Total due: 10.00 SEK", 0.9)
    assert (exact.char_errors, exact.word_errors) == (0, 0)
    wrong = E.score_page("d", 1, "Total due: 10.00 SEK", "Total due: 1O.00 SEK", 0.9)
    assert wrong.char_errors == 1
    assert wrong.word_errors == 1
    assert wrong.ref_words == 4
    assert wrong.cer == pytest.approx(1 / len("Total due: 10.00 SEK"))


def test_word_recall_is_per_class_and_uses_each_ocr_word_once():
    ref = "Invoice 2025 Wikström total total"
    hyp = "Invoice 2025 Wikstrom total"
    result = E.score_page("d", 1, ref, hyp, None)
    recall = E.word_recall_by_class([result])
    assert recall["contains a digit"] == {"words": 1, "recall": 1.0}
    assert recall["contains a non-ASCII letter"] == {"words": 1, "recall": 0.0}
    assert recall["capitalized"] == {"words": 1, "recall": 1.0}
    assert recall["other"] == {"words": 2, "recall": 0.5}  # one "total" in the output, two in the reference


def test_summary_interval_brackets_the_estimate():
    results = [E.score_page(f"d{i}", 1, "abcdefghij", "abcdefghij" if i % 3 else "abcdefghix", 0.9)
               for i in range(30)]
    s = E.summarize(results)
    assert s["cer"] == pytest.approx(10 / 300, abs=1e-4)
    assert s["cer_ci95"][0] <= s["cer"] <= s["cer_ci95"][1]
    assert s["documents"] == 30


# --- rendering -------------------------------------------------------------------------------


def test_every_character_the_generator_emits_can_be_rendered(font):
    """PIL's built-in font draws empty boxes for Swedish letters; the harness must not."""
    text = "".join(p for d in generate_corpus(400, 5, allow_holdout=True, noise_share=0.0)
                   for p in d.pages)
    missing = sorted({c for c in text if c.strip() and not E.has_glyph(font, c)})
    assert missing == []
    assert any(ord(c) > 127 for c in text), "the corpus should exercise non-ASCII letters"


def test_rendering_is_deterministic_and_depends_on_the_page_key(font):
    deg = E.PRESETS[2]
    a = E.render_page("Invoice 123", deg, font, seed=1, key="d:1")
    assert a.tobytes() == E.render_page("Invoice 123", deg, font, seed=1, key="d:1").tobytes()
    assert a.tobytes() != E.render_page("Invoice 123", deg, font, seed=1, key="d:2").tobytes()
    assert a.tobytes() != E.render_page("Invoice 123", deg, font, seed=2, key="d:1").tobytes()


def test_clean_preset_changes_nothing_and_two_columns_use_both_halves(font):
    text = " ".join(["word"] * 400)
    single = np.asarray(E.render_page(text, E.Degradation(), font, seed=1, key="k"))
    double = np.asarray(E.render_page(text, E.Degradation(columns=2), font, seed=1, key="k"))
    assert E.Degradation().parameters() == {}
    middle = single.shape[1] // 2
    assert (double[:, middle + 60:] < 128).any()  # ink right of the centre (second column)
    assert (double[:, middle - 60:middle + 60] > 250).all()  # the gutter stays empty
    assert (single < 128).any()


def test_presets_are_distinct_and_ordered_by_severity():
    names = [p.name for p in E.PRESETS]
    assert len(set(names)) == len(names)
    assert names[0] == "clean"
    assert all(p.parameters() for p in E.PRESETS[1:])


def test_run_condition_with_a_perfect_reader_has_zero_error(font):
    docs = E.sample_documents(5, 3)
    pages = iter([p for d in docs for p in d.pages])  # one worker: pages are read in this order
    cond = E.run_condition(docs, E.PRESETS[1], font, seed=1, ocr=lambda image: (next(pages), [], 0.9))
    s = E.summarize(cond.results)
    assert s["cer"] == 0 and s["wer"] == 0
    assert s["pages_without_errors"] == s["pages"]


# --- the OCR path itself (found by this harness) --------------------------------------------


@needs_tesseract
@pytest.mark.parametrize(("name", "deg"), [
    ("clean", E.Degradation()),
    ("noisy sparse page", E.Degradation(noise_sigma=10)),
    ("jpeg", E.Degradation(jpeg_quality=40)),
    ("skew 2 degrees", E.Degradation(rotate=2.0)),
    ("two columns", E.Degradation(columns=2)),
    ("two columns, skewed", E.Degradation(columns=2, rotate=2.0)),
])
def test_tesseract_reads_these_conditions(name, deg, font):
    docs = E.sample_documents(8, 2024)
    cond = E.run_condition(docs, deg, font, seed=2024, workers=4)
    s = E.summarize(cond.results)
    bound = 0.20 if deg.columns == 2 else 0.05  # two-column reading order is not perfect
    assert s["cer"] < bound, (name, s["cer"])


@needs_tesseract
def test_the_previous_configuration_failed_on_noisy_sparse_pages(font):
    """The harness must be able to see the defect it found: with the old image preparation a
    noisy page that has little ink is destroyed."""
    docs = E.sample_documents(12, 2024)
    deg = replace(E.Degradation(), noise_sigma=10)

    def old(image):
        return ocr.ocr_image(image, preprocess=E.autocontrast_1pct, psm=4)

    before = E.summarize(E.run_condition(docs, deg, font, seed=2024, ocr=old, workers=4).results)
    after = E.summarize(E.run_condition(docs, deg, font, seed=2024, workers=4).results)
    assert before["cer"] > 5 * max(after["cer"], 0.005)
