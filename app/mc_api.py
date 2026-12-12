"""Mojang metadata, library resolution and installed-version bookkeeping."""
from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Callable

from .config import MANIFEST_URL, assets_dir, launcher_dir, libraries_dir, versions_dir
from .utils import current_os, dir_size, download, rule_allowed, substitute

_KIND_MAP = {
    "Release": "release",
    "Snapshot": "snapshot",
    "Beta": "old_beta",
    "Alpha": "old_alpha",
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.+\-]+$")


def safe_version_id(version_id: str) -> str:
    version_id = str(version_id)
    if not version_id or not _SAFE_ID.fullmatch(version_id):
        raise ValueError("Некорректный идентификатор версии")
    return version_id


def _load_json(path: Path) -> dict:
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


MANIFEST_FALLBACK_URL = "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json"
MANIFEST_CACHE_SECONDS = 24 * 60 * 60


def get_manifest(force: bool = False, progress: Callable[[int, int], None] | None = None) -> dict:
    """Load the version manifest from a local cache, refreshing only when asked."""
    path = launcher_dir() / "version_manifest.json"
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < MANIFEST_CACHE_SECONDS
    if fresh and not force:
        return _load_json(path)

    last_error: Exception | None = None
    for url in (MANIFEST_URL, MANIFEST_FALLBACK_URL):
        try:
            download(url, path, progress=progress, timeout=(8, 20), retries=1)
            return _load_json(path)
        except Exception as exc:
            last_error = exc
    if path.exists():  # slow or blocked network: show the cached list instead of hanging
        return _load_json(path)
    raise RuntimeError(f"Не удалось загрузить список версий: {last_error}")


def filter_versions(manifest: dict, kind: str = "Все", search: str = "") -> list[dict]:
    entries = list(manifest.get("versions", []))
    wanted = _KIND_MAP.get(kind)
    if wanted:
        entries = [e for e in entries if e.get("type") == wanted]
    query = search.strip().lower()
    if query:
        entries = [e for e in entries if query in str(e.get("id", "")).lower()]
    return entries


def get_version_info(game_dir: str | Path, entry: dict) -> dict:
    """Download and parse the JSON metadata of one version."""
    version_id = safe_version_id(entry["id"] if isinstance(entry, dict) else entry)
    path = versions_dir(game_dir) / version_id / f"{version_id}.json"
    if not path.exists():
        url = entry.get("url") if isinstance(entry, dict) else None
        if not url:
            raise ValueError(f"Нет ссылки на метаданные версии {version_id}")
        download(url, path, sha1=entry.get("sha1"))
    return _load_json(path)


def get_version_info_by_id(game_dir: str | Path, version_id: str) -> dict:
    """Read a version JSON by id and resolve Mojang-style `inheritsFrom` chains."""
    version_id = safe_version_id(version_id)
    path = versions_dir(game_dir) / version_id / f"{version_id}.json"
    if not path.exists():
        raise ValueError(f"Метаданные версии {version_id} не найдены")
    data = _load_json(path)
    parent_id = data.get("inheritsFrom")
    if not parent_id:
        return data
    parent = get_version_info_by_id(game_dir, str(parent_id))
    merged = dict(parent)
    merged.update(data)
    merged["libraries"] = list(parent.get("libraries", [])) + list(data.get("libraries", []))
    parent_args = parent.get("arguments", {}) or {}
    child_args = data.get("arguments", {}) or {}
    if parent_args or child_args:
        arguments: dict[str, list] = {}
        for key in ("jvm", "game"):
            combined = list(parent_args.get(key, [])) + list(child_args.get(key, []))
            if combined:
                arguments[key] = combined
        merged["arguments"] = arguments
    return merged


def custom_version_entries(game_dir: str | Path) -> list[dict]:
    """Versions installed outside Mojang's manifest (Fabric, Forge, NeoForge)."""
    return [
        {
            "id": v["id"],
            "type": v.get("type", "release"),
            "releaseTime": v.get("releaseTime", ""),
            "url": None,
        }
        for v in installed_versions(game_dir)
    ]


def _legacy_path(name: str, classifier: str | None = None) -> str | None:
    parts = str(name).split(":")
    if len(parts) < 3:
        return None
    group, artifact, version = parts[0], parts[1], parts[2]
    cls = classifier or (parts[3] if len(parts) > 3 else None)
    rel = f"{group.replace('.', '/')}/{artifact}/{version}/{artifact}-{version}"
    if cls:
        rel += f"-{cls}"
    return rel + ".jar"


