"""The 'Maps' tab: import world ZIP archives and manage saved worlds."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from ..config import save_settings
from ..utils import dir_size, human_size


class MapsView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=6, pady=(6, 8))
        ctk.CTkLabel(top, text="Папка миров:", font=ctk.CTkFont(size=12)).pack(side="left")
        self.path_label = ctk.CTkLabel(
            top, text="", font=ctk.CTkFont(size=11), anchor="w", text_color=("#8A7868", "#A8937F")
        )
        self.path_label.pack(side="left", fill="x", expand=True, padx=8)
        ctk.CTkButton(top, text="Изменить...", width=110, command=self._pick_dir).pack(side="right")

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=6, pady=(0, 8))
        self.count_label = ctk.CTkLabel(toolbar, text="Миры: 0", font=ctk.CTkFont(size=13, weight="bold"))
        self.count_label.pack(side="left")
        ctk.CTkButton(toolbar, text="Обновить", width=90, command=self.refresh).pack(side="right", padx=(6, 0))
        ctk.CTkButton(toolbar, text="Открыть папку", width=120, command=self._open_dir).pack(side="right", padx=(6, 0))
        ctk.CTkButton(
            toolbar, text="Загрузить ZIP с картой", width=170, command=self._upload
        ).pack(side="right")

        self.list_frame = ctk.CTkScrollableFrame(self, label_text="Сохранённые миры")
        self.list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 8))

        self.refresh()

    @property
    def saves_dir(self) -> Path:
        custom = str(self.app.settings.get("saves_dir") or "").strip()
        return Path(custom) if custom else Path(self.app.settings["minecraft_dir"]) / "saves"

    # ----------------------------------------------------------------- helpers
    def _worlds(self) -> list[Path]:
        root = self.saves_dir
        if not root.exists():
            return []
        worlds = [child for child in root.iterdir() if child.is_dir() and (child / "level.dat").exists()]
        worlds.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        return worlds

    @staticmethod
    def _safe_extract(archive: zipfile.ZipFile, destination: Path) -> None:
        destination = destination.resolve()
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if destination != target and destination not in target.parents:
                continue  # защита от ../ в архиве
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)

    def _detect_worlds(self, folder: Path, archive_name: str) -> list[tuple[str, Path]]:
        """Find world folders (folders containing level.dat) inside an archive."""
        if (folder / "level.dat").exists():
            return [(Path(archive_name).stem or "Мир", folder)]
        found: list[tuple[str, Path]] = []
        chosen: list[Path] = []
        for level in sorted(folder.rglob("level.dat")):
            world = level.parent
            if any(world == parent or parent in world.parents for parent in chosen):
                continue
            chosen.append(world)
            name = world.name if world != folder else (Path(archive_name).stem or "Мир")
            found.append((name, world))
        return found

    # -------------------------------------------------------------------- list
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
        self.path_label.configure(text=str(self.saves_dir))
        worlds = self._worlds()
        total = sum(dir_size(w) for w in worlds)
        self.count_label.configure(text=f"Миры: {len(worlds)} · {human_size(total)}")
        if not worlds:
            ctk.CTkLabel(
                self.list_frame,
                text="Миров пока нет.\nЗагрузите ZIP с картой — она появится в списке миров Minecraft.",
                font=ctk.CTkFont(size=12),
                text_color=("#8A7868", "#A8937F"),
                justify="center",
            ).pack(pady=40)
            restore_scroll()
            return
        for world in worlds:
            self._make_row(world)
        restore_scroll()

    def _make_row(self, world: Path) -> None:
        frame = ctk.CTkFrame(self.list_frame)
        frame.pack(fill="x", pady=3, padx=2)
        frame.grid_columnconfigure(0, weight=1)
        try:
            modified = time.strftime("%d.%m.%Y %H:%M", time.localtime(world.stat().st_mtime))
        except OSError:
            modified = "?"
        ctk.CTkLabel(frame, text=world.name, font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=12, pady=(8, 0)
        )
        ctk.CTkLabel(
            frame,
            text=f"{human_size(dir_size(world))} · изменён {modified}",
            font=ctk.CTkFont(size=11),
            text_color=("#8A7868", "#A8937F"),
        ).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))
        ctk.CTkButton(
            frame, text="Открыть", width=90, fg_color="transparent", border_width=1,
            command=lambda w=world: self._open_path(w),
        ).grid(row=0, column=1, rowspan=2, padx=(8, 4), pady=8)
        ctk.CTkButton(
            frame, text="Удалить", width=90, fg_color="#B23B3B", hover_color="#8E2E2E",
            command=lambda w=world: self._delete(w),
        ).grid(row=0, column=2, rowspan=2, padx=(4, 12), pady=8)

    def _open_path(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось открыть папку:\n{exc}")

    def _delete(self, world: Path) -> None:
        if not messagebox.askyesno("Удаление мира", f"Удалить мир «{world.name}» без возможности восстановления?"):
            return
        try:
            shutil.rmtree(world)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось удалить мир:\n{exc}")
            return
        self.app.set_status(f"Мир удалён: {world.name}", 0)
        self.refresh()

    # ------------------------------------------------------------------ import
    def _upload(self) -> None:
        source = filedialog.askopenfilename(
            title="Выберите ZIP с картой",
            filetypes=[("ZIP архивы", "*.zip"), ("Все файлы", "*.*")],
        )
        if source:
            self._import_zip(Path(source))

    def _import_zip(self, source: Path) -> None:
        try:
            with zipfile.ZipFile(source) as archive:
                with tempfile.TemporaryDirectory(prefix="mcl-map-") as tmp:
                    self._safe_extract(archive, Path(tmp))
                    worlds = self._detect_worlds(Path(tmp), source.name)
                    if not worlds:
                        messagebox.showerror(
                            "Ошибка",
                            "В архиве не найдено ни одного мира (нет файла level.dat).",
                        )
                        return
                    self.saves_dir.mkdir(parents=True, exist_ok=True)
                    imported = 0
                    for name, world in worlds:
                        target = self.saves_dir / name
                        if target.exists():
                            if not messagebox.askyesno(
                                "Замена мира", f"Мир «{name}» уже есть. Заменить его?"
                            ):
                                continue
                            shutil.rmtree(target)
                        shutil.copytree(world, target)
                        imported += 1
        except (OSError, zipfile.BadZipFile) as exc:
            messagebox.showerror("Ошибка", f"Не удалось импортировать карту:\n{exc}")
            return
        self.refresh()
        if imported:
            self.app.set_status(f"Импортировано миров: {imported}", 1)

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(self.saves_dir), title="Папка миров (saves)")
        if not chosen:
            return
        self.app.settings["saves_dir"] = chosen
        save_settings(self.app.settings)
        self.refresh()

    def _open_dir(self) -> None:
        try:
            self.saves_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось создать папку миров:\n{exc}")
            return
        self._open_path(self.saves_dir)
