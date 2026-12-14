# Omarchy GPU Manager

A native, battery-safe hybrid GPU management plugin and companion CLI for **Omarchy Linux** (AMD/Intel iGPU + NVIDIA dGPU laptops such as the ASUS ROG Flow X13).

![Omarchy GPU Manager overview showing GPU metrics, profiles, and active processes](docs/gpu-manager-overview.png)

## Features

- **Native Omarchy 4 Bar Widget & Keyboard Panel**: Sits on the right section of the Omarchy bar, follows active themes live, supports multi-monitor scaling, and displays clear state indicators (`GPU OFF`, `GPU IDLE`, `GPU 78%`, `GPU 78% · 72°C`, `GPU ERR`, `GPU RESTART`).
- **Battery-Safe Monitoring**: Reads PCI runtime power state from sysfs (`D0` / `D3cold`) and resolves device names from `pci.ids` without calling `lspci` or waking a suspended NVIDIA GPU with `nvidia-smi`.
- **Interactive Control Panel**:
  - **Left-click**: Open GPU Overview (iGPU/dGPU info, hardware mode, runtime state, utilization/temperature/VRAM bars, power draw, driver version, power profile, charger status, active GPU processes).
  - **Right-click**: Open Settings & Advanced Controls (gaming automation toggles, bar display options, hardware mode toggle).
  - **Middle-click**: Launch `nvtop` GPU monitor.
  - **Keyboard shortcuts**: `Esc` closes, `r` refreshes, `1`/`2`/`3` switches Overview/Apps/Settings tabs, `Tab` switches neighboring bar panels.
- **Software Profiles vs. Hardware Modes**:
  - **Eco**, **Hybrid**, and **Gaming** software profiles keep Hyprland stable on the iGPU while coordinating `asusctl` / `powerprofilesctl` power profiles and PRIME defaults.
  - Hardware mode switching delegates strictly to Omarchy's official `omarchy-device-gpu-hybrid` (`supergfxctl`), blocks switching while GPU apps or games are active, and warns before reboot.
- **First-Class Fortnite & Epic Games Integration**:
  - Discovers Epic Games Launcher and Fortnite installs automatically.
  - Launches with full NVIDIA PRIME render offload environment (`prime-run` + `__NV_PRIME_RENDER_OFFLOAD=1`, `__NV_PRIME_RENDER_OFFLOAD_PROVIDER=NVIDIA-G0`, `__GLX_VENDOR_LIBRARY_NAME=nvidia`, `__VK_LAYER_NV_optimus=NVIDIA_only`).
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

The installer:
1. Backs up `~/.config/omarchy/shell.json` to `~/.local/state/omarchy-gpu-manager/backups/<timestamp>/`.
2. Records your original hardware GPU mode and power profile to `~/.local/state/omarchy-gpu-manager/install-baseline.json`.
3. Copies the plugin cleanly (no symlinks inside the plugin folder) into `~/.config/omarchy/plugins/mohanx13.gpu-manager/`.
4. Validates the manifest via `omarchy plugin validate`.
5. Installs `~/.local/bin/omarchy-gpu-manager`.
6. Adds `mohanx13.gpu-manager` to the right section of your existing bar while preserving all existing widgets.

## Configuration

User settings persist in `~/.config/omarchy-gpu-manager/config.json` and can be toggled from the panel's **Settings** tab or via CLI:

```bash
omarchy-gpu-manager config get
omarchy-gpu-manager config set show_temperature_in_bar true
omarchy-gpu-manager config set active_poll_interval_sec 3
omarchy-gpu-manager config set auto_gaming_mode true
omarchy-gpu-manager config set warn_gaming_on_battery true
```

## CLI Usage

```bash
omarchy-gpu-manager status
omarchy-gpu-manager status --json
omarchy-gpu-manager status --waybar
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
2. If Epic Games Launcher is already open without NVIDIA PRIME offload, Omarchy GPU Manager warns you and asks for confirmation before restarting it with NVIDIA (`--restart-launcher` in CLI or **Restart with NVIDIA** in the panel).
3. Once Fortnite is running, the panel displays a **NVIDIA Verified** badge only when live NVIDIA telemetry (`nvidia-smi pmon` / active GPU PIDs) confirms Fortnite is rendering on the dedicated GPU.

## Legacy Waybar Integration

On older Waybar-based setups, merge `waybar/module.jsonc` into your Waybar config (`modules-right`: `"custom/omarchy-gpu"`) and import `waybar/style.css`. Trigger a safe refresh anytime with `scripts/waybar-gpu.sh --refresh`.

## Troubleshooting

- **Widget not visible after install**: Run `omarchy plugin list` and `omarchy-shell shell reloadPlugins`. Ensure `mohanx13.gpu-manager` is present in `~/.config/omarchy/shell.json`.
- **Metrics show `Suspended`**: This is intentional! When the NVIDIA dGPU enters `D3cold`/`suspended`, Omarchy GPU Manager avoids calling `nvidia-smi` so your laptop stays in low-power battery mode.
- **Power profiles show `asusctl`**: On ASUS ROG laptops where `power-profiles-daemon` is masked, `asusctl` (`asusd`) is used automatically.
- **Hardware switch blocked**: Close any running GPU apps or games shown in **Active GPU Processes** before switching hardware modes via `omarchy-device-gpu-hybrid`.
- **Run diagnostics**: Execute `omarchy-gpu-manager doctor` for a complete health report.

## Uninstallation & Rollback

```bash
./uninstall.sh
```

- `--restore-backup`: Restores the latest pre-install `shell.json` backup.
- `--purge`: Also deletes user config, state, backups, and hardware cache.

## Acknowledgements & References

- [omacom/omarchy](https://github.com/omacom/omarchy) — Omarchy shell plugin API, UI kit, and `omarchy-device-gpu-hybrid`
- [f-iacono/omarchy-gpu-switch](https://github.com/f-iacono/omarchy-gpu-switch) — Inspiration for per-application NVIDIA GPU routing patterns on Omarchy
- [Arch Wiki — PRIME](https://wiki.archlinux.org/title/PRIME) & [Arch Wiki — NVIDIA](https://wiki.archlinux.org/title/NVIDIA)
- [Waybar](https://github.com/Alexays/Waybar) — Legacy custom module compatibility

## License

MIT — see [LICENSE](LICENSE).
