"""Main launcher window with tabs and status bar."""
from __future__ import annotations

import re
import threading
import time
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from ..auth import Account, AuthError, restore_account
from ..config import CLIENT_ID_DEFAULT, clear_account, load_account, save_account
from ..game import launch_game
from ..installer import install_version
from ..loader_api import ensure_authlib_injector, ensure_deobfuscation_data, ensure_skin_mod
from ..mc_api import get_version_info_by_id, installed_versions, resolve_downloads
from ..updater import check_for_update
from .library_view import LibraryView
from .login_dialog import LoginDialog
from .maps_view import MapsView
from .mods_view import ModsView
from .offline_dialog import OfflineLoginDialog
from .servers_view import ServersView
from .settings_view import SettingsView
from .skin_view import SkinView
from .update_dialog import UpdateDialog
from .versions_view import VersionsView


class MainWindow(ctk.CTk):
    def __init__(self, settings: dict[str, Any], saved_account: dict | None = None):
        super().__init__()
        self.settings = settings
        self.account = Account.from_dict(saved_account) if saved_account else None
        self.game_process = None
        self._indeterminate = False
        self._installed_state_snapshot: set[tuple[str, bool]] | None = None
        self._mods_state_snapshot: set[tuple[str, int, int]] | None = None
        self._maps_state_snapshot: set[tuple[str, int, int]] | None = None

        self.title("PyMC Launcher")
        self.geometry("1000x680")
        self.minsize(880, 600)

        header = ctk.CTkFrame(self, height=64, corner_radius=0)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="PyMC Launcher", font=ctk.CTkFont(size=20, weight="bold")).pack(
            side="left", padx=18
        )
        ctk.CTkLabel(
            header,
            text="Minecraft: Java Edition",
            font=ctk.CTkFont(size=12),
            text_color=("#8A7868", "#A8937F"),
        ).pack(side="left", padx=(4, 0))
        self.logout_button = ctk.CTkButton(
            header,
            text="Выйти",
            width=90,
            fg_color="transparent",
            border_width=1,
            command=self.logout,
            state="normal" if self.account else "disabled",
        )
        self.logout_button.pack(side="right", padx=18)
        ctk.CTkButton(
            header,
            text="Играть офлайн",
            width=140,
            fg_color="#F08A24",
            hover_color="#B85A0C",
            command=self.open_offline,
        ).pack(side="right", padx=(0, 8))
        self.account_button = ctk.CTkButton(
            header,
            text=self._account_text(),
            width=220,
            command=self.open_login,
        )
        self.account_button.pack(side="right", padx=(0, 8))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=(10, 6))

        sidebar = ctk.CTkFrame(body, width=215, corner_radius=12)
        sidebar.pack(side="left", fill="y", padx=(0, 12))
        sidebar.pack_propagate(False)
        nav_scroll = ctk.CTkScrollableFrame(sidebar, label_text="Разделы")
        nav_scroll.pack(fill="both", expand=True, padx=8, pady=8)

        content = ctk.CTkFrame(body, fg_color="transparent")
        content.pack(side="left", fill="both", expand=True)

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        for name in ("Версии", "Библиотека", "Серверы", "Карты", "Моды", "Скин", "Настройки"):
            button = ctk.CTkButton(
                nav_scroll,
                text=name,
                height=44,
                anchor="w",
                fg_color="transparent",
                hover_color="#2A211A",
                text_color=("#8A7868", "#F2E6D8"),
                command=lambda n=name: self._show_view(n),
            )
            button.pack(fill="x", pady=2, padx=2)
            self._nav_buttons[name] = button

        self.versions_view = VersionsView(content, self)
        self.library_view = LibraryView(content, self)
        self.servers_view = ServersView(content, self)
        self.maps_view = MapsView(content, self)
        self.mods_view = ModsView(content, self)
        self.skin_view = SkinView(content, self)
        self.settings_view = SettingsView(content, self)
        self._views: dict[str, ctk.CTkFrame] = {
            "Версии": self.versions_view,
            "Библиотека": self.library_view,
            "Серверы": self.servers_view,
            "Карты": self.maps_view,
            "Моды": self.mods_view,
            "Скин": self.skin_view,
            "Настройки": self.settings_view,
        }
        self._current_view = "Версии"
        self._show_view("Версии")

        status_frame = ctk.CTkFrame(self, height=44, corner_radius=0)
        status_frame.pack(fill="x", side="bottom")
        status_frame.pack_propagate(False)
        self.status_label = ctk.CTkLabel(status_frame, text="Готово", anchor="w", font=ctk.CTkFont(size=11))
        self.status_label.pack(side="left", fill="x", expand=True, padx=14)
        self.progress = ctk.CTkProgressBar(status_frame, width=220)
        self.progress.pack(side="right", padx=14)
        self.progress.set(0)

    def _show_view(self, name: str) -> None:
        """Switch the sidebar section shown in the content area."""
        for view_name, view in self._views.items():
            if view_name == name:
                view.pack(fill="both", expand=True)
            else:
                view.pack_forget()
        for button_name, button in self._nav_buttons.items():
            active = button_name == name
            button.configure(
                fg_color="#F08A24" if active else "transparent",
                hover_color="#B85A0C" if active else "#2A211A",
                text_color="#17120E" if active else ("#8A7868", "#F2E6D8"),
            )
        self._current_view = name

    # ------------------------------------------------------------------ status
    def set_status(self, text: str, value: float | str | None = None) -> None:
        def apply() -> None:
            self.status_label.configure(text=str(text))
            if value == "busy":
                if not self._indeterminate:
                    self.progress.configure(mode="indeterminate")
                    self.progress.start()
                    self._indeterminate = True
                return
            if self._indeterminate:
                self.progress.stop()
                self.progress.configure(mode="determinate")
                self._indeterminate = False
            self.progress.set(0 if value is None else max(0.0, min(1.0, float(value))))

        self.after(0, apply)

    # ----------------------------------------------------------------- account
    def _account_text(self) -> str:
        if not self.account:
            return "Войти в аккаунт"
        kind = getattr(self.account, "kind", "microsoft")
        if kind == "offline":
            return f"Офлайн: {self.account.username}"
        if kind == "elyby":
            return f"Ely.by: {self.account.username}"
        return f"Аккаунт: {self.account.username}"

    def _set_account(self, account: Account | None, save: bool = False) -> None:
        self.account = account
        if save and account:
            save_account(account.to_dict())
        self.account_button.configure(text=self._account_text())
        self.logout_button.configure(state="normal" if account else "disabled")

    def open_login(self) -> None:
        LoginDialog(self, on_success=self._login_success)

    def open_offline(self) -> None:
        OfflineLoginDialog(self, on_success=self._login_success)

    def _login_success(self, account: Account) -> None:
        self._set_account(account, save=True)
        suffix = " (офлайн)" if getattr(account, "kind", "microsoft") == "offline" else ""
        self.set_status(f"Вы вошли как {account.username}{suffix}", 1)

    def logout(self) -> None:
        if not messagebox.askyesno("Выход", "Выйти из аккаунта Microsoft на этом устройстве?"):
            return
        clear_account()
        self._set_account(None)
        self.set_status("Вы вышли из аккаунта", 0)

    def start(self) -> None:
        self.versions_view.load()
        self.library_view.refresh()
        self._restore_account()
        self._installed_state_snapshot = self._installed_state()
        self._mods_state_snapshot = self._mods_disk_state()
        self._maps_state_snapshot = self._maps_disk_state()
        self.after(2500, self._watch_installed)
        threading.Thread(target=self._auto_install_skin_mod, daemon=True).start()
        threading.Thread(target=self._check_for_updates, daemon=True).start()

    def _check_for_updates(self) -> None:
        """Silently check the GitHub release and prompt only for a new build."""
        time.sleep(1.5)
        try:
            info = check_for_update()
        except Exception:
            return
        if info:
            try:
                self.after(0, lambda: self._show_update(info))
            except Exception:
                pass

    def _show_update(self, info) -> None:
        try:
            UpdateDialog(self, info)
        except Exception:
            pass

    def _auto_install_skin_mod(self) -> None:
        """Every launcher install gets CustomSkinLoader for Ely.by skins."""
        try:
            ensure_skin_mod(self.mods_view.mods_dir)
        except Exception:
            pass  # the Mods tab shows the error row with a restore button
        try:
            self.after(0, self.mods_view.refresh)
        except Exception:
            pass

    def _installed_state(self) -> set[tuple[str, bool]]:
        """Installed version ids together with the presence of their JAR file."""
        try:
            return {
                (v["id"], bool(v["jar"]))
                for v in installed_versions(self.settings["minecraft_dir"])
            }
        except Exception:
            return set()

    def _mods_disk_state(self) -> set[tuple[str, int, int]]:
        """Snapshot of files in the mods folder: (name, size, modification time)."""
        try:
            result: set[tuple[str, int, int]] = set()
            for path in self.mods_view.mods_dir.iterdir():
                if not path.is_file():
                    continue
                try:
                    stat = path.stat()
                except OSError:
                    continue
                result.add((path.name, stat.st_size, stat.st_mtime_ns))
            return result
        except Exception:
            return set()

    def _maps_disk_state(self) -> set[tuple[str, int, int]]:
        """Snapshot of worlds in the saves folder: (name, level.dat time, folder time)."""
        try:
            result: set[tuple[str, int, int]] = set()
            for world in self.maps_view._worlds():
                try:
                    level_stat = (world / "level.dat").stat()
                    world_stat = world.stat()
                except OSError:
                    continue
                result.add((world.name, level_stat.st_mtime_ns, world_stat.st_mtime_ns))
            return result
        except Exception:
            return set()

    def _watch_installed(self) -> None:
        """Notice versions, mods and maps changed directly on disk (e.g. in Explorer)."""
        try:
            current = self._installed_state()
            previous = self._installed_state_snapshot
            self.versions_view.refresh_installed()
            if previous is not None and current != previous:
                self.library_view.refresh()
            self._installed_state_snapshot = current

            mods_current = self._mods_disk_state()
            if self._mods_state_snapshot is not None and mods_current != self._mods_state_snapshot:
                self.mods_view.refresh()
            self._mods_state_snapshot = mods_current

            maps_current = self._maps_disk_state()
            if self._maps_state_snapshot is not None and maps_current != self._maps_state_snapshot:
                self.maps_view.refresh()
            self._maps_state_snapshot = maps_current
        except Exception:
            pass
        self.after(2500, self._watch_installed)

    def _restore_account(self) -> None:
        saved = load_account()
        if not saved:
            self.set_status("Войдите в аккаунт Microsoft, чтобы играть")
            return
        self.set_status("Проверяем сохранённый вход...", "busy")
        client_id = str(self.settings.get("client_id") or CLIENT_ID_DEFAULT)

        def worker() -> None:
            try:
                account = restore_account(saved, client_id)
                self.after(0, lambda: self._set_account(account, save=True))
                suffix = " (офлайн)" if getattr(account, "kind", "microsoft") == "offline" else ""
                self.after(0, lambda: self.set_status(f"Вы вошли как {account.username}{suffix}", 1))
            except Exception as exc:
                self.after(0, lambda e=exc: self.set_status(f"Не удалось восстановить вход: {e}", 0))

        threading.Thread(target=worker, daemon=True).start()

    # -------------------------------------------------------------------- game
    def refresh_library(self) -> None:
        self.library_view.refresh()
        self.versions_view.refresh_installed()
        self._installed_state_snapshot = self._installed_state()

    def version_removed(self, version_id: str) -> None:
        """Called after deletion so the version row becomes downloadable again."""
        self.versions_view.refresh_installed()
        self.library_view.refresh()
        self._installed_state_snapshot = self._installed_state()

    def play_server(self, address: str) -> None:
        versions = installed_versions(self.settings["minecraft_dir"])
        if not versions:
            messagebox.showerror("Ошибка", "Сначала установите хотя бы одну версию Minecraft")
            return
        self.play_version(versions[0]["id"], server=address)

    @staticmethod
    def _profile_loader_game(version_id: str) -> tuple[str, str] | None:
        """Loader kind and Minecraft version encoded in a profile id, if any."""
        text = str(version_id)
        low = text.lower()
        match = re.search(r"\d+\.\d+(?:\.\d+)?", text)
        game = match.group(0) if match else ""
        if low.startswith("fabric-loader-"):
            return ("Fabric", text.rsplit("-", 1)[-1] if "-" in text else game)
        if "neoforge" in low:
            return ("NeoForge", game)
        if "forge" in low:
            return ("Forge", game)
        return None

    def play_version(self, version_id: str, server: str | None = None) -> None:
        if not self.account:
            if messagebox.askyesno(
                "Нужен аккаунт",
                "Для запуска игры войдите через Microsoft или играйте офлайн.\nОткрыть окно входа?",
            ):
                self.open_login()
            return

        def worker() -> None:
            try:
                client_id = str(self.settings.get("client_id") or CLIENT_ID_DEFAULT)
                account = (
                    self.account
                    if self.account and self.account.valid
                    else restore_account(self.account.to_dict(), client_id)
                )
                self.after(0, lambda a=account: self._set_account(a, save=True))

                game_dir = str(self.settings["minecraft_dir"])
                info = get_version_info_by_id(game_dir, version_id)
                ensure_deobfuscation_data(game_dir, version_id)
                if getattr(account, "kind", "microsoft") == "elyby":
                    ensure_authlib_injector(
                        progress=lambda label, current, total: self.after(
                            0, lambda: self.set_status(label, current / total if total else None)
                        )
                    )

                # Versions imported from third-party launchers often lack some
                # libraries (e.g. launchwrapper). Download only the missing files.
                resolved = resolve_downloads(info, game_dir)
                missing = [entry for entry in resolved["entries"] if not entry["path"].exists()]
                if missing:
                    self.after(
                        0,
                        lambda: self.set_status(f"Доскачиваем файлы версии: {len(missing)}", "busy"),
                    )
                    install_version(
                        version_id,
                        game_dir,
                        info,
                        progress=lambda label, current, total: self.after(
                            0, lambda: self.set_status(label, current / total if total else None)
                        ),
                        verify_existing=False,
                    )

                incompatible = 0
                profile = self._profile_loader_game(version_id)
                if profile:
                    try:
                        incompatible = self.mods_view.incompatible_count_for(profile[0], profile[1])
                    except Exception:
                        incompatible = 0

                process, _command, log_path = launch_game(
                    version_id, info, game_dir, account, self.settings, server=server
                )
                self.game_process = process
                suffix = f" · сервер {server}" if server else ""
                if incompatible:
                    suffix += f" · несовместимых модов: {incompatible} (вкладка «Моды»)"
                self.after(
                    0,
                    lambda: self.set_status(f"Игра запущена: {version_id}{suffix} · лог: {log_path.name}", 1),
                )
            except AuthError as exc:
                self.after(0, lambda e=exc: self._play_error(str(e), need_login=True))
            except Exception as exc:
                self.after(0, lambda e=exc: self._play_error(str(e), need_login=False))

        threading.Thread(target=worker, daemon=True).start()

    def _play_error(self, message: str, need_login: bool = False) -> None:
        self.set_status(f"Ошибка запуска: {message}", 0)
        if need_login:
            if messagebox.askyesno("Ошибка входа", f"{message}\n\nВойти заново?"):
                self.open_login()
        else:
            messagebox.showerror("Не удалось запустить игру", message)