def resolve_downloads(
    info: dict,
    game_dir: str | Path,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """Turn a version JSON into download entries, classpath and native jars."""
    os_name, arch = current_os()
    game_dir = Path(game_dir)
    lib_dir = libraries_dir(game_dir)
    native_dir = versions_dir(game_dir) / safe_version_id(str(info.get("id", "unknown"))) / "natives"

    entries: list[dict] = []
    classpath: list[Path] = []
    natives: list[Path] = []
    seen: set[str] = set()

    def add(url: str, path: Path, sha1: str | None, size: int | None, label: str) -> None:
        key = str(path).lower()
        if key in seen:
            return
        seen.add(key)
        if not url:
            return
        entries.append({
            "url": url,
            "path": path,
            "sha1": sha1,
            "size": int(size or 0),
            "label": label,
        })

    # Libraries (in declared order — the classpath order matters).
    for lib in info.get("libraries", []):
        if not rule_allowed(lib.get("rules"), os_name, arch):
            continue
        downloads = lib.get("downloads") or {}
        artifact = downloads.get("artifact")
        native_key = (lib.get("natives") or {}).get(os_name)
        native_artifact = downloads.get("classifiers", {}).get(native_key) if native_key else None

        if artifact:
            path = lib_dir / artifact["path"]
            add(artifact.get("url"), path, artifact.get("sha1"), artifact.get("size"), f"библиотека {path.name}")
            classpath.append(path)
        elif lib.get("name") and not native_key:
            # Libraries with a `natives` mapping only ship classifier jars.
            rel = _legacy_path(lib["name"])
            if rel:
                path = lib_dir / rel
                # Old Mojang version JSONs omit `url`: libraries live on libraries.minecraft.net.
                base_url = str(lib.get("url") or "https://libraries.minecraft.net/").rstrip("/")
                add(base_url + "/" + rel, path, lib.get("sha1"), lib.get("size"), f"библиотека {path.name}")
                classpath.append(path)

        if native_key:
            native_path = None
            if native_artifact:
                native_path = lib_dir / native_artifact["path"]
                add(native_artifact.get("url"), native_path, native_artifact.get("sha1"), native_artifact.get("size"), f"нативная библиотека {native_path.name}")
            elif lib.get("name"):
                classifier = substitute(native_key, {"arch": "64" if arch == "x64" else "32"})
                rel = _legacy_path(lib["name"], classifier)
                if rel:
                    native_path = lib_dir / rel
                    base_url = str(lib.get("url") or "https://libraries.minecraft.net/").rstrip("/")
                    add(base_url + "/" + rel, native_path, lib.get("sha1"), lib.get("size"), f"нативная библиотека {native_path.name}")
            if native_path:
                natives.append(native_path)

    # Logging configuration (newer versions pass it as --log-config).
    logging_file = ((info.get("logging") or {}).get("client") or {}).get("file") or {}
    if logging_file.get("url"):
        name = logging_file.get("id") or Path(str(logging_file["url"])).name
        add(logging_file["url"], assets_dir(game_dir) / "logging" / name,
            logging_file.get("sha1"), logging_file.get("size"), "конфигурация логирования")

    # Asset index and all referenced objects.
    asset_index = info.get("assetIndex")
    if asset_index:
        index_path = assets_dir(game_dir) / "indexes" / f"{asset_index['id']}.json"
        if not index_path.exists():
            download(asset_index["url"], index_path, sha1=asset_index.get("sha1"), progress=progress)
        index = _load_json(index_path)
        for name, obj in (index.get("objects") or {}).items():
            digest = str(obj.get("hash", ""))
            if len(digest) < 2:
                continue
            path = assets_dir(game_dir) / "objects" / digest[:2] / digest
            if path.exists() and path.stat().st_size == int(obj.get("size", -1)):
                continue
            add(
                f"https://resources.download.minecraft.net/{digest[:2]}/{digest}",
                path,
                obj.get("sha1") or digest,
                obj.get("size"),
                f"ассет {name}",
            )

    client = (info.get("downloads") or {}).get("client")
    if client:
        version_id = safe_version_id(str(info.get("id", "unknown")))
        add(client.get("url"), versions_dir(game_dir) / version_id / f"{version_id}.jar",
            client.get("sha1"), client.get("size"), "клиент игры")

    return {
        "entries": entries,
        "classpath": classpath,
        "natives": natives,
        "native_dir": native_dir,
    }


def installed_versions(game_dir: str | Path) -> list[dict]:
    """List versions that have a JSON file in the versions folder."""
    result: list[dict] = []
    root = versions_dir(game_dir)
    if not root.exists():
        return result
    for child in root.iterdir():
        if not child.is_dir():
            continue
        json_path = child / f"{child.name}.json"
        if not json_path.exists():
            continue
        try:
            info = _load_json(json_path)
        except (OSError, ValueError):
            info = {}
        result.append({
            "id": child.name,
            "type": info.get("type", "release"),
            "releaseTime": info.get("releaseTime", ""),
            "size": dir_size(child),
            "jar": (child / f"{child.name}.jar").exists(),
            "path": str(child),
        })
    result.sort(key=lambda v: (v.get("releaseTime") or "", v["id"]), reverse=True)
    return result


def delete_version(game_dir: str | Path, version_id: str) -> int:
    """Delete an installed version folder and return freed bytes."""
    version_id = safe_version_id(version_id)
    root = versions_dir(game_dir).resolve()
    target = (root / version_id).resolve()
    if target.parent != root or not target.is_dir():
        raise ValueError("Версия не установлена")
    freed = dir_size(target)
    shutil.rmtree(target)
    return freed
