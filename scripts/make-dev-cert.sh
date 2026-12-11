#!/usr/bin/env sh
# Create a self-signed certificate for local HTTPS (localhost and 127.0.0.1) in
# infrastructure/tls/, where the web container looks for one. Refuses to overwrite.
# Browsers warn about it: it is for trying HTTPS locally, not for a shared deployment,
# which needs a certificate from a CA its users trust (docs/operations/runbook.md).
set -eu
cd "$(dirname "$0")/.."
dir=infrastructure/tls
if [ -e "$dir/cert.pem" ] || [ -e "$dir/key.pem" ]; then
    echo "$dir already holds a certificate or key; not overwriting it" >&2
    exit 1
fi
umask 077
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 397 \
    -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -addext "extendedKeyUsage=serverAuth" \
    -keyout "$dir/key.pem" -out "$dir/cert.pem" 2>/dev/null
# nginx runs as uid 101 in the container and must read the key through the bind mount.
# This key protects nothing but local test traffic; keep a real one readable by that
# user only (runbook).
chmod 644 "$dir/key.pem" "$dir/cert.pem"
echo "created $dir/cert.pem and $dir/key.pem (self-signed, valid 397 days)"
echo "serve it with: docker compose restart web  (then https://localhost:${AURORA_HTTPS_PORT:-8443})"
