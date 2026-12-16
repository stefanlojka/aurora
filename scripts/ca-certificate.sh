#!/usr/bin/env sh
# Copy the certificate of AURORA's own certificate authority out of Docker, to
# artifacts/internal-ca.pem (git-ignored). Programs on this computer need it to check that they
# talk to the real AURORA (docs/operations/runbook.md, "HTTPS"). It is no secret.
# Usage: scripts/ca-certificate.sh   (while AURORA runs; `make up` and `make infra` do it)
set -eu
cd "$(dirname "$0")/.."
mkdir -p artifacts
docker compose exec -T postgres cat /certs/ca.pem > artifacts/internal-ca.pem.new
mv artifacts/internal-ca.pem.new artifacts/internal-ca.pem
