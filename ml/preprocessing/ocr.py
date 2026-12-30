"""Text and layout extraction from PDFs and images.

Strategy (ADR 0004):
1. Born-digital PDF pages: use the embedded text layer (exact, fast) via pdfium.
2. Scanned pages / images or PDF pages without usable text: render and run
   Tesseract, keeping per-word boxes and confidences.
3. Pages scanned upside down or sideways are turned upright, also when the scanner's own text
   layer is the noise its software read from the turned page.
4. Pages tilted by MIN_TILT degrees or more are read straightened.
5. What somebody typed into a PDF's form fields is printed into the page first, in memory, and its
   text goes beside its label.

For both paths we produce page text plus a token list with character offsets and
normalized bounding boxes, so extracted fields can be traced back to a region
of the page image.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import math
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageOps

log = logging.getLogger("aurora.ocr.pdf")

MIN_TEXT_LAYER_CHARS = 40
# Tesseract page-segmentation mode 3: automatic layout analysis, which reads columns in order
# and tolerates skew. Modes 4 and 6 assume one column: on two-column pages they read straight
# across (CER about 0.65), and mode 4 also fails on pages skewed by 2 degrees or more.
DEFAULT_PSM = 3
# The most pixels of a page in memory, as for uploaded images (AURORA_MAX_IMAGE_PIXELS). A page at
# 200 dpi reaches it at about 80 x 80 cm. A PDF page can be 5 m wide and the file still be small.
MAX_PAGE_PIXELS = 40_000_000
# Tesseract refuses an image with a longer side.
MAX_PAGE_SIDE = 32_000
# Bounds per-page extracted text/tokens so a compressed PDF text-bomb cannot OOM workers or
# exceed PostgreSQL's 1 MiB tsvector limit.
MAX_PAGE_CHARS = 250_000
MAX_PAGE_TOKENS = 50_000
PREVIEW_MAX_SIDE = 1600


class OcrError(RuntimeError):
    """Text extraction failed. `retryable` distinguishes transient from permanent errors."""

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Token:
    text: str
    start: int
    end: int
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1 relative to page (0..1)
    confidence: float | None = None


@dataclass
class Page:
    page_number: int
    text: str
    method: str  # text_layer | ocr
    width: int
    height: int
    tokens: list[Token] = field(default_factory=list)
    confidence: float | None = None  # mean word confidence (0..1) for OCR pages
    image_png: bytes | None = None
    # Degrees clockwise the page was turned to be upright (0, 90, 180 or 270). The preview and
    # the boxes show it turned, so they differ from the original file.
    turned: int = 0
    denoised: bool = False  # read through a noise filter; the preview shows the page without it
    second: SecondReading | None = None
    # Degrees counterclockwise the tilted page was straightened by before it was turned (see
    # MIN_TILT). The preview and the boxes show it straightened, and so somewhat larger.
    straightened: float = 0.0
    # Our own reading of a scan whose text came with the file, to show where the two differ
    # (docs/ai-ml.md). The page's text stays the file's.
    picture: SecondReading | None = None

    def to_artifact(self) -> dict:
        out = {
            "page_number": self.page_number,
            "method": self.method,
            "width": self.width,
            "height": self.height,
            "confidence": self.confidence,
            "turned": self.turned,
            "straightened": self.straightened,
            "denoised": self.denoised,
            "text": self.text,
            "tokens": [
                {"t": t.text, "s": t.start, "e": t.end, "b": [round(c, 4) for c in t.bbox],
                 "c": t.confidence}
                for t in self.tokens
            ],
        }
        if self.second is not None:
            out["second"] = self.second.to_artifact()
        if self.picture is not None:
            out["picture"] = self.picture.to_artifact()
        return out


@dataclass
class SecondReading:
    """The same image read again with other language data, to show where a name was misread
    (docs/ai-ml.md), or a page's picture read to check
    the text that came with it (Page.picture). Only words and their places are kept. If it failed,
    `error` says why and the page keeps its text."""

    language: str
    tokens: list[Token] = field(default_factory=list)
    error: str | None = None

    def to_artifact(self) -> dict:
        if self.error is not None:
            return {"language": self.language, "error": self.error}
        return {"language": self.language,
                "tokens": [{"t": t.text, "b": [round(c, 4) for c in t.bbox]} for t in self.tokens]}


# Tesseract's languages: English and Swedish. Swedish data reads å, ä and ö, which English
# data drops; it reads some English invoice characters worse (ADR 0004). The OCR worker's
# AURORA_OCR_LANGUAGE defaults to the same value.
DEFAULT_LANGUAGE = "eng+swe"


def tesseract_version() -> str:
    exe = shutil.which("tesseract")
    if not exe:
        return "tesseract-unavailable"
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10, check=False)  # noqa: S603
    first = (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else ""
    return first.strip() or "tesseract"


def language_data(language: str) -> dict[str, str | None]:
    """The SHA-256 of each language model `language` names ("eng+swe"), from the directory
    Tesseract reads them from (TESSDATA_PREFIX or its default); None for one it doesn't have.
    Two runs with the same engine version but other language files read differently."""
    exe = shutil.which("tesseract")
    langs = language.split("+")
    if not exe:
        return dict.fromkeys(langs)
    out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=10, check=False)  # noqa: S603
    first = (out.stdout or out.stderr).splitlines()[:1]
    # 'List of available languages in "/usr/share/tesseract-ocr/5/tessdata/" (3):'
    start, end = (first[0].find('"'), first[0].rfind('"')) if first else (-1, -1)
    directory = Path(first[0][start + 1:end]) if 0 <= start < end else None
    digests: dict[str, str | None] = {}
    for lang in langs:
        path = directory / f"{lang}.traineddata" if directory else None
        digests[lang] = hashlib.sha256(path.read_bytes()).hexdigest() if path and path.is_file() else None
    return digests


# Images whose longer side is under this many pixels are read twice: as they are and scaled
# up by a whole factor (at most MAX_UPSCALE), and the reading with the higher mean word
# confidence is kept (ADR 0004). Tesseract misreads small text: on FATURA's training sample
# (595 x 841 pixel invoices, about 72 dpi), the upscaled reading cut wrong unflagged
# invoice numbers from 41 to 6 of 800. Always upscaling would also enlarge speckle noise
# into marks Tesseract reads as text (CER 6% -> 25% on the harness's "poor" scans), and
# keeping the more confident reading avoids that. Pages rendered from PDFs at 200 dpi are
# larger and are read once.
MIN_LONG_SIDE = 1600
MAX_UPSCALE = 4


def upscale_factor(width: int, height: int) -> int:
    long_side = max(width, height)
    if long_side <= 0 or long_side >= MIN_LONG_SIDE:
        return 1
    return min(MAX_UPSCALE, math.ceil(MIN_LONG_SIDE / long_side))


def _preprocess(image: Image.Image) -> Image.Image:
    """Orientation and grayscale only.

    No contrast stretching: a percentile cutoff treats the text of a sparse page as an
    outlier and turns background noise into black-and-white speckle (measured CER 0.66 on
    noisy pages with under 1% ink, against 0.00x without it; see docs/decisions.md).
    Tesseract binarizes internally.
    """
    return ImageOps.exif_transpose(image).convert("L")


# Tesseract's reading collapses when a page is noisy enough: at full resolution, 0.5% of the
# characters are wrong at a noise of 20 gray levels, 44% at 30 and 99.7% at 40. A 3 x 3 median
# filter brings that back to 0.6%, but erases thin strokes of small text. So only a page with
# noise is also read filtered, and _better chooses between the readings (ADR 0004). NOISY lies
# between the generated "fair" pages (up to 1.0), which read well as they are, and the "poor"
# ones (from 2.2).
NOISY = 1.5
# The filtered reading must have at least this share of the other's characters: it can lose whole
# lines, and the confidence, a mean over the words that were found, doesn't show that.
DENOISED_KEEPS = 0.9
# Where the page as it is has no text at all, the filtered reading must be at least this confident:
# below it, it was mostly made up, and an unreadable page must fail.
DENOISED_ALONE = 0.6
# Zero on smooth areas and even slopes, so on most of a page it shows only the noise.
_NOISE_KERNEL = ImageFilter.Kernel((3, 3), (1, -2, 1, -2, 4, -2, 1, -2, 1), scale=1, offset=128)


def noise_level(image: Image.Image) -> float:
    """The noise of a grayscale page, roughly its standard deviation in gray levels. White paper
    shows about half, because noise can't make it brighter than white. From the median, so text
    and single specks don't count."""
    counts = image.filter(_NOISE_KERNEL).histogram()
    sizes = [counts[128], *(counts[128 + i] + counts[128 - i] for i in range(1, 128)), counts[0]]
    half, seen = sum(sizes) / 2, 0
    for size, count in enumerate(sizes):
        if seen + count >= half:
            median = size - 0.5 + (half - seen) / count if size else 0.0
            return median / 0.6745 / 6  # the median of normal noise, and the kernel's gain
        seen += count
    return 0.0


