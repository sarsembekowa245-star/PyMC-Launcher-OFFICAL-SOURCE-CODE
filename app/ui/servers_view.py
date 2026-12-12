"""The 'Servers' tab: quick join and playing together over a VPN/LAN."""
from __future__ import annotations

import socket
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

from ..config import save_settings


def _network_label(ip: str) -> str:
    if ip.startswith("26."):
        return "Radmin VPN"
    if ip.startswith(("5.", "25.")):
        return "Hamachi"
    if ip.startswith("10."):
        return "VPN / локальная сеть"
    if ip.startswith("192.168."):
        return "Локальная сеть"
    return "Сеть"


def local_ipv4_addresses() -> list[tuple[str, str]]:
    """Return (network name, IPv4 address) for the machine's local interfaces."""
    try:
        addresses = sorted({
            info[4][0]
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        })
    except OSError:
        return []
    return [(_network_label(ip), ip) for ip in addresses if not ip.startswith("127.")]


class ServersView(ctk.CTkFrame):
    def __init__(self, master: Any, app: Any):
        super().__init__(master, fg_color="transparent")
        self.app = app

        ctk.CTkLabel(
            self,
            text="Мультиплеер по сети",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(16, 6))

        ctk.CTkLabel(
            self,
            text="Быстрое подключение: игра запустится сразу с этим адресом.",
            font=ctk.CTkFont(size=12),
            text_color=("#8A7868", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=16)

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(8, 10))
        self.address_var = ctk.StringVar(value=str(self.app.settings.get("server_address") or ""))
        ctk.CTkEntry(row, textvariable=self.address_var, placeholder_text="адрес:порт").pack(
            side="left", fill="x", expand=True
        )
        ctk.CTkButton(
            row, text="Подключиться", width=140, fg_color="#F08A24", hover_color="#B85A0C", command=self._connect
        ).pack(side="left", padx=(10, 0))

        ip_header = ctk.CTkFrame(self, fg_color="transparent")
        ip_header.pack(fill="x", padx=16)
        ctk.CTkLabel(ip_header, text="Ваши IP-адреса:", font=ctk.CTkFont(size=13, weight="bold")).pack(side="left")
        ctk.CTkButton(ip_header, text="Обновить", width=90, command=self._render_ips).pack(side="right")

        self.ip_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.ip_frame.pack(fill="x", padx=16, pady=(6, 10))
        self._render_ips()

        ctk.CTkLabel(
            self,
            text="Игра вместе через Radmin VPN / Hamachi / ZeroTier:\n"
                 "1. Оба игрока подключаются к одной виртуальной сети.\n"
                 "2. Ведущий заходит в одиночный мир → «Открыть для сети» и смотрит порт в чате.\n"
                 "3. Второй игрок находит мир в «Мультиплеере» или вводит IP ведущего:порт.\n"
                 "Такой режим не требует лицензии: проверка серверов Mojang не используется.",
            font=ctk.CTkFont(size=11),
            text_color=("#A8937F", "#A8937F"),
            justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 12))

    def _render_ips(self) -> None:
        for widget in self.ip_frame.winfo_children():
            widget.destroy()
        addresses = local_ipv4_addresses()
        if not addresses:
            ctk.CTkLabel(self.ip_frame, text="IP-адреса не найдены", font=ctk.CTkFont(size=11)).pack(anchor="w")
            return
        for label, ip in addresses:
            line = ctk.CTkFrame(self.ip_frame, fg_color="transparent")
            line.pack(fill="x", pady=2)
            ctk.CTkLabel(line, text=f"{label}:", width=180, anchor="w", font=ctk.CTkFont(size=12)).pack(side="left")
            ctk.CTkLabel(line, text=ip, font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
            ctk.CTkButton(
                line, text="Подставить", width=100, command=lambda value=ip: self.address_var.set(value)
            ).pack(side="left", padx=(10, 4))
            ctk.CTkButton(
                line,
                text="Копировать",
                width=100,
                fg_color="transparent",
                border_width=1,
                command=lambda value=ip: self._copy_ip(value),
            ).pack(side="left")

    def _copy_ip(self, ip: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(ip)
        self.app.set_status(f"IP скопирован: {ip}", 1)

    def _connect(self) -> None:
        address = self.address_var.get().strip()
        if not address:
            messagebox.showerror("Ошибка", "Введите адрес сервера")
            return
        self.app.settings["server_address"] = address
        save_settings(self.app.settings)
        self.app.play_server(address)
