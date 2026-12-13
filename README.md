# Omarchy GPU Manager

A native, battery-safe hybrid GPU management plugin and companion CLI for **Omarchy Linux** (AMD/Intel iGPU + NVIDIA dGPU laptops such as the ASUS ROG Flow X13).

## Features

- **Native Omarchy 4 Bar Widget & Keyboard Panel**: Sits on the right section of the Omarchy bar, follows active themes live, supports multi-monitor scaling, and displays clear state indicators (`GPU OFF`, `GPU IDLE`, `GPU 78%`, `GPU 78% · 72°C`, `GPU ERR`, `GPU RESTART`).
- **Battery-Safe Monitoring**: Reads PCI runtime power state from sysfs (`D0` / `D3cold`) and resolves device names from `pci.ids` without calling `lspci` or waking a suspended NVIDIA GPU with `nvidia-smi`.
- **Interactive Control Panel**:
  - **Left-click**: Open GPU Overview (iGPU/dGPU info, hardware mode, runtime state, utilization/temperature/VRAM bars, power draw, driver version, charger status, active GPU processes).
  - **Right-click**: Open Settings & Advanced Controls (gaming automation toggles, bar display options, hardware mode toggle).
  - **Middle-click**: Launch `nvtop` GPU monitor.
- **Software Profiles vs. Hardware Modes**:
  - **Eco**, **Hybrid**, and **Gaming** software profiles keep Hyprland stable on the iGPU while coordinating `asusctl` / `powerprofilesctl` power profiles and PRIME defaults.
  - Hardware mode switching delegates strictly to Omarchy's official `omarchy-device-gpu-hybrid` (`supergfxctl`), blocks switching while GPU apps or games are active, and warns before reboot.
- **First-Class Fortnite & Epic Games Integration**:
  - Discovers Epic Games Launcher and Fortnite installs automatically.
  - Launches with full NVIDIA PRIME render offload environment (`prime-run` + `__NV_PRIME_RENDER_OFFLOAD=1`, `__GLX_VENDOR_LIBRARY_NAME=nvidia`, `__VK_LAYER_NV_optimus=NVIDIA_only`).
  - Detects an already-running Epic Games Launcher missing PRIME environment variables and offers a user-confirmed restart.
  - Verifies Fortnite GPU rendering through live NVIDIA process inspection rather than profile assumptions.
  - Optionally restores the previous power and software profile when the gaming session ends.
- **Per-Application GPU Routing**: Auto-discovers installed launchers, games, and GPU-intensive apps and creates reversible user-level overrides in `~/.local/share/applications/` (never modifying `/usr/share/applications/`).
- **Companion CLI (`omarchy-gpu-manager`)** & **Legacy Waybar Support** (`waybar/`).

## Installation

```bash
chmod +x install.sh uninstall.sh
./install.sh
```

The installer backs up `~/.config/omarchy/shell.json`, records your baseline GPU/power state, copies the plugin into `~/.config/omarchy/plugins/mohanx13.gpu-manager/`, validates it with `omarchy plugin validate`, installs `~/.local/bin/omarchy-gpu-manager`, and places the widget on the right section of your bar without disturbing existing widgets.

## CLI Usage

```bash
omarchy-gpu-manager status
omarchy-gpu-manager status --json
omarchy-gpu-manager doctor
omarchy-gpu-manager eco
omarchy-gpu-manager hybrid
omarchy-gpu-manager gaming
omarchy-gpu-manager launch fortnite
omarchy-gpu-manager launch fortnite --restart-launcher
omarchy-gpu-manager launch steam
omarchy-gpu-manager monitor
omarchy-gpu-manager apps
omarchy-gpu-manager apps set epic-games-launcher.desktop nvidia
omarchy-gpu-manager restore
```

## Launching Fortnite with NVIDIA

1. Click the GPU widget in the bar and press **Launch Fortnite**, or run:
   ```bash
   omarchy-gpu-manager launch fortnite
   ```
2. If Epic Games Launcher is already open without NVIDIA PRIME offload, Omarchy GPU Manager will warn you and ask to confirm restarting it with NVIDIA.
3. Once Fortnite launches, the panel displays a **NVIDIA Verified** badge only when live NVIDIA process telemetry confirms Fortnite is actively rendering on the dedicated GPU.

## Uninstallation & Rollback

```bash
./uninstall.sh
```

Use `./uninstall.sh --restore-backup` to restore the backed-up `shell.json`, or `./uninstall.sh --purge` to also remove config, state, backups, and cache.

## Acknowledgements & References

- [omacom/omarchy](https://github.com/omacom/omarchy) — Omarchy shell plugin API, UI kit, and `omarchy-device-gpu-hybrid`
- [f-iacono/omarchy-gpu-switch](https://github.com/f-iacono/omarchy-gpu-switch) — Inspiration for per-application NVIDIA GPU routing patterns on Omarchy
- [Arch Wiki — PRIME](https://wiki.archlinux.org/title/PRIME) & [Arch Wiki — NVIDIA](https://wiki.archlinux.org/title/NVIDIA)
- [Waybar](https://github.com/Alexays/Waybar) — Legacy custom module compatibility

## License

MIT — see [LICENSE](LICENSE).
