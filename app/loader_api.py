"""Install mod loaders: Fabric, Forge and NeoForge."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Callable

import requests

from .config import launcher_dir, logs_dir, versions_dir
from .game import GameError, detect_java
from .installer import install_version
from .mc_api import (
    get_manifest,
    get_version_info,
    get_version_info_by_id,
    installed_versions,
    safe_version_id,
)
from .utils import download

FABRIC_META = "https://meta.fabricmc.net/v2/versions/loader"
FORGE_METADATA = "https://files.minecraftforge.net/net/minecraftforge/forge/maven-metadata.json"
NEOFORGE_API = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"
AUTHLIB_INJECTOR_API = "https://api.github.com/repos/yushijinhun/authlib-injector/releases/latest"
MODRINTH_API = "https://api.modrinth.com/v2"


class LoaderError(Exception):
    """Human-readable mod loader installation problem."""


def _get_json(url: str, params: dict | None = None) -> dict | list:
    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        raise LoaderError(f"Не удалось получить данные: {exc}") from exc


def fabric_game_versions() -> list[str]:
    data = _get_json("https://meta.fabricmc.net/v2/versions/game")
    return [item["version"] for item in data if item.get("stable", True)]


def fabric_loader_versions(game_version: str) -> list[str]:
    try:
        data = _get_json(f"{FABRIC_META}/{game_version}")
    except LoaderError as exc:
        # Fabric does not publish loaders for very old versions (e.g. 1.5.2).
        if "400" in str(exc) or "404" in str(exc):
            return []
        raise
    return [item["loader"]["version"] for item in data]


def forge_loader_versions(game_version: str) -> list[str]:
    data = _get_json(FORGE_METADATA)
    if not isinstance(data, dict):
        raise LoaderError("Не удалось прочитать список версий Forge")
    return list(reversed(data.get(game_version, [])))


def _neoforge_prefix(game_version: str) -> str:
    parts = game_version.split(".")
    if len(parts) >= 2 and parts[0] == "1":
        return f"{parts[1]}.{parts[2]}." if len(parts) >= 3 else f"{parts[1]}."
    return game_version + "."


def neoforge_loader_versions(game_version: str) -> list[str]:
    data = _get_json(NEOFORGE_API)
    versions = data.get("versions", []) if isinstance(data, dict) else []
    prefix = _neoforge_prefix(game_version)
    return [v for v in reversed(versions) if v.startswith(prefix)]


def loader_versions(kind: str, game_version: str) -> list[str]:
    if kind == "Fabric":
        return fabric_loader_versions(game_version)
    if kind == "Forge":
        return forge_loader_versions(game_version)
    if kind == "NeoForge":
        return neoforge_loader_versions(game_version)
    raise LoaderError("Неизвестный загрузчик")


def _ensure_base_version(game_dir: str | Path, game_version: str) -> None:
    """Make sure the vanilla version JSON exists (Fabric profiles inherit from it)."""
    target = versions_dir(game_dir) / safe_version_id(game_version) / f"{safe_version_id(game_version)}.json"
    if target.exists():
        return
    manifest = get_manifest()
    entry = next((e for e in manifest.get("versions", []) if e.get("id") == game_version), None)
    if not entry:
        raise LoaderError(f"Версия Minecraft {game_version} не найдена в манифесте Mojang")
    get_version_info(game_dir, entry)


def install_fabric(
    game_dir: str | Path,
    game_version: str,
    loader_version: str | None = None,
    progress: Callable[[str, int, int], None] | None = None,
) -> str:
    """Download a Fabric profile and all libraries; return the new version id."""
    versions = fabric_loader_versions(game_version)
    if not versions:
        raise LoaderError(f"Fabric не доступен для Minecraft {game_version}")
    loader_version = loader_version or versions[0]
    if loader_version not in versions:
        raise LoaderError(f"Версия Fabric {loader_version} не найдена для {game_version}")

    profile = _get_json(f"{FABRIC_META}/{game_version}/{loader_version}/profile/json")
    version_id = safe_version_id(str(profile.get("id") or f"fabric-loader-{loader_version}-{game_version}"))
    if progress:
        progress("Загружаем профиль Fabric...", 0, 1)

    target = versions_dir(game_dir) / version_id / f"{version_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        json.dump(profile, fh, ensure_ascii=False, indent=2)

    _ensure_base_version(game_dir, game_version)
    info = get_version_info_by_id(game_dir, version_id)
    install_version(version_id, game_dir, info, progress=progress)
    return version_id


def _installer_url(kind: str, full_version: str) -> str:
    if kind == "Forge":
        return (
            "https://maven.minecraftforge.net/net/minecraftforge/forge/"
            f"{full_version}/forge-{full_version}-installer.jar"
        )
    return (
        "https://maven.neoforged.net/releases/net/neoforged/neoforge/"
        f"{full_version}/neoforge-{full_version}-installer.jar"
    )


def install_forge(
    game_dir: str | Path,
    kind: str,
    full_version: str,
    settings: dict,
    progress: Callable[[str, int, int], None] | None = None,
) -> str:
    """Run the official Forge/NeoForge installer in silent client mode."""
    full_version = full_version.strip()
    if not full_version:
        raise LoaderError("Укажите версию загрузчика")
    url = _installer_url(kind, full_version)
    installers = launcher_dir() / "installers"
    installers.mkdir(parents=True, exist_ok=True)
    installer = installers / f"{kind.lower()}-{full_version}-installer.jar"
    if progress:
        progress("Скачиваем installer...", 0, 1)
    download(
        url,
        installer,
        progress=(lambda done, total: progress(f"Installer: {done} / {total}", 0, 1)) if progress else None,
    )

    java = detect_java(settings)
    before = {v["id"] for v in installed_versions(game_dir)}
    # Old Forge installers (pre-1.13) use --install-client, modern ones use --installClient.
    flags = ["--installClient", "--install-client"] if kind == "Forge" else ["--installClient"]
    last_return = 1
    last_log = None
    unsupported_cli = False
    for flag in flags:
        log_path = logs_dir() / f"{kind.lower()}-install-{int(time.time())}-{flag.strip('-')}.log"
        command = [java, "-jar", str(installer), flag, str(game_dir)]
        last_log = log_path
        if progress:
            progress("Запускаем установку...", 0, 1)
        try:
            with log_path.open("wb") as out:
                result = subprocess.run(
                    command,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    cwd=str(installers),
                    timeout=15 * 60,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LoaderError(f"Не удалось запустить installer: {exc}. Лог: {log_path.name}") from exc
        last_return = result.returncode
        if last_return == 0:
            break
        try:
            text = log_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        if "UnrecognizedOptionException" in text:
            unsupported_cli = True
            continue
        break

    if last_return != 0 and unsupported_cli and kind == "Forge":
        # Very old Forge installers have no silent client option (only a GUI).
        try:
            subprocess.Popen(
                [java, "-jar", str(installer)],
                cwd=str(installers),
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        except OSError:
            pass
        raise LoaderError(
            "Старый установщик Forge не поддерживает тихую установку. Открылось его окно: "
            "выберите «Install client» и укажите папку Minecraft. После завершения нажмите «Обновить» "
            "во вкладке «Библиотека»."
        )

    if last_return != 0:
        raise LoaderError(
            f"{kind} installer завершился с ошибкой (код {last_return}). Лог: {last_log.name if last_log else '?'}"
        )

    after = {v["id"] for v in installed_versions(game_dir)}
    created = sorted(after - before)
    if not created:
        raise LoaderError(
            f"Установщик не создал версию. Проверьте лог: {last_log.name if last_log else '?'}"
        )
    return created[-1]


def modrinth_versions(
    slug: str, loader: str | None = None, game_version: str | None = None
) -> list[dict]:
    """List a Modrinth project's versions for a loader and game version."""
    params: dict[str, str] = {}
    if loader:
        params["loaders"] = json.dumps([loader])
    if game_version:
        params["game_versions"] = json.dumps([game_version])
    data = _get_json(f"{MODRINTH_API}/project/{slug}/version", params=params)
    return data if isinstance(data, list) else []


