"""Configuration, paths and local persistence for the launcher."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

APP_NAME = "PyMCLauncher"
APP_VERSION = "1.1.0"
CLIENT_ID_DEFAULT = "00000000402B5328"  # public client id of the official Minecraft launcher

# GitHub release used by the built-in update check and the download page.
RELEASE_URL = (
    "https://github.com/sarsembekowa245-star/PyMC-Launcher-OFFICAL-SOURCE-CODE/"
    "releases/tag/download"
)
RELEASE_API_URL = (
    "https://api.github.com/repos/sarsembekowa245-star/"
    "PyMC-Launcher-OFFICAL-SOURCE-CODE/releases/tags/download"
)
RELEASE_ASSET_NAME = "PyMC.Launcher.exe"

# Microsoft OAuth 2.0 device code flow (personal Microsoft accounts only).
DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
DEVICE_TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
MS_SCOPE = "XboxLive.signin offline_access"

# Xbox Live / Minecraft services.
XBL_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN_URL = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


def _home() -> Path:
    return Path.home()


def launcher_dir() -> Path:
    """Directory for launcher settings, tokens and logs."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", str(_home())))
        path = base / APP_NAME
    else:
        path = _home() / (".pymclauncher" if sys.platform != "darwin" else "Library/Application Support/PyMCLauncher")
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_minecraft_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", str(_home()))) / ".minecraft"
    if sys.platform == "darwin":
        return _home() / "Library" / "Application Support" / "minecraft"
    return _home() / ".minecraft"


def settings_path() -> Path:
    return launcher_dir() / "settings.json"


def account_path() -> Path:
    return launcher_dir() / "account.json"


def update_state_path() -> Path:
    return launcher_dir() / "update_state.json"


def logs_dir() -> Path:
    path = launcher_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def versions_dir(game_dir: str | Path) -> Path:
    return Path(game_dir) / "versions"


def assets_dir(game_dir: str | Path) -> Path:
    return Path(game_dir) / "assets"


def libraries_dir(game_dir: str | Path) -> Path:
    return Path(game_dir) / "libraries"


DEFAULT_SETTINGS: Dict[str, Any] = {
    "minecraft_dir": str(default_minecraft_dir()),
    "java_path": "",
    "memory_mb": 2048,
    "client_id": CLIENT_ID_DEFAULT,
    "language": "ru-RU",
    "mods_dir": "",  # пусто = <minecraft_dir>/mods
    "saves_dir": "",  # пусто = <minecraft_dir>/saves
    "server_address": "",  # последний адрес быстрого подключения
}


def _read_json(path: Path) -> Dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_settings() -> Dict[str, Any]:
    data = _read_json(settings_path()) or {}
    result = dict(DEFAULT_SETTINGS)
    result.update(data)
    return result


def save_settings(data: Dict[str, Any]) -> None:
    _write_json(settings_path(), data)


def load_account() -> Dict[str, Any] | None:
    return _read_json(account_path())


def save_account(data: Dict[str, Any]) -> None:
    _write_json(account_path(), data)


def clear_account() -> None:
    try:
        account_path().unlink(missing_ok=True)
    except OSError:
        pass


def load_update_state() -> Dict[str, Any]:
    """Last seen GitHub release asset (used to avoid repeating the update prompt)."""
    return _read_json(update_state_path()) or {}


def save_update_state(data: Dict[str, Any]) -> None:
    _write_json(update_state_path(), data)
