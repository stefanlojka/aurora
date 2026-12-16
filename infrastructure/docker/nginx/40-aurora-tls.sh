#!/bin/sh
# Choose the certificate: the one mounted at /etc/nginx/tls if there is one, otherwise the one that
# the `certs` service made for localhost, in /tls. AURORA is never served without one.
set -eu
own=/etc/nginx/tls
site=/tmp/aurora-nginx/site.conf
mkdir -p "$(dirname "$site")"
: > /tmp/aurora-nginx/hsts.conf
if [ -e "$own/cert.pem" ] && [ -e "$own/key.pem" ]; then
    certificate=$own/cert.pem key=$own/key.pem
elif [ -e "$own/cert.pem" ] || [ -e "$own/key.pem" ]; then
    echo "$0: $own must hold both cert.pem and key.pem, or neither" >&2
    exit 1
elif [ -r /tls/public.crt ] && [ -r /tls/private.key ]; then
    certificate=/tls/public.crt key=/tls/private.key
else
    echo "$0: no certificate in $own or /tls" >&2
    exit 1
fi
cat > /tmp/aurora-nginx/certificate.conf <<CONF
ssl_certificate $certificate;
ssl_certificate_key $key;
CONF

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
    # Refused, not sent on: a program that follows a redirect would go on sending its password or
    # key unencrypted first, and nobody would notice.
    location /api/ {
        default_type text/plain;
        return 403 "The API answers only over HTTPS.\n";
    }
    location / {
        return 308 https://\$host$shown\$request_uri;
    }
}
CONF
echo "$0: HTTPS on 8443 (published as $port) with $certificate"
