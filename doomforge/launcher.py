"""Source port & IWAD auto-detection, OS config persistence, and launching."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import MapConfig

PORT_NAMES: tuple[str, ...] = (
    "gzdoom",
    "dsda-doom",
    "prboom-plus",
    "woof",
    "crispy-doom",
    "chocolate-doom",
)

IWAD_NAMES: tuple[str, ...] = (
    "doom2.wad",
    "doom.wad",
    "freedoom2.wad",
    "freedoom1.wad",
    "plutonia.wad",
    "tnt.wad",
)


def settings_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "doomforge" / "settings.json"


def load_launcher_settings() -> dict[str, str]:
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
    except Exception:
        pass
    return {}


def save_launcher_settings(settings: dict[str, str]) -> None:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception:
        pass


def detect_source_ports() -> list[str]:
    """Return paths to installed Doom source ports."""
    found: list[str] = []
    seen: set[str] = set()

    def add(p: str | None) -> None:
        if not p:
            return
        rp = str(Path(p).resolve()) if Path(p).exists() else p
        if rp not in seen and Path(p).exists():
            seen.add(rp)
            found.append(p)

    for name in PORT_NAMES:
        add(shutil.which(name))
        for candidate in (f"/usr/games/{name}", f"/usr/local/bin/{name}"):
            add(candidate)

    if sys.platform == "darwin":
        for app in ("GZDoom.app/Contents/MacOS/gzdoom", "DSDA-Doom.app/Contents/MacOS/dsda-doom"):
            add(str(Path("/Applications") / app))
    elif sys.platform == "win32":
        roots = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            roots.append(Path(local_app) / "Programs")
        win_subs = (
            "GZDoom/gzdoom.exe",
            "dsda-doom/dsda-doom.exe",
            "PrBoom+/prboom-plus.exe",
            "Woof/woof.exe",
            "Crispy Doom/crispy-doom.exe",
            "Chocolate Doom/chocolate-doom.exe",
        )
        for root in roots:
            for sub in win_subs:
                add(str(root / sub))
    return found


def detect_iwads() -> list[str]:
    """Return paths to detected Doom / Freedoom IWAD files."""
    search_dirs: list[Path] = []
    env_dir = os.environ.get("DOOMWADDIR")
    if env_dir:
        search_dirs.extend(Path(p) for p in env_dir.split(os.pathsep) if p)
    search_dirs.extend([
        Path("/usr/share/games/doom"),
        Path("/usr/share/doom"),
        Path("/usr/local/share/games/doom"),
        Path("/usr/local/share/doom"),
        Path.home() / "doom",
        Path.home() / ".config" / "gzdoom",
        Path.home() / ".dsda-doom",
        Path.cwd(),
    ])
    if sys.platform == "win32":
        pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        search_dirs.extend([
            pf86 / "Steam" / "steamapps" / "common" / "DOOM + DOOM II" / "rerelease",
            pf86 / "Steam" / "steamapps" / "common" / "Ultimate Doom" / "base",
            pf86 / "Steam" / "steamapps" / "common" / "Doom 2" / "base",
            pf86 / "Steam" / "steamapps" / "common" / "Final Doom" / "base",
        ])

    found: list[str] = []
    seen: set[str] = set()
    wanted = {n.lower() for n in IWAD_NAMES}
    for d in search_dirs:
        if not d.is_dir():
            continue
        try:
            for child in d.iterdir():
                if child.is_file() and child.name.lower() in wanted:
                    rp = str(child.resolve())
                    if rp not in seen:
                        seen.add(rp)
                        found.append(str(child))
        except OSError:
            continue
    # Sort preferred order (doom2/doom first, then freedoom)
    order = {n: i for i, n in enumerate(IWAD_NAMES)}
    found.sort(key=lambda p: order.get(Path(p).name.lower(), 99))
    return found


def pick_best_iwad(game: str, iwads: list[str]) -> str:
    if not iwads:
        return ""
    preferred = ("doom2.wad", "freedoom2.wad", "plutonia.wad", "tnt.wad") if game == "doom2" else ("doom.wad", "freedoom1.wad")
    for name in preferred:
        for p in iwads:
            if Path(p).name.lower() == name:
                return p
    return iwads[0]


def launch_wad(
    wad_path: str | Path,
    config: MapConfig,
    port_path: str,
    iwad_path: str,
    skill: int = 3,
    map_index: int = 0,
) -> subprocess.Popen:
    """Launch a Doom source port pointing directly at the generated PWAD."""
    if not port_path or not Path(port_path).exists():
        raise FileNotFoundError(f"Source port executable not found: {port_path!r}")
    if not iwad_path or not Path(iwad_path).exists():
        raise FileNotFoundError(f"IWAD file not found: {iwad_path!r}")
    cmd = [
        port_path,
        "-iwad",
        str(iwad_path),
        "-file",
        str(wad_path),
        "-skill",
        str(max(1, min(5, int(skill)))),
    ]
    if config.game == "doom2":
        cmd.extend(["-warp", str(map_index + 1)])
    else:
        cmd.extend(["-warp", str(config.episode), str(map_index + 1)])
    port_l = Path(port_path).name.lower()
    if config.map_format in ("boom", "mbf21") and any(k in port_l for k in ("dsda-doom", "prboom", "woof")):
        cmd.extend(["-complevel", "9" if config.map_format == "boom" else "21"])
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return subprocess.Popen(cmd, creationflags=flags)
    return subprocess.Popen(cmd, start_new_session=True)
