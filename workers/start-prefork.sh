#!/bin/sh
# Start a Celery worker (ocr, inference or maintenance) with the prefork pool.
#
# Usage: start-prefork.sh <ocr|inference|maintenance> [extra celery args]
#
# Why prefork: it is the only pool in which Celery enforces task time limits (a hung
# native call is killed instead of occupying a worker thread forever), and each
# concurrent task gets its own process, so a crash or heap corruption in a native
# library cannot take down a sibling task.
#
# Metrics: counters are incremented in the child processes, so prometheus_client runs in
# multiprocess mode. The directory is wiped at start so stale files from a previous run
# of this container do not leak into the new run.
#
# --without-*: no status messages between the workers. AURORA doesn't use them, and its own
# heartbeat is a metric (workers/common.py). With the remote control off as well
# (app/core/queue.py), a worker takes only jobs from Redis, and no commands.
set -eu

case "${1:-}" in
    ocr)
        app=workers.ocr.app; queues=ocr; node=ocr
        concurrency="${AURORA_OCR_CONCURRENCY:-2}" ;;
    inference)
        app=workers.inference.app; queues=inference; node=inference
        concurrency="${AURORA_INFERENCE_CONCURRENCY:-2}" ;;
    maintenance)
        # Two processes, so the reconciler (every 60 s) isn't held up by a long purge.
        app=workers.maintenance.app; queues=maintenance; node=maintenance
        concurrency=2 ;;
    *)
        echo "usage: $0 <ocr|inference|maintenance> [celery args]" >&2
        exit 64 ;;
esac
shift

PROMETHEUS_MULTIPROC_DIR="${PROMETHEUS_MULTIPROC_DIR:-/tmp/aurora-metrics}"
export PROMETHEUS_MULTIPROC_DIR
rm -rf "$PROMETHEUS_MULTIPROC_DIR"
mkdir -p "$PROMETHEUS_MULTIPROC_DIR"

exec celery -A "$app" worker -Q "$queues" -n "$node@%h" \
    --pool prefork --concurrency "$concurrency" \
    --without-gossip --without-mingle --without-heartbeat --loglevel INFO "$@"
