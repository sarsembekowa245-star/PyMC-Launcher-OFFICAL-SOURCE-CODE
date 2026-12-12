"""Small helpers shared by the installer, launcher and UI."""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, Iterable

import requests

ProgressCB = Callable[[int, int], None]


class DownloadCancelled(Exception):
    """Raised when the user cancels a download."""


class FileBusyError(RuntimeError):
    """The destination file is locked by another program (game, antivirus)."""


def human_size(num: float) -> str:
    num = float(num or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if abs(num) < 1024.0:
            if unit == "Б":
                return f"{int(num)} {unit}"
            return f"{num:.1f} {unit}".replace(".0 ", " ")
        num /= 1024.0
    return f"{num:.1f} ПБ"


def sha1_file(path: Path) -> str | None:
    sha = hashlib.sha1()
    try:
        with Path(path).open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                sha.update(chunk)
    except OSError:
        return None
    return sha.hexdigest()


def replace_with_retry(src: Path, dest: Path, delays: tuple[float, ...] = (0, 0.5, 1, 2, 4)) -> None:
    """Replace *dest* with *src*, retrying while Windows reports the file as busy."""
    src = Path(src)
    dest = Path(dest)
    for delay in delays:
        if delay:
            time.sleep(delay)
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            continue
        except OSError as exc:
            if getattr(exc, "winerror", None) in (5, 32) or exc.errno in (13, 32):
                continue
            raise
    raise FileBusyError(
        f"файл {dest.name} занят другой программой (Minecraft или антивирус). "
        "Закройте игру и нажмите «Восстановить CustomSkinLoader» ещё раз."
    )


def download(
    url: str,
    dest: Path,
    progress: ProgressCB | None = None,
    cancel: Callable[[], bool] | None = None,
    sha1: str | None = None,
    timeout: tuple[int, int] = (15, 90),
    session: requests.Session | None = None,
    retries: int = 3,
) -> Path:
    """Download a file to *dest* atomically, with optional progress and SHA-1 check."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    http = session or requests

    last_error: Exception | None = None
    for attempt in range(retries):
        if cancel and cancel():
            part.unlink(missing_ok=True)
            raise DownloadCancelled()
        try:
            with http.get(url, stream=True, timeout=timeout) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                with part.open("wb") as fh:
                    for chunk in response.iter_content(chunk_size=256 * 1024):
                        if cancel and cancel():
                            raise DownloadCancelled()
                        if chunk:
                            fh.write(chunk)
                            done += len(chunk)
                            if progress:
                                progress(done, total)
            if sha1 and sha1_file(part) != sha1:
                raise ValueError(f"несовпадение SHA-1: {dest.name}")
            replace_with_retry(part, dest)
            return dest
        except DownloadCancelled:
            part.unlink(missing_ok=True)
            raise
        except FileBusyError:
            part.unlink(missing_ok=True)
            raise
        except Exception as exc:  # network hiccup / bad hash -> retry
            last_error = exc
            part.unlink(missing_ok=True)
            if attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"не удалось скачать {dest.name}: {last_error}")


def extract_natives(zip_path: Path, dest: Path) -> None:
    """Extract native libraries, skipping metadata and signature files."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    skip_names = {".git", "META-INF"}
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            name = member.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if not parts or any(p in skip_names for p in parts):
                continue
            if name.endswith((".SF", ".RSA", ".DSA")):
                continue
            target = dest.joinpath(*parts)
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def current_os() -> tuple[str, str]:
    """Return (Minecraft OS name, Minecraft arch name)."""
    if sys.platform == "win32":
        os_name = "windows"
    elif sys.platform == "darwin":
        os_name = "osx"
    else:
        os_name = "linux"
    machine = (
        os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64")
        if sys.platform == "win32"
        else platform.machine()
    ).lower()
    arch = "x86" if machine in ("x86", "i386", "i686", "386") else "arm64" if "arm" in machine else "x64"
    return os_name, arch


def rule_allowed(rules: Iterable[dict] | None, os_name: str | None = None, arch: str | None = None) -> bool:
    """Evaluate Mojang's allow/deny rules for a library or argument."""
    rules = list(rules or [])
    if not rules:
        return True
    os_name = os_name or current_os()[0]
    arch = arch or current_os()[1]

    # When only deny rules exist, everything else is allowed by default.
    allowed = not any(r.get("action") == "allow" for r in rules)
    for rule in rules:
        spec = rule.get("os")
        matches = True
        if spec:
            if spec.get("name") and spec["name"] != os_name:
                matches = False
            if spec.get("arch") and spec["arch"] != arch:
                matches = False
            if spec.get("version") and not re.search(str(spec["version"]), sys.version):
                matches = False
        if not matches:
            continue
        if rule.get("action") == "allow":
            allowed = True
        elif rule.get("action") == "deny":
            allowed = False
    return allowed


def substitute(text: str, values: dict[str, object]) -> str:
    """Replace ${placeholders}; unknown ones become empty strings."""
    return re.sub(r"\$\{([^}]+)\}", lambda m: str(values.get(m.group(1), "")), str(text))


def dir_size(path: Path) -> int:
    path = Path(path)
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total
