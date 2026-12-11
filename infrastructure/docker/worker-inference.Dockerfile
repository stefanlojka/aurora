# Inference worker (target `worker`, also used by the scheduler) and the
# one-shot operations image (target `ops`) that runs migrations, seeds demo
# users and trains/registers the bootstrap model reproducibly.
FROM python:3.12-slim AS worker
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
# Security fixes Debian has released since the base image was built (scripts/scan-images.sh).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
RUN pip install -c constraints.txt ".[inference]"
USER aurora
CMD ["/app/workers/start-prefork.sh", "inference"]

FROM worker AS ops
USER root
RUN pip install -c constraints.txt ".[ops]"
COPY scripts ./scripts
RUN chmod +x scripts/*.sh
USER aurora
CMD ["/app/scripts/bootstrap.sh"]
