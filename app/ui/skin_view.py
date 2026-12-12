"""The 'Skin' tab: download, preview and install a player skin texture."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from tkinter import PhotoImage, filedialog, messagebox
from urllib.parse import urlparse

import customtkinter as ctk
import requests

from ..auth import elyby_skin
from ..config import launcher_dir
from ..skinpack import build_skin_pack, disable_skin_pack, enable_skin_pack, remove_skin_pack

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class SkinView(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self._photo: PhotoImage | None = None
        self._current: Path | None = None

        left = ctk.CTkFrame(self, width=230)
        left.pack(side="left", fill="y", padx=6, pady=6)
        left.pack_propagate(False)
        ctk.CTkLabel(left, text="Предпросмотр", font=ctk.CTkFont(size=13, weight="bold")).pack(pady=(12, 8))
        self.preview = ctk.CTkLabel(left, text="Нет скина", font=ctk.CTkFont(size=11))
        self.preview.pack(expand=True)
        ctk.CTkButton(left, text="Обновить", width=110, command=self.refresh).pack(pady=(0, 14))

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=6, pady=6)

        ctk.CTkLabel(right, text="Ссылка на текстуру PNG:", font=ctk.CTkFont(size=12)).pack(anchor="w")
        url_row = ctk.CTkFrame(right, fg_color="transparent")
        url_row.pack(fill="x", pady=(4, 12))
        self.url_var = ctk.StringVar()
        ctk.CTkEntry(url_row, textvariable=self.url_var, placeholder_text="https://example.com/skin.png").pack(
            side="left", fill="x", expand=True
        )
        ctk.CTkButton(url_row, text="Скачать", width=100, command=self._download).pack(side="left", padx=(8, 0))

        buttons = ctk.CTkFrame(right, fg_color="transparent")
        buttons.pack(fill="x")
        ctk.CTkButton(buttons, text="Загрузить PNG", width=130, command=self._pick).pack(side="left")
        ctk.CTkButton(buttons, text="Установить скин", width=140, fg_color="#F08A24", hover_color="#B85A0C", command=self._apply).pack(side="left", padx=8)
        ctk.CTkButton(
            buttons, text="Убрать", width=90, fg_color="#B23B3B", hover_color="#8E2E2E", command=self._remove
        ).pack(side="left")

        ely_row = ctk.CTkFrame(right, fg_color="transparent")
        ely_row.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(ely_row, text="Ely.by:", font=ctk.CTkFont(size=12)).pack(side="left")
        ctk.CTkButton(
            ely_row, text="Загрузить скин с Ely.by", width=180, command=self._fetch_elyby
        ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(
            ely_row,
            text="Открыть ely.by",
            width=120,
            fg_color="transparent",
            border_width=1,
            command=lambda: webbrowser.open("https://ely.by/skins"),
        ).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(
            right,
            text="При установке лаунчер создаёт набор ресурсов PyMC_Skin и включает его\n"
                 "в options.txt (если игра закрыта) — скин виден на любой версии без Mojang.\n"
                 "Заменяются стандартные текстуры игрока, поэтому другие игроки со\n"
                 "стандартным скином тоже будут выглядеть так же. Скин из аккаунта\n"
                 "Microsoft, если он задан, имеет приоритет на серверах.",
            font=ctk.CTkFont(size=11),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", pady=(16, 6))

        self.status_label = ctk.CTkLabel(right, text="", font=ctk.CTkFont(size=11), anchor="w")
        self.status_label.pack(fill="x")

        self.refresh()

    @property
    def skins_dir(self) -> Path:
        path = launcher_dir() / "skins"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _targets(self) -> list[Path]:
        account = self.app.account
        if not account:
            return []
        folder = Path(self.app.settings["minecraft_dir"]) / "skins"
        return [folder / f"{account.uuid}.png", folder / f"{account.username}.png"]

    @staticmethod
    def _is_png(path: Path) -> bool:
        try:
            return path.open("rb").read(8) == _PNG_MAGIC
        except OSError:
            return False

    def _display(self, path: Path | None) -> None:
        if not path or not path.exists():
            self._photo = None
            self.preview.configure(image=None, text="Нет скина")
            return
        try:
            image = PhotoImage(file=str(path))
            width, height = image.width(), image.height()
            if width < 128 or height < 128:
                factor = max(1, 128 // max(width, height))
                image = image.zoom(factor)
            self._photo = image
            self.preview.configure(image=image, text="")
        except Exception as exc:
            self._photo = None
            self.preview.configure(image=None, text=f"Не удалось открыть: {exc}")

    def refresh(self) -> None:
        found: Path | None = None
        for target in self._targets():
            if target.exists() and self._is_png(target):
                found = target
                break
        if found is None:
            candidates = sorted(self.skins_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
            found = candidates[0] if candidates and self._is_png(candidates[0]) else None
        self._current = found
        self._display(found)
        if found:
            self.status_label.configure(text=f"Текущая текстура: {found.name}")
        else:
            self.status_label.configure(text="Скин не загружен")

    def _save_texture(self, data: bytes, name: str) -> Path | None:
        if not data.startswith(_PNG_MAGIC):
            messagebox.showerror("Ошибка", "Это не PNG-текстура")
            return None
        name = re.sub(r"[^A-Za-z0-9_.\-]", "_", name) or "skin.png"
        if not name.lower().endswith(".png"):
            name += ".png"
        path = self.skins_dir / name
        try:
            path.write_bytes(data)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось сохранить скин:\n{exc}")
            return None
        self._current = path
        self._display(path)
        self.status_label.configure(text=f"Загружено: {path.name} — нажмите «Установить скин»")
        return path

    def _download(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showerror("Ошибка", "Введите ссылку на PNG-текстуру")
            return
        try:
            response = requests.get(url, timeout=30)
            response.raise_for_status()
        except Exception as exc:
            messagebox.showerror("Ошибка", f"Не удалось скачать текстуру:\n{exc}")
            return
        name = Path(urlparse(url).path).name or "skin.png"
        self._save_texture(response.content, name)

    def _write_csl_local(self, data: bytes) -> None:
        """Put the texture where CustomSkinLoader looks for local skins."""
        account = self.app.account
        if not account:
            return
        folder = (
            Path(self.app.settings["minecraft_dir"])
            / "CustomSkinLoader" / "LocalSkin" / "skins"
        )
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{account.username}.png").write_bytes(data)
        except OSError:
            pass

    def _fetch_elyby(self) -> None:
        account = self.app.account
        if not account:
            messagebox.showerror("Ошибка", "Сначала войдите в аккаунт (Ely.by или офлайн)")
            return
        data = elyby_skin(account.username)
        if not data:
            messagebox.showinfo(
                "Ely.by",
                f"Для ника {account.username} на Ely.by нет скина.\n"
                "Задайте его на ely.by/skins под своим аккаунтом.",
            )
            return
        self._save_texture(data, f"elyby-{account.username}.png")
        self._write_csl_local(data)
        self.status_label.configure(
            text="Скин с Ely.by загружен и сохранён для CustomSkinLoader. "
                 "С установленным модом его увидят и другие игроки с Ely.by."
        )

    def _pick(self) -> None:
        source = filedialog.askopenfilename(
            title="Выберите PNG-текстуру скина", filetypes=[("PNG изображения", "*.png"), ("Все файлы", "*.*")]
        )
        if not source:
            return
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось прочитать файл:\n{exc}")
            return
        self._save_texture(data, Path(source).name)

    def _apply(self) -> None:
        if not self.app.account:
            messagebox.showerror("Ошибка", "Сначала войдите в аккаунт (можно офлайн)")
            return
        if not self._current or not self._current.exists():
            messagebox.showerror("Ошибка", "Сначала загрузите PNG-текстуру")
            return
        targets = self._targets()
        try:
            folder = targets[0].parent
            folder.mkdir(parents=True, exist_ok=True)
            for target in targets:
                shutil.copy2(self._current, target)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось установить скин:\n{exc}")
            return

        try:
            self._write_csl_local(self._current.read_bytes())
        except OSError:
            pass

        # Resource pack makes the skin visible on any version without Mojang.
        game_dir = Path(self.app.settings["minecraft_dir"])
        try:
            build_skin_pack(self._current, game_dir)
            enabled = enable_skin_pack(game_dir)
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось создать набор ресурсов:\n{exc}")
            return

        hint = (
            "набор ресурсов включён"
            if enabled
            else "включите «PyMC Launcher: мой скин» в Настройках → Наборы ресурсов"
        )
        self.app.set_status(f"Скин установлен для {self.app.account.username} · {hint}", 1)
        self.status_label.configure(text=f"Скин установлен: {targets[0].name} · {hint}")

    def _remove(self) -> None:
        targets = self._targets()
        if not targets:
            messagebox.showerror("Ошибка", "Сначала войдите в аккаунт")
            return
        for target in targets:
            try:
                target.unlink(missing_ok=True)
            except OSError as exc:
                messagebox.showerror("Ошибка", f"Не удалось удалить скин:\n{exc}")
                return
        game_dir = Path(self.app.settings["minecraft_dir"])
        disable_skin_pack(game_dir)
        remove_skin_pack(game_dir)
        self.app.set_status("Скин удалён", 0)
        self.refresh()
