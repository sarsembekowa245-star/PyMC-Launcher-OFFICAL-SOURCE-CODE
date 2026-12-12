"""Check the GitHub release for a newer PyMC Launcher build."""
from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from .config import (
    APP_VERSION,
    RELEASE_API_URL,
    RELEASE_ASSET_NAME,
    RELEASE_URL,
    load_update_state,
    save_update_state,
)

_EXPLICIT_VERSION = re.compile(r"(?i)(?:версия|version|v)\s*[:#]?\s*v?(\d+\.\d+(?:\.\d+)?)")
_GENERIC_VERSION = re.compile(r"(?<![\d.])(\d+\.\d+\.\d+)(?![\d.])")


@dataclass
class UpdateInfo:
    identifier: str
    updated_at: str = ""
    version: str | None = None
    url: str = RELEASE_URL


def _version_key(version: str) -> tuple[int, ...]:
    parts = []
    for part in str(version).split("."):
        digits = re.match(r"\d+", part)
        parts.append(int(digits.group()) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _find_version(texts: list[str]) -> str | None:
    for text in texts:
        if not text:
            continue
        match = _EXPLICIT_VERSION.search(text) or _GENERIC_VERSION.search(text)
        if match:
            return match.group(1)
    return None


def _fetch_release() -> dict | None:
    try:
        response = requests.get(
            RELEASE_API_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "PyMCLauncher",
            },
            timeout=10,
        )
    except requests.RequestException:
        return None
    if not response.ok:
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _asset_identifier(asset: dict) -> str:
    digest = str(asset.get("digest") or "").strip()
    if digest:
        return digest
    return f"id:{asset.get('id')}:updated:{asset.get('updated_at')}:size:{asset.get('size')}"


def check_for_update() -> UpdateInfo | None:
    """Return update info only when the GitHub release has a new build.

    The rolling `download` release has no version tag, so the asset digest is
    remembered locally: the first run silently saves the current file, later
    runs prompt only when the file in the release changes. If the release
    text contains a newer semantic version, that is used instead.
    """
    release = _fetch_release()
    if not release:
        return None

    assets = release.get("assets") or []
    asset = next(
        (
            item
            for item in assets
            if isinstance(item, dict)
            and str(item.get("name", "")).lower() == RELEASE_ASSET_NAME.lower()
        ),
        None,
    )
    if not asset:
        return None

    identifier = _asset_identifier(asset)
    updated_at = str(asset.get("updated_at") or release.get("updated_at") or "")
    remote_version = _find_version(
        [
            str(release.get("tag_name") or ""),
            str(release.get("name") or ""),
            str(release.get("body") or ""),
        ]
    )
    state = load_update_state()
    seen_identifier = str(state.get("asset_id") or "")
    seen_version = str(state.get("dismissed_version") or "")

    if remote_version and _version_key(remote_version) > _version_key(APP_VERSION):
        if seen_version == remote_version and seen_identifier == identifier:
            return None
        return UpdateInfo(identifier=identifier, updated_at=updated_at, version=remote_version)

    if not seen_identifier:
        save_update_state(
            {
                "asset_id": identifier,
                "asset_updated_at": updated_at,
                "dismissed_version": remote_version or "",
            }
        )
        return None

    if identifier != seen_identifier:
        return UpdateInfo(identifier=identifier, updated_at=updated_at, version=remote_version)
    return None


def mark_update_seen(info: UpdateInfo) -> None:
    """Remember this release build so the same update is not offered again."""
    save_update_state(
        {
            "asset_id": info.identifier,
            "asset_updated_at": info.updated_at,
            "dismissed_version": info.version or "",
        }
    )
