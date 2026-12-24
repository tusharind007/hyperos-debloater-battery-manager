"""Thread-safe ADB engine for HyperOS / MIUI debloating and battery tuning.

Supports both classic MIUI/HyperOS (pm uninstall/disable-user) and
HyperOS 4.0 / Android 17 (smart suspend + appops + standby-bucket fallback).
Strictly targets User 0 by default so Work Profiles (e.g. User 10) stay untouched.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


PLATFORM_TOOLS_URLS: Dict[str, str] = {
    "win32": "https://dl.google.com/android/repository/platform-tools-latest-windows.zip",
    "darwin": "https://dl.google.com/android/repository/platform-tools-latest-darwin.zip",
    "linux": "https://dl.google.com/android/repository/platform-tools-latest-linux.zip",
}


# Hide console windows on Windows when launched via GUI
_CREATION_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass
class DeviceInfo:
    connected: bool = False
    serial: str = ""
    brand: str = ""
    model: str = ""
    market_name: str = ""
    codename: str = ""
    android_version: str = ""
    sdk: str = ""
    hyperos_version: str = ""
    security_patch: str = ""
    battery_level: str = ""
    battery_temp: str = ""
    battery_status: str = ""
    uptime: str = ""
    users: List[str] = field(default_factory=list)
    density: str = ""
    resolution: str = ""
    refresh_rate: str = ""
    os_mode: str = ""
    os_warning: str = ""
    error: str = ""


_DISCONNECT_PATTERNS = (
    "no devices/emulators found",
    "device offline",
    "protocol fault",
    "error: closed",
    "cannot connect to daemon",
    "adb server didn't ack",
)


def is_disconnect_error(text: str) -> bool:
    """Detect mid-operation USB drop or ADB transport loss."""
    low = (text or "").lower()
    if any(p in low for p in _DISCONNECT_PATTERNS):
        return True
    return bool(re.search(r"device\s+'[^']+'\s+not\s+found", low))


def evaluate_device_compatibility(info: DeviceInfo) -> Tuple[str, str]:
    """Return (os_mode, os_warning) based on brand, HyperOS version, and SDK.

    Does not block execution; surfaces clear guidance for HyperOS 2/3,
    older Android versions, or non-Xiaomi devices.
    """
    brand_low = (info.brand or "").lower()
    is_xiaomi = brand_low in ("xiaomi", "poco", "redmi") or bool(info.hyperos_version)
    try:
        sdk = int(info.sdk) if info.sdk else 0
    except ValueError:
        sdk = 0

    os_up = (info.hyperos_version or "").upper()
    hyperos_major = 0
    m = re.search(r"OS(\d+)", os_up)
    if m:
        hyperos_major = int(m.group(1))

    if not is_xiaomi:
        return (
            "Generic Android",
            f"Detected non-Xiaomi device ({info.brand or 'unknown'}). "
            "Xiaomi-specific entries will be skipped; verify before changing settings.",
        )
    if sdk and sdk < 29:
        return (
            "Legacy Android",
            f"Android SDK {sdk} is older than supported (Android 10+). "
            "Suspend/standby-bucket actions may be unavailable.",
        )
    if hyperos_major >= 4 or sdk >= 37:
        return ("HyperOS 4+ (Smart Suspend Mode)", "")
    if hyperos_major in (1, 2, 3) or (29 <= sdk <= 36):
        label = f"HyperOS {hyperos_major}" if hyperos_major else f"MIUI / Android {info.android_version or sdk}"
        return (
            f"{label} (Classic / Hybrid Mode)",
            f"Running {label}. Tested primarily on HyperOS 4.0 / Android 17 — "
            "Smart Debloat tries disable/uninstall first and falls back to suspend + appops if blocked.",
        )
    return ("HyperOS / MIUI", "")


@dataclass
class PackageEntry:
    package: str
    name: str
    tier: int
    category: str
    description: str
    uid: int = -1
    is_system: bool = False
    installed: bool = False
    disabled: bool = False
    suspended: bool = False
    bg_restricted: bool = False
    protected_reason: str = ""

    @property
    def status_label(self) -> str:
        if self.protected_reason:
            return f"Protected ({self.protected_reason})"
        if not self.installed:
            return "Uninstalled"
        if self.disabled:
            return "Disabled"
        if self.suspended and self.bg_restricted:
            return "Suspended + Restricted"
        if self.suspended:
            return "Suspended"
        if self.bg_restricted:
            return "BG Restricted"
        return "Active"


class AdbEngine:
    """Wrapper around the local `adb` binary."""

    def __init__(self, db_path: Optional[Path] = None, user_id: int = 0) -> None:
        self.user_id = user_id
        self.base_dir = self._resolve_base_dir()
        self.db_path = db_path or (self.base_dir / "packages_db.json")
        self.db: Dict[str, Any] = self._load_db()
        self.adb_path: Optional[str] = self.find_adb()

    @staticmethod
    def _resolve_base_dir() -> Path:
        if getattr(sys, "frozen", False):
            # PyInstaller bundle support
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                return Path(meipass)
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent

    def _load_db(self) -> Dict[str, Any]:
        try:
            with open(self.db_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {
                "protected_prefixes": [],
                "packages": [],
                "battery_settings": [],
                "doze_bloat_candidates": [],
            }

    @staticmethod
    def _resolve_install_dir() -> Path:
        """Directory containing the executable (for --onefile) or source files."""
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent

    @staticmethod
    def _fallback_tools_dir() -> Path:
        """User-writable fallback directory if the app folder is read-only."""
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
            return Path(base) / "HyperOS_Debloater"
        return Path.home() / ".local" / "share" / "hyperos_debloater"

    @classmethod
    def find_adb(cls) -> Optional[str]:
        """Locate adb executable across app folder, fallback folder, PATH, WinGet, and Android SDK."""
        exe_name = "adb.exe" if sys.platform == "win32" else "adb"
        search_dirs = [cls._resolve_install_dir(), cls._resolve_base_dir(), cls._fallback_tools_dir()]
        for base in search_dirs:
            for candidate in (base / "platform-tools" / exe_name, base / exe_name):
                if candidate.is_file():
                    return str(candidate)

        # 2. System PATH
        found = shutil.which("adb")
        if found:
            return found

        # 3. Common Windows locations
        if sys.platform == "win32":
            local = os.environ.get("LOCALAPPDATA", "")
            home = os.environ.get("USERPROFILE", "")
            patterns = [
                os.path.join(local, "Microsoft", "WinGet", "Packages", "*", "platform-tools", "adb.exe"),
                os.path.join(local, "Microsoft", "WinGet", "Links", "adb.exe"),
                os.path.join(local, "Android", "Sdk", "platform-tools", "adb.exe"),
                os.path.join(home, "platform-tools", "adb.exe"),
                r"C:\platform-tools\adb.exe",
                r"C:\adb\adb.exe",
            ]
            for pat in patterns:
                matches = glob.glob(pat)
                if matches:
                    return matches[0]
        else:
            home = os.path.expanduser("~")
            for p in (
                os.path.join(home, "Android/Sdk/platform-tools/adb"),
                os.path.join(home, "Library/Android/sdk/platform-tools/adb"),
                "/opt/homebrew/bin/adb",
                "/usr/local/bin/adb",
            ):
                if os.path.isfile(p):
                    return p

        return None

    def set_adb_path(self, path: str) -> None:
        self.adb_path = path

    @staticmethod
    def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
        """Extract zip archive while rejecting path-traversal (zip-slip) entries."""
        dest_resolved = dest_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                target = (dest_resolved / member.filename).resolve()
                if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
                    raise ValueError(f"Unsafe archive path blocked: {member.filename}")
            zf.extractall(dest_resolved)

    def _pick_tools_parent_dir(self, preferred: Optional[Path] = None) -> Path:
        candidates = [preferred] if preferred else [self._resolve_install_dir(), self._fallback_tools_dir()]
        for cand in candidates:
            if cand is None:
                continue
            try:
                cand.mkdir(parents=True, exist_ok=True)
                probe = cand / ".write_test_tmp"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
                return cand
            except OSError:
                continue
        raise PermissionError("No writable folder available for platform-tools.")

    def download_platform_tools(
        self,
        dest_parent: Optional[Path] = None,
        progress_cb: Optional[Callable[[float, str], None]] = None,
    ) -> Tuple[bool, str]:
        """Download & extract official Google Android SDK Platform-Tools (no bundling/redistribution).

        Only ever contacts https://dl.google.com/android/repository/ when explicitly called.
        """
        url = PLATFORM_TOOLS_URLS.get(sys.platform)
        if not url or not url.startswith("https://dl.google.com/"):
            return False, f"Unsupported platform for automatic download: {sys.platform}"

        target_parent = self._pick_tools_parent_dir(dest_parent)
        exe_name = "adb.exe" if sys.platform == "win32" else "adb"
        tmp_zip: Optional[Path] = None

        try:
            if progress_cb:
                progress_cb(5, f"Downloading from {url} ...")

            fd, tmp_name = tempfile.mkstemp(prefix="platform-tools-", suffix=".zip")
            os.close(fd)
            tmp_zip = Path(tmp_name)

            req = urllib.request.Request(url, headers={"User-Agent": "HyperOS-Debloater/1.1"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp_zip, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb and total > 0:
                        pct = min(80.0, (downloaded / total) * 80.0)
                        mb_done = downloaded / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        progress_cb(pct, f"Downloading Platform-Tools: {mb_done:.1f} / {mb_tot:.1f} MB")

            if progress_cb:
                progress_cb(85, f"Extracting into {target_parent / 'platform-tools'} ...")

            self._safe_extract_zip(tmp_zip, target_parent)

            adb_bin = target_parent / "platform-tools" / exe_name
            if not adb_bin.is_file():
                return False, "Downloaded archive did not contain platform-tools/adb."

            if sys.platform != "win32":
                for name in ("adb", "fastboot"):
                    p = adb_bin.parent / name
                    if p.is_file():
                        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            self.adb_path = str(adb_bin)
            if progress_cb:
                progress_cb(95, "Verifying ADB binary...")
            rc, ver_out, ver_err = self.run(["version"], timeout=10)
            if rc != 0:
                return False, f"ADB verification failed: {ver_err or ver_out}"
            first_line = ver_out.splitlines()[0] if ver_out else "ADB ready"
            if progress_cb:
                progress_cb(100, f"Installed: {first_line}")
            return True, f"Installed {first_line} at {adb_bin}"
        except Exception as exc:
            return False, f"Failed to download Platform-Tools: {exc}"
        finally:
            if tmp_zip and tmp_zip.exists():
                try:
                    tmp_zip.unlink()
                except OSError:
                    pass

    def run(self, args: List[str], timeout: int = 25) -> Tuple[int, str, str]:
        if not self.adb_path:
            return 127, "", "ADB executable not found. Install Android SDK Platform-Tools."
        cmd = [self.adb_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_CREATION_FLAGS,
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except subprocess.TimeoutExpired:
            return 124, "", f"ADB command timed out after {timeout}s."
        except Exception as exc:
            return 1, "", str(exc)

    def shell(self, command: str, timeout: int = 25) -> Tuple[int, str, str]:
        return self.run(["shell", command], timeout=timeout)

    def restart_server(self) -> Tuple[int, str]:
        self.run(["kill-server"], timeout=10)
        rc, out, err = self.run(["start-server"], timeout=15)
        return rc, (out or err or "ADB server restarted.")

    def list_devices(self) -> List[Tuple[str, str]]:
        rc, out, _ = self.run(["devices"], timeout=12)
        if rc != 0:
            return []
        devices: List[Tuple[str, str]] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) == 2:
                devices.append((parts[0].strip(), parts[1].strip()))
        return devices

    def get_device_info(self) -> DeviceInfo:
        info = DeviceInfo()
        if not self.adb_path:
            info.error = "ADB not found. Install Platform-Tools (winget install Google.PlatformTools)."
            return info

        devices = self.list_devices()
        if not devices:
            info.error = "No device connected. Enable USB Debugging and attach via USB."
            return info

        serial, state = devices[0]
        info.serial = serial
        if state == "unauthorized":
            info.error = "Device unauthorized. Tap 'Allow USB debugging' on your phone."
            return info
        if state != "device":
            info.error = f"Device state: {state}"
            return info

        info.connected = True
        script = (
            "echo \"BRAND=$(getprop ro.product.brand)\"; "
            "echo \"MODEL=$(getprop ro.product.model)\"; "
            "echo \"MARKET=$(getprop ro.product.marketname)\"; "
            "echo \"CODE=$(getprop ro.product.device)\"; "
            "echo \"REL=$(getprop ro.build.version.release)\"; "
            "echo \"SDK=$(getprop ro.build.version.sdk)\"; "
            "echo \"OSNAME=$(getprop ro.mi.os.version.name)\"; "
            "echo \"OSINC=$(getprop ro.mi.os.version.incremental)\"; "
            "echo \"PATCH=$(getprop ro.build.version.security_patch)\"; "
            "echo \"UPTIME=$(uptime | sed 's/^ *//')\"; "
            "echo \"DENSITY=$(wm density | tail -n 1)\"; "
            "echo \"RES=$(wm size | tail -n 1)\"; "
            "echo \"FPS=$(dumpsys display 2>/dev/null | grep -m1 'mActiveRenderFrameRate=' | cut -d= -f2)\"; "
            "echo \"BAT_LVL=$(dumpsys battery | awk '/  level:/{print $2; exit}')\"; "
            "echo \"BAT_TMP=$(dumpsys battery | awk '/  temperature:/{print $2; exit}')\"; "
            "echo \"BAT_STS=$(dumpsys battery | awk '/  status:/{print $2; exit}')\"; "
            "echo \"USERS_START\"; pm list users; echo \"USERS_END\""
        )
        _, out, err = self.shell(script, timeout=20)
        if not out:
            info.error = err or "Failed to query device properties."
            return info

        in_users = False
        for line in out.splitlines():
            s = line.strip()
            if s == "USERS_START":
                in_users = True
                continue
            if s == "USERS_END":
                in_users = False
                continue
            if in_users:
                if s.startswith("UserInfo{"):
                    m = re.search(r"UserInfo\{(\d+):([^:}]+)", s)
                    if m:
                        info.users.append(f"User {m.group(1)} ({m.group(2)})")
                continue
            if "=" in s:
                k, v = s.split("=", 1)
                if k == "BRAND":
                    info.brand = v
                elif k == "MODEL":
                    info.model = v
                elif k == "MARKET":
                    info.market_name = v
                elif k == "CODE":
                    info.codename = v
                elif k == "REL":
                    info.android_version = v
                elif k == "SDK":
                    info.sdk = v
                elif k == "OSINC" and v:
                    info.hyperos_version = v
                elif k == "OSNAME" and not info.hyperos_version:
                    info.hyperos_version = v
                elif k == "PATCH":
                    info.security_patch = v
                elif k == "UPTIME":
                    info.uptime = v
                elif k == "DENSITY":
                    m = re.search(r"(\d+)", v)
                    info.density = m.group(1) if m else v
                elif k == "RES":
                    m = re.search(r"(\d+x\d+)", v)
                    info.resolution = m.group(1) if m else v
                elif k == "FPS":
                    try:
                        info.refresh_rate = f"{round(float(v))} Hz"
                    except ValueError:
                        info.refresh_rate = v
                elif k == "BAT_LVL":
                    info.battery_level = f"{v}%" if v else ""
                elif k == "BAT_TMP":
                    try:
                        info.battery_temp = f"{int(v) / 10:.1f} °C"
                    except ValueError:
                        info.battery_temp = v
                elif k == "BAT_STS":
                    status_map = {"2": "Charging", "3": "Discharging", "4": "Not charging", "5": "Full"}
                    info.battery_status = status_map.get(v, v)

        info.os_mode, info.os_warning = evaluate_device_compatibility(info)
        return info

    def is_device_online(self) -> bool:
        """Quick check that at least one authorized device is still connected."""
        return any(state == "device" for _, state in self.list_devices())

    def _is_protected_prefix(self, pkg: str) -> bool:
        for pref in self.db.get("protected_prefixes", []):
            if pref.endswith("."):
                if pkg.startswith(pref):
                    return True
            elif pkg == pref:
                return True
        return False

    def scan_packages(self, include_all_installed: bool = True) -> List[PackageEntry]:
        """Scan User 0 packages and merge with curated database."""
        uid_map: Dict[str, int] = {}
        _, out_u, _ = self.shell(f"pm list packages -U --user {self.user_id}", timeout=20)
        for line in out_u.splitlines():
            m = re.match(r"^package:(\S+)\s+uid:(\d+)$", line.strip())
            if m:
                uid_map[m.group(1)] = int(m.group(2))

        _, out_s, _ = self.shell(f"pm list packages -s --user {self.user_id}", timeout=15)
        system_set = {l.replace("package:", "").strip() for l in out_s.splitlines() if l.startswith("package:")}

        _, out_d, _ = self.shell(f"pm list packages -d --user {self.user_id}", timeout=15)
        disabled_set = {l.replace("package:", "").strip() for l in out_d.splitlines() if l.startswith("package:")}

        # Batch-query suspended + appops for curated packages (fast!)
        curated_map: Dict[str, Dict[str, Any]] = {p["package"]: p for p in self.db.get("packages", [])}
        target_pkgs = [p for p in curated_map if p in uid_map]

        suspended_set: set[str] = set()
        bg_ignored_set: set[str] = set()
        if target_pkgs:
            joined = " ".join(target_pkgs)
            check_script = (
                f"for p in {joined}; do "
                f"s=$(dumpsys package \"$p\" 2>/dev/null | grep -m1 'User {self.user_id}:'); "
                f"case \"$s\" in *suspended=true*) echo \"SUSP:$p\";; esac; "
                f"o=$(cmd appops get --user {self.user_id} \"$p\" RUN_ANY_IN_BACKGROUND 2>/dev/null); "
                f"case \"$o\" in *ignore*) echo \"BG:$p\";; esac; "
                "done"
            )
            _, status_out, _ = self.shell(check_script, timeout=45)
            for line in status_out.splitlines():
                line = line.strip()
                if line.startswith("SUSP:"):
                    suspended_set.add(line[5:])
                elif line.startswith("BG:"):
                    bg_ignored_set.add(line[3:])

        entries: List[PackageEntry] = []
        seen: set[str] = set()

        for pkg_name, meta in curated_map.items():
            uid = uid_map.get(pkg_name, -1)
            installed = pkg_name in uid_map
            if not installed:
                continue
            seen.add(pkg_name)
            protected_reason = ""
            if uid == 1000:
                protected_reason = "UID 1000"
            elif self._is_protected_prefix(pkg_name):
                protected_reason = "System Critical"
            entries.append(
                PackageEntry(
                    package=pkg_name,
                    name=meta.get("name", pkg_name),
                    tier=int(meta.get("tier", 3)),
                    category=meta.get("category", "Curated"),
                    description=meta.get("description", ""),
                    uid=uid,
                    is_system=pkg_name in system_set,
                    installed=installed,
                    disabled=pkg_name in disabled_set,
                    suspended=pkg_name in suspended_set,
                    bg_restricted=pkg_name in bg_ignored_set,
                    protected_reason=protected_reason,
                )
            )

        if include_all_installed:
            for pkg_name, uid in sorted(uid_map.items()):
                if pkg_name in seen:
                    continue
                if self._is_protected_prefix(pkg_name) or uid == 1000:
                    continue
                if pkg_name.startswith("com.android.internal.") or ".overlay" in pkg_name or ".rro." in pkg_name:
                    continue
                entries.append(
                    PackageEntry(
                        package=pkg_name,
                        name=pkg_name.split(".")[-1].replace("_", " ").title(),
                        tier=4,
                        category="Other Installed",
                        description="Not in curated Xiaomi list — verify before disabling.",
                        uid=uid,
                        is_system=pkg_name in system_set,
                        installed=True,
                        disabled=pkg_name in disabled_set,
                        suspended=False,
                        bg_restricted=False,
                        protected_reason="",
                    )
                )

        entries.sort(key=lambda e: (e.tier, e.name.lower()))
        return entries

    def smart_debloat(self, entry: PackageEntry) -> Tuple[str, str]:
        """Safely disable, uninstall, or suspend+restrict a single package on User 0.

        Idempotent: re-running after a partial disconnect safely converges to the same state.
        """
        pkg = entry.package
        if entry.protected_reason or entry.uid == 1000 or self._is_protected_prefix(pkg):
            return "SKIPPED", f"{pkg} is protected ({entry.protected_reason or 'system critical'})."

        # 1. Try pm disable-user first for non-system apps (cleanest & 100% reversible)
        if not entry.is_system:
            _, out, err = self.shell(f"am force-stop --user {self.user_id} {pkg}; pm disable-user --user {self.user_id} {pkg}")
            text = f"{out} {err}".strip()
            if is_disconnect_error(text):
                return "DISCONNECTED", "USB connection lost during disable."
            if "new state: disabled" in text:
                return "DISABLED", text

        # 2. Try pm uninstall -k --user 0 (works on MIUI/HyperOS 1-3; blocked on HyperOS 4)
        _, out, err = self.shell(f"am force-stop --user {self.user_id} {pkg}; pm uninstall -k --user {self.user_id} {pkg}")
        text = f"{out} {err}".strip()
        if is_disconnect_error(text):
            return "DISCONNECTED", "USB connection lost during uninstall attempt."
        if re.search(r"\bSuccess\b", out):
            return "UNINSTALLED", "Uninstalled for User 0 (reversible)."

        # 3. HyperOS 4.0 / Android 17 safe non-root fallback: suspend + appops + standby + force-stop
        cmd = (
            f"pm suspend --user {self.user_id} {pkg}; "
            f"cmd appops set --user {self.user_id} {pkg} RUN_IN_BACKGROUND ignore; "
            f"cmd appops set --user {self.user_id} {pkg} RUN_ANY_IN_BACKGROUND ignore; "
            f"cmd appops set --user {self.user_id} {pkg} WAKE_LOCK ignore; "
            f"am set-standby-bucket --user {self.user_id} {pkg} restricted; "
            f"am force-stop --user {self.user_id} {pkg}"
        )
        _, out2, err2 = self.shell(cmd, timeout=20)
        combined = f"{out2} {err2}".strip()
        if is_disconnect_error(combined):
            return "DISCONNECTED", "USB connection lost during suspend/appops."
        if "new suspended state: true" in combined:
            return "SUSPENDED", "HyperOS blocked uninstall; suspended + blocked background/wakelocks."
        return "FAILED", combined or text or "Action failed."

    def uninstall_user0(self, pkg: str) -> Tuple[str, str]:
        if self._is_protected_prefix(pkg):
            return "SKIPPED", f"{pkg} is protected."
        _, out, err = self.shell(f"pm uninstall -k --user {self.user_id} {pkg}")
        combined = f"{out} {err}".strip()
        if is_disconnect_error(combined):
            return "DISCONNECTED", "USB connection lost."
        if re.search(r"\bSuccess\b", out):
            return "UNINSTALLED", "Success"
        return "FAILED", (err or out or "Failed").splitlines()[-1]

    def restore_package(self, pkg: str) -> Tuple[str, str]:
        """Re-enable, reinstall-existing, unsuspend, and reset appops/standby bucket.

        Idempotent: safe to re-run even if only part of a previous restore finished.
        """
        cmd = (
            f"cmd package install-existing --user {self.user_id} {pkg} >/dev/null 2>&1; "
            f"pm enable --user {self.user_id} {pkg} >/dev/null 2>&1; "
            f"pm unsuspend --user {self.user_id} {pkg}; "
            f"cmd appops set --user {self.user_id} {pkg} RUN_IN_BACKGROUND default; "
            f"cmd appops set --user {self.user_id} {pkg} RUN_ANY_IN_BACKGROUND default; "
            f"cmd appops set --user {self.user_id} {pkg} WAKE_LOCK default; "
            f"am set-standby-bucket --user {self.user_id} {pkg} active"
        )
        _, out, err = self.shell(cmd, timeout=20)
        text = f"{out} {err}".strip()
        if is_disconnect_error(text):
            return "DISCONNECTED", "USB connection lost during restore."
        if "new suspended state: false" in text or not err:
            return "RESTORED", "Re-enabled / unsuspended & background limits reset."
        return "FAILED", text

    def get_battery_settings_state(self) -> List[Dict[str, str]]:
        items = self.db.get("battery_settings", [])
        if not items:
            return []
        lines = []
        for it in items:
            ns, key = it["namespace"], it["key"]
            lines.append(f"echo \"{ns}.{key}=$(settings get {ns} {key})\"")
        _, out, _ = self.shell("; ".join(lines), timeout=15)
        vals: Dict[str, str] = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip()

        result = []
        for it in items:
            full_key = f"{it['namespace']}.{it['key']}"
            cur = vals.get(full_key, "unknown")
            result.append({**it, "current": cur})
        return result

    def set_setting(self, namespace: str, key: str, value: str) -> Tuple[bool, str]:
        _, _, err1 = self.shell(f"settings put {namespace} {key} {value}", timeout=10)
        if is_disconnect_error(err1):
            return False, "DISCONNECTED: USB connection lost while updating setting."
        _, check, err2 = self.shell(f"settings get {namespace} {key}", timeout=10)
        if is_disconnect_error(err2):
            return False, "DISCONNECTED: USB connection lost while verifying setting."
        check = check.strip()
        if check == str(value):
            return True, f"{namespace}.{key} = {check}"
        return False, f"{namespace}.{key} remained '{check}' (managed/locked by OS or GMS)"

    def get_doze_whitelist(self) -> List[str]:
        _, out, _ = self.shell("dumpsys deviceidle whitelist", timeout=15)
        pkgs = []
        for line in out.splitlines():
            if line.startswith("user,"):
                parts = line.split(",")
                if len(parts) >= 2:
                    pkgs.append(parts[1].strip())
        return sorted(set(pkgs))

    def remove_from_doze_whitelist(self, pkg: str) -> Tuple[bool, str]:
        if self._is_protected_prefix(pkg):
            return False, f"SKIPPED: {pkg} is protected from Doze whitelist removal."
        _, out, err = self.shell(f"dumpsys deviceidle whitelist -{pkg}", timeout=10)
        text = f"{out} {err}".strip()
        if is_disconnect_error(text):
            return False, "DISCONNECTED: USB connection lost."
        return ("Removed:" in text, text or "Done")

    def add_to_doze_whitelist(self, pkg: str) -> Tuple[bool, str]:
        _, out, err = self.shell(f"dumpsys deviceidle whitelist +{pkg}", timeout=10)
        text = f"{out} {err}".strip()
        return ("Added:" in text, text or "Done")

    def get_battery_diagnostics(self) -> Dict[str, Any]:
        """Collect concise battery summary and top CPU processes."""
        diag: Dict[str, Any] = {"summary": [], "top_cpu": []}
        _, bs, _ = self.shell("dumpsys batterystats --charged | head -n 65", timeout=20)
        keep_keys = (
            "Estimated battery capacity:",
            "Time on battery:",
            "Time on battery screen off:",
            "Discharge:",
            "Screen off discharge:",
            "Screen on discharge:",
            "Screen on:",
            "Device full idling:",
            "Total partial wakelock time:",
            "Total WiFi Multicast wakelock time:",
        )
        for line in bs.splitlines():
            s = line.strip()
            if any(s.startswith(k) for k in keep_keys):
                diag["summary"].append(s)

        _, cpu, _ = self.shell("dumpsys cpuinfo | head -n 22", timeout=15)
        for line in cpu.splitlines():
            s = line.strip()
            if s:
                diag["top_cpu"].append(s)
        return diag

    def set_density(self, dpi: str) -> Tuple[bool, str]:
        if not dpi.isdigit():
            return False, "Density must be a positive integer (e.g. 440)."
        val = int(dpi)
        if not (200 <= val <= 800):
            return False, "Safe DPI range is 200–800."
        rc, out, err = self.shell(f"wm density {val}", timeout=10)
        return (rc == 0, out or err or f"Density set to {val} dpi.")

    def reset_density(self) -> Tuple[bool, str]:
        rc, out, err = self.shell("wm density reset", timeout=10)
        return (rc == 0, out or err or "Density reset to default.")

    def set_resolution(self, width: str, height: str) -> Tuple[bool, str]:
        if not (width.isdigit() and height.isdigit()):
            return False, "Width and height must be integers."
        w, h = int(width), int(height)
        if not (480 <= w <= 2400 and 800 <= h <= 4000):
            return False, "Resolution out of safe bounds."
        rc, out, err = self.shell(f"wm size {w}x{h}", timeout=10)
        return (rc == 0, out or err or f"Resolution set to {w}x{h}.")

    def reset_resolution(self) -> Tuple[bool, str]:
        rc, out, err = self.shell("wm size reset", timeout=10)
        return (rc == 0, out or err or "Resolution reset to default.")

    def reboot(self, mode: str = "") -> Tuple[int, str]:
        args = ["reboot"] if not mode else ["reboot", mode]
        rc, out, err = self.run(args, timeout=15)
        return rc, out or err or f"Reboot ({mode or 'system'}) command sent."

    def export_backup(self, path: Path) -> Dict[str, Any]:
        """Export current package restriction states, Doze whitelist, and settings to JSON."""
        pkgs = self.scan_packages(include_all_installed=False)
        settings_state = self.get_battery_settings_state()
        whitelist = self.get_doze_whitelist()
        info = self.get_device_info()

        snapshot = {
            "device": {
                "serial": info.serial,
                "model": info.market_name or info.model,
                "codename": info.codename,
                "android": info.android_version,
                "hyperos": info.hyperos_version,
            },
            "user_id": self.user_id,
            "disabled_packages": [p.package for p in pkgs if p.disabled],
            "suspended_packages": [p.package for p in pkgs if p.suspended or p.bg_restricted],
            "doze_whitelist": whitelist,
            "settings": {s["namespace"] + "." + s["key"]: s["current"] for s in settings_state},
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, indent=2)
        return snapshot

    def restore_backup(self, path: Path, log_cb=None) -> Tuple[int, int]:
        """Restore packages, Doze whitelist, and settings from an exported JSON snapshot."""
        with open(path, "r", encoding="utf-8") as fh:
            snap = json.load(fh)
        ok = 0
        fail = 0
        all_pkgs = sorted(set(snap.get("disabled_packages", []) + snap.get("suspended_packages", [])))
        for pkg in all_pkgs:
            status, msg = self.restore_package(pkg)
            if status == "RESTORED":
                ok += 1
            else:
                fail += 1
            if log_cb:
                log_cb(f"[RESTORE] {pkg}: {status} - {msg}")

        for pkg in snap.get("doze_whitelist", []):
            self.add_to_doze_whitelist(pkg)
            if log_cb:
                log_cb(f"[WHITELIST] +{pkg}")

        for full_key, val in snap.get("settings", {}).items():
            if "." not in full_key or val in ("null", "unknown", ""):
                continue
            ns, key = full_key.split(".", 1)
            success, msg = self.set_setting(ns, key, str(val))
            if success:
                ok += 1
            else:
                fail += 1
            if log_cb:
                log_cb(f"[SETTING] {msg}")
        return ok, fail
