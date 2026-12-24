"""Lightweight GitHub Releases update checker (notify + open download page).

Uses Python standard library only. Never downloads or executes binaries automatically.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Tuple

GITHUB_REPO = "tusharind007/hyperos-debloater-battery-manager"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
_ALLOWED_URL_PREFIX = f"https://github.com/{GITHUB_REPO}/"


@dataclass
class UpdateCheckResult:
    ok: bool = False
    update_available: bool = False
    current_version: str = ""
    latest_version: str = ""
    release_url: str = RELEASES_PAGE
    release_notes: str = ""
    error: str = ""


def parse_version(tag: str) -> Tuple[int, ...]:
    """Parse semver-like tags such as 'v1.2.0' or '1.10.3-beta' into integer tuples."""
    cleaned = (tag or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned.split("-", 1)[0].split("+", 1)[0])
    if not nums:
        return ()
    return tuple(int(n) for n in nums[:4])


def is_newer_version(latest_tag: str, current_version: str) -> bool:
    """Return True if latest_tag is strictly newer than current_version."""
    latest = parse_version(latest_tag)
    current = parse_version(current_version)
    if not latest or not current:
        return False
    # Pad shorter tuple with zeros (e.g. 1.2 == 1.2.0)
    length = max(len(latest), len(current))
    latest += (0,) * (length - len(latest))
    current += (0,) * (length - len(current))
    return latest > current


def check_for_updates(current_version: str, timeout: int = 8) -> UpdateCheckResult:
    """Check GitHub Releases API for a newer version of this app."""
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"HyperOS-Debloater/{current_version}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            return UpdateCheckResult(
                current_version=current_version,
                error="GitHub API rate limit reached. Try again later.",
            )
        return UpdateCheckResult(
            current_version=current_version,
            error=f"Update check failed (HTTP {exc.code}).",
        )
    except Exception as exc:
        return UpdateCheckResult(
            current_version=current_version,
            error=f"Could not reach GitHub: {exc}",
        )

    tag = str(data.get("tag_name") or "").strip()
    html_url = str(data.get("html_url") or RELEASES_PAGE).strip()
    if not html_url.startswith(_ALLOWED_URL_PREFIX):
        html_url = RELEASES_PAGE
    notes = str(data.get("body") or "").strip()
    if len(notes) > 600:
        notes = notes[:600].rstrip() + "..."

    return UpdateCheckResult(
        ok=True,
        update_available=is_newer_version(tag, current_version),
        current_version=current_version,
        latest_version=tag.lstrip("vV") or tag,
        release_url=html_url,
        release_notes=notes,
    )
