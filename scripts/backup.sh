#!/usr/bin/env bash
# Online backup of a running AURORA compose deployment:
#   - PostgreSQL: pg_dump custom format (consistent snapshot; includes the audit log)
#   - Object storage: every bucket mirrored with the MinIO client, run as a one-off
#     container of the minio service with the backup directory bind-mounted
# Usage: scripts/backup.sh [target-dir]      (default: backups/<UTC timestamp>)
# Backups contain personal data: store them encrypted and apply the retention policy.
set -euo pipefail
cd "$(dirname "$0")/.."
target=${1:-backups/$(date -u +%Y%m%dT%H%M%SZ)}
mkdir -p "$target/objects"
chmod 700 "$target"
target=$(cd "$target" && pwd)

echo "[backup] database -> $target/postgres.dump"
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$target/postgres.dump"

echo "[backup] object storage -> $target/objects/"
# The image is minimal (no awk/sed): parse "mc ls" with the shell only.
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" -e MC_CONFIG_DIR=/tmp/mc \
    -v "$target/objects:/backup" --entrypoint sh minio -c '
    set -e
    mc alias set src http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null
    n=0
    mc ls src > /tmp/buckets
    while read -r _ _ _ _ name; do
        b=${name%/}; mkdir -p "/backup/$b"; mc mirror --quiet "src/$b" "/backup/$b" >/dev/null; n=$((n+1))
    done < /tmp/buckets
    [ "$n" -gt 0 ] || { echo "no buckets found" >&2; exit 1; }
    echo "mirrored $n buckets"'

( cd "$target" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS )
echo "[backup] done: $target ($(find "$target/objects" -type f | wc -l | tr -d ' ') objects, $(du -sh "$target" | cut -f1))"
