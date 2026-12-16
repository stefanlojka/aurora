FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ENV PIP_NO_CACHE_DIR=1
# Security fixes Debian has released since the base image was built (scripts/scan-images.sh).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
# The same version as the client (the `tracking` extra), and audited (scripts/lock_dependencies.sh).
WORKDIR /setup
COPY pyproject.toml constraints.txt constraints-experiments.txt ./
COPY scripts/install.py ./scripts/
RUN python scripts/install.py --packages-only tracking
WORKDIR /
RUN useradd --system --uid 10001 mlflow && mkdir -p /mlflow && chown mlflow /mlflow
USER mlflow
EXPOSE 5000
