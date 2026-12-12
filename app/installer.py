"""Install, verify and remove Minecraft versions."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from .config import versions_dir
from .mc_api import delete_version, resolve_downloads, safe_version_id
from .utils import DownloadCancelled, download, extract_natives, human_size, sha1_file

# progress(label, current_file, total_files)
ProgressCB = Callable[[str, int, int], None]


def is_installed(game_dir: str | Path, version_id: str, require_jar: bool = True) -> bool:
    try:
        version_id = safe_version_id(version_id)
    except ValueError:
        return False
    folder = versions_dir(game_dir) / version_id
    if not (folder / f"{version_id}.json").exists():
        return False
    return not require_jar or (folder / f"{version_id}.jar").exists()


def install_version(
    version_id: str,
    game_dir: str | Path,
    info: dict,
    progress: ProgressCB | None = None,
    cancel: threading.Event | None = None,
    verify_existing: bool = True,
) -> None:
    """Download the client, libraries, assets and natives for one version."""
    version_id = safe_version_id(version_id)
    game_dir = Path(game_dir)

    def report(label: str, current: int, total: int) -> None:
        if progress:
            progress(label, current, total)

    def cancelled() -> bool:
        return bool(cancel and cancel.is_set())

    report("Готовим список файлов...", 0, 1)
    resolved = resolve_downloads(info, game_dir)
    entries = resolved["entries"]
    total = len(entries)
    report(f"Файлов к проверке: {total}", 0, total)

    for index, entry in enumerate(entries, start=1):
        if cancelled():
            raise DownloadCancelled()
        path: Path = entry["path"]
        if path.exists() and (
            not verify_existing or not entry["sha1"] or sha1_file(path) == entry["sha1"]
        ):
            report(f"Уже есть: {entry['label']}", index, total)
            continue

        def per_file(done: int, size: int, e: dict = entry, i: int = index) -> None:
            if size:
                report(f"{e['label']}: {human_size(done)} / {human_size(size)}", i - 1, total)
            else:
                report(f"{e['label']}: {human_size(done)}", i - 1, total)

        download(
            entry["url"],
            path,
            progress=per_file,
            cancel=cancelled,
            sha1=entry["sha1"],
        )
        report(f"Готово: {entry['label']}", index, total)

    native_dir: Path = resolved["native_dir"]
    native_dir.mkdir(parents=True, exist_ok=True)
    for jar in resolved["natives"]:
        if cancelled():
            raise DownloadCancelled()
        if jar.exists():
            extract_natives(jar, native_dir)

    report("Версия установлена", total, total)


__all__ = ["is_installed", "install_version", "delete_version", "DownloadCancelled"]
