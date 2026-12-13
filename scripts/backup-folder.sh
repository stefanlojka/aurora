#!/usr/bin/env bash
# Print the full path of the backup folder and mark it, so that the backup service can tell it
# from the empty folder a container sees when a disk isn't connected (workers/backup/folder.py).
# Usage: scripts/backup-folder.sh [folder]      (default: AURORA_BACKUP_DIR in .env, otherwise backups/)
set -euo pipefail
cd "$(dirname "$0")/.."
folder=${1:-}
if [ -z "$folder" ]; then
    folder=$(sed -n 's/^AURORA_BACKUP_DIR=//p' .env 2>/dev/null | tail -1 |
        sed -E -e 's/^"(.*)"$/\1/' -e "s/^'(.*)'\$/\1/")  # without quotes around it
    case "$folder" in
        "") folder=$PWD/backups; mkdir -p -m 700 "$folder" ;;
        /*) ;;
        *) echo "AURORA_BACKUP_DIR in .env must be a full path, starting with /: $folder" >&2; exit 1 ;;
    esac
fi
# Any other folder must exist: creating it would hide that a disk isn't connected.
[ -d "$folder" ] || { echo "the backup folder doesn't exist: $folder" >&2; exit 1; }
folder=$(cd "$folder" && pwd)
[ -e "$folder/.aurora-backup-folder" ] || : > "$folder/.aurora-backup-folder" || {
    echo "can't write to the backup folder: $folder" >&2; exit 1; }
printf '%s\n' "$folder"
