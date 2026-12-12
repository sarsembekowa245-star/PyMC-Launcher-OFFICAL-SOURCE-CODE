# -*- mode: python ; coding: utf-8 -*-
"""Однофайловая сборка лаунчера: dist/PyMC.Launcher.exe"""
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = []
datas += collect_data_files("customtkinter")
datas += collect_data_files("certifi")  # HTTPS-сертификаты для Mojang/Microsoft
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
