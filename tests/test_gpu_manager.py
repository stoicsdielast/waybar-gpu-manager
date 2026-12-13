"""Comprehensive mocked unit & integration tests for Omarchy GPU Manager."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gpu_manager.apps import (
    MANAGED_MARKER,
    build_exec_for_preference,
    discover_applications,
    revert_all_managed_overrides,
    set_app_preference,
    strip_gpu_env_prefix,
)
from gpu_manager.cli import main as cli_main
from gpu_manager.config import escape_markup, load_config, sanitize_text
from gpu_manager.gaming import (
    build_prime_env,
    enter_gaming_mode,
    has_prime_env,
    inspect_fortnite_runtime,
    launch_fortnite,
    restore_after_gaming,
)
from gpu_manager.service import (
    collect_status,
    format_waybar_payload,
    launch_hardware_mode_toggle,
    run_doctor,
    set_software_profile,
)
from gpu_manager.system import CmdResult, SystemAdapter


class MockAdapter(SystemAdapter):
    """Fully deterministic mock system boundary tracking every command invoked."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.home_dir = tmp / "home"
        self.home_dir.mkdir(parents=True, exist_ok=True)
        self.pci_dir = tmp / "sys_pci"
        self.pci_dir.mkdir(parents=True, exist_ok=True)
        self.power_dir = tmp / "sys_power"
        self.power_dir.mkdir(parents=True, exist_ok=True)
        self.proc_root = tmp / "proc"
        self.proc_root.mkdir(parents=True, exist_ok=True)
        self.omarchy_dir = tmp / "omarchy"
        self.omarchy_dir.mkdir(parents=True, exist_ok=True)
        (self.omarchy_dir / "version").write_text("4.6.1-1\n", encoding="utf-8")
        self.pci_ids = tmp / "pci.ids"
        self.pci_ids.write_text(
            "1002  Advanced Micro Devices, Inc. [AMD/ATI]\n"
            "\t1681  Rembrandt [Radeon 680M]\n"
            "10de  NVIDIA Corporation\n"
            "\t25a2  GA107M [GeForce RTX 3050 Mobile]\n",
            encoding="utf-8",
        )
        super().__init__(
            sys_pci_dir=self.pci_dir,
            sys_power_dir=self.power_dir,
            proc_dir=self.proc_root,
            acpi_profile_path=tmp / "platform_profile",
            omarchy_path=self.omarchy_dir,
            pci_ids_paths=(self.pci_ids,),
            home=self.home_dir,
        )
        self.binaries: dict[str, str] = {
            "supergfxctl": "/usr/bin/supergfxctl",
            "asusctl": "/usr/bin/asusctl",
            "nvidia-smi": "/usr/bin/nvidia-smi",
            "prime-run": "/usr/bin/prime-run",
            "nvtop": "/usr/bin/nvtop",
            "EpicGamesLauncher": "/usr/bin/EpicGamesLauncher",
            "steam": "/usr/bin/steam",
            "omarchy-device-gpu-hybrid": "/usr/share/omarchy/bin/omarchy-device-gpu-hybrid",
            "omarchy-notification-send": "/usr/share/omarchy/bin/omarchy-notification-send",
            "omarchy": "/usr/share/omarchy/bin/omarchy",
            "omarchy-theme-current": "/usr/share/omarchy/bin/omarchy-theme-current",
        }
        self.cmd_log: list[list[str]] = []
        self.spawn_log: list[tuple[list[str], dict[str, str] | None]] = []
        self.responses: dict[tuple[str, ...], CmdResult] = {
            ("supergfxctl", "-g"): CmdResult(0, "Hybrid\n", ""),
            ("supergfxctl", "-s"): CmdResult(0, "[Integrated, Hybrid, Vfio]\n", ""),
            ("supergfxctl", "-P"): CmdResult(0, "Unknown\n", ""),
            ("supergfxctl", "-p"): CmdResult(0, "No action required\n", ""),
            ("asusctl", "profile", "get"): CmdResult(
                0, "Active profile: Balanced\nAC profile Performance\nBattery profile Quiet\n", ""
            ),
            ("asusctl", "profile", "list"): CmdResult(0, "Quiet\nBalanced\nPerformance\n", ""),
            ("asusctl", "profile", "set", "Performance"): CmdResult(0, "", ""),
            ("asusctl", "profile", "set", "Balanced"): CmdResult(0, "", ""),
            ("asusctl", "profile", "set", "Quiet"): CmdResult(0, "", ""),
            ("omarchy", "version"): CmdResult(0, "4.6.1-1\n", ""),
            ("omarchy-theme-current",): CmdResult(0, "Vantablack\n", ""),
            ("pgrep", "-x", "quickshell"): CmdResult(0, "1737\n", ""),
            ("pgrep", "-x", "waybar"): CmdResult(1, "", ""),
        }
        self.nvidia_query_result = CmdResult(
            0,
            "NVIDIA GeForce RTX 3050 Laptop GPU, 620.85.02, 78, 72, 2400, 4096, 42.5, 50.0, P0\n",
            "",
        )
        self.nvidia_pmon_result = CmdResult(
            0,
            "# gpu pid type sm mem enc dec jpg ofa command\n"
            "  0 4242 G 78 45 - - - - FortniteClient\n",
            "",
        )
        self.nvidia_compute_result = CmdResult(0, "", "")
        self.nvidia_plain_result = CmdResult(
            0,
            "|    0   N/A  N/A      4242      G   FortniteClient      2200MiB |\n",
            "",
        )

    def add_pci_gpu(
        self,
        bdf: str,
        vendor: str,
        device: str,
        driver: str | None,
        runtime_status: str = "active",
        power_state: str = "D0",
        boot_vga: bool = False,
    ) -> None:
        dev = self.pci_dir / bdf
        (dev / "power").mkdir(parents=True, exist_ok=True)
        (dev / "class").write_text("0x030000\n", encoding="utf-8")
        (dev / "vendor").write_text(f"{vendor}\n", encoding="utf-8")
        (dev / "device").write_text(f"{device}\n", encoding="utf-8")
        (dev / "power" / "runtime_status").write_text(f"{runtime_status}\n", encoding="utf-8")
        (dev / "power_state").write_text(f"{power_state}\n", encoding="utf-8")
        (dev / "boot_vga").write_text("1\n" if boot_vga else "0\n", encoding="utf-8")
        if driver:
            drv_target = self.tmp / "drivers" / driver
            drv_target.mkdir(parents=True, exist_ok=True)
            link = dev / "driver"
            if link.is_symlink() or link.exists():
                link.unlink()
            link.symlink_to(drv_target)

    def set_power_supply(self, on_ac: bool = True, battery_pct: int = 85) -> None:
        ac = self.power_dir / "AC0"
        ac.mkdir(parents=True, exist_ok=True)
        (ac / "type").write_text("Mains\n", encoding="utf-8")
        (ac / "online").write_text("1\n" if on_ac else "0\n", encoding="utf-8")
        bat = self.power_dir / "BAT0"
        bat.mkdir(parents=True, exist_ok=True)
        (bat / "type").write_text("Battery\n", encoding="utf-8")
        (bat / "capacity").write_text(f"{battery_pct}\n", encoding="utf-8")
        (bat / "status").write_text("Charging\n" if on_ac else "Discharging\n", encoding="utf-8")

    def add_proc(self, pid: int, comm: str, cmdline: list[str], env: dict[str, str]) -> None:
        p = self.proc_root / str(pid)
        p.mkdir(parents=True, exist_ok=True)
        (p / "comm").write_text(f"{comm}\n", encoding="utf-8")
        (p / "cmdline").write_bytes(b"\x00".join(c.encode() for c in cmdline) + b"\x00")
        (p / "environ").write_bytes(
            b"\x00".join(f"{k}={v}".encode() for k, v in env.items()) + b"\x00"
        )

    def which(self, binary: str) -> str | None:
        return self.binaries.get(binary)

    def run(
        self,
        cmd: list[str],
        timeout: float = 3.0,
        env: dict[str, str] | None = None,
    ) -> CmdResult:
        self.cmd_log.append(list(cmd))
        key = tuple(cmd)
        if key in self.responses:
            return self.responses[key]
        if cmd[0] == "nvidia-smi":
            if len(cmd) == 1:
                return self.nvidia_plain_result
            if "--query-gpu=" in cmd[1]:
                return self.nvidia_query_result
            if cmd[1] == "pmon":
                return self.nvidia_pmon_result
            if "--query-compute-apps=" in cmd[1]:
                return self.nvidia_compute_result
        if cmd[0] in ("omarchy-notification-send", "notify-send"):
            return CmdResult(0, "", "")
        return CmdResult(1, "", f"unmocked: {cmd}")

    def spawn_detached(
        self,
        cmd: list[str],
        env: dict[str, str] | None = None,
    ) -> int:
        self.spawn_log.append((list(cmd), dict(env) if env is not None else None))
        return 99999


