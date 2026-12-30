"""A tilted page is read straightened (ADR 0004, docs/ai-ml.md)."""

import io
import shutil

import numpy as np
import pytest
from PIL import Image

from ml.evaluation import ocr_eval
from ml.preprocessing import ocr

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
LINES = [
    "Service agreement between Example Supplies and Sample Services",
    "Contract number SA-2026-0417 starts on the first day of March",
    "Payment is due within thirty days after the invoice was received",
    "Either party may end this agreement with three months written notice",
]


@pytest.fixture(scope="module")
def page() -> Image.Image:
    return ocr_eval.render_clean("\n".join(LINES * 5), ocr_eval.load_font())


def _tilted(image: Image.Image, degrees: float) -> Image.Image:
    """The page tilted counterclockwise, as a scanner's feed would leave it."""
    return image.rotate(degrees, resample=Image.Resampling.BICUBIC, fillcolor=255)


@pytest.mark.parametrize("degrees", [2.5, -4.0, 7.0])
def test_the_tilt_is_found(page, degrees):
    assert ocr.tilt_angle(_tilted(page, degrees)) == pytest.approx(-degrees, abs=0.11)


def test_a_sparse_page_has_its_tilt_found():
    """Ink covers far less than 1% of this page."""
    sparse = ocr_eval.render_clean("Applicant: Sara Petersen\nService requested: renewal", ocr_eval.load_font())
    assert ocr.tilt_angle(_tilted(sparse, 3.0)) == pytest.approx(-3.0, abs=0.11)


@pytest.mark.parametrize("size", [(1700, 2200), (2200, 1700), (300, 2400)])
@pytest.mark.parametrize("degrees", [0.0, 2.0, -5.5, 10.0])
def test_the_quick_wide_search_finds_the_angle_that_turning_to_all_of_them_finds(monkeypatch, page, size, degrees):
    """Also on a page on its side, and on a strip too narrow to tell."""
    image = _tilted(page.crop((0, 0, *size)), degrees)
    quick = ocr.tilt_angle(image)
    monkeypatch.setattr(ocr, "_TILT_TRIED", 1000)
    assert quick == ocr.tilt_angle(image)
    assert quick == pytest.approx(-degrees if size[0] > 300 else 0.0, abs=0.11)


def test_only_a_few_angles_are_tried_by_turning_the_page(monkeypatch, page):
    turned, rotate = [], Image.Image.rotate
    monkeypatch.setattr(Image.Image, "rotate", lambda self, angle, **k: turned.append(angle) or rotate(self, angle, **k))
    ocr.tilt_angle(page)
    assert len(turned) <= 12  # the best three, the eight around the best, and the page as it is


def test_a_page_without_rows_of_print_has_no_tilt(page):
    noise = np.random.default_rng(1).normal(0, 20, (2200, 1700))
    assert ocr.tilt_angle(page) == 0.0
    assert ocr.tilt_angle(Image.new("L", (1700, 2200), 255)) == 0.0
    assert ocr.tilt_angle(Image.fromarray(np.clip(128 + noise, 0, 255).astype(np.uint8), mode="L")) == 0.0


def test_the_corners_a_straightened_page_gains_are_paper():
    gray = Image.new("L", (400, 600), 210)
    straight = ocr._straightened(gray, 5.0)
    assert straight.size[0] > 400 and straight.getpixel((0, 0)) == 210
    assert ocr._straightened(gray.convert("RGB"), 5.0).getpixel((0, 0)) == (210, 210, 210)


def _read(monkeypatch, image, straight, plain, **kwargs):
    """Read `image` with a stand-in for Tesseract that knows the straightened page by its size."""
    seen = []

    def tesseract(exe, prepared, *, language, **_):
        kind = "plain" if prepared.size == image.size else "straight"
        seen.append((kind, language))
        conf = {"plain": plain, "straight": straight}[kind]
        return ("", [], None) if conf is None else (kind, [], conf)

    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", tesseract)
    return ocr.read_image(image, **kwargs), seen


def test_a_page_tilted_less_than_the_minimum_is_read_as_it_is(monkeypatch, page):
    reading, seen = _read(monkeypatch, _tilted(page, ocr.MIN_TILT - 0.5), 0.9, 0.9)
    assert [kind for kind, _ in seen] == ["plain"] and reading.straightened == 0.0


def test_a_tilted_page_is_read_straightened_only(monkeypatch, page):
    reading, seen = _read(monkeypatch, _tilted(page, 3.0), 0.9, 0.95)
    assert [kind for kind, _ in seen] == ["straight"]
    assert reading.text == "straight" and reading.straightened == pytest.approx(-3.0, abs=0.11)


@pytest.mark.parametrize(("straight", "plain", "kept"), [
    # Tesseract's confidence hardly falls on a tilted page, so it can't speak against straightening.
    (ocr.DENOISED_ALONE - 0.1, 0.95, "straight"),
    (None, 0.95, "plain"),
    (ocr.DENOISED_ALONE - 0.1, None, ""),  # an unreadable page must fail, not return made-up text
    (None, None, ""),
])
def test_an_unsure_straightened_reading_is_weighed_against_the_page_as_it_is(monkeypatch, page, straight,
                                                                              plain, kept):
    reading, seen = _read(monkeypatch, _tilted(page, 3.0), straight, plain)
    # An unsure reading is also tried upside down (TURN_BELOW), so the straightened page may be read twice.
    assert seen[0][0] == "straight" and seen[-1][0] == "plain"
    assert reading.text == kept and bool(reading.straightened) == (kept == "straight")


def test_the_second_language_reads_the_straightened_page_too(monkeypatch, page):
    reading, seen = _read(monkeypatch, _tilted(page, 3.0), 0.9, 0.9, language="eng+swe", second_language="swe")
    assert seen == [("straight", "eng+swe"), ("straight", "swe")]
    assert reading.second is not None and reading.second.error is None


def test_the_preview_and_the_artifact_show_the_straightened_page(monkeypatch, page):
    tilted = _tilted(page, 3.0).convert("RGB")
    monkeypatch.setattr(ocr, "read_image", lambda *_a, **_kw: ocr.Reading("text", [], 0.9, straightened=-3.0))
    buf = io.BytesIO()
    tilted.save(buf, format="PNG")
    (result,) = ocr.extract_image(buf.getvalue(), render_previews=False)
    assert (result.width, result.height) == ocr._straightened(tilted, -3.0).size
    assert result.to_artifact()["straightened"] == -3.0 and result.to_artifact()["turned"] == 0


@pytest.mark.ocr
@needs_tesseract
def test_a_page_tilted_by_five_degrees_is_read_right(page):
    tilted = _tilted(page, 5.0)
    reading = ocr.read_image(tilted)
    found = ocr_eval.score_page("page", 1, "\n".join(LINES * 5), reading.text, reading.confidence)
    assert reading.straightened == pytest.approx(-5.0, abs=0.11)
    assert reading.text.count("SA-2026-0417") == 5 and found.cer < 0.01
