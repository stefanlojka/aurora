# OCR worker: Tesseract + pdfium, and NumPy for a page's tilt. No ML training/inference dependencies.
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
# One thread per Tesseract: the worker's processes read pages side by side, and Tesseracts that
# each use every core slow each other down (ADR 0004, "Threads").
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_THREAD_LIMIT=1
# Upgrade first: security fixes Debian has released since the base image was built.
# Tesseract and its language data are pinned: the OCR measurements were made with exactly
# these, and CI checks the installed ones (scripts/check_ocr_engine.py). When Debian replaces
# a version, this build fails; measure the OCR again before taking the new one.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr=5.5.0-1+b1 libtesseract5=5.5.0-1+b1 \
        tesseract-ocr-eng=1:4.1.0-2 tesseract-ocr-swe=1:4.1.0-2 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
COPY scripts/install.py ./scripts/
RUN python scripts/install.py ocr
USER aurora
CMD ["python", "-m", "workers.runner", "ocr"]
