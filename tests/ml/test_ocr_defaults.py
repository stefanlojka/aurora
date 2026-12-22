"""Defaults of the OCR image path, each the fix for a defect found by measuring it."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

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


def test_scanned_pages_are_read_again_with_swedish_only_by_default():
    """It shows names whose å, ä or ö the first reading dropped (approved-documents-and-names.md)."""
    from app.core.config import Settings

    assert Settings.model_fields["ocr_second_language"].default == "swe"


def test_the_text_a_scan_brings_is_checked_by_default():
    """Nobody sees that text, and it can say something else than the page (hidden-text-warning.md)."""
    from app.core.config import Settings

    assert Settings.model_fields["ocr_check_text_layers"].default is True


def test_missing_language_data_fails_instead_of_reading_with_less(monkeypatch):
    """Tesseract only warns and exits 0 when a language file is missing."""
    import subprocess

    stderr = b"Error opening data file /usr/share/tessdata/swe.traineddata\nFailed loading language 'swe'\n"
    monkeypatch.setattr(ocr.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, b"level\tpage_num\n", stderr))
    with pytest.raises(ocr.OcrError, match="lacks language data") as exc:
        ocr._tesseract("tesseract", Image.new("L", (10, 10), 255), language="eng+swe", timeout=5, psm=3)
    assert not exc.value.retryable


@pytest.mark.skipif(not (sys.platform == "linux" and shutil.which("setpriv")),
                    reason="parent-death signals need Linux and setpriv")
def test_tesseract_dies_when_the_worker_process_is_killed(tmp_path):
    """A worker child killed at its hard time limit must not leave Tesseract running."""
    pid_file = tmp_path / "tesseract.pid"
    fake = tmp_path / "tesseract"
    fake.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 60\n")
    fake.chmod(0o755)
    worker = subprocess.Popen([sys.executable, "-c", (  # noqa: S603 - fixed interpreter, test code
        "from PIL import Image; from ml.preprocessing import ocr; "
        f"ocr._tesseract({str(fake)!r}, Image.new('L', (10, 10), 255), language='eng', timeout=120, psm=3)")])
    deadline = time.monotonic() + 30
    while not pid_file.exists() or not pid_file.read_text().strip():
        assert time.monotonic() < deadline and worker.poll() is None, "fake tesseract never started"
        time.sleep(0.05)
    tesseract_pid = int(pid_file.read_text())
    worker.kill()  # what the worker runner does at the hard time limit
    worker.wait()
    deadline = time.monotonic() + 10
    while _alive(tesseract_pid):
        assert time.monotonic() < deadline, "tesseract outlived the killed worker"
        time.sleep(0.05)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie no one has reaped yet is dead too.
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split(") ")[-1]
    except (FileNotFoundError, ProcessLookupError):  # reaped meanwhile
        return False
    return not state.startswith("Z")


def test_dies_with_parent_only_wraps_on_linux_with_setpriv(monkeypatch):
    monkeypatch.setattr(ocr.sys, "platform", "darwin")
    assert ocr.dies_with_parent(["tesseract", "x"]) == ["tesseract", "x"]
    monkeypatch.setattr(ocr.sys, "platform", "linux")
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/setpriv" if name == "setpriv" else None)
    assert ocr.dies_with_parent(["tesseract", "x"]) == ["/usr/bin/setpriv", "--pdeathsig", "KILL", "tesseract", "x"]


def test_zero_dimension_pdf_and_expired_ocr_deadline_fail_cleanly():
    class ZeroPage:
        def get_size(self):
            return (0.0, 600.0)

    with pytest.raises(ocr.OcrError, match="invalid dimensions") as exc:
        ocr._render_dpi(ZeroPage(), 200, ocr.MAX_PAGE_PIXELS)
    assert not exc.value.retryable

    with pytest.raises(ocr.OcrError, match="budget exceeded") as timeout_exc:
        ocr._remaining_timeout(120, time.monotonic() - 1.0)
    assert timeout_exc.value.retryable
