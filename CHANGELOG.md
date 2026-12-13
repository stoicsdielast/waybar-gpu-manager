# Changelog

All notable changes to **Omarchy GPU Manager** are documented in this file.

## [1.0.0] - 2026-12-14

### Added
- Native Omarchy 4 Quickshell bar widget (`Panel.qml`, `Service.qml`, `Model.js`, `manifest.json`, `i18n/en.json`).
- Battery-safe hybrid GPU backend reading sysfs PCI state and `/usr/share/hwdata/pci.ids` directly without waking a suspended dGPU via `lspci` or `nvidia-smi`.
- Interactive native `KeyboardPanel` with Overview, Apps, and Settings tabs, compact progress bars, keyboard shortcuts, and live theme switching.
- First-class Fortnite & Epic Games Launcher integration: NVIDIA PRIME offload launch, detection of already-running launcher without PRIME + user-confirmed restart, real NVIDIA process rendering verification, and automatic post-gaming profile restoration.
- Per-application GPU preference manager with safe, reversible user-level `.desktop` overrides in `~/.local/share/applications/`.
- Power profile integration supporting both `asusctl` (ASUS ROG laptops) and `powerprofilesctl` / `omarchy-powerprofiles-set`.
- Companion CLI `omarchy-gpu-manager` (`status`, `doctor`, `eco`, `hybrid`, `gaming`, `launch`, `monitor`, `apps`, `config`, `restore`).
- Legacy Waybar custom module (`waybar/module.jsonc`, `waybar/style.css`, `scripts/waybar-gpu.sh`).
- Reversible, idempotent `install.sh` and `uninstall.sh` with automatic configuration backup and baseline capture.
- Comprehensive mocked unit and installer test suite (`tests/`).
