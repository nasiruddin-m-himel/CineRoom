"""Entry point for CineRoom VLC Companion."""

from __future__ import annotations

import ctypes

from cineroom.ui import run_app


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    run_app()


if __name__ == "__main__":
    main()
