"""DoomForge entry point — launches GUI by default or CLI when flags are supplied."""

from __future__ import annotations

import multiprocessing
import os
import sys


def main() -> int:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    args = sys.argv[1:]
    if args:
        if "--cli" in args:
            args = [a for a in args if a != "--cli"]
        from doomforge.cli import main as cli_main
        return cli_main(args)
    try:
        from doomforge.gui import launch_gui
        return launch_gui()
    except Exception as exc:
        if getattr(sys, "frozen", False):
            try:
                import traceback
                import tkinter as tk
                from tkinter import messagebox

                root = tk.Tk()
                root.withdraw()
                messagebox.showerror(
                    "DoomForge Startup Error",
                    f"DoomForge failed to start:\n\n{exc}\n\n{traceback.format_exc(limit=6)}",
                )
                root.destroy()
            except Exception:
                pass
            return 1
        raise


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
