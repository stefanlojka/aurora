#!/usr/bin/env sh
# Check the web image, hardened as in docker-compose.yml. It serves AURORA only over HTTPS:
#   with the certificate in infrastructure/tls, or else with the one of the `certs` service;
#   half a pair, or no certificate at all -> the container refuses to start;
#   HTTP on 8080 sends browsers to HTTPS (308) and refuses requests to the API;
# that it passes requests on only to the real API, that a port or HSTS setting that is no number is refused, that each security header is sent once,
# that a flood of sign-ins is slowed down, that the scripts are sent compressed and the logs hold no search text.
# Usage: scripts/check-web-tls.sh [image]   (default aurora/web:local)
set -eu
image=${1:-aurora/web:local}
cd "$(dirname "$0")/.."
# Inside the repository (git-ignored): Docker hosts in a VM may not see the system temp dir.
work=$(mktemp -d "$PWD/infrastructure/tls/.check.XXXXXX")
name=aurora-web-tls-check-$$
cleanup() {
    docker rm -f "$name" "$name-api" >/dev/null 2>&1 || true
    docker network rm "$name" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

pair() {  # $1 = folder, $2 = names, $3 and $4 = file names: a certificate that is its own authority
    mkdir "$1"
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1 -subj /CN=aurora-check \
        -addext "subjectAltName=$2" -keyout "$1/$4" -out "$1/$3" 2>/dev/null
    chmod 755 "$1"
    chmod 644 "$1/$3" "$1/$4"
}
start() {  # $1 = directory mounted as /etc/nginx/tls
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" --read-only --tmpfs /tmp --cap-drop ALL \
        --security-opt no-new-privileges:true -e AURORA_HTTPS_PORT="${port:-18443}" \
        -e AURORA_PUBLIC_HOST="${public_host:-localhost}" \
        -e AURORA_HSTS_SECONDS="${hsts:-}" -v "$1:/etc/nginx/tls:ro" -v "$work/made:/tls:ro" \
        -v "$work/api:/certs:ro" -p 127.0.0.1:18080:8080 -p 127.0.0.1:18443:8443 "$image" >/dev/null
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
refused() {  # $1 = AURORA_HTTPS_PORT, $2 = AURORA_HSTS_SECONDS, $3 = AURORA_PUBLIC_HOST, $4 = what the log says
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/pair:/etc/nginx/tls:ro" \
        -v "$work/api:/certs:ro" \
        -e AURORA_HTTPS_PORT="$1" -e AURORA_HSTS_SECONDS="$2" -e AURORA_PUBLIC_HOST="$3" "$image" \
        >/dev/null 2>&1 && fail "port '$1', HSTS '$2', host '$3': started"
    docker logs "$name" 2>&1 | grep -q "$4" || fail "port '$1', HSTS '$2', host '$3': no explanation in the log"
}
fail() { echo "FAIL: $*" >&2; docker logs "$name" >&2 || true; exit 1; }

mkdir "$work/none" "$work/half"
chmod 755 "$work/none" "$work/half"
pair "$work/pair" DNS:localhost cert.pem key.pem
pair "$work/made" DNS:localhost,IP:127.0.0.1 public.crt private.key
pair "$work/api" DNS:api ca.pem key.pem
pair "$work/stranger" DNS:api ca.pem key.pem
pair "$work/namesake" DNS:other ca.pem key.pem
web=https://127.0.0.1:18443
# Only the certificate made by `certs` fits the address and file that this curl insists on.
curl() { command curl --cacert "$work/made/public.crt" "$@"; }

start "$work/none"
code=$(curl -s -o /dev/null -w '%{http_code}' "$web/")
[ "$code" = 200 ] || fail "the certificate made by certs: expected 200, got $code"
echo "ok: no certificate of its own -> HTTPS with the one made by certs"

script=$(curl -s "$web/" | grep -o '/assets/[^"]*\.js' | head -1)
[ -n "$script" ] || fail "the start page names no script"
plain=$(curl -s -o /dev/null -w '%{size_download}' "$web$script")
small=$(curl -s -o /dev/null -w '%{size_download}' -H 'Accept-Encoding: gzip' "$web$script")
[ "$small" -gt 0 ] && [ "$((small * 2))" -lt "$plain" ] || fail "scripts aren't compressed: $small of $plain bytes"
code=$(curl -s -o /dev/null -w '%{http_code}' "$web/assets/from-before-an-update.js")
[ "$code" = 404 ] || fail "a missing script: expected 404, got $code"
for path in / "$script"; do
    once "$(curl -s -D - -o /dev/null "$web$path")" "$path"
done
echo "ok: scripts are compressed ($plain -> $small bytes), a missing one is a 404"

# There is no API here, so nginx writes these searches to its error log too.
curl -s -o /dev/null -H 'Content-Type: application/json' -d '{"q": "Invented Patient"}' \
    "$web/api/v1/documents/search"
curl -s -o /dev/null -H 'Referer: http://localhost/from?q=Invented-Referer' "$web/a-page?q=Invented-Query"
headers=$(curl -s -D - -o /dev/null "$web/signed-in?code=Invented-Code&state=Invented-State")
echo "$headers" | grep -qi '^referrer-policy: no-referrer' || fail "the pages' address may be passed on"
i=0
until docker logs "$name" 2>&1 | grep -q '"GET /a-page HTTP/2.0" 200 .* "http://localhost/from"'; do
    i=$((i + 1))
    [ "$i" -le 50 ] || fail "the access log doesn't show the request for /a-page as expected"
    sleep 0.1
done
docker logs "$name" 2>&1 | grep -q '"GET /signed-in HTTP/2.0" 200' || fail "the way back isn't in the access log"
docker logs "$name" 2>&1 | grep -q '"POST /api/v1/documents/search HTTP/2.0" 50' || fail "the search isn't in the access log"
docker logs "$name" 2>&1 | grep -q '\[error\].*POST /api/v1/documents/search' || fail "the search isn't in the error log"
docker logs "$name" 2>&1 | grep -qi invented && fail "a log holds what somebody typed"
echo "ok: the logs hold addresses without what somebody typed"

# There is no API here: what gets through waits for one until curl gives up, and counts as 000.
codes=$(i=0; while [ "$i" -lt 80 ]; do i=$((i + 1)); echo "url = $web/api/v1/auth/token"; echo "output = /dev/null"; done \
    | curl -s -X POST -m 3 --parallel-immediate -Z --parallel-max 80 -w '%{http_code}\n' -K - | sort | uniq -c | tr -s ' \n' ' ' || true)
echo "$codes" | grep -q ' 429 ' || fail "80 sign-ins at once weren't slowed down: $codes"
code=$(curl -s -m 3 -o /dev/null -w '%{http_code}' "$web/api/v1/documents" || true)
[ "$code" != 429 ] || fail "the limit for sign-ins reached other requests"
echo "ok: each security header once; a flood of sign-ins is slowed down (answers:$codes)"

unset -f curl
start "$work/pair"
out=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' 'http://localhost:18080/documents?page=2')
[ "$out" = "308 https://localhost:18443/documents?page=2" ] || fail "certificate: HTTP gave '$out'"
spoofed=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -H 'Host: evil.example' 'http://127.0.0.1:18080/documents')
[ "$spoofed" = "421 " ] || fail "spoofed Host header was redirected: '$spoofed'"
for path in /api/v1/auth/token /api/v1/integration/v1/results /api//v1/documents /x/../api/v1/documents; do
    out=$(curl -s --path-as-is -w '%{http_code}' -X POST -d '{}' "http://localhost:18080$path" | tr '\n' ' ')
    [ "$out" = "The API answers only over HTTPS. 403" ] || fail "the API over HTTP: $path gave '$out'"
done
headers=$(curl -s -D - -o /dev/null --cacert "$work/pair/cert.pem" https://localhost:18443/)
echo "$headers" | head -1 | grep -q " 200" || fail "certificate: HTTPS did not answer 200"
echo "$headers" | grep -qi '^content-security-policy:' || fail "certificate: HTTPS lost the security headers"
curl -s -o /dev/null --tlsv1.1 --tls-max 1.1 --cacert "$work/pair/cert.pem" https://localhost:18443/ \
    && fail "certificate: TLS 1.1 was accepted"
echo "$headers" | grep -qi '^strict-transport-security:' && fail "HSTS without being asked for"
once "$headers" "HTTPS"
weak=$(curl -s -o /dev/null -w '%{http_code}' --tls-max 1.2 --ciphers ECDHE-ECDSA-AES128-SHA --cacert "$work/pair/cert.pem" https://localhost:18443/ || true)
[ "$weak" = 000 ] || fail "certificate: a weak TLS 1.2 cipher was accepted"
echo "ok: certificate -> HTTPS with headers, TLS >= 1.2; HTTP redirects pages with 308 and refuses the API"

port=443 hsts=3600
start "$work/pair"
out=$(curl -s -o /dev/null -w '%{redirect_url}' http://localhost:18080/documents)
[ "$out" = "https://localhost/documents" ] || fail "port 443: redirects to '$out'"
for path in / /assets/none.js; do
    curl -s -D - -o /dev/null --cacert "$work/pair/cert.pem" "https://localhost:18443$path" \
        | grep -qi '^strict-transport-security: max-age=3600' || fail "HSTS isn't sent for $path"
done
for wrong in 0 65536 99999999999999999999 '80;return'; do
    refused "$wrong" 0 localhost "must be a port number"
done
refused 8443 '1; preload' localhost "must be a number"
for wrong_host in 'evil.example;return' '-bad' 'bad.' 'a..b'; do
    refused 8443 0 "$wrong_host" "must be a host name"
done
echo "ok: HSTS when asked for, no :443 in the redirect, wrong settings are refused"

cp "$work/pair/cert.pem" "$work/half/"
docker rm -f "$name" >/dev/null
docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/half:/etc/nginx/tls:ro" \
    -v "$work/made:/tls:ro" -v "$work/api:/certs:ro" "$image" >/dev/null 2>&1 && fail "half a pair: the container started"
docker logs "$name" 2>&1 | grep -q "both cert.pem and key.pem" || fail "half a pair: no explanation in the log"
echo "ok: half a pair -> refuses to start"

docker rm -f "$name" >/dev/null
docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL "$image" >/dev/null 2>&1 \
    && fail "no certificate at all: the container started"
docker logs "$name" 2>&1 | grep -q "no certificate in" || fail "no certificate at all: no explanation in the log"
echo "ok: no certificate at all -> refuses to start"

# The same image plays the API: first the real one, then one with a certificate from a stranger,
# one with a trusted certificate for another name, and one without encryption.
cat > "$work/api.conf" <<'CONF'
pid /tmp/nginx.pid;
events {}
http {
    client_body_temp_path /tmp/body; proxy_temp_path /tmp/proxy; fastcgi_temp_path /tmp/fastcgi;
    uwsgi_temp_path /tmp/uwsgi; scgi_temp_path /tmp/scgi;
    server { listen 8000 ssl; ssl_certificate /pair/ca.pem; ssl_certificate_key /pair/key.pem; return 200 real; }
}
CONF
sed 's/listen 8000 ssl;.*key.pem;/listen 8000;/' "$work/api.conf" > "$work/plain.conf"
chmod 644 "$work/api.conf" "$work/plain.conf"
answer() {  # $1 = the API's certificate, $2 = its configuration, $3 = what the web server trusts
    docker rm -f "$name" "$name-api" >/dev/null 2>&1 || true
    docker run -d --name "$name-api" --network "$name" --network-alias api --read-only --tmpfs /tmp --cap-drop ALL \
        -v "$work/$1:/pair:ro" -v "$work/$2:/api.conf:ro" --entrypoint nginx "$image" -c /api.conf -g 'daemon off;' >/dev/null
    docker run -d --name "$name" --network "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/none:/etc/nginx/tls:ro" \
        -v "$work/made:/tls:ro" -v "$work/$3:/certs:ro" -p 127.0.0.1:18443:8443 "$image" >/dev/null
    i=0
    until code=$(curl -s -o /dev/null -w '%{http_code}' --cacert "$work/made/public.crt" https://127.0.0.1:18443/api/v1/x); do
        i=$((i + 1))
        [ "$i" -le 50 ] || fail "web did not start"
        sleep 0.2
    done
    echo "$code"
}
docker network create "$name" >/dev/null
code=$(answer api api.conf api)
[ "$code" = 200 ] || fail "the real API: expected 200, got $code"
code=$(answer stranger api.conf api)
[ "$code" = 502 ] || fail "an API with a stranger's certificate: expected 502, got $code"
code=$(answer namesake api.conf namesake)
[ "$code" = 502 ] || fail "an API with a certificate for another name: expected 502, got $code"
code=$(answer api plain.conf api)
[ "$code" = 502 ] || fail "an API without encryption: expected 502, got $code"
echo "ok: requests go only to the real API, encrypted"
