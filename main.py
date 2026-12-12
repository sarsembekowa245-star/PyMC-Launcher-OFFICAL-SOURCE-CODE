"""Entry point for PyMC Launcher."""
from __future__ import annotations

import sys
from pathlib import Path

try:
    import customtkinter as ctk
except ImportError:
    sys.exit(
        "Не установлен customtkinter.\n"
        "Выполните: pip install -r requirements.txt"
    )

from app.config import load_account, load_settings
from app.ui.main_window import MainWindow


def main() -> None:
    ctk.set_appearance_mode("dark")
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    theme_path = base_dir / "themes" / "dark_mandarin.json"
    ctk.set_default_color_theme(str(theme_path) if theme_path.exists() else "green")
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    settings = load_settings()
    app = MainWindow(settings, load_account())
    app.start()
    app.mainloop()


if __name__ == "__main__":
    main()
