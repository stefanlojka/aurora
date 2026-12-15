#!/usr/bin/env bash
# Create the key pair for encrypted backups. The public key goes into .env; the private key is
# shown once and never stored here. Without it no backup can be restored.
# Usage: scripts/backup-key.sh [--replace]
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "no .env: run scripts/init-env.sh first" >&2; exit 1; }
if grep -q '^AURORA_BACKUP_PUBLIC_KEY=.' .env && [ "${1:-}" != "--replace" ]; then
    echo "There is a key already. With --replace, new backups use a new one; the existing backups" >&2
    echo "can still only be opened with the old one, so keep both." >&2
    exit 1
fi
AURORA_BACKUP_DIR=$(./scripts/backup-folder.sh)
export AURORA_BACKUP_DIR
age_keygen() { docker compose run --rm --no-deps -T --entrypoint age-keygen backup "$@" 2>/dev/null; }
docker compose build --quiet backup >/dev/null
private=$(age_keygen </dev/null | grep '^AGE-SECRET-KEY-') || { echo "can't create a key" >&2; exit 1; }
public=$(printf '%s\n' "$private" | age_keygen -y)

cat <<TEXT

The private key for AURORA's backups:

    $private

Save it in a password manager now, and best also on paper. It is shown only this once.
WITHOUT IT NO BACKUP CAN BE RESTORED, and nobody can recover it.

TEXT
printf 'Paste the key back from where you saved it (it stays hidden): ' >&2
if [ -t 0 ]; then IFS= read -rs saved || true; echo >&2; else IFS= read -r saved || true; fi
if [ "$saved" != "$private" ]; then
    echo "That isn't the key. Nothing was changed; run this again for a new one." >&2
    exit 1
fi

umask 077
trap 'rm -f .env.new' EXIT
set_value() {  # $1 = name, $2 = value
    [ -n "$2" ] || { echo "no value for $1; .env is unchanged" >&2; exit 1; }
    # A copy with the same permissions is changed and then swapped in: a full disk can't cut .env off.
    cp -p .env .env.new
    { grep -v "^$1=" .env || [ $? -eq 1 ]; printf '%s=%s\n' "$1" "$2"; } > .env.new  # 1: no other line
    mv .env.new .env
}
random() {
    value=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40 || true)  # head ends tr with an error
    [ "${#value}" -eq 40 ] && printf '%s' "$value"
}
for name in AURORA_BACKUP_DB_PASSWORD AURORA_BACKUP_S3_SECRET_KEY; do  # missing in an older .env
    grep -q "^$name=." .env || set_value "$name" "$(random)"
done
set_value AURORA_BACKUP_USER "$(id -u):$(id -g)"  # who may write to the folder and read the backups
set_value AURORA_BACKUP_PUBLIC_KEY "$public"
echo "The public key is in .env. Run \`make up\`: it creates the read-only accounts and makes the first"
echo "backup, then one follows every day in $AURORA_BACKUP_DIR."
