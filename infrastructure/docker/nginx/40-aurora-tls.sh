#!/bin/sh
# Serve HTTPS when a certificate and key are mounted at /etc/nginx/tls, plain HTTP
# otherwise. Half a pair is an error: it would quietly serve plaintext.
set -eu
tls=/etc/nginx/tls
site=/tmp/aurora-nginx/site.conf
mkdir -p "$(dirname "$site")"
if [ -e "$tls/cert.pem" ] && [ -e "$tls/key.pem" ]; then
    port=${AURORA_HTTPS_PORT:-8443}
    case "$port" in *[!0-9]*|'') echo "$0: AURORA_HTTPS_PORT must be a port number" >&2; exit 1 ;; esac
    cat > "$site" <<CONF
include /etc/nginx/aurora/https.conf;
server {
    listen 8080;
    server_name _;
    server_tokens off;
    # 308 keeps the method and body (301 turns a POST into a GET).
    return 308 https://\$host:$port\$request_uri;
}
CONF
    echo "$0: HTTPS on 8443 (published as $port); HTTP redirects to it"
elif [ -e "$tls/cert.pem" ] || [ -e "$tls/key.pem" ]; then
    echo "$0: $tls must hold both cert.pem and key.pem, or neither" >&2
    exit 1
else
    echo "include /etc/nginx/aurora/http.conf;" > "$site"
    echo "$0: no certificate in $tls: plain HTTP on 8080"
fi
