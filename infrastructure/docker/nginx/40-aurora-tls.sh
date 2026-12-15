#!/bin/sh
# Serve HTTPS when a certificate and key are mounted at /etc/nginx/tls, plain HTTP
# otherwise. Half a pair is an error: it would quietly serve plaintext.
set -eu
tls=/etc/nginx/tls
site=/tmp/aurora-nginx/site.conf
mkdir -p "$(dirname "$site")"
: > /tmp/aurora-nginx/hsts.conf
if [ -e "$tls/cert.pem" ] && [ -e "$tls/key.pem" ]; then
    port=${AURORA_HTTPS_PORT:-8443}
    case "$port" in *[!0-9]*|''|0*|??????*) port=99999 ;; esac
    [ "$port" -le 65535 ] || { echo "$0: AURORA_HTTPS_PORT must be a port number" >&2; exit 1; }
    if [ "$port" = 443 ]; then shown=; else shown=:$port; fi
    # Off unless set: a browser then refuses plain HTTP for this host name on every port, which on
    # localhost would cut off Grafana and everything else there.
    hsts=${AURORA_HSTS_SECONDS:-0}
    case "$hsts" in *[!0-9]*|'') echo "$0: AURORA_HSTS_SECONDS must be a number" >&2; exit 1 ;; esac
    if [ "$hsts" -gt 0 ]; then
        echo "add_header Strict-Transport-Security \"max-age=$hsts\" always;" > /tmp/aurora-nginx/hsts.conf
    fi
    cat > "$site" <<CONF
include /etc/nginx/aurora/https.conf;
server {
    listen 8080;
    server_name _;
    server_tokens off;
    # 308 keeps the method and body (301 turns a POST into a GET).
    return 308 https://\$host$shown\$request_uri;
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
