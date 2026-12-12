"""Entry point for PyMC Launcher."""
from __future__ import annotations

import os
import sys
import sysconfig
from pathlib import Path


def _ensure_ca_bundle() -> None:
    """Point requests at a valid CA bundle even if certifi is incomplete."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "certifi" / "cacert.pem")
    try:
        import certifi

        candidates.append(Path(certifi.where()))
    except Exception:
        pass
    purelib = Path(sysconfig.get_paths().get("purelib", ""))
    candidates.append(purelib / "certifi" / "cacert.pem")
    candidates.append(purelib / "pip" / "_vendor" / "certifi" / "cacert.pem")

    for candidate in candidates:
        if candidate.is_file():
            for variable in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE"):
                current = os.environ.get(variable)
                if not current or not Path(current).exists():
                    os.environ[variable] = str(candidate)
            break


_ensure_ca_bundle()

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