def _denoised(image: Image.Image) -> Image.Image:
    return image.filter(ImageFilter.MedianFilter(3))


# Tesseract skips words in a table's narrow cells, such as the number and the date in the box of an
# invoice. So the upright lines are erased before a page is read (docs/ai-ml.md); without the others
# too, it read more rows as columns. Shorter lines can be a letter's stroke; thicker ones are a
# heading's or a bar. As shares of the page's long side: 9 mm long and 1.5 mm thick on A4.
RULE_LENGTH, RULE_THICK = 0.03, 0.005
# Darker than this gray level, or than this share of the paper's where a photo is dim.
_RULE_DARK, _RULE_DARK_SHARE = 160, 0.75


def _shifted(mask: Image.Image, by: int, down: bool) -> Image.Image:
    out = Image.new("L", mask.size, 0)
    out.paste(mask, (0, by) if down else (by, 0))
    return out


def _doubling(length: int) -> list[int]:
    """Shifts that together cover `length` pixels, each at most as far as those before it reach."""
    steps, covered = [], 1
    while covered < length:
        steps.append(min(covered, length - covered))
        covered += steps[-1]
    return steps


def _runs(mask: Image.Image, length: int, down: bool) -> Image.Image:
    """The white pixels of a mask that lie in a run of at least `length` along a row or a column:
    shrunk by shifting and comparing, and grown back the same way."""
    for by in _doubling(length):
        mask = ImageChops.darker(mask, _shifted(mask, by, down))
    for by in _doubling(length):
        mask = ImageChops.lighter(mask, _shifted(mask, -by, down))
    return mask


def _grown(mask: Image.Image, by: int) -> Image.Image:
    for down in (False, True):
        for step in _doubling(by):
            mask = ImageChops.lighter(mask, ImageChops.lighter(_shifted(mask, step, down),
                                                               _shifted(mask, -step, down)))
    return mask


def _without_rules(image: Image.Image) -> Image.Image:
    """A grayscale page without the upright lines of its tables and boxes; the same image if it has none."""
    side = max(image.size)
    paper = _percentile(image.histogram(), 0.5)
    limit = min(_RULE_DARK, _RULE_DARK_SHARE * paper)
    dark = image.point([255 if level < limit else 0 for level in range(256)])
    thick = max(6, round(RULE_THICK * side))
    long = _runs(dark, max(20, round(RULE_LENGTH * side)), down=True)
    rules = ImageChops.subtract(long, _runs(long, thick, down=False))
    if rules.getbbox() is None:
        return image
    # The dark between white letters is thin too: nothing is erased in a dark cell or right beside it.
    cells = _grown(_runs(_runs(dark, thick, down=False), thick, down=True), 2 * thick)
    rules = ImageChops.subtract(rules, cells)
    if rules.getbbox() is None:
        return image
    # A pixel more on each side: a line's edges are gray.
    return ImageChops.lighter(image, rules.filter(ImageFilter.MaxFilter(3)))


# Tesseract reads a page tilted by 2 degrees almost as well as a straight one, and one tilted by 3
# or 5 degrees badly (5% and 15% of the characters wrong) without being less confident, so its
# confidence can't choose between the readings. A page tilted by at least MIN_TILT is read
# straightened instead (docs/ai-ml.md). On blurred, low-resolution
# development pages tilted by 1.5 degrees, straightening cost more than it gained.
MIN_TILT = 2.0
MAX_TILT = 10.0  # tilts are looked for up to this many degrees either way
# The page is reduced to this long side for estimating its tilt: rows of print stay apart.
_TILT_SIDE = 1000
# Turning it to all of about 50 angles takes a quarter of a second. So the wide search squeezes it to
# this width and shifts its columns instead, and only the best few angles are tried by turning. The
# very best alone isn't always the right one: a page of a real invoice tilted by 7 degrees was missed.
_TILT_COLUMNS, _TILT_TRIED = 64, 3
# Ink and paper must differ by this many gray levels, or there is nothing to go by.
_TILT_CONTRAST = 30
# A tilt counts only if its rows are this much sharper than the page's as it is.
TILT_GAIN = 2.0


