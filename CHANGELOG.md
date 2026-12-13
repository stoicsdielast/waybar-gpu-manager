# Changelog

All notable changes to **Omarchy GPU Manager** are documented in this file.

## [0.1.0] - 2026-12-14

### Added
- Native Omarchy 4 Quickshell bar widget and 3-tab `KeyboardPanel` (`Panel.qml`, `Service.qml`, `Model.js`, `manifest.json`, `i18n/en.json`).
- Battery-safe hybrid GPU backend reading sysfs PCI state and `/usr/share/hwdata/pci.ids` directly without waking a suspended dGPU via `lspci` or `nvidia-smi`.
- Power profile backend supporting both `asusctl` (ASUS ROG laptops) and `powerprofilesctl` / `omarchy-powerprofiles-set`.
- Three software profiles (`Eco`, `Hybrid`, `Gaming`) distinct from hardware GPU modes (`supergfxctl` / `omarchy-device-gpu-hybrid`), with active-process safety locks.
- First-class Fortnite & Epic Games Launcher integration: NVIDIA PRIME offload launch, detection of already-running launcher without PRIME + user-confirmed restart, live NVIDIA process rendering verification, and automatic post-gaming profile restoration.
- Per-application GPU preference manager with safe, reversible user-level `.desktop` overrides in `~/.local/share/applications/`.
- Companion CLI `omarchy-gpu-manager` (`status`, `doctor`, `eco`, `hybrid`, `gaming`, `launch`, `monitor`, `apps`, `config`, `restore`).
- Legacy Waybar custom module (`waybar/module.jsonc`, `waybar/style.css`, `scripts/waybar-gpu.sh`).
- Reversible, idempotent `install.sh` and `uninstall.sh` with automatic configuration backup and baseline capture.
- 19 unit, security, markup-safety, and installer tests (`tests/`) plus `TASKS.md`, `PROGRESS.md`, and `HANDOFF.md`.

### Fixed
- Monochrome theme bar contrast via `Style.selectedStateColor` so active GPU states remain high-contrast on themes such as Vantablack.
- Moved power profile and AC/battery readout onto the secondary overview line to avoid hero elision on long GPU model names.
