#!/usr/bin/env bash
# Safe Waybar status wrapper with optional signal refresh helper
set -euo pipefail

if [[ "${1:-}" == "--refresh" ]]; then
  pkill -RTMIN+9 waybar 2>/dev/null || true
  exit 0
fi

exec omarchy-gpu-manager status --waybar
