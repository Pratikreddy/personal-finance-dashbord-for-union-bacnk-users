#!/bin/bash
# ============================================================
#  Union Bank Statement Service — Double-click to launch
# ============================================================
# Starts backend (FastAPI :8071) + UI (Streamlit :8072)
# then opens the app in Chrome.
# Close this terminal window to stop everything.
# ============================================================

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

VENV="$DIR/.venv311"
PYTHON="$VENV/bin/python"
PID_DIR="$DIR/.pids"
LOG_DIR="$DIR/logs"
API_PORT=8071
UI_PORT=8072

# ── colours ──────────────────────────────────────────────────
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

# ── helpers ──────────────────────────────────────────────────
log()  { echo -e "${GREEN}[start]${NC} $1"; }
warn() { echo -e "${YELLOW}[warn]${NC}  $1"; }
err()  { echo -e "${RED}[error]${NC} $1"; }

cleanup() {
    echo ""
    log "Shutting down..."
    # kill child processes
    if [ -f "$PID_DIR/api.pid" ]; then
        kill "$(cat "$PID_DIR/api.pid")" 2>/dev/null
        rm -f "$PID_DIR/api.pid"
    fi
    if [ -f "$PID_DIR/ui.pid" ]; then
        kill "$(cat "$PID_DIR/ui.pid")" 2>/dev/null
        rm -f "$PID_DIR/ui.pid"
    fi
    # kill any remaining children
    jobs -p | xargs kill 2>/dev/null
    log "Stopped."
    exit 0
}
trap cleanup SIGINT SIGTERM EXIT

wait_for_port() {
    local port=$1 name=$2 max=60 i=0
    while ! lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; do
        sleep 1
        i=$((i + 1))
        printf "\r  waiting for %s ... %ds" "$name" "$i"
        if [ $i -ge $max ]; then
            echo ""
            err "$name did not start on port $port after ${max}s"
            err "Check logs: $LOG_DIR/"
            return 1
        fi
    done
    echo ""
    log "$name is up on port $port"
    return 0
}

# ── pre-flight checks ───────────────────────────────────────
if [ ! -f "$PYTHON" ]; then
    err "Python venv not found at $VENV"
    err "Run:  python3.11 -m venv .venv311 && .venv311/bin/pip install -r requirements.txt"
    read -rp "Press Enter to close..."
    exit 1
fi

if [ ! -f "$DIR/.env" ]; then
    err ".env file missing. Copy .env.example → .env and fill in your keys."
    read -rp "Press Enter to close..."
    exit 1
fi

mkdir -p "$PID_DIR" "$LOG_DIR"

# ── kill stale processes on same ports ───────────────────────
for port in $API_PORT $UI_PORT; do
    pid=$(lsof -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null)
    if [ -n "$pid" ]; then
        warn "Port $port already in use (PID $pid) — killing it"
        kill "$pid" 2>/dev/null
        sleep 1
    fi
done

# ── start backend (using python -m to avoid shebang issues) ──
log "Starting FastAPI backend on :$API_PORT ..."
"$PYTHON" -m uvicorn backend.app:app \
    --host 0.0.0.0 \
    --port "$API_PORT" \
    --log-level info \
    > "$LOG_DIR/api.log" 2>&1 &
echo $! > "$PID_DIR/api.pid"

# ── start UI (using python -m to avoid shebang issues) ──────
log "Starting Streamlit UI on :$UI_PORT ..."
"$PYTHON" -m streamlit run ui/streamlit_app.py \
    --server.port "$UI_PORT" \
    --server.address 0.0.0.0 \
    --server.headless true \
    --browser.gatherUsageStats false \
    > "$LOG_DIR/ui.log" 2>&1 &
echo $! > "$PID_DIR/ui.pid"

# ── wait for both to be ready ────────────────────────────────
log "Waiting for services..."
wait_for_port $API_PORT "Backend API" || { read -rp "Press Enter to close..."; exit 1; }
wait_for_port $UI_PORT  "Streamlit UI" || { read -rp "Press Enter to close..."; exit 1; }

# ── open Chrome ──────────────────────────────────────────────
log "Opening Chrome..."
open -a "Google Chrome" "http://localhost:$UI_PORT"
sleep 1
open -a "Google Chrome" "http://localhost:$API_PORT/docs"

# ── running banner ───────────────────────────────────────────
echo ""
echo -e "${GREEN}════════════════════════════════════════════════${NC}"
echo -e "${GREEN}  Union Bank Service is running${NC}"
echo -e "${GREEN}════════════════════════════════════════════════${NC}"
echo ""
echo -e "  UI:   ${YELLOW}http://localhost:$UI_PORT${NC}"
echo -e "  API:  ${YELLOW}http://localhost:$API_PORT${NC}"
echo -e "  Docs: ${YELLOW}http://localhost:$API_PORT/docs${NC}"
echo ""
echo -e "  Logs: $LOG_DIR/api.log"
echo -e "        $LOG_DIR/ui.log"
echo ""
echo -e "  ${RED}Press Ctrl+C or close this window to stop.${NC}"
echo ""

# ── tail logs so the terminal stays alive + shows activity ───
tail -f "$LOG_DIR/api.log" "$LOG_DIR/ui.log" 2>/dev/null &
wait
