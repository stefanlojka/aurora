#!/bin/sh
# AURORA's own certificate authority (CA) and a certificate for each server
# (docs/security/internal-tls.md). Runs on every `docker compose up`, before the servers: makes
# what is missing, and renews a certificate that has less than a year left. A server uses a
# renewed one from its next start.
#
#   /ca        the CA's key; only this job sees it
#   /public    the CA's certificate, for everybody
#   /servers   a folder for each server, readable only by it
#
# Runs as root with one right, to change a file's group (CAP_CHOWN), and without a network.
set -eu
umask 077
CA_DAYS=3650
SERVER_DAYS=730
RENEW_WITH_LESS_THAN=$((365 * 24 * 3600))  # seconds

# The CA is valid for these names only. Browsers may be told to trust it, and whoever got hold of
# its key could otherwise imitate any website to them.
PERMITTED="permitted;DNS:postgres,permitted;DNS:minio,permitted;DNS:api,permitted;DNS:web"
PERMITTED="$PERMITTED,permitted;DNS:localhost,permitted;IP:127.0.0.1/255.255.255.255"
PERMITTED="$PERMITTED,permitted;IP:::1/ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff"

new_key() { openssl genpkey -quiet -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$1"; }

if [ ! -s /ca/ca.key ] || [ ! -s /ca/ca.pem ]; then
    new_key /ca/ca.key
    openssl req -x509 -new -key /ca/ca.key -days "$CA_DAYS" -subj "/CN=AURORA internal CA" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -addext "nameConstraints=critical,$PERMITTED" -out /tmp/ca.pem
    cp /tmp/ca.pem /ca/ca.pem
    echo "certs: new CA"
fi
cp /ca/ca.pem /public/ca.pem.new
chmod 644 /public/ca.pem.new
mv /public/ca.pem.new /public/ca.pem
chmod 755 /public

good() {  # $1 = folder: key and certificate belong together, are from this CA and last long enough
    [ -s "$1/private.key" ] && [ -s "$1/public.crt" ] &&
        openssl verify -CAfile /ca/ca.pem "$1/public.crt" &&
        openssl x509 -in "$1/public.crt" -noout -checkend "$RENEW_WITH_LESS_THAN" &&
        [ "$(openssl x509 -in "$1/public.crt" -noout -pubkey)" = "$(openssl pkey -in "$1/private.key" -pubout)" ]
} >/dev/null 2>&1

server() {  # $1 = its name in docker-compose.yml, $2 = the group it runs as
    folder=/servers/$1
    if ! good "$folder"; then
        new_key /tmp/private.key
        openssl req -new -key /tmp/private.key -subj "/CN=$1" -out /tmp/request
        cat > /tmp/extensions <<EXTENSIONS
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid
subjectAltName=DNS:$1,DNS:localhost,IP:127.0.0.1,IP:::1
EXTENSIONS
        openssl x509 -req -in /tmp/request -CA /ca/ca.pem -CAkey /ca/ca.key -days "$SERVER_DAYS" \
            -extfile /tmp/extensions -out /tmp/public.crt 2>/dev/null
        # Write beside the target and rename atomically so a server never sees a half-written file.
        cp /tmp/private.key "$folder/private.key.new"
        cp /tmp/public.crt "$folder/public.crt.new"
        chgrp "$2" "$folder/private.key.new" "$folder/public.crt.new"
        chmod 640 "$folder/private.key.new" "$folder/public.crt.new"
        mv "$folder/private.key.new" "$folder/private.key"
        mv "$folder/public.crt.new" "$folder/public.crt"
        echo "certs: new certificate for $1"
    fi
    chgrp "$2" "$folder" "$folder/private.key" "$folder/public.crt"
    chmod 750 "$folder"
    chmod 640 "$folder/private.key" "$folder/public.crt"
}

server postgres 70
server minio 65532
server api 10001
server web 101
echo "certs: ready"
