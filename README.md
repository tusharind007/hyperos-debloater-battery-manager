<p align="left">
  <img src="assets/app.png" alt="HyperOS Debloater & Battery Manager Icon" width="72" />
</p>

# HyperOS Debloater & Battery Manager

[![CI](https://github.com/tusharind007/hyperos-debloater-battery-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/tusharind007/hyperos-debloater-battery-manager/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tusharind007/hyperos-debloater-battery-manager)](https://github.com/tusharind007/hyperos-debloater-battery-manager/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

HyperOS Debloater & Battery Manager is a desktop GUI utility for **Xiaomi, POCO, and Redmi** phones — inspired by *Xiaomi ADB/Fastboot Tools* and built for **HyperOS 4.0 / Android 17** (no root required).

Built with pure **Python 3 + Tkinter** (zero third-party runtime packages required).

---

## Features
- **3-Column Desktop Layout:** Device Info & live Status Log on the left · Tabbed Debloater / Restore / Battery & Doze / Health views in the center · Quick Tools & Display controls on the right.
- **HyperOS 4.0 / Android 17 Smart Debloater:** When non-root `pm uninstall --user 0` and `pm disable-user` are blocked on system apps, the app automatically falls back to reversible **`pm suspend` + `appops` (`RUN_IN_BACKGROUND`, `RUN_ANY_IN_BACKGROUND`, `WAKE_LOCK` = `ignore`) + standby bucket `restricted` + `force-stop`**.
- **HyperOS / Android Version Gating:** Detects HyperOS 4+, HyperOS 1–3 (classic/hybrid mode), older Android (<10), and non-Xiaomi devices, displaying clear compatibility notices in the Device Info panel and log.
- **Safe by Design:**
  - Strictly targets **`User 0`** — never touches Work Profiles (e.g. `User 10`).
  - Auto-protects shared **`uid:1000`** packages and critical system prefixes (`android`, `com.android.phone`, `com.android.providers.*`, `com.miui.securitycenter`, `com.miui.powerkeeper`, `com.google.android.gms`, etc.) across debloat, uninstall, and Doze whitelist operations.
- **Disconnect-Safe Batches:** Every command is idempotent; if USB drops mid-operation, the batch aborts cleanly, reports progress, and lets you reconnect and re-run safely.
- **One-Click Safe Battery Preset:** Debloats Tier 1 ads/telemetry/Meta bloat, applies high-impact battery/privacy settings, and removes bloat from the **Doze Whitelist**.
- **Backup & Restore:** Export/import full `.json` snapshots or restore any package in one click from the **Restore / Enabler** tab.
- **Live Battery & CPU Diagnostics:** Spot runaway indexing (e.g. Google Photos after an OS update) and high screen-off drain.
- **Display & Device Tools:** Change/reset DPI and resolution, restart ADB, reboot to System/Recovery/Bootloader.

---

## Quick Start (Windows EXE — No Python Needed)
1. Download **`HyperOS_Debloater.exe`** (and `SHA256SUMS.txt`) from the [Releases](https://github.com/tusharind007/hyperos-debloater-battery-manager/releases) page.
2. Double-click **`HyperOS_Debloater.exe`** — if ADB (`platform-tools`) isn't installed yet, the app offers a **one-click download directly from Google's official server** (`https://dl.google.com/android/repository/platform-tools-latest-windows.zip`, ~8 MB) into a `platform-tools/` folder beside the app.
   *(Or install manually: `winget install --id Google.PlatformTools --exact --source winget`.)*
3. On your phone: enable **Developer Options** → turn on **USB Debugging**, connect via USB, and tap **Allow**.
4. Click **Refresh Device**.

### ADB Lookup Order
`adb_engine.py` looks for `adb` in this order (and never bundles Google's binary inside the EXE):
1. `platform-tools/adb(.exe)` next to `HyperOS_Debloater.exe` (or the project folder)
2. User-writable fallback folder (`%LOCALAPPDATA%\HyperOS_Debloater\platform-tools` if the app folder is read-only)
3. `adb` in your system `PATH`
4. Common WinGet / Android SDK install directories (`%LOCALAPPDATA%\Microsoft\WinGet\Packages\...`, `%LOCALAPPDATA%\Android\Sdk\platform-tools`, `C:\platform-tools`, etc.)
5. Manual override anytime via **Device → Select Custom adb.exe...**

## Run From Source (Windows / macOS / Linux)
1. **Prerequisites:** Python 3.10+ (with Tkinter) and `adb` (`platform-tools`).
2. **Run the app:** Double-click `Run_GUI.bat` on Windows, or run `python main.py`.

---

## Antivirus False Positives, SmartScreen & Integrity Verification
Because current releases are **unsigned, freshly built PyInstaller executables** that invoke `adb`, Windows Defender SmartScreen may show *"Windows protected your PC"* on first launch (click **More info → Run anyway**, or run from source with `python main.py`).

- Builds use PyInstaller **`--noupx`** (no UPX packer) to reduce false positives.
- Every release ships with **`SHA256SUMS.txt`**. Verify your download in PowerShell:
  ```powershell
  Get-FileHash .\HyperOS_Debloater.exe -Algorithm SHA256
  ```
  Compare the output to the matching line in `SHA256SUMS.txt`.
- Automated Windows builds are defined in [.github/workflows/release.yml](.github/workflows/release.yml) for full build provenance.

## Code Signing Policy
This open-source project is preparing to apply for free code signing via [SignPath Foundation](https://signpath.org/). Until approved, all binaries are unsigned and verifiable via `SHA256SUMS.txt` or built directly from source.

- **Committers & reviewers:** Repository maintainer (`tusharind007`).
- **Build environment:** GitHub-hosted `windows-latest` runners via GitHub Actions.
- **Privacy:** This program does not transfer user data to any external server; see the transparency section below for the only two optional HTTPS endpoints.

## How to Verify This Is Safe
The entire codebase is small, readable, and has **zero third-party runtime dependencies** — no telemetry, no analytics, and no automatic binary downloading/self-replacement. Only two official HTTPS endpoints can ever be contacted:
1. `https://api.github.com/repos/tusharind007/hyperos-debloater-battery-manager/releases/latest` — read-only version check for the **update available** notification banner (disable anytime via **Help → Check for Updates on Startup**).
2. `https://dl.google.com/android/repository/platform-tools-latest-*.zip` — official ADB download, triggered *only* when you explicitly click **Download Official ADB**.
- [main.py](main.py) — Launches the Tk window (Windows DPI awareness only).
- [gui.py](gui.py) — Desktop UI only; delegates all device actions to `adb_engine.py`.
- [adb_engine.py](adb_engine.py) — Every ADB command issued by the app is visible here:
  - **Read-only:** `adb devices`, `getprop`, `uptime`, `dumpsys battery|display|batterystats|cpuinfo|deviceidle|package`, `pm list packages|users`, `settings get`, `cmd appops get`, `wm density|size`.
  - **User-triggered changes (User 0 only):** `pm disable-user`, `pm uninstall -k --user 0`, `pm suspend` / `pm unsuspend`, `pm enable`, `cmd package install-existing`, `cmd appops set` (`RUN_IN_BACKGROUND`, `RUN_ANY_IN_BACKGROUND`, `WAKE_LOCK`), `am set-standby-bucket`, `am force-stop`, `settings put`, `dumpsys deviceidle whitelist +/-`, `wm density|size`, `adb reboot`.
- [packages_db.json](packages_db.json) — Curated package list, battery settings, and `protected_prefixes` blocklist.

---

## Build Locally (Windows)
```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```
Produces `dist\HyperOS_Debloater.exe` (built with `--noupx`) and `dist\SHA256SUMS.txt`.

## Running Tests
```bash
python -m unittest discover -s tests -v
```

---

## Contributing & Changelog
- See [CONTRIBUTING.md](CONTRIBUTING.md) to report bugs or submit tested package entries for your Xiaomi / POCO / Redmi model.
- See [CHANGELOG.md](CHANGELOG.md) for release history.
- Licensed under the [MIT License](LICENSE).

## Disclaimer
Always export a JSON backup snapshot before modifying unfamiliar packages. Only User 0 packages are modified, and every action performed by this app is reversible. Use at your own discretion.
