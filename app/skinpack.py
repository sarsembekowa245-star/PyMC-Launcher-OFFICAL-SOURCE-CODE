"""Show a custom skin without Mojang: build and enable a local resource pack."""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

PACK_NAME = "PyMC_Skin.zip"

# Texture paths used by different Minecraft eras, from 1.5 texture packs to 1.20+.
_TEXTURE_TARGETS = (
    "assets/minecraft/textures/entity/steve.png",
    "assets/minecraft/textures/entity/alex.png",
    "assets/minecraft/textures/entity/player/wide/steve.png",
    "assets/minecraft/textures/entity/player/slim/alex.png",
    "mob/char.png",
)

_DESCRIPTION = "PyMC Launcher: мой скин"


def build_skin_pack(skin_path: Path, game_dir: Path) -> Path:
    """Create resourcepacks/PyMC_Skin.zip that replaces the default player textures."""
    target = Path(game_dir) / "resourcepacks" / PACK_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    data = Path(skin_path).read_bytes()
    meta = {
        "pack": {
            "pack_format": 1,  # lowest format: old versions accept it, new ones warn but allow it
            "supported_formats": [1, 99],
            "description": _DESCRIPTION,
        }
    }
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("pack.mcmeta", json.dumps(meta, ensure_ascii=False))
        for path in _TEXTURE_TARGETS:
            archive.writestr(path, data)
    return target


def _edit_options(options: Path, enabled: bool) -> bool:
    """Add or remove the pack from options.txt, keeping the rest of the file intact."""
    options = Path(options)
    if not options.exists():
        return False
    text = options.read_text(encoding="utf-8", errors="replace")
    entry = f"file/{PACK_NAME}"
    changed = False
    for key in ("resourcePacks", "incompatibleResourcePacks"):
        pattern = re.compile(rf"^({key}):(\[.*\])$", re.MULTILINE)
        match = pattern.search(text)
        if not match:
            continue
        try:
            values = json.loads(match.group(2))
        except ValueError:
            continue
        if not isinstance(values, list):
            continue
        if enabled and entry not in values:
            values.append(entry)
            changed = True
        elif not enabled and entry in values:
            values.remove(entry)
            changed = True
        text = text[: match.start(2)] + json.dumps(values, separators=(",", ":")) + text[match.end(2):]
    if changed:
        try:
            options.write_text(text, encoding="utf-8")
        except OSError:
            return False
    return changed


def enable_skin_pack(game_dir: Path) -> bool:
    return _edit_options(Path(game_dir) / "options.txt", True)


def disable_skin_pack(game_dir: Path) -> bool:
    return _edit_options(Path(game_dir) / "options.txt", False)


def remove_skin_pack(game_dir: Path) -> None:
    try:
        (Path(game_dir) / "resourcepacks" / PACK_NAME).unlink(missing_ok=True)
    except OSError:
        pass
