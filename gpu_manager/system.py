"""Hardware discovery, battery-safe sysfs inspection, NVIDIA metrics, and power profiles.

CRITICAL BATTERY SAFETY INVARIANT:
- Never invoke `lspci` on polling paths (reads PCI config space and wakes suspended dGPU).
- Never invoke `nvidia-smi` when the dedicated GPU is suspended (D3cold/D3hot/suspended)
  or disabled (Integrated mode / missing PCI device).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import load_hardware_cache, sanitize_text, save_hardware_cache

VENDOR_NAMES = {
    "0x10de": "NVIDIA",
    "0x1002": "AMD",
    "0x8086": "Intel",
}

PCI_IDS_PATHS = (
    Path("/usr/share/hwdata/pci.ids"),
    Path("/usr/share/misc/pci.ids"),
    Path("/usr/share/pci.ids"),
)


@dataclass
class CmdResult:
    returncode: int
    stdout: str
    stderr: str


class SystemAdapter:
    """Injectable system boundary for clean unit testing with mocked hardware."""

    def __init__(
        self,
        sys_pci_dir: Path | None = None,
        sys_power_dir: Path | None = None,
        proc_dir: Path | None = None,
        acpi_profile_path: Path | None = None,
        omarchy_path: Path | None = None,
        pci_ids_paths: tuple[Path, ...] | None = None,
        home: Path | None = None,
    ) -> None:
        self.sys_pci_dir = sys_pci_dir or Path("/sys/bus/pci/devices")
        self.sys_power_dir = sys_power_dir or Path("/sys/class/power_supply")
        self.proc_dir = proc_dir or Path("/proc")
        self.acpi_profile_path = acpi_profile_path or Path("/sys/firmware/acpi/platform_profile")
        self.omarchy_path = omarchy_path or Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))
        self.pci_ids_paths = pci_ids_paths or PCI_IDS_PATHS
        self.home = home

    def which(self, binary: str) -> str | None:
        return shutil.which(binary)

    def run(
        self,
        cmd: list[str],
        timeout: float = 3.0,
        env: dict[str, str] | None = None,
    ) -> CmdResult:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                check=False,
            )
            return CmdResult(proc.returncode, proc.stdout or "", proc.stderr or "")
        except FileNotFoundError:
            return CmdResult(127, "", f"command not found: {cmd[0]}")
        except subprocess.TimeoutExpired:
            return CmdResult(124, "", f"timeout running: {cmd[0]}")
        except OSError as exc:
            return CmdResult(1, "", str(exc))

    def spawn_detached(
        self,
        cmd: list[str],
        env: dict[str, str] | None = None,
    ) -> int:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return proc.pid

    def read_text(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None

    def read_bytes(self, path: Path) -> bytes | None:
        try:
            return path.read_bytes()
        except OSError:
            return None


def lookup_pci_names(
    pairs: list[tuple[str, str]],
    pci_ids_paths: tuple[Path, ...] = PCI_IDS_PATHS,
) -> dict[tuple[str, str], str]:
    """Resolve (vendor_hex, device_hex) names directly from pci.ids without waking any GPU."""
    wanted = {
        (v.lower().replace("0x", "").zfill(4), d.lower().replace("0x", "").zfill(4))
        for v, d in pairs
    }
    if not wanted:
        return {}
    wanted_vendors = {v for v, _ in wanted}
    found: dict[tuple[str, str], str] = {}
    vendor_names: dict[str, str] = {}

    ids_file = next((p for p in pci_ids_paths if p.is_file()), None)
    if ids_file is None:
        return {}

    current_vendor: str | None = None
    try:
        with ids_file.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                if not raw_line or raw_line.startswith("#"):
                    continue
                if raw_line.startswith("C "):
                    break
                if not raw_line[0].isspace():
                    parts = raw_line.strip().split(None, 1)
                    if len(parts) == 2 and len(parts[0]) == 4:
                        vid = parts[0].lower()
                        current_vendor = vid if vid in wanted_vendors else None
                        if current_vendor:
                            vendor_names[vid] = parts[1].strip()
                    else:
                        current_vendor = None
                elif current_vendor and raw_line.startswith("\t") and not raw_line.startswith("\t\t"):
                    parts = raw_line.strip().split(None, 1)
                    if len(parts) == 2 and len(parts[0]) == 4:
                        did = parts[0].lower()
                        key = (current_vendor, did)
                        if key in wanted:
                            found[key] = _clean_pci_device_name(
                                vendor_names.get(current_vendor, ""),
                                parts[1].strip(),
                            )
                            if len(found) == len(wanted):
                                break
    except OSError:
        return {}

    return found


def _clean_pci_device_name(vendor_name: str, device_name: str) -> str:
    """Format a concise, human-friendly GPU model name from pci.ids strings."""
    bracket = re.search(r"\[([^\]]+)\]", device_name)
    short_vendor = (
        "NVIDIA"
        if "nvidia" in vendor_name.lower()
        else "AMD"
        if "amd" in vendor_name.lower() or "ati" in vendor_name.lower()
        else "Intel"
        if "intel" in vendor_name.lower()
        else vendor_name.split()[0] if vendor_name else ""
    )
    if bracket:
        model = bracket.group(1).strip()
        if short_vendor and not model.lower().startswith(short_vendor.lower()):
            return f"{short_vendor} {model}"
        return model
    if short_vendor and not device_name.lower().startswith(short_vendor.lower()):
        return f"{short_vendor} {device_name}"
    return device_name


def scan_pci_gpus(adapter: SystemAdapter, use_cache: bool = True) -> list[dict[str, Any]]:
    """Inspect display controllers purely from sysfs (zero PCI config wakeups)."""
    gpus: list[dict[str, Any]] = []
    if not adapter.sys_pci_dir.is_dir():
        return gpus

    entries = sorted(adapter.sys_pci_dir.iterdir(), key=lambda p: p.name)
    pairs_to_lookup: list[tuple[str, str]] = []

    cache = load_hardware_cache(adapter.home) if use_cache else None
    cached_names: dict[str, str] = {}
    if cache and isinstance(cache.get("pci_names"), dict):
        cached_names = {str(k): str(v) for k, v in cache["pci_names"].items()}

    for dev in entries:
        pci_class = adapter.read_text(dev / "class")
        if not pci_class or not pci_class.startswith("0x03"):
            continue
        vendor = (adapter.read_text(dev / "vendor") or "").lower()
        device = (adapter.read_text(dev / "device") or "").lower()
        driver_link = dev / "driver"
        driver = None
        try:
            if driver_link.is_symlink() or driver_link.exists():
                driver = driver_link.resolve().name
        except OSError:
            driver = None

        runtime_status = adapter.read_text(dev / "power" / "runtime_status") or "unknown"
        power_state = adapter.read_text(dev / "power_state") or "unknown"
        boot_vga = adapter.read_text(dev / "boot_vga") == "1"

        vendor_short = VENDOR_NAMES.get(vendor, vendor)
        is_nvidia = vendor == "0x10de"
        is_amd = vendor == "0x1002"
        is_intel = vendor == "0x8086"
        role = "dgpu" if is_nvidia or (not boot_vga and len(gpus) > 0 and not is_amd) else "igpu"
        if is_amd and boot_vga:
            role = "igpu"
        elif is_nvidia:
            role = "dgpu"
        elif is_amd:
            role = "igpu"
        elif is_intel:
            role = "igpu"

        key = f"{vendor}:{device}"
        if key not in cached_names and vendor and device:
            pairs_to_lookup.append((vendor, device))

        gpus.append(
            {
                "bdf": dev.name,
                "vendor_id": vendor,
                "device_id": device,
                "vendor": vendor_short,
                "class": pci_class,
                "driver": driver,
                "runtime_status": runtime_status,
                "power_state": power_state,
                "boot_vga": boot_vga,
                "role": role,
                "name": cached_names.get(key, f"{vendor_short} GPU ({device})"),
            }
        )

    if pairs_to_lookup:
        resolved = lookup_pci_names(pairs_to_lookup, adapter.pci_ids_paths)
        updated = False
        for gpu in gpus:
            vid = gpu["vendor_id"].replace("0x", "").zfill(4)
            did = gpu["device_id"].replace("0x", "").zfill(4)
            if (vid, did) in resolved:
                name = sanitize_text(resolved[(vid, did)], max_len=96)
                gpu["name"] = name
                cached_names[f"{gpu['vendor_id']}:{gpu['device_id']}"] = name
                updated = True
        if updated and use_cache:
            new_cache = cache if isinstance(cache, dict) else {}
            new_cache["pci_names"] = cached_names
            new_cache["updated_at"] = int(time.time())
            save_hardware_cache(new_cache, adapter.home)

    return gpus


def is_dgpu_awake(dgpu: dict[str, Any] | None) -> bool:
    """Return True ONLY when querying nvidia-smi will not wake a suspended dGPU."""
    if not dgpu:
        return False
    if dgpu.get("driver") not in ("nvidia", "nvidia_drm"):
        return False
    runtime = (dgpu.get("runtime_status") or "").lower()
    pstate = (dgpu.get("power_state") or "").upper()
    if runtime in ("suspended", "suspending", "resuming"):
        return False
    if pstate in ("D3COLD", "D3HOT", "D3", "UNKNOWN"):
        # If runtime_status is explicitly active and power_state is unknown (some kernels),
        # allow only when runtime_status == "active".
        if pstate == "UNKNOWN" and runtime == "active":
            return True
        return False
    return runtime == "active" or (runtime == "unsupported" and pstate == "D0")


def query_supergfx(adapter: SystemAdapter) -> dict[str, Any]:
    """Read hardware GPU mode and pending actions from supergfxctl."""
    info: dict[str, Any] = {
        "available": False,
        "mode": None,
        "supported_modes": [],
        "pending_action": None,
        "pending_mode": None,
        "restart_required": False,
        "error": None,
    }
    if not adapter.which("supergfxctl"):
        return info

    info["available"] = True
    mode_res = adapter.run(["supergfxctl", "-g"], timeout=2.5)
    if mode_res.returncode == 0 and mode_res.stdout.strip():
        info["mode"] = sanitize_text(mode_res.stdout.strip(), max_len=40)
    else:
        info["error"] = sanitize_text(mode_res.stderr or "supergfxd unavailable", max_len=120)
        return info

    sup_res = adapter.run(["supergfxctl", "-s"], timeout=2.5)
    if sup_res.returncode == 0 and sup_res.stdout.strip():
        raw = sup_res.stdout.strip().strip("[]")
        info["supported_modes"] = [
            sanitize_text(item.strip(), max_len=32)
            for item in raw.split(",")
            if item.strip()
        ]

    pend_res = adapter.run(["supergfxctl", "-P"], timeout=2.5)
    if pend_res.returncode == 0 and pend_res.stdout.strip():
        pending = sanitize_text(pend_res.stdout.strip(), max_len=64)
        info["pending_mode"] = pending
        if pending.lower() not in ("unknown", "none", "no action required", ""):
            info["restart_required"] = True

    act_res = adapter.run(["supergfxctl", "-p"], timeout=2.5)
    if act_res.returncode == 0 and act_res.stdout.strip():
        action = sanitize_text(act_res.stdout.strip(), max_len=64)
        info["pending_action"] = action
        if any(tok in action.lower() for tok in ("logout", "reboot", "restart")):
            info["restart_required"] = True

    return info


def query_power_supply(adapter: SystemAdapter) -> dict[str, Any]:
    """Read AC charger and main battery status from sysfs."""
    result: dict[str, Any] = {
        "on_ac": None,
        "battery_present": False,
        "battery_percent": None,
        "battery_status": None,
    }
    if not adapter.sys_power_dir.is_dir():
        return result

    for entry in sorted(adapter.sys_power_dir.iterdir(), key=lambda p: p.name):
        ps_type = (adapter.read_text(entry / "type") or "").lower()
        name = entry.name
        if ps_type == "mains":
            online = adapter.read_text(entry / "online")
            if online in ("0", "1"):
                result["on_ac"] = online == "1"
        elif ps_type == "battery" and name.startswith(("BAT", "CMB")):
            cap = adapter.read_text(entry / "capacity")
            status = adapter.read_text(entry / "status")
            result["battery_present"] = True
            if cap and cap.isdigit():
                result["battery_percent"] = int(cap)
            if status:
                result["battery_status"] = sanitize_text(status, max_len=32)

    if result["on_ac"] is None and result["battery_status"]:
        result["on_ac"] = result["battery_status"].lower() != "discharging"
    return result


def query_power_profile(adapter: SystemAdapter) -> dict[str, Any]:
    """Detect active power profile and writable backend (asusctl > powerprofilesctl > acpi)."""
    info: dict[str, Any] = {
        "backend": None,
        "active": None,
        "available": [],
        "writable": False,
        "ac_profile": None,
        "battery_profile": None,
    }

    # 1. Try powerprofilesctl first if unmasked & responding
    if adapter.which("powerprofilesctl"):
        res = adapter.run(["powerprofilesctl", "get"], timeout=2.0)
        if res.returncode == 0 and res.stdout.strip():
            info["backend"] = "powerprofilesctl"
            info["active"] = sanitize_text(res.stdout.strip().lower(), max_len=32)
            info["writable"] = True
            list_res = adapter.run(["powerprofilesctl", "list"], timeout=2.0)
            if list_res.returncode == 0:
                profs = re.findall(r"^\s*[* ]\s*([a-zA-Z0-9-]+):\s*$", list_res.stdout, re.M)
                info["available"] = [p.lower() for p in profs] or [
                    "power-saver",
                    "balanced",
                    "performance",
                ]
            return info

    # 2. ASUS ROG laptops on Omarchy often use asusctl (asusd) with power-profiles-daemon masked
    if adapter.which("asusctl"):
        res = adapter.run(["asusctl", "profile", "get"], timeout=2.0)
        if res.returncode == 0 and res.stdout.strip():
            info["backend"] = "asusctl"
            info["writable"] = True
            for line in res.stdout.splitlines():
                m_act = re.search(r"Active profile:\s*(\S+)", line, re.I)
                if m_act:
                    info["active"] = sanitize_text(m_act.group(1).lower(), max_len=32)
                m_ac = re.search(r"AC profile\s+(\S+)", line, re.I)
                if m_ac:
                    info["ac_profile"] = sanitize_text(m_ac.group(1).lower(), max_len=32)
                m_bat = re.search(r"Battery profile\s+(\S+)", line, re.I)
                if m_bat:
                    info["battery_profile"] = sanitize_text(m_bat.group(1).lower(), max_len=32)
            list_res = adapter.run(["asusctl", "profile", "list"], timeout=2.0)
            if list_res.returncode == 0 and list_res.stdout.strip():
                profs = [
                    sanitize_text(line.strip().lower(), max_len=32)
                    for line in list_res.stdout.splitlines()
                    if line.strip() and not line.strip().lower().startswith("available")
                ]
                info["available"] = [p for p in profs if p in ("quiet", "balanced", "performance")]
            if not info["available"]:
                info["available"] = ["quiet", "balanced", "performance"]
            return info

    # 3. Fallback: kernel ACPI platform_profile
    acpi_val = adapter.read_text(adapter.acpi_profile_path)
    if acpi_val:
        info["backend"] = "acpi"
        info["active"] = sanitize_text(acpi_val.lower(), max_len=32)
        choices = adapter.read_text(adapter.acpi_profile_path.with_name("platform_profile_choices"))
        if choices:
            info["available"] = [c.strip().lower() for c in choices.split() if c.strip()]
        info["writable"] = os.access(adapter.acpi_profile_path, os.W_OK)

    return info


def set_power_profile(adapter: SystemAdapter, target: str) -> tuple[bool, str]:
    """Set system power profile using whichever backend is active and supported."""
    current = query_power_profile(adapter)
    backend = current.get("backend")
    normalized = target.strip().lower()

    if backend == "powerprofilesctl":
        mapping = {
            "eco": "power-saver",
            "quiet": "power-saver",
            "power-saver": "power-saver",
            "low-power": "power-saver",
            "balanced": "balanced",
            "hybrid": "balanced",
            "performance": "performance",
            "gaming": "performance",
        }
        chosen = mapping.get(normalized, normalized)
        if adapter.which("omarchy-powerprofiles-set"):
            res = adapter.run(["omarchy-powerprofiles-set", "autodetect", chosen], timeout=3.0)
        else:
            res = adapter.run(["powerprofilesctl", "set", chosen], timeout=3.0)
        if res.returncode == 0:
            return True, f"Power profile set to {chosen}"
        return False, sanitize_text(res.stderr or "Failed to set power profile")

    if backend == "asusctl":
        mapping = {
            "eco": "Quiet",
            "quiet": "Quiet",
            "power-saver": "Quiet",
            "low-power": "Quiet",
            "balanced": "Balanced",
            "hybrid": "Balanced",
            "performance": "Performance",
            "gaming": "Performance",
        }
        chosen = mapping.get(normalized, "Balanced")
        res = adapter.run(["asusctl", "profile", "set", chosen], timeout=3.0)
        if res.returncode == 0:
            return True, f"ASUS power profile set to {chosen}"
        return False, sanitize_text(res.stderr or "Failed to set ASUS power profile")

    return False, "No writable power profile backend available"


def _parse_float(raw: str) -> float | None:
    s = raw.strip()
    if not s or s.upper() in ("N/A", "[N/A]", "[NOT SUPPORTED]", "NOT SUPPORTED", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_int(raw: str) -> int | None:
    val = _parse_float(raw)
    return int(round(val)) if val is not None else None


def query_nvidia_metrics(
    adapter: SystemAdapter,
    dgpu: dict[str, Any] | None,
) -> dict[str, Any]:
    """Query live NVIDIA metrics & processes ONLY if dGPU is already awake."""
    result: dict[str, Any] = {
        "queried": False,
        "available": False,
        "error": None,
        "name": dgpu.get("name") if dgpu else None,
        "driver_version": None,
        "utilization_gpu": None,
        "temperature_c": None,
        "memory_used_mib": None,
        "memory_total_mib": None,
        "power_draw_w": None,
        "power_limit_w": None,
        "pstate": None,
        "processes": [],
    }

    if not dgpu:
        return result

    # Load cached static metadata (name / driver / total vram) for suspended display
    cache = load_hardware_cache(adapter.home) or {}
    nv_cache = cache.get("nvidia_static") if isinstance(cache.get("nvidia_static"), dict) else {}
    if nv_cache:
        result["driver_version"] = nv_cache.get("driver_version")
        result["memory_total_mib"] = nv_cache.get("memory_total_mib")
        if nv_cache.get("name"):
            result["name"] = nv_cache["name"]

    if not is_dgpu_awake(dgpu):
        # BATTERY SAFETY: Never touch nvidia-smi while suspended/disabled!
        return result

    if not adapter.which("nvidia-smi"):
        result["error"] = "nvidia-smi not installed"
        return result

    result["queried"] = True
    res = adapter.run(
        [
            "nvidia-smi",
            "--query-gpu=name,driver_version,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,power.limit,pstate",
            "--format=csv,noheader,nounits",
        ],
        timeout=2.5,
    )
    if res.returncode != 0 or not res.stdout.strip():
        result["error"] = sanitize_text(res.stderr or "nvidia-smi query failed", max_len=140)
        return result

    first_line = res.stdout.strip().splitlines()[0]
    parts = [p.strip() for p in first_line.split(",")]
    if len(parts) < 9:
        result["error"] = "Unexpected nvidia-smi output format"
        return result

    result["available"] = True
    result["name"] = sanitize_text(parts[0], max_len=96)
    result["driver_version"] = sanitize_text(parts[1], max_len=32)
    result["utilization_gpu"] = _parse_int(parts[2])
    result["temperature_c"] = _parse_int(parts[3])
    result["memory_used_mib"] = _parse_int(parts[4])
    result["memory_total_mib"] = _parse_int(parts[5])
    result["power_draw_w"] = _parse_float(parts[6])
    result["power_limit_w"] = _parse_float(parts[7])
    pstate = sanitize_text(parts[8], max_len=16)
    result["pstate"] = None if pstate.upper() in ("N/A", "[N/A]", "") else pstate

    # Persist static NVIDIA facts for honest display while suspended later
    if (
        nv_cache.get("name") != result["name"]
        or nv_cache.get("driver_version") != result["driver_version"]
        or nv_cache.get("memory_total_mib") != result["memory_total_mib"]
    ):
        cache["nvidia_static"] = {
            "name": result["name"],
            "driver_version": result["driver_version"],
            "memory_total_mib": result["memory_total_mib"],
        }
        cache["updated_at"] = int(time.time())
        save_hardware_cache(cache, adapter.home)

    result["processes"] = query_nvidia_processes(adapter)
    return result


def query_nvidia_processes(adapter: SystemAdapter) -> list[dict[str, Any]]:
    """Collect active graphics and compute processes using the NVIDIA GPU."""
    by_pid: dict[int, dict[str, Any]] = {}

    # 1. pmon captures graphics (G) and compute (C) apps including Vulkan/DirectX games
    pmon = adapter.run(["nvidia-smi", "pmon", "-c", "1"], timeout=2.5)
    if pmon.returncode == 0 and pmon.stdout:
        for line in pmon.stdout.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            cols = stripped.split()
            if len(cols) < 10 or not cols[1].isdigit():
                continue
            pid = int(cols[1])
            ptype = sanitize_text(cols[2], max_len=8)
            sm = _parse_int(cols[3])
            cmd = sanitize_text(" ".join(cols[9:]), max_len=96)
            by_pid[pid] = {
                "pid": pid,
                "type": ptype,
                "sm_percent": sm,
                "memory_mib": None,
                "name": cmd,
                "cmdline": _read_proc_cmdline(adapter, pid) or cmd,
            }

    # 2. query-compute-apps and query-accounted/apps for VRAM usage
    apps = adapter.run(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,process_name,used_memory",
            "--format=csv,noheader,nounits",
        ],
        timeout=2.5,
    )
    if apps.returncode == 0 and apps.stdout:
        for line in apps.stdout.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 3 or not parts[0].isdigit():
                continue
            pid = int(parts[0])
            pname = sanitize_text(Path(parts[1]).name or parts[1], max_len=96)
            mem = _parse_int(parts[2])
            if pid in by_pid:
                by_pid[pid]["memory_mib"] = mem
            else:
                by_pid[pid] = {
                    "pid": pid,
                    "type": "C",
                    "sm_percent": None,
                    "memory_mib": mem,
                    "name": pname,
                    "cmdline": _read_proc_cmdline(adapter, pid) or pname,
                }

    # 3. Also inspect XML-free `nvidia-smi` process table fallback for graphics VRAM
    # only if any graphics process is missing VRAM
    if any(p["memory_mib"] is None for p in by_pid.values()):
        plain = adapter.run(["nvidia-smi"], timeout=2.5)
        if plain.returncode == 0 and plain.stdout:
            for line in plain.stdout.splitlines():
                m = re.match(
                    r"^\|\s*\d+\s+\S+\s+\S+\s+(\d+)\s+([CG+]+)\s+(.+?)\s+(\d+)MiB\s*\|$",
                    line.strip(),
                )
                if m:
                    pid = int(m.group(1))
                    mem = int(m.group(4))
                    if pid in by_pid and by_pid[pid]["memory_mib"] is None:
                        by_pid[pid]["memory_mib"] = mem

    return sorted(by_pid.values(), key=lambda p: (-(p["memory_mib"] or 0), p["pid"]))


def _read_proc_cmdline(adapter: SystemAdapter, pid: int) -> str | None:
    raw = adapter.read_bytes(adapter.proc_dir / str(pid) / "cmdline")
    if not raw:
        return None
    parts = [p.decode("utf-8", errors="replace") for p in raw.split(b"\x00") if p]
    return sanitize_text(" ".join(parts), max_len=240) if parts else None


def detect_desktop_environment(adapter: SystemAdapter) -> dict[str, Any]:
    """Detect Omarchy version, active bar implementation (Quickshell vs Waybar), and theme."""
    omarchy_version = None
    if adapter.which("omarchy"):
        ver_res = adapter.run(["omarchy", "version"], timeout=1.5)
        if ver_res.returncode == 0 and ver_res.stdout.strip():
            omarchy_version = ver_res.stdout.strip().splitlines()[0]
    if not omarchy_version:
        omarchy_version = adapter.read_text(adapter.omarchy_path / "version")
    quickshell_running = adapter.run(["pgrep", "-x", "quickshell"], timeout=1.5).returncode == 0
    waybar_running = adapter.run(["pgrep", "-x", "waybar"], timeout=1.5).returncode == 0

    bar_backend = "unknown"
    if quickshell_running or (adapter.omarchy_path / "shell" / "shell.qml").is_file():
        bar_backend = "omarchy-shell"
    elif waybar_running or adapter.which("waybar"):
        bar_backend = "waybar"

    theme = None
    if adapter.which("omarchy-theme-current"):
        res = adapter.run(["omarchy-theme-current"], timeout=1.5)
        if res.returncode == 0 and res.stdout.strip():
            theme = sanitize_text(res.stdout.strip(), max_len=64)

    return {
        "omarchy_version": sanitize_text(omarchy_version, max_len=32) if omarchy_version else None,
        "bar_backend": bar_backend,
        "quickshell_running": quickshell_running,
        "waybar_running": waybar_running,
        "theme": theme,
        "has_omarchy_gpu_toggle": bool(adapter.which("omarchy-device-gpu-hybrid") or adapter.which("omarchy-toggle-hybrid-gpu")),
        "has_prime_run": bool(adapter.which("prime-run")),
        "has_vulkaninfo": bool(adapter.which("vulkaninfo")),
        "has_nvtop": bool(adapter.which("nvtop")),
    }
