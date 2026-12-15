#!/usr/bin/env sh
# Check the web image's two modes, hardened as in docker-compose.yml:
#   no certificate -> plain HTTP on 8080
#   certificate    -> HTTPS on 8443, HTTP 8080 redirects to it (308)
#   half a pair    -> the container refuses to start
# that a port or HSTS setting that is no number is refused, that each security header is sent once,
# that a flood of sign-ins is slowed down, that the scripts are sent compressed and the logs hold no search text.
# Usage: scripts/check-web-tls.sh [image]   (default aurora/web:local)
set -eu
image=${1:-aurora/web:local}
cd "$(dirname "$0")/.."
# Inside the repository (git-ignored): Docker hosts in a VM may not see the system temp dir.
work=$(mktemp -d "$PWD/infrastructure/tls/.check.XXXXXX")
name=aurora-web-tls-check-$$
cleanup() { docker rm -f "$name" >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

start() {  # $1 = directory mounted as /etc/nginx/tls
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" --read-only --tmpfs /tmp --cap-drop ALL \
        --security-opt no-new-privileges:true -e AURORA_HTTPS_PORT="${port:-18443}" \
        -e AURORA_HSTS_SECONDS="${hsts:-}" -v "$1:/etc/nginx/tls:ro" -p 127.0.0.1:18080:8080 -p 127.0.0.1:18443:8443 "$image" >/dev/null
    i=0
    until curl -s -o /dev/null http://127.0.0.1:18080/; do
        i=$((i + 1))
        if [ "$i" -gt 50 ]; then docker logs "$name"; echo "web did not start" >&2; exit 1; fi
        sleep 0.2
    done
}
once() {  # $1 = headers, $2 = what is asked for: each security header is there once
    for header in x-content-type-options x-frame-options referrer-policy permissions-policy content-security-policy; do
        count=$(echo "$1" | grep -ci "^$header:" || true)
        [ "$count" = 1 ] || fail "$2: $count times $header"
    done
}
refused() {  # $1 = AURORA_HTTPS_PORT, $2 = AURORA_HSTS_SECONDS, $3 = what the log says
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/pair:/etc/nginx/tls:ro" \
        -e AURORA_HTTPS_PORT="$1" -e AURORA_HSTS_SECONDS="$2" "$image" >/dev/null 2>&1 && fail "port '$1', HSTS '$2': started"
    docker logs "$name" 2>&1 | grep -q "$3" || fail "port '$1', HSTS '$2': no explanation in the log"
}
fail() { echo "FAIL: $*" >&2; docker logs "$name" >&2 || true; exit 1; }

mkdir "$work/none" "$work/pair" "$work/half"
chmod 755 "$work/none" "$work/pair" "$work/half"

start "$work/none"
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18080/)
[ "$code" = 200 ] || fail "no certificate: expected HTTP 200, got $code"
echo "ok: no certificate -> plain HTTP"

script=$(curl -s http://127.0.0.1:18080/ | grep -o '/assets/[^"]*\.js' | head -1)
[ -n "$script" ] || fail "the start page names no script"
plain=$(curl -s -o /dev/null -w '%{size_download}' "http://127.0.0.1:18080$script")
small=$(curl -s -o /dev/null -w '%{size_download}' -H 'Accept-Encoding: gzip' "http://127.0.0.1:18080$script")
[ "$small" -gt 0 ] && [ "$((small * 2))" -lt "$plain" ] || fail "scripts aren't compressed: $small of $plain bytes"
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18080/assets/from-before-an-update.js)
[ "$code" = 404 ] || fail "a missing script: expected 404, got $code"
for path in / "$script"; do
    once "$(curl -s -D - -o /dev/null "http://127.0.0.1:18080$path")" "$path"
done
echo "ok: scripts are compressed ($plain -> $small bytes), a missing one is a 404"

# There is no API here, so nginx writes these searches to its error log too.
curl -s -o /dev/null -H 'Content-Type: application/json' -d '{"q": "Invented Patient"}' \
    http://127.0.0.1:18080/api/v1/documents/search
curl -s -o /dev/null -H 'Referer: http://localhost/from?q=Invented-Referer' 'http://127.0.0.1:18080/a-page?q=Invented-Query'
headers=$(curl -s -D - -o /dev/null 'http://127.0.0.1:18080/signed-in?code=Invented-Code&state=Invented-State')
echo "$headers" | grep -qi '^referrer-policy: no-referrer' || fail "the pages' address may be passed on"
i=0
until docker logs "$name" 2>&1 | grep -q '"GET /a-page HTTP/1.1" 200 .* "http://localhost/from"'; do
    i=$((i + 1))
    [ "$i" -le 50 ] || fail "the access log doesn't show the request for /a-page as expected"
    sleep 0.1
