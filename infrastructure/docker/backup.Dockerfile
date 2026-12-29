# Encrypted backups (docs/operations.md): pg_dump, age and the object storage client,
# and nothing else that AURORA needs.
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# upgrade: security fixes Debian has released since the base image was built (scripts/scan-images.sh).
# The client's major version must not be older than the server's (postgres.Dockerfile). Debian has
# only 17, so it comes from PostgreSQL's own package source, signed with the key pinned here.
ADD --checksum=sha256:0144068502a1eddd2a0280ede10ef607d1ec592ce819940991203941564e8e76 --chmod=644 \
    https://www.postgresql.org/media/keys/ACCC4CF8.asc /usr/share/keyrings/postgresql.asc
RUN echo "deb [signed-by=/usr/share/keyrings/postgresql.asc] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
        > /etc/apt/sources.list.d/postgresql.list \
    && apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends age postgresql-client-19 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 aurora && useradd --system --uid 10001 --gid aurora --home /app aurora
WORKDIR /app
COPY pyproject.toml constraints.txt ./
COPY backend ./backend
COPY ml ./ml
COPY workers ./workers
COPY scripts/install.py ./scripts/
RUN python scripts/install.py backup
USER aurora
CMD ["python", "-m", "workers.backup.service"]