def _percentile(histogram: list[int], share: float) -> int:
    target, seen = share * sum(histogram), 0
    for level, count in enumerate(histogram):
        seen += count
        if seen >= target:
            return level
    return len(histogram) - 1


def tilt_angle(image: Image.Image) -> float:
    """The degrees to turn a grayscale page counterclockwise (PIL's sense) so that its rows of print
    lie straight, to 0.1 degrees. 0.0 where that is unclear: too little ink, or rows hardly
    sharper turned than as they are (noise, a photo)."""
    angle, gain = _tilt(image)
    return angle if gain >= TILT_GAIN else 0.0


def _tilt(image: Image.Image) -> tuple[float, float]:
    """The best turn and how much sharper its rows are than the page's as it is.

    Each candidate turn of the page's ink is summed row by row. Rows of print and the white rows
    between them differ most when the page is straight. The wide search only picks the candidates."""
    small = image.copy()
    small.thumbnail((_TILT_SIDE, _TILT_SIDE))
    histogram = small.histogram()
    # The darkest 0.1%: on a sparse page, ink covers less than 1% (as with the contrast stretch).
    dark, paper = _percentile(histogram, 0.001), _percentile(histogram, 0.5)
    if paper - dark < _TILT_CONTRAST:
        return 0.0, 1.0
    cut = (dark + paper) / 2
    ink = small.point(lambda v: 255 if v < cut else 0)
    seen: dict[int, float] = {}

    def sharpness(tenths: int) -> float:
        if tenths not in seen:
            turned = ink.rotate(tenths / 10, resample=Image.Resampling.BILINEAR, expand=True)
            seen[tenths] = _row_contrast(turned)
        return seen[tenths]

    width, height = ink.size
    columns = min(_TILT_COLUMNS, width)
    squeezed = ink.resize((columns, height), Image.Resampling.BOX)
    margin = math.ceil(width / 2 * math.tan(math.radians(MAX_TILT))) + 1  # nothing is shifted off the page

    def roughly(tenths: int) -> float:
        slope = math.tan(math.radians(tenths / 10)) * width / columns
        return _row_contrast(squeezed.transform(
            (columns, height + 2 * margin), Image.Transform.AFFINE,
            (1, 0, 0, slope, 1, -margin - slope * columns / 2), resample=Image.Resampling.BILINEAR))

    limit = round(MAX_TILT * 10)
    wide = sorted(range(-limit, limit + 1, 5), key=lambda t: (roughly(t), -abs(t)), reverse=True)
    best = max(wide[:_TILT_TRIED], key=lambda t: (sharpness(t), -abs(t)))
    best = max(range(best - 4, best + 5), key=lambda t: (sharpness(t), -abs(t)))
    return best / 10, sharpness(best) / sharpness(0) if sharpness(0) else 1.0


def _row_contrast(ink: Image.Image) -> float:
    """How much the rows of a page differ from the next ones in their amount of ink."""
    rows = ink.resize((1, ink.height), Image.Resampling.BOX).tobytes()
    return sum((b - a) ** 2 for a, b in pairwise(rows))


def _straightened(image: Image.Image, angle: float) -> Image.Image:
    """The page turned by `angle` degrees counterclockwise, the corners it gains filled with the
    page's own paper."""
    paper = _percentile(image.convert("L").histogram(), 0.5)
    fill = paper if image.mode == "L" else (paper,) * len(image.getbands())
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill)


def _upscaled(image: Image.Image, factor: int) -> Image.Image:
    return image.resize((image.width * factor, image.height * factor), Image.Resampling.LANCZOS)


@dataclass
class Reading:
    """What Tesseract read from an image. Boxes are relative to the image as `turned`."""

    text: str
    tokens: list[Token]
    confidence: float | None
    turned: int = 0
    scale: int = 1  # the whole factor the image was enlarged by before reading
    denoised: bool = False  # read through the noise filter (see NOISY)
    second: SecondReading | None = None
    straightened: float = 0.0  # degrees the page was straightened by before anything else (MIN_TILT)


# A page read with a mean word confidence under TURN_BELOW is read again upside down, and that
# reading is kept if its confidence is higher by TURN_GAIN (ADR 0004). That covers all four ways
# a page can lie: Tesseract also reads sideways text, but only when its lines run downwards.
TURN_BELOW = 0.6
TURN_GAIN = 0.15
# With at least this many longer words, most of them taller than wide, the page is sideways.
SIDEWAYS_WORDS = 5
SIDEWAYS_LETTERS = 4


def ocr_image(
    image: Image.Image, *, language: str = DEFAULT_LANGUAGE, timeout: int = 120,
    preprocess: Callable[[Image.Image], Image.Image] | None = None, psm: int = DEFAULT_PSM,
) -> tuple[str, list[Token], float | None]:
    """Run Tesseract (TSV output) and rebuild text with word offsets and boxes.

    `preprocess` and `psm` (Tesseract's page-segmentation mode) exist so the evaluation
    harness can compare variants. Production callers leave them at the defaults; only a call
    without `preprocess` also reads a small image upscaled (see MIN_LONG_SIDE), a noisy one
    filtered (see NOISY) and a badly read one upside down. Token boxes are relative to the
    page, so they don't depend on the scale read.
    """
    r = read_image(image, language=language, timeout=timeout, preprocess=preprocess, psm=psm)
    return r.text, r.tokens, r.confidence


def _remaining_timeout(timeout: int, deadline: float | None) -> float:
    if deadline is None:
        return float(timeout)
    left = deadline - time.monotonic()
    if left <= 0:
        raise OcrError("OCR time budget exceeded", retryable=True)
    return min(float(timeout), left)


def read_image(
    image: Image.Image, *, language: str = DEFAULT_LANGUAGE, timeout: int = 120,
    preprocess: Callable[[Image.Image], Image.Image] | None = None, psm: int = DEFAULT_PSM,
    second_language: str | None = None, deadline: float | None = None,
) -> Reading:
    """`ocr_image`, also saying whether the page was turned. With `second_language`, the image
    that gave the kept reading is read again with that language data (see SecondReading)."""
    reading = _read_image(image, language=language, timeout=timeout, preprocess=preprocess,
                          psm=psm, deadline=deadline)
    if second_language and preprocess is None and reading.text:
        reading.second = _second_reading(image, reading, second_language, timeout, psm, deadline)
    return reading


