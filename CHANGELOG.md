# Changelog

All notable changes to **HyperOS Debloater & Battery Manager** will be documented in this file.

## [1.2.0] - 2026-12-24
### Added
- **Update notifications (GitHub Releases):** Non-blocking startup check displays an in-app banner with **View & Download** / **Dismiss** buttons whenever a newer release is published (never auto-downloads or overwrites the EXE).
- Added **Help → Check for Updates...** and toggleable **Help → Check for Updates on Startup** (saved locally in `%LOCALAPPDATA%\HyperOS_Debloater\config.json`).
- Added unit tests for semver parsing, URL trust validation, and offline handling (`tests/test_updater.py`).

## [1.1.0] - 2026-12-24
### Added
- **One-click official Platform-Tools (ADB) downloader (Option A):** When ADB is missing, the app offers to download Google's official `platform-tools-latest-*.zip` directly from `https://dl.google.com/android/repository/` into `platform-tools/` beside the app (with zip-slip protection, writable-dir fallback to `%LOCALAPPDATA%\HyperOS_Debloater`, and executable bit restoration on macOS/Linux).
- Added **Download Official ADB** button in Quick Tools / Device menu.
- Added unit tests for official URL enforcement and zip-slip protection.

## [1.0.0] - 2026-12-24
### Added
- 3-column Tkinter desktop GUI modeled after *Xiaomi ADB/Fastboot Tools* (Device Info + live log, tabbed manager, Quick Tools panel).
- **HyperOS 4.0 / Android 17 Smart Debloater:** Automatically falls back to `pm suspend` + `appops` (`RUN_IN_BACKGROUND`, `RUN_ANY_IN_BACKGROUND`, `WAKE_LOCK` = `ignore`) + `restricted` standby bucket + `force-stop` when non-root uninstall/disable is blocked.
- **OS & version compatibility gating:** Detects HyperOS 4+, HyperOS 1–3, legacy Android (<10), and non-Xiaomi devices with clear guidance.
- **Hardened safety rules:** Strictly targets `User 0` (never touches Work Profiles), auto-protects shared `uid:1000` packages, and enforces an expanded `protected_prefixes` list across debloat, uninstall, and Doze whitelist operations.
- **Mid-operation USB disconnect handling:** Idempotent commands with clean batch abort and recovery guidance on transport loss.
- **Battery & Doze manager:** Toggle 13 battery/privacy settings and clean bloatware from the Doze whitelist.
- **Live Battery & CPU Health tab:** Inspect `batterystats` summary and top CPU processes.
- **Backup & Restore:** Export/import `.json` snapshots and one-click restore tab.
- **Display & Device tools:** DPI / resolution controls, ADB server restart, reboot modes.
- **Build & verification:** PyInstaller `--noupx` build script generating `SHA256SUMS.txt`.
- **Tests, CI & community files:** Unit tests (`tests/test_adb_engine.py`), GitHub Actions CI workflow, issue templates, `CONTRIBUTING.md`, and `CHANGELOG.md`.
