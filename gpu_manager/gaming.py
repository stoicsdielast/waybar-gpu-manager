"""Fortnite & Epic Games Launcher integration, PRIME launch, verification, and session watcher."""

from __future__ import annotations

import os
import re
import shlex
import signal
import time
from pathlib import Path
from typing import Any

from .apps import NVIDIA_ENV_VARS, get_desktop_search_dirs, parse_desktop_entry, strip_gpu_env_prefix
from .config import get_paths, load_config, load_state, sanitize_text, save_config, save_state
from .system import (
    SystemAdapter,
    is_dgpu_awake,
    query_nvidia_metrics,
    query_power_profile,
    query_power_supply,
    scan_pci_gpus,
    set_power_profile,
)

EPIC_PROCESS_PATTERNS = (
    r"epicgameslauncher",
    r"epic-games-launcher",
)

FORTNITE_PROCESS_PATTERNS = (
    r"fortniteclient",
    r"fortnitelauncher",
    r"fortnitegame",
)


def build_prime_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build an explicit NVIDIA PRIME render offload environment inherited by child processes."""
    env = dict(base_env if base_env is not None else os.environ)
    env.update(NVIDIA_ENV_VARS)
    return env


def send_notification(adapter: SystemAdapter, title: str, body: str) -> None:
    """Send a desktop notification safely without shell interpolation."""
    clean_title = sanitize_text(title, max_len=80)
    clean_body = sanitize_text(body, max_len=200)
    if adapter.which("omarchy-notification-send"):
        adapter.run(["omarchy-notification-send", clean_title, clean_body], timeout=2.0)
    elif adapter.which("notify-send"):
        adapter.run(["notify-send", clean_title, clean_body], timeout=2.0)


def detect_epic_and_fortnite(
    adapter: SystemAdapter,
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Discover installed Epic Games Launcher executable, desktop entry, and Fortnite install."""
    paths = get_paths(adapter.home)
    dirs = search_dirs if search_dirs is not None else get_desktop_search_dirs(adapter.home)

    desktop_entry: dict[str, Any] | None = None
    for d in dirs:
        for candidate_name in (
            "epic-games-launcher.desktop",
            "com.epicgames.launcher.desktop",
            "EpicGamesLauncher.desktop",
        ):
            p = d / candidate_name
            if p.is_file():
                desktop_entry = parse_desktop_entry(p)
                if desktop_entry:
                    break
        if desktop_entry:
            break

    executable = (
        adapter.which("EpicGamesLauncher")
        or adapter.which("epic-games-launcher")
        or ("/usr/lib/epic-games-launcher/EpicGamesLauncher" if Path("/usr/lib/epic-games-launcher/EpicGamesLauncher").is_file() else None)
    )

    if not executable and desktop_entry:
        raw_exec = strip_gpu_env_prefix(desktop_entry["exec"])
        try:
            tokens = shlex.split(raw_exec)
            if tokens:
                executable = adapter.which(tokens[0]) or tokens[0]
        except ValueError:
            pass

    fortnite_dirs = [
        paths["home"] / "Games" / "Fortnite",
        paths["home"] / ".local" / "share" / "Epic" / "Fortnite",
        paths["home"] / "Games" / "Heroic" / "Fortnite",
    ]
    fortnite_install = next((str(p) for p in fortnite_dirs if p.is_dir()), None)

    return {
        "epic_installed": bool(executable or desktop_entry),
        "epic_executable": executable,
        "epic_desktop_entry": desktop_entry["path"] if desktop_entry else None,
        "epic_desktop_id": desktop_entry["desktop_id"] if desktop_entry else None,
        "fortnite_installed": bool(fortnite_install),
        "fortnite_dir": fortnite_install,
    }


def _scan_proc_entries(adapter: SystemAdapter) -> list[dict[str, Any]]:
    """Inspect running user processes from /proc without spawning ps/pgrep loops."""
    procs: list[dict[str, Any]] = []
    if not adapter.proc_dir.is_dir():
        return procs

    for entry in adapter.proc_dir.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        cmd_bytes = adapter.read_bytes(entry / "cmdline")
        if not cmd_bytes:
            continue
        parts = [p.decode("utf-8", errors="replace") for p in cmd_bytes.split(b"\x00") if p]
        if not parts:
            continue
        cmdline = " ".join(parts)
        comm = adapter.read_text(entry / "comm") or Path(parts[0]).name
        procs.append({"pid": pid, "comm": comm, "cmdline": cmdline, "dir": entry})
    return procs