def _second_reading(image: Image.Image, reading: Reading, language: str, timeout: int,
                    psm: int, deadline: float | None = None) -> SecondReading:
    """Straightened, without upright lines, filtered, turned and enlarged as the kept reading was, so the
    places match. A failure is recorded, not raised: the first reading is complete without it."""
    prepared = _preprocess(image)
    if reading.straightened:
        prepared = _straightened(prepared, reading.straightened)
    prepared = _without_rules(prepared)
    if reading.denoised:
        prepared = _denoised(prepared)
    if reading.turned:
        prepared = prepared.transpose(_TURN[reading.turned])
    if reading.scale > 1:
        prepared = _upscaled(prepared, reading.scale)
    try:
        _, tokens, _ = _tesseract(shutil.which("tesseract") or "tesseract", prepared,
                                  language=language, timeout=timeout, psm=psm, deadline=deadline)
    except OcrError as exc:
        return SecondReading(language, error=str(exc))
    return SecondReading(language, tokens)


def _read_image(
    image: Image.Image, *, language: str, timeout: int,
    preprocess: Callable[[Image.Image], Image.Image] | None, psm: int,
    deadline: float | None = None,
) -> Reading:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrError("tesseract binary not found", retryable=False)

    def read(prepared: Image.Image) -> Reading:
        return Reading(*_tesseract(exe, prepared, language=language, timeout=timeout, psm=psm,
                                   deadline=deadline))

    prepared = (preprocess or _preprocess)(image)
    if preprocess is not None:
        return read(prepared)
    angle = tilt_angle(prepared)
    if abs(angle) < MIN_TILT:
        return _read_prepared(read, prepared)
    straight = _read_prepared(read, _straightened(prepared, angle))
    straight.straightened = angle
    if straight.text and (straight.confidence or 0.0) >= DENOISED_ALONE:
        return straight
    # Unsure: the page as it is decides. As with the noise filter, a page that gave no text keeps
    # a straightened reading only if it is confident, so an unreadable page still fails.
    reading = _read_prepared(read, prepared)
    return straight if straight.text and reading.text else reading


def _read_prepared(read: Callable[[Image.Image], Reading], prepared: Image.Image) -> Reading:
    """A grayscale page's reading: without upright lines, enlarged if small, filtered if noisy,
    turned if upside down."""
    prepared = _without_rules(prepared)
    reading = _read_scaled(read, prepared)
    denoised = False
    if noise_level(prepared) >= NOISY:
        cleaned = _denoised(prepared)
        filtered = _read_scaled(read, cleaned)
        if _better(filtered, reading):
            prepared, reading, denoised = cleaned, filtered, True
    reading = _upright(read, prepared, reading)
    reading.denoised = denoised
    return reading


def _better(filtered: Reading, plain: Reading) -> bool:
    """Whether to keep the filtered reading of a noisy page (see NOISY)."""
    confidence = filtered.confidence or 0.0
    if not plain.text:
        return confidence >= DENOISED_ALONE
    found, expected = (sum(len(t.text) for t in r.tokens) for r in (filtered, plain))
    return confidence > (plain.confidence or 0.0) and found >= DENOISED_KEEPS * expected


def _upright(read: Callable[[Image.Image], Reading], prepared: Image.Image, reading: Reading) -> Reading:
    """The page's reading, or that of the page turned if it was upside down or sideways."""
    # As with scaling, only a page that has text is read again: an unreadable page must fail.
    if reading.text and (reading.confidence or 0.0) < TURN_BELOW:
        turned = _read_scaled(read, prepared.transpose(Image.Transpose.ROTATE_180))
        if (turned.confidence or 0.0) >= (reading.confidence or 0.0) + TURN_GAIN:
            turned.turned = 180
            reading = turned
    if _is_sideways(reading.tokens, *prepared.size):
        # Its lines run downwards (see TURN_BELOW), so a quarter turn back makes it upright.
        # Tesseract reads sideways lines less well, so the upright page is read again.
        degrees = (reading.turned + 270) % 360
        upright = _read_scaled(read, prepared.transpose(_TURN[degrees]))
        if (upright.confidence or 0.0) >= TURN_BELOW:
            upright.turned = degrees
            return upright
    return reading


def _is_sideways(tokens: list[Token], width: int, height: int) -> bool:
    words = [t.bbox for t in tokens if len(t.text) >= SIDEWAYS_LETTERS]
    tall = sum((y1 - y0) * height > (x1 - x0) * width for x0, y0, x1, y1 in words)
    return len(words) >= SIDEWAYS_WORDS and tall > len(words) / 2


# PIL turns counterclockwise.
_TURN = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def _read_scaled(read: Callable[[Image.Image], Reading], prepared: Image.Image) -> Reading:
    """The more confident reading of a small image as it is and upscaled (see MIN_LONG_SIDE)."""
    reading = read(prepared)
    factor = upscale_factor(*prepared.size)
    # Only a page that has text is read again: on an unreadable page the upscaled reading is
    # noise read as words, and the page must fail loudly instead (ADR 0004).
    if factor > 1 and reading.text:
        upscaled = read(_upscaled(prepared, factor))
        if (upscaled.confidence or 0.0) > (reading.confidence or 0.0):
            upscaled.scale = factor
            return upscaled
    return reading


def dies_with_parent(cmd: list[str]) -> list[str]:
    """Make `cmd` die with the process that started it, where Linux allows.

    A worker child killed at its hard time limit can't stop its Tesseract, which would run
    on until done. `setpriv --pdeathsig KILL` has the kernel kill it when its parent dies;
    a Python preexec_fn could do the same but isn't safe in a process with threads.
    """
    setpriv = shutil.which("setpriv") if sys.platform == "linux" else None
    return [setpriv, "--pdeathsig", "KILL", *cmd] if setpriv else cmd


