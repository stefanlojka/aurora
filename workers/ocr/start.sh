#!/bin/sh
# Start the OCR worker with Celery's prefork pool.
#
# Why prefork: it is the only pool in which Celery enforces task time limits (a hung
# PDFium or Tesseract call is killed instead of occupying a worker thread forever), and
# each concurrent task gets its own process, so a crash or a heap corruption in a native
# parser cannot take down a sibling task. PDFium's thread-safety problem disappears too.
#
# Metrics: counters are incremented in the child processes, so prometheus_client runs in
# multiprocess mode. The directory is wiped at start so stale files from a previous run
# of this container do not leak into the new run.
set -eu

PROMETHEUS_MULTIPROC_DIR="${PROMETHEUS_MULTIPROC_DIR:-/tmp/aurora-metrics}"
export PROMETHEUS_MULTIPROC_DIR
rm -rf "$PROMETHEUS_MULTIPROC_DIR"
mkdir -p "$PROMETHEUS_MULTIPROC_DIR"

exec celery -A workers.ocr.app worker -Q ocr -n "ocr@%h" \
    --pool prefork --concurrency "${AURORA_OCR_CONCURRENCY:-2}" --loglevel INFO "$@"
