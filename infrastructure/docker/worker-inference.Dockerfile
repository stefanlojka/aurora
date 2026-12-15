# Inference worker (target `worker`, also used by the maintenance worker) and the
# one-shot operations image (target `ops`) that runs migrations, seeds demo
# users and trains/registers the bootstrap model reproducibly.
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS worker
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
RUN pip install -c constraints.txt --build-constraint constraints.txt ".[inference]"
USER aurora
CMD ["python", "-m", "workers.runner", "inference"]

FROM worker AS ops
USER root
RUN pip install -c constraints.txt --build-constraint constraints.txt ".[ops]"
COPY scripts ./scripts
RUN chmod +x scripts/*.sh
USER aurora
CMD ["/app/scripts/bootstrap.sh"]
