#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="${PYTHON:-$ROOT_DIR/.venv311/bin/python}"
API_HOST="${API_HOST:-0.0.0.0}"
API_PORT="${API_PORT:-8071}"
UI_HOST="${UI_HOST:-0.0.0.0}"
UI_PORT="${UI_PORT:-8072}"

mkdir -p "$ROOT_DIR/logs" "$ROOT_DIR/.pids"

stop_pid() {
  local pid_file="$1"
  if [[ -f "$pid_file" ]]; then
    local pid
    pid="$(cat "$pid_file")"
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
    rm -f "$pid_file"
  fi
}

stop_pid "$ROOT_DIR/.pids/api.pid"
stop_pid "$ROOT_DIR/.pids/ui.pid"

cd "$ROOT_DIR"

nohup "$PYTHON" -m uvicorn backend.app:app \
  --host "$API_HOST" \
  --port "$API_PORT" \
  --reload \
  > "$ROOT_DIR/logs/api.log" 2>&1 &
echo "$!" > "$ROOT_DIR/.pids/api.pid"

nohup "$PYTHON" -m streamlit run ui/streamlit_app.py \
  --server.address "$UI_HOST" \
  --server.port "$UI_PORT" \
  --server.headless true \
  --browser.gatherUsageStats false \
  > "$ROOT_DIR/logs/ui.log" 2>&1 &
echo "$!" > "$ROOT_DIR/.pids/ui.pid"

echo "API: http://localhost:$API_PORT"
echo "UI:  http://localhost:$UI_PORT"
