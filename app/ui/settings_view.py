"""The 'Settings' tab."""
from __future__ import annotations

import os
import subprocess
import sys
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from ..config import CLIENT_ID_DEFAULT, launcher_dir, save_settings


class SettingsView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app

        scroll = ctk.CTkScrollableFrame(self, label_text="Настройки лаунчера")
        scroll.pack(fill="both", expand=True, padx=6, pady=6)
        scroll.grid_columnconfigure(1, weight=1)

        self.dir_var = ctk.StringVar(value=str(app.settings.get("minecraft_dir", "")))
        self.java_var = ctk.StringVar(value=str(app.settings.get("java_path", "")))
        self.client_var = ctk.StringVar(value=str(app.settings.get("client_id", CLIENT_ID_DEFAULT)))
        self.memory_mb = int(app.settings.get("memory_mb", 2048) or 2048)

        row = 0
        ctk.CTkLabel(scroll, text="Папка Minecraft:", font=ctk.CTkFont(size=13)).grid(
            row=row, column=0, sticky="w", padx=(10, 8), pady=(12, 4)
        )
        ctk.CTkEntry(scroll, textvariable=self.dir_var).grid(row=row, column=1, sticky="ew", pady=(12, 4))
        ctk.CTkButton(scroll, text="Выбрать...", width=100, command=self._pick_dir).grid(
            row=row, column=2, padx=(8, 10), pady=(12, 4)
        )

        row += 1
        ctk.CTkLabel(scroll, text="Путь к java.exe:", font=ctk.CTkFont(size=13)).grid(
            row=row, column=0, sticky="w", padx=(10, 8), pady=4
        )
        ctk.CTkEntry(scroll, textvariable=self.java_var, placeholder_text="Автоопределение").grid(
            row=row, column=1, sticky="ew", pady=4
        )
        ctk.CTkButton(scroll, text="Выбрать...", width=100, command=self._pick_java).grid(
            row=row, column=2, padx=(8, 10), pady=4
        )

        row += 1
        ctk.CTkLabel(scroll, text="Память для игры:", font=ctk.CTkFont(size=13)).grid(
            row=row, column=0, sticky="w", padx=(10, 8), pady=(14, 4)
        )
        self.memory_label = ctk.CTkLabel(scroll, text=self._memory_text(), font=ctk.CTkFont(size=13))
        self.memory_label.grid(row=row, column=1, sticky="w", pady=(14, 4))
        row += 1
        ctk.CTkSlider(
            scroll, from_=512, to=8192, number_of_steps=15, command=self._on_memory, width=300
        ).grid(row=row, column=1, sticky="w", pady=4)

        row += 1
        ctk.CTkLabel(scroll, text="Client ID Microsoft:", font=ctk.CTkFont(size=13)).grid(
            row=row, column=0, sticky="w", padx=(10, 8), pady=(16, 4)
        )
        ctk.CTkEntry(scroll, textvariable=self.client_var).grid(row=row, column=1, sticky="ew", pady=(16, 4))
        ctk.CTkLabel(
            scroll,
            text="По умолчанию используется публичный Client ID официального лаунчера.\n"
                 "Если у вас есть своё приложение Azure, укажите его ID здесь.\n"
                 "Приложение должно быть для личных аккаунтов Microsoft и разрешать\n"
                 "публичные клиентские потоки (device code).",
            font=ctk.CTkFont(size=11),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).grid(row=row + 1, column=1, columnspan=2, sticky="w", pady=(2, 10))

        row += 2
        ctk.CTkButton(scroll, text="Сохранить настройки", command=self._save, width=190).grid(
            row=row, column=1, sticky="w", pady=(10, 6)
        )
        ctk.CTkButton(
            scroll,
            text="Открыть папку лаунчера",
            command=self._open_launcher_dir,
            width=190,
            fg_color="transparent",
            border_width=1,
        ).grid(row=row, column=2, sticky="w", padx=(8, 10), pady=(10, 6))

    def _memory_text(self) -> str:
        return f"{self.memory_mb} МБ ({self.memory_mb / 1024:.1f} ГБ)" if self.memory_mb >= 1024 else f"{self.memory_mb} МБ"

    def _on_memory(self, value: float) -> None:
        self.memory_mb = int(value)
        self.memory_label.configure(text=self._memory_text())

    def _pick_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.dir_var.get() or None, title="Папка Minecraft")
        if chosen:
            self.dir_var.set(chosen)

    def _pick_java(self) -> None:
        chosen = filedialog.askopenfilename(
            initialdir=os.path.dirname(self.java_var.get()) or None,
            title="Выберите java.exe",
            filetypes=[("Java", "java.exe"), ("Все файлы", "*.*")],
        )
        if chosen:
            self.java_var.set(chosen)

    def _save(self) -> None:
        directory = self.dir_var.get().strip()
        if not directory:
            messagebox.showerror("Ошибка", "Укажите папку Minecraft")
            return
        client_id = self.client_var.get().strip() or CLIENT_ID_DEFAULT
        self.app.settings.update({
            "minecraft_dir": directory,
            "java_path": self.java_var.get().strip(),
            "client_id": client_id,
            "memory_mb": self.memory_mb,
        })
        save_settings(self.app.settings)
        self.app.set_status("Настройки сохранены", 1)
        self.app.refresh_library()

    def _open_launcher_dir(self) -> None:
        path = launcher_dir()
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror("Ошибка", f"Не удалось открыть папку:\n{exc}")
