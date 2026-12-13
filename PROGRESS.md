# Progress Log — Omarchy GPU Manager

## 2026-12-14 — Release `v0.1.0`

### Milestones Completed
1. **Discovery & Architecture**: Audited host system (Omarchy 4.6.1-1 on Hyprland, AMD Radeon 680M + NVIDIA RTX 3050 Mobile, `supergfxctl`, `asusctl`, `epic-games-launcher-bin`). Identified that `power-profiles-daemon` is masked on this ASUS ROG host while `asusctl` (`asusd`) actively controls `Quiet`/`Balanced`/`Performance`.
2. **Backend & CLI**: Built pure-stdlib Python backend (`gpu_manager/`) and `omarchy-gpu-manager` CLI. Verified zero `nvidia-smi` calls when dGPU is suspended and zero `lspci` invocations anywhere.
3. **Native QML Plugin & Waybar**: Built Omarchy 4 `Panel.qml` (`KeyboardPanel` + `WidgetButton` + `Service.qml` + `Model.js` + `i18n/en.json`) and Waybar fallback (`waybar/`).
4. **Visual & Contrast Polish**: Inspected rendered screenshots across all 6 bar states (`OFF`, `IDLE`, `ACTIVE`, `EXPANDED`, `ERR`, `RESTART`) and all 3 live panel tabs (`Overview`, `Apps`, `Settings`). Refined monochrome theme contrast using `Style.selectedStateColor(...)` and moved power/AC status to prevent Hero truncation.
5. **Testing & Security Review**: Added 19 automated tests covering hardware mocking, zero-wakeup guarantees, desktop entry preservation/rollback, Fortnite wrong-GPU detection & NVIDIA verification, markup neutralization, path-traversal containment, and isolated install/uninstall idempotency.
6. **Live Integration**: Installed plugin cleanly to `~/.config/omarchy/plugins/mohanx13.gpu-manager/`, validated with `omarchy plugin validate`, placed beside system indicators on the right bar preserving all existing widgets, verified `omarchy-gpu-manager doctor` (9/9 OK), and verified live panel IPC + PRIME Vulkan device enumeration.

### Key Architectural Decisions
- **Sysfs + `pci.ids` instead of `lspci`**: Prevents waking a runtime-suspended (`D3cold`) dGPU during polling.
- **Software Profiles vs. Hardware Modes**: Keeps Hyprland stable on the AMD iGPU at all times while software profiles coordinate power + PRIME; hardware switching strictly delegates to `omarchy-device-gpu-hybrid` with active-process protection.
- **Strict NVIDIA Verification for Fortnite**: Never reports Fortnite as using NVIDIA from profile state alone; cross-checks live `nvidia-smi pmon` / compute PIDs against `/proc`.
- **Zero Symlinks in Plugin Dir**: `install.sh` copies plugin assets cleanly so `omarchy plugin validate` always succeeds.
