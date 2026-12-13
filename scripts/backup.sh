#!/usr/bin/env bash
# Write one encrypted backup of the running AURORA compose deployment now, besides the daily
# one: the database and the object storage, as <folder>/aurora-<UTC timestamp>.tar.age
# (docs/operations/backups.md). Needs the key from `make backup-key`. Restore with
# scripts/restore.sh.
# Usage: scripts/backup.sh [folder]      (default: AURORA_BACKUP_DIR in .env, otherwise backups/)
set -euo pipefail
cd "$(dirname "$0")/.."
AURORA_BACKUP_DIR=$(./scripts/backup-folder.sh "${1:-}")
export AURORA_BACKUP_DIR

docker compose build --quiet backup >/dev/null
name=$(docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" backup \
    python -m workers.backup.create </dev/null)
echo "[backup] done: $AURORA_BACKUP_DIR/$name"
