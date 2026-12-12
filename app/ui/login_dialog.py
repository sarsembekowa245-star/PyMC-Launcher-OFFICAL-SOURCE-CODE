"""Microsoft device-code sign-in dialog."""
from __future__ import annotations

import threading
import webbrowser
from typing import Callable

import customtkinter as ctk

from ..auth import AuthCancelled, AuthError, build_account, poll_device_code, request_device_code
from ..config import CLIENT_ID_DEFAULT
from .offline_dialog import OfflineLoginDialog


class LoginDialog(ctk.CTkToplevel):
    def __init__(self, app: ctk.CTk, on_success: Callable):
        super().__init__(app)
        self.app = app
        self.on_success = on_success
        self.title("Вход в Microsoft")
        self.geometry("600x420")
        self.resizable(False, False)
        self.transient(app)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.cancel_event = threading.Event()

        self._build()
        self.after(150, self._start)

    def _build(self) -> None:
        ctk.CTkLabel(
            self,
            text="Вход через Microsoft",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).pack(anchor="w", padx=24, pady=(22, 6))

        ctk.CTkLabel(
            self,
            text="Откройте страницу входа, введите код и подтвердите вход.\n"
                 "Microsoft может отправить код подтверждения на вашу почту Outlook.",
            font=ctk.CTkFont(size=13),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 18))

        code_box = ctk.CTkFrame(self)
        code_box.pack(fill="x", padx=24)
        ctk.CTkLabel(code_box, text="Ваш код:", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=16, pady=(12, 0))
        self.code_label = ctk.CTkLabel(
            code_box,
            text="Запрашиваем код...",
            font=ctk.CTkFont(size=30, weight="bold"),
        )
        self.code_label.pack(anchor="w", padx=16, pady=(4, 14))

        button_row = ctk.CTkFrame(self, fg_color="transparent")
        button_row.pack(fill="x", padx=24, pady=16)
        self.browser_button = ctk.CTkButton(
            button_row, text="Открыть браузер", command=self._open_browser, state="disabled", width=140
        )
        self.browser_button.pack(side="left", padx=(0, 10))
        self.copy_button = ctk.CTkButton(
            button_row, text="Скопировать код", command=self._copy_code, state="disabled", width=130
        )
        self.copy_button.pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            button_row,
            text="Играть офлайн",
            command=self._open_offline,
            width=120,
            fg_color="#F08A24",
            hover_color="#B85A0C",
        ).pack(side="left", padx=(0, 10))
        ctk.CTkButton(
            button_row,
            text="Войти через Ely.by",
            command=self._open_elyby,
            width=140,
            fg_color="transparent",
            border_width=1,
        ).pack(side="left")
        self.cancel_button = ctk.CTkButton(
            button_row, text="Отмена", command=self._cancel, fg_color="transparent", border_width=1, width=70
        )
        self.cancel_button.pack(side="right")

        self.status_label = ctk.CTkLabel(self, text="Подключение к Microsoft...", font=ctk.CTkFont(size=12))
        self.status_label.pack(anchor="w", padx=24, pady=(0, 6))
        self.progress = ctk.CTkProgressBar(self, mode="indeterminate")
        self.progress.pack(fill="x", padx=24)
        self.progress.start()

        ctk.CTkLabel(
            self,
            text="По умолчанию используется публичный Client ID официального лаунчера.\n"
                 "Свой Client ID можно указать во вкладке «Настройки».",
            font=ctk.CTkFont(size=10),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=24, pady=(14, 0))

    def _safe_after(self, callback, *args) -> None:
        """Schedule UI work only while the dialog still exists."""
        try:
            if self.winfo_exists():
                self.after(0, lambda: callback(*args))
        except Exception:
            pass

    def _start(self) -> None:
        def worker() -> None:
            try:
                client_id = str(self.app.settings.get("client_id") or CLIENT_ID_DEFAULT).strip()
                language = str(self.app.settings.get("language") or "ru-RU").strip()
                info = request_device_code(client_id, language)
                self._safe_after(self._show_code, info)
                tokens = poll_device_code(
                    info,
                    client_id,
                    self.cancel_event,
                    status_cb=lambda text: self._safe_after(
                        lambda t: self.status_label.configure(text=t), text
                    ),
                )
                if self.cancel_event.is_set():
                    return
                account = build_account(tokens, client_id)
                self._safe_after(self._finish, account)
            except AuthCancelled as exc:
                self._safe_after(self._fail, str(exc) or "Вход отменён")
            except Exception as exc:
                self._safe_after(self._fail, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _open_offline(self) -> None:
        self.cancel_event.set()
        self.destroy()
        OfflineLoginDialog(self.app, self.on_success)

    def _open_elyby(self) -> None:
        self.cancel_event.set()
        self.destroy()
        from .elyby_dialog import ElyByDialog

        ElyByDialog(self.app, self.on_success)

    def _show_code(self, info: dict) -> None:
        self.info = info
        self.code_label.configure(text=info.get("user_code", "—"))
        self.browser_button.configure(state="normal")
        self.copy_button.configure(state="normal")
        self.status_label.configure(text="Ожидаем подтверждения в браузере...")
        webbrowser.open(info.get("verification_uri") or "https://microsoft.com/devicelogin")

    def _open_browser(self) -> None:
        if getattr(self, "info", None):
            webbrowser.open(self.info.get("verification_uri") or "https://microsoft.com/devicelogin")

    def _copy_code(self) -> None:
        if getattr(self, "info", None):
            self.clipboard_clear()
            self.clipboard_append(str(self.info.get("user_code", "")))
            self.status_label.configure(text="Код скопирован")

    def _finish(self, account) -> None:
        self.progress.stop()
        self.destroy()
        self.on_success(account)

    def _fail(self, text: str) -> None:
        self.progress.stop()
        self.code_label.configure(text="Ошибка", text_color=("#E05252", "#FF6B6B"))
        self.status_label.configure(text=text)
        self.browser_button.configure(state="disabled")
        self.copy_button.configure(state="disabled")
        self.cancel_button.configure(text="Закрыть")

    def _cancel(self) -> None:
        self.cancel_event.set()
        self.progress.stop()
        self.destroy()
