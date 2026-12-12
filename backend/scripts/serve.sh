#!/usr/bin/env bash
# Laptop server for phone testing: hot-reloads on any change under backend/app,
# and comes back by itself if it ever crashes. Run from anywhere:
#   bash backend/scripts/serve.sh            (STATIC_DIR optional, defaults to web/dist)
# Logs: $LOG (default: $TEMP/asha-server.log)
cd "$(dirname "$0")/.." || exit 1
set -a; . <(tr -d '\r' < ../.env); set +a
export STATIC_DIR="${STATIC_DIR:-$(pwd)/../web/dist}"
PORT="${PORT:-3700}"
LOG="${LOG:-${TEMP:-/tmp}/asha-server.log}"
while true; do
  echo "[serve] starting on $PORT $(date)" >> "$LOG"
  python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" \
    --reload --reload-dir app --reload-include '*.json' >> "$LOG" 2>&1
  echo "[serve] exited ($?), restarting in 2s" >> "$LOG"
  sleep 2
done
