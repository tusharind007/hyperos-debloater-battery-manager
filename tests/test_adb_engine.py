"""Unit tests for packages_db.json schema, protected-list safety, version gating, and disconnect handling.

Compatible with both `pytest` and zero-dependency `python -m unittest`.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from adb_engine import (
    PLATFORM_TOOLS_URLS,
    AdbEngine,
    DeviceInfo,
    PackageEntry,
    evaluate_device_compatibility,
    is_disconnect_error,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "packages_db.json"


class TestPackagesDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = json.loads(DB_PATH.read_text(encoding="utf-8"))

    def test_required_top_level_keys(self) -> None:
        for key in ("version", "protected_prefixes", "packages", "battery_settings", "doze_bloat_candidates"):
            self.assertIn(key, self.db)

    def test_unique_package_ids_and_valid_tiers(self) -> None:
        seen = set()
        for entry in self.db["packages"]:
            pkg = entry["package"]
            self.assertTrue(pkg and "." in pkg, f"Invalid package id: {pkg}")
            self.assertNotIn(pkg, seen, f"Duplicate package id: {pkg}")
            seen.add(pkg)
            self.assertIn(entry["tier"], (1, 2, 3), f"Invalid tier for {pkg}")
            self.assertTrue(entry.get("name"), f"Missing name for {pkg}")
            self.assertTrue(entry.get("description"), f"Missing description for {pkg}")

    def test_no_curated_bloatware_matches_protected_list(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        for entry in self.db["packages"]:
            pkg = entry["package"]
            self.assertFalse(
                eng._is_protected_prefix(pkg),
                f"Curated package {pkg} collides with protected_prefixes!",
            )

    def test_critical_services_are_protected(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        must_protect = [
            "android",
            "com.android.phone",
            "com.android.providers.telephony",
            "com.android.providers.settings",
            "com.android.providers.contacts",
            "com.miui.securitycenter",
            "com.miui.powerkeeper",
            "com.miui.core",
            "com.miui.rom",
            "com.xiaomi.finddevice",
            "com.xiaomi.xmsf",
            "com.google.android.gms",
            "com.google.android.gsf",
            "com.android.vending",
            "com.mi.android.globallauncher",
        ]
        for pkg in must_protect:
            self.assertTrue(eng._is_protected_prefix(pkg), f"{pkg} MUST be protected!")

    def test_battery_settings_schema(self) -> None:
        valid_ns = {"system", "secure", "global"}
        for item in self.db["battery_settings"]:
            self.assertIn(item["namespace"], valid_ns)
            self.assertIn(item["impact"], ("High", "Medium", "Low"))
            self.assertIn("recommended", item)
            self.assertIn("default", item)

    def test_doze_candidates_are_not_protected(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        for pkg in self.db["doze_bloat_candidates"]:
            self.assertFalse(eng._is_protected_prefix(pkg), f"Doze candidate {pkg} is protected!")


class TestCompatibilityGating(unittest.TestCase):
    def test_hyperos_4_android_17(self) -> None:
        info = DeviceInfo(brand="POCO", android_version="17", sdk="37", hyperos_version="OS4.0.2.0.XOJINXM")
        mode, warn = evaluate_device_compatibility(info)
        self.assertIn("HyperOS 4+", mode)
        self.assertEqual(warn, "")

    def test_hyperos_2_shows_hybrid_notice(self) -> None:
        info = DeviceInfo(brand="Xiaomi", android_version="15", sdk="35", hyperos_version="OS2.0.10.0.VNCMIXM")
        mode, warn = evaluate_device_compatibility(info)
        self.assertIn("HyperOS 2", mode)
        self.assertTrue(warn)

    def test_non_xiaomi_shows_warning(self) -> None:
        info = DeviceInfo(brand="Samsung", android_version="15", sdk="35", hyperos_version="")
        mode, warn = evaluate_device_compatibility(info)
        self.assertEqual(mode, "Generic Android")
        self.assertIn("non-Xiaomi", warn)

    def test_legacy_android_shows_warning(self) -> None:
        info = DeviceInfo(brand="Redmi", android_version="9", sdk="28", hyperos_version="")
        mode, warn = evaluate_device_compatibility(info)
        self.assertEqual(mode, "Legacy Android")
        self.assertIn("older", warn)


class TestSafetyAndDisconnectHandling(unittest.TestCase):
    def test_is_disconnect_error(self) -> None:
        self.assertTrue(is_disconnect_error("error: no devices/emulators found"))
        self.assertTrue(is_disconnect_error("error: device offline"))
        self.assertTrue(is_disconnect_error("adb: device 'ABC123' not found"))
        self.assertTrue(is_disconnect_error("error: closed"))
        self.assertFalse(is_disconnect_error("Package com.miui.msa.global new suspended state: true"))
        self.assertFalse(is_disconnect_error("Failure [only root can delete system app for a particular user]"))

    def test_refuses_protected_and_uid1000(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        pk = PackageEntry("com.miui.powerkeeper", "PowerKeeper", 3, "Sys", "", uid=1000, is_system=True, installed=True)
        status, _ = eng.smart_debloat(pk)
        self.assertEqual(status, "SKIPPED")

        st2, _ = eng.uninstall_user0("com.google.android.gms")
        self.assertEqual(st2, "SKIPPED")

        ok, msg = eng.remove_from_doze_whitelist("com.miui.securitycenter")
        self.assertFalse(ok)
        self.assertIn("SKIPPED", msg)

    def test_smart_debloat_stops_cleanly_on_disconnect(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        entry = PackageEntry("com.miui.msa.global", "MSA", 1, "Ads", "", uid=10211, is_system=True, installed=True)
        with patch.object(eng, "shell", return_value=(1, "", "error: device offline")):
            status, msg = eng.smart_debloat(entry)
        self.assertEqual(status, "DISCONNECTED")
        self.assertIn("lost", msg.lower())

    def test_restore_handles_disconnect(self) -> None:
        eng = AdbEngine(db_path=DB_PATH)
        with patch.object(eng, "shell", return_value=(1, "", "adb: no devices/emulators found")):
            status, _ = eng.restore_package("com.miui.msa.global")
        self.assertEqual(status, "DISCONNECTED")

    def test_status_label_formatting(self) -> None:
        p = PackageEntry("com.miui.msa.global", "MSA", 1, "Ads", "", installed=True, suspended=True, bg_restricted=True)
        self.assertEqual(p.status_label, "Suspended + Restricted")
        p2 = PackageEntry("com.miui.bugreport", "BugReport", 1, "Diag", "", installed=True, protected_reason="UID 1000")
        self.assertEqual(p2.status_label, "Protected (UID 1000)")


class TestPlatformToolsDownloader(unittest.TestCase):
    def test_urls_are_official_google_https(self) -> None:
        self.assertIn("win32", PLATFORM_TOOLS_URLS)
        self.assertIn("darwin", PLATFORM_TOOLS_URLS)
        self.assertIn("linux", PLATFORM_TOOLS_URLS)
        for url in PLATFORM_TOOLS_URLS.values():
            self.assertTrue(url.startswith("https://dl.google.com/android/repository/"), f"Unexpected URL: {url}")

    def test_safe_extract_blocks_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bad_zip = tmp / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            dest = tmp / "out"
            dest.mkdir()
            with self.assertRaises(ValueError):
                AdbEngine._safe_extract_zip(bad_zip, dest)

    def test_safe_extract_valid_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            good_zip = tmp / "pt.zip"
            exe = "adb.exe" if sys.platform == "win32" else "adb"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr(f"platform-tools/{exe}", "stub")
            dest = tmp / "out"
            dest.mkdir()
            AdbEngine._safe_extract_zip(good_zip, dest)
            self.assertTrue((dest / "platform-tools" / exe).is_file())


if __name__ == "__main__":
    unittest.main()
