# Handoff — Omarchy GPU Manager (`v0.1.0`)

## Repository & Installation Paths

- **Local Git Repository**: `/home/mohanx13/Work/omarchy-gpu-manager` (local only; no remote configured or pushed)
- **Installed Omarchy Plugin**: `~/.config/omarchy/plugins/mohanx13.gpu-manager/`
- **Installed CLI Binary**: `~/.local/bin/omarchy-gpu-manager`
- **User Config**: `~/.config/omarchy-gpu-manager/config.json`
- **State & Backups**: `~/.local/state/omarchy-gpu-manager/` (contains `shell.json` backup and `install-baseline.json`)
- **Hardware Name Cache**: `~/.cache/omarchy-gpu-manager/hardware.json`

## Current Machine Notes (ASUS ROG Flow X13 GV301)

- **Epic Games Launcher Running Without PRIME**: During live discovery, an existing `EpicGamesLauncher` instance (PID 88157 at discovery time) was detected running without `__NV_PRIME_RENDER_OFFLOAD=1`. Using **Launch Fortnite** in the panel (or `omarchy-gpu-manager launch fortnite --restart-launcher`) will prompt to restart it cleanly with NVIDIA PRIME offload enabled.
- **Power Profiles**: `power-profiles-daemon` is masked on this laptop; `asusctl` is automatically selected as the writable power profile backend (`Quiet` / `Balanced` / `Performance`).
- **Vulkan & OpenGL Diagnostics**: `vulkaninfo` (`vulkan-tools`) is installed and confirmed both `AMD Radeon Graphics (RADV REMBRANDT)` and `NVIDIA GeForce RTX 3050 Laptop GPU` (driver `620.85.02`). `glxinfo` (`mesa-utils`) is not currently installed, so OpenGL renderer verification was not run with `glxinfo` (install `mesa-utils` optionally if desired).

## Remaining Known Limitations

1. **Epic / Fortnite Live In-Game Capture**: Fortnite itself was not launched during automated validation so no existing game session was disrupted; live NVIDIA verification was verified with mocked PIDs and live `nvidia-smi pmon` parsing.
2. **Hardware Mode Switch (`Integrated` ↔ `Hybrid`)**: Intentionally delegates to `omarchy-device-gpu-hybrid` in an interactive terminal because `supergfxctl` changes require `sudo` confirmation and a reboot.
3. **Single Locale Catalog**: Ships `i18n/en.json`; additional translations fall back cleanly to English via `Commons.Translations`.
4. **OpenGL `glxinfo` Optional**: Not installed on the host; PRIME verification uses `vulkaninfo --summary` and `prime-run`.

## Safe Rollback

```bash
cd /home/mohanx13/Work/omarchy-gpu-manager
./uninstall.sh
# Or restore the exact pre-install shell.json backup:
./uninstall.sh --restore-backup
```
