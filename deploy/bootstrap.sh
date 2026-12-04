#!/bin/sh
# Generate the secrets and the local certificate once, inside a private directory.
set -eu
cd "$(dirname "$0")/.."
dest=${TRACK_VOTE_SECRETS_DIR:-deploy/.secrets}
umask 077
mkdir "$dest" || {
    printf 'Cannot create %s. Existing credentials were left intact.\n' "$dest" >&2
    exit 1
}
trap 'rm -f "$dest/admin_password" "$dest/db_owner_password" "$dest/db_app_password" "$dest/tls.crt" "$dest/tls.key"; rmdir "$dest"' EXIT
trap 'exit 1' HUP INT TERM
for secret in admin_password db_owner_password db_app_password; do
    openssl rand -hex 32 > "$dest/$secret"
done
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 90 -subj '/CN=localhost' \
    -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
    -keyout "$dest/tls.key" -out "$dest/tls.crt"
# Compose mounts each file read-only for a distinct container UID.
# Mode 0700 on the parent prevents other host users from traversing it.
chmod 644 "$dest/admin_password" "$dest/db_owner_password" "$dest/db_app_password" \
    "$dest/tls.crt" "$dest/tls.key"
trap - EXIT HUP INT TERM
printf 'Deployment secrets created in %s\n' "$dest"
