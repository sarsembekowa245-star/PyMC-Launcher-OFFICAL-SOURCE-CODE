"""Build the Java command line and start Minecraft."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .auth import Account
from .config import APP_VERSION, assets_dir, launcher_dir, logs_dir, versions_dir
from .mc_api import resolve_downloads, safe_version_id
from .utils import current_os, rule_allowed, substitute


class GameError(Exception):
    """Human-readable launch problem."""


def _java_major(path: str) -> int:
    """Read the Java major version by running `java -version`."""
    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        result = subprocess.run(
            [path, "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=6,
            creationflags=flags,
        )
        text = result.stdout.decode("utf-8", errors="ignore")
    except Exception:
        return 0
    match = re.search(r'version\s+"?(\d+)(?:\.(\d+))?', text)
    if not match:
        return 0
    major = int(match.group(1))
    return int(match.group(2) or 0) if major == 1 else major


def detect_java(settings: dict[str, Any]) -> str:
    configured = str(settings.get("java_path", "") or "").strip()
    if configured:
        return configured  # let Popen produce a clear error if the path is wrong

    candidates: list[str] = []
    if sys.platform == "win32":
        java_home = os.environ.get("JAVA_HOME")
        if java_home:
            candidates.append(str(Path(java_home) / "bin" / "java.exe"))
        bases = (
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramFiles(x86)", ""),
            os.environ.get("LOCALAPPDATA", ""),
            str(Path.home()),
        )
        patterns = (
            "Java/*/bin/java.exe",
            "Eclipse Adoptium/*/bin/java.exe",
            "Microsoft/*/bin/java.exe",
            "jdk*/bin/java.exe",
            ".jdks/*/bin/java.exe",
        )
        for base in bases:
            if base:
                for pattern in patterns:
                    candidates.extend(str(p) for p in sorted(Path(base).glob(pattern), reverse=True))
    on_path = shutil.which("java")
    if on_path:
        candidates.append(on_path)

    unique: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = candidate.lower()
        if candidate and Path(candidate).is_file() and key not in seen:
            seen.add(key)
            unique.append(candidate)
    if not unique:
        raise GameError("Java не найдена. Установите Java 17+ или укажите путь к java.exe в настройках.")

    # Prefer the newest installed JDK, since modern Minecraft needs Java 17/21.
    scored = [(_java_major(path), path) for path in unique]
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1] if scored[0][0] else unique[0]


def _argument_values(arg: Any, values: dict[str, str], os_name: str, arch: str) -> list[str]:
    if isinstance(arg, str):
        return [substitute(arg, values)]
    if isinstance(arg, dict):
        if not rule_allowed(arg.get("rules"), os_name, arch):
            return []
        if arg.get("features"):
            return []  # feature-gated arguments are for specific launcher modes
        raw = arg.get("value", [])
        items = raw if isinstance(raw, list) else [raw]
        return [substitute(str(item), values) for item in items]
    return []


def build_command(
    version_id: str,
    info: dict,
    game_dir: str | Path,
    account: Account,
    settings: dict[str, Any],
    server: str | None = None,
) -> list[str]:
    version_id = safe_version_id(version_id)
    game_dir = Path(game_dir)
    os_name, arch = current_os()

    resolved = resolve_downloads(info, game_dir)
    classpath = [Path(p) for p in resolved["classpath"]]
    client = versions_dir(game_dir) / version_id / f"{version_id}.jar"
    if client not in classpath:
        classpath.append(client)

    logging_file = ((info.get("logging") or {}).get("client") or {}).get("file") or {}
    logging_name = logging_file.get("id") or Path(str(logging_file.get("url", "log4j2.xml"))).name
    logging_path = assets_dir(game_dir) / "logging" / logging_name

    values: dict[str, str] = {
        "natives_directory": str(resolved["native_dir"]),
        "launcher_name": "PyMCLauncher",
        "launcher_version": APP_VERSION,
        "classpath": os.pathsep.join(str(p) for p in classpath),
        "auth_player_name": account.username,
        "version_name": version_id,
        "game_directory": str(game_dir),
        "assets_root": str(assets_dir(game_dir)),
        "assets_index_name": str(info.get("assets") or "legacy"),
        "auth_uuid": account.uuid,
        "auth_access_token": account.access_token,
        "auth_session": account.access_token,
        "user_type": "mojang" if getattr(account, "kind", "microsoft") in ("offline", "elyby") else "msa",
        "version_type": str(info.get("type") or "release"),
        "game_assets": str(assets_dir(game_dir) / "virtual" / str(info.get("assets") or "legacy")),
        "path": str(logging_path),
        "clientid": "",
        "auth_xuid": "",
    }

    jvm: list[str] = []
    for arg in (info.get("arguments") or {}).get("jvm", []):
        jvm.extend(_argument_values(arg, values, os_name, arch))
    if not any(a == "-cp" or a == "-classpath" for a in jvm):
        jvm.extend(["-cp", values["classpath"]])
    if not any(a.startswith("-Djava.library.path=") for a in jvm):
        jvm.insert(0, f"-Djava.library.path={resolved['native_dir']}")

    memory = max(512, int(settings.get("memory_mb", 2048) or 2048))
    jvm.insert(0, f"-Xmx{memory}M")

    if getattr(account, "kind", "microsoft") == "elyby":
        # authlib-injector makes the game use the Ely.by auth/skin servers.
        injector = launcher_dir() / "authlib-injector.jar"
        if injector.exists():
            jvm.insert(0, f"-javaagent:{injector}=ely.by")
        else:
            raise GameError(
                "Для аккаунта Ely.by нужен authlib-injector, но его нет. "
                "Перезапустите лаунчер с интернетом или войдите заново."
            )

    game_args: list[str] = []
    for arg in (info.get("arguments") or {}).get("game", []):
        game_args.extend(_argument_values(arg, values, os_name, arch))
    if not game_args and info.get("minecraftArguments"):
        # Split first, substitute afterwards: Windows paths contain backslashes.
        game_args = [substitute(token, values) for token in shlex.split(str(info["minecraftArguments"]))]
    if server:
        game_args.extend(["--quickPlayMultiplayer", server.strip()])

    java = detect_java(settings)
    main_class = str(info.get("mainClass") or "net.minecraft.client.main.Main")
    return [java, *jvm, main_class, *game_args]


def launch_game(
    version_id: str,
    info: dict,
    game_dir: str | Path,
    account: Account,
    settings: dict[str, Any],
    server: str | None = None,
) -> tuple[subprocess.Popen, list[str], Path]:
    """Start the game and redirect its output to a log file."""
    command = build_command(version_id, info, game_dir, account, settings, server=server)
    game_dir = Path(game_dir)
    game_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir() / f"game-{version_id}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    try:
        with log_path.open("wb") as out:
            process = subprocess.Popen(command, cwd=str(game_dir), stdout=out, stderr=subprocess.STDOUT)
    except OSError as exc:
        raise GameError(f"Не удалось запустить игру: {exc}") from exc
    return process, command, log_path
