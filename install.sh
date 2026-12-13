#!/usr/bin/env bash
# Reversible, idempotent installer for Omarchy GPU Manager.
# Never modifies system bootloaders, Secure Boot, Hyprland GPU config, or global env vars.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="mohanx13.gpu-manager"
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
PLUGIN_DEST="$XDG_CONFIG_HOME/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
CLI_DEST="$BIN_DIR/omarchy-gpu-manager"
STATE_DIR="$XDG_STATE_HOME/omarchy-gpu-manager"
BACKUP_ROOT="$STATE_DIR/backups"
SHELL_JSON="$XDG_CONFIG_HOME/omarchy/shell.json"

DRY_RUN=0
SKIP_BAR=0
MODE="auto"

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Options:
  --mode auto|omarchy|waybar   Target bar backend (default: auto)
  --no-bar                     Install files and CLI without modifying bar layout
  --dry-run                    Print planned actions without writing files
  -h, --help                   Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --mode) MODE="${2:-auto}"; shift 2 ;;
    --no-bar) SKIP_BAR=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

log() { printf '[omarchy-gpu-manager] %s\n' "$*"; }
warn() { printf '[omarchy-gpu-manager] WARNING: %s\n' "$*" >&2; }

# 1. Validate required dependencies
if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required." >&2
  exit 1
fi

# 2. Check for conflicting GPU management tools (informational, never auto-removes)
for conflict in optimus-manager envycontrol bumblebeed bbswitch; do
  if command -v "$conflict" >/dev/null 2>&1; then
    warn "Potentially conflicting GPU tool detected: $conflict"
  fi
done

# 3. Detect desktop bar implementation
DETECTED_MODE="$MODE"
if [[ "$DETECTED_MODE" == "auto" ]]; then
  if command -v omarchy >/dev/null 2>&1 || [[ -f "$SHELL_JSON" ]] || [[ -d "${OMARCHY_PATH:-/usr/share/omarchy}/shell" ]]; then
    DETECTED_MODE="omarchy"
  elif command -v waybar >/dev/null 2>&1; then
    DETECTED_MODE="waybar"
  else
    DETECTED_MODE="omarchy"
  fi
fi
log "Target desktop bar mode: $DETECTED_MODE"

if [[ $DRY_RUN -eq 1 ]]; then
  log "[dry-run] Would back up affected configs to $BACKUP_ROOT"
  log "[dry-run] Would install plugin to $PLUGIN_DEST"
  log "[dry-run] Would install CLI to $CLI_DEST"
  [[ $SKIP_BAR -eq 0 ]] && log "[dry-run] Would add $PLUGIN_ID to the right bar section"
  exit 0
fi

# 4. Back up affected user configurations & record baseline GPU/power state
TS="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="$BACKUP_ROOT/$TS"
mkdir -p "$BACKUP_DIR" "$STATE_DIR"

if [[ -f "$SHELL_JSON" ]]; then
  cp -p "$SHELL_JSON" "$BACKUP_DIR/shell.json"
  log "Backed up $SHELL_JSON -> $BACKUP_DIR/shell.json"
fi

if [[ -f "$XDG_CONFIG_HOME/waybar/config.jsonc" ]]; then
  cp -p "$XDG_CONFIG_HOME/waybar/config.jsonc" "$BACKUP_DIR/waybar-config.jsonc"
fi

# Record original hardware GPU mode & power profile baseline (only once if not already saved)
BASELINE_FILE="$STATE_DIR/install-baseline.json"
if [[ ! -f "$BASELINE_FILE" ]]; then
  python3 - "$SCRIPT_DIR" "$BASELINE_FILE" <<'PY'
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from gpu_manager.system import SystemAdapter, query_power_profile, query_supergfx
adapter = SystemAdapter()
baseline = {
    "recorded_at": int(time.time()),
    "supergfx": query_supergfx(adapter),
    "power_profile": query_power_profile(adapter),
}
Path(sys.argv[2]).write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
PY
  log "Recorded original GPU/power baseline to $BASELINE_FILE"
fi

# 5. Copy plugin files cleanly (NO symlinks inside plugin dir — required by omarchy plugin validate)
STAGING="$(mktemp -d)"
trap 'rm -rf "$STAGING"' EXIT

