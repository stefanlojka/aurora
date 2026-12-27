"""OCR accuracy evaluation: character and word error rates against known text.

Ground truth comes from the synthetic document generator (`ml/datasets/synthetic.py`), which
knows the exact text of every page. Each page is rendered to an image, degraded in
controlled ways to imitate scan quality, and read back with the production OCR function
(`ml.preprocessing.ocr.ocr_image`), so the numbers describe what the OCR worker does.

What the numbers mean, and do not mean, is stated in the generated report. In short: the
text is machine-rendered in one typeface, the degradations are simulated, and the layouts
are plain text lines. The results are an optimistic reference for comparing engines and
settings and for catching regressions, not an estimate of accuracy on real scans.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from ml.datasets.synthetic import NEVER_PRINTED
from ml.evaluation import metrics as M
from ml.evaluation.metrics import bootstrap_ci
from ml.extraction.extractor import RuleBasedExtractor
from ml.preprocessing.ocr import ocr_image

PAGE_SIZE = (1700, 2200)  # Letter at 200 dpi, the resolution the OCR worker renders PDFs at
FONT_SIZE = 30  # pixels; about 10.8 pt at 200 dpi
LINE_SPACING = 46
MARGIN = 110

OcrFunction = Callable[[Image.Image], tuple[str, list, float | None]]


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------


def font_path() -> Path:
    """Bitstream Vera Sans, shipped inside the reportlab package.

    PIL's built-in font has no glyphs for the Swedish letters the generator uses (they
    render as empty boxes), which would put unreadable characters into the ground truth.
    """
    spec = importlib.util.find_spec("reportlab")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("reportlab is required: it ships the font used to render pages")
    path = Path(next(iter(spec.submodule_search_locations))) / "fonts" / "Vera.ttf"
    if not path.is_file():
        raise RuntimeError(f"font not found: {path}")
    return path


def load_font(path: Path | None = None) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path or font_path()), FONT_SIZE)


def font_fingerprint(font: ImageFont.FreeTypeFont, path: Path) -> dict:
    return {"name": " ".join(font.getname()), "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def has_glyph(font: ImageFont.FreeTypeFont, char: str) -> bool:
    """True when the font draws something other than its missing-glyph box for `char`."""
    return bytes(font.getmask(char)) != bytes(font.getmask(""))


@dataclass(frozen=True)
class Degradation:
    """Scan-quality simulation, applied in this order: skew, blur, downscale, noise, JPEG.

    All fields default to "no degradation".
    """

    name: str = "clean"
    rotate: float = 0.0  # skew in degrees; the sign is random per page
    blur: float = 0.0  # Gaussian blur radius in pixels at 200 dpi
    scale: float = 1.0  # resolution factor (0.5 = 100 dpi); the image is not scaled back up
    noise_sigma: float = 0.0  # Gaussian sensor noise, in gray levels
    speckles: int = 0  # random dark pixels
    jpeg_quality: int | None = None
    ink: int = 20  # gray level of the text (0 = black)
    paper: int = 255  # gray level of the background
    columns: int = 1  # page layout: 1 = one text column, 2 = two columns read left to right

    def parameters(self) -> dict:
        defaults = Degradation()
        return {k: v for k, v in vars(self).items()
                if k != "name" and v != getattr(defaults, k)}


PRESETS: tuple[Degradation, ...] = (
    Degradation("clean"),
    Degradation("good", rotate=0.5, speckles=1500, jpeg_quality=85),
    Degradation("fair", rotate=1.5, blur=0.8, scale=0.75, noise_sigma=10, speckles=4000,
                jpeg_quality=70),
    Degradation("poor", rotate=2.5, blur=1.1, scale=0.6, noise_sigma=18, speckles=9000,
                jpeg_quality=45),
    # "poor" plus dim ink on gray paper. Defined as part of "poor" before the first run, which
    # returned no text at all; split off afterwards so that "poor" stays a readable-but-bad
    # scan and the failure mode stays visible. See the report.
    Degradation("severe", rotate=2.5, blur=1.1, scale=0.6, noise_sigma=18, speckles=9000,
                jpeg_quality=45, ink=70, paper=210),
)

# One factor at a time, everything else clean. The first value of each row is "no effect".
SWEEPS: dict[str, tuple[str, tuple]] = {
    "skew (degrees)": ("rotate", (0.0, 1.0, 2.0, 3.0, 5.0)),
    "blur radius (px)": ("blur", (0.0, 0.8, 1.2, 1.6, 2.0)),
    "resolution (x 200 dpi)": ("scale", (1.0, 0.75, 0.5, 0.4, 0.3)),
    "sensor noise (sigma)": ("noise_sigma", (0.0, 10.0, 20.0, 40.0, 60.0)),
    "JPEG quality": ("jpeg_quality", (None, 70, 40, 20, 10)),
    "text gray level (0 = black)": ("ink", (20, 80, 140, 180, 210)),
}


def _rng(*parts: object) -> np.random.Generator:
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "big"))


def wrap_lines(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    for raw in text.split("\n"):
        words, current = raw.split(" "), ""
        for word in words:
            trial = f"{current} {word}" if current else word
            if current and font.getlength(trial) > width:
                lines.append(current)
                current = word
            else:
                current = trial
        lines.append(current)
    return lines


COLUMN_GUTTER = 120


def render_clean(text: str, font: ImageFont.FreeTypeFont, *, ink: int = 20, paper: int = 255,
                 columns: int = 1) -> Image.Image:
    """Draw `text` in `columns` balanced columns. The reading order is column by column, so
    the reference text is the original text whatever the number of columns."""
    usable = PAGE_SIZE[0] - 2 * MARGIN - COLUMN_GUTTER * (columns - 1)
    column_width = usable // columns
    lines = wrap_lines(text, font, column_width)
    per_column = -(-len(lines) // columns)
    height = max(PAGE_SIZE[1], 2 * MARGIN + LINE_SPACING * per_column) if columns == 1 else \
        2 * MARGIN + LINE_SPACING * per_column + 2 * LINE_SPACING
    height = max(height, 1400)
    img = Image.new("L", (PAGE_SIZE[0], height), paper)
    draw = ImageDraw.Draw(img)
    for index, line in enumerate(lines):
        col, row = divmod(index, per_column)
        x = MARGIN + col * (column_width + COLUMN_GUTTER)
        draw.text((x, MARGIN + row * LINE_SPACING), line, fill=ink, font=font)
    return img


def degrade(img: Image.Image, deg: Degradation, rng: np.random.Generator) -> Image.Image:
    if deg.rotate:
        angle = deg.rotate * (1 if rng.random() < 0.5 else -1)
        img = img.rotate(angle, fillcolor=deg.paper, resample=Image.Resampling.BICUBIC)
    if deg.blur:
        img = img.filter(ImageFilter.GaussianBlur(deg.blur))
    if deg.scale != 1.0:
        size = (max(1, round(img.width * deg.scale)), max(1, round(img.height * deg.scale)))
        img = img.resize(size, Image.Resampling.LANCZOS)
    if deg.noise_sigma or deg.speckles:
        arr = np.asarray(img, dtype=np.float32)
        if deg.noise_sigma:
            arr = arr + rng.normal(0.0, deg.noise_sigma, arr.shape)
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        if deg.speckles:
            ys = rng.integers(0, arr.shape[0], deg.speckles)
            xs = rng.integers(0, arr.shape[1], deg.speckles)
            arr[ys, xs] = rng.choice(np.array([0, 90, 160], dtype=np.uint8), deg.speckles)
        img = Image.fromarray(arr, mode="L")
    if deg.jpeg_quality is not None:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=deg.jpeg_quality)
        img = Image.open(io.BytesIO(buf.getvalue())).convert("L")
    return img


def render_page(text: str, deg: Degradation, font: ImageFont.FreeTypeFont, *, seed: int,
                key: str) -> Image.Image:
    clean = render_clean(text, font, ink=deg.ink, paper=deg.paper, columns=deg.columns)
    return degrade(clean, deg, _rng(seed, key, deg.name, deg.parameters()))


# ---------------------------------------------------------------------------
# error rates
# ---------------------------------------------------------------------------


def edit_distance(a: Sequence, b: Sequence) -> int:
    """Levenshtein distance (substitution, insertion and deletion each cost 1).

    One numpy pass per row of the dynamic-programming table: the insertion dependency
    inside a row is resolved with a running minimum.
    """
    if len(a) < len(b):
        a, b = b, a
    if len(b) == 0:
        return len(a)
    vocab = {s: i for i, s in enumerate(set(a) | set(b))}
    ai = np.fromiter((vocab[s] for s in a), dtype=np.int32, count=len(a))
    bi = np.fromiter((vocab[s] for s in b), dtype=np.int32, count=len(b))
    idx = np.arange(len(bi) + 1, dtype=np.int32)
    prev = idx.copy()
    for i, sym in enumerate(ai, start=1):
        cand = np.empty_like(prev)
        cand[0] = i
        cand[1:] = np.minimum(prev[:-1] + (bi != sym), prev[1:] + 1)
        prev = np.minimum.accumulate(cand - idx) + idx
    return int(prev[-1])


def normalize(text: str) -> str:
    """Whitespace is not scored: OCR line breaks and spacing runs are layout, not text."""
    return " ".join(text.split())


@dataclass
class PageResult:
    doc_id: str
    page: int
    reference: str
    hypothesis: str
    confidence: float | None
    char_errors: int
    ref_chars: int
    word_errors: int
    ref_words: int

    @property
    def cer(self) -> float:
        return self.char_errors / self.ref_chars if self.ref_chars else 0.0

    @property
    def wer(self) -> float:
        return self.word_errors / self.ref_words if self.ref_words else 0.0


def score_page(doc_id: str, page: int, reference: str, hypothesis: str,
               confidence: float | None) -> PageResult:
    ref, hyp = normalize(reference), normalize(hypothesis)
    ref_words, hyp_words = ref.split(), hyp.split()
    return PageResult(doc_id, page, ref, hyp, confidence,
                      edit_distance(ref, hyp), len(ref),
                      edit_distance(ref_words, hyp_words), len(ref_words))


NON_ASCII = "contains a non-ASCII letter"


def word_class(word: str) -> str:
    """Mutually exclusive classes, in priority order."""
    if any(c.isdigit() for c in word):
        return "contains a digit"
    if any(ord(c) > 127 and c.isalpha() for c in word):
        return NON_ASCII
    if word[:1].isupper():
        return "capitalized"
    return "other"


def word_recall_by_class(results: Sequence[PageResult]) -> dict[str, dict]:
    """Share of reference words, per class, found unchanged in the OCR output of the same page.

    A bag-of-words match (each OCR word can be used once), so it is insensitive to line
    order and to errors elsewhere on the page. Punctuation attached to a word counts.
    """
    total: Counter[str] = Counter()
    hit: Counter[str] = Counter()
    for r in results:
        available = Counter(r.hypothesis.split())
        for word in r.reference.split():
            cls = word_class(word)
            total[cls] += 1
            if available[word] > 0:
                available[word] -= 1
                hit[cls] += 1
    return {cls: {"words": total[cls], "recall": round(hit[cls] / total[cls], 4)}
            for cls in sorted(total)}


def summarize(results: Sequence[PageResult]) -> dict:
    """Micro-averaged rates (total errors over total reference length), with intervals."""
    by_doc: dict[str, list[PageResult]] = {}
    for r in results:
        by_doc.setdefault(r.doc_id, []).append(r)
    docs = list(by_doc.values())
    ce = np.array([sum(p.char_errors for p in d) for d in docs], dtype=float)
    cl = np.array([sum(p.ref_chars for p in d) for d in docs], dtype=float)
    we = np.array([sum(p.word_errors for p in d) for d in docs], dtype=float)
    wl = np.array([sum(p.ref_words for p in d) for d in docs], dtype=float)
    page_cer = np.array([r.cer for r in results])
    confs = [r.confidence for r in results if r.confidence is not None]
    cer_lo, cer_hi = bootstrap_ci(ce, cl)
    wer_lo, wer_hi = bootstrap_ci(we, wl)
    return {
        "documents": len(docs),
        "pages": len(results),
        "reference_chars": int(cl.sum()),
        "reference_words": int(wl.sum()),
        "cer": round(float(ce.sum() / cl.sum()), 4),
        "cer_ci95": [round(cer_lo, 4), round(cer_hi, 4)],
        "wer": round(float(we.sum() / wl.sum()), 4),
        "wer_ci95": [round(wer_lo, 4), round(wer_hi, 4)],
        "page_cer_median": round(float(np.median(page_cer)), 4),
        "page_cer_p90": round(float(np.percentile(page_cer, 90)), 4),
        "pages_without_errors": int((page_cer == 0).sum()),
        "mean_confidence": round(float(np.mean(confs)), 4) if confs else None,
    }


# ---------------------------------------------------------------------------
# OCR configurations to compare
# ---------------------------------------------------------------------------


def autocontrast_1pct(image: Image.Image) -> Image.Image:
    """The image preparation used before this evaluation existed: grayscale, then a 1%
    percentile contrast stretch. Kept only as a baseline."""
    return ImageOps.autocontrast(ImageOps.exif_transpose(image).convert("L"), cutoff=1)


def median_filtered(image: Image.Image) -> Image.Image:
    """Grayscale plus a 3x3 median filter on every page (production filters only noisy ones)."""
    return ImageOps.exif_transpose(image).convert("L").filter(ImageFilter.MedianFilter(3))


# name -> keyword arguments for ocr_image. An empty dict is the production configuration.
CONFIGURATIONS: dict[str, dict] = {
    "before: 1% autocontrast, psm 4": {"preprocess": autocontrast_1pct, "psm": 4},
    "grayscale, psm 4": {"psm": 4},
    "grayscale, psm 6": {"psm": 6},
    "grayscale, psm 3, English only (before 2026-12-11)": {"language": "eng"},
    "grayscale, psm 3, English + Swedish (production)": {},
    "grayscale + median filter on every page, psm 3": {"preprocess": median_filtered},
}

COMPARISON_CONDITIONS: tuple[Degradation, ...] = (
    Degradation("clean"),
    Degradation("two columns", columns=2),
    Degradation("skew 2 degrees", rotate=2.0),
    Degradation("skew 2 degrees, two columns", rotate=2.0, columns=2),
    Degradation("low resolution (0.5 x 200 dpi)", scale=0.5),
    Degradation("blur radius 1.6 px", blur=1.6),
    *PRESETS[1:],
)


def run_comparison(docs: Sequence, font: ImageFont.FreeTypeFont, *, seed: int, workers: int = 1
                   ) -> dict[str, dict[str, dict]]:
    """CER, WER and the recall of words with a non-ASCII letter (å, ä, ö, é, ü), for every
    configuration under every comparison condition."""
    out: dict[str, dict[str, dict]] = {}
    for name, kwargs in CONFIGURATIONS.items():

        def ocr(image, kwargs=kwargs):
            return ocr_image(image, **kwargs)

        out[name] = {}
        for deg in COMPARISON_CONDITIONS:
            results = run_condition(docs, deg, font, seed=seed, ocr=ocr, workers=workers).results
            s = summarize(results)
            non_ascii = word_recall_by_class(results).get(NON_ASCII, {})
            out[name][deg.name] = {"cer": s["cer"], "wer": s["wer"],
                                   "non_ascii_word_recall": non_ascii.get("recall")}
    return out


# ---------------------------------------------------------------------------
# running the OCR over a corpus
# ---------------------------------------------------------------------------


@dataclass
class Condition:
    """The OCR output for every page of every document under one degradation."""

    degradation: Degradation
    results: list[PageResult] = field(default_factory=list)
    texts: dict[str, list[str]] = field(default_factory=dict)  # doc_id -> OCR text per page
    confidences: dict[str, list[float | None]] = field(default_factory=dict)


def run_condition(docs: Sequence, deg: Degradation, font: ImageFont.FreeTypeFont, *, seed: int,
                  ocr: OcrFunction = ocr_image, workers: int = 1) -> Condition:
    jobs = [(d, i, page) for d in docs for i, page in enumerate(d.pages, start=1)]

    def work(job):
        doc, number, text = job
        image = render_page(text, deg, font, seed=seed, key=f"{doc.doc_id}:{number}")
        hyp, _tokens, confidence = ocr(image)
        return score_page(doc.doc_id, number, text, hyp, confidence), hyp

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outputs = list(pool.map(work, jobs))
    else:
        outputs = [work(j) for j in jobs]

    cond = Condition(deg)
    for (doc, _n, _t), (result, hyp) in zip(jobs, outputs, strict=True):
        cond.results.append(result)
        cond.texts.setdefault(doc.doc_id, []).append(hyp)
        cond.confidences.setdefault(doc.doc_id, []).append(result.confidence)
    return cond


def run_sweeps(docs: Sequence, font: ImageFont.FreeTypeFont, *, seed: int,
               ocr: OcrFunction = ocr_image, workers: int = 1) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for label, (parameter, values) in SWEEPS.items():
        rows = []
        for value in values:
            deg = replace(Degradation(), name=f"{parameter}={value}", **{parameter: value})
            cond = run_condition(docs, deg, font, seed=seed, ocr=ocr, workers=workers)
            s = summarize(cond.results)
            rows.append({"value": value, "cer": s["cer"], "wer": s["wer"],
                         "mean_confidence": s["mean_confidence"]})
        out[label] = rows
    return out


# ---------------------------------------------------------------------------
# does OCR confidence track OCR errors? and what do errors cost downstream?
# ---------------------------------------------------------------------------

CONFIDENCE_BINS = ((0.0, 0.80), (0.80, 0.90), (0.90, 0.95), (0.95, 1.01))
CONFIDENT = 0.90  # page confidence from which a page is treated as reliably read


def confidence_analysis(results: Sequence[PageResult]) -> dict:
    """Page-level relation between Tesseract's mean word confidence and the page's CER.

    The pipeline lowers field confidence from this number (see `_ocr_factor` in the
    extractor), so it matters whether it tracks real errors.
    """
    from scipy.stats import spearmanr

    scored = [(r.confidence, r.cer) for r in results if r.confidence is not None]
    conf = np.array([c for c, _ in scored])
    cer = np.array([e for _, e in scored])
    varies = len(scored) > 2 and cer.std() > 0 and conf.std() > 0
    rho = float(spearmanr(conf, cer).statistic) if varies else None
    bins = []
    for lo, hi in CONFIDENCE_BINS:
        mask = (conf >= lo) & (conf < hi)
        if mask.any():
            bins.append({"range": f"{lo:.2f}-{min(hi, 1.0):.2f}", "pages": int(mask.sum()),
                         "mean_cer": round(float(cer[mask].mean()), 4),
                         "max_cer": round(float(cer[mask].max()), 4)})
    confident = cer[conf >= CONFIDENT]
    return {"pages": len(scored), "spearman_confidence_vs_cer": None if rho is None else round(rho, 4),
            "bins": bins,
            "confident_threshold": CONFIDENT,
            "confident_pages": len(confident),
            "confident_pages_with_cer_over_10pct": int((confident > 0.10).sum())}


def extraction_records(docs: Sequence, texts: dict[str, list[str]] | None,
                       confidences: dict[str, list[float | None]] | None,
                       extractor: RuleBasedExtractor) -> list:
    """Field records for `M.extraction_metrics`, from the true text or from OCR text.

    The document type is the true one, so only the effect of OCR errors on the field rules
    is measured (classification is evaluated separately).
    """
    records = []
    for d in docs:
        pages = d.pages if texts is None else texts[d.doc_id]
        confs = None if confidences is None else confidences[d.doc_id]
        found = {e.name: e for e in extractor.extract(d.label, pages, confs)}
        for name in extractor.field_names(d.label):
            e = found.get(name)
            if name in NEVER_PRINTED and not (e and e.value):
                continue
            records.append((name, d.fields.get(name), e.value if e else None,
                            e.confidence if e else None))
    return records


def extraction_impact(docs: Sequence, conditions: Sequence[Condition]) -> dict:
    extractor = RuleBasedExtractor()
    baseline = M.extraction_metrics(extraction_records(docs, None, None, extractor))
    out = {"true_text": baseline, "conditions": {}}
    for cond in conditions:
        recs = extraction_records(docs, cond.texts, cond.confidences, extractor)
        out["conditions"][cond.degradation.name] = M.extraction_metrics(recs)
    return out


def sample_documents(n: int, seed: int) -> list:
    """Documents with clean ground truth: the generator's simulated OCR noise is switched
    off, because it would corrupt the reference text."""
    from ml.datasets.synthetic import generate_corpus

    return generate_corpus(n, seed, allow_holdout=True, noise_share=0.0)
