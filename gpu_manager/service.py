"""Unified GPU status snapshot, profile management, diagnostics, and Waybar formatting."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from . import PLUGIN_ID, __version__
from .apps import discover_applications, set_app_preference
from .config import (
    escape_markup,
    load_config,
    load_state,
    sanitize_text,
    save_config,
    save_state,
)
from .gaming import (
    enter_gaming_mode,
    inspect_fortnite_runtime,
    launch_application,
    restore_after_gaming,
)
from .system import (
    SystemAdapter,
    detect_desktop_environment,
    is_dgpu_awake,
    query_nvidia_metrics,
    query_power_profile,
    query_power_supply,
    query_supergfx,
    scan_pci_gpus,
    set_power_profile,
)


def compute_widget_state(
    dgpu: dict[str, Any] | None,
    supergfx: dict[str, Any],
    nvidia: dict[str, Any],
    show_temperature: bool = False,
) -> dict[str, Any]:
    """Derive canonical bar widget state, label, severity, and poll hint."""
    hw_mode = (supergfx.get("mode") or "").lower()

    if supergfx.get("restart_required"):
        return {
            "code": "restart",
            "label": "GPU RESTART",
            "short_label": "GPU!",
            "severity": "warning",
            "poll_hint_sec": 10,
            "reason": supergfx.get("pending_action") or "Logout or reboot required for GPU mode change",
        }

    if hw_mode == "integrated" or dgpu is None:
        return {
            "code": "off",
            "label": "GPU OFF",
            "short_label": "OFF",
            "severity": "dim",
            "poll_hint_sec": 15,
            "reason": "Dedicated GPU disabled (Integrated mode)",
        }

    if dgpu.get("driver") not in ("nvidia", "nvidia_drm"):
        return {
            "code": "error",
            "label": "GPU ERR",
            "short_label": "ERR",
            "severity": "urgent",
            "poll_hint_sec": 15,
            "reason": f"Dedicated GPU driver not active (driver={dgpu.get('driver') or 'none'})",
        }

    if not is_dgpu_awake(dgpu):
        return {
            "code": "idle",
            "label": "GPU IDLE",
            "short_label": "IDLE",
            "severity": "normal",
            "poll_hint_sec": 12,
            "reason": f"Dedicated GPU suspended ({dgpu.get('power_state')})",
        }

    if nvidia.get("error"):
        return {
            "code": "error",
            "label": "GPU ERR",
            "short_label": "ERR",
            "severity": "urgent",
            "poll_hint_sec": 10,
            "reason": nvidia["error"],
        }

    util = nvidia.get("utilization_gpu")
    temp = nvidia.get("temperature_c")
    procs = nvidia.get("processes") or []

    # Active rendering vs awake-but-idle
    is_rendering = (util is not None and util > 0) or len(procs) > 0
    if not is_rendering:
        return {
            "code": "idle",
            "label": "GPU IDLE",
            "short_label": "IDLE",
            "severity": "normal",
            "poll_hint_sec": 6,
            "reason": "Dedicated GPU awake (idle)",
        }

    util_pct = util if util is not None else 0
    if show_temperature and temp is not None:
        label = f"GPU {util_pct}% · {temp}°C"
        code = "expanded"
    else:
        label = f"GPU {util_pct}%"
        code = "active"

    severity = "accent"
    if temp is not None and temp >= 85:
        severity = "urgent"
    elif temp is not None and temp >= 75:
        severity = "warning"

    return {
        "code": code,
        "label": label,
        "short_label": f"{util_pct}%",
        "severity": severity,
        "poll_hint_sec": 3,
        "reason": "Dedicated GPU actively rendering",
    }


def collect_status(
    adapter: SystemAdapter,
    include_apps: bool = False,
    include_desktop_env: bool = False,
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Collect a complete, battery-safe GPU status snapshot."""
    cfg = load_config(adapter.home)
    state = load_state(adapter.home)

    gpus = scan_pci_gpus(adapter)
    igpu = next((g for g in gpus if g["role"] == "igpu"), None)
    dgpu = next((g for g in gpus if g["role"] == "dgpu"), None)

    supergfx = query_supergfx(adapter)
    nvidia = query_nvidia_metrics(adapter, dgpu)
    power_supply = query_power_supply(adapter)
    power_profile = query_power_profile(adapter)
    fortnite = inspect_fortnite_runtime(
        adapter,
        nvidia.get("processes", []),
        search_dirs=search_dirs,
    )

    widget = compute_widget_state(
        dgpu=dgpu,
        supergfx=supergfx,
        nvidia=nvidia,
        show_temperature=bool(cfg.get("show_temperature_in_bar", False)),
    )

    hw_mode = supergfx.get("mode") or (
        "Integrated" if dgpu is None else "Hybrid" if igpu and dgpu else "Dedicated"
    )
    awake = is_dgpu_awake(dgpu)

    # Runtime state string suitable for human display
    if hw_mode.lower() == "integrated" or dgpu is None:
        dgpu_runtime_label = "Disabled"
    elif not awake:
        dgpu_runtime_label = f"Suspended ({dgpu.get('power_state', 'D3cold')})"
    elif nvidia.get("error"):
        dgpu_runtime_label = "Error"
    elif widget["code"] in ("active", "expanded"):
        dgpu_runtime_label = f"Active ({dgpu.get('power_state', 'D0')})"
    else:
        dgpu_runtime_label = f"Awake / Idle ({dgpu.get('power_state', 'D0')})"

    # Safe hardware switch check: never allow hardware mode switch while GPU apps or games run
    active_procs = nvidia.get("processes", [])
    hw_switch_blocked = len(active_procs) > 0 or bool(fortnite.get("fortnite_running"))
    hw_switch_block_reason = (
        "Close active GPU applications or games before changing hardware GPU mode."
        if hw_switch_blocked
        else None
    )

    # Quick launcher availability
    quick_launchers = []
    if fortnite["epic_installed"]:
        quick_launchers.append(
            {
                "id": "fortnite",
                "name": "Fortnite (Epic)",
                "available": True,
                "running": fortnite["fortnite_running"],
                "verified_nvidia": fortnite["fortnite_verified_nvidia"],
                "launcher_wrong_gpu": fortnite["epic_wrong_gpu"],
            }
        )
    if adapter.which("steam"):
        quick_launchers.append(
            {
                "id": "steam",
                "name": "Steam",
                "available": True,
                "running": False,
                "verified_nvidia": False,
                "launcher_wrong_gpu": False,
            }
        )

    snapshot: dict[str, Any] = {
        "ok": True,
        "version": __version__,
        "plugin_id": PLUGIN_ID,
        "timestamp": int(time.time()),
        "widget": widget,
        "hybrid_detected": bool(igpu and dgpu),
        "igpu": {
            "name": igpu["name"] if igpu else "Not detected",
            "bdf": igpu["bdf"] if igpu else None,
            "driver": igpu["driver"] if igpu else None,
            "vendor": igpu["vendor"] if igpu else None,
        },
        "dgpu": {
            "present": dgpu is not None,
            "name": nvidia.get("name") or (dgpu["name"] if dgpu else "Disabled / Not detected"),
            "bdf": dgpu["bdf"] if dgpu else None,
            "driver": dgpu["driver"] if dgpu else None,
            "driver_version": nvidia.get("driver_version"),
            "runtime_status": dgpu["runtime_status"] if dgpu else "off",
            "power_state": dgpu["power_state"] if dgpu else "off",
            "runtime_label": dgpu_runtime_label,
            "awake": awake,
            "queried_live": nvidia["queried"],
            "metrics_available": nvidia["available"],
            "error": nvidia.get("error"),
            "utilization_gpu": nvidia.get("utilization_gpu"),
            "temperature_c": nvidia.get("temperature_c"),
            "memory_used_mib": nvidia.get("memory_used_mib"),
            "memory_total_mib": nvidia.get("memory_total_mib"),
            "power_draw_w": nvidia.get("power_draw_w"),
            "power_limit_w": nvidia.get("power_limit_w"),
            "pstate": nvidia.get("pstate"),
        },
        "hardware_mode": {
            "mode": hw_mode,
            "supergfx_available": supergfx["available"],
            "supported_modes": supergfx["supported_modes"],
            "pending_action": supergfx["pending_action"],
            "pending_mode": supergfx["pending_mode"],
            "restart_required": supergfx["restart_required"],
            "switch_blocked": hw_switch_blocked,
            "switch_block_reason": hw_switch_block_reason,
            "omarchy_toggle_available": bool(
                adapter.which("omarchy-device-gpu-hybrid") or adapter.which("omarchy-toggle-hybrid-gpu")
            ),
        },
        "software_profile": cfg.get("software_profile", "hybrid"),
        "gaming_session": {
            "active": bool(state.get("gaming_session_active")),
            "app": state.get("gaming_session_app"),
            "previous_power_profile": state.get("previous_power_profile"),
            "previous_software_profile": state.get("previous_software_profile"),
        },
        "power": {
            "profile_backend": power_profile["backend"],
            "profile_active": power_profile["active"],
            "profile_available": power_profile["available"],
            "profile_writable": power_profile["writable"],
            "on_ac": power_supply["on_ac"],
            "battery_present": power_supply["battery_present"],
            "battery_percent": power_supply["battery_percent"],
            "battery_status": power_supply["battery_status"],
        },
        "processes": active_procs,
        "fortnite": fortnite,
        "quick_launchers": quick_launchers,
        "config": {
            "show_temperature_in_bar": bool(cfg.get("show_temperature_in_bar", False)),
            "active_poll_interval_sec": int(cfg.get("active_poll_interval_sec", 3)),
            "idle_poll_interval_sec": int(cfg.get("idle_poll_interval_sec", 12)),
            "auto_gaming_mode": bool(cfg.get("auto_gaming_mode", True)),
            "switch_power_profile_on_gaming": bool(cfg.get("switch_power_profile_on_gaming", True)),
            "restore_power_profile_after_gaming": bool(cfg.get("restore_power_profile_after_gaming", True)),
            "warn_gaming_on_battery": bool(cfg.get("warn_gaming_on_battery", True)),
            "notify_gpu_verified": bool(cfg.get("notify_gpu_verified", True)),
            "preferred_monitor_app": sanitize_text(cfg.get("preferred_monitor_app", "nvtop"), max_len=32),
        },
    }

    if include_apps:
        snapshot["apps"] = discover_applications(home=adapter.home, search_dirs=search_dirs)
    if include_desktop_env:
        snapshot["desktop"] = detect_desktop_environment(adapter)

    return snapshot


