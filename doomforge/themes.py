"""Visual themes with verified universal Doom I & Doom II textures and flats.

Every texture and flat listed here exists in retail DOOM.WAD, DOOM2.WAD,
freedoom1.wad, and freedoom2.wad (validated by tests against Freedoom IWADs).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .map_data import SECTOR_DAMAGE_HIGH, SECTOR_DAMAGE_LOW, SECTOR_DAMAGE_MED


@dataclass(frozen=True)
class ThemeDef:
    name: str
    display_name: str
    wall_primary: tuple[str, ...]
    wall_secondary: tuple[str, ...]
    corridor_wall: tuple[str, ...]
    pillar_tex: str
    support_tex: str
    trim_upper: str
    trim_lower: str
    step_tex: str
    door_tex: tuple[str, ...]
    exit_door_tex: str
    door_track_tex: str
    switch_exit: str
    switch_decor: str
    floor_primary: tuple[str, ...]
    floor_secondary: tuple[str, ...]
    corridor_floor: tuple[str, ...]
    ceil_primary: tuple[str, ...]
    ceil_secondary: tuple[str, ...]
    corridor_ceil: tuple[str, ...]
    light_flat: str
    pedestal_floor: str
    outdoor_floor: str
    hazard_flat: str
    hazard_special: int
    outdoor_wall: str
    lift_tex: str
    lift_floor: str
    bar_tex: str
    teleporter_flat: str
    console_tex: str
    # Preview palette colors (hex)
    preview_floor: str
    preview_corridor: str
    preview_wall: str
    preview_outdoor: str
    preview_hazard: str
    external_textures: tuple[str, ...] = ()
    external_flats: tuple[str, ...] = ()
    texture_pack_name: str = ""
    texture_pack_path: str = ""


THEME_DEFS: dict[str, ThemeDef] = {
    "techbase": ThemeDef(
        name="techbase",
        display_name="Techbase",
        wall_primary=("STARTAN2", "STARTAN3", "STARGR1"),
        wall_secondary=("STARBR2", "COMPTALL", "COMPBLUE", "TEKWALL4"),
        corridor_wall=("STARTAN2", "GRAY7", "SHAWN2", "GRAY1"),
        pillar_tex="METAL1",
        support_tex="SUPPORT2",
        trim_upper="SHAWN2",
        trim_lower="METAL1",
        step_tex="STEP1",
        door_tex=("BIGDOOR2", "BIGDOOR1", "DOOR1"),
        exit_door_tex="EXITDOOR",
        door_track_tex="DOORTRAK",
        switch_exit="SW1EXIT",
        switch_decor="SW1COMP",
        floor_primary=("FLOOR0_1", "FLOOR0_3", "FLOOR4_1", "FLAT19"),
        floor_secondary=("FLOOR4_5", "FLOOR4_8", "FLAT20", "FLAT23"),
        corridor_floor=("FLOOR0_3", "FLOOR4_1", "FLOOR5_1", "FLAT18"),
        ceil_primary=("CEIL3_5", "FLAT19", "CEIL3_3", "CEIL5_1"),
        ceil_secondary=("FLAT20", "CEIL4_2", "FLAT23"),
        corridor_ceil=("CEIL3_5", "CEIL5_1", "FLAT19"),
        light_flat="TLITE6_4",
        pedestal_floor="FLAT22",
        outdoor_floor="FLOOR7_1",
        hazard_flat="NUKAGE1",
        hazard_special=SECTOR_DAMAGE_LOW,
        outdoor_wall="BROWN1",
        lift_tex="PLAT1",
        lift_floor="FLAT20",
        bar_tex="SUPPORT2",
        teleporter_flat="GATE3",
        console_tex="COMPSTA1",
        preview_floor="#36414f",
        preview_corridor="#2b3340",
        preview_wall="#9fb3c8",
        preview_outdoor="#2f4837",
        preview_hazard="#4a9e33",
    ),
    "industrial": ThemeDef(
        name="industrial",
        display_name="Industrial",
        wall_primary=("BROWN1", "BROWN96", "BROWNGRN"),
        wall_secondary=("BROWNHUG", "PIPE2", "PIPE4", "CEMENT1"),
        corridor_wall=("BROWN96", "STONE2", "GRAY4", "PIPE2"),
        pillar_tex="SUPPORT3",
        support_tex="SUPPORT2",
        trim_upper="METAL1",
        trim_lower="SUPPORT3",
        step_tex="STEP2",
        door_tex=("BIGDOOR4", "BIGDOOR3", "DOOR3"),
        exit_door_tex="EXITDOOR",
        door_track_tex="DOORTRAK",
        switch_exit="SW1EXIT",
        switch_decor="SW1BRCOM",
        floor_primary=("FLOOR5_2", "FLOOR5_3", "FLOOR5_4", "FLAT5_5"),
        floor_secondary=("FLOOR0_6", "FLOOR3_3", "FLAT1"),
        corridor_floor=("FLOOR5_1", "FLOOR5_2", "FLAT5_4"),
        ceil_primary=("CEIL5_1", "CEIL5_2", "CEIL3_2", "FLAT3"),
        ceil_secondary=("FLAT5_5", "CEIL3_1", "CEIL3_3"),
        corridor_ceil=("CEIL5_2", "CEIL5_1", "FLAT3"),
        light_flat="TLITE6_1",
        pedestal_floor="STEP2",
        outdoor_floor="MFLR8_1",
        hazard_flat="NUKAGE1",
        hazard_special=SECTOR_DAMAGE_MED,
        outdoor_wall="STONE2",
        lift_tex="PLAT1",
        lift_floor="STEP2",
        bar_tex="SUPPORT3",
        teleporter_flat="GATE1",
        console_tex="COMPBLUE",
        preview_floor="#4d4035",
        preview_corridor="#3d332a",
        preview_wall="#b89f86",
        preview_outdoor="#424236",
        preview_hazard="#6fa82d",
    ),
    "fortress": ThemeDef(
        name="fortress",
        display_name="Fortress",
        wall_primary=("STONE", "STONE2", "STONE3"),
        wall_secondary=("WOOD1", "WOOD3", "GSTONE1", "MARBLE1"),
        corridor_wall=("STONE2", "STONE3", "BROWN1"),
        pillar_tex="METAL",
        support_tex="SUPPORT3",
        trim_upper="WOOD5",
        trim_lower="METAL",
        step_tex="STEP4",
        door_tex=("BIGDOOR5", "BIGDOOR6", "DOOR3"),
        exit_door_tex="EXITDOOR",
        door_track_tex="DOORTRAK",
        switch_exit="SW1EXIT",
        switch_decor="SW1STONE",
        floor_primary=("FLAT5_7", "FLAT5_8", "FLOOR7_1", "MFLR8_1"),
        floor_secondary=("FLOOR7_2", "FLAT1", "FLAT5_2", "DEM1_5"),
        corridor_floor=("FLAT5_7", "FLOOR7_1", "FLAT1"),
        ceil_primary=("CEIL1_1", "FLAT5_4", "FLAT5_8", "CEIL5_2"),
        ceil_secondary=("FLAT5_1", "CEIL1_2", "FLAT5_6"),
        corridor_ceil=("FLAT5_8", "CEIL5_2", "CEIL1_1"),
        light_flat="TLITE6_5",
        pedestal_floor="DEM1_4",
        outdoor_floor="FLOOR6_2",
        hazard_flat="BLOOD1",
        hazard_special=SECTOR_DAMAGE_MED,
        outdoor_wall="STONE",
        lift_tex="METAL",
        lift_floor="FLOOR5_1",
        bar_tex="METAL",
        teleporter_flat="GATE4",
        console_tex="MARBLE2",
        preview_floor="#474440",
        preview_corridor="#393632",
        preview_wall="#b3aba0",
        preview_outdoor="#3d4537",
        preview_hazard="#8f2424",
    ),
    "hell": ThemeDef(
        name="hell",
        display_name="Hell",
        wall_primary=("MARBLE1", "GSTONE1", "SP_HOT1", "REDWALL"),
        wall_secondary=("MARBLE2", "MARBLE3", "WOODGARG", "SP_FACE1", "SKINMET1"),
        corridor_wall=("MARBLE1", "SP_HOT1", "WOOD1", "METAL"),
        pillar_tex="METAL",
        support_tex="SUPPORT3",
        trim_upper="METAL",
        trim_lower="REDWALL",
        step_tex="STEP3",
        door_tex=("BIGDOOR7", "BIGDOOR6", "BIGDOOR5"),
        exit_door_tex="EXITDOOR",
        door_track_tex="DOORTRAK",
        switch_exit="SW1EXIT",
        switch_decor="SW1HOT",
        floor_primary=("FLOOR6_1", "FLOOR7_2", "DEM1_5", "FLAT5_1"),
        floor_secondary=("FLOOR1_6", "DEM1_6", "MFLR8_4", "FLOOR6_2"),
        corridor_floor=("FLOOR7_2", "FLOOR6_1", "FLAT5_2"),
        ceil_primary=("FLOOR6_1", "CEIL1_1", "FLAT5_1", "CEIL4_3"),
        ceil_secondary=("FLOOR7_2", "DEM1_5", "FLAT5_6"),
        corridor_ceil=("FLOOR6_1", "CEIL4_3", "CEIL5_2"),
        light_flat="TLITE6_6",
        pedestal_floor="GATE4",
        outdoor_floor="MFLR8_3",
        hazard_flat="LAVA1",
        hazard_special=SECTOR_DAMAGE_HIGH,
        outdoor_wall="SP_HOT1",
        lift_tex="METAL",
        lift_floor="FLAT5_1",
        bar_tex="METAL",
        teleporter_flat="GATE4",
        console_tex="FIREBLU1",
        preview_floor="#4f2626",
        preview_corridor="#3b1d1d",
        preview_wall="#c96b6b",
        preview_outdoor="#42221e",
        preview_hazard="#d95b16",
    ),
}

KEY_DOOR_TRIM: dict[str, str] = {
    "blue": "DOORBLU",
    "yellow": "DOORYEL",
    "red": "DOORRED",
}

KEY_DOOR_BEACON_TEX: dict[str, str] = {
    "blue": "DOORBLU2",
    "yellow": "DOORYEL2",
    "red": "DOORRED2",
}

EXIT_SIGN_TEX = "EXITSIGN"
SKY_FLAT = "F_SKY1"

# Verified universal Doom I & Doom II textures & flats (DOOM.WAD, DOOM2.WAD, freedoom1.wad, freedoom2.wad)
UNIVERSAL_WALL_TEXTURES: tuple[str, ...] = (
    "STARTAN2", "STARTAN3", "STARGR1", "STARBR2", "COMPTALL", "COMPBLUE",
    "TEKWALL4", "SHAWN2", "GRAY1", "GRAY4", "GRAY7", "METAL", "METAL1",
    "SUPPORT2", "SUPPORT3", "BROWN1", "BROWN96", "BROWNGRN", "BROWNHUG",
    "PIPE2", "PIPE4", "CEMENT1", "STONE", "STONE2", "STONE3",
    "WOOD1", "WOOD3", "WOOD5", "GSTONE1", "MARBLE1", "MARBLE2", "MARBLE3",
    "REDWALL", "SP_HOT1", "WOODGARG", "SP_FACE1", "SKINMET1",
    "COMPSTA1", "COMPSTA2", "COMPUTE1", "FIREBLU1", "PLAT1",
    "DOORBLU2", "DOORYEL2", "DOORRED2", "MIDBARS1", "MIDBARS3", "MIDGRATE",
    "SFALL1", "BFALL1", "WFALL1", "LITEBLU4", "SLADRIP1",
)
UNIVERSAL_DOOR_TEXTURES: tuple[str, ...] = (
    "BIGDOOR1", "BIGDOOR2", "BIGDOOR3", "BIGDOOR4", "BIGDOOR5",
    "BIGDOOR6", "BIGDOOR7", "DOOR1", "DOOR3", "EXITDOOR",
)
UNIVERSAL_SWITCH_TEXTURES: tuple[str, ...] = (
    "SW1COMP", "SW1BRCOM", "SW1STONE", "SW1HOT", "SW1METAL",
    "SW1STRTN", "SW1GSTON", "SW1COMM", "SW1EXIT",
)
UNIVERSAL_STEP_TEXTURES: tuple[str, ...] = (
    "STEP1", "STEP2", "STEP3", "STEP4", "STEP5", "STEP6",
)
UNIVERSAL_FLOOR_FLATS: tuple[str, ...] = (
    "FLOOR0_1", "FLOOR0_3", "FLOOR0_6", "FLOOR1_6", "FLOOR3_3",
    "FLOOR4_1", "FLOOR4_5", "FLOOR4_8", "FLOOR5_1", "FLOOR5_2",
    "FLOOR5_3", "FLOOR5_4", "FLOOR6_1", "FLOOR6_2", "FLOOR7_1", "FLOOR7_2",
    "FLAT1", "FLAT3", "FLAT5_1", "FLAT5_2", "FLAT5_4", "FLAT5_5",
    "FLAT5_7", "FLAT5_8", "FLAT18", "FLAT19", "FLAT20", "FLAT22", "FLAT23",
    "DEM1_4", "DEM1_5", "DEM1_6", "MFLR8_1", "MFLR8_3", "MFLR8_4",
    "STEP1", "STEP2", "GATE1", "GATE3", "GATE4",
)
UNIVERSAL_CEIL_FLATS: tuple[str, ...] = (
    "CEIL1_1", "CEIL1_2", "CEIL3_1", "CEIL3_2", "CEIL3_3", "CEIL3_5",
    "CEIL4_2", "CEIL4_3", "CEIL5_1", "CEIL5_2",
    "FLAT19", "FLAT20", "FLAT23", "FLAT3", "FLAT5_1", "FLAT5_4", "FLAT5_6", "FLAT5_8",
    "FLOOR6_1", "FLOOR7_2", "TLITE6_1", "TLITE6_4", "TLITE6_5", "TLITE6_6",
)
UNIVERSAL_HAZARD_FLATS: tuple[str, ...] = (
    "NUKAGE1", "LAVA1", "BLOOD1", "FWATER1",
)

BUILTIN_THEME_NAMES: frozenset[str] = frozenset((*THEME_DEFS.keys(), "mixed"))
CUSTOM_THEMES: dict[str, ThemeDef] = {}


def _all_theme_defs() -> list[ThemeDef]:
    return [*THEME_DEFS.values(), *CUSTOM_THEMES.values()]


def _sanitize_asset(name: str, allowed: tuple[str, ...], fallback: str) -> str:
    upper = str(name).strip().upper()
    return upper if upper in allowed else fallback


def _sanitize_color(val: str, fallback: str) -> str:
    text = str(val).strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
            return text.lower()
        except ValueError:
            pass
    return fallback


def theme_to_dict(t: ThemeDef) -> dict[str, Any]:
    from dataclasses import asdict
    return asdict(t)


def theme_from_dict(data: dict[str, Any]) -> ThemeDef:
    import re

    name_re = re.compile(r"^[A-Z0-9_\-]{1,8}$")
    name = str(data.get("name", "custom")).strip().lower().replace(" ", "_")
    if not name:
        name = "custom"
    ext_tex = tuple(
        sorted({
            s.strip().upper()
            for s in (data.get("external_textures") or ())
            if name_re.match(str(s).strip().upper())
        })
    )
    ext_flats = tuple(
        sorted({
            s.strip().upper()
            for s in (data.get("external_flats") or ())
            if name_re.match(str(s).strip().upper())
        })
    )
    pack_name = str(data.get("texture_pack_name", "") or "").strip()

    all_walls = tuple(dict.fromkeys((*UNIVERSAL_WALL_TEXTURES, *ext_tex)))
    all_doors = tuple(dict.fromkeys((*UNIVERSAL_DOOR_TEXTURES, *ext_tex)))
    all_sw = tuple(dict.fromkeys((*UNIVERSAL_SWITCH_TEXTURES, *ext_tex)))
    all_steps = tuple(dict.fromkeys((*UNIVERSAL_STEP_TEXTURES, *ext_tex)))
    all_floors = tuple(dict.fromkeys((*UNIVERSAL_FLOOR_FLATS, *ext_flats)))
    all_ceils = tuple(dict.fromkeys((*UNIVERSAL_CEIL_FLATS, *ext_flats)))
    all_haz = tuple(dict.fromkeys((*UNIVERSAL_HAZARD_FLATS, *ext_flats)))

    def _tuple(key: str, allowed: tuple[str, ...], default: tuple[str, ...]) -> tuple[str, ...]:
        raw = data.get(key)
        if isinstance(raw, (list, tuple)) and raw:
            cleaned = tuple(s.strip().upper() for s in raw if str(s).strip().upper() in allowed)
            if cleaned:
                return cleaned
        elif isinstance(raw, str) and raw.strip().upper() in allowed:
            return (raw.strip().upper(),)
        return default

    haz_flat = _sanitize_asset(data.get("hazard_flat", "NUKAGE1"), all_haz, "NUKAGE1")
    haz_spec_raw = int(data.get("hazard_special", SECTOR_DAMAGE_LOW))
    if haz_spec_raw not in (SECTOR_DAMAGE_LOW, SECTOR_DAMAGE_MED, SECTOR_DAMAGE_HIGH):
        haz_spec_raw = SECTOR_DAMAGE_LOW

    return ThemeDef(
        name=name,
        display_name=str(data.get("display_name") or name.replace("_", " ").title()).strip(),
        wall_primary=_tuple("wall_primary", all_walls, ("STARTAN2",)),
        wall_secondary=_tuple("wall_secondary", all_walls, ("COMPTALL",)),
        corridor_wall=_tuple("corridor_wall", all_walls, ("GRAY7",)),
        pillar_tex=_sanitize_asset(data.get("pillar_tex", "METAL1"), all_walls, "METAL1"),
        support_tex=_sanitize_asset(data.get("support_tex", "SUPPORT2"), all_walls, "SUPPORT2"),
        trim_upper=_sanitize_asset(data.get("trim_upper", "SHAWN2"), all_walls, "SHAWN2"),
        trim_lower=_sanitize_asset(data.get("trim_lower", "METAL1"), all_walls, "METAL1"),
        step_tex=_sanitize_asset(data.get("step_tex", "STEP1"), all_steps, "STEP1"),
        door_tex=_tuple("door_tex", all_doors, ("BIGDOOR2",)),
        exit_door_tex=_sanitize_asset(data.get("exit_door_tex", "EXITDOOR"), all_doors, "EXITDOOR"),
        door_track_tex="DOORTRAK",
        switch_exit=_sanitize_asset(data.get("switch_exit", "SW1EXIT"), all_sw, "SW1EXIT"),
        switch_decor=_sanitize_asset(data.get("switch_decor", "SW1COMP"), all_sw, "SW1COMP"),
        floor_primary=_tuple("floor_primary", all_floors, ("FLOOR0_1",)),
        floor_secondary=_tuple("floor_secondary", all_floors, ("FLOOR4_5",)),
        corridor_floor=_tuple("corridor_floor", all_floors, ("FLOOR0_3",)),
        ceil_primary=_tuple("ceil_primary", all_ceils, ("CEIL3_5",)),
        ceil_secondary=_tuple("ceil_secondary", all_ceils, ("FLAT20",)),
        corridor_ceil=_tuple("corridor_ceil", all_ceils, ("CEIL5_1",)),
        light_flat=_sanitize_asset(data.get("light_flat", "TLITE6_4"), all_ceils, "TLITE6_4"),
        pedestal_floor=_sanitize_asset(data.get("pedestal_floor", "FLAT22"), all_floors, "FLAT22"),
        outdoor_floor=_sanitize_asset(data.get("outdoor_floor", "FLOOR7_1"), all_floors, "FLOOR7_1"),
        hazard_flat=haz_flat,
        hazard_special=haz_spec_raw,
        outdoor_wall=_sanitize_asset(data.get("outdoor_wall", "BROWN1"), all_walls, "BROWN1"),
        lift_tex=_sanitize_asset(data.get("lift_tex", "PLAT1"), all_walls, "PLAT1"),
        lift_floor=_sanitize_asset(data.get("lift_floor", "FLAT20"), all_floors, "FLAT20"),
        bar_tex=_sanitize_asset(data.get("bar_tex", "SUPPORT2"), all_walls, "SUPPORT2"),
        teleporter_flat=_sanitize_asset(data.get("teleporter_flat", "GATE3"), all_floors, "GATE3"),
        console_tex=_sanitize_asset(data.get("console_tex", "COMPSTA1"), all_walls, "COMPSTA1"),
        preview_floor=_sanitize_color(data.get("preview_floor", "#36414f"), "#36414f"),
        preview_corridor=_sanitize_color(data.get("preview_corridor", "#2b3340"), "#2b3340"),
        preview_wall=_sanitize_color(data.get("preview_wall", "#9fb3c8"), "#9fb3c8"),
        preview_outdoor=_sanitize_color(data.get("preview_outdoor", "#2f4837"), "#2f4837"),
        preview_hazard=_sanitize_color(data.get("preview_hazard", "#4a9e33"), "#4a9e33"),
        external_textures=ext_tex,
        external_flats=ext_flats,
        texture_pack_name=pack_name,
        texture_pack_path=str(data.get("texture_pack_path", "") or "").strip(),
    )


def register_custom_theme(theme: ThemeDef) -> None:
    key = theme.name.strip().lower()
    if key in BUILTIN_THEME_NAMES:
        raise ValueError(f"Cannot overwrite built-in theme '{key}'.")
    CUSTOM_THEMES[key] = theme


def delete_custom_theme(name: str) -> bool:
    return CUSTOM_THEMES.pop(name.strip().lower(), None) is not None


def list_all_theme_names(include_mixed: bool = True) -> list[str]:
    names = list(THEME_DEFS.keys()) + sorted(CUSTOM_THEMES.keys())
    if include_mixed:
        names.append("mixed")
    return names


def custom_themes_path() -> Path:
    import os
    import sys
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "doomforge" / "custom_themes.json"


def load_custom_themes(path: Path | None = None) -> dict[str, ThemeDef]:
    target = path if path is not None else custom_themes_path()
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for key, payload in raw.items():
                if isinstance(payload, dict) and key.lower() not in BUILTIN_THEME_NAMES:
                    td = theme_from_dict({**payload, "name": key.lower()})
                    CUSTOM_THEMES[td.name] = td
    except Exception:
        pass
    return dict(CUSTOM_THEMES)


def save_custom_themes(path: Path | None = None) -> None:
    target = path if path is not None else custom_themes_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {k: theme_to_dict(v) for k, v in sorted(CUSTOM_THEMES.items())}
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# Collect all textures and flats referenced by themes & universal catalogs for verification
def get_all_theme_textures(include_external: bool = False) -> set[str]:
    names: set[str] = {
        EXIT_SIGN_TEX,
        *KEY_DOOR_TRIM.values(),
        *KEY_DOOR_BEACON_TEX.values(),
        "DOORTRAK",
        "LITE3",
        "LITE5",
        *UNIVERSAL_WALL_TEXTURES,
        *UNIVERSAL_DOOR_TEXTURES,
        *UNIVERSAL_SWITCH_TEXTURES,
        *UNIVERSAL_STEP_TEXTURES,
    }
    for t in _all_theme_defs():
        ext = set(t.external_textures) if not include_external else set()
        t_names = {
            *t.wall_primary,
            *t.wall_secondary,
            *t.corridor_wall,
            t.pillar_tex,
            t.support_tex,
            t.trim_upper,
            t.trim_lower,
            t.step_tex,
            *t.door_tex,
            t.exit_door_tex,
            t.door_track_tex,
            t.switch_exit,
            t.switch_decor,
            t.outdoor_wall,
            t.lift_tex,
            t.bar_tex,
            t.console_tex,
        }
        if include_external:
            t_names.update(t.external_textures)
        names.update(t_names - ext)
    return names


def get_all_theme_flats(include_external: bool = False) -> set[str]:
    names: set[str] = {
        SKY_FLAT,
        "STEP1",
        "STEP2",
        *UNIVERSAL_FLOOR_FLATS,
        *UNIVERSAL_CEIL_FLATS,
        *UNIVERSAL_HAZARD_FLATS,
    }
    for t in _all_theme_defs():
        ext = set(t.external_flats) if not include_external else set()
        t_names = {
            *t.floor_primary,
            *t.floor_secondary,
            *t.corridor_floor,
            *t.ceil_primary,
            *t.ceil_secondary,
            *t.corridor_ceil,
            t.light_flat,
            t.pedestal_floor,
            t.outdoor_floor,
            t.hazard_flat,
            t.lift_floor,
            t.teleporter_flat,
        }
        if include_external:
            t_names.update(t.external_flats)
        names.update(t_names - ext)
    return names


def resolve_room_theme(theme_setting: str, zone: int, max_zone: int) -> str:
    """Resolve effective theme name for a room (handles progressive 'mixed')."""
    if theme_setting != "mixed":
        return theme_setting
    progression = ("techbase", "industrial", "fortress", "hell")
    if max_zone <= 0:
        return "techbase"
    idx = min(len(progression) - 1, int(round(zone / max_zone * (len(progression) - 1))))
    return progression[idx]


def get_theme(name: str) -> ThemeDef:
    key = name.strip().lower() if name else "techbase"
    if key in CUSTOM_THEMES:
        return CUSTOM_THEMES[key]
    return THEME_DEFS.get(key, THEME_DEFS["techbase"])
