"""Text and layout extraction from PDFs and images.

Strategy (ADR 0004):
1. Born-digital PDF pages: use the embedded text layer (exact, fast) via pdfium.
2. Scanned pages / images or PDF pages without usable text: render and run
   Tesseract, keeping per-word boxes and confidences.

For both paths we produce page text plus a token list with character offsets and
normalized bounding boxes, so extracted fields can be traced back to a region
of the page image.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

MIN_TEXT_LAYER_CHARS = 40
# Tesseract page-segmentation mode 3: automatic layout analysis, which reads columns in order
# and tolerates skew. Modes 4 and 6 assume one column: on two-column pages they read straight
# across (CER about 0.65), and mode 4 also fails on pages skewed by 2 degrees or more.
DEFAULT_PSM = 3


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

    def to_artifact(self) -> dict:
        return {
            "page_number": self.page_number,
            "method": self.method,
            "width": self.width,
            "height": self.height,
            "confidence": self.confidence,
            "text": self.text,
            "tokens": [
                {"t": t.text, "s": t.start, "e": t.end, "b": [round(c, 4) for c in t.bbox],
                 "c": t.confidence}
                for t in self.tokens
            ],
        }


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
    noisy pages with under 1% ink, against 0.00x without it; see docs/adr/0004-ocr-engine.md).
    Tesseract binarizes internally.
    """
    return ImageOps.exif_transpose(image).convert("L")


def _upscaled(image: Image.Image, factor: int) -> Image.Image:
    return image.resize((image.width * factor, image.height * factor), Image.Resampling.LANCZOS)


def ocr_image(
    image: Image.Image, *, language: str = DEFAULT_LANGUAGE, timeout: int = 120,
    preprocess: Callable[[Image.Image], Image.Image] | None = None, psm: int = DEFAULT_PSM,
) -> tuple[str, list[Token], float | None]:
    """Run Tesseract (TSV output) and rebuild text with word offsets and boxes.

    `preprocess` and `psm` (Tesseract's page-segmentation mode) exist so the evaluation
    harness can compare variants. Production callers leave them at the defaults, and only
    then is a small image also read upscaled (see MIN_LONG_SIDE). Token boxes are relative
    to the page, so they don't depend on the scale read.
    """
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrError("tesseract binary not found", retryable=False)
    prepared = (preprocess or _preprocess)(image)
    reading = _tesseract(exe, prepared, language=language, timeout=timeout, psm=psm)
    factor = upscale_factor(*prepared.size) if preprocess is None else 1
    # Only a page that has text is read again: on an unreadable page the upscaled reading is
    # noise read as words, and the page must fail loudly instead (ADR 0004).
    if factor > 1 and reading[0]:
        upscaled = _tesseract(exe, _upscaled(prepared, factor), language=language,
                              timeout=timeout, psm=psm)
        if (upscaled[2] or 0.0) > (reading[2] or 0.0):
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


