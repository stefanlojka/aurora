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
    # age fails at the first changed byte and when the end is missing.
    printf '%s\n' "$key" | AURORA_BACKUP_DIR="$work" docker compose run --rm --no-deps -T --user "$(id -u):$(id -g)" \
        -v "$archive:/backup.tar.age:ro" --entrypoint age backup --decrypt --identity - /backup.tar.age \
        2>"$work/age.log" | tar -x -f - -C "$work" 2>"$work/tar.log" || {
            grep '^age: error' "$work/age.log" >&2 || cat "$work/age.log" "$work/tar.log" >&2
            echo "can't read $archive: wrong key, the file is damaged, or the disk is full." \
                "Nothing was changed." >&2
            exit 1
        }
    unset key
    source_dir=$work
fi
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
# `up` also runs `init` again, which migrates an older backup and gives the services' database
# roles their rights back: the restore replaced the tables together with their access rights.
restart() {
    echo "[restore] starting application services"
    docker compose up -d --wait $APP_SERVICES >/dev/null
    # A problem with the backups must not look like a failed restore.
    docker compose up -d --no-deps backup >/dev/null ||
        echo "[restore] the backup service didn't start: see docker compose logs backup" >&2
}

echo "[restore] stopping application services"
stopped=1
# The backup service too: it would back up a half-restored system.
docker compose stop $APP_SERVICES backup >/dev/null 2>&1

echo "[restore] database"
# Everything is dropped first, also tables the backup doesn't know because it is older than the
# last update (pg_restore --clean would fail on those). One transaction makes it all-or-nothing:
# COMMIT is only sent once the whole backup has been read. Access rights are left out: `init`
# sets them all, and the backup may name accounts that don't exist here.
# An encrypted backup holds the dump in numbered parts.
half=1  # also when stopped during the database: COMMIT may have been sent
cat "$source_dir"/postgres.dump* | docker compose exec -T postgres bash -c '
    set -o pipefail
    {
        echo "BEGIN; SET LOCAL client_min_messages = warning;"
        echo "DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION pg_database_owner;"
        echo "GRANT USAGE ON SCHEMA public TO PUBLIC;"
        pg_restore --no-owner --no-privileges --file - && echo "COMMIT;"
    } | psql -X -q -o /dev/null -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' || {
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