def format_waybar_payload(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Build a Waybar custom module JSON payload with safe escaped tooltip text."""
    widget = snapshot["widget"]
    dgpu = snapshot["dgpu"]
    igpu = snapshot["igpu"]
    power = snapshot["power"]
    hw = snapshot["hardware_mode"]

    lines = [
        f"Mode: {hw['mode']} ({snapshot['software_profile'].title()})",
        f"iGPU: {igpu['name']}",
        f"dGPU: {dgpu['name']} — {dgpu['runtime_label']}",
    ]
    if dgpu["metrics_available"]:
        util = dgpu["utilization_gpu"]
        temp = dgpu["temperature_c"]
        vused = dgpu["memory_used_mib"]
        vtot = dgpu["memory_total_mib"]
        pwr = dgpu["power_draw_w"]
        if util is not None:
            lines.append(f"Utilization: {util}%")
        if temp is not None:
            lines.append(f"Temperature: {temp}°C")
        if vused is not None and vtot is not None:
            lines.append(f"VRAM: {vused} / {vtot} MiB")
        if pwr is not None:
            lines.append(f"Power: {pwr:.1f} W")
    if power.get("profile_active"):
        ac_txt = "AC" if power.get("on_ac") else "Battery"
        lines.append(f"Power: {power['profile_active'].title()} ({ac_txt})")

    tooltip = "\n".join(escape_markup(line) for line in lines)
    css_classes = [widget["code"]]
    if widget["severity"] in ("warning", "urgent"):
        css_classes.append(widget["severity"])

    return {
        "text": widget["label"],
        "alt": widget["code"],
        "tooltip": tooltip,
        "class": css_classes,
        "percentage": dgpu["utilization_gpu"] if dgpu["utilization_gpu"] is not None else 0,
    }


def set_software_profile(
    adapter: SystemAdapter,
    profile: str,
    request_hardware_switch: bool = False,
) -> dict[str, Any]:
    """Switch software GPU profile (eco, hybrid, gaming) and optionally invoke hardware switch."""
    prof = profile.strip().lower()
    if prof not in ("eco", "hybrid", "gaming"):
        return {"ok": False, "error": f"Unknown profile: {profile}"}

    if prof == "gaming":
        return enter_gaming_mode(adapter, notify=True)

    cfg = load_config(adapter.home)
    state = load_state(adapter.home)
    cfg["software_profile"] = prof
    save_config(cfg, adapter.home)

    if state.get("gaming_session_active"):
        state["gaming_session_active"] = False
        state["gaming_session_app"] = None
        save_state(state, adapter.home)

    power_msg = None
    power_info = query_power_profile(adapter)
    if power_info.get("writable"):
        target_pwr = "quiet" if prof == "eco" else "balanced"
        _, power_msg = set_power_profile(adapter, target_pwr)

    result: dict[str, Any] = {
        "ok": True,
        "profile": prof,
        "power_profile_message": power_msg,
        "hardware_switch_requested": request_hardware_switch,
    }

    if request_hardware_switch:
        snap = collect_status(adapter)
        if snap["hardware_mode"]["switch_blocked"]:
            result["ok"] = False
            result["error"] = snap["hardware_mode"]["switch_block_reason"]
            return result

        current_hw = (snap["hardware_mode"]["mode"] or "").lower()
        desired_hw = "integrated" if prof == "eco" else "hybrid"
        if current_hw == desired_hw:
            result["hardware_message"] = f"Hardware GPU mode is already {snap['hardware_mode']['mode']}."
        elif adapter.which("omarchy-device-gpu-hybrid") or adapter.which("omarchy-toggle-hybrid-gpu"):
            result["hardware_command"] = "omarchy-device-gpu-hybrid"
            result["requires_terminal_confirmation"] = True
            result["hardware_message"] = (
                "Switching hardware GPU mode requires confirmation and a reboot via `omarchy-device-gpu-hybrid`."
            )
        else:
            result["ok"] = False
            result["error"] = "Omarchy hardware GPU switcher (omarchy-device-gpu-hybrid) is not installed."

    return result


def launch_hardware_mode_toggle(adapter: SystemAdapter) -> dict[str, Any]:
    """Launch Omarchy's official hardware GPU toggle in a terminal after verifying no GPU apps run."""
    snap = collect_status(adapter)
    if snap["hardware_mode"]["switch_blocked"]:
        return {
            "ok": False,
            "error": snap["hardware_mode"]["switch_block_reason"],
            "active_processes": snap["processes"],
        }

    toggle_bin = adapter.which("omarchy-device-gpu-hybrid") or adapter.which("omarchy-toggle-hybrid-gpu")
    if not toggle_bin:
        return {"ok": False, "error": "omarchy-device-gpu-hybrid is not installed."}

    if adapter.which("omarchy-launch-floating-terminal-with-presentation"):
        cmd = ["omarchy-launch-floating-terminal-with-presentation", toggle_bin]
    elif adapter.which("xdg-terminal-exec"):
        cmd = ["xdg-terminal-exec", toggle_bin]
    else:
        return {
            "ok": False,
            "error": f"Run `{toggle_bin}` directly in a terminal (requires interactive confirmation & sudo).",
        }

    pid = adapter.spawn_detached(cmd)
    return {
        "ok": True,
        "pid": pid,
        "command": cmd,
        "message": "Opened Omarchy's hardware GPU switcher. Confirm in the terminal prompt to switch mode.",
    }


def open_gpu_monitor(adapter: SystemAdapter) -> dict[str, Any]:
    """Open nvtop (or configured monitor fallback) in a terminal."""
    cfg = load_config(adapter.home)
    preferred = cfg.get("preferred_monitor_app", "nvtop")
    tool = adapter.which(preferred) or adapter.which("nvtop") or adapter.which("btop")
    if not tool:
        return {"ok": False, "error": "No GPU monitoring app found (install nvtop or btop)."}

    if adapter.which("omarchy-launch-tui"):
        cmd = ["omarchy-launch-tui", tool]
    elif adapter.which("xdg-terminal-exec"):
        cmd = ["xdg-terminal-exec", tool]
    else:
        cmd = [tool]

    pid = adapter.spawn_detached(cmd)
    return {"ok": True, "pid": pid, "command": cmd, "tool": Path(tool).name}


def run_doctor(adapter: SystemAdapter, search_dirs: list[Path] | None = None) -> dict[str, Any]:
    """Run comprehensive hardware, driver, PRIME, Vulkan, Omarchy, and conflict diagnostics."""
    snap = collect_status(adapter, include_apps=True, include_desktop_env=True, search_dirs=search_dirs)
    checks: list[dict[str, Any]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    desktop = snap.get("desktop", {})
    add(
        "Omarchy Environment",
        "ok" if desktop.get("omarchy_version") else "warn",
        f"Omarchy {desktop.get('omarchy_version') or 'unknown'} · bar={desktop.get('bar_backend')} · theme={desktop.get('theme') or 'unknown'}",
    )

    add(
        "Hybrid GPU Hardware",
        "ok" if snap["hybrid_detected"] else "warn",
        f"iGPU: {snap['igpu']['name']} | dGPU: {snap['dgpu']['name']}",
    )

    dgpu = snap["dgpu"]
    if dgpu["present"]:
        drv_ok = dgpu["driver"] in ("nvidia", "nvidia_drm")
        add(
            "NVIDIA Driver",
            "ok" if drv_ok else "error",
            f"kernel={dgpu['driver'] or 'none'} · version={dgpu['driver_version'] or 'unknown (suspended)'} · state={dgpu['runtime_label']}",
        )
    else:
        add("NVIDIA Driver", "warn", "Dedicated GPU currently disabled or absent (Integrated mode)")

    # PRIME offload
    prime_ok = bool(adapter.which("prime-run"))
    add(
        "PRIME Render Offload",
        "ok" if prime_ok else "warn",
        f"prime-run={'installed' if prime_ok else 'missing (using explicit PRIME env fallback)'}",
    )

    # Vulkan & 32-bit gaming libs
    nv_icd = Path("/usr/share/vulkan/icd.d/nvidia_icd.json").is_file()
    lib32_nv = Path("/usr/lib32/libGLX_nvidia.so.0").exists() or Path("/usr/lib32/libvulkan.so.1").exists()
    add(
        "Vulkan & 32-bit Gaming Drivers",
        "ok" if (nv_icd and lib32_nv) else "warn",
        f"nvidia_icd={'present' if nv_icd else 'missing'} · lib32={'present' if lib32_nv else 'missing'} · vulkaninfo={'present' if adapter.which('vulkaninfo') else 'missing'}",
    )

    # supergfxctl & Omarchy switcher
    hw = snap["hardware_mode"]
    add(
        "GPU Switching Stack",
        "ok" if hw["supergfx_available"] else "warn",
        f"supergfxctl={'active (' + hw['mode'] + ')' if hw['supergfx_available'] else 'not installed'} · omarchy-device-gpu-hybrid={'present' if hw['omarchy_toggle_available'] else 'missing'}",
    )

    # Power profiles
    pwr = snap["power"]
    add(
        "Power Profile Backend",
        "ok" if pwr["profile_writable"] else "warn",
        f"backend={pwr['profile_backend'] or 'none'} · active={pwr['profile_active'] or 'unknown'} · writable={pwr['profile_writable']}",
    )

    # Conflict check (optimus-manager, envycontrol, bumblebee)
    conflicts = [t for t in ("optimus-manager", "envycontrol", "bumblebeed", "bbswitch") if adapter.which(t)]
    add(
        "Conflicting GPU Tools",
        "ok" if not conflicts else "warn",
        "None detected" if not conflicts else f"Detected potentially conflicting tools: {', '.join(conflicts)}",
    )

    # Fortnite & Epic Games Launcher
    fn = snap["fortnite"]
    add(
        "Fortnite / Epic Launcher",
        "ok" if fn["epic_installed"] else "warn",
        f"epic={'installed (' + str(fn['epic_executable']) + ')' if fn['epic_installed'] else 'not found'} · fortnite_dir={fn['fortnite_dir'] or 'not detected'}",
    )

    overall = "ok"
    if any(c["status"] == "error" for c in checks):
        overall = "error"
    elif any(c["status"] == "warn" for c in checks):
        overall = "warn"

    return {
        "ok": overall != "error",
        "overall": overall,
        "checks": checks,
        "snapshot": snap,
    }


def update_setting(adapter: SystemAdapter, key: str, value: Any) -> dict[str, Any]:
    """Update a validated configuration setting."""
    cfg = load_config(adapter.home)
    bool_keys = {
        "show_temperature_in_bar",
        "auto_gaming_mode",
        "switch_power_profile_on_gaming",
        "restore_power_profile_after_gaming",
        "warn_gaming_on_battery",
        "notify_gpu_verified",
    }
    int_keys = {"active_poll_interval_sec", "idle_poll_interval_sec"}
    str_keys = {"preferred_monitor_app"}

    if key in bool_keys:
        if isinstance(value, str):
            val = value.strip().lower() in ("1", "true", "yes", "on")
        else:
            val = bool(value)
        cfg[key] = val
    elif key in int_keys:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return {"ok": False, "error": f"{key} must be an integer"}
        cfg[key] = max(2, min(60, num))
    elif key in str_keys:
        cfg[key] = sanitize_text(value, max_len=32)
    else:
        return {"ok": False, "error": f"Unknown config key: {key}"}

    saved = save_config(cfg, adapter.home)
    return {"ok": True, "key": key, "value": saved[key], "config": saved}
