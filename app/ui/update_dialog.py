"""Dialog shown when a new launcher build is available on GitHub."""
from __future__ import annotations

import webbrowser

import customtkinter as ctk

from ..config import APP_VERSION, RELEASE_URL
from ..updater import UpdateInfo, mark_update_seen


class UpdateDialog(ctk.CTkToplevel):
    def __init__(self, app: ctk.CTk, info: UpdateInfo):
        super().__init__(app)
        self.app = app
        self.info = info
        self.title("Доступна новая версия")
        self.geometry("460x235")
        self.resizable(False, False)
        self.transient(app)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", lambda: self._answer(False))

        ctk.CTkLabel(
            self,
            text="Доступна новая версия. Скачать?",
            font=ctk.CTkFont(size=19, weight="bold"),
        ).pack(anchor="w", padx=24, pady=(24, 8))

        detail = f"Установлена версия: {APP_VERSION}"
        if info.version:
            detail = f"Новая версия: {info.version}\n{detail}"
        ctk.CTkLabel(
            self,
            text=detail,
            font=ctk.CTkFont(size=12),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 22))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=24)
        ctk.CTkButton(
            buttons,
            text="Скачать",
            width=130,
            fg_color="#F08A24",
            hover_color="#B85A0C",
            command=lambda: self._answer(True),
        ).pack(side="left")
        ctk.CTkButton(
            buttons,
            text="Нет",
            width=110,
            fg_color="transparent",
            border_width=1,
            command=lambda: self._answer(False),
        ).pack(side="left", padx=(10, 0))

        try:
            self.grab_set()
        except Exception:
            pass

    def _answer(self, download: bool) -> None:
        mark_update_seen(self.info)
        self.destroy()
        if download:
            webbrowser.open(self.info.url or RELEASE_URL)