def install_modrinth_mod(
    slug: str,
    loader: str,
    game_version: str,
    mods_dir: str | Path,
    progress: Callable[[str, int, int], None] | None = None,
) -> Path:
    """Download the latest matching mod file from Modrinth into the mods folder."""
    versions = modrinth_versions(slug, loader, game_version)
    if not versions:
        raise LoaderError(
            f"Мод {slug} не найден для {loader} на Minecraft {game_version}. "
            "Выберите другую версию игры или загрузчик."
        )
    files = versions[0].get("files") or []
    if not files:
        raise LoaderError("У версии мода нет файлов для скачивания")
    file = files[0]
    target = Path(mods_dir) / str(file["filename"])
    if progress:
        progress(f"Скачиваем {file['filename']}...", 0, 1)
    download(
        str(file["url"]),
        target,
        sha1=(file.get("hashes") or {}).get("sha1"),
        progress=(lambda done, total: progress(f"{file['filename']}: {done} / {total}", 0, 1)) if progress else None,
    )
    return target


SKIN_MOD_PREFIX = "customskinloader"


def find_skin_mod(mods_dir: str | Path) -> Path | None:
    """Return the installed CustomSkinLoader jar, if any."""
    try:
        for item in Path(mods_dir).iterdir():
            name = item.name.lower()
            if item.is_file() and name.startswith(SKIN_MOD_PREFIX) and name.endswith(".jar"):
                return item
    except OSError:
        return None
    return None


