"""Configuration, persistent state, caching, and safe text helpers."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    "software_profile": "hybrid",
    "show_temperature_in_bar": False,
    "active_poll_interval_sec": 3,
    "idle_poll_interval_sec": 12,
    "auto_gaming_mode": True,
    "switch_power_profile_on_gaming": True,
    "restore_power_profile_after_gaming": True,
    "warn_gaming_on_battery": True,
    "notify_gpu_verified": True,
    "preferred_monitor_app": "nvtop",
    "app_preferences": {},
}

DEFAULT_STATE: dict[str, Any] = {
    "previous_power_profile": None,
    "previous_software_profile": None,
    "gaming_session_active": False,
    "gaming_session_app": None,
    "gaming_session_started_at": None,
    "managed_desktop_overrides": {},
    "install_baseline": None,
}

_MARKUP_RE = re.compile(r"[<>&\"']")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(value: Any, max_len: int = 240) -> str:
    """Neutralize control characters and HTML-like markup from untrusted strings."""
    if value is None:
        return ""
    text = str(value)
    text = _CONTROL_RE.sub("", text).replace("\r", " ").replace("\n", " ").strip()
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def escape_markup(value: Any, max_len: int = 240) -> str:
    """Escape markup characters for sinks that may interpret rich text."""
    text = sanitize_text(value, max_len=max_len)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def get_paths(home: Path | None = None) -> dict[str, Path]:
    """Return XDG-compliant config, state, cache, and desktop directories."""
    base_home = Path(home) if home is not None else Path.home()
    xdg_config = (
        Path(os.environ["XDG_CONFIG_HOME"])
        if home is None and os.environ.get("XDG_CONFIG_HOME")
        else base_home / ".config"
    )
    xdg_state = (
        Path(os.environ["XDG_STATE_HOME"])
        if home is None and os.environ.get("XDG_STATE_HOME")
        else base_home / ".local" / "state"
    )
    xdg_cache = (
        Path(os.environ["XDG_CACHE_HOME"])
        if home is None and os.environ.get("XDG_CACHE_HOME")
        else base_home / ".cache"
    )
    xdg_data = (
        Path(os.environ["XDG_DATA_HOME"])
        if home is None and os.environ.get("XDG_DATA_HOME")
        else base_home / ".local" / "share"
    )

    config_dir = xdg_config / "omarchy-gpu-manager"
    state_dir = xdg_state / "omarchy-gpu-manager"
    cache_dir = xdg_cache / "omarchy-gpu-manager"
    return {
        "home": base_home,
        "config_dir": config_dir,
        "config_file": config_dir / "config.json",
        "state_dir": state_dir,
        "state_file": state_dir / "state.json",
        "backup_dir": state_dir / "backups",
        "cache_dir": cache_dir,
        "hardware_cache": cache_dir / "hardware.json",
        "apps_dir": xdg_data / "applications",
        "omarchy_config_dir": xdg_config / "omarchy",
        "omarchy_plugins_dir": xdg_config / "omarchy" / "plugins",
        "shell_json": xdg_config / "omarchy" / "shell.json",
    }


def _read_json(path: Path, defaults: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(defaults)
    try:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                if k in data and isinstance(data[k], dict) and isinstance(v, dict):
                    merged = copy.deepcopy(data[k])
                    merged.update(v)
                    data[k] = merged
                else:
                    data[k] = v
    except (OSError, json.JSONDecodeError):
        pass
    return data


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_config(home: Path | None = None) -> dict[str, Any]:
    paths = get_paths(home)
    cfg = _read_json(paths["config_file"], DEFAULT_CONFIG)
    if cfg.get("software_profile") not in ("eco", "hybrid", "gaming"):
        cfg["software_profile"] = "hybrid"
    cfg["active_poll_interval_sec"] = max(2, min(15, int(cfg.get("active_poll_interval_sec", 3))))
    cfg["idle_poll_interval_sec"] = max(5, min(60, int(cfg.get("idle_poll_interval_sec", 12))))
    if not isinstance(cfg.get("app_preferences"), dict):
        cfg["app_preferences"] = {}
    return cfg


def save_config(cfg: dict[str, Any], home: Path | None = None) -> dict[str, Any]:
    paths = get_paths(home)
    merged = copy.deepcopy(DEFAULT_CONFIG)
    merged.update(cfg)
    _write_json_atomic(paths["config_file"], merged)
    return merged


def load_state(home: Path | None = None) -> dict[str, Any]:
    paths = get_paths(home)
    return _read_json(paths["state_file"], DEFAULT_STATE)


def save_state(state: dict[str, Any], home: Path | None = None) -> dict[str, Any]:
    paths = get_paths(home)
    merged = copy.deepcopy(DEFAULT_STATE)
    merged.update(state)
    _write_json_atomic(paths["state_file"], merged)
    return merged


def load_hardware_cache(home: Path | None = None) -> dict[str, Any] | None:
    paths = get_paths(home)
    try:
        parsed = json.loads(paths["hardware_cache"].read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def save_hardware_cache(data: dict[str, Any], home: Path | None = None) -> None:
    paths = get_paths(home)
    try:
        _write_json_atomic(paths["hardware_cache"], data)
    except OSError:
        pass
