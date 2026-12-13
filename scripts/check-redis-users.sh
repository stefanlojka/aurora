#!/usr/bin/env sh
# Check the per-service Redis users against the running stack: each can sign in, may use its
# own queues (docker-compose.yml) and nothing else, and Redis has refused no service a command.
# Commands are only tried out (ACL DRYRUN), so no queue changes.
# Passwords are read from .env and passed through the environment, never printed.
#
# Usage: scripts/check-redis-users.sh   (after `make up`)
set -eu
cd "$(dirname "$0")/.."
env_value() { grep "^$1=" .env | tail -1 | cut -d= -f2-; }
failures=0

report() {  # $1 = label, $2 = expected, $3 = got
    if [ "$2" = "$3" ]; then
        echo "ok    $1: $3"
    else
        echo "FAIL  $1: expected $2, got $3"
        failures=$((failures + 1))
    fi
}
expect() {  # $1 = allow|deny, $2 = label, $3 = service, rest = Redis command
    want=$1 label=$2 user=aurora-$3
    shift 3
    answer=$(docker compose exec -T redis redis-cli acl dryrun "$user" "$@" 2>&1) || true
    case "$answer" in
        OK) got=allow ;;
        "User $user has no permissions"*) got=deny ;;
        *) got=$answer ;;  # a mistake in this script, or no such user
    esac
    report "$label" "$want" "$got"
}
ping_as() {  # $1 = user, $2 = password
    REDISCLI_AUTH=$2 docker compose exec -T -e REDISCLI_AUTH redis redis-cli --user "$1" ping 2>&1 | tail -1
}

# A service that lacks a right fails without a visible error, so this is the first thing to look
# at when documents stop. Redis keeps the last 128 entries until it restarts. Failed sign-ins
# ("auth") are in the same log, but they aren't missing rights.
refused=$(docker compose exec -T redis redis-cli acl log | awk '
    previous == "reason" { reason = $0 }
    previous == "object" { object = $0 }
    previous == "username" && reason != "auth" { print "      " $0 ": " object }
    { previous = $0 }' | sort | uniq -c)
[ -z "$refused" ] || printf '%s\n' "$refused"
report "commands refused since Redis started" none "$([ -z "$refused" ] && echo none || echo some)"

for service in API OCR INFERENCE MAINTENANCE SCHEDULER; do
    user=aurora-$(echo "$service" | tr '[:upper:]' '[:lower:]')
    report "$user signs in" PONG "$(ping_as "$user" "$(env_value "AURORA_${service}_REDIS_PASSWORD")")"
done
case "$(docker compose exec -T redis env -u REDISCLI_AUTH redis-cli ping 2>&1)" in
    NOAUTH*) got=deny ;;
    *) got=allow ;;
esac
report "signing in without a password" deny "$got"

expect allow "api adds ocr jobs"                     api lpush ocr x
expect allow "api reads the length of inference"     api llen inference
expect allow "api reads the length of maintenance"   api llen maintenance
expect deny  "api adds inference jobs"               api lpush inference x
expect deny  "api adds maintenance jobs"             api lpush maintenance x
expect deny  "api takes ocr jobs"                    api brpop ocr 1
expect deny  "api reads ocr jobs"                    api lrange ocr 0 -1

expect allow "ocr takes its jobs"                    ocr brpop ocr 1
expect allow "ocr retries its jobs"                  ocr lpush ocr x
expect allow "ocr adds inference jobs"               ocr lpush inference x
expect deny  "ocr takes inference jobs"              ocr brpop inference 1
expect deny  "ocr reads inference jobs"              ocr lrange inference 0 -1
expect deny  "ocr adds maintenance jobs"             ocr lpush maintenance x

expect allow "inference takes its jobs"              inference brpop inference 1
expect allow "inference retries its jobs"            inference lpush inference x
expect deny  "inference adds ocr jobs"               inference lpush ocr x
expect deny  "inference takes ocr jobs"              inference brpop ocr 1
expect deny  "inference adds maintenance jobs"       inference lpush maintenance x

expect allow "maintenance takes its jobs"            maintenance brpop maintenance 1
expect allow "maintenance sends lost ocr jobs"       maintenance lpush ocr x
expect allow "maintenance sends lost inference jobs" maintenance lpush inference x
expect deny  "maintenance takes ocr jobs"            maintenance brpop ocr 1
expect deny  "maintenance takes inference jobs"      maintenance brpop inference 1

expect allow "scheduler adds maintenance jobs"       scheduler lpush maintenance x
expect deny  "scheduler adds ocr jobs"               scheduler lpush ocr x
expect deny  "scheduler adds inference jobs"         scheduler lpush inference x
expect deny  "scheduler takes maintenance jobs"      scheduler brpop maintenance 1

# A worker restores its own open messages, for example after a crash, but reaches no other's.
for service in ocr inference maintenance; do
    expect allow "$service restores its open messages" "$service" hget "aurora-worker-$service.unacked" x
    for other in ocr inference maintenance; do
        [ "$other" = "$service" ] ||
            expect deny "$service deletes $other's open messages" "$service" del "aurora-worker-$other.unacked"
    done
done

for service in api ocr inference maintenance scheduler; do
    expect deny "$service sends commands to workers" "$service" publish /0.celery.pidbox x
    expect deny "$service lists all keys"            "$service" scan 0
    expect deny "$service empties Redis"             "$service" flushall
    expect deny "$service changes the configuration" "$service" config set maxmemory 1
    expect deny "$service stops Redis"               "$service" shutdown
    expect deny "$service changes users"             "$service" acl setuser default nopass
    expect deny "$service watches all commands"      "$service" monitor
    expect deny "$service runs a script of its own"  "$service" eval "return 1" 0
done

if [ "$failures" -gt 0 ]; then
    echo "$failures check(s) failed" >&2
    exit 1
fi
echo "all Redis access checks passed"
