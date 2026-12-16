#!/bin/sh
# Start the API with AURORA_API_PROCESSES processes (infrastructure/docker/api.Dockerfile).
#
# Each process counts its own requests. prometheus_client's multiprocess mode keeps the counts in
# files that all processes share, so /metrics gives the sum whichever process answers. The
# directory is wiped at start, so that nothing of a previous run of this container is counted.
set -eu

PROMETHEUS_MULTIPROC_DIR="${PROMETHEUS_MULTIPROC_DIR:-/tmp/aurora-metrics}"
export PROMETHEUS_MULTIPROC_DIR
rm -rf "$PROMETHEUS_MULTIPROC_DIR"
mkdir -p "$PROMETHEUS_MULTIPROC_DIR"

# HTTPS only. Without its certificate (the `certs` service) the API doesn't start.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "${AURORA_API_PROCESSES:-1}" \
    --ssl-certfile /tls/public.crt --ssl-keyfile /tls/private.key \
    --proxy-headers --forwarded-allow-ips '*' "$@"
