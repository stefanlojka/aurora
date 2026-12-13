#!/usr/bin/env sh
# Create .env from .env.example with a fresh random value for every CHANGE-ME
# secret. Refuses to overwrite an existing .env. The generated file stays local
# (it is git-ignored); print the demo password with: grep DEMO_PASSWORD .env
set -eu
cd "$(dirname "$0")/.."
if [ -e .env ]; then
    echo ".env already exists; not overwriting it" >&2
    exit 1
fi
umask 077
random() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40; }
# One Redis password, written into REDIS_PASSWORD and into the host-side AURORA_REDIS_URL.
redis_password=$(random)
while IFS= read -r line; do
    case "$line" in
        *CHANGE-ME-redis-password*)
            printf '%s\n' "$(printf '%s' "$line" | sed "s/CHANGE-ME-redis-password/$redis_password/")"
            ;;
        *=CHANGE-ME*)
            key=${line%%=*}
            # URL/shell-safe alphabet; demo password gets a fixed prefix so it always
            # contains upper/lower/digit/symbol classes.
            value=$(random)
            [ "$key" = "AURORA_DEMO_PASSWORD" ] && value="Demo-$(echo "$value" | head -c 16)"
            printf '%s=%s\n' "$key" "$value"
            ;;
        *) printf '%s\n' "$line" ;;
    esac
done < .env.example > .env
mkdir -p -m 700 backups  # otherwise Docker creates it for the backup service, owned by root
echo "created .env with generated secrets"
