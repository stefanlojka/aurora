#!/usr/bin/env bash
# Move the database from PostgreSQL 17 to PostgreSQL 19 (ADR 0022, docs/operations.md).
# Needed once on an installation from before the change; a new one starts with 19.
# Usage: scripts/upgrade-database.sh                stops AURORA and copies the data; then `make up`
#        scripts/upgrade-database.sh --remove-old   delete the old data once everything works
#
# The new database is built beside the old one, in the same volume, and every table is compared.
# Only then does it get its final place. Until that moment the old data stays where it was, so
# after a failure the script can simply run again. The new server refuses to start on old data.
set -euo pipefail
cd "$(dirname "$0")/.."
OLD_IMAGE=postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325

project=$(docker compose config | sed -n 's/^name: //p')
volume=$(docker volume ls --quiet --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.volume=postgres-data")
[ -n "$volume" ] || { echo "[upgrade] there is no database yet: nothing to do"; exit 0; }
old=$project-upgrade-old
new=$project-upgrade-new

in_volume() {
    docker run --rm --network none --user postgres --volume "$volume:/v" --entrypoint sh "$OLD_IMAGE" -euc "$1"
}

state=$(in_volume '
    if [ -s /v/19/docker/PG_VERSION ]; then echo done
    elif [ -e /v/19/restored ]; then echo restored
    elif [ -s /v/PG_VERSION ]; then cat /v/PG_VERSION
    else echo none; fi')

if [ "${1:-}" = "--remove-old" ]; then
    [ "$state" = done ] || { echo "the database isn't upgraded yet; the old data stays" >&2; exit 1; }
    in_volume 'rm -rf /v/17'
    echo "[upgrade] the PostgreSQL 17 data is deleted"
    exit 0
fi
[ $# -eq 0 ] || { echo "usage: scripts/upgrade-database.sh [--remove-old]" >&2; exit 64; }

case "$state" in
    done) echo "[upgrade] the database is PostgreSQL 19 already: nothing to do"; exit 0 ;;
    17 | restored) ;;
    *) echo "no PostgreSQL 17 data in the volume $volume (found: $state). Nothing was changed." >&2; exit 1 ;;
esac

finish() {
    code=$?
    docker stop --time 60 "$old" "$new" >/dev/null 2>&1 || true
    docker rm --force --volumes "$old" "$new" >/dev/null 2>&1 || true
    [ "$code" -eq 0 ] || echo "[upgrade] NOT finished. The old data is intact; run this script again." >&2
}
trap finish EXIT

wait_for() {
    # Over TCP: while a new database sets itself up, it answers on its socket only.
    for _ in $(seq 1 120); do
        if docker exec "$1" pg_isready --quiet --host 127.0.0.1; then return 0; fi
        sleep 1
    done
    docker logs --tail 20 "$1" >&2
    echo "$1 didn't start" >&2
    return 1
}

# One line per table: its name, its rows and a sum over the content of all rows in any order.
fingerprint() {
    docker exec --interactive --env PGTZ=UTC "$1" \
        psql -X -At -v ON_ERROR_STOP=1 -U "$user" -d "$database" <<'SQL'
SELECT c.relname, query_to_xml(format(
    'SELECT count(*) AS n, sum((''x'' || left(md5(t::text), 15))::bit(60)::bigint) AS content FROM %I.%I t',
    n.nspname, c.relname), true, true, '')
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
ORDER BY n.nspname, c.relname;
SQL
}

if [ "$state" = 17 ]; then
    docker compose build --quiet postgres >/dev/null
    echo "[upgrade] stopping AURORA"
    docker compose --profile llm stop >/dev/null 2>&1
    docker rm --force --volumes "$old" "$new" >/dev/null 2>&1 || true
    [ -z "$(docker ps --quiet --filter "volume=$volume")" ] || {
        echo "another container still uses the volume $volume" >&2; exit 1
    }
    in_volume 'rm -rf /v/19'  # from an earlier attempt

    echo "[upgrade] starting both versions"
    docker run --detach --name "$old" --network none --user postgres \
        --volume "$volume:/var/lib/postgresql/data" --volume "$PWD/infrastructure/postgres:/etc/aurora:ro" \
        "$OLD_IMAGE" -c hba_file=/etc/aurora/pg_hba.conf >/dev/null
    wait_for "$old"
    docker compose --progress quiet run --detach --no-deps --name "$new" --env PGDATA=/var/lib/postgresql/19/new postgres >/dev/null
    wait_for "$new"
    user=$(docker exec "$new" printenv POSTGRES_USER)
    database=$(docker exec "$new" printenv POSTGRES_DB)

    echo "[upgrade] copying the data"
    # Without owners and access rights: `init` sets them all at the next start, as after a restore.
    docker exec "$old" pg_dump --format=custom -U "$user" "$database" |
        docker exec --interactive "$new" pg_restore --no-owner --no-privileges --exit-on-error \
            --single-transaction -U "$user" -d "$database"

    echo "[upgrade] comparing every table"
    before=$(fingerprint "$old")
    after=$(fingerprint "$new")
    [ -n "$before" ] || { echo "the old database has no tables" >&2; exit 1; }
    [ "$before" = "$after" ] || {
        echo "the copy differs from the original:" >&2
        diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") >&2 || true
        exit 1
    }
    docker exec "$new" vacuumdb --analyze-only --quiet -U "$user" "$database"
    docker stop --time 60 "$old" "$new" >/dev/null
    in_volume 'touch /v/19/restored'
fi

# From here on a second run only repeats these moves. 19/docker appears last, and without it the
# server refuses to start, so no half-finished state is ever taken for an empty installation.
in_volume '
    mkdir -p /v/17/docker
    chmod 700 /v/17 /v/17/docker
    for file in $(find /v -mindepth 1 -maxdepth 1 ! -name 17 ! -name 19); do mv "$file" /v/17/docker/; done
    mv /v/19/new /v/19/docker
    rm /v/19/restored'
echo "[upgrade] done. Start AURORA with: make up"
echo "[upgrade] The old data is kept. When everything works: scripts/upgrade-database.sh --remove-old"
