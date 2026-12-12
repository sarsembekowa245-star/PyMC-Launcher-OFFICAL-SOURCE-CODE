"""Dialog for a local (offline) account without Microsoft sign-in."""
from __future__ import annotations

from typing import Callable

import customtkinter as ctk
from tkinter import messagebox

from ..auth import AuthError, offline_account


class OfflineLoginDialog(ctk.CTkToplevel):
    def __init__(self, app: ctk.CTk, on_success: Callable):
        super().__init__(app)
        self.app = app
        self.on_success = on_success
        self.title("Офлайн-аккаунт")
        self.geometry("460x270")
        self.resizable(False, False)
        self.transient(app)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        ctk.CTkLabel(
            self, text="Игра без Microsoft", font=ctk.CTkFont(size=20, weight="bold")
        ).pack(anchor="w", padx=24, pady=(22, 6))
        ctk.CTkLabel(
            self,
            text="Введите любой ник — аккаунт создаётся локально.\n"
                 "Одиночная игра работает, но серверы с проверкой лицензии\n"
                 "и сервисы Microsoft будут недоступны.",
            font=ctk.CTkFont(size=12),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 16))

        self.name_var = ctk.StringVar()
        entry = ctk.CTkEntry(
            self, textvariable=self.name_var, placeholder_text="Ник игрока (до 16 символов)", width=300
        )
        entry.pack(padx=24, anchor="w")
        entry.bind("<Return>", lambda _: self._submit())
        entry.focus_set()

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=20)
        ctk.CTkButton(buttons, text="Войти офлайн", command=self._submit, width=140).pack(side="left")
        ctk.CTkButton(
            buttons, text="Отмена", command=self.destroy, width=90, fg_color="transparent", border_width=1
        ).pack(side="right")

    def _submit(self) -> None:
        try:
            account = offline_account(self.name_var.get())
        except AuthError as exc:
            messagebox.showerror("Ошибка", str(exc), parent=self)
            return
        self.destroy()
        self.on_success(account)
