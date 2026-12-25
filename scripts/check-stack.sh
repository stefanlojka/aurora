#!/usr/bin/env sh
# A second, disposable copy of the whole stack, for tests that stop or kill services.
# It has its own compose project (aurora-check), volumes, image tags (:check), generated
# secrets and ports (a 1 in front: web 18080, API 18000), so it can run beside the normal
# stack and never touches it.
#
# Usage: scripts/check-stack.sh start [AURORA_SETTING=value ...]   build and start it from scratch
#        scripts/check-stack.sh compose <args>                     docker compose on it
#        scripts/check-stack.sh script <name> <args>               run its copy of scripts/<name> on it
#        scripts/check-stack.sh stop                               remove it with its data and images
#
# It runs a copy of the working tree in artifacts/check-stack, without git-ignored files: the
# `init` service reads the whole .env, which must not be the developer's.
set -eu
cd "$(dirname "$0")/.."
PROJECT=aurora-check
DIR=$PWD/artifacts/check-stack

# Settings come only from the copy's .env. Exported ones would win over it, and the test suite
# exports its own bucket names.
clean_env() {
    env -i PATH="$PATH" HOME="$HOME" DOCKER_HOST="${DOCKER_HOST:-}" \
        DOCKER_CONTEXT="${DOCKER_CONTEXT:-}" DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" "$@"
}

compose() {
    clean_env docker compose --project-name "$PROJECT" --project-directory "$DIR" \
        --file "$DIR/docker-compose.yml" --env-file "$DIR/.env" "$@"
}

copy() {
    rm -rf "$DIR"
    mkdir -p "$DIR"
    git ls-files --cached --others --exclude-standard | while IFS= read -r file; do
        [ ! -f "$file" ] || printf '%s\n' "$file"
    done | tar -cf - -T - | tar -xf - -C "$DIR"
    sed -E -e "s/^name: aurora\$/name: $PROJECT/" -e 's/^( *image: aurora\/.*):local$/\1:check/' \
        -e 's/"127\.0\.0\.1:([0-9]{4}):/"127.0.0.1:1\1:/g' \
        -e 's/AURORA_HTTPS_PORT:-8443/AURORA_HTTPS_PORT:-18443/g' \
        docker-compose.yml > "$DIR/docker-compose.yml"
    "$DIR/scripts/init-env.sh"
    # Later lines win over the ones copied from .env.example.
    for setting in "$@"; do printf '%s\n' "$setting" >> "$DIR/.env"; done
    # Refuse to go on if docker-compose.yml changed in a way the edits above don't cover.
    compose config --format json | python3 -c '
import json, sys
config = json.load(sys.stdin)
problems = [] if config["name"] == sys.argv[1] else ["project name"]
for name, service in config["services"].items():
    image = service.get("image", "")
    if image.startswith("aurora/") and not image.endswith(":check"):
        problems.append(f"image of {name}")
    if any(int(port["published"]) < 10000 for port in service.get("ports", [])):
        problems.append(f"ports of {name}")
if problems:
    sys.exit("not separate from the normal stack: " + ", ".join(problems))
' "$PROJECT"
}

remove() {
    if [ -f "$DIR/docker-compose.yml" ]; then
        compose --profile llm down --volumes --remove-orphans
    fi
    images=$(docker image ls --quiet --filter 'reference=aurora/*:check' | sort -u)
    # shellcheck disable=SC2086 # one argument per image
    [ -z "$images" ] || docker image rm --force $images >/dev/null
    rm -rf "$DIR"
}

command=${1:-}
[ $# -eq 0 ] || shift
case "$command" in
    start)
        copy "$@"
        compose --profile llm down --volumes --remove-orphans  # left over from an interrupted run
        compose up --detach --build --wait --wait-timeout 600
        ;;
    compose) compose "$@" ;;
    script)
        name=${1:?which script?}
        shift
        # From the copy's own folder: paths such as backups/... mean this stack's.
        cd "$DIR"
        # Scripts call plain `docker compose`: these settings keep it on this stack.
        clean_env COMPOSE_PROJECT_NAME="$PROJECT" COMPOSE_FILE="$DIR/docker-compose.yml" \
            "$DIR/scripts/$name" "$@"
        ;;
    stop) remove ;;
    *)
        sed -n '2,13s/^# \{0,1\}//p' "$0" >&2
        exit 64
        ;;
esac
