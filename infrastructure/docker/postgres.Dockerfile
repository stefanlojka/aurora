# PostgreSQL without gosu, started as the postgres user (uid 70) instead of root.
# gosu only steps down from root when the entrypoint starts as root; it is an old Go build
# that the upstream image keeps (31 fixable findings by Trivy on 2026-12-17, ADR 0013).
# The data folder and the TLS key already belong to uid 70, so existing data stays as it is.
# A new major version can't read the old one's files: scripts/upgrade-database.sh (ADR 0022), and
# the client in backup.Dockerfile must follow.
FROM postgres:19-alpine@sha256:6b82e2d3451fb17269ec8993e3aaad8e02f8d729c8c207a0a3cb83a3e938b6b8
# upgrade: security fixes Alpine has released since the base image was built (scripts/scan-images.sh).
RUN apk upgrade --no-cache && rm /usr/local/bin/gosu
USER postgres
