#!/usr/bin/env sh
# For `make up`: whether a language model is connected (AURORA_LLM_URL in .env). If so, prints the
# compose profile with the worker that asks it, after making its database password if it has none.
# If not, removes a worker left from before, which would still hold the key.
set -eu
cd "$(dirname "$0")/.."
[ -f .env ] || exit 0
if ! grep -q '^AURORA_LLM_URL=.' .env; then
    docker compose --profile llm rm --stop --force worker-suggestions >/dev/null 2>&1 || true
    exit 0
fi
if ! grep -q '^AURORA_SUGGESTIONS_DB_PASSWORD=.' .env; then  # an older .env
    umask 077
    trap 'rm -f .env.new' EXIT
    value=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40 || true)
    [ "${#value}" -eq 40 ] || { echo "can't make a password" >&2; exit 1; }
    # A copy is changed and then swapped in: a full disk can't cut .env off.
    cp -p .env .env.new
    { grep -v '^AURORA_SUGGESTIONS_DB_PASSWORD=' .env; printf 'AURORA_SUGGESTIONS_DB_PASSWORD=%s\n' "$value"; } > .env.new
    mv .env.new .env
fi
printf '%s\n' "--profile llm"