def ensure_skin_mod(
    mods_dir: str | Path,
    progress: Callable[[str, int, int], None] | None = None,
    force: bool = False,
) -> Path:
    """Make sure CustomSkinLoader is in the mods folder, downloading it if needed."""
    mods_dir = Path(mods_dir)
    existing = find_skin_mod(mods_dir)
    if existing and not force:
        return existing
    if force:  # remove old copies so two versions never load at once
        for item in mods_dir.glob("*"):
            name = item.name.lower()
            if item.is_file() and name.startswith(SKIN_MOD_PREFIX) and name.endswith(".jar"):
                try:
                    item.unlink()
                except OSError:
                    pass
    versions = modrinth_versions("customskinloader")
    if not versions:
        raise LoaderError("Не удалось найти CustomSkinLoader на Modrinth")
    files = versions[0].get("files") or []
    if not files:
        raise LoaderError("У CustomSkinLoader нет файлов для скачивания")
    file = files[0]
    mods_dir.mkdir(parents=True, exist_ok=True)
    target = mods_dir / str(file["filename"])
    if progress:
        progress(f"Скачиваем {file['filename']}...", 0, 1)
    download(
        str(file["url"]),
        target,
        sha1=(file.get("hashes") or {}).get("sha1"),
        progress=(lambda done, total: progress(f"{file['filename']}: {done} / {total}", 0, 1)) if progress else None,
    )
    return target


def ensure_authlib_injector(
    progress: Callable[[str, int, int], None] | None = None, force: bool = False
) -> Path:
    """Download authlib-injector (used by Ely.by) once and return its path."""
    target = launcher_dir() / "authlib-injector.jar"
    if target.exists() and target.stat().st_size > 10_000 and not force:
        return target
    if progress:
        progress("Скачиваем authlib-injector...", 0, 1)
    data = _get_json(AUTHLIB_INJECTOR_API)
    assets = data.get("assets", []) if isinstance(data, dict) else []
    asset = next(
        (
            a for a in assets
            if str(a.get("name", "")).startswith("authlib-injector")
            and str(a.get("name", "")).endswith(".jar")
        ),
        None,
    )
    if not asset:
        raise LoaderError("Не удалось найти authlib-injector в релизах GitHub")
    download(
        str(asset["browser_download_url"]),
        target,
        progress=(lambda done, total: progress(f"authlib-injector: {done} / {total}", 0, 1)) if progress else None,
    )
    return target


def ensure_deobfuscation_data(game_dir: str | Path, version_id: str) -> bool:
    """Old Forge (1.5.x/1.6.x) needs a deobfuscation zip in <game_dir>/lib.

    The original Forge URL is dead, but launchers often keep a valid copy.
    """
    match = re.search(r"1\.(5|6)\.\d+", str(version_id))
    if not match:
        return False
    mc_version = match.group(0)
    game_dir = Path(game_dir)
    target_dir = game_dir / "lib"
    target = target_dir / f"deobfuscation_data_{mc_version}.zip"
    if target.exists():
        return True

    for candidate in game_dir.rglob(f"deobfuscation_data_{mc_version}.zip"):
        if candidate.resolve() != target.resolve():
            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, target)
                return True
            except OSError:
                pass

    known_hashes = {"1.5.2": "446e55cd986582c70fcf12cb27bc00114c5adfd9"}
    for url in (
        f"https://files.minecraftforge.net/fmllibs/deobfuscation_data_{mc_version}.zip",
        f"http://files.minecraftforge.net/fmllibs/deobfuscation_data_{mc_version}.zip",
        f"https://web.archive.org/web/2014id_/http://files.minecraftforge.net/fmllibs/deobfuscation_data_{mc_version}.zip",
    ):
        try:
            response = requests.get(url, timeout=25)
            content = response.content
            if not response.ok or len(content) < 1000:
                continue
            if not zipfile.is_zipfile(BytesIO(content)):
                continue
            expected = known_hashes.get(mc_version)
            if expected and hashlib.sha1(content).hexdigest() != expected:
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            return True
        except requests.RequestException:
            continue
    return False
