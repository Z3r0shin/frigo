#!/bin/sh
set -eu

case "${1:-web}" in
  web)
    python manage.py init_secrets
    python manage.py migrate --noinput
    exec gunicorn fridge.wsgi:application --bind 0.0.0.0:8000 --workers 2
    ;;
  ticker)
    exec python manage.py ticker
    ;;
  *)
    echo "usage: entrypoint.sh web|ticker" >&2
    exit 2
    ;;
esac
