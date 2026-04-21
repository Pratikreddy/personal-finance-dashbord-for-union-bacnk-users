#!/bin/bash
set -euo pipefail

PROJECT_ROOT="/Users/p/Desktop/main/statements/unionbank_service"
DEFAULT_HOST="127.0.0.1"
DEFAULT_PORT="$(python3 - <<'PY'
import json
from pathlib import Path

manifest_path = Path(r"/Users/p/Desktop/main/statements/unionbank_service") / "switchboard" / "node.manifest.json"
default_port = 8010
try:
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    value = payload.get("runtime_port", default_port)
    print(int(value))
except Exception:
    print(default_port)
PY
)"

echo "Switchboard Node"
echo "Project root: $PROJECT_ROOT"
printf "Port [$DEFAULT_PORT]: "
read -r PORT_INPUT
PORT="${PORT_INPUT:-$DEFAULT_PORT}"
printf "Host [$DEFAULT_HOST]: "
read -r HOST_INPUT
HOST="${HOST_INPUT:-$DEFAULT_HOST}"

switchboard node start --project-root "$PROJECT_ROOT" --host "$HOST" --port "$PORT"
switchboard node status --project-root "$PROJECT_ROOT" --port "$PORT"
echo "Logs: $PROJECT_ROOT/switchboard/runtime/node.log"
