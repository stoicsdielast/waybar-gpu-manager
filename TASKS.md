# Tasks — Omarchy GPU Manager (`v0.1.0`)

## Completed

- [x] **System Discovery**: Detected ASUS ROG Flow X13 hybrid hardware (AMD Radeon 680M iGPU + NVIDIA GeForce RTX 3050 Mobile dGPU), Omarchy 4.6.1-1 Quickshell, `nvidia-open 620.85.02`, `supergfxctl 5.2.7`, `asusctl 6.5.0`, `prime-run`, 32-bit/64-bit Vulkan drivers, Epic Games Launcher, and `~/Games/Fortnite`.
- [x] **Core Hardware & Battery-Safe Monitoring (`gpu_manager/system.py`)**: Sysfs PCI + `/usr/share/hwdata/pci.ids` discovery with hardware caching; strictly blocks `nvidia-smi` when dGPU is suspended (`D3cold`/`D3hot`/`suspended`) or disabled (`Integrated`).
- [x] **Power Profile Abstraction (`gpu_manager/system.py`)**: Unified backend supporting `asusctl` (active when `power-profiles-daemon` is masked), `powerprofilesctl` / `omarchy-powerprofiles-set`, and kernel ACPI fallback.
- [x] **Software Profiles & Safe Hardware Switching (`gpu_manager/service.py`)**: Eco, Hybrid, and Gaming profiles with active-GPU-process guard before delegating hardware switches to `omarchy-device-gpu-hybrid`.
- [x] **Fortnite & Game Launcher Integration (`gpu_manager/gaming.py`)**: Epic Games Launcher + `~/Games/Fortnite` discovery, explicit PRIME offload launch, detection of already-running Epic launcher lacking PRIME with user-confirmed restart, live NVIDIA process verification, and automatic post-session profile restore.
- [x] **Per-Application GPU Routing (`gpu_manager/apps.py`)**: App discovery + reversible user-level `.desktop` overrides in `~/.local/share/applications/` preserving actions, icons, arguments, and field codes.
- [x] **Native Omarchy 4 QML Plugin (`Panel.qml`, `Service.qml`, `Model.js`, `manifest.json`, `i18n/en.json`)**: Compact right-bar indicator (`GPU OFF`, `GPU IDLE`, `GPU 78%`, `GPU 78% · 72°C`, `GPU ERR`, `GPU RESTART`) + native 3-tab `KeyboardPanel` (Overview, Apps, Settings) with dynamic theme switching and markup neutralization.
- [x] **Companion CLI (`bin/omarchy-gpu-manager`, `gpu_manager/cli.py`)**: Full CLI sharing backend logic with the bar widget.
- [x] **Legacy Waybar Support (`waybar/`, `scripts/waybar-gpu.sh`)**: JSON module definition, theme-aware CSS, and safe refresh signal script.
- [x] **Reversible Installer & Uninstaller (`install.sh`, `uninstall.sh`)**: Idempotent installation with `shell.json` backup, baseline GPU/power capture, zero-symlink plugin install, and clean rollback.
- [x] **Testing & Live Verification (`tests/`)**: 19 unit, security, markup, and installer tests + live rendering and PRIME Vulkan verification.

## Future Backlog (Post-`v0.1.0`)

- [ ] Additional locale catalogs in `i18n/` beyond `en.json`
- [ ] Optional OpenGL `glxinfo`/`eglinfo` check in `doctor` when `mesa-utils` is installed
- [ ] Per-game MangoHud / Gamemode optional toggles in Settings
- [ ] Upstream submission to Omarchy community plugin catalog (only after user approval)
