"""DoomForge entry point — launches GUI by default or CLI when flags are supplied."""

from __future__ import annotations

import sys


def main() -> int:
    args = sys.argv[1:]
    if args:
        if "--cli" in args:
            args = [a for a in args if a != "--cli"]
        from doomforge.cli import main as cli_main
        return cli_main(args)
    from doomforge.gui import launch_gui
    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
