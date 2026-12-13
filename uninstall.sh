#!/usr/bin/env bash
# Reversible uninstaller and rollback tool for Omarchy GPU Manager.
set -euo pipefail

PLUGIN_ID="mohanx13.gpu-manager"
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"
PLUGIN_DEST="$XDG_CONFIG_HOME/omarchy/plugins/$PLUGIN_ID"
CLI_DEST="$HOME/.local/bin/omarchy-gpu-manager"
SHELL_JSON="$XDG_CONFIG_HOME/omarchy/shell.json"
CONFIG_DIR="$XDG_CONFIG_HOME/omarchy-gpu-manager"
STATE_DIR="$XDG_STATE_HOME/omarchy-gpu-manager"
CACHE_DIR="$XDG_CACHE_HOME/omarchy-gpu-manager"

PURGE=0
RESTORE_SHELL_BACKUP=0

usage() {
  cat <<'EOF'
Usage: ./uninstall.sh [options]

Options:
  --restore-backup   Restore the latest backed-up shell.json instead of surgically removing only our widget
  --purge            Also delete user config, state, backups, and cache directories
  -h, --help         Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --restore-backup) RESTORE_SHELL_BACKUP=1; shift ;;
    --purge) PURGE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

log() { printf '[omarchy-gpu-manager] %s\n' "$*"; }

# 1. Revert all managed per-application desktop entry overrides cleanly
if [[ -d "$PLUGIN_DEST/gpu_manager" ]]; then
  python3 - "$PLUGIN_DEST" <<'PY' || true
import sys
sys.path.insert(0, sys.argv[1])
from gpu_manager.apps import revert_all_managed_overrides
from gpu_manager.gaming import restore_after_gaming
from gpu_manager.system import SystemAdapter
reverted = revert_all_managed_overrides()
if reverted:
    print("[omarchy-gpu-manager] Reverted desktop overrides:", ", ".join(reverted))
restore_after_gaming(SystemAdapter(), notify=False)
PY
fi

# 2. Remove widget from Omarchy bar while preserving every other widget
if [[ $RESTORE_SHELL_BACKUP -eq 1 ]]; then
  LATEST_BAK="$(ls -1t "$STATE_DIR"/backups/*/shell.json 2>/dev/null | head -n 1 || true)"
  if [[ -n "$LATEST_BAK" && -f "$LATEST_BAK" ]]; then
    cp -p "$LATEST_BAK" "$SHELL_JSON"
    log "Restored $SHELL_JSON from $LATEST_BAK"
  fi
elif [[ -f "$SHELL_JSON" ]]; then
  python3 - "$SHELL_JSON" "$PLUGIN_ID" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
pid = sys.argv[2]
data = json.loads(p.read_text(encoding="utf-8"))
layout = data.get("bar", {}).get("layout", {})
changed = False
if isinstance(layout, dict):
    for section, items in layout.items():
        if isinstance(items, list):
            new_items = [w for w in items if not (isinstance(w, dict) and w.get("id") == pid)]
            if len(new_items) != len(items):
                layout[section] = new_items
                changed = True
if changed:
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
  log "Removed $PLUGIN_ID from $SHELL_JSON (other widgets preserved)"
fi

# 3. Remove installed plugin folder and CLI binary
if [[ -d "$PLUGIN_DEST" ]]; then
  rm -rf "$PLUGIN_DEST"
  log "Removed plugin directory $PLUGIN_DEST"
fi

if [[ -f "$CLI_DEST" || -L "$CLI_DEST" ]]; then
  rm -f "$CLI_DEST"
  log "Removed CLI $CLI_DEST"
fi

if [[ "${OMARCHY_GPU_MANAGER_OFFLINE:-0}" != "1" ]] && command -v omarchy-shell >/dev/null 2>&1; then
  omarchy-shell shell reloadPlugins >/dev/null 2>&1 || true
fi

if [[ $PURGE -eq 1 ]]; then
  rm -rf "$CONFIG_DIR" "$STATE_DIR" "$CACHE_DIR"
  log "Purged config, state, backups, and cache"
fi

log "Uninstall complete."
