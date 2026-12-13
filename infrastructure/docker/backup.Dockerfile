# Encrypted backups (docs/operations/backups.md): pg_dump, age and the object storage client,
# and nothing else that AURORA needs.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# upgrade: security fixes Debian has released since the base image was built (scripts/scan-images.sh).
# The client's major version must not be older than the server's (docker-compose.yml).
RUN apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends age postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
RUN pip install -c constraints.txt ".[backup]"
USER aurora
CMD ["python", "-m", "workers.backup.service"]
