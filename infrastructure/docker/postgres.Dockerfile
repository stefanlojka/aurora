# PostgreSQL without gosu, started as the postgres user (uid 70) instead of root.
# gosu only steps down from root when the entrypoint starts as root; it is an old Go build
# that the upstream image keeps (31 fixable findings by Trivy on 2026-12-17, ADR 0013).
# The data folder and the TLS key already belong to uid 70, so existing data stays as it is.
FROM postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325
# upgrade: security fixes Alpine has released since the base image was built (scripts/scan-images.sh).
RUN apk upgrade --no-cache && rm /usr/local/bin/gosu
USER postgres
