#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into the running compose deployment.
# DESTRUCTIVE: replaces the current database and bucket contents.
# Usage: scripts/restore.sh backups/aurora-<timestamp>.tar.age --yes
#        (asks for the private key from `make backup-key`)
#        scripts/restore.sh backups/<timestamp> --yes     an unencrypted folder as made until 2026-12-13
#
# An encrypted backup is first decrypted into a private folder beside this project's backups,
# which is removed at the end. Nothing is stopped or replaced unless all of it is intact.
set -euo pipefail
source_dir=${1:?usage: scripts/restore.sh <backup> --yes}
[ -e "$source_dir" ] || { echo "no such backup: $source_dir" >&2; exit 2; }
source_dir=$(cd "$(dirname "$source_dir")" && pwd)/$(basename "$source_dir")
cd "$(dirname "$0")/.."
[ "${2:-}" = "--yes" ] || { echo "refusing to overwrite data without --yes" >&2; exit 2; }

work=
stopped=
half=
# bash runs this after Ctrl-C and SIGTERM too.
finish() {
    if [ -n "$work" ]; then rm -rf "$work"; fi
    if [ -n "$half" ]; then
        echo "[restore] NOT finished: the database and the files may not belong together, so the" \
            "application stays stopped. Run the restore again." >&2
    elif [ -n "$stopped" ]; then
        # Finished, or failed before anything was replaced: do not leave the application stopped.
        restart
    fi
}
trap finish EXIT

if [ -f "$source_dir" ]; then
    archive=$source_dir
    if [ -t 0 ]; then
        printf 'Private key (it stays hidden): ' >&2
        IFS= read -rs key || true
        echo >&2
    else
        IFS= read -r key || [ -n "$key" ] || { echo "no private key given" >&2; exit 1; }
    fi
    docker compose build --quiet backup >/dev/null
    mkdir -p -m 700 backups
    # Inside the project, because not every folder is shared with Docker's virtual machine.
    work=$(mktemp -d "$PWD/backups/.restore.XXXXXX")
    echo "[restore] decrypting"
    # age fails at the first changed byte and when the end is missing. Extraction runs inside the
    # hardened backup container and validates every tar member before writing it.
    printf '%s\n' "$key" | AURORA_BACKUP_DIR="$work" docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" \
        -v "$archive:/backup.tar.age:ro" --entrypoint python backup -m workers.backup.extract \
        /backup.tar.age /backups 2>"$work/extract.log" || {
            grep '^age: error' "$work/extract.log" >&2 || cat "$work/extract.log" >&2
            echo "can't read $archive: wrong key, the file is damaged, or the disk is full." \
                "Nothing was changed." >&2
            exit 1
        }
    unset key
    source_dir=$work
fi
[ -s "$source_dir/SHA256SUMS" ] || { echo "SHA256SUMS is missing or empty" >&2; exit 1; }
grep -q '  postgres\.dump' "$source_dir/SHA256SUMS" || {
    echo "SHA256SUMS does not list a postgres.dump file" >&2; exit 1
}
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
( cd "$source_dir" && sha256 -c SHA256SUMS --quiet ) || { echo "checksum verification failed" >&2; exit 1; }
# And nothing that has no checksum would be restored.
unlisted=$(cd "$source_dir" && comm -23 \
    <(find . \( -path './postgres.dump*' -o -path './objects/*' \) ! -type d | sed 's|^\./||' | LC_ALL=C sort) \
    <(sed 's/^[0-9a-f]* [ *]//' SHA256SUMS | LC_ALL=C sort))
[ -z "$unlisted" ] || { printf 'the backup has files without a checksum:\n%s\n' "$unlisted" >&2; exit 1; }
links=$(find "$source_dir" -type l)
[ -z "$links" ] || { printf 'the backup has links instead of files:\n%s\n' "$links" >&2; exit 1; }

APP_SERVICES="api worker-ocr worker-inference worker-maintenance web"
# The worker of a connected language model has a compose profile of its own, and runs only where
# one is connected. Naming it is enough for compose to stop it and to start it again.
OPTIONAL_WORKER=
if [ -n "$(docker compose ps -q worker-suggestions 2>/dev/null)" ]; then
    OPTIONAL_WORKER=worker-suggestions
