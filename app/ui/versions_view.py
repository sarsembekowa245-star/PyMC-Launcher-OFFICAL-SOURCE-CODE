"""The 'Versions' tab: browse all Mojang versions and install them."""
from __future__ import annotations

import threading
import time
from typing import Any

import customtkinter as ctk
from tkinter import messagebox

from ..config import CLIENT_ID_DEFAULT
from ..installer import DownloadCancelled, install_version, is_installed
from ..mc_api import custom_version_entries, filter_versions, get_manifest, get_version_info
from ..utils import human_size

_TYPE_LABELS = {
    "release": ("Release", "#F08A24"),
    "snapshot": ("Snapshot", "#D9A441"),
    "old_beta": ("Beta", "#B884D9"),
    "old_alpha": ("Alpha", "#9A8878"),
}

# Combobox label -> manifest type value.
_KIND_TYPES = {
    "Release": "release",
    "Snapshot": "snapshot",
    "Beta": "old_beta",
    "Alpha": "old_alpha",
}


class VersionsView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.manifest: dict | None = None
        self.limit = 60
        self.rows: dict[str, dict] = {}
        self.events: dict[str, threading.Event] = {}
        self._last_progress: dict[str, float] = {}

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=6, pady=(6, 8))

        self.search_var = ctk.StringVar()
        search = ctk.CTkEntry(
            toolbar, placeholder_text="Поиск версии (например, 1.21.4)", textvariable=self.search_var, width=280
        )
        search.pack(side="left")
        self.search_var.trace_add("write", lambda *_: self._render())

        self.kind_var = ctk.StringVar(value="Все")
        ctk.CTkComboBox(
            toolbar,
            values=["Все", "Release", "Snapshot", "Beta", "Alpha"],
            variable=self.kind_var,
            command=lambda _: self._render(),
            width=130,
        ).pack(side="left", padx=10)

        ctk.CTkButton(
            toolbar, text="Обновить список", width=120, command=lambda: self.load(force=True)
        ).pack(side="right", padx=(6, 0))
        self.count_label = ctk.CTkLabel(toolbar, text="Загрузка списка версий...", font=ctk.CTkFont(size=12))
        self.count_label.pack(side="right")

        self.list_frame = ctk.CTkScrollableFrame(self, label_text="Все версии Minecraft")
        self.list_frame.pack(fill="both", expand=True, padx=6)

        self.more_button = ctk.CTkButton(
            self, text="Показать ещё", command=self._show_more, fg_color="transparent", border_width=1
        )
        self.more_button.pack(fill="x", padx=6, pady=8)

    # ---------------------------------------------------------------- loading
    def load(self, force: bool = False) -> None:
        self.count_label.configure(text="Загрузка списка версий...")
        self.app.set_status("Загружаем список версий...", "busy")

        def worker() -> None:
            try:
                manifest = get_manifest(force=force)
                self.app.after(0, lambda: self._apply_manifest(manifest))
            except Exception as exc:
                self.app.after(
                    0,
                    lambda e=exc: (
                        self.count_label.configure(text="Список версий недоступен"),
                        self.app.set_status(f"Не удалось загрузить список версий: {e}", 0),
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    def _apply_manifest(self, manifest: dict) -> None:
        """Never leave the list stuck on 'loading' because of a rendering error."""
        try:
            self._set_manifest(manifest)
        except Exception as exc:
            self.count_label.configure(text=f"Ошибка отображения списка: {exc}")
            self.app.set_status(f"Ошибка отображения списка версий: {exc}", 0)

    def _set_manifest(self, manifest: dict) -> None:
        self.manifest = manifest
        self._render()
        self.app.set_status(f"Список версий загружен: {len(manifest.get('versions', []))}", 1)

    def _show_more(self) -> None:
        self.limit += 60
        self._render()

    def _render(self) -> None:
        for widget in self.list_frame.winfo_children():
            widget.destroy()
        self.rows.clear()

        if not self.manifest:
            self.count_label.configure(text="Список версий недоступен")
            return

        entries = filter_versions(self.manifest, self.kind_var.get(), self.search_var.get())
        known = {e["id"] for e in entries}
        wanted = _KIND_TYPES.get(self.kind_var.get())
        query = self.search_var.get().strip().lower()
        custom = []
        for entry in custom_version_entries(self.app.settings["minecraft_dir"]):
            if entry["id"] in known:
                continue
            if wanted and entry.get("type") != wanted:
                continue
            if query and query not in entry["id"].lower():
                continue
            custom.append(entry)
            known.add(entry["id"])
        entries = custom + entries
        shown = entries[: self.limit]
        self.count_label.configure(text=f"Показано {len(shown)} из {len(entries)}")
        self.more_button.configure(state="normal" if len(shown) < len(entries) else "disabled")

        for entry in shown:
            self.rows[entry["id"]] = self._make_row(entry)

    def _make_row(self, entry: dict) -> dict:
        version_id = str(entry["id"])
        installed = is_installed(self.app.settings["minecraft_dir"], version_id)

        frame = ctk.CTkFrame(self.list_frame)
        frame.pack(fill="x", pady=3, padx=2)
        frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            frame, text=version_id, font=ctk.CTkFont(size=14, weight="bold")
        ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))

        status = ctk.CTkLabel(
            frame,
            text="Установлено" if installed else "Не скачано",
            font=ctk.CTkFont(size=11),
            text_color=("#F08A24" if installed else ("#8A7868", "#A8937F")),
        )
        status.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 8))

        type_name, type_color = _TYPE_LABELS.get(str(entry.get("type")), ("Release", "#F08A24"))
        ctk.CTkLabel(frame, text=type_name, font=ctk.CTkFont(size=11), text_color=type_color).grid(
            row=0, column=1, sticky="e", padx=8, pady=(8, 0)
        )
        date = str(entry.get("releaseTime", ""))[:10]
        ctk.CTkLabel(frame, text=date, font=ctk.CTkFont(size=11), text_color=("#8A7868", "#A8937F")).grid(
            row=1, column=1, sticky="e", padx=8, pady=(0, 8)
        )

        button = ctk.CTkButton(frame, text="Играть" if installed else "Скачать", width=110)
        button.grid(row=0, column=2, rowspan=2, padx=12, pady=8)
        button.configure(command=(lambda v=version_id: self.app.play_version(v)) if installed
                         else (lambda e=entry: self._download(e)))
        return {"frame": frame, "status": status, "button": button}

    # -------------------------------------------------------------- installing
    def _download(self, entry: dict) -> None:
        version_id = str(entry["id"])
        row = self.rows.get(version_id)
        if not row:
            return
        event = threading.Event()
        self.events[version_id] = event
        row["button"].configure(
            text="Отмена",
            fg_color="#B23B3B",
            hover_color="#8E2E2E",
            command=lambda v=version_id: self._cancel(v),
        )
        self._set_row_status(version_id, "Подготовка...", ("#8A7868", "#A8937F"))

        def worker() -> None:
            try:
                game_dir = self.app.settings["minecraft_dir"]
                info = get_version_info(game_dir, entry)

                def on_progress(label: str, current: int, total: int) -> None:
                    now = time.monotonic()
                    if now - self._last_progress.get(version_id, 0) < 0.08 and current < total:
                        return
                    self._last_progress[version_id] = now
                    self.app.after(0, lambda: self._progress(version_id, label, current, total))

                install_version(version_id, game_dir, info, progress=on_progress, cancel=event)
                self.app.after(0, lambda: self._install_done(version_id))
            except DownloadCancelled:
                self.app.after(0, lambda: self._install_cancelled(version_id))
            except Exception as exc:
                self.app.after(0, lambda e=exc: self._install_failed(version_id, str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _cancel(self, version_id: str) -> None:
        event = self.events.get(version_id)
        if event:
            event.set()

    def _set_row_status(self, version_id: str, text: str, color: Any) -> None:
        row = self.rows.get(version_id)
        if row:
            row["status"].configure(text=text, text_color=color)

    def _progress(self, version_id: str, label: str, current: int, total: int) -> None:
        self._set_row_status(version_id, label[:70], ("#8A7868", "#A8937F"))
        self.app.set_status(label, current / total if total else None)

    def _set_row_button(self, version_id: str, installed: bool) -> None:
        """Show 'Play' for installed versions and 'Download' for the rest."""
        row = self.rows.get(version_id)
        if not row:
            return
        row["button"].configure(
            text="Играть" if installed else "Скачать",
            fg_color=("#F08A24" if installed else ctk.ThemeManager.theme["CTkButton"]["fg_color"]),
            hover_color=("#B85A0C" if installed else ctk.ThemeManager.theme["CTkButton"]["hover_color"]),
            command=(lambda v=version_id: self.app.play_version(v)) if installed
            else (lambda: self._download(next((e for e in self.manifest["versions"] if e["id"] == version_id), {"id": version_id}))),
        )
        row["status"].configure(
            text="Установлено" if installed else "Не скачано",
            text_color=("#F08A24" if installed else ("#8A7868", "#A8937F")),
        )

    def _restore_button(self, version_id: str) -> None:
        self._set_row_button(
            version_id, is_installed(self.app.settings["minecraft_dir"], version_id)
        )

    def refresh_installed(self) -> None:
        """Re-check installed state (e.g. after a version was deleted in the library)."""
        for version_id in list(self.rows):
            if version_id in self.events:  # do not touch a row that is downloading
                continue
            installed = is_installed(self.app.settings["minecraft_dir"], version_id)
            if self.rows[version_id]["button"].cget("text") != ("Играть" if installed else "Скачать"):
                self._set_row_button(version_id, installed)

    def _install_done(self, version_id: str) -> None:
        self.events.pop(version_id, None)
        self._set_row_status(version_id, "Установлено", "#F08A24")
        self._restore_button(version_id)
        self.app.set_status(f"Версия {version_id} установлена", 1)
        self.app.refresh_library()

    def _install_cancelled(self, version_id: str) -> None:
        self.events.pop(version_id, None)
        self._set_row_status(version_id, "Загрузка отменена", ("#8A7868", "#A8937F"))
        self._restore_button(version_id)
        self.app.set_status("Загрузка отменена", 0)

    def _install_failed(self, version_id: str, error: str) -> None:
        self.events.pop(version_id, None)
        self._set_row_status(version_id, "Ошибка загрузки", "#E05252")
        self._restore_button(version_id)
        self.app.set_status(f"Ошибка: {error}", 0)
        messagebox.showerror("Ошибка установки", f"Не удалось установить {version_id}:\n{error}")