done
docker logs "$name" 2>&1 | grep -q '"GET /signed-in HTTP/1.1" 200' || fail "the way back isn't in the access log"
docker logs "$name" 2>&1 | grep -q '"POST /api/v1/documents/search HTTP/1.1" 50' || fail "the search isn't in the access log"
docker logs "$name" 2>&1 | grep -q '\[error\].*POST /api/v1/documents/search' || fail "the search isn't in the error log"
docker logs "$name" 2>&1 | grep -qi invented && fail "a log holds what somebody typed"
echo "ok: the logs hold addresses without what somebody typed"

# There is no API here: what gets through waits for one until curl gives up, and counts as 000.
codes=$(i=0; while [ "$i" -lt 80 ]; do i=$((i + 1)); echo "url = http://127.0.0.1:18080/api/v1/auth/token"; echo "output = /dev/null"; done \
    | curl -s -X POST -m 3 --parallel-immediate -Z --parallel-max 80 -w '%{http_code}\n' -K - | sort | uniq -c | tr -s ' \n' ' ' || true)
echo "$codes" | grep -q ' 429 ' || fail "80 sign-ins at once weren't slowed down: $codes"
code=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:18080/api/v1/documents || true)
[ "$code" != 429 ] || fail "the limit for sign-ins reached other requests"
echo "ok: each security header once; a flood of sign-ins is slowed down (answers:$codes)"

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=localhost \
    -addext "subjectAltName=DNS:localhost" -keyout "$work/pair/key.pem" -out "$work/pair/cert.pem" 2>/dev/null
chmod 644 "$work/pair/key.pem"
start "$work/pair"
out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -X POST http://localhost:18080/api/v1/auth/token)
[ "$out" = "308 https://localhost:18443/api/v1/auth/token" ] || fail "certificate: HTTP gave '$out'"
headers=$(curl -s -D - -o /dev/null --cacert "$work/pair/cert.pem" https://localhost:18443/)
echo "$headers" | head -1 | grep -q " 200" || fail "certificate: HTTPS did not answer 200"
echo "$headers" | grep -qi '^content-security-policy:' || fail "certificate: HTTPS lost the security headers"
curl -s -o /dev/null --tlsv1.1 --tls-max 1.1 --cacert "$work/pair/cert.pem" https://localhost:18443/ \
    && fail "certificate: TLS 1.1 was accepted"
echo "$headers" | grep -qi '^strict-transport-security:' && fail "HSTS without being asked for"
once "$headers" "HTTPS"
weak=$(curl -s -o /dev/null -w '%{http_code}' --tls-max 1.2 --ciphers ECDHE-ECDSA-AES128-SHA --cacert "$work/pair/cert.pem" https://localhost:18443/ || true)
[ "$weak" = 000 ] || fail "certificate: a weak TLS 1.2 cipher was accepted"
echo "ok: certificate -> HTTPS with headers, TLS >= 1.2, HTTP redirects with 308"

port=443 hsts=3600
start "$work/pair"
out=$(curl -s -o /dev/null -w '%{redirect_url}' http://localhost:18080/documents)
[ "$out" = "https://localhost/documents" ] || fail "port 443: redirects to '$out'"
for path in / /assets/none.js; do
    curl -s -D - -o /dev/null --cacert "$work/pair/cert.pem" "https://localhost:18443$path" \
        | grep -qi '^strict-transport-security: max-age=3600' || fail "HSTS isn't sent for $path"
done
for wrong in 0 65536 99999999999999999999 '80;return'; do
    refused "$wrong" 0 "must be a port number"
done
refused 8443 '1; preload' "must be a number"
echo "ok: HSTS when asked for, no :443 in the redirect, wrong settings are refused"

cp "$work/pair/cert.pem" "$work/half/"
docker rm -f "$name" >/dev/null
docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/half:/etc/nginx/tls:ro" \
    "$image" >/dev/null 2>&1 && fail "half a pair: the container started"
docker logs "$name" 2>&1 | grep -q "both cert.pem and key.pem" || fail "half a pair: no explanation in the log"
echo "ok: half a pair -> refuses to start"
