#!/bin/sh
# Run the board on this computer with made-up data, for looking at the screens.
# Debug mode: no passkeys or phone notifications (they need the real HTTPS address).
# Usage: tools/preview.sh [start|stop|reset]   (default start). Open http://localhost:8000
set -eu
APP="$(cd "$(dirname "$0")/.." && pwd)"
HOME_DIR="${FRIDGE_PREVIEW_DIR:-$HOME/.local/share/frigo-preview}"
DATA="$HOME_DIR/data"
PY="$HOME_DIR/venv/bin/python"
PID="$HOME_DIR/server.pid"
export FRIDGE_DEBUG=1 FRIDGE_DATA_DIR="$DATA"

stop() { if [ -f "$PID" ]; then kill "$(cat "$PID")" 2>/dev/null || true; rm -f "$PID"; echo "preview stopped"; fi; }

case "${1:-start}" in
  stop) stop; exit 0 ;;
  reset) stop; rm -rf "$DATA" ;;
  start) ;;
  *) echo "usage: tools/preview.sh [start|stop|reset]" >&2; exit 2 ;;
esac

stop
if [ ! -x "$PY" ]; then
  python3 -m venv "$HOME_DIR/venv"
  "$HOME_DIR/venv/bin/pip" install -q -r "$APP/requirements-dev.txt"
fi
mkdir -p "$DATA"
cd "$APP"
"$PY" manage.py init_secrets
"$PY" manage.py migrate --noinput -v 0
[ -f "$DATA/.demo" ] || { "$PY" tools/demo_data.py && touch "$DATA/.demo"; }
setsid "$PY" manage.py runserver 127.0.0.1:8000 > "$HOME_DIR/server.log" 2>&1 &
echo $! > "$PID"
echo "preview running: http://localhost:8000  (log: $HOME_DIR/server.log)"
