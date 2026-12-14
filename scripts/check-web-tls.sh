#!/usr/bin/env sh
# Check the web image's two modes, hardened as in docker-compose.yml:
#   no certificate -> plain HTTP on 8080
#   certificate    -> HTTPS on 8443, HTTP 8080 redirects to it (308)
#   half a pair    -> the container refuses to start
# and that the scripts are sent compressed and the logs hold no search text.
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
        --security-opt no-new-privileges:true -e AURORA_HTTPS_PORT=18443 \
        -v "$1:/etc/nginx/tls:ro" -p 127.0.0.1:18080:8080 -p 127.0.0.1:18443:8443 "$image" >/dev/null
    i=0
    until curl -s -o /dev/null http://127.0.0.1:18080/; do
        i=$((i + 1))
        if [ "$i" -gt 50 ]; then docker logs "$name"; echo "web did not start" >&2; exit 1; fi
        sleep 0.2
    done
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
echo "ok: certificate -> HTTPS with headers, TLS >= 1.2, HTTP redirects with 308"

cp "$work/pair/cert.pem" "$work/half/"
docker rm -f "$name" >/dev/null
docker run --name "$name" --read-only --tmpfs /tmp --cap-drop ALL -v "$work/half:/etc/nginx/tls:ro" \
    "$image" >/dev/null 2>&1 && fail "half a pair: the container started"
docker logs "$name" 2>&1 | grep -q "both cert.pem and key.pem" || fail "half a pair: no explanation in the log"
echo "ok: half a pair -> refuses to start"
