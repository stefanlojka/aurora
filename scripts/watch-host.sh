#!/usr/bin/env bash
# Check that Docker, Web, Prometheus and Grafana run, and send an email when one of them has failed
# twice in a row, and another when all work again. AURORA's alert emails come from Grafana, and
# Prometheus does not scrape the web server, so nothing else reports these. Runs outside Docker,
# every 5 minutes as a cron job (docs/operations/runbook.md, "The host watch"). Uses the alert mail
# settings in .env; without ALERT_EMAIL_TO it only logs, to artifacts/host-watch/watch.log.
# Usage: scripts/watch-host.sh
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
umask 077
PATH=$PATH:/opt/homebrew/bin:/usr/local/bin  # cron's own has no Homebrew
LIMIT=10  # seconds for each check
folder=artifacts/host-watch
mkdir -p "$folder" || exit 1
state=$folder/state  # a line for each check: name, failures in a row, whether it was reported
lock=$folder/lock

# Serialize overlapping cron runs so state, message and watch.log are never corrupted.
acquire_lock() {
    if mkdir "$lock" 2>/dev/null; then
        printf '%s\n' "$$" > "$lock/pid"
        return 0
    fi
    local pid
    pid=$(cat "$lock/pid" 2>/dev/null || true)
    if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
        rm -rf "$lock"
        if mkdir "$lock" 2>/dev/null; then
            printf '%s\n' "$$" > "$lock/pid"
            return 0
        fi
    fi
    return 1
}
acquire_lock || exit 0
trap 'rm -rf "$lock"' EXIT

run_limited() {
    if command -v timeout >/dev/null 2>&1; then
        timeout "$LIMIT" "$@"
    else
        # macOS has no `timeout`; the alarm survives the exec and ends the command.
        perl -e 'alarm shift; exec @ARGV or exit 127' "$LIMIT" "$@"
    fi
}

works() {
    local web_port
    case "$1" in
        Docker) run_limited docker version ;;
        Web)
            web_port=$(setting AURORA_HTTPS_PORT)
            web_port=${web_port:-8443}
            if [ -r artifacts/internal-ca.pem ]; then
                curl -q --fail --silent --noproxy '*' --max-time "$LIMIT" \
                    --cacert artifacts/internal-ca.pem "https://127.0.0.1:${web_port}/"
            else
                curl -q --fail --silent --noproxy '*' --max-time "$LIMIT" \
                    --insecure "https://127.0.0.1:${web_port}/"
            fi
            ;;
        Prometheus) answers http://127.0.0.1:9090/-/ready ;;
        Grafana) answers http://127.0.0.1:3000/api/health ;;
    esac >/dev/null 2>&1
}

answers() { curl -q --fail --silent --noproxy '*' --max-time "$LIMIT" "$1"; }

# A value from .env, read as docker compose does: quotes and a comment after it don't belong to it.
setting() {
    local value
    value=$(sed -n "s/^$1=//p" .env 2>/dev/null | tail -1)
    case "$value" in
        "'"*) value=${value#?}; value=${value%%"'"*} ;;
        '"'*) value=${value#?}; value=${value%%'"'*} ;;
        *) value=$(printf '%s' "$value" | sed -E -e 's/(^|[[:space:]]+)#.*$//' -e 's/[[:space:]]+$//') ;;
    esac
    printf '%s' "$value"
}

option() { printf '%s = "%s"\n' "$1" "$(printf '%s' "$2" | sed 's/[\\"]/\\&/g')"; }

# send <subject> <text>: sets `email` to what the log says about it.
send() {
    local to from host user error
    to=$(setting ALERT_EMAIL_TO | tr ';,' '\n\n' | sed -E -e 's/^[[:space:]]+//' -e 's/[[:space:]]+$//' -e '/^$/d')
    from=$(setting ALERT_EMAIL_FROM)
    host=$(setting ALERT_SMTP_HOST)
    user=$(setting ALERT_SMTP_USER)
    if [ -z "$to" ] || [ -z "$host" ]; then
        email="no email: ALERT_EMAIL_TO or ALERT_SMTP_HOST isn't set in .env"
        return 1
    fi
    {
        echo "From: AURORA <$from>"
        echo "To: $(printf '%s\n' "$to" | paste -sd, - | sed 's/,/, /g')"
        echo "Subject: [AURORA] $1"
        echo "Date: $(LC_ALL=C date '+%a, %d %b %Y %H:%M:%S %z')"
        echo "Content-Type: text/plain; charset=utf-8"
        echo
        printf '%s\n' "$2"
    } > "$folder/message"
    # The password goes through standard input: other processes can see a command line.
    if error=$({
        option url "smtp://$host"
        option mail-from "$from"
        printf '%s\n' "$to" | while IFS= read -r address; do option mail-rcpt "$address"; done
        [ -z "$user" ] || option user "$user:$(setting ALERT_SMTP_PASSWORD)"
    } | curl -q --config - --ssl-reqd --crlf --silent --show-error --max-time 60 \
        --upload-file "$folder/message" 2>&1); then
        email="sent: $1"
    else
        email="NOT SENT, will try again: $(printf '%s' "$error" | tail -1)"
        return 1
    fi
}

results=""  # for the log
lines=""    # for the email
new=""      # failed twice in a row and not reported yet
failing=""
was_reported=""
checks=""   # the new state
for name in Docker Web Prometheus Grafana; do
    failures=0
    reported=no
    while read -r known count sent; do
        if [ "$known" = "$name" ]; then failures=$count; reported=${sent:-no}; fi
    done < <(cat "$state" 2>/dev/null)
    case "$failures" in ""|*[!0-9]*) failures=0 ;; esac  # a damaged file must not stop the watch
    if works "$name"; then
        failures=0
        results="$results $name=ok"
    else
        failures=$((failures + 1))
        results="$results $name=failed($failures)"
        failing=yes
        lines="$lines- $name doesn't answer"$'\n'
        if [ "$failures" -ge 2 ] && [ "$reported" != yes ]; then new=yes; fi
    fi
    [ "$reported" != yes ] || was_reported=yes
    checks="$checks$name $failures $reported"$'\n'
done

# An email that can't be sent stays due, so the next run tries again.
email=""
if [ -n "$new" ]; then
    if send "Problem: the monitoring doesn't work" "$lines
While this lasts, AURORA can't send its own alerts. If Docker doesn't answer, AURORA itself is down too.
What to do: docs/operations/runbook.md, \"The host watch\"."; then
        checks=$(printf '%s' "$checks" | awk '{ print $1, $2, ($2 >= 2 ? "yes" : $3) }')
    fi
elif [ -n "$was_reported" ] && [ -z "$failing" ]; then
    if send "Solved: the monitoring works again" "Docker, Web, Prometheus and Grafana answer again."; then
        checks=$(printf '%s' "$checks" | awk '{ print $1, $2, "no" }')
    fi
fi
printf '%s\n' "$checks" | sed '/^$/d' > "$state.new" && mv "$state.new" "$state"

line="$(date -u +%Y-%m-%dT%H:%M:%SZ)$results${email:+ | $email}"
echo "$line"
{ tail -n 2015 "$folder/watch.log" 2>/dev/null; echo "$line"; } > "$folder/watch.log.new" &&  # a week
    mv "$folder/watch.log.new" "$folder/watch.log"
