#!/bin/sh
set -eu

cert_dir=/etc/letsencrypt-track-vote
webroot=/var/www/track-vote-acme
image=certbot/certbot:v5.10.0
certificate="$cert_dir/live/130.49.151.132/fullchain.pem"

certbot() {
    docker run --rm \
        --mount "type=bind,source=$cert_dir,target=/etc/letsencrypt" \
        --mount "type=bind,source=$webroot,target=$webroot" \
        "$image" "$@"
}

case "${1:-}" in
    issue)
        certbot certonly --non-interactive --agree-tos --register-unsafely-without-email \
            --required-profile shortlived --webroot --webroot-path "$webroot" \
            --ip-address 130.49.151.132 --keep-until-expiring
        ;;
    renew)
        previous=$(openssl x509 -in "$certificate" -noout -serial)
        certbot renew --non-interactive --quiet
        current=$(openssl x509 -in "$certificate" -noout -serial)
        if [ "$previous" != "$current" ]; then
            nginx -t
            systemctl reload nginx
        fi
        ;;
    dry-run)
        certbot renew --dry-run --non-interactive
        ;;
    *)
        printf '%s\n' 'Usage: acme.sh issue | renew | dry-run' >&2
        exit 2
        ;;
esac
