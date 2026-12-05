"""Entry point for the clean-room local word processor."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

from ui.app_window import AppWindow


def _enable_windows_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def main() -> None:
    _enable_windows_dpi_awareness()
    initial_path = sys.argv[1] if len(sys.argv) > 1 else None
    root = tk.Tk()
    AppWindow(root, initial_path=initial_path)
    root.mainloop()


if __name__ == "__main__":
    main()
