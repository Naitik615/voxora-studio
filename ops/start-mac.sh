#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
host=$(tailscale ip -4 | head -1)
[[ "$host" == 100.* ]] || { echo 'Connect Tailscale first.'; exit 1; }
if lsof -nP -iTCP:8001 -sTCP:LISTEN; then
    echo 'Port 8001 is busy. Stop the existing engine with Ctrl+C in its terminal first.'
    exit 1
fi
if ! .venv/bin/python -c 'from gateway.core.config import setting; raise SystemExit(not bool(setting("ENGINE_TOKEN")))'; then
    read -rsp 'Enter the ENGINE_TOKEN configured on the HP gateway: ' ENGINE_TOKEN
    echo
    [[ -n "$ENGINE_TOKEN" ]] || { echo 'A shared engine token is required for this network launch.'; exit 1; }
    export ENGINE_TOKEN
fi
echo "Set MAC_ENGINE_URL on the gateway to http://$host:8001 for this private Tailscale connection."
exec .venv/bin/python -m uvicorn engines.server:app --host "$host" --port 8001
