#!/bin/bash
# Pi: point HMI at production (https://monitor.dynacleanindustries.com)
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CFG="$ROOT/data/backend.json"
URL="${1:-https://monitor.dynacleanindustries.com}"
URL="${URL%/}"

mkdir -p "$ROOT/data"
printf '%s\n' "{
  \"backendBaseUrl\": \"$URL\",
  \"canRequireResponse\": true,
  \"cameraAutoSave\": true
}" > "$CFG"
echo "Wrote $CFG → $URL"
echo "Test: curl -sS \"$URL/api/health\""
echo "Clips: curl -sS \"$URL/api/camera-videos?limit=5\"  (all channels continuous)"
