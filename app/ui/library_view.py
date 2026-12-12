"""The 'Library' tab: installed versions and their removal."""
from __future__ import annotations

import threading
from typing import Any

import customtkinter as ctk
from tkinter import messagebox

from ..mc_api import delete_version, installed_versions
from ..utils import human_size

_TYPE_LABELS = {
    "release": ("Release", "#F08A24"),
    "snapshot": ("Snapshot", "#D9A441"),
    "old_beta": ("Beta", "#B884D9"),
    "old_alpha": ("Alpha", "#9A8878"),
}


class LibraryView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=6, pady=(6, 8))
        self.count_label = ctk.CTkLabel(toolbar, text="Установленные версии", font=ctk.CTkFont(size=13, weight="bold"))
        self.count_label.pack(side="left")
        ctk.CTkButton(toolbar, text="Обновить", width=100, command=self.refresh).pack(side="right")

        self.list_frame = ctk.CTkScrollableFrame(self, label_text="Библиотека версий")
        self.list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 8))

    def refresh(self) -> None:
        def worker() -> None:
            try:
                versions = installed_versions(self.app.settings["minecraft_dir"])
                self.app.after(0, lambda: self._render(versions))
            except Exception as exc:
                self.app.after(0, lambda e=exc: self.app.set_status(f"Ошибка чтения библиотеки: {e}"))

        threading.Thread(target=worker, daemon=True).start()

    def _render(self, versions: list[dict]) -> None:
        for widget in self.list_frame.winfo_children():
            widget.destroy()

        total = sum(v["size"] for v in versions)
        self.count_label.configure(text=f"Установлено версий: {len(versions)} · {human_size(total)}")

        if not versions:
            ctk.CTkLabel(
                self.list_frame,
                text="Здесь появятся скачанные версии.\nСкачайте их во вкладке «Версии».",
                font=ctk.CTkFont(size=13),
                text_color=("#8A7868", "#A8937F"),
                justify="center",
            ).pack(pady=40)
            return

        for version in versions:
            self._make_row(version)

    def _make_row(self, version: dict) -> None:
        version_id = version["id"]
        frame = ctk.CTkFrame(self.list_frame)
        frame.pack(fill="x", pady=3, padx=2)
        frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            frame, text=version_id, font=ctk.CTkFont(size=14, weight="bold")
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))

        type_name, type_color = _TYPE_LABELS.get(str(version.get("type")), ("Release", "#F08A24"))
        status_text = f"{type_name} · {human_size(version['size'])}"
        if not version.get("jar"):
            status_text += " · нет JAR-файла"
        status = ctk.CTkLabel(frame, text=status_text, font=ctk.CTkFont(size=11), text_color=type_color)
        status.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))

        play_button = ctk.CTkButton(
            frame,
            text="Играть",
            width=100,
            fg_color="#F08A24",
            hover_color="#B85A0C",
            command=lambda v=version_id: self.app.play_version(v),
        )
        play_button.grid(row=0, column=1, rowspan=2, padx=(8, 4), pady=8)

        delete_button = ctk.CTkButton(
            frame,
            text="Удалить",
            width=100,
            fg_color="#B23B3B",
            hover_color="#8E2E2E",
            command=lambda v=version_id: self._delete(v),
        )
        delete_button.grid(row=0, column=2, rowspan=2, padx=(4, 12), pady=8)

    def _delete(self, version_id: str) -> None:
        if not messagebox.askyesno(
            "Удаление версии",
            f"Удалить версию {version_id}?\n\n"
            "Папка версии будет удалена. Общие библиотеки и ассеты, "
            "используемые другими версиями, останутся.",
            icon="question",
        ):
            return

        def worker() -> None:
            try:
                freed = delete_version(self.app.settings["minecraft_dir"], version_id)
                self.app.after(
                    0,
                    lambda: self.app.set_status(
                        f"Версия {version_id} удалена · освобождено {human_size(freed)}", 0
                    ),
                )
                self.app.version_removed(version_id)
            except Exception as exc:
                self.app.after(0, lambda e=exc: messagebox.showerror("Ошибка удаления", str(e)))

        threading.Thread(target=worker, daemon=True).start()
