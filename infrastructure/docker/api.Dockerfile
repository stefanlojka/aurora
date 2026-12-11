# API (modular monolith). Installs only the `api` dependency set.
# One process per container: Prometheus counters are per-process, so scale with
# replicas (each scraped individually) rather than uvicorn --workers.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Security fixes Debian has released since the base image was built (scripts/scan-images.sh).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
RUN pip install -c constraints.txt ".[api]"
COPY scripts ./scripts
USER aurora
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
