#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8000}"

pause_on_error() {
  local code=$?
  if [ "$code" -ne 0 ] && [ -t 0 ]; then
    echo ""
    read -r -p "Process exited with code ${code}. Press Enter to close..." _
  fi
  exit "$code"
}
trap pause_on_error EXIT

port_in_use() {
  python3 -c "
import socket, sys
s = socket.socket()
s.settimeout(0.5)
res = s.connect_ex(('127.0.0.1', int(sys.argv[1])))
s.close()
sys.exit(0 if res == 0 else 1)
" "$1"
}

if port_in_use "$PORT"; then
  if curl -sf --max-time 2 "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "ML Lab Report Maker is already running at http://127.0.0.1:${PORT}"
    if [ -t 0 ]; then
      read -r -p "Press Enter to close..." _
    fi
    exit 0
  fi
  echo "Port ${PORT} is busy or unresponsive; searching for a free port..."
  ORIG_PORT="$PORT"
  while port_in_use "$PORT"; do
    PORT=$((PORT + 1))
    if [ "$PORT" -gt $((ORIG_PORT + 20)) ]; then
      echo "Could not find a free port near ${ORIG_PORT}."
      exit 1
    fi
  done
fi

echo "Starting ML Lab Report Maker at http://127.0.0.1:${PORT}"
echo "Keep this terminal open while using the app (Ctrl+C to stop)."
uv run uvicorn app.main:app --host 127.0.0.1 --port "${PORT}"