class TestGpuManager(unittest.TestCase):
    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.adapter = MockAdapter(self.tmp)
        self.adapter.set_power_supply(on_ac=True, battery_pct=92)
        self.sys_apps = self.tmp / "usr_apps"
        self.sys_apps.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self.td.cleanup()

    def _add_hybrid_gpus(self, dgpu_runtime: str = "active", dgpu_pstate: str = "D0", dgpu_driver: str | None = "nvidia") -> None:
        self.adapter.add_pci_gpu("0000:08:00.0", "0x1002", "0x1681", "amdgpu", "active", "D0", boot_vga=True)
        self.adapter.add_pci_gpu("0000:01:00.0", "0x10de", "0x25a2", dgpu_driver, dgpu_runtime, dgpu_pstate, boot_vga=False)

    def test_hybrid_detection_and_active_metrics(self) -> None:
        self._add_hybrid_gpus("active", "D0")
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertTrue(snap["hybrid_detected"])
        self.assertEqual(snap["igpu"]["name"], "AMD Radeon 680M")
        self.assertEqual(snap["dgpu"]["name"], "NVIDIA GeForce RTX 3050 Laptop GPU")
        self.assertEqual(snap["widget"]["code"], "active")
        self.assertEqual(snap["widget"]["label"], "GPU 78%")
        self.assertEqual(snap["dgpu"]["temperature_c"], 72)
        self.assertEqual(snap["dgpu"]["memory_used_mib"], 2400)
        self.assertEqual(snap["dgpu"]["power_draw_w"], 42.5)
        # lspci must NEVER be called
        self.assertFalse(any(c[0] == "lspci" for c in self.adapter.cmd_log))

    def test_suspended_dgpu_never_calls_nvidia_smi(self) -> None:
        self._add_hybrid_gpus("suspended", "D3cold")
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertEqual(snap["widget"]["code"], "idle")
        self.assertEqual(snap["widget"]["label"], "GPU IDLE")
        self.assertFalse(snap["dgpu"]["awake"])
        self.assertFalse(snap["dgpu"]["queried_live"])
        self.assertFalse(snap["dgpu"]["metrics_available"])
        self.assertIsNone(snap["dgpu"]["utilization_gpu"])
        # CRITICAL BATTERY INVARIANT: zero nvidia-smi and zero lspci calls!
        self.assertFalse(any(c[0] == "nvidia-smi" for c in self.adapter.cmd_log))
        self.assertFalse(any(c[0] == "lspci" for c in self.adapter.cmd_log))

    def test_disabled_integrated_gpu_state(self) -> None:
        self.adapter.add_pci_gpu("0000:08:00.0", "0x1002", "0x1681", "amdgpu", "active", "D0", boot_vga=True)
        self.adapter.responses[("supergfxctl", "-g")] = CmdResult(0, "Integrated\n", "")
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertEqual(snap["widget"]["code"], "off")
        self.assertEqual(snap["widget"]["label"], "GPU OFF")
        self.assertFalse(any(c[0] == "nvidia-smi" for c in self.adapter.cmd_log))

    def test_pending_restart_state(self) -> None:
        self._add_hybrid_gpus("suspended", "D3cold")
        self.adapter.responses[("supergfxctl", "-p")] = CmdResult(0, "Logout required\n", "")
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertEqual(snap["widget"]["code"], "restart")
        self.assertEqual(snap["widget"]["label"], "GPU RESTART")
        self.assertTrue(snap["hardware_mode"]["restart_required"])

    def test_missing_nvidia_driver_reports_error(self) -> None:
        self._add_hybrid_gpus("active", "D0", dgpu_driver=None)
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertEqual(snap["widget"]["code"], "error")
        self.assertEqual(snap["widget"]["label"], "GPU ERR")
        self.assertFalse(any(c[0] == "nvidia-smi" for c in self.adapter.cmd_log))

    def test_nvidia_smi_failure_handled_gracefully(self) -> None:
        self._add_hybrid_gpus("active", "D0")
        self.adapter.nvidia_query_result = CmdResult(124, "", "timeout running: nvidia-smi")
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertEqual(snap["widget"]["code"], "error")
        self.assertEqual(snap["widget"]["label"], "GPU ERR")
        self.assertFalse(snap["dgpu"]["metrics_available"])
        self.assertIn("timeout", snap["dgpu"]["error"])

    def test_missing_optional_dependencies_degrade_gracefully(self) -> None:
        self._add_hybrid_gpus("suspended", "D3cold")
        self.adapter.binaries.clear()
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["widget"]["label"], "GPU IDLE")
        report = run_doctor(self.adapter, search_dirs=[self.sys_apps])
        self.assertIn(report["overall"], ("ok", "warn"))

    def test_waybar_json_and_markup_sanitization(self) -> None:
        self._add_hybrid_gpus("active", "D0")
        self.adapter.nvidia_query_result = CmdResult(
            0,
            '<img src="https://example.invalid/tracker"> RTX 3050, 620.85.02, 78, 72, 1024, 4096, 35.2, 50.0, P0\n',
            "",
        )
        snap = collect_status(self.adapter, search_dirs=[self.sys_apps])
        wb = format_waybar_payload(snap)
        self.assertEqual(wb["text"], "GPU 78%")
        self.assertNotIn("<img", wb["tooltip"])
        self.assertIn("&lt;img", wb["tooltip"])
        # Verify JSON serializable
        encoded = json.dumps(wb)
        self.assertIsInstance(json.loads(encoded), dict)

    def test_safe_desktop_entry_overrides_and_rollback(self) -> None:
        desktop = self.sys_apps / "epic-games-launcher.desktop"
        original_text = (
            "[Desktop Entry]\n"
            "Name=Epic Games Launcher\n"
            "Comment=Official Launcher\n"
            "Exec=EpicGamesLauncher --arg \"with spaces\" %u\n"
            "Icon=EpicGamesLauncher\n"
            "Type=Application\n"
            "Categories=Game;\n"
            "StartupWMClass=EpicGamesLauncher\n"
            "\n"
            "[Desktop Action Store]\n"
            "Name=Open Store\n"
            "Exec=EpicGamesLauncher com.epicgames.launcher://store\n"
        )
        desktop.write_text(original_text, encoding="utf-8")

        # Discover
        apps = discover_applications(home=self.adapter.home, search_dirs=[self.adapter.home / ".local/share/applications", self.sys_apps])
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["desktop_id"], "epic-games-launcher.desktop")
        self.assertEqual(apps[0]["preference"], "default")

        # Set NVIDIA override
        res = set_app_preference("epic-games-launcher.desktop", "nvidia", home=self.adapter.home, search_dirs=[self.sys_apps])
        self.assertTrue(res["ok"])
        self.assertTrue(res["restart_app_notice"])
        # System desktop entry MUST remain untouched!
        self.assertEqual(desktop.read_text(encoding="utf-8"), original_text)

        user_override = self.adapter.home / ".local" / "share" / "applications" / "epic-games-launcher.desktop"
        self.assertTrue(user_override.is_file())
        override_text = user_override.read_text(encoding="utf-8")
        self.assertIn(MANAGED_MARKER, override_text)
        self.assertIn("__NV_PRIME_RENDER_OFFLOAD=1", override_text)
        self.assertIn("%u", override_text)
        self.assertIn('"with spaces"', override_text)
        self.assertIn("Icon=EpicGamesLauncher", override_text)
        self.assertIn("[Desktop Action Store]", override_text)
        self.assertIn("com.epicgames.launcher://store", override_text)

        # Switching to iGPU must NOT double-wrap
        res2 = set_app_preference("epic-games-launcher.desktop", "igpu", home=self.adapter.home, search_dirs=[self.sys_apps])
        self.assertTrue(res2["ok"])
        igpu_text = user_override.read_text(encoding="utf-8")
        self.assertIn("DRI_PRIME=0", igpu_text)
        self.assertNotIn("__GLX_VENDOR_LIBRARY_NAME=nvidia", igpu_text)
        self.assertEqual(igpu_text.count("env "), 2)  # once in main entry, once in Action

        # Preference persists in config
        self.assertEqual(load_config(self.adapter.home)["app_preferences"]["epic-games-launcher.desktop"], "igpu")

        # Revert to default cleans up user override cleanly
        res3 = set_app_preference("epic-games-launcher.desktop", "default", home=self.adapter.home, search_dirs=[self.sys_apps])
        self.assertTrue(res3["ok"])
        self.assertFalse(user_override.exists())
        self.assertNotIn("epic-games-launcher.desktop", load_config(self.adapter.home)["app_preferences"])

    def test_preexisting_user_override_backed_up_and_restored(self) -> None:
        desktop = self.sys_apps / "steam.desktop"
        desktop.write_text("[Desktop Entry]\nName=Steam\nExec=/usr/bin/steam %U\nType=Application\nCategories=Game;\n", encoding="utf-8")
        user_apps = self.adapter.home / ".local" / "share" / "applications"
        user_apps.mkdir(parents=True, exist_ok=True)
        user_file = user_apps / "steam.desktop"
        custom_user_content = "[Desktop Entry]\nName=My Custom Steam\nExec=/usr/bin/steam -bigpicture %U\nType=Application\nCategories=Game;\n"
        user_file.write_text(custom_user_content, encoding="utf-8")

        res = set_app_preference("steam.desktop", "nvidia", home=self.adapter.home, search_dirs=[user_apps, self.sys_apps])
        self.assertTrue(res["ok"])
        self.assertIn("-bigpicture", user_file.read_text(encoding="utf-8"))
        self.assertIn("__NV_PRIME_RENDER_OFFLOAD=1", user_file.read_text(encoding="utf-8"))

        reverted = revert_all_managed_overrides(home=self.adapter.home)
        self.assertEqual(reverted, ["steam.desktop"])
        self.assertEqual(user_file.read_text(encoding="utf-8"), custom_user_content)

    def test_fortnite_detection_wrong_gpu_confirmation_and_verification(self) -> None:
        self._add_hybrid_gpus("active", "D0")
        (self.adapter.home / "Games" / "Fortnite").mkdir(parents=True, exist_ok=True)
        # Running Epic launcher WITHOUT PRIME env
        self.adapter.add_proc(88157, "EpicGamesLaunch", ["/usr/lib/epic-games-launcher/EpicGamesLauncher"], {"HOME": str(self.adapter.home)})
        # Running FortniteClient that matches NVIDIA PID 4242
        self.adapter.add_proc(4242, "FortniteClient", ["/home/user/Games/Fortnite/FortniteClient-Win64-Shipping.exe"], build_prime_env({"HOME": str(self.adapter.home)}))

        rt = inspect_fortnite_runtime(self.adapter, [{"pid": 4242, "name": "FortniteClient", "cmdline": "FortniteClient"}], search_dirs=[self.sys_apps])
        self.assertTrue(rt["epic_installed"])
        self.assertTrue(rt["fortnite_installed"])
        self.assertTrue(rt["epic_running"])
        self.assertTrue(rt["epic_wrong_gpu"])
        self.assertTrue(rt["fortnite_running"])
        self.assertTrue(rt["fortnite_verified_nvidia"])

        # Without NVIDIA process evidence, Fortnite must NOT be claimed as NVIDIA verified!
        rt_unverified = inspect_fortnite_runtime(self.adapter, [], search_dirs=[self.sys_apps])
        self.assertTrue(rt_unverified["fortnite_running"])
        self.assertFalse(rt_unverified["fortnite_verified_nvidia"])

        # Launching Fortnite while Epic runs on wrong GPU asks for confirmation (does NOT kill!)
        launch_res = launch_fortnite(self.adapter, restart_launcher=False, spawn_watcher=False, search_dirs=[self.sys_apps])
        self.assertFalse(launch_res["ok"])
        self.assertTrue(launch_res["needs_confirmation"])
        self.assertEqual(launch_res["reason"], "epic_wrong_gpu")
        self.assertEqual(len(self.adapter.spawn_log), 0)

        # When Epic is NOT running, launches cleanly with PRIME env inherited
        (self.adapter.proc_root / "88157" / "cmdline").unlink()
        launch_ok = launch_fortnite(self.adapter, restart_launcher=False, spawn_watcher=False, search_dirs=[self.sys_apps])
        self.assertTrue(launch_ok["ok"])
        self.assertEqual(len(self.adapter.spawn_log), 1)
        cmd, spawned_env = self.adapter.spawn_log[0]
        self.assertEqual(cmd[0], "prime-run")
        self.assertTrue(has_prime_env(spawned_env or {}))

    def test_gaming_mode_battery_warning_and_profile_restoration(self) -> None:
        self._add_hybrid_gpus("suspended", "D3cold")
        self.adapter.set_power_supply(on_ac=False, battery_pct=42)

        res = enter_gaming_mode(self.adapter, app_name="Fortnite", notify=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["profile"], "gaming")
        self.assertTrue(any("battery" in w.lower() for w in res["warnings"]))
        self.assertIn(["asusctl", "profile", "set", "Performance"], self.adapter.cmd_log)

        restored = restore_after_gaming(self.adapter, notify=False)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["restored_software_profile"], "hybrid")
        self.assertIn(["asusctl", "profile", "set", "Balanced"], self.adapter.cmd_log)

    def test_hardware_switch_blocked_while_gpu_app_running(self) -> None:
        self._add_hybrid_gpus("active", "D0")
        res = launch_hardware_mode_toggle(self.adapter)
        self.assertFalse(res["ok"])
        self.assertIn("Close active GPU applications", res["error"])
        self.assertEqual(len(self.adapter.spawn_log), 0)

    def test_strip_and_build_exec_preserves_field_codes(self) -> None:
        orig = 'obs --startrecording "%f"'
        wrapped = build_exec_for_preference(orig, "nvidia")
        self.assertIn("__NV_PRIME_RENDER_OFFLOAD=1", wrapped)
        self.assertIn("%f", wrapped)
        cleaned = strip_gpu_env_prefix(wrapped)
        self.assertEqual(cleaned, "obs --startrecording %f")

    def test_cli_json_commands(self) -> None:
        import contextlib
        import io

        self._add_hybrid_gpus("suspended", "D3cold")
        for args in (
            ["status", "--json"],
            ["status", "--waybar"],
            ["doctor", "--json"],
            ["eco", "--json"],
            ["hybrid", "--json"],
            ["config", "set", "show_temperature_in_bar", "true", "--json"],
            ["config", "get", "--json"],
            ["restore", "--json"],
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(args, adapter=self.adapter)
            self.assertEqual(rc, 0, msg=f"CLI failed for {args}")
            parsed = json.loads(buf.getvalue())
            self.assertIsInstance(parsed, dict)

    def test_desktop_id_path_traversal_is_contained(self) -> None:
        res = set_app_preference(
            "../../etc/passwd",
            "nvidia",
            home=self.adapter.home,
            search_dirs=[self.sys_apps],
        )
        self.assertFalse(res["ok"])
        self.assertIn("not found", res["error"].lower())


if __name__ == "__main__":
    unittest.main()
