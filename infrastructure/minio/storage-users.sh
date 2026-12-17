#!/bin/bash
# One object-storage user per service, each limited by its policy in policies/.
# Runs in the MinIO image (which has mc) on every `docker compose up`, before `init`:
# it re-applies every policy and resets every secret from .env, so an edit to a policy
# or a rotated secret takes effect on the next start. Only this job and `init` hold the
# root key.
#
#   aurora-api        originals and derived: read, write, delete (uploads, page images, deletion)
#   aurora-ocr        originals: read; derived: write
#   aurora-inference  derived and models: read
#   aurora-maintenance  originals and derived: list and delete, not read (retention)
#   aurora-backup     everything: list and read (only once `make backup-key` has run)
set -eu
: "${MINIO_ROOT_USER:?}" "${MINIO_ROOT_PASSWORD:?}"
# Through stdin: avoids URL-encoding issues on reserved password characters and hides secrets from ps.
export MC_CONFIG_DIR=/tmp/mc
printf '%s\n%s\n' "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" | mc alias set aurora https://minio:9000 >/dev/null

apply() {  # $1 = user, $2 = secret
    user=$1
    secret=$2
    if [ "${#secret}" -lt 16 ]; then
        echo "storage-users: the secret for $user must have >= 16 characters" >&2
        exit 1
    fi
    # The policies name the default buckets. The image has no sed.
    policy=$(cat "/setup/policies/$user.json")
    policy=${policy//:::aurora-originals/:::${AURORA_S3_BUCKET_ORIGINALS:-aurora-originals}}
    policy=${policy//:::aurora-derived/:::${AURORA_S3_BUCKET_DERIVED:-aurora-derived}}
    policy=${policy//:::aurora-models/:::${AURORA_S3_BUCKET_MODELS:-aurora-models}}
    printf '%s\n' "$policy" > /tmp/policy.json
    mc admin policy create aurora "$user" /tmp/policy.json >/dev/null
    # Through stdin: every process on the host can read a command's arguments.
    printf '%s\n%s\n' "$user" "$secret" | mc admin user add aurora >/dev/null
    # The image has no grep; attaching a policy twice is an error.
    case "$(mc admin user info aurora "$user" --json)" in
        *"\"policyName\":\"$user\""*) ;;
        *) mc admin policy attach aurora "$user" --user "$user" >/dev/null ;;
    esac
    echo "storage-users: $user ready"
}

apply aurora-api "${AURORA_API_S3_SECRET_KEY:?set AURORA_API_S3_SECRET_KEY in .env}"
apply aurora-ocr "${AURORA_OCR_S3_SECRET_KEY:?set AURORA_OCR_S3_SECRET_KEY in .env}"
apply aurora-inference "${AURORA_INFERENCE_S3_SECRET_KEY:?set AURORA_INFERENCE_S3_SECRET_KEY in .env}"
apply aurora-maintenance "${AURORA_MAINTENANCE_S3_SECRET_KEY:?set AURORA_MAINTENANCE_S3_SECRET_KEY in .env}"
if [ -n "${AURORA_BACKUP_S3_SECRET_KEY:-}" ]; then
    apply aurora-backup "$AURORA_BACKUP_S3_SECRET_KEY"
fi
