# HyperOS Debloater & Battery Manager

A lightweight desktop GUI utility for **Xiaomi, POCO, and Redmi** phones — inspired by *Xiaomi ADB/Fastboot Tools* and upgraded for **HyperOS 4.0 / Android 17**.

Built with pure **Python 3 + Tkinter** (zero third-party runtime packages required).

---

## Features
- **3-Column Desktop Layout:** Device Info & live Status Log on the left · Tabbed Debloater / Restore / Battery & Doze / Health views in the center · Quick Tools & Display controls on the right.
- **HyperOS 4.0 / Android 17 Ready:** On HyperOS 4, non-root `pm uninstall --user 0` and `pm disable-user` are blocked for system apps. The app automatically detects this and applies the safe reversible fallback: **`pm suspend` + `appops` (`RUN_IN_BACKGROUND`, `RUN_ANY_IN_BACKGROUND`, `WAKE_LOCK` = `ignore`) + standby bucket `restricted` + `force-stop`**.
- **Safe by Design:**
  - Never touches **Work Profiles** (strictly targets `User 0`).
  - Auto-protects **shared `uid:1000`** packages and critical system services (`securitycenter`, `powerkeeper`, `core`, `finddevice`, `updater`, etc.).
- **One-Click Safe Battery Preset:** Debloats Tier 1 ads/telemetry/Meta bloat, applies high-impact battery/privacy settings, and removes bloat from the **Doze Whitelist**.
- **Backup & Restore:** Export/import full `.json` snapshots or restore any package in one click from the **Restore / Enabler** tab.
- **Live Battery & CPU Diagnostics:** Spot runaway indexing (e.g. Google Photos after an OS update) and high screen-off drain.
- **Display & Device Tools:** Change/reset DPI and resolution, restart ADB, reboot to System/Recovery/Bootloader.

---

## Quick Start (Windows EXE — No Python Needed)
1. Download **`HyperOS_Debloater.exe`** from the [Releases](https://github.com/tusharind007/hyperos-debloater-battery-manager/releases) page.
2. Install Android SDK Platform-Tools (`adb`) — or place a `platform-tools` folder right beside the `.exe`:
   ```powershell
   winget install --id Google.PlatformTools --exact --source winget
   ```
3. On your phone: enable **Developer Options** → turn on **USB Debugging**, connect via USB, and tap **Allow**.
4. Double-click **`HyperOS_Debloater.exe`**.

## Run From Source (Windows / macOS / Linux)
1. **Prerequisites:** Python 3.10+ (with Tkinter) and `adb` (`platform-tools`).
2. **Run the app:** Double-click `Run_GUI.bat` on Windows, or run `python main.py`.

---

## Build a Shareable Standalone `.exe` (Windows)
So friends/community members don't even need Python installed:
```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```
Output: `dist\HyperOS_Debloater.exe`.

> **Tip:** Copy the `platform-tools` folder next to `HyperOS_Debloater.exe` in a zip archive, and anyone can extract and double-click it with zero setup!

---

## Files
- `main.py` — GUI launcher (with Windows DPI scaling support)
- `gui.py` — 3-column Tkinter/ttk desktop interface
- `adb_engine.py` — Thread-safe ADB wrapper & HyperOS 4.0 smart engine
- `packages_db.json` — Editable curated Xiaomi/POCO/Meta bloatware & battery settings catalog
- `Run_GUI.bat` — Windows double-click launcher
- `build_exe.ps1` — PyInstaller standalone EXE builder
- `LICENSE` — MIT License

---

## Disclaimer
Always keep a backup snapshot before modifying unfamiliar packages. Only User 0 packages are modified, and every action performed by this app is reversible. Use at your own discretion.
