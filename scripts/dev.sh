#!/usr/bin/env bash
# Start the SYNC NOW API (and the built web app) on 0.0.0.0:8000, and print the LAN address for the phone.
#   scripts/dev.sh            PORT=8001 scripts/dev.sh            RELOAD=1 scripts/dev.sh (loses jobs on reload)
set -euo pipefail
cd "$(dirname "$0")/.."

PORT="${PORT:-8000}"
PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "No .venv here. Create it: uv venv --python 3.12 .venv && uv pip install --python $PY -r requirements.txt" >&2
  exit 1
fi
command -v ffmpeg >/dev/null || echo "warning: ffmpeg is not on PATH; renders will fail" >&2

lan_ips() {
  if command -v ipconfig >/dev/null 2>&1; then  # macOS: the default route's interface first
    iface="$(route -n get default 2>/dev/null | awk '/interface:/{print $2}' || true)"
    if [ -n "${iface:-}" ]; then ipconfig getifaddr "$iface" 2>/dev/null || true; fi
  fi
  if command -v ifconfig >/dev/null 2>&1; then
    ifconfig 2>/dev/null | awk '/inet / && $2 != "127.0.0.1" {print $2}' || true
  elif command -v hostname >/dev/null 2>&1; then
    hostname -I 2>/dev/null | tr ' ' '\n' || true
  fi
  return 0
}

echo "SYNC NOW"
echo "  laptop:  http://localhost:$PORT   (console: http://localhost:$PORT/console)"
# The phone address is the one the QR codes use (api/commerce/public_base.py: SYNC_NOW_PUBLIC_BASE when set in
# this shell, else this machine's LAN address; no packet is sent). The server also reads SYNC_NOW_PUBLIC_BASE
# from .env; GET /api/public-base says what it uses.
PHONE="$("$PY" -m api.commerce.public_base "$PORT" 2>/dev/null || true)"
case "$PHONE" in
  ""|http://localhost:*)
    lan_ips | awk 'NF && !seen[$0]++' | while read -r ip; do
      echo "  phone:   http://$ip:$PORT   (same Wi-Fi or hotspot)"
    done ;;
  *)
    echo "  phone:   $PHONE   (same Wi-Fi or hotspot; the QR codes point here)" ;;
esac
if [ ! -f web/dist/index.html ]; then
  echo "  note: web/dist is not built yet; / shows a plain message (pnpm build in web/)"
fi
echo "  health:  http://localhost:$PORT/api/health"
echo

ARGS=(-m uvicorn api.main:app --host 0.0.0.0 --port "$PORT")
if [ -n "${RELOAD:-}" ]; then
  ARGS+=(--reload --reload-dir api --reload-dir songbrain --reload-dir cutter --reload-dir sync)
fi
exec "$PY" "${ARGS[@]}"