def _tesseract(exe: str, prepared: Image.Image, *, language: str, timeout: int, psm: int,
               deadline: float | None = None) -> tuple[str, list[Token], float | None]:
    width, height = prepared.size
    if width <= 0 or height <= 0:
        raise OcrError("image has invalid dimensions", retryable=False)
    effective_timeout = _remaining_timeout(timeout, deadline)
    buf = io.BytesIO()
    prepared.save(buf, format="PNG")
    try:
        proc = subprocess.run(  # noqa: S603 - fixed executable, no shell
            dies_with_parent([exe, "stdin", "stdout", "-l", language, "--psm", str(psm), "tsv"]),
            input=buf.getvalue(),
            capture_output=True,
            timeout=effective_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrError(f"tesseract timed out after {effective_timeout:g}s", retryable=True) from exc
    if proc.returncode != 0:
        raise OcrError(
            f"tesseract failed with exit code {proc.returncode}: "
            f"{proc.stderr.decode(errors='replace')[:200]}",
            retryable=False,
        )
    if b"Failed loading language" in proc.stderr:
        # Tesseract then reads with the languages it has and exits 0: a page read without
        # Swedish data would be recorded as read with it. Fail like an unreadable page instead.
        raise OcrError(
            f"tesseract lacks language data for {language!r}: "
            f"{proc.stderr.decode(errors='replace').strip()[:200]}",
            retryable=False,
        )
    width, height = prepared.size
    rows = csv.DictReader(io.StringIO(proc.stdout.decode("utf-8", errors="replace")),
                          delimiter="\t", quoting=csv.QUOTE_NONE)
    text_parts: list[str] = []
    tokens: list[Token] = []
    confs: list[float] = []
    offset = 0
    current_line = None
    for row in rows:
        if row.get("level") != "5":
            continue
        word = (row.get("text") or "").strip()
        if not word:
            continue
        try:
            left, top, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            conf = float(row["conf"])
        except (KeyError, TypeError, ValueError) as exc:
            raise OcrError("tesseract's output can't be read", retryable=False) from exc
        line_key = (row["block_num"], row["par_num"], row["line_num"])
        if current_line is not None:
            sep = " " if line_key == current_line else "\n"
            text_parts.append(sep)
            offset += 1
        current_line = line_key
        conf = max(0.0, min(conf, 100.0)) / 100.0 if conf >= 0 else None
        if conf is not None:
            confs.append(conf)
        if offset >= MAX_PAGE_CHARS or len(tokens) >= MAX_PAGE_TOKENS:
            break
        tokens.append(
            Token(word, offset, offset + len(word),
                  (left / width, top / height, (left + w) / width, (top + h) / height), conf)
        )
        text_parts.append(word)
        offset += len(word)
    mean_conf = sum(confs) / len(confs) if confs else None
    return "".join(text_parts), tokens, mean_conf


def _render_png(image: Image.Image, max_side: int = 1600) -> bytes:
    preview = image.convert("RGB")
    preview.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    preview.save(buf, format="PNG")  # optimize=True takes six times as long and saves 1%
    return buf.getvalue()


def _to_shown_page(page) -> Callable[[float, float], tuple[float, float]]:
    """A function from a point in the PDF's coordinates to its place on the page as rendered,
    relative to the page (0..1, from the top left).

    PDFium's character boxes ignore the page's /Rotate setting and the corner of its crop box;
    its renderer applies both. The mapping is linear, so three points that PDFium places itself
    give it for the whole page.
    """
    import ctypes

    import pypdfium2.raw as pdfium_c

    size, far = 10_000_000, 1000.0  # device units across the page (whole numbers), and points

    def place(x: float, y: float) -> tuple[float, float]:
        dx, dy = ctypes.c_int(), ctypes.c_int()
        if not pdfium_c.FPDF_PageToDevice(page, 0, 0, size, size, 0, x, y, dx, dy):
            raise OcrError("cannot map page coordinates", retryable=False)
        return dx.value / size, dy.value / size

    (ox, oy), (ax, ay), (bx, by) = place(0, 0), place(far, 0), place(0, far)
    return lambda x, y: (ox + (ax - ox) * x / far + (bx - ox) * y / far,
                         oy + (ay - oy) * x / far + (by - oy) * y / far)


Box = tuple[float, float, float, float]  # x0, y0, x1, y1, relative to the page
NO_EXTENT = 1e-4  # of the page: less than a tenth of a point on A4, thinner than any hyphen


def _around(boxes: list[Box]) -> Box | None:
    if not boxes:
        return None
    x0, y0, x1, y1 = zip(*boxes, strict=True)
    return min(x0), min(y0), max(x1), max(y1)


def _pdf_text_layer(page) -> tuple[str, list[Token]]:
    """Extract text with per-word boxes from a pdfium page.

    Characters are read one at a time so that every character in the produced
    text maps to exactly one pdfium character index (and its glyph box).

    Some scanning software hides its text in a font without shapes. The boxes around the shapes
    then have no height, and such a word gets the boxes that pdfium takes from the font's size.
    """
    shown = _to_shown_page(page)
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        text_parts: list[str] = []
        tokens: list[Token] = []
        word: list[str] = []
        indexes: list[int] = []  # pdfium's, of the word's characters
        wstart = 0
        box: Box | None = None
        offset = 0

        import pypdfium2 as pdfium

        def char_box(index: int, by_font: bool = False) -> Box | None:
            try:
                left, bottom, right, top = textpage.get_charbox(index, loose=by_font)
            except (pdfium.PdfiumError, OSError, ValueError):
                return None
            (xa, ya), (xb, yb) = shown(left, bottom), shown(right, top)
            return min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb)

        def flush() -> None:
            nonlocal word, indexes, box
            if word and box is not None:
                if min(box[2] - box[0], box[3] - box[1]) < NO_EXTENT:
                    box = _around([b for i in indexes if (b := char_box(i, by_font=True))]) or box
                tokens.append(Token("".join(word), wstart, offset, box))
            word, indexes, box = [], [], None

        for index in range(count):
            if offset >= MAX_PAGE_CHARS or len(tokens) >= MAX_PAGE_TOKENS:
                break
            ch = textpage.get_text_range(index, 1)
            if ch in ("", "\r"):
                continue
            # Collapse all Unicode whitespace (e.g. U+2003 em-space) so downstream extraction
            # regexes never encounter unbounded whitespace runs.
            if ch.isspace():
                flush()
                ch = "\n" if ch == "\n" else " "
                if text_parts and text_parts[-1] == " " and ch == "\n":
                    text_parts[-1] = "\n"  # trailing space before newline
                    continue
                if text_parts and text_parts[-1] in (" ", "\n") and ch == " ":
                    continue
                text_parts.append(ch)
                offset += 1
                continue
            if not word:
                wstart = offset
            box = _around([b for b in (box, char_box(index)) if b])
            word.append(ch)
            indexes.append(index)
            text_parts.append(ch)
            offset += 1
        flush()
        return "".join(text_parts), tokens
    finally:
        textpage.close()


