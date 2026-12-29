"""Reusable Room Prefab / Setpiece Library with OS config persistence."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import RoomOverride
    from .map_data import RoomMeta

PREFAB_FEATURE_TYPES: tuple[str, ...] = (
    "raised_platform",
    "sunken_pit",
    "pillar_ring",
    "light_strip",
    "console_cluster",
    "sky_atrium",
)

PREFAB_GRID_SIZE = 8
PREFAB_GRID_BRUSHES: tuple[str, ...] = ("floor", "pillar", "raised", "sunken", "light", "console")

_ALLOWED_ROLES: tuple[str, ...] = (
    "standard",
    "pillar_hall",
    "octagon",
    "courtyard",
    "arena",
    "hazard_chamber",
    "tiered_arena",
    "spiral_tower",
    "nukage_bridge",
    "computer_lab",
)


def _slugify(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", str(raw).strip().lower().replace("-", "_").replace(" ", "_"))
    return cleaned.strip("_") or "custom_prefab"


def _snap_16(val: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(val / 16.0)) * 16))


@dataclass
class RoomPrefab:
    """Reusable room archetype + styling + custom interior feature recipe."""

    name: str
    display_name: str
    description: str = ""
    role: str = "standard"
    min_width_cells: int = 12
    min_height_cells: int = 12
    theme_name: str | None = None  # None = adapt to map's theme
    floor_h: int | None = None
    ceil_delta: int = 160
    light: int | None = None
    monster_scale: float = 1.0
    is_outdoor: bool = False
    has_pillars: bool = False
    is_octagon: bool = False
    has_hazard: bool = False
    features: tuple[str, ...] = ()
    grid_cells: dict[str, str] = field(default_factory=dict)
    grid_things: list[dict[str, Any]] = field(default_factory=list)
    builtin: bool = False

    def normalize(self) -> "RoomPrefab":
        self.name = _slugify(self.name)
        self.display_name = str(self.display_name or self.name.replace("_", " ").title()).strip()
        self.description = str(self.description or "").strip()
        if self.role not in _ALLOWED_ROLES:
            self.role = "standard"
        self.min_width_cells = max(10, min(24, int(self.min_width_cells)))
        self.min_height_cells = max(10, min(24, int(self.min_height_cells)))
        if self.theme_name is not None:
            t = str(self.theme_name).strip().lower()
            self.theme_name = t if (t and t != "auto") else None
        if self.floor_h is not None:
            self.floor_h = _snap_16(int(self.floor_h), -96, 160)
        self.ceil_delta = _snap_16(int(self.ceil_delta), 128, 256)
        if self.role == "spiral_tower":
            self.ceil_delta = max(192, self.ceil_delta)
        if self.light is not None:
            self.light = max(80, min(248, int(self.light)))
        self.monster_scale = max(0.0, min(2.5, round(float(self.monster_scale), 2)))
        self.is_outdoor = bool(self.is_outdoor)
        self.has_pillars = bool(self.has_pillars)
        self.is_octagon = bool(self.is_octagon)
        self.has_hazard = bool(self.has_hazard)
        if isinstance(self.features, str):
            raw_feats = [self.features]
        else:
            raw_feats = list(self.features or ())
        self.features = tuple(
            dict.fromkeys(str(f).strip().lower() for f in raw_feats if str(f).strip().lower() in PREFAB_FEATURE_TYPES)
        )
        norm_grid: dict[str, str] = {}
        if isinstance(self.grid_cells, dict):
            valid_b = set(PREFAB_GRID_BRUSHES) - {"floor"}
            for k, v in self.grid_cells.items():
                vs = str(v).strip().lower()
                if vs not in valid_b or "," not in str(k):
                    continue
                px_s, py_s = str(k).split(",", 1)
                try:
                    gx, gy = int(px_s), int(py_s)
                except ValueError:
                    continue
                if 0 <= gx < PREFAB_GRID_SIZE and 0 <= gy < PREFAB_GRID_SIZE:
                    norm_grid[f"{gx},{gy}"] = vs
        self.grid_cells = norm_grid
        norm_things: list[dict[str, Any]] = []
        if isinstance(self.grid_things, list):
            for it in self.grid_things:
                if not isinstance(it, dict):
                    continue
                try:
                    gx = int(it["gx"])
                    gy = int(it["gy"])
                    tid = int(it["type_id"])
                except (KeyError, TypeError, ValueError):
                    continue
                if 0 <= gx < PREFAB_GRID_SIZE and 0 <= gy < PREFAB_GRID_SIZE and tid != 1:
                    norm_things.append({"gx": gx, "gy": gy, "type_id": tid})
        self.grid_things = norm_things
        self.builtin = bool(self.builtin)
        return self

    def copy(self) -> "RoomPrefab":
        return RoomPrefab(**asdict(self))


BUILTIN_PREFABS: dict[str, RoomPrefab] = {
    "uac_command_center": RoomPrefab(
        name="uac_command_center",
        display_name="UAC Command Center",
        description="Bright techbase control room with overhead light strip and central console cluster.",
        role="computer_lab",
        min_width_cells=12,
        min_height_cells=12,
        theme_name="techbase",
        ceil_delta=160,
        light=192,
        monster_scale=1.0,
        features=("light_strip", "console_cluster"),
        builtin=True,
    ),
    "crimson_colosseum": RoomPrefab(
        name="crimson_colosseum",
        display_name="Crimson Colosseum",
        description="Open-air hellish tiered battle arena scaled for intense encounters.",
        role="tiered_arena",
        min_width_cells=16,
        min_height_cells=16,
        theme_name="hell",
        ceil_delta=224,
        light=208,
        monster_scale=1.75,
        is_outdoor=True,
        features=("sky_atrium",),
        builtin=True,
    ),
    "toxic_reactor": RoomPrefab(
        name="toxic_reactor",
        display_name="Toxic Reactor",
        description="Industrial hazard bridge chamber with a raised inspection dais and beam lighting.",
        role="nukage_bridge",
        min_width_cells=14,
        min_height_cells=14,
        theme_name="industrial",
        ceil_delta=192,
        light=144,
        monster_scale=1.0,
        has_hazard=True,
        features=("raised_platform", "light_strip"),
        builtin=True,
    ),
    "obsidian_sanctum": RoomPrefab(
        name="obsidian_sanctum",
        display_name="Obsidian Sanctum",
        description="Moody octagonal fortress hall with pillar ring and raised central dais.",
        role="octagon",
        min_width_cells=14,
        min_height_cells=14,
        theme_name="fortress",
        ceil_delta=192,
        light=128,
        monster_scale=1.0,
        is_octagon=True,
        has_pillars=True,
        features=("raised_platform", "pillar_ring"),
        builtin=True,
    ),
    "sky_watchtower": RoomPrefab(
        name="sky_watchtower",
        display_name="Sky Watchtower",
        description="Theme-adaptive vertical spiral tower crowned with a bright sky atrium.",
        role="spiral_tower",
        min_width_cells=14,
        min_height_cells=14,
        theme_name=None,
        ceil_delta=224,
        light=176,
        monster_scale=1.0,
        features=("sky_atrium",),
        builtin=True,
    ),
}

BUILTIN_PREFAB_NAMES: frozenset[str] = frozenset(BUILTIN_PREFABS.keys())
CUSTOM_PREFABS: dict[str, RoomPrefab] = {}


def prefab_to_dict(pf: RoomPrefab) -> dict[str, Any]:
    d = asdict(pf)
    d["features"] = list(pf.features)
    return d


def prefab_from_dict(data: dict[str, Any]) -> RoomPrefab:
    feats = data.get("features", ())
    return RoomPrefab(
        name=str(data.get("name", "custom_prefab")),
        display_name=str(data.get("display_name", "")),
        description=str(data.get("description", "")),
        role=str(data.get("role", "standard")),
        min_width_cells=int(data.get("min_width_cells", 12)),
        min_height_cells=int(data.get("min_height_cells", 12)),
        theme_name=data.get("theme_name"),
        floor_h=data.get("floor_h"),
        ceil_delta=int(data.get("ceil_delta", 160)),
        light=data.get("light"),
        monster_scale=float(data.get("monster_scale", 1.0)),
        is_outdoor=bool(data.get("is_outdoor", False)),
        has_pillars=bool(data.get("has_pillars", False)),
        is_octagon=bool(data.get("is_octagon", False)),
        has_hazard=bool(data.get("has_hazard", False)),
        features=tuple(feats) if isinstance(feats, (list, tuple)) else (),
        grid_cells=dict(data.get("grid_cells") or {}) if isinstance(data.get("grid_cells"), dict) else {},
        grid_things=list(data.get("grid_things") or []) if isinstance(data.get("grid_things"), list) else [],
        builtin=False,
    ).normalize()


def register_custom_prefab(prefab: RoomPrefab) -> None:
    pf = prefab.copy().normalize()
    pf.builtin = False
    if pf.name in BUILTIN_PREFAB_NAMES:
        raise ValueError(f"Cannot overwrite built-in prefab '{pf.name}'.")
    CUSTOM_PREFABS[pf.name] = pf


def delete_custom_prefab(name: str) -> bool:
    return CUSTOM_PREFABS.pop(str(name).strip().lower(), None) is not None


def get_prefab(name: str) -> RoomPrefab | None:
    key = str(name).strip().lower()
    if key in CUSTOM_PREFABS:
        return CUSTOM_PREFABS[key]
    return BUILTIN_PREFABS.get(key)


def list_all_prefab_names() -> list[str]:
    return list(BUILTIN_PREFABS.keys()) + sorted(CUSTOM_PREFABS.keys())


def compatible_prefabs_for_room(width_cells: int, height_cells: int) -> list[str]:
    """Return prefab slugs that fit cleanly inside a room of the given micro-cell size."""
    out: list[str] = []
    for name in list_all_prefab_names():
        pf = get_prefab(name)
        if pf and width_cells >= pf.min_width_cells and height_cells >= pf.min_height_cells:
            out.append(name)
    return out


def prefabs_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "doomforge" / "prefabs.json"


def load_custom_prefabs(path: Path | None = None) -> dict[str, RoomPrefab]:
    target = path if path is not None else prefabs_path()
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key, payload in raw.items():
                slug = _slugify(key)
                if isinstance(payload, dict) and slug not in BUILTIN_PREFAB_NAMES:
                    pf = prefab_from_dict({**payload, "name": slug})
                    CUSTOM_PREFABS[pf.name] = pf
    except Exception:
        pass
    return dict(CUSTOM_PREFABS)


def save_custom_prefabs(path: Path | None = None) -> None:
    target = path if path is not None else prefabs_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {k: prefab_to_dict(v) for k, v in sorted(CUSTOM_PREFABS.items())}
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def prefab_from_room(
    rm: RoomMeta,
    ov: RoomOverride | None,
    name: str,
    display_name: str,
    keep_theme: bool = True,
    features: tuple[str, ...] = (),
    description: str = "",
) -> RoomPrefab:
    """Capture a room (and optional active override) as a reusable RoomPrefab."""
    role = rm.role if rm.role in _ALLOWED_ROLES else "standard"
    min_w = 16 if role in ("arena", "tiered_arena") else (14 if role in ("courtyard", "hazard_chamber", "spiral_tower", "nukage_bridge") else 12)
    min_h = min_w
    ceil_delta = max(128, min(256, int(round((rm.ceil_h - rm.floor_h) / 16.0)) * 16))
    m_scale = ov.monster_scale if ov is not None else 1.0
    floor_h = ov.floor_h if (ov is not None and ov.floor_h is not None) else None
    pf = RoomPrefab(
        name=name,
        display_name=display_name or name.replace("_", " ").title(),
        description=description or f"Saved from room #{rm.room_id} ({rm.name}).",
        role=role,
        min_width_cells=min_w,
        min_height_cells=min_h,
        theme_name=rm.theme_name if keep_theme else None,
        floor_h=floor_h,
        ceil_delta=ceil_delta,
        light=rm.light,
        monster_scale=m_scale,
        is_outdoor=rm.is_outdoor,
        has_pillars=rm.has_pillars,
        is_octagon=rm.is_octagon,
        has_hazard=rm.has_hazard,
        features=tuple(features),
        builtin=False,
    ).normalize()
    return pf
