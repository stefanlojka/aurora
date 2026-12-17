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
public_host=${AURORA_PUBLIC_HOST:-localhost}
case "$public_host" in
    ''|*[!A-Za-z0-9.-]*|-*|*-|.*|*.|*..*)
        echo "$0: AURORA_PUBLIC_HOST must be a host name" >&2
        exit 1
        ;;
esac
if [ "$public_host" = localhost ]; then
    allowed_hosts="localhost 127.0.0.1"
else
    allowed_hosts="$public_host"
fi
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
    server_name $allowed_hosts;
    server_tokens off;
    # Refused, not sent on: a program that follows a redirect would go on sending its password or
    # key unencrypted first, and nobody would notice.
    location /api/ {
        default_type text/plain;
        return 403 "The API answers only over HTTPS.\n";
    }
    location / {
        # Canonical host, never the untrusted Host header, because 308 is cached permanently.
        return 308 https://$public_host$shown\$request_uri;
    }
}
server {
    listen 8080 default_server;
    server_name _;
    server_tokens off;
    location /api/ {
        default_type text/plain;
        return 403 "The API answers only over HTTPS.\n";
    }
    location / {
        default_type text/plain;
        return 421 "Misdirected Request\n";
    }
}
CONF
echo "$0: HTTPS on 8443 (published as https://$public_host$shown) with $certificate"