# A form's typed answers aren't part of the page's text: they lie on top of it, in fields. PDFium can
# print them into the page, as a viewer shows them (hidden fields stay out). Their text then comes
# after all the labels, so each answer is put behind the label left of its field, or above it. A field
# without a label, such as an address's second line, goes on with the field above it.
LABEL_LEFT = 0.5  # of the page's width: how far left of its field a label may end
LABEL_ABOVE = 2.5  # heights of the answer: how far above it
LINES_APART = 7.0  # heights of the answer: to its next line, also past an empty one
MAX_PLACING_WORK = 5_000_000  # fields times words of a page; above it the answers stay at the end


@dataclass(frozen=True)
class _FormField:
    box: Box
    is_text: bool  # not a tick box or a button, whose "text" is the shape of the tick


def _form_fields(pdf, page) -> list[_FormField]:
    import pypdfium2.raw as pdfium_c

    shown, fields = _to_shown_page(page), []
    for index in range(pdfium_c.FPDFPage_GetAnnotCount(page)):
        annot = pdfium_c.FPDFPage_GetAnnot(page, index)
        if not annot:
            continue
        try:
            rect = pdfium_c.FS_RECTF()
            if (pdfium_c.FPDFAnnot_GetSubtype(annot) != pdfium_c.FPDF_ANNOT_WIDGET
                    or not pdfium_c.FPDFAnnot_GetRect(annot, rect)):
                continue
            kind = pdfium_c.FPDFAnnot_GetFormFieldType(pdf.formenv, annot)
            (xa, ya), (xb, yb) = shown(rect.left, rect.bottom), shown(rect.right, rect.top)
            fields.append(_FormField((min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb)), kind not in (
                pdfium_c.FPDF_FORMFIELD_PUSHBUTTON, pdfium_c.FPDF_FORMFIELD_CHECKBOX,
                pdfium_c.FPDF_FORMFIELD_RADIOBUTTON)))
        finally:
            pdfium_c.FPDFPage_CloseAnnot(annot)
    return fields


def _open_forms(pdf) -> bool:
    """Whether the PDF has form fields that can be printed into its pages."""
    import pypdfium2 as pdfium

    try:
        pdf.init_forms()
    except pdfium.PdfiumError as exc:
        log.warning("cannot open the PDF's form fields, their answers are not read: %s", exc)
    return pdf.formenv is not None


def _read_form(pdf, index: int, page) -> tuple[Any, str, list[Token]]:
    """The page with its form's answers printed into it, and its text with them. The page given is
    closed if another takes its place."""
    import pypdfium2 as pdfium

    text, tokens = _pdf_text_layer(page)
    fields = _form_fields(pdf, page)
    if not fields:
        return page, text, tokens
    try:
        page.flatten()
    except pdfium.PdfiumError as exc:
        log.warning("page %d: the form's answers are not read: %s", index + 1, exc)
        return page, text, tokens
    page.close()  # an open page doesn't show what was printed into it
    page = pdf[index]
    printed, printed_tokens = _pdf_text_layer(page)
    return page, *_answers_beside_labels(text, tokens, printed, printed_tokens, fields)


def _answers_beside_labels(text: str, tokens: list[Token], printed: str, printed_tokens: list[Token],
                           fields: list[_FormField]) -> tuple[str, list[Token]]:
    """`printed` is the page's text with the answers after it. If it isn't, it is returned as it is."""
    text = text.rstrip()
    added = printed_tokens[len(tokens):]
    same = [t.text for t in printed_tokens[:len(tokens)]] == [t.text for t in tokens]
    if (not same or not printed.startswith(text)
            or len(fields) * len(printed_tokens) > MAX_PLACING_WORK):
        return printed, printed_tokens
    answers: dict[int, list[Token]] = {}
    for token in added:
        x, y = (token.bbox[0] + token.bbox[2]) / 2, (token.bbox[1] + token.bbox[3]) / 2
        # Fields rarely overlap; the smallest is then the one the word was typed into.
        inside = [(_area(f.box), i) for i, f in enumerate(fields)
                  if f.box[0] <= x <= f.box[2] and f.box[1] <= y <= f.box[3]]
        answers.setdefault(min(inside)[1] if inside else -1, []).append(token)
    # (place in the text, what separates it, words), from the top of the page to the bottom
    placed: list[tuple[int, str, list[Token]]] = []
    ends: list[tuple[Box, int]] = []  # the fields placed so far
    for index in sorted(answers, key=lambda i: (round(fields[i].box[1], 3), fields[i].box[0]) if i >= 0
                        else (math.inf, 0)):
        words, at, separator = answers[index], len(text), "\n"
        if index >= 0:
            box = fields[index].box
            if not fields[index].is_text:
                continue
            if label := _label_of(words[0], box, tokens):
                at, separator = label.end, " "
            elif above := [end for other, end in ends if _goes_on(other, box, words[0])]:
                at = above[-1]
            ends.append((box, at))
        placed.append((at, separator, words))
    placed.sort(key=lambda p: p[0])

    parts: list[str] = []
    result: list[Token] = []
    length = done = copied = 0

    def write(piece: str) -> None:
        nonlocal length
        parts.append(piece)
        length += len(piece)

    def copy_until(end: int) -> None:
        nonlocal done, copied
        while copied < len(tokens) and tokens[copied].end <= end:
            token = tokens[copied]
            result.append(replace(token, start=token.start - done + length,
                                  end=token.end - done + length))
            copied += 1
        write(text[done:end])
        done = end

    for n, (at, separator, words) in enumerate(placed):
        copy_until(at)
        for before, word in zip([None, *words], words, strict=False):
            write(separator if before is None
                  else "\n" if "\n" in printed[before.end:word.start] else " ")
            result.append(replace(word, start=length, end=length + len(word.text)))
            write(word.text)
        # The next label on the line isn't part of the answer.
        if (n + 1 == len(placed) or placed[n + 1][0] != at) and re.match(r" [^\W\d_a-zåäö]", text[at:]):
            write("\n")
            done += 1
    copy_until(len(text))
    return "".join(parts), result


def _area(box: Box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1])


def _goes_on(above: Box, field: Box, answer: Token) -> bool:
    height = answer.bbox[3] - answer.bbox[1]
    return abs(above[0] - field[0]) <= height and 0 <= field[1] - above[1] <= LINES_APART * height


