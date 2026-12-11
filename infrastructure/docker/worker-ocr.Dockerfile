# OCR worker: Tesseract + pdfium. No ML training/inference dependencies.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Upgrade first: security fixes Debian has released since the base image was built.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-swe \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
RUN pip install -c constraints.txt ".[ocr]"
USER aurora
CMD ["/app/workers/start-prefork.sh", "ocr"]
