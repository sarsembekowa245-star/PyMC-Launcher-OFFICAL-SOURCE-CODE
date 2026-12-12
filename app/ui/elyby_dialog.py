"""Ely.by sign-in dialog (email + password, optional 2FA code)."""
from __future__ import annotations

import threading
from typing import Callable

import customtkinter as ctk

from ..auth import AuthError, elyby_login


class ElyByDialog(ctk.CTkToplevel):
    def __init__(self, app: ctk.CTk, on_success: Callable):
        super().__init__(app)
        self.app = app
        self.on_success = on_success
        self.title("Вход через Ely.by")
        self.geometry("480x420")
        self.resizable(False, False)
        self.transient(app)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        ctk.CTkLabel(
            self, text="Аккаунт Ely.by", font=ctk.CTkFont(size=20, weight="bold")
        ).pack(anchor="w", padx=24, pady=(22, 4))
        ctk.CTkLabel(
            self,
            text="Введите почту и пароль от аккаунта на ely.by.\n"
                 "Пароль не сохраняется — только токен сессии.",
            font=ctk.CTkFont(size=12),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 14))

        ctk.CTkLabel(self, text="Почта или ник:", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=24)
        self.email_var = ctk.StringVar()
        ctk.CTkEntry(self, textvariable=self.email_var, width=360).pack(anchor="w", padx=24, pady=(2, 8))

        ctk.CTkLabel(self, text="Пароль:", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=24)
        self.password_var = ctk.StringVar()
        ctk.CTkEntry(self, textvariable=self.password_var, show="*", width=360).pack(
            anchor="w", padx=24, pady=(2, 8)
        )

        ctk.CTkLabel(
            self, text="Код двухфакторной защиты (если включена):", font=ctk.CTkFont(size=12)
        ).pack(anchor="w", padx=24)
        self.totp_var = ctk.StringVar()
        ctk.CTkEntry(self, textvariable=self.totp_var, width=180).pack(anchor="w", padx=24, pady=(2, 10))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(6, 0))
        self.login_button = ctk.CTkButton(
            buttons, text="Войти", width=120, fg_color="#F08A24", hover_color="#B85A0C", command=self._submit
        )
        self.login_button.pack(side="left")
        ctk.CTkButton(
            buttons, text="Отмена", width=90, fg_color="transparent", border_width=1, command=self.destroy
        ).pack(side="right")

        self.status = ctk.CTkLabel(self, text="", font=ctk.CTkFont(size=11), anchor="w")
        self.status.pack(fill="x", padx=24, pady=(12, 0))

    def _submit(self) -> None:
        email = self.email_var.get()
        password = self.password_var.get()
        totp = self.totp_var.get()
        self.login_button.configure(state="disabled", text="Вход...")
        self.status.configure(text="Соединяемся с Ely.by...")

        def worker() -> None:
            try:
                account = elyby_login(email, password, totp)
                self.after(0, lambda: self._finish(account))
            except AuthError as exc:
                self.after(0, lambda e=exc: self._fail(str(e)))
            except Exception as exc:
                self.after(0, lambda e=exc: self._fail(str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _finish(self, account) -> None:
        self.destroy()
        self.on_success(account)

    def _fail(self, message: str) -> None:
        self.login_button.configure(state="normal", text="Войти")
        self.status.configure(text=message)