def _label_of(answer: Token, field: Box, words: list[Token]) -> Token | None:
    """The last word of the label the answer belongs to."""
    top, bottom = answer.bbox[1], answer.bbox[3]
    height = bottom - top
    left = [w for w in words if top - height / 2 <= (w.bbox[1] + w.bbox[3]) / 2 <= bottom + height / 2
            and field[0] - LABEL_LEFT <= w.bbox[2] <= field[0] + height]
    if left:
        return max(left, key=lambda w: w.bbox[2])
    above = [w for w in words if w.bbox[0] < field[2] and w.bbox[2] > field[0]
             and top - LABEL_ABOVE * height <= w.bbox[3] <= top + height / 2]
    if not above:
        return None
    lowest = max(w.bbox[3] for w in above)
    return max((w for w in above if lowest - w.bbox[3] <= height / 2), key=lambda w: w.bbox[2])


# A scanned page can bring a text layer from the scanner's own OCR. Read from a page that lay
# upside down, that layer is noise, and nothing in the file says so. The layer of a page that is
# mostly one image is therefore doubted when Tesseract finds the page turned, and replaced when a
# confident reading of the page shares fewer than LAYER_AGREES of its words with the layer.
SCAN_COVERS = 0.5
LAYER_AGREES = 0.5
_WORD = re.compile(r"[^\W\d_]{3,}")


def _is_scan(page) -> bool:
    """Whether one image covers at least SCAN_COVERS of a pdfium page."""
    import pypdfium2.raw as pdfium_c

    width, height = page.get_size()
    if width <= 0 or height <= 0:
        return False
    if page.get_rotation() in (90, 270):  # the size is of the page as shown, bounds aren't
        width, height = height, width
    for image in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,)):
        left, bottom, right, top = image.get_bounds()
        if (right - left) * (top - bottom) >= SCAN_COVERS * width * height:
            return True
    return False


# A picture can stand on a page that brings only a footer of its own ("17 Parish Council Agenda"),
# enough characters to count as the page's text. A page with less text than this, a good part of it
# covered by pictures, is read from its picture too, and that reading is used if it has more than
# twice as many words. The text of a scan that was read before has about as many, and is kept.
SHORT_LAYER_CHARS = 300
PICTURES_COVER = 0.25


def _may_hide_text(page, text: str) -> bool:
    """Whether pictures on a pdfium page with little text could hold the page's real content."""
    import pypdfium2.raw as pdfium_c

    width, height = page.get_size()
    if width <= 0 or height <= 0 or len(text.strip()) >= SHORT_LAYER_CHARS:
        return False
    if page.get_rotation() in (90, 270):
        width, height = height, width
    covered = 0.0
    for image in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,)):
        left, bottom, right, top = image.get_bounds()
        covered += max(0.0, right - left) * max(0.0, top - bottom)
    return covered >= PICTURES_COVER * width * height


def _says_more(reading: Reading, layer: str) -> bool:
    return len(_words(reading.text)) > 2 * len(_words(layer))


def _looks_turned(image: Image.Image, dpi: int, timeout: int, deadline: float | None = None) -> bool:
    """Tesseract's orientation detection. It errs on some upright pages, so it only decides
    which pages are worth a second look. False when it can't tell (too little text)."""
    exe = shutil.which("tesseract")
    if not exe:
        return False  # the layer is still usable without Tesseract
    effective_timeout = _remaining_timeout(timeout, deadline)
    buf = io.BytesIO()
    image.convert("L").save(buf, format="PNG", dpi=(dpi, dpi))
    try:
        proc = subprocess.run(  # noqa: S603 - fixed executable, no shell
            dies_with_parent([exe, "stdin", "stdout", "--psm", "0"]),
            input=buf.getvalue(), capture_output=True, timeout=effective_timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise OcrError(f"tesseract timed out after {effective_timeout:g}s", retryable=True) from exc
    found = re.search(rb"^Rotate: (\d+)", proc.stdout, re.MULTILINE)
    return found is not None and int(found[1]) != 0


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(text)}


def _contradicts(reading: Reading, layer: str) -> bool:
    """Whether a confident reading shows that a page's text layer is something else."""
    words = _words(reading.text)
    return (bool(words) and (reading.confidence or 0.0) >= TURN_BELOW
            and len(words & _words(layer)) < LAYER_AGREES * len(words))


# PDFium is not thread-safe: concurrent calls from two threads corrupt its heap
# (observed when the OCR worker still used a thread pool, as
# `free(): corrupted unsorted chunks` and as silently hung threads). Every pdfium call
# in this process, including closing documents, happens under this lock. The OCR worker
# now runs one task per process, so the lock only matters for callers that use threads.
# Tesseract runs as a subprocess and is deliberately kept outside the lock.
PDFIUM_LOCK = threading.RLock()


def _page(number: int, image: Image.Image, reading: Reading, method: str, preview: bool) -> Page:
    if reading.straightened:
        image = _straightened(image, reading.straightened)
    if reading.turned:
        image = image.transpose(_TURN[reading.turned])
    return Page(number, reading.text, method, image.width, image.height, reading.tokens,
                reading.confidence, _render_png(image) if preview else None, reading.turned,
                reading.denoised, reading.second, reading.straightened)


def _render_dpi(page, dpi: int, max_pixels: int) -> float:
    """`dpi`, or less for a page so large that its image wouldn't fit into memory."""
    width, height = (side / 72 for side in page.get_size())
    if width <= 0 or height <= 0:
        raise OcrError("PDF page has invalid dimensions", retryable=False)
    return min(dpi, math.sqrt(max_pixels / (width * height)), MAX_PAGE_SIDE / max(width, height))


