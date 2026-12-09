"""Defaults of the OCR image path, each the fix for a defect found by measuring it."""

import numpy as np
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
