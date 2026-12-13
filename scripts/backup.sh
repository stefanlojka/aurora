#!/usr/bin/env bash
# Write one encrypted backup of the running AURORA compose deployment: the database and the
# object storage, as <folder>/aurora-<UTC timestamp>.tar.age (docs/operations/backups.md).
# Needs the key from `make backup-key`. Restore with scripts/restore.sh.
# Usage: scripts/backup.sh [folder]      (default: AURORA_BACKUP_DIR in .env, otherwise backups/)
set -euo pipefail
cd "$(dirname "$0")/.."
folder=${1:-$(sed -n 's/^AURORA_BACKUP_DIR=//p' .env 2>/dev/null | tail -1)}
if [ -z "$folder" ]; then
    folder=backups
    mkdir -p -m 700 "$folder"
fi
# Any other folder must exist: creating it would hide that a disk isn't connected.
[ -d "$folder" ] || { echo "the backup folder doesn't exist: $folder" >&2; exit 1; }
folder=$(cd "$folder" && pwd)
export AURORA_BACKUP_DIR=$folder

docker compose build --quiet backup >/dev/null
name=$(docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" backup </dev/null)
# A folder that isn't shared with Docker's virtual machine looks writable from inside.
[ -n "$name" ] && [ -s "$folder/$name" ] || {
    echo "the backup didn't arrive in $folder: is this folder shared with Docker?" >&2; exit 1; }
echo "[backup] done: $folder/$name"