def extract_pdf(data: bytes, *, dpi: int = 200, language: str = DEFAULT_LANGUAGE,
                timeout: int = 120, render_previews: bool = True,
                second_language: str | None = None, max_pixels: int = MAX_PAGE_PIXELS,
                total_timeout: float | None = None, max_pages: int | None = None,
                check_text_layers: bool = False) -> list[Page]:
    """`check_text_layers`: a scan whose text came with the file is also read from its picture
    (Page.picture). That comes last, so it takes no time from the pages without a text, and a
    failure is recorded, not raised."""
    import pypdfium2 as pdfium

    deadline = time.monotonic() + total_timeout if total_timeout is not None else None
    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise OcrError(f"cannot open PDF: {exc}", retryable=False) from exc
        has_form = _open_forms(pdf)
        page_count = len(pdf)
    if max_pages is not None and page_count > max_pages:
        with PDFIUM_LOCK:
            pdf.close()
        raise OcrError(f"PDF has {page_count} pages; the limit is {max_pages}", retryable=False)
    pages: list[Page] = []
    pictures: dict[int, SecondReading | None] = {}  # by index; None: still to be read
    try:
        for index in range(page_count):
            with PDFIUM_LOCK:
                try:
                    page = pdf[index]
                except pdfium.PdfiumError as exc:
                    raise OcrError(f"cannot read PDF page {index + 1}: {exc}", retryable=False) from exc
                try:
                    if has_form:
                        page, text, tokens = _read_form(pdf, index, page)
                    else:
                        text, tokens = _pdf_text_layer(page)
                    has_layer = len(text.strip()) >= MIN_TEXT_LAYER_CHARS
                    scan = has_layer and _is_scan(page)
                    hides_text = has_layer and _may_hide_text(page, text)
                    page_dpi = _render_dpi(page, dpi, max_pixels)
                    w_pt, h_pt = page.get_size()
                    needs_ocr = not has_layer or scan or hides_text
                    image: Image.Image | None = None
                    if needs_ocr:
                        render_dpi = page_dpi
                    elif render_previews:
                        render_dpi = min(page_dpi, PREVIEW_MAX_SIDE * 72 / max(w_pt, h_pt))
                    else:
                        render_dpi = 0.0
                    if render_dpi > 0:
                        bitmap = page.render(scale=render_dpi / 72)
                        # Copy into a PIL-owned buffer so nothing references pdfium memory
                        # once the lock is released.
                        image = bitmap.to_pil().copy()
                        bitmap.close()
                except pdfium.PdfiumError as exc:
                    raise OcrError(f"cannot read PDF page {index + 1}: {exc}", retryable=False) from exc
                finally:
                    page.close()
            reading = None
            if not has_layer or hides_text:
                assert image is not None
                try:
                    reading = read_image(image, language=language, timeout=timeout,
                                         second_language=second_language, deadline=deadline)
                except OcrError:
                    # A scan keeps its own text, and the check below says that nothing was compared.
                    if not (hides_text and scan and check_text_layers):
                        raise
                if reading and hides_text and not _says_more(reading, text):
                    if scan:
                        pictures[index] = SecondReading(language, reading.tokens)
                    reading = None
            if (reading is None and scan and image is not None
                    and _looks_turned(image, round(page_dpi), timeout, deadline)):
                reading = read_image(image, language=language, timeout=timeout, deadline=deadline)
                if not _contradicts(reading, text):
                    pictures[index] = SecondReading(language, reading.tokens)
                    reading = None
                elif second_language:
                    # Only once the reading replaces the layer: a kept layer needs no second one.
                    reading.second = _second_reading(image, reading, second_language, timeout,
                                                     DEFAULT_PSM, deadline)
            if reading is None:
                reading, method = Reading(text, tokens, None), "text_layer"
                if scan:
                    pictures.setdefault(index, None)
            else:
                method = "ocr"
            if needs_ocr:
                assert image is not None
                pages.append(_page(index + 1, image, reading, method, render_previews))
            else:
                scale = page_dpi / 72
                pages.append(Page(
                    index + 1, reading.text, method,
                    max(1, math.ceil(w_pt * scale)), max(1, math.ceil(h_pt * scale)),
                    reading.tokens, reading.confidence,
                    _render_png(image) if (render_previews and image is not None) else None,
                    reading.turned, reading.denoised, reading.second,
                ))
        if check_text_layers:
            for index, picture in pictures.items():
                pages[index].picture = picture or _read_picture(
                    pdf, index, dpi=dpi, max_pixels=max_pixels, language=language, timeout=timeout,
                    deadline=deadline)
    finally:
        with PDFIUM_LOCK:
            pdf.close()
    return pages


def _read_picture(pdf, index: int, *, dpi: int, max_pixels: int, language: str, timeout: int,
                  deadline: float | None) -> SecondReading:
    """What Tesseract reads on a page of a PDF, whatever text the page brings."""
    import pypdfium2 as pdfium

    try:
        _remaining_timeout(timeout, deadline)  # before the work of rendering the page
        with PDFIUM_LOCK:
            page = pdf[index]
            try:
                bitmap = page.render(scale=_render_dpi(page, dpi, max_pixels) / 72)
                image = bitmap.to_pil().copy()
                bitmap.close()
            finally:
                page.close()
        reading = read_image(image, language=language, timeout=timeout, deadline=deadline)
    except (OcrError, pdfium.PdfiumError) as exc:
        return SecondReading(language, error=str(exc))
    return SecondReading(language, reading.tokens)


def _frame(img: Image.Image, number: int, max_pixels: int) -> Image.Image:
    """One page of an image file. Each has its own size, and any can be damaged."""
    try:
        img.seek(number)
        if img.width * img.height > max_pixels or max(img.width, img.height) > MAX_PAGE_SIDE:
            raise OcrError(f"page {number + 1} of the image is too large", retryable=False)
        # Apply a photo's rotation tag here, so the preview shows the page the boxes belong to.
        return ImageOps.exif_transpose(img).convert("RGB")
    except (OSError, EOFError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise OcrError(f"cannot read page {number + 1} of the image: {exc}", retryable=False) from exc


def extract_image(data: bytes, *, language: str = DEFAULT_LANGUAGE, timeout: int = 120,
                  render_previews: bool = True, second_language: str | None = None,
                  max_pixels: int = MAX_PAGE_PIXELS, total_timeout: float | None = None,
                  max_pages: int | None = None) -> list[Page]:
    deadline = time.monotonic() + total_timeout if total_timeout is not None else None
    try:
        img = Image.open(io.BytesIO(data))
    except (OSError, EOFError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise OcrError(f"cannot open image: {exc}", retryable=False) from exc
    with img:
        frames = int(getattr(img, "n_frames", 1))
        if max_pages is not None and frames > max_pages:
            raise OcrError(f"image has {frames} pages; the limit is {max_pages}", retryable=False)
        pages: list[Page] = []
        for frame in range(frames):
            image = _frame(img, frame, max_pixels)
            reading = read_image(image, language=language, timeout=timeout,
                                 second_language=second_language, deadline=deadline)
            pages.append(_page(frame + 1, image, reading, "ocr", render_previews))
        return pages


def extract(data: bytes, content_type: str, **kwargs) -> list[Page]:
    if content_type == "application/pdf":
        return extract_pdf(data, **kwargs)
    if content_type.startswith("image/"):
        kwargs.pop("dpi", None)
        kwargs.pop("check_text_layers", None)  # an image brings no text
        return extract_image(data, **kwargs)
    raise OcrError(f"unsupported content type {content_type}", retryable=False)
