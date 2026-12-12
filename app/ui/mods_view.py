"""The 'Mods' tab: manage .jar mods in a configurable folder."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from ..config import save_settings
from ..loader_api import (
    SKIN_MOD_PREFIX,
    ensure_skin_mod,
    find_skin_mod,
    install_fabric,
    install_forge,
    loader_versions,
)
from ..mc_api import get_manifest, installed_versions
from ..utils import human_size

_DISABLED = ".disabled"


class ModsView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=6, pady=(6, 8))
        ctk.CTkLabel(top, text="Папка модов:", font=ctk.CTkFont(size=12)).pack(side="left")
        self.path_label = ctk.CTkLabel(
            top, text="", font=ctk.CTkFont(size=11), anchor="w", text_color=("#8A7868", "#A8937F")
        )
        self.path_label.pack(side="left", fill="x", expand=True, padx=8)
        ctk.CTkButton(top, text="Изменить...", width=110, command=self._pick_dir).pack(side="right")

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=6, pady=(0, 8))
        self.count_label = ctk.CTkLabel(toolbar, text="Моды: 0", font=ctk.CTkFont(size=13, weight="bold"))
        self.count_label.pack(side="left")
        ctk.CTkButton(toolbar, text="Обновить", width=90, command=self.refresh).pack(side="right", padx=(6, 0))
        ctk.CTkButton(toolbar, text="Открыть папку", width=120, command=self._open_dir).pack(side="right", padx=(6, 0))
        ctk.CTkButton(toolbar, text="Добавить JAR", width=120, command=self._add).pack(side="right")
        ctk.CTkButton(
            toolbar, text="Импорт набора", width=130, fg_color="transparent", border_width=1,
            command=self._import_pack,
        ).pack(side="left", padx=(12, 0))
        ctk.CTkButton(
            toolbar, text="Экспорт набора", width=130, fg_color="transparent", border_width=1,
            command=self._export_pack,
        ).pack(side="left", padx=(6, 0))

        loader = ctk.CTkFrame(self)
        loader.pack(fill="x", padx=6, pady=(0, 8))
        loader.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            loader, text="Загрузчик модов", font=ctk.CTkFont(size=13, weight="bold")
        ).grid(row=0, column=0, columnspan=5, sticky="w", padx=12, pady=(8, 2))

        ctk.CTkLabel(loader, text="Тип:", font=ctk.CTkFont(size=12)).grid(
            row=1, column=0, sticky="w", padx=(12, 6), pady=(2, 2)
        )
        self.loader_kind_var = ctk.StringVar(value="Fabric")
        ctk.CTkComboBox(
            loader,
            values=["Fabric", "Forge", "NeoForge"],
            variable=self.loader_kind_var,
            width=120,
            state="readonly",
            command=lambda _: self._on_loader_kind_changed(),
        ).grid(row=1, column=1, sticky="w", pady=(2, 2))

        ctk.CTkLabel(loader, text="Minecraft:", font=ctk.CTkFont(size=12)).grid(
            row=1, column=2, sticky="w", padx=(12, 6), pady=(2, 2)
        )
        self.game_version_var = ctk.StringVar(value=self._default_game_version())
        self.game_version_combo = ctk.CTkComboBox(
            loader,
            values=[],
            variable=self.game_version_var,
            width=110,
            state="readonly",
            command=lambda _: self._find_versions(),
        )
        self.game_version_combo.grid(row=1, column=3, sticky="w", pady=(2, 2))
        ctk.CTkButton(loader, text="Обновить список", width=110, command=self._find_versions).grid(
            row=1, column=4, sticky="w", padx=(8, 12), pady=(2, 2)
        )

        ctk.CTkLabel(loader, text="Версия:", font=ctk.CTkFont(size=12)).grid(
            row=2, column=0, sticky="w", padx=(12, 6), pady=(2, 8)
        )
        self.loader_version_var = ctk.StringVar()
        self.loader_version_combo = ctk.CTkComboBox(
            loader, values=[], variable=self.loader_version_var, width=260, state="readonly"
        )
        self.loader_version_combo.grid(row=2, column=1, columnspan=3, sticky="ew", pady=(2, 8))
        ctk.CTkButton(
            loader,
            text="Установить загрузчик",
            width=170,
            fg_color="#F08A24",
            hover_color="#B85A0C",
            command=self._install_loader,
        ).grid(row=2, column=4, sticky="w", padx=(8, 12), pady=(2, 8))

        skin_row = ctk.CTkFrame(loader, fg_color="transparent")
        skin_row.grid(row=3, column=0, columnspan=5, sticky="w", padx=12, pady=(0, 6))
        ctk.CTkLabel(
            skin_row, text="Скины Ely.by для всех игроков:", font=ctk.CTkFont(size=12)
        ).pack(side="left")
        ctk.CTkButton(
            skin_row, text="Установить CustomSkinLoader", width=210, command=self._install_skin_mod
        ).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(
            skin_row, text="(Modrinth)", font=ctk.CTkFont(size=11), text_color=("#8A7868", "#A8937F")
        ).pack(side="left", padx=(6, 0))

        self.loader_status = ctk.CTkLabel(
            loader, text="", font=ctk.CTkFont(size=11), anchor="w", text_color=("#8A7868", "#A8937F")
        )
        self.loader_status.grid(row=4, column=0, columnspan=5, sticky="w", padx=12, pady=(0, 8))

        self.list_frame = ctk.CTkScrollableFrame(self, label_text="Файлы модов (.jar)")
        self.list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 8))

        self.refresh()
        self._load_game_versions()

    @property
    def mods_dir(self) -> Path:
        custom = str(self.app.settings.get("mods_dir") or "").strip()
        return Path(custom) if custom else Path(self.app.settings["minecraft_dir"]) / "mods"

    def _default_game_version(self) -> str:
        try:
            for version in installed_versions(self.app.settings["minecraft_dir"]):
                if re.fullmatch(r"\d+\.\d+(\.\d+)?", version["id"]):
                    return version["id"]
        except Exception:
            pass
        return ""

    def _load_game_versions(self) -> None:
        """Fill the Minecraft dropdown from the manifest and installed versions."""
        def worker() -> None:
            ids: list[str] = []
            try:
                ids = [str(e["id"]) for e in get_manifest().get("versions", [])]
            except Exception:
                pass
            try:
                installed = [
                    v["id"] for v in installed_versions(self.app.settings["minecraft_dir"])
                    if re.fullmatch(r"\d+\.\d+(\.\d+)?", v["id"])
                ]
            except Exception:
                installed = []
            combined = installed + [i for i in ids if i not in installed]
            self.app.after(0, lambda: self._game_versions_found(combined))

        threading.Thread(target=worker, daemon=True).start()

    def _game_versions_found(self, versions: list[str]) -> None:
        self.game_version_combo.configure(values=versions[:200])
        if not self.game_version_var.get() and versions:
            self.game_version_var.set(versions[0])
        if self.game_version_var.get():
            self._find_versions()

    def _on_loader_kind_changed(self) -> None:
        self._clear_loader_versions()
        if self.game_version_var.get():
            self._find_versions()

    def _clear_loader_versions(self) -> None:
        self.loader_version_combo.configure(values=[])
        self.loader_version_var.set("")
        self.loader_status.configure(text="Выберите версию Minecraft")

    def _find_versions(self) -> None:
        kind = self.loader_kind_var.get()
        game = self.game_version_var.get().strip()
        if not game:
            messagebox.showerror("Ошибка", "Укажите версию Minecraft")
            return
        self.loader_status.configure(text=f"Ищем версии {kind} для Minecraft {game}...")

        def worker() -> None:
            try:
                versions = loader_versions(kind, game)
                self.app.after(0, lambda: self._versions_found(versions))
            except Exception as exc:
                self.app.after(0, lambda e=exc: self._loader_failed(str(e), show=False))

        threading.Thread(target=worker, daemon=True).start()

    def _versions_found(self, versions: list[str]) -> None:
        self.loader_version_combo.configure(values=versions[:100])
        if versions:
            self.loader_version_var.set(versions[0])
            self.loader_status.configure(text=f"Найдено версий: {len(versions)}")
        else:
            self.loader_version_var.set("")
            self.loader_status.configure(
                text=f"{self.loader_kind_var.get()} не поддерживает Minecraft {self.game_version_var.get()}"
            )

    _last_progress: float = 0.0

    def _report_loader_progress(self, label: str, current: int, total: int) -> None:
        now = time.monotonic()
        if now - self._last_progress < 0.1 and current < total:
            return
        self._last_progress = now
        self.app.after(0, lambda: self.loader_status.configure(text=label[:80]))
        self.app.after(0, lambda: self.app.set_status(label, current / total if total else None))

    def _install_loader(self) -> None:
        kind = self.loader_kind_var.get()
        game = self.game_version_var.get().strip()
        loader_version = self.loader_version_var.get().strip()
        if not game:
            messagebox.showerror("Ошибка", "Укажите версию Minecraft")
            return
        if not self.loader_version_combo.cget("values"):
            messagebox.showerror(
                "Ошибка",
                f"{kind} не поддерживает Minecraft {game} или список версий ещё не загружен.\n"
                "Выберите более свежую версию Minecraft.",
            )
            return
        if kind != "Fabric" and not loader_version:
            messagebox.showerror("Ошибка", "Укажите версию загрузчика (например, 1.21.4-54.1.22)")
            return

        def worker() -> None:
            try:
                game_dir = self.app.settings["minecraft_dir"]
                if kind == "Fabric":
                    version_id = install_fabric(
                        game_dir, game, loader_version or None, progress=self._report_loader_progress
                    )
                else:
                    version_id = install_forge(
                        game_dir, kind, loader_version, self.app.settings, progress=self._report_loader_progress
                    )
                self.app.after(0, lambda: self._installed_loader(version_id))
            except Exception as exc:
                self.app.after(0, lambda e=exc: self._loader_failed(str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _install_skin_mod(self) -> None:
        """Install the managed CustomSkinLoader so Ely.by skins show for every player."""
        self.loader_status.configure(text="Скачиваем CustomSkinLoader с Modrinth...")

        def worker() -> None:
            try:
                path = ensure_skin_mod(
                    self.mods_dir,
                    progress=self._report_loader_progress,
                    force=True,
                )
                self.app.after(0, lambda: self._skin_mod_done(path))
            except Exception as exc:
                self.app.after(
                    0, lambda e=exc: self._loader_failed(str(e), title="CustomSkinLoader")
                )

        threading.Thread(target=worker, daemon=True).start()

    def _skin_mod_done(self, path: Path) -> None:
        self.loader_status.configure(text=f"Установлено: {path.name}")
        self.app.set_status(f"CustomSkinLoader установлен: {path.name}", 1)
        self.refresh()

    def _installed_loader(self, version_id: str) -> None:
        self.loader_status.configure(text=f"Установлено: {version_id}")
        self.app.set_status(f"Загрузчик установлен: {version_id}", 1)
        self.app.refresh_library()

    def _loader_failed(
        self, message: str, show: bool = True, title: str = "Ошибка установки загрузчика"
    ) -> None:
        self.loader_status.configure(text=f"Ошибка: {message}")
        self.app.set_status(f"{title}: {message}", 0)
        if show:
            messagebox.showerror(title, message)

    @staticmethod
    def _class_internal_name(data: bytes) -> str | None:
        """Read the binary name (e.g. com/example/Mod) from a .class file."""
        if len(data) < 10 or data[:4] != b"\xca\xfe\xba\xbe":
            return None
        count = struct.unpack_from(">H", data, 8)[0]
        strings: dict[int, str] = {}
        classes: dict[int, int] = {}
        pos, index = 10, 1
        while index < count:
            if pos >= len(data):
                return None
            tag = data[pos]
            pos += 1
            try:
                if tag == 1:
                    length = struct.unpack_from(">H", data, pos)[0]
                    pos += 2
                    strings[index] = data[pos:pos + length].decode("utf-8", "replace")
                    pos += length
                elif tag in (7, 8, 16, 19, 20):
                    classes[index] = struct.unpack_from(">H", data, pos)[0]
                    pos += 2
                elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
                    pos += 4
                elif tag in (5, 6):
                    pos += 8
                    index += 1
                elif tag == 15:
                    pos += 3
                else:
                    return None
            except struct.error:
                return None
            index += 1
        if pos + 4 > len(data):
            return None
        this_class = struct.unpack_from(">H", data, pos + 2)[0]
        name_index = classes.get(this_class)
        return strings.get(name_index) if name_index else None

    def _pack_class(self, source: Path) -> None:
        """Wrap a compiled .class file into a .jar mod with minimal metadata."""
        source = Path(source)
        try:
            data = source.read_bytes()
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось прочитать .class файл:\n{exc}")
            return

        simple = re.sub(r"[^A-Za-z0-9_.$-]", "_", source.stem) or "ModClass"
        internal = self._class_internal_name(data)
        entry = f"{internal}.class" if internal else f"{simple}.class"
        modid = re.sub(r"[^a-z0-9_]", "", simple.lower()) or "custommod"
        jar_path = self.mods_dir / f"{simple}.jar"
        if jar_path.exists() and not messagebox.askyesno(
            "Замена файла", f"Файл {jar_path.name} уже есть. Заменить?"
        ):
            return
        info = [{
            "modid": modid,
            "name": simple,
            "version": "1.0.0",
            "description": "Упаковано из .class файла лаунчером PyMCLauncher",
        }]
        try:
            self.mods_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(jar_path, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(entry, data)
                archive.writestr("mcmod.info", json.dumps(info, ensure_ascii=False))
            if source.parent.resolve() == self.mods_dir.resolve():
                source.unlink(missing_ok=True)
        except (OSError, zipfile.BadZipFile) as exc:
            messagebox.showerror("Ошибка", f"Не удалось упаковать класс в JAR:\n{exc}")
            return
        self.app.set_status(f"Класс упакован в JAR: {jar_path.name}", 1)
        self.refresh()

    @staticmethod
    def _is_mod_archive(path: Path) -> bool:
        markers = ("mcmod.info", "fabric.mod.json", "mods.toml", "neoforge.mods.toml")
        try:
            with zipfile.ZipFile(path) as archive:
                names = [name.lower() for name in archive.namelist()]
        except (OSError, zipfile.BadZipFile):
            return False
        return any(name.endswith(markers) or name.endswith(".class") for name in names)

    def _import_zip(self, source: Path) -> None:
        """Extract .jar mods from a zip, or rename the zip itself into a .jar mod."""
        source = Path(source)
        try:
            with zipfile.ZipFile(source) as archive:
                names = [name for name in archive.namelist() if not name.endswith("/")]
                jars = [name for name in names if name.lower().endswith(".jar")]
                classes = [name for name in names if name.lower().endswith(".class")]

                if jars:
                    pairs = []
                    for name in jars:
                        base = Path(name).name
                        if base and base not in (".", ".."):
                            pairs.append((name, base))
                    if not pairs:
                        messagebox.showerror("Ошибка", "В архиве нет подходящих .jar файлов")
                        return
                    targets = [self.mods_dir / base for _name, base in pairs]
                    if any(t.exists() for t in targets) and not messagebox.askyesno(
                        "Замена файлов", "Некоторые моды уже есть. Перезаписать?"
                    ):
                        return
                    self.mods_dir.mkdir(parents=True, exist_ok=True)
                    for name, base in pairs:
                        with archive.open(name) as src, (self.mods_dir / base).open("wb") as out:
                            shutil.copyfileobj(src, out)
                    self.app.set_status(f"Из архива извлечено модов: {len(pairs)}", 1)
                    self.refresh()
                    return

                if self._is_mod_archive(source):
                    target = self.mods_dir / f"{source.stem}.jar"
                    if target.exists() and not messagebox.askyesno(
                        "Замена файла", f"Файл {target.name} уже есть. Заменить?"
                    ):
                        return
                    self.mods_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    self.app.set_status(f"Архив импортирован как мод: {target.name}", 1)
                    self.refresh()
                    return

                if classes:
                    with tempfile.TemporaryDirectory(prefix="mcl-zip-") as tmp:
                        for name in classes:
                            archive.extract(name, tmp)
                        for extracted in Path(tmp).rglob("*.class"):
                            target = self.mods_dir / extracted.name
                            shutil.copy2(extracted, target)
                            self._pack_class(target)
                    return

                messagebox.showerror("Ошибка", "В архиве нет .jar или .class файлов мода")
        except (OSError, zipfile.BadZipFile) as exc:
            messagebox.showerror("Ошибка", f"Не удалось открыть ZIP:\n{exc}")

    def _mod_files(self) -> list[Path]:
        """User mods; the managed CustomSkinLoader is excluded from packs."""
        try:
            return sorted(
                p for p in self.mods_dir.iterdir()
                if p.is_file()
                and p.name.lower().endswith((".jar", ".jar" + _DISABLED))
                and not p.name.lower().startswith(SKIN_MOD_PREFIX)
            )
        except OSError:
            return []

    def _export_pack(self) -> None:
        """Pack mods plus version/loader info so a friend can reproduce the setup."""
        files = self._mod_files()
        if not files:
            messagebox.showinfo("Набор модов", "В папке модов пока нет .jar файлов")
            return
        game = self.game_version_var.get().strip()
        kind = self.loader_kind_var.get()
        loader_version = self.loader_version_var.get().strip()
        target = filedialog.asksaveasfilename(
            title="Сохранить набор модов",
            defaultextension=".zip",
            initialfile=f"mods-{game or 'minecraft'}-{kind}.zip",
            filetypes=[("Набор модов", "*.zip")],
        )
        if not target:
            return
        mods_info = []
        for path in files:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            mods_info.append({
                "name": path.name,
                "size": len(data),
                "sha1": hashlib.sha1(data).hexdigest(),
            })
        pack = {
            "format": 1,
            "launcher": "PyMCLauncher",
            "minecraft": game,
            "loader": {"kind": kind, "version": loader_version},
            "mods": mods_info,
        }
        try:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("pack.json", json.dumps(pack, ensure_ascii=False, indent=2))
                for path in files:
                    archive.write(path, f"mods/{path.name}")
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось сохранить набор:\n{exc}")
            return
        self.app.set_status(f"Набор модов сохранён: {len(files)} шт. → {Path(target).name}", 1)

    def _import_pack(self) -> None:
        """Restore a mod set exported by another player."""
        source = filedialog.askopenfilename(
            title="Импорт набора модов",
            filetypes=[("Набор модов", "*.zip"), ("Все файлы", "*.*")],
        )
        if not source:
            return
        source = Path(source)
        try:
            with zipfile.ZipFile(source) as archive:
                names = archive.namelist()
                if "pack.json" not in names:
                    # Обычный архив с модами — обрабатываем как раньше.
                    self._import_zip(source)
                    return
                try:
                    pack = json.loads(archive.read("pack.json").decode("utf-8"))
                except ValueError:
                    pack = {}
                mods = [
                    (name, Path(name).name)
                    for name in names
                    if name.lower().startswith("mods/") and not name.endswith("/")
                ]
                if not mods:
                    messagebox.showerror("Ошибка", "В наборе нет модов")
                    return
                self.mods_dir.mkdir(parents=True, exist_ok=True)
                existing = [base for _name, base in mods if (self.mods_dir / base).exists()]
                if existing and not messagebox.askyesno(
                    "Замена файлов",
                    f"Уже есть {len(existing)} мод(ов). Перезаписать их?",
                ):
                    return
                for name, base in mods:
                    with archive.open(name) as src, (self.mods_dir / base).open("wb") as out:
                        shutil.copyfileobj(src, out)
        except (OSError, zipfile.BadZipFile) as exc:
            messagebox.showerror("Ошибка", f"Не удалось импортировать набор:\n{exc}")
            return

        self.refresh()
        game = str(pack.get("minecraft") or "").strip()
        loader = pack.get("loader") or {}
        kind = str(loader.get("kind") or "").strip()
        loader_version = str(loader.get("version") or "").strip()
        summary = f"Импортировано модов: {len(mods)}"
        if game:
            summary += f"\nMinecraft: {game}"
        if kind:
            summary += f"\nЗагрузчик: {kind} {loader_version}".rstrip()
        self.app.set_status(summary.replace("\n", " · "), 1)

        if kind in ("Fabric", "Forge", "NeoForge"):
            if messagebox.askyesno(
                "Набор модов",
                f"{summary}\n\nУстановить этот загрузчик, чтобы моды заработали?",
            ):
                self.loader_kind_var.set(kind)
                self.game_version_var.set(game)
                self.loader_version_combo.configure(values=[loader_version] if loader_version else [])
                self.loader_version_var.set(loader_version)
                self._install_loader()

    def refresh(self) -> None:
        canvas = getattr(self.list_frame, "_parent_canvas", None)
        try:
            scroll = canvas.yview()[0] if canvas is not None else 0.0
        except Exception:
            scroll = 0.0

        def restore_scroll() -> None:
            if canvas is not None:
                try:
                    canvas.update_idletasks()
                    canvas.yview_moveto(scroll)
                except Exception:
                    pass

        for widget in self.list_frame.winfo_children():
            widget.destroy()
        directory = self.mods_dir
        self.path_label.configure(text=str(directory))
        try:
            directory.mkdir(parents=True, exist_ok=True)
            files = sorted(
                (
                    p for p in directory.iterdir()
                    if p.is_file()
                    and p.name.lower().endswith((".jar", ".jar" + _DISABLED, ".class", ".zip"))
                    and not p.name.lower().startswith(SKIN_MOD_PREFIX)
                ),
                key=lambda p: p.name.lower(),
            )
        except OSError as exc:
            self.count_label.configure(text="Ошибка чтения папки модов")
            self.app.set_status(f"Ошибка чтения папки модов: {exc}", 0)
            return

        if find_skin_mod(directory) is None:
            self._make_missing_skin_mod_row()

        enabled = sum(1 for p in files if not p.name.lower().endswith(_DISABLED))
        self.count_label.configure(text=f"Модов: {len(files)} · включено: {enabled}")
        if not files:
            ctk.CTkLabel(
                self.list_frame,
                text="В папке нет модов.\n«Добавить JAR» принимает .jar, .zip и .class.",
                font=ctk.CTkFont(size=12),
                text_color=("#8A7868", "#A8937F"),
                justify="center",
            ).pack(pady=40)
            restore_scroll()
            return
        for path in files:
            self._make_row(path)
        restore_scroll()

    def _make_missing_skin_mod_row(self) -> None:
        frame = ctk.CTkFrame(self.list_frame, fg_color="#3A1E1E", border_width=1, border_color="#B23B3B")
        frame.pack(fill="x", pady=(0, 6), padx=2)
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            frame,
            text="CustomSkinLoader не найден",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=("#FF8A8A", "#FF8A8A"),
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(
            frame,
            text="Без него скины Ely.by не отображаются у других игроков.",
            font=ctk.CTkFont(size=11),
            text_color=("#E0B8B8", "#E0B8B8"),
        ).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))
        ctk.CTkButton(
            frame,
            text="Восстановить CustomSkinLoader",
            width=220,
            fg_color="#F08A24",
            hover_color="#B85A0C",
            command=self._restore_skin_mod,
        ).grid(row=0, column=1, rowspan=2, padx=12, pady=8)

    def _restore_skin_mod(self) -> None:
        self.loader_status.configure(text="Восстанавливаем CustomSkinLoader...")

        def worker() -> None:
            try:
                path = ensure_skin_mod(self.mods_dir, progress=self._report_loader_progress, force=True)
                self.app.after(0, lambda: self._skin_mod_done(path))
            except Exception as exc:
                self.app.after(
                    0, lambda e=exc: self._loader_failed(str(e), title="CustomSkinLoader")
                )

        threading.Thread(target=worker, daemon=True).start()

    def _make_row(self, path: Path) -> None:
        is_class = path.suffix.lower() == ".class"
        is_zip = path.suffix.lower() == ".zip"
        enabled = not is_class and not is_zip and not path.name.lower().endswith(_DISABLED)
        frame = ctk.CTkFrame(self.list_frame)
        frame.pack(fill="x", pady=3, padx=2)
        frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(frame, text=path.name, font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=12, pady=(8, 0)
        )
        try:
            size = human_size(path.stat().st_size)
        except OSError:
            size = "?"
        state = (
            "класс · нужен JAR" if is_class
            else "архив · требует распаковки" if is_zip
            else ("включён" if enabled else "отключён")
        )
        ctk.CTkLabel(
            frame,
            text=f"{size} · {state}",
            font=ctk.CTkFont(size=11),
            text_color=("#F08A24" if enabled or is_class or is_zip else ("#8A7868", "#A8937F")),
        ).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))

        ctk.CTkButton(
            frame,
            text="Упаковать в JAR" if is_class else ("Распаковать" if is_zip else ("Выключить" if enabled else "Включить")),
            width=140 if is_class or is_zip else 110,
            fg_color=("#F08A24" if enabled or is_class or is_zip else "#6B4A2A"),
            hover_color=("#B85A0C" if enabled or is_class or is_zip else "#8A5E33"),
            command=(lambda p=path: self._pack_class(p)) if is_class
            else (lambda p=path: self._import_zip(p)) if is_zip
            else (lambda p=path: self._toggle(p)),
        ).grid(row=0, column=1, rowspan=2, padx=(8, 4), pady=8)
        ctk.CTkButton(
            frame,
            text="Удалить",
            width=90,
            fg_color="#B23B3B",
            hover_color="#8E2E2E",
            command=lambda p=path: self._delete(p),
        ).grid(row=0, column=2, rowspan=2, padx=(4, 12), pady=8)

    def _add(self) -> None:
        source = filedialog.askopenfilename(
            title="Выберите JAR, ZIP или .class файл мода",
            filetypes=[
                ("Моды", "*.jar;*.zip;*.class"),
                ("JAR файлы", "*.jar"),
                ("ZIP архивы", "*.zip"),
                ("CLASS файлы", "*.class"),
                ("Все файлы", "*.*"),
            ],
        )
        if not source:
            return
        suffix = Path(source).suffix.lower()
        if suffix == ".class":
            self._pack_class(Path(source))
            return
        if suffix == ".zip":
            self._import_zip(Path(source))
            return
        target_dir = self.mods_dir
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось создать папку модов:\n{exc}")
            return
        target = target_dir / Path(source).name
        if target.exists() and not messagebox.askyesno("Замена файла", f"Файл {target.name} уже есть. Заменить?"):
            return
        try:
            shutil.copy2(source, target)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось скопировать мод:\n{exc}")
            return
        self.app.set_status(f"Мод добавлен: {target.name}", 1)
        self.refresh()

    def _toggle(self, path: Path) -> None:
        disabled = path.name.lower().endswith(_DISABLED)
        other = path.with_name(path.name[:-len(_DISABLED)]) if disabled else path.with_name(path.name + _DISABLED)
        if other.exists():
            messagebox.showerror("Ошибка", f"Файл {other.name} уже существует")
            return
        try:
            path.rename(other)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось переименовать файл:\n{exc}")
            return
        self.app.set_status(f"Мод {'включён' if disabled else 'отключён'}: {other.name}", 1)
        self.refresh()

    def _delete(self, path: Path) -> None:
        if not messagebox.askyesno("Удаление мода", f"Удалить {path.name}?"):
            return
        try:
            path.unlink()
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось удалить файл:\n{exc}")
            return
        self.app.set_status(f"Мод удалён: {path.name}", 0)
        self.refresh()

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(self.mods_dir), title="Папка с модами")
        if not chosen:
            return
        self.app.settings["mods_dir"] = chosen
        save_settings(self.app.settings)
        self.refresh()

    def _open_dir(self) -> None:
        path = self.mods_dir
        try:
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось открыть папку:\n{exc}")
