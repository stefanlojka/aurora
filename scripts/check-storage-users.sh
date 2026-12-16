#!/usr/bin/env sh
# Check the per-service object-storage users against the running stack: each may do
# what its policy allows (infrastructure/minio/policies/) and nothing else.
# Probe objects go under _access-check/ in each bucket and are removed afterwards.
# Secrets are read from .env and passed through the environment, never printed.
#
# Usage: scripts/check-storage-users.sh   (after `make up`)
set -eu
cd "$(dirname "$0")/.."
env_value() { grep -m1 "^$1=" .env | cut -d= -f2-; }
O=aurora-originals D=aurora-derived M=aurora-models P=_access-check/probe
failures=0

mc_as() {  # $1 = user, $2 = secret, rest = mc arguments; stdin is passed through
    user=$1 secret=$2
    shift 2
    MC_HOST_t="https://$user:$secret@localhost:9000" MC_CONFIG_DIR=/tmp/mc-check \
        docker compose exec -T -e MC_HOST_t -e MC_CONFIG_DIR minio mc "$@" >/dev/null 2>&1
}
expect() {  # $1 = allow|deny, $2 = label, rest = mc_as arguments
    want=$1 label=$2
    shift 2
    if echo probe | mc_as "$@"; then got=allow; else got=deny; fi
    if [ "$got" = "$want" ]; then
        echo "ok    $label: $got"
    else
        echo "FAIL  $label: expected $want, got $got"
        failures=$((failures + 1))
    fi
}

ROOT_USER=$(env_value AURORA_S3_ACCESS_KEY)
ROOT_SECRET=$(env_value AURORA_S3_SECRET_KEY)
API=$(env_value AURORA_API_S3_SECRET_KEY)
OCR=$(env_value AURORA_OCR_S3_SECRET_KEY)
INF=$(env_value AURORA_INFERENCE_S3_SECRET_KEY)
MNT=$(env_value AURORA_MAINTENANCE_S3_SECRET_KEY)
BAK=$(env_value AURORA_BACKUP_S3_SECRET_KEY)

cleanup() { for b in $O $D $M; do mc_as "$ROOT_USER" "$ROOT_SECRET" rm --force "t/$b/$P" || true; done; }
trap cleanup EXIT
for b in $O $D $M; do
    echo probe | mc_as "$ROOT_USER" "$ROOT_SECRET" pipe "t/$b/$P" || { echo "cannot write probes as root" >&2; exit 1; }
done

expect allow "ocr reads originals"          aurora-ocr "$OCR" cat "t/$O/$P"
expect allow "ocr writes derived"           aurora-ocr "$OCR" pipe "t/$D/$P"
expect deny  "ocr writes originals"         aurora-ocr "$OCR" pipe "t/$O/$P"
expect deny  "ocr deletes originals"        aurora-ocr "$OCR" rm "t/$O/$P"
expect deny  "ocr lists originals"          aurora-ocr "$OCR" ls "t/$O/"
expect deny  "ocr reads derived"            aurora-ocr "$OCR" cat "t/$D/$P"
expect deny  "ocr reads models"             aurora-ocr "$OCR" cat "t/$M/$P"

expect allow "inference reads derived"      aurora-inference "$INF" cat "t/$D/$P"
expect allow "inference reads models"       aurora-inference "$INF" cat "t/$M/$P"
expect deny  "inference reads originals"    aurora-inference "$INF" cat "t/$O/$P"
expect deny  "inference writes derived"     aurora-inference "$INF" pipe "t/$D/$P"
expect deny  "inference writes models"      aurora-inference "$INF" pipe "t/$M/$P"
expect deny  "inference deletes derived"    aurora-inference "$INF" rm "t/$D/$P"

expect allow "api reads originals"          aurora-api "$API" cat "t/$O/$P"
expect allow "api lists originals"          aurora-api "$API" ls "t/$O/"
expect allow "api reads derived"            aurora-api "$API" cat "t/$D/$P"
expect deny  "api writes derived"           aurora-api "$API" pipe "t/$D/$P"
expect deny  "api reads models"             aurora-api "$API" cat "t/$M/$P"
expect deny  "api writes models"            aurora-api "$API" pipe "t/$M/$P"
expect allow "api writes originals"         aurora-api "$API" pipe "t/$O/$P"
expect allow "api deletes derived"          aurora-api "$API" rm "t/$D/$P"
expect allow "api deletes originals"        aurora-api "$API" rm "t/$O/$P"

for b in $O $D $M; do
    echo probe | mc_as "$ROOT_USER" "$ROOT_SECRET" pipe "t/$b/$P"
    expect allow "backup lists $b"          aurora-backup "$BAK" ls "t/$b/"
    expect allow "backup reads $b"          aurora-backup "$BAK" cat "t/$b/$P"
    expect deny  "backup writes $b"         aurora-backup "$BAK" pipe "t/$b/$P"
    expect deny  "backup deletes $b"        aurora-backup "$BAK" rm "t/$b/$P"
done

# The api checks deleted the probes: write them again for the maintenance user to delete.
for b in $O $D; do echo probe | mc_as "$ROOT_USER" "$ROOT_SECRET" pipe "t/$b/$P"; done
expect allow "maintenance lists originals"  aurora-maintenance "$MNT" ls "t/$O/"
expect allow "maintenance lists derived"    aurora-maintenance "$MNT" ls "t/$D/"
expect deny  "maintenance reads originals"  aurora-maintenance "$MNT" cat "t/$O/$P"
expect deny  "maintenance reads derived"    aurora-maintenance "$MNT" cat "t/$D/$P"
expect deny  "maintenance writes originals" aurora-maintenance "$MNT" pipe "t/$O/$P"
expect deny  "maintenance writes derived"   aurora-maintenance "$MNT" pipe "t/$D/$P"
expect deny  "maintenance reads models"     aurora-maintenance "$MNT" cat "t/$M/$P"
expect deny  "maintenance deletes models"   aurora-maintenance "$MNT" rm "t/$M/$P"
# Like the purge: list a document's prefix and delete what is in it, without reading it
# (a single-object `mc rm` reads the object's metadata first, which this user may not).
expect allow "maintenance deletes derived"  aurora-maintenance "$MNT" rm --recursive --force "t/$D/${P%/*}/"
expect allow "maintenance deletes originals" aurora-maintenance "$MNT" rm --recursive --force "t/$O/${P%/*}/"
for b in $O $D; do
    if mc_as "$ROOT_USER" "$ROOT_SECRET" stat "t/$b/$P"; then
        echo "FAIL  maintenance delete left the probe in $b"
        failures=$((failures + 1))
    fi
done

expect deny  "a wrong secret is refused"    aurora-ocr "wrong-secret-0123456789" cat "t/$O/$P"
expect deny  "service users can't administer" aurora-api "$API" admin user list t

if [ "$failures" -gt 0 ]; then
    echo "$failures check(s) failed" >&2
    exit 1
fi
echo "all storage access checks passed"
