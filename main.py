"""Entry point for HyperOS Debloater & Battery Manager GUI."""

from __future__ import annotations

import sys
import tkinter as tk

from gui import HyperOSManagerApp


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def main() -> None:
    _enable_windows_dpi_awareness()
    root = tk.Tk()
    HyperOSManagerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
