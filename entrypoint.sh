#!/bin/sh
set -eu
umask 077

# Settings refuse to load in production until secret_key exists, so the first run of
# init_secrets is the one place debug mode is on. Everything after runs in production mode.
FRIDGE_DEBUG=1 python manage.py init_secrets

case "${1:-web}" in
  web)
    python manage.py migrate --noinput
    exec gunicorn fridge.wsgi:application --bind "${FRIDGE_BIND:-127.0.0.1:8000}" --workers 2 --no-control-socket
    ;;
  ticker)
    exec python manage.py ticker
    ;;
  *)
    echo "usage: entrypoint.sh web|ticker" >&2
    exit 2
    ;;
esac
