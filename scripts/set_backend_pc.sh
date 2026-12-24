#!/bin/bash
# Pi: point HMI at dev PC backend (Tailscale first — works across MDVR 192.168.31.x vs PC WiFi)
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CFG="$ROOT/data/backend.json"
TS_IP="${1:-100.90.128.80}"
LAN_IP="${2:-192.168.1.72}"
PORT="${3:-4002}"

mkdir -p "$ROOT/data"
cat > "$CFG" <<EOF
{
  "backendBaseUrl": "http://${TS_IP}:${PORT}",
  "backendFallbackUrls": [
    "http://${LAN_IP}:${PORT}"
  ],
  "_networkNote": "Primary Tailscale; fallback LAN. Test: curl -m 5 http://${TS_IP}:${PORT}/api/health",
  "canRequireResponse": false
}
EOF
echo "Wrote $CFG"
echo "  primary   http://${TS_IP}:${PORT}"
echo "  fallback  http://${LAN_IP}:${PORT}"
echo "Test from Pi:"
echo "  curl -m 5 http://${TS_IP}:${PORT}/api/health"