fi
# `up` also runs `init` again, which migrates an older backup and gives the services' database
# roles their rights back: the restore replaced the tables together with their access rights.
restart() {
    echo "[restore] starting application services"
    docker compose up -d --wait $APP_SERVICES >/dev/null
    # A problem with the backups or with the language model must not look like a failed restore.
    docker compose up -d --no-deps backup >/dev/null ||
        echo "[restore] the backup service didn't start: see docker compose logs backup" >&2
    if [ -n "$OPTIONAL_WORKER" ]; then
        docker compose up -d --no-deps --wait --wait-timeout 120 "$OPTIONAL_WORKER" >/dev/null ||
            echo "[restore] the language model's worker didn't start: see docker compose logs $OPTIONAL_WORKER" >&2
    fi
}

echo "[restore] stopping application services"
stopped=1
# The backup service too: it would back up a half-restored system.
docker compose stop $APP_SERVICES $OPTIONAL_WORKER backup >/dev/null 2>&1

echo "[restore] database"
# Restore into a fresh staging database via pg_restore directly (never piping SQL through psql,
# which would execute psql meta-commands from a tampered dump). If pg_restore fails, the staging
# database is dropped and the real database is untouched. Once pg_restore succeeds, swap them.
# Access rights are left out: `init` sets them all, and the backup may name accounts that don't
# exist here. An encrypted backup holds the dump in numbered parts.
half=1  # also when stopped during the database swap
cat "$source_dir"/postgres.dump* | docker compose exec -T postgres bash -c '
    set -euo pipefail
    staging="${POSTGRES_DB}_restore_$$"
    old="${POSTGRES_DB}_old_$$"
    # The SQL goes through stdin: psql fills in :"name" variables there, but not in -c.
    sql() {
        printf "SET client_min_messages = warning;\n%s\n" "$1" |
            psql -X -q -o /dev/null -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres \
                -v target="$POSTGRES_DB" -v staging="$staging" -v old="$old" -v owner="$POSTGRES_USER"
    }
    cleanup_staging() { sql "DROP DATABASE IF EXISTS :\"staging\";" >/dev/null 2>&1 || true; }
    trap cleanup_staging EXIT
    sql "DROP DATABASE IF EXISTS :\"staging\";
        CREATE DATABASE :\"staging\" TEMPLATE template0 OWNER :\"owner\";"
    pg_restore --no-owner --no-privileges --exit-on-error --single-transaction \
        -U "$POSTGRES_USER" -d "$staging"
    # The old database is renamed aside, not dropped, until the restored one has its name: if
    # that rename fails, the old one gets its name back, so a failure never leaves neither.
    sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity
            WHERE datname = :'\''target'\'' AND pid <> pg_backend_pid();
        ALTER DATABASE :\"target\" RENAME TO :\"old\";"
    if ! sql "ALTER DATABASE :\"staging\" RENAME TO :\"target\";"; then
        sql "ALTER DATABASE :\"old\" RENAME TO :\"target\";"
        exit 1
    fi
    trap - EXIT
    sql "DROP DATABASE :\"old\";" ||
        echo "the replaced database \"$old\" could not be dropped; drop it by hand" >&2' || {
        half=
        echo "the database can't be restored. Nothing was changed." >&2
        exit 1
    }

echo "[restore] object storage"
docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" -e MC_CONFIG_DIR=/tmp/mc \
    -v "$source_dir/objects:/backup:ro" --entrypoint sh minio -c '
    set -e
    # Through stdin: arguments can be read by every process in the virtual machine.
    printf "%s\n%s\n" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" |
        mc alias set dst https://minio:9000 >/dev/null
    for d in /backup/*/; do
        [ -d "$d" ] || continue
        b=$(basename "$d"); mc mb --ignore-existing "dst/$b" >/dev/null
        # Copy everything, then remove the rest. `mirror --overwrite` alone would keep a newer
        # object of the same size, for example a model that a fresh installation trained itself.
        if [ -n "$(ls -A "$d")" ]; then mc cp --quiet --recursive "$d" "dst/$b/" >/dev/null; fi
        mc mirror --quiet --overwrite --remove "$d" "dst/$b" >/dev/null
        echo "restored bucket $b"
    done'
half=
echo "[restore] done"