mkdir -p "$STAGING/i18n" "$STAGING/gpu_manager" "$STAGING/config"
cp "$SCRIPT_DIR/manifest.json" "$STAGING/"
cp "$SCRIPT_DIR/Panel.qml" "$STAGING/"
cp "$SCRIPT_DIR/Service.qml" "$STAGING/"
cp "$SCRIPT_DIR/Model.js" "$STAGING/"
cp "$SCRIPT_DIR"/i18n/*.json "$STAGING/i18n/"
cp "$SCRIPT_DIR"/gpu_manager/*.py "$STAGING/gpu_manager/"
cp "$SCRIPT_DIR/config/default.json" "$STAGING/config/"

mkdir -p "$(dirname "$PLUGIN_DEST")"
rm -rf "$PLUGIN_DEST"
mv "$STAGING" "$PLUGIN_DEST"
log "Installed Omarchy shell plugin to $PLUGIN_DEST"

# 6. Validate plugin manifest if omarchy CLI is available
if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin validate "$PLUGIN_DEST"
  log "Plugin manifest validated cleanly with 'omarchy plugin validate'"
fi

# 7. Install companion CLI to ~/.local/bin/omarchy-gpu-manager
mkdir -p "$BIN_DIR"
cat > "$CLI_DEST" <<EOF
#!/usr/bin/env python3
import sys
sys.path.insert(0, "$PLUGIN_DEST")
from gpu_manager.cli import main
raise SystemExit(main())
EOF
chmod 0755 "$CLI_DEST"
log "Installed CLI to $CLI_DEST"

# 8. Enable widget on the right section of the existing bar without replacing config
if [[ $SKIP_BAR -eq 0 && "$DETECTED_MODE" == "omarchy" ]]; then
  BAR_UPDATED=0
  if [[ "${OMARCHY_GPU_MANAGER_OFFLINE:-0}" != "1" ]] && command -v omarchy >/dev/null 2>&1 && [[ -f "$SHELL_JSON" ]]; then
    # Reload plugins first so the running shell discovers the newly installed plugin
    if command -v omarchy-shell >/dev/null 2>&1; then
      omarchy-shell shell reloadPlugins >/dev/null 2>&1 || true
      sleep 0.4
    fi
    # Place beside system indicators (before omarchy.monitor if present, else right section)
    if grep -q '"omarchy.monitor"' "$SHELL_JSON" 2>/dev/null; then
      if omarchy bar put "$PLUGIN_ID" --before omarchy.monitor >/dev/null 2>&1 \
        || omarchy bar put "$PLUGIN_ID" --section right >/dev/null 2>&1; then
        BAR_UPDATED=1
      fi
    elif omarchy bar put "$PLUGIN_ID" --section right >/dev/null 2>&1; then
      BAR_UPDATED=1
    fi
    if [[ $BAR_UPDATED -eq 1 ]]; then
      log "Added $PLUGIN_ID to the right section of the Omarchy bar (preserving existing widgets)"
    fi
  fi
  if [[ $BAR_UPDATED -eq 0 && -f "$SHELL_JSON" ]]; then
    # Safe surgical JSON update preserving every existing widget and user customization
    python3 - "$SHELL_JSON" "$PLUGIN_ID" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
pid = sys.argv[2]
data = json.loads(p.read_text(encoding="utf-8"))
right = data.setdefault("bar", {}).setdefault("layout", {}).setdefault("right", [])
if not any(isinstance(w, dict) and w.get("id") == pid for w in right):
    idx = next((i for i, w in enumerate(right) if isinstance(w, dict) and w.get("id") == "omarchy.monitor"), len(right))
    right.insert(idx, {"id": pid})
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
    log "Updated $SHELL_JSON right bar section safely"
  fi
elif [[ "$DETECTED_MODE" == "waybar" ]]; then
  log "Waybar mode detected. Copy snippets from:"
  log "  - $SCRIPT_DIR/waybar/module.jsonc"
  log "  - $SCRIPT_DIR/waybar/style.css"
fi

log "Installation complete. Run 'omarchy-gpu-manager doctor' to verify your setup."
