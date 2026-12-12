# -*- mode: python ; coding: utf-8 -*-
"""Однофайловая сборка лаунчера: dist/PyMC.Launcher.exe"""
import sysconfig
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = []
datas += collect_data_files("customtkinter")

# HTTPS CA bundle. Take it explicitly: some certifi installs lack cacert.pem,
# and collect_data_files would silently ship an exe without certificates.
_site_packages = Path(sysconfig.get_paths()["purelib"])
_ca_candidates = [
    _site_packages / "certifi" / "cacert.pem",
    _site_packages / "pip" / "_vendor" / "certifi" / "cacert.pem",
]
_ca_bundle = next((path for path in _ca_candidates if path.is_file()), None)
if _ca_bundle is None:
    raise RuntimeError("cacert.pem не найден: переустановите certifi или pip")
datas += [(str(_ca_bundle), "certifi")]

datas += [("themes/dark_mandarin.json", "themes")]  # тёмно-мандариновая тема

hiddenimports = []
hiddenimports += collect_submodules("customtkinter")
hiddenimports += ["requests", "certifi", "tkinter", "_tkinter"]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PyMC.Launcher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
