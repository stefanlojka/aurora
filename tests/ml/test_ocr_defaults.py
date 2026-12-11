"""Defaults of the OCR image path, each the fix for a defect found by measuring it."""

import numpy as np
import pytest
from PIL import Image, ImageOps

from ml.preprocessing import ocr


def test_default_image_preparation_does_not_stretch_contrast():
    """A percentile contrast stretch turned background noise into speckle on sparse pages."""
    rng = np.random.default_rng(0)
    arr = np.full((300, 300), 250, dtype=np.uint8)
    arr[100:104, 50:250] = 30  # a thin line of text: well under 1% of the pixels
    arr = np.clip(arr + rng.normal(0, 8, arr.shape), 0, 255).astype(np.uint8)
    image = Image.fromarray(arr, mode="L")
    assert np.array_equal(np.asarray(ocr._preprocess(image)), arr)
    assert not np.array_equal(np.asarray(ImageOps.autocontrast(image, cutoff=1)), arr)


def test_default_page_segmentation_mode_is_the_automatic_one():
    """Modes 4 and 6 assume one column: they read two-column pages straight across."""
    assert ocr.DEFAULT_PSM == 3


def test_small_images_are_also_read_upscaled_by_a_whole_factor():
    """Tesseract misread FATURA's 72-dpi invoices; at twice the size it read them."""
    assert ocr.upscale_factor(595, 841) == 2       # FATURA, about 72 dpi
    assert ocr.upscale_factor(1100, 850) == 2      # Letter at 100 dpi
    assert ocr.upscale_factor(200, 300) == 4       # capped
    assert ocr.upscale_factor(1700, 2200) == 1     # PDF pages rendered at 200 dpi
    assert ocr.upscale_factor(1600, 900) == 1


def _fake_tesseract(confidence_by_width):
    def run(exe, prepared, **kwargs):
        conf = confidence_by_width[prepared.width]
        return f"read at {prepared.width}", [ocr.Token("read", 0, 4, (0, 0, 1, 1), conf)], conf
    return run


@pytest.mark.parametrize(("confidences", "kept"), [
    ({595: 0.62, 1190: 0.91}, "read at 1190"),  # small text: the upscaled reading is better
    ({595: 0.83, 1190: 0.58}, "read at 595"),   # speckles enlarged into marks: keep the original
])
def test_the_more_confident_reading_of_a_small_image_is_kept(monkeypatch, confidences, kept):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract", _fake_tesseract(confidences))
    text, tokens, _ = ocr.ocr_image(Image.new("RGB", (595, 841), "white"))
    assert text == kept and tokens[0].bbox == (0, 0, 1, 1)  # boxes stay relative to the page


def test_large_images_and_harness_variants_are_read_once(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_tesseract",
                        lambda exe, prepared, **kw: calls.append(prepared.size) or ("", [], None))
    ocr.ocr_image(Image.new("RGB", (1700, 2200), "white"))
    ocr.ocr_image(Image.new("RGB", (595, 841), "white"), preprocess=lambda im: im.convert("L"))
    assert calls == [(1700, 2200), (595, 841)]


def test_an_unreadable_small_image_stays_unreadable(monkeypatch):
    """The upscaled reading of a page with no text is noise read as words."""
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    readings = {595: ("", [], None), 1190: ("~ ., ii", [], 0.25)}
    monkeypatch.setattr(ocr, "_tesseract", lambda exe, prepared, **kw: readings[prepared.width])
    assert ocr.ocr_image(Image.new("RGB", (595, 841), "white"))[0] == ""


def test_language_data_hashes_each_language_file_tesseract_reads(monkeypatch, tmp_path):
    import hashlib
    import subprocess

    (tmp_path / "eng.traineddata").write_bytes(b"english")
    listing = f'List of available languages in "{tmp_path}/" (2):\neng\nosd\n'
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, listing, ""))
    assert ocr.language_data("eng+swe") == {"eng": hashlib.sha256(b"english").hexdigest(), "swe": None}


def test_the_ocr_worker_reads_english_and_swedish_by_default():
    """English data drops å, ä and ö from Swedish names (ADR 0004)."""
    from app.core.config import Settings

    assert ocr.DEFAULT_LANGUAGE == "eng+swe"
    assert Settings.model_fields["ocr_language"].default == ocr.DEFAULT_LANGUAGE


def test_missing_language_data_fails_instead_of_reading_with_less(monkeypatch):
    """Tesseract only warns and exits 0 when a language file is missing."""
    import subprocess

    stderr = b"Error opening data file /usr/share/tessdata/swe.traineddata\nFailed loading language 'swe'\n"
    monkeypatch.setattr(ocr.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, b"level\tpage_num\n", stderr))
    with pytest.raises(ocr.OcrError, match="lacks language data") as exc:
        ocr._tesseract("tesseract", Image.new("L", (10, 10), 255), language="eng+swe", timeout=5, psm=3)
    assert not exc.value.retryable
