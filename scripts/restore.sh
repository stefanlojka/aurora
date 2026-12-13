#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into the running compose deployment.
# DESTRUCTIVE: replaces the current database and bucket contents.
# Usage: scripts/restore.sh backups/<timestamp> --yes
set -euo pipefail
cd "$(dirname "$0")/.."
source_dir=${1:?usage: scripts/restore.sh <backup-dir> --yes}
[ "${2:-}" = "--yes" ] || { echo "refusing to overwrite data without --yes" >&2; exit 2; }
source_dir=$(cd "$source_dir" && pwd)
( cd "$source_dir" && shasum -a 256 -c SHA256SUMS --quiet ) || { echo "checksum verification failed" >&2; exit 1; }

APP_SERVICES="api worker-ocr worker-inference worker-maintenance scheduler web"
# `up` also runs `init` again, which migrates an older backup and gives the services' database
# roles their rights back: the restore replaced the tables together with their access rights.
restart() { echo "[restore] starting application services"; docker compose up -d --wait $APP_SERVICES >/dev/null; }
# Whatever happens below, do not leave the application stopped.
trap restart EXIT

echo "[restore] stopping application services"
docker compose stop $APP_SERVICES >/dev/null 2>&1

echo "[restore] database"
# Everything is dropped first, also tables the backup doesn't know because it is older than the
# last update (pg_restore --clean would fail on those). One transaction makes it all-or-nothing:
# COMMIT is only sent once the whole backup has been read.
docker compose exec -T postgres bash -c '
    set -o pipefail
    {
        echo "BEGIN; SET LOCAL client_min_messages = warning;"
        echo "DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION pg_database_owner;"
        echo "GRANT USAGE ON SCHEMA public TO PUBLIC;"
        pg_restore --no-owner --file - && echo "COMMIT;"
    } | psql -X -q -o /dev/null -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < "$source_dir/postgres.dump"

echo "[restore] object storage"
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" -e MC_CONFIG_DIR=/tmp/mc \
    -v "$source_dir/objects:/backup:ro" --entrypoint sh minio -c '
    set -e
    mc alias set dst http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
    for d in /backup/*/; do
        b=$(basename "$d"); mc mb --ignore-existing "dst/$b" >/dev/null
        mc mirror --quiet --overwrite --remove "$d" "dst/$b" >/dev/null
        echo "restored bucket $b"
    done'
echo "[restore] done"