def _tesseract(exe: str, prepared: Image.Image, *, language: str, timeout: int, psm: int
               ) -> tuple[str, list[Token], float | None]:
    buf = io.BytesIO()
    prepared.save(buf, format="PNG")
    try:
        proc = subprocess.run(  # noqa: S603 - fixed executable, no shell
            dies_with_parent([exe, "stdin", "stdout", "-l", language, "--psm", str(psm), "tsv"]),
            input=buf.getvalue(),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrError(f"tesseract timed out after {timeout}s", retryable=True) from exc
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
        line_key = (row["block_num"], row["par_num"], row["line_num"])
        if current_line is not None:
            sep = " " if line_key == current_line else "\n"
            text_parts.append(sep)
            offset += 1
        current_line = line_key
        left, top = int(row["left"]), int(row["top"])
        w, h = int(row["width"]), int(row["height"])
        conf = float(row["conf"])
        conf = max(0.0, min(conf, 100.0)) / 100.0 if conf >= 0 else None
        if conf is not None:
            confs.append(conf)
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
    preview.save(buf, format="PNG", optimize=True)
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


def _pdf_text_layer(page) -> tuple[str, list[Token]]:
    """Extract text with per-word boxes from a pdfium page.

    Characters are read one at a time so that every character in the produced
    text maps to exactly one pdfium character index (and its glyph box).
    """
    shown = _to_shown_page(page)
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        text_parts: list[str] = []
        tokens: list[Token] = []
        word: list[str] = []
        wstart = 0
        box: tuple[float, float, float, float] | None = None
        offset = 0

        def flush() -> None:
            nonlocal word, box
            if word and box is not None:
                tokens.append(Token("".join(word), wstart, offset, box))
            word, box = [], None

        for index in range(count):
            ch = textpage.get_text_range(index, 1)
            if ch in ("", "\r"):
                continue
            if ch in (" ", "\t", "\n", "\u00a0"):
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
            try:
                left, bottom, right, top = textpage.get_charbox(index)
                (xa, ya), (xb, yb) = shown(left, bottom), shown(right, top)
                cb = (min(xa, xb), min(ya, yb), max(xa, xb), max(ya, yb))
            except Exception:
                cb = None
            if not word:
                wstart = offset
                box = cb
            elif cb is not None and box is not None:
                box = (min(box[0], cb[0]), min(box[1], cb[1]), max(box[2], cb[2]), max(box[3], cb[3]))
            word.append(ch)
            text_parts.append(ch)
            offset += 1
        flush()
        return "".join(text_parts), tokens
    finally:
        textpage.close()


# PDFium is not thread-safe: concurrent calls from two threads corrupt its heap
# (observed when the OCR worker still used a thread pool, as
# `free(): corrupted unsorted chunks` and as silently hung threads). Every pdfium call
# in this process, including closing documents, happens under this lock. The OCR worker
# now runs one task per process, so the lock only matters for callers that use threads.
# Tesseract runs as a subprocess and is deliberately kept outside the lock.
PDFIUM_LOCK = threading.RLock()


def extract_pdf(data: bytes, *, dpi: int = 200, language: str = DEFAULT_LANGUAGE,
                timeout: int = 120, render_previews: bool = True) -> list[Page]:
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise OcrError(f"cannot open PDF: {exc}", retryable=False) from exc
        page_count = len(pdf)
    pages: list[Page] = []
    try:
        for index in range(page_count):
            with PDFIUM_LOCK:
                page = pdf[index]
                try:
                    text, tokens = _pdf_text_layer(page)
                    bitmap = page.render(scale=dpi / 72)
                    # Copy into a PIL-owned buffer so nothing references pdfium memory
                    # once the lock is released.
                    image = bitmap.to_pil().copy()
                    bitmap.close()
                finally:
                    page.close()
            if len(text.strip()) >= MIN_TEXT_LAYER_CHARS:
                method, conf = "text_layer", None
            else:
                text, tokens, conf = ocr_image(image, language=language, timeout=timeout)
                method = "ocr"
            pages.append(
                Page(index + 1, text, method, image.width, image.height, tokens, conf,
                     _render_png(image) if render_previews else None)
            )
    finally:
        with PDFIUM_LOCK:
            pdf.close()
    return pages


def extract_image(data: bytes, *, language: str = DEFAULT_LANGUAGE, timeout: int = 120,
                  render_previews: bool = True) -> list[Page]:
    try:
        img = Image.open(io.BytesIO(data))
    except Exception as exc:
        raise OcrError(f"cannot open image: {exc}", retryable=False) from exc
    pages: list[Page] = []
    for frame in range(getattr(img, "n_frames", 1)):
        img.seek(frame)
        image = img.convert("RGB")
        text, tokens, conf = ocr_image(image, language=language, timeout=timeout)
        pages.append(
            Page(frame + 1, text, "ocr", image.width, image.height, tokens, conf,
                 _render_png(image) if render_previews else None)
        )
    return pages


def extract(data: bytes, content_type: str, **kwargs) -> list[Page]:
    if content_type == "application/pdf":
        return extract_pdf(data, **kwargs)
    if content_type.startswith("image/"):
        kwargs.pop("dpi", None)
        return extract_image(data, **kwargs)
    raise OcrError(f"unsupported content type {content_type}", retryable=False)
