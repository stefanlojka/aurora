"""A noisy page is also read through a median filter (ADR 0004)."""

import io
import shutil

import numpy as np
import pytest
from PIL import Image

from ml.evaluation import ocr_eval
from ml.preprocessing import ocr

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
TEXT = "\n".join(["Invoice number INV-2041", "Invoice date 2026-03-14", "Total amount 1 250.00 SEK"] * 6)


def _page(**degradation) -> Image.Image:
    deg = ocr_eval.Degradation("test", **degradation)
    return ocr_eval.render_page(TEXT, deg, ocr_eval.load_font(), seed=7, key="page").convert("L")


def _gray_noise(sigma: float) -> Image.Image:
    noise = np.random.default_rng(1).normal(0, sigma, (2200, 1700))
    return Image.fromarray(np.clip(128 + noise, 0, 255).astype(np.uint8), mode="L")


@pytest.mark.parametrize("sigma", [5, 10, 18])
def test_the_noise_level_is_the_noises_standard_deviation(sigma):
    assert ocr.noise_level(_gray_noise(sigma)) == pytest.approx(sigma, rel=0.05)


def test_text_single_specks_and_blur_are_not_noise():
    assert ocr.noise_level(_page()) == 0
    assert ocr.noise_level(_page(speckles=9000, rotate=2.5, blur=1.1)) < ocr.NOISY


def test_the_threshold_lies_between_the_fair_and_the_poor_scans():
    fair, poor, severe = (ocr.noise_level(ocr_eval.render_page(
        TEXT, deg, ocr_eval.load_font(), seed=7, key="page").convert("L")) for deg in ocr_eval.PRESETS[2:])
    assert fair < ocr.NOISY < poor < severe


def _read(monkeypatch, page, plain, filtered, **kwargs):
    """Read `page` with a stand-in for Tesseract that knows the page as it is from the filtered one."""
    seen = []

    def tesseract(exe, prepared, *, language, **_):
        kind = "plain" if prepared.tobytes() == page.tobytes() else "filtered"
        seen.append((kind, language))
        conf = {"plain": plain, "filtered": filtered}[kind]
        return ("", [], None) if conf is None else (kind, [], conf)

    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", tesseract)
    return ocr.read_image(page, **kwargs), seen


def test_a_page_without_noise_is_read_once(monkeypatch):
    reading, seen = _read(monkeypatch, _page(), 0.9, 0.99)
    assert [kind for kind, _ in seen] == ["plain"] and not reading.denoised


@pytest.mark.parametrize(("plain", "filtered", "kept"), [
    (0.70, 0.95, "filtered"),
    (0.95, 0.70, "plain"),
    (0.90, 0.90, "plain"),
    (None, ocr.DENOISED_ALONE, "filtered"),
    (None, ocr.DENOISED_ALONE - 0.01, ""),  # an unreadable page must fail, not return made-up text
    (None, None, ""),
])
def test_the_more_confident_reading_of_a_noisy_page_is_kept(monkeypatch, plain, filtered, kept):
    reading, _ = _read(monkeypatch, _gray_noise(20), plain, filtered)
    assert reading.text == kept and reading.denoised == (kept == "filtered")


def test_a_filtered_reading_that_lost_lines_is_not_kept():
    def reading(words, confidence):
        return ocr.Reading("text", [ocr.Token("word", 0, 4, (0, 0, 1, 1))] * words, confidence)

    assert ocr._better(reading(90, 0.95), reading(100, 0.87))
    assert not ocr._better(reading(89, 0.95), reading(100, 0.87))


def test_the_second_language_reads_the_filtered_page_too(monkeypatch):
    reading, seen = _read(monkeypatch, _gray_noise(20), 0.7, 0.95, language="eng+swe", second_language="swe")
    assert seen == [("plain", "eng+swe"), ("filtered", "eng+swe"), ("filtered", "swe")]
    assert reading.second is not None and reading.second.error is None


def test_the_artifact_says_whether_the_page_was_filtered(monkeypatch):
    monkeypatch.setattr(ocr, "read_image",
                        lambda *_args, **_kw: ocr.Reading("text", [], 0.9, denoised=True))
    buf = io.BytesIO()
    _page().save(buf, format="PNG")
    (page,) = ocr.extract_image(buf.getvalue(), render_previews=False)
    assert page.to_artifact()["denoised"] is True


@pytest.mark.ocr
@needs_tesseract
def test_a_page_tesseract_cannot_read_for_its_noise_is_read():
    """At this noise Tesseract alone returns nothing, or nothing right."""
    page = _page(noise_sigma=40)
    alone, _, _ = ocr.ocr_image(page, preprocess=lambda im: im)
    reading = ocr.read_image(page)
    assert "INV-2041" not in alone
    assert reading.denoised and reading.text.count("INV-2041") >= 5


@pytest.mark.ocr
@needs_tesseract
def test_a_blank_noisy_page_still_has_no_text():
    page = Image.new("L", ocr_eval.PAGE_SIZE, 210)
    noisy = ocr_eval.degrade(page, ocr_eval.Degradation("blank", noise_sigma=20, paper=210),
                             np.random.default_rng(3))
    assert not ocr.read_image(noisy).denoised
