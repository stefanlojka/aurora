#!/usr/bin/env sh
# Scan built images for known vulnerabilities with Trivy. Fails on HIGH or CRITICAL
# findings that have a fix available (a rebuild or an upgrade resolves them).
#
# Usage: scripts/scan-images.sh <image> [image ...]
#
# Trivy runs from its release image pinned by digest, never from a tag or the
# aquasecurity GitHub Actions: in March 2026 Trivy v0.69.4, its Docker Hub images 0.69.5
# and 0.69.6 and the trivy-action tags were replaced with credential stealers
# (GHSA-69fq-xp46-6x23). It gets each image as a tarball, not the Docker socket, and the
# CI job that runs it holds no secrets. Accepted findings go in .trivyignore, each with
# a reason and a review date.
set -eu
TRIVY=ghcr.io/aquasecurity/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb
[ "$#" -gt 0 ] || { echo "usage: $0 <image> [image ...]" >&2; exit 64; }
cd "$(dirname "$0")/.."
work=$(mktemp -d "$PWD/.trivy-scan.XXXXXX")
trap 'rm -rf "$work"' EXIT
# Trivy runs as root without capabilities, so it can read only what others may read:
# mktemp makes the directory 0700 and docker save writes the tarball 0600.
chmod 755 "$work"
status=0
for image in "$@"; do
    tar="$work/image.tar"
    docker save "$image" -o "$tar"
    chmod 644 "$tar"
    echo "== $image"
    docker run --rm --cap-drop ALL --security-opt no-new-privileges:true \
        -v "$work:/scan:ro" -v "$PWD/.trivyignore:/trivyignore:ro" -v aurora-trivy-cache:/root/.cache \
        "$TRIVY" image --input /scan/image.tar --scanners vuln --severity HIGH,CRITICAL \
        --ignore-unfixed --ignorefile /trivyignore --exit-code 1 --no-progress --quiet \
        --format table || status=1
    rm -f "$tar"
done
exit "$status"