def _read_proc_environ(adapter: SystemAdapter, proc_dir: Path) -> dict[str, str]:
    raw = adapter.read_bytes(proc_dir / "environ")
    if not raw:
        return {}
    env: dict[str, str] = {}
    for item in raw.split(b"\x00"):
        if b"=" not in item:
            continue
        k, v = item.split(b"=", 1)
        env[k.decode("utf-8", errors="replace")] = v.decode("utf-8", errors="replace")
    return env


def has_prime_env(env: dict[str, str]) -> bool:
    """Check whether a process environment has NVIDIA PRIME offload enabled."""
    return (
        env.get("__NV_PRIME_RENDER_OFFLOAD") == "1"
        and (
            env.get("__GLX_VENDOR_LIBRARY_NAME") == "nvidia"
            or env.get("__VK_LAYER_NV_optimus") == "NVIDIA_only"
        )
    )


def inspect_fortnite_runtime(
    adapter: SystemAdapter,
    nvidia_processes: list[dict[str, Any]],
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Inspect Epic launcher & Fortnite processes and verify real NVIDIA GPU usage."""
    install_info = detect_epic_and_fortnite(adapter, search_dirs=search_dirs)
    procs = _scan_proc_entries(adapter)
    nv_pids = {int(p["pid"]) for p in nvidia_processes if isinstance(p.get("pid"), int)}
    nv_names = " ".join(
        f"{p.get('name', '')} {p.get('cmdline', '')}".lower() for p in nvidia_processes
    )

    epic_procs: list[dict[str, Any]] = []
    fortnite_procs: list[dict[str, Any]] = []

    for proc in procs:
        hay = f"{proc['comm']} {proc['cmdline']}".lower()
        if any(re.search(pat, hay) for pat in FORTNITE_PROCESS_PATTERNS):
            env = _read_proc_environ(adapter, proc["dir"])
            on_nvidia = proc["pid"] in nv_pids
            fortnite_procs.append(
                {
                    "pid": proc["pid"],
                    "name": sanitize_text(proc["comm"], max_len=64),
                    "has_prime_env": has_prime_env(env),
                    "verified_on_nvidia": on_nvidia,
                }
            )
        elif any(re.search(pat, hay) for pat in EPIC_PROCESS_PATTERNS):
            env = _read_proc_environ(adapter, proc["dir"])
            epic_procs.append(
                {
                    "pid": proc["pid"],
                    "name": sanitize_text(proc["comm"], max_len=64),
                    "has_prime_env": has_prime_env(env),
                    "on_nvidia": proc["pid"] in nv_pids,
                }
            )

    fortnite_running = len(fortnite_procs) > 0
    # Strict verification: require real GPU process evidence (PID match or Fortnite process in nvidia-smi)
    fortnite_verified = any(p["verified_on_nvidia"] for p in fortnite_procs) or (
        fortnite_running and any(re.search(pat, nv_names) for pat in FORTNITE_PROCESS_PATTERNS)
    )
    epic_running = len(epic_procs) > 0
    epic_wrong_gpu = epic_running and not any(p["has_prime_env"] for p in epic_procs)

    return {
        **install_info,
        "epic_running": epic_running,
        "epic_pids": [p["pid"] for p in epic_procs],
        "epic_has_prime_env": epic_running and not epic_wrong_gpu,
        "epic_wrong_gpu": epic_wrong_gpu,
        "fortnite_running": fortnite_running,
        "fortnite_pids": [p["pid"] for p in fortnite_procs],
        "fortnite_verified_nvidia": fortnite_verified,
        "fortnite_has_prime_env": any(p["has_prime_env"] for p in fortnite_procs),
    }


def enter_gaming_mode(
    adapter: SystemAdapter,
    app_name: str | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """Activate software Gaming profile, switch power profile if configured, and warn on battery."""
    cfg = load_config(adapter.home)
    state = load_state(adapter.home)
    power_supply = query_power_supply(adapter)
    power_profile = query_power_profile(adapter)
    warnings: list[str] = []

    if not state.get("gaming_session_active"):
        state["previous_power_profile"] = power_profile.get("active")
        state["previous_software_profile"] = cfg.get("software_profile", "hybrid")

    cfg["software_profile"] = "gaming"
    save_config(cfg, adapter.home)

    state["gaming_session_active"] = True
    state["gaming_session_app"] = sanitize_text(app_name, max_len=64) if app_name else state.get("gaming_session_app")
    state["gaming_session_started_at"] = int(time.time())
    save_state(state, adapter.home)

    power_msg = None
    if cfg.get("switch_power_profile_on_gaming", True) and power_profile.get("writable"):
        ok, msg = set_power_profile(adapter, "performance")
        power_msg = msg
        if not ok:
            warnings.append(msg)

    if cfg.get("warn_gaming_on_battery", True) and power_supply.get("on_ac") is False:
        pct = power_supply.get("battery_percent")
        warn = (
            f"Gaming on battery ({pct}%). Plug in AC power for full GPU performance."
            if pct is not None
            else "Gaming on battery. Plug in AC power for full GPU performance."
        )
        warnings.append(warn)
        if notify:
            send_notification(adapter, "Omarchy GPU Manager", warn)

    return {
        "ok": True,
        "profile": "gaming",
        "power_profile_message": power_msg,
        "on_ac": power_supply.get("on_ac"),
        "warnings": warnings,
    }


def restore_after_gaming(adapter: SystemAdapter, notify: bool = False) -> dict[str, Any]:
    """Restore previous power profile and software profile after gaming ends."""
    cfg = load_config(adapter.home)
    state = load_state(adapter.home)
    restored_power = None
    restored_profile = None

    prev_power = state.get("previous_power_profile")
    if prev_power and cfg.get("restore_power_profile_after_gaming", True):
        ok, msg = set_power_profile(adapter, prev_power)
        restored_power = msg if ok else f"Could not restore power profile: {msg}"

    prev_sw = state.get("previous_software_profile")
    if prev_sw in ("eco", "hybrid", "gaming"):
        cfg["software_profile"] = prev_sw
        restored_profile = prev_sw
    elif cfg.get("software_profile") == "gaming":
        cfg["software_profile"] = "hybrid"
        restored_profile = "hybrid"
    save_config(cfg, adapter.home)

    state["gaming_session_active"] = False
    state["gaming_session_app"] = None
    state["gaming_session_started_at"] = None
    state["previous_power_profile"] = None
    state["previous_software_profile"] = None
    save_state(state, adapter.home)

    if notify:
        send_notification(
            adapter,
            "Omarchy GPU Manager",
            f"Gaming session ended. Restored profile: {restored_profile or 'hybrid'}.",
        )

    return {
        "ok": True,
        "restored_software_profile": restored_profile,
        "restored_power_profile": restored_power,
    }


def launch_fortnite(
    adapter: SystemAdapter,
    restart_launcher: bool = False,
    spawn_watcher: bool = True,
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Launch Epic Games Launcher / Fortnite with NVIDIA PRIME offload safely."""
    gpus = scan_pci_gpus(adapter)
    dgpu = next((g for g in gpus if g["role"] == "dgpu"), None)
    nv = query_nvidia_metrics(adapter, dgpu)
    rt = inspect_fortnite_runtime(adapter, nv.get("processes", []), search_dirs=search_dirs)

    if not rt["epic_installed"]:
        return {
            "ok": False,
            "error": "Epic Games Launcher was not found on this system.",
            "runtime": rt,
        }

    # If Epic Games Launcher is already running without NVIDIA PRIME, never kill silently!
    if rt["epic_running"] and rt["epic_wrong_gpu"] and not restart_launcher:
        return {
            "ok": False,
            "needs_confirmation": True,
            "reason": "epic_wrong_gpu",
            "epic_pids": rt["epic_pids"],
            "message": (
                "Epic Games Launcher is already running without NVIDIA PRIME offload. "
                "Restart it with NVIDIA? (Re-run with --restart-launcher or confirm in panel.)"
            ),
            "runtime": rt,
        }

    if rt["epic_running"] and rt["epic_wrong_gpu"] and restart_launcher:
        for pid in rt["epic_pids"]:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        # Brief wait for clean exit
        time.sleep(1.0)

    cfg = load_config(adapter.home)
    gaming_res = None
    if cfg.get("auto_gaming_mode", True):
        gaming_res = enter_gaming_mode(adapter, app_name="Fortnite", notify=True)

    prime_env = build_prime_env()
    # Use official Epic executable directly (never alter Fortnite binaries/anti-cheat)
    exe = rt["epic_executable"] or "EpicGamesLauncher"
    cmd = ["prime-run", exe] if adapter.which("prime-run") else [exe]
    pid = adapter.spawn_detached(cmd, env=prime_env)

    # Optionally start a lightweight session watcher that exits when the game ends
    if spawn_watcher:
        cli_bin = adapter.which("omarchy-gpu-manager")
        if cli_bin:
            try:
                adapter.spawn_detached([cli_bin, "watch-session", "--app", "fortnite"])
            except OSError:
                pass

    return {
        "ok": True,
        "launched": "fortnite",
        "pid": pid,
        "command": cmd,
        "prime_env_applied": True,
        "gaming_mode": gaming_res,
        "message": "Launched Epic Games Launcher with NVIDIA PRIME offload.",
    }


def launch_application(
    adapter: SystemAdapter,
    target: str,
    restart_launcher: bool = False,
    spawn_watcher: bool = True,
    search_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    """Launch Fortnite, Steam, or another discovered desktop application with NVIDIA PRIME."""
    low = target.strip().lower()
    if low in ("fortnite", "epic", "epic-games", "epic-games-launcher"):
        return launch_fortnite(
            adapter,
            restart_launcher=restart_launcher,
            spawn_watcher=spawn_watcher,
            search_dirs=search_dirs,
        )

    cfg = load_config(adapter.home)
    if cfg.get("auto_gaming_mode", True):
        enter_gaming_mode(adapter, app_name=target, notify=True)

    prime_env = build_prime_env()
    if low == "steam":
        steam_bin = adapter.which("steam")
        if not steam_bin:
            return {"ok": False, "error": "Steam is not installed."}
        cmd = ["prime-run", steam_bin] if adapter.which("prime-run") else [steam_bin]
        pid = adapter.spawn_detached(cmd, env=prime_env)
        return {
            "ok": True,
            "launched": "steam",
            "pid": pid,
            "command": cmd,
            "prime_env_applied": True,
            "message": "Launched Steam with NVIDIA PRIME offload.",
        }

    # Resolve arbitrary desktop entry by id or name
    dirs = search_dirs if search_dirs is not None else get_desktop_search_dirs(adapter.home)
    matched: dict[str, Any] | None = None
    for d in dirs:
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.desktop")):
            entry = parse_desktop_entry(path)
            if not entry:
                continue
            if entry["desktop_id"].lower() in (low, f"{low}.desktop") or entry["name"].lower() == low:
                matched = entry
                break
        if matched:
            break

    if not matched:
        return {"ok": False, "error": f"Application not found: {target}"}

    cleaned_exec = strip_gpu_env_prefix(matched["exec"])
    tokens = [t for t in shlex.split(cleaned_exec) if not re.fullmatch(r"%[a-zA-Z]", t)]
    if not tokens:
        return {"ok": False, "error": f"Empty Exec command for {matched['name']}"}

    cmd = (["prime-run"] + tokens) if adapter.which("prime-run") else tokens
    pid = adapter.spawn_detached(cmd, env=prime_env)
    return {
        "ok": True,
        "launched": matched["name"],
        "desktop_id": matched["desktop_id"],
        "pid": pid,
        "command": cmd,
        "prime_env_applied": True,
        "message": f"Launched {matched['name']} with NVIDIA PRIME offload.",
    }


def watch_gaming_session(
    adapter: SystemAdapter,
    app: str = "fortnite",
    poll_interval: float = 4.0,
    max_wait_start_sec: float = 300.0,
) -> dict[str, Any]:
    """Monitor a launched game until start, NVIDIA verification, and exit, then restore settings."""
    cfg = load_config(adapter.home)
    started_at = time.monotonic()
    saw_game = False
    notified_verified = False

    while True:
        gpus = scan_pci_gpus(adapter)
        dgpu = next((g for g in gpus if g["role"] == "dgpu"), None)
        nv = query_nvidia_metrics(adapter, dgpu) if is_dgpu_awake(dgpu) else {"processes": []}
        rt = inspect_fortnite_runtime(adapter, nv.get("processes", []))

        active_now = rt["fortnite_running"] if app == "fortnite" else len(nv.get("processes", [])) > 0
        if active_now:
            saw_game = True
            if (
                not notified_verified
                and cfg.get("notify_gpu_verified", True)
                and (rt["fortnite_verified_nvidia"] if app == "fortnite" else len(nv.get("processes", [])) > 0)
            ):
                notified_verified = True
                gpu_name = nv.get("name") or (dgpu.get("name") if dgpu else "NVIDIA GPU")
                send_notification(
                    adapter,
                    "NVIDIA GPU Verified",
                    f"{app.capitalize()} is actively rendering on {gpu_name}.",
                )
        elif saw_game:
            # Game exited cleanly -> restore previous settings if configured
            if cfg.get("restore_power_profile_after_gaming", True):
                return restore_after_gaming(adapter, notify=True)
            return {"ok": True, "session_ended": True, "restored": False}
        else:
            # Stop waiting if launcher also exited and timeout elapsed
            if (time.monotonic() - started_at) >= max_wait_start_sec and not rt["epic_running"]:
                return {"ok": True, "session_ended": True, "timed_out": True}

        time.sleep(max(1.0, poll_interval))
