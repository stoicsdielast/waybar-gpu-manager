"""Application discovery and safe, reversible user-level .desktop GPU preference overrides.

Design invariants:
- Never modify system desktop entries (/usr/share/applications, /var/lib/flatpak/...).
- Only create or update user-level overrides in ~/.local/share/applications/.
- Preserve all existing keys, groups ([Desktop Action ...]), comments, icons, arguments,
  and freedesktop field codes (%u, %U, %f, %F, %i, %c, %k).
- Back up any pre-existing user-level override before modifying it, and cleanly revert
  when set back to "default" or on uninstall.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Any

from .config import get_paths, load_config, load_state, sanitize_text, save_config, save_state

MANAGED_MARKER = "# Managed-By: omarchy-gpu-manager"

NVIDIA_ENV_VARS: dict[str, str] = {
    "__NV_PRIME_RENDER_OFFLOAD": "1",
    "__NV_PRIME_RENDER_OFFLOAD_PROVIDER": "NVIDIA-G0",
    "__GLX_VENDOR_LIBRARY_NAME": "nvidia",
    "__VK_LAYER_NV_optimus": "NVIDIA_only",
}

IGPU_ENV_VARS: dict[str, str] = {
    "__NV_PRIME_RENDER_OFFLOAD": "0",
    "DRI_PRIME": "0",
}

ALL_GPU_ENV_KEYS = set(NVIDIA_ENV_VARS.keys()) | set(IGPU_ENV_VARS.keys()) | {
    "VK_ICD_FILENAMES",
    "VK_DRIVER_FILES",
}

CURATED_APP_PATTERNS: list[tuple[str, str]] = [
    (r"epic[-_ ]?games", "Epic Games Launcher"),
    (r"fortnite", "Fortnite"),
    (r"(^|\s)steam(\.desktop)?(\s|$)", "Steam"),
    (r"heroic", "Heroic Games Launcher"),
    (r"lutris", "Lutris"),
    (r"bottles", "Bottles"),
    (r"blender", "Blender"),
    (r"obsproject|obs[-_ ]?studio", "OBS Studio"),
    (r"prism|minecraft", "Minecraft / Prism"),
    (r"davinci|resolve", "DaVinci Resolve"),
    (r"godot", "Godot Engine"),
    (r"kdenlive", "Kdenlive"),
    (r"gimp", "GIMP"),
    (r"krita", "Krita"),
    (r"darktable", "Darktable"),
    (r"wine", "Wine"),
]

GPU_INTENSIVE_CATEGORIES = {"Game", "3DGraphics", "Video", "AudioVideo", "Graphics"}

DEFAULT_DESKTOP_SEARCH_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path("/var/lib/flatpak/exports/share/applications"),
)


def get_desktop_search_dirs(home: Path | None = None) -> list[Path]:
    paths = get_paths(home)
    user_dirs = [
        paths["apps_dir"],
        paths["home"] / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
    ]
    return user_dirs + list(DEFAULT_DESKTOP_SEARCH_DIRS)


def parse_desktop_entry(path: Path) -> dict[str, Any] | None:
    """Parse essential metadata from the [Desktop Entry] section of a .desktop file."""
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    in_main = False
    fields: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_main = line == "[Desktop Entry]"
            continue
        if in_main and "=" in line:
            key, val = line.split("=", 1)
            key = key.strip()
            if key not in fields:
                fields[key] = val.strip()

    if fields.get("Type") != "Application":
        return None
    if fields.get("NoDisplay", "").lower() == "true":
        return None
    if fields.get("Hidden", "").lower() == "true":
        return None
    if not fields.get("Name") or not fields.get("Exec"):
        return None

    categories = {c.strip() for c in fields.get("Categories", "").split(";") if c.strip()}
    return {
        "desktop_id": path.name,
        "path": str(path),
        "name": sanitize_text(fields.get("Name", ""), max_len=80),
        "comment": sanitize_text(fields.get("Comment", ""), max_len=140),
        "exec": fields.get("Exec", ""),
        "icon": sanitize_text(fields.get("Icon", ""), max_len=120),
        "categories": sorted(categories),
        "wm_class": sanitize_text(fields.get("StartupWMClass", ""), max_len=80),
        "is_managed": MANAGED_MARKER in content,
    }


def _is_relevant_gpu_app(entry: dict[str, Any]) -> tuple[bool, int]:
    """Return (is_relevant, sort_priority). Lower priority appears earlier."""
    desktop_id = entry["desktop_id"].lower()
    name = entry["name"].lower()
    haystack = f"{desktop_id} {name}"

    # Skip noisy wine file-extension handlers
    if desktop_id.startswith("wine-extension-"):
        return False, 999

    for idx, (pattern, _) in enumerate(CURATED_APP_PATTERNS):
        if re.search(pattern, haystack, re.I):
            return True, idx

    cats = set(entry.get("categories", []))
    if "Game" in cats:
        return True, 50
    if cats & {"3DGraphics", "Video"}:
        return True, 70
    return False, 999


def discover_applications(
    home: Path | None = None,
    search_dirs: list[Path] | None = None,
    include_all: bool = False,
) -> list[dict[str, Any]]:
    """Discover installed games and GPU-intensive applications along with current preferences."""
    cfg = load_config(home)
    prefs: dict[str, str] = cfg.get("app_preferences", {})
    dirs = search_dirs if search_dirs is not None else get_desktop_search_dirs(home)
    paths = get_paths(home)
    user_apps_dir = paths["apps_dir"]

    seen: dict[str, dict[str, Any]] = {}
    system_paths: dict[str, str] = {}

    # Scan system dirs first to record original system desktop paths, then user dirs
    for d in reversed(dirs):
        if not d.is_dir():
            continue
        for desktop_file in sorted(d.glob("*.desktop")):
            entry = parse_desktop_entry(desktop_file)
            if not entry:
                continue
            did = entry["desktop_id"]
            if d != user_apps_dir:
                system_paths[did] = str(desktop_file)
            seen[did] = entry

    results: list[tuple[int, str, dict[str, Any]]] = []
    for did, entry in seen.items():
        relevant, priority = _is_relevant_gpu_app(entry)
        pref = prefs.get(did, "default")
        if not include_all and not relevant and pref == "default":
            continue
        if pref not in ("default", "igpu", "nvidia"):
            pref = "default"
        user_override_path = user_apps_dir / did
        item = {
            "desktop_id": did,
            "name": entry["name"],
            "comment": entry["comment"],
            "exec": entry["exec"],
            "icon": entry["icon"],
            "categories": entry["categories"],
            "preference": pref,
            "has_user_override": user_override_path.is_file(),
            "is_managed_override": entry["is_managed"],
            "source_path": system_paths.get(did, entry["path"]),
            "active_path": entry["path"],
        }
        results.append((priority, entry["name"].lower(), item))

    results.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in results]


def strip_gpu_env_prefix(exec_value: str) -> str:
    """Remove any previously injected GPU env wrapper from a Desktop Entry Exec= string."""
    try:
        tokens = shlex.split(exec_value)
    except ValueError:
        return exec_value.strip()

    if not tokens:
        return ""

    idx = 0
    if tokens[0] in ("prime-run", "/usr/bin/prime-run"):
        idx = 1
    elif tokens[0] in ("env", "/usr/bin/env"):
        scan = 1
        found_gpu_key = False
        while scan < len(tokens) and "=" in tokens[scan] and not tokens[scan].startswith("-"):
            k, _ = tokens[scan].split("=", 1)
            if k in ALL_GPU_ENV_KEYS:
                found_gpu_key = True
                scan += 1
            else:
                break
        if found_gpu_key:
            # Keep non-GPU env vars if there were any, otherwise drop `env`
            idx = scan
            remaining_env = []
            while idx < len(tokens) and "=" in tokens[idx] and not tokens[idx].startswith("-"):
                k, _ = tokens[idx].split("=", 1)
                if k in ALL_GPU_ENV_KEYS:
                    idx += 1
                else:
                    remaining_env.append(tokens[idx])
                    idx += 1
            cleaned = (["env"] + remaining_env if remaining_env else []) + tokens[idx:]
            return " ".join(_quote_desktop_token(t) for t in cleaned)
        return exec_value.strip()

    if idx > 0:
        return " ".join(_quote_desktop_token(t) for t in tokens[idx:])
    return exec_value.strip()


def _quote_desktop_token(token: str) -> str:
    """Quote a token cleanly for Desktop Entry Exec= while keeping field codes unquoted."""
    if re.fullmatch(r"%[a-zA-Z]", token):
        return token
    if re.fullmatch(r"[A-Za-z0-9_./:@%+=-]+", token):
        return token
    escaped = token.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def build_exec_for_preference(original_exec: str, preference: str) -> str:
    """Wrap a Desktop Entry Exec= command with the requested GPU preference."""
    base = strip_gpu_env_prefix(original_exec)
    if not base or preference == "default":
        return base

    env_map = NVIDIA_ENV_VARS if preference == "nvidia" else IGPU_ENV_VARS if preference == "igpu" else {}
    if not env_map:
        return base

    assignments = [f"{k}={v}" for k, v in env_map.items()]
    return f"env {' '.join(assignments)} {base}"


def transform_desktop_content(content: str, preference: str) -> str:
    """Rewrite Exec= lines across [Desktop Entry] and [Desktop Action *] preserving everything else."""
    lines = content.splitlines()
    out: list[str] = []
    in_exec_group = False
    has_marker = any(line.strip() == MANAGED_MARKER for line in lines)

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_exec_group = stripped == "[Desktop Entry]" or stripped.startswith("[Desktop Action ")
            out.append(line)
            continue

        if in_exec_group and stripped.startswith("Exec="):
            prefix, val = line.split("=", 1)
            new_exec = build_exec_for_preference(val.strip(), preference)
            out.append(f"{prefix}={new_exec}")
            continue

        out.append(line)

    if preference != "default" and not has_marker:
        out.insert(0, MANAGED_MARKER)

    return "\n".join(out) + "\n"


def _find_source_desktop(desktop_id: str, search_dirs: list[Path], user_apps_dir: Path) -> Path | None:
    # Prefer system desktop file as clean base if available
    for d in search_dirs:
        if d == user_apps_dir:
            continue
        candidate = d / desktop_id
        if candidate.is_file():
            return candidate
    user_candidate = user_apps_dir / desktop_id
    return user_candidate if user_candidate.is_file() else None


def set_app_preference(
    desktop_id: str,
    preference: str,
    home: Path | None = None,
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Persist a per-app GPU preference and create/update/revert user-level .desktop override."""
    pref = preference.strip().lower()
    if pref not in ("default", "igpu", "nvidia"):
        return {"ok": False, "error": f"Invalid preference '{preference}'. Use default, igpu, or nvidia."}

    # Normalize desktop_id safely (prevent path traversal)
    safe_id = Path(desktop_id).name
    if not safe_id.endswith(".desktop"):
        safe_id = f"{safe_id}.desktop"

    paths = get_paths(home)
    user_apps_dir = paths["apps_dir"]
    dirs = search_dirs if search_dirs is not None else get_desktop_search_dirs(home)
    source = _find_source_desktop(safe_id, dirs, user_apps_dir)

    cfg = load_config(home)
    state = load_state(home)
    managed = state.get("managed_desktop_overrides", {})
    if not isinstance(managed, dict):
        managed = {}

    user_target = user_apps_dir / safe_id
    backup_dir = paths["backup_dir"] / "desktop-entries"

    if pref == "default":
        cfg["app_preferences"].pop(safe_id, None)
        save_config(cfg, home)

        rec = managed.pop(safe_id, None)
        if rec:
            backup_path = Path(rec["backup_path"]) if rec.get("backup_path") else None
            if backup_path and backup_path.is_file():
                user_apps_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup_path, user_target)
                backup_path.unlink(missing_ok=True)
            elif rec.get("created_by_manager") and user_target.is_file():
                # Only delete if we created it (and it still carries our marker)
                if MANAGED_MARKER in user_target.read_text(encoding="utf-8", errors="replace"):
                    user_target.unlink(missing_ok=True)
        elif user_target.is_file():
            # Clean up if it was managed by us even without a state record
            text = user_target.read_text(encoding="utf-8", errors="replace")
            if MANAGED_MARKER in text and source and source != user_target:
                user_target.unlink(missing_ok=True)

        state["managed_desktop_overrides"] = managed
        save_state(state, home)
        return {
            "ok": True,
            "desktop_id": safe_id,
            "preference": "default",
            "message": f"Restored {safe_id} to system default. Restart the application for changes to apply.",
            "restart_app_notice": True,
        }

    if source is None:
        return {"ok": False, "error": f"Desktop entry not found: {safe_id}"}

    # Back up any pre-existing user-created override before touching it
    if safe_id not in managed:
        existed = user_target.is_file()
        backup_path_str = None
        if existed:
            existing_text = user_target.read_text(encoding="utf-8", errors="replace")
            if MANAGED_MARKER not in existing_text:
                backup_dir.mkdir(parents=True, exist_ok=True)
                bpath = backup_dir / f"{safe_id}.orig"
                shutil.copy2(user_target, bpath)
                backup_path_str = str(bpath)
        managed[safe_id] = {
            "created_by_manager": not existed,
            "backup_path": backup_path_str,
            "source_path": str(source),
        }

    # Always derive from clean source (or backed-up original) so repeated toggles never drift
    base_file = source
    if managed[safe_id].get("backup_path") and Path(managed[safe_id]["backup_path"]).is_file():
        base_file = Path(managed[safe_id]["backup_path"])

    original_content = base_file.read_text(encoding="utf-8", errors="replace")
    updated_content = transform_desktop_content(original_content, pref)

    user_apps_dir.mkdir(parents=True, exist_ok=True)
    user_target.write_text(updated_content, encoding="utf-8")

    cfg["app_preferences"][safe_id] = pref
    save_config(cfg, home)
    state["managed_desktop_overrides"] = managed
    save_state(state, home)

    return {
        "ok": True,
        "desktop_id": safe_id,
        "preference": pref,
        "override_path": str(user_target),
        "message": f"Set {safe_id} to {pref.upper()}. Restart the application for changes to apply.",
        "restart_app_notice": True,
    }


def revert_all_managed_overrides(home: Path | None = None) -> list[str]:
    """Revert every managed user-level desktop override (used by uninstall)."""
    state = load_state(home)
    managed = state.get("managed_desktop_overrides", {})
    if not isinstance(managed, dict):
        return []
    reverted: list[str] = []
    for desktop_id in list(managed.keys()):
        res = set_app_preference(desktop_id, "default", home=home)
        if res.get("ok"):
            reverted.append(desktop_id)
    return reverted
