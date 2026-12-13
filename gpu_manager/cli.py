"""Command-line interface for omarchy-gpu-manager."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__
from .apps import discover_applications, set_app_preference
from .gaming import launch_application, restore_after_gaming, watch_gaming_session
from .service import (
    collect_status,
    format_waybar_payload,
    launch_hardware_mode_toggle,
    open_gpu_monitor,
    run_doctor,
    set_software_profile,
    update_setting,
)
from .system import SystemAdapter


def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, ensure_ascii=False))


def _print_status_human(snap: dict[str, Any]) -> None:
    w = snap["widget"]
    d = snap["dgpu"]
    i = snap["igpu"]
    hw = snap["hardware_mode"]
    p = snap["power"]
    fn = snap["fortnite"]

    print(f"Omarchy GPU Manager v{snap['version']}  [{w['label']}]")
    print(f"  Hardware Mode   : {hw['mode']}  (Software Profile: {snap['software_profile'].title()})")
    print(f"  Integrated GPU  : {i['name']} ({i['driver'] or 'none'})")
    print(f"  Dedicated GPU   : {d['name']} — {d['runtime_label']}")
    if d.get("driver_version"):
        print(f"  NVIDIA Driver   : {d['driver_version']}")
    if d.get("metrics_available"):
        util = f"{d['utilization_gpu']}%" if d["utilization_gpu"] is not None else "N/A"
        temp = f"{d['temperature_c']}°C" if d["temperature_c"] is not None else "N/A"
        vram = (
            f"{d['memory_used_mib']} / {d['memory_total_mib']} MiB"
            if d["memory_used_mib"] is not None and d["memory_total_mib"] is not None
            else "N/A"
        )
        pwr = f"{d['power_draw_w']:.1f} W" if d["power_draw_w"] is not None else "N/A"
        print(f"  Utilization     : {util}   Temp: {temp}   VRAM: {vram}   Power: {pwr}")
    elif d.get("error"):
        print(f"  Metrics         : Unavailable ({d['error']})")
    else:
        print("  Metrics         : Suspended (not polled to protect battery)")

    ac = "AC Connected" if p.get("on_ac") else "On Battery" if p.get("on_ac") is False else "Unknown"
    bat = f" ({p['battery_percent']}%)" if p.get("battery_percent") is not None else ""
    print(f"  Power Profile   : {p.get('profile_active') or 'unknown'} ({p.get('profile_backend') or 'none'}) · {ac}{bat}")

    if fn.get("fortnite_running"):
        ver = "VERIFIED on NVIDIA" if fn["fortnite_verified_nvidia"] else "Running (NOT verified on NVIDIA)"
        print(f"  Fortnite        : {ver}")
    elif fn.get("epic_running"):
        warn = " [WARNING: running without NVIDIA PRIME]" if fn["epic_wrong_gpu"] else " [NVIDIA PRIME ready]"
        print(f"  Epic Launcher   : Running{warn}")

    procs = snap.get("processes") or []
    if procs:
        print("  Active GPU Processes:")
        for proc in procs:
            mem = f"{proc['memory_mib']} MiB" if proc.get("memory_mib") is not None else "—"
            print(f"    - PID {proc['pid']} [{proc.get('type', '?')}] {proc['name']} ({mem})")


def _print_doctor_human(report: dict[str, Any]) -> None:
    print(f"Omarchy GPU Manager Doctor — Overall: {report['overall'].upper()}")
    for chk in report["checks"]:
        badge = {"ok": "OK  ", "warn": "WARN", "error": "ERR "}.get(chk["status"], "INFO")
        print(f"  [{badge}] {chk['name']}: {chk['detail']}")


def _print_apps_human(apps: list[dict[str, Any]]) -> None:
    if not apps:
        print("No GPU-intensive applications discovered.")
        return
    print(f"{'Application':<30} {'Preference':<10} {'Desktop ID'}")
    print("-" * 74)
    for app in apps:
        print(f"{app['name'][:29]:<30} {app['preference'].upper():<10} {app['desktop_id']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omarchy-gpu-manager",
        description="Native GPU management CLI for Omarchy hybrid laptops.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_status = sub.add_parser("status", help="Show GPU status")
    p_status.add_argument("--json", action="store_true", help="Output structured JSON")
    p_status.add_argument("--panel", action="store_true", help="Output full panel JSON including apps")
    p_status.add_argument("--waybar", action="store_true", help="Output Waybar custom module JSON")

    p_doc = sub.add_parser("doctor", help="Run hardware, driver, PRIME, and Vulkan diagnostics")
    p_doc.add_argument("--json", action="store_true", help="Output diagnostics as JSON")

    for prof in ("eco", "hybrid", "gaming"):
        p_prof = sub.add_parser(prof, help=f"Switch to {prof.title()} GPU profile")
        p_prof.add_argument("--hardware", action="store_true", help="Also request hardware GPU mode toggle")
        p_prof.add_argument("--json", action="store_true", help="Output JSON")

    p_hw = sub.add_parser("hardware-toggle", help="Open Omarchy's official hardware GPU switcher safely")
    p_hw.add_argument("--json", action="store_true")

    p_launch = sub.add_parser("launch", help="Launch a game or app with NVIDIA PRIME offload")
    p_launch.add_argument("target", help="fortnite, steam, or desktop entry id/name")
    p_launch.add_argument("--restart-launcher", action="store_true", help="Restart Epic launcher if running without NVIDIA")
    p_launch.add_argument("--no-watcher", action="store_true", help="Do not spawn background session watcher")
    p_launch.add_argument("--json", action="store_true")

    p_mon = sub.add_parser("monitor", help="Open GPU monitoring application (nvtop)")
    p_mon.add_argument("--json", action="store_true")

    p_apps = sub.add_parser("apps", help="List or configure per-application GPU preferences")
    p_apps.add_argument("action", nargs="?", default="list", choices=["list", "set", "discover"])
    p_apps.add_argument("desktop_id", nargs="?", help="Desktop entry ID (e.g. steam.desktop)")
    p_apps.add_argument("preference", nargs="?", choices=["default", "igpu", "nvidia"])
    p_apps.add_argument("--all", action="store_true", help="Include all desktop apps")
    p_apps.add_argument("--json", action="store_true")

    p_cfg = sub.add_parser("config", help="Read or update GPU manager settings")
    p_cfg.add_argument("action", nargs="?", default="get", choices=["get", "set"])
    p_cfg.add_argument("key", nargs="?")
    p_cfg.add_argument("value", nargs="?")
    p_cfg.add_argument("--json", action="store_true")

    p_res = sub.add_parser("restore", help="Restore previous power and software GPU profile")
    p_res.add_argument("--json", action="store_true")

    p_watch = sub.add_parser("watch-session", help="Internal: watch active game session and restore on exit")
    p_watch.add_argument("--app", default="fortnite")
    p_watch.add_argument("--interval", type=float, default=4.0)

    return parser


def main(argv: list[str] | None = None, adapter: SystemAdapter | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    sys_adapter = adapter or SystemAdapter()

    cmd = args.command or "status"

    if cmd == "status":
        snap = collect_status(
            sys_adapter,
            include_apps=getattr(args, "panel", False),
            include_desktop_env=getattr(args, "panel", False),
        )
        if getattr(args, "waybar", False):
            _print_json(format_waybar_payload(snap))
        elif getattr(args, "json", False) or getattr(args, "panel", False):
            _print_json(snap)
        else:
            _print_status_human(snap)
        return 0

    if cmd == "doctor":
        report = run_doctor(sys_adapter)
        if args.json:
            _print_json(report)
        else:
            _print_doctor_human(report)
        return 0 if report["ok"] else 1

    if cmd in ("eco", "hybrid", "gaming"):
        res = set_software_profile(sys_adapter, cmd, request_hardware_switch=args.hardware)
        if args.json:
            _print_json(res)
        else:
            if res.get("ok"):
                print(f"GPU profile set to {cmd.title()}.")
                if res.get("power_profile_message"):
                    print(f"  {res['power_profile_message']}")
                for w in res.get("warnings", []):
                    print(f"  Warning: {w}")
                if res.get("hardware_message"):
                    print(f"  {res['hardware_message']}")
            else:
                print(f"Error: {res.get('error', 'Failed to switch profile')}", file=sys.stderr)
        return 0 if res.get("ok") else 1

    if cmd == "hardware-toggle":
        res = launch_hardware_mode_toggle(sys_adapter)
        if args.json:
            _print_json(res)
        else:
            print(res.get("message") if res.get("ok") else f"Error: {res.get('error')}")
        return 0 if res.get("ok") else 1

    if cmd == "launch":
        res = launch_application(
            sys_adapter,
            args.target,
            restart_launcher=args.restart_launcher,
            spawn_watcher=not args.no_watcher,
        )
        if args.json:
            _print_json(res)
        else:
            if res.get("ok"):
                print(res.get("message", "Launched."))
            else:
                print(res.get("message") or res.get("error", "Launch failed."), file=sys.stderr)
        return 0 if res.get("ok") else 2 if res.get("needs_confirmation") else 1

    if cmd == "monitor":
        res = open_gpu_monitor(sys_adapter)
        if args.json:
            _print_json(res)
        else:
            print(f"Opened {res.get('tool')}" if res.get("ok") else f"Error: {res.get('error')}")
        return 0 if res.get("ok") else 1

    if cmd == "apps":
        if args.action == "set":
            if not args.desktop_id or not args.preference:
                print("Usage: omarchy-gpu-manager apps set <desktop_id> <default|igpu|nvidia>", file=sys.stderr)
                return 2
            res = set_app_preference(args.desktop_id, args.preference, home=sys_adapter.home)
            if args.json:
                _print_json(res)
            else:
                print(res.get("message") if res.get("ok") else f"Error: {res.get('error')}")
            return 0 if res.get("ok") else 1
        apps = discover_applications(home=sys_adapter.home, include_all=args.all)
        if args.json:
            _print_json({"ok": True, "apps": apps})
        else:
            _print_apps_human(apps)
        return 0

    if cmd == "config":
        if args.action == "set":
            if not args.key or args.value is None:
                print("Usage: omarchy-gpu-manager config set <key> <value>", file=sys.stderr)
                return 2
            res = update_setting(sys_adapter, args.key, args.value)
            if args.json:
                _print_json(res)
            else:
                print(f"{args.key} = {res.get('value')}" if res.get("ok") else f"Error: {res.get('error')}")
            return 0 if res.get("ok") else 1
        snap = collect_status(sys_adapter)
        if args.json:
            _print_json({"ok": True, "config": snap["config"]})
        else:
            for k, v in snap["config"].items():
                print(f"{k}: {v}")
        return 0

    if cmd == "restore":
        res = restore_after_gaming(sys_adapter, notify=False)
        if args.json:
            _print_json(res)
        else:
            print(f"Restored software profile: {res.get('restored_software_profile') or 'unchanged'}")
            if res.get("restored_power_profile"):
                print(f"  {res['restored_power_profile']}")
        return 0

    if cmd == "watch-session":
        watch_gaming_session(sys_adapter, app=args.app, poll_interval=args.interval)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
