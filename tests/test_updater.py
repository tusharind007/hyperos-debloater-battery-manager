"""Unit tests for the GitHub Releases update checker."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from updater import (
    LATEST_RELEASE_API,
    RELEASES_PAGE,
    check_for_updates,
    is_newer_version,
    parse_version,
)


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestUpdater(unittest.TestCase):
    def test_parse_version(self) -> None:
        self.assertEqual(parse_version("v1.2.0"), (1, 2, 0))
        self.assertEqual(parse_version("2.10.3-beta"), (2, 10, 3))
        self.assertEqual(parse_version(""), ())
        self.assertEqual(parse_version("invalid"), ())

    def test_is_newer_version(self) -> None:
        self.assertTrue(is_newer_version("v1.2.0", "1.1.0"))
        self.assertTrue(is_newer_version("1.10.0", "1.9.0"))
        self.assertTrue(is_newer_version("v1.2.1", "1.2"))
        self.assertFalse(is_newer_version("v1.2.0", "1.2.0"))
        self.assertFalse(is_newer_version("v1.0.9", "1.1.0"))
        self.assertFalse(is_newer_version("bad-tag", "1.1.0"))

    def test_api_url_uses_official_github_https(self) -> None:
        self.assertTrue(LATEST_RELEASE_API.startswith("https://api.github.com/repos/"))

    def test_check_for_updates_detects_new_release(self) -> None:
        fake = _FakeResp(
            {
                "tag_name": "v1.3.0",
                "html_url": "https://github.com/tusharind007/hyperos-debloater-battery-manager/releases/tag/v1.3.0",
                "body": "Bug fixes and new HyperOS packages.",
            }
        )
        with patch("urllib.request.urlopen", return_value=fake):
            res = check_for_updates("1.2.0")
        self.assertTrue(res.ok)
        self.assertTrue(res.update_available)
        self.assertEqual(res.latest_version, "1.3.0")
        self.assertIn("v1.3.0", res.release_url)

    def test_check_for_updates_rejects_untrusted_url(self) -> None:
        fake = _FakeResp(
            {
                "tag_name": "v2.0.0",
                "html_url": "https://evil.example.com/fake.exe",
                "body": "spoof",
            }
        )
        with patch("urllib.request.urlopen", return_value=fake):
            res = check_for_updates("1.2.0")
        self.assertEqual(res.release_url, RELEASES_PAGE)

    def test_check_for_updates_handles_offline_gracefully(self) -> None:
        with patch("urllib.request.urlopen", side_effect=OSError("network unreachable")):
            res = check_for_updates("1.2.0")
        self.assertFalse(res.ok)
        self.assertFalse(res.update_available)
        self.assertTrue(res.error)


if __name__ == "__main__":
    unittest.main()
