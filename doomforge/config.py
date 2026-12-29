"""Configuration model, enums, curated presets, and JSON serialization."""

from __future__ import annotations

import copy
import json
import random
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

GAMES: tuple[str, ...] = ("doom2", "doom1")
GAME_LABELS: dict[str, str] = {
    "doom2": "Doom II (MAP01–MAP32)",
    "doom1": "Doom I (E1M1–E4M9)",
}
GAME_MODES: tuple[str, ...] = ("singleplayer", "coop", "deathmatch")
GAME_MODE_LABELS: dict[str, str] = {
    "singleplayer": "Single Player",
    "coop": "Co-op (4P)",
    "deathmatch": "Deathmatch Arena",
}
MAP_FORMATS: tuple[str, ...] = ("vanilla", "boom", "mbf21", "udmf")
MAP_FORMAT_LABELS: dict[str, str] = {
    "vanilla": "Vanilla / Limit-Removing",
    "boom": "Boom (complevel 9)",
    "mbf21": "MBF21 (complevel 21)",
    "udmf": "UDMF (GZDoom 3D/Slopes/Color)",
}

MUTATORS: tuple[str, ...] = ("standard", "pistol_start", "tyson", "speedrun", "survival", "slaughter")
MUTATOR_LABELS: dict[str, str] = {
    "standard": "Standard",
    "pistol_start": "Pistol-Start (Balanced)",
    "tyson": "Tyson (Melee / Berserk)",
    "speedrun": "Speedrun (Fast / High-DPS)",
    "survival": "Low-Ammo Survival",
    "slaughter": "Slaughter Escalation",
}

MAP_SIZES: tuple[str, ...] = ("tiny", "small", "medium", "large", "huge")
SIZE_LABELS: dict[str, str] = {
    "tiny": "Tiny (7 rooms)",
    "small": "Small (12 rooms)",
    "medium": "Medium (18 rooms)",
    "large": "Large (26 rooms)",
    "huge": "Huge (36 rooms)",
}
SIZE_ROOM_COUNTS: dict[str, int] = {
    "tiny": 7,
    "small": 12,
    "medium": 18,
    "large": 26,
    "huge": 36,
}

THEMES: tuple[str, ...] = ("techbase", "industrial", "fortress", "hell", "mixed")
THEME_LABELS: dict[str, str] = {
    "techbase": "Techbase",
    "industrial": "Industrial",
    "fortress": "Fortress",
    "hell": "Hell",
    "mixed": "Mixed (Progressive)",
}

LAYOUT_STYLES: tuple[str, ...] = (
    "dungeon",
    "tech_complex",
    "arena_hub",
    "labyrinth",
    "open_courtyard",
    "grand_courtyard",
    "concentric_citadel",
    "cross_bridge_fortress",
    "dense_compound",
    "hub_quest",
)
LAYOUT_LABELS: dict[str, str] = {
    "dungeon": "Dungeon",
    "tech_complex": "Tech Complex",
    "arena_hub": "Arena Hub",
    "labyrinth": "Labyrinth",
    "open_courtyard": "Open Courtyard",
    "grand_courtyard": "Grand Courtyard",
    "concentric_citadel": "Concentric Citadel",
    "cross_bridge_fortress": "Cross-Bridge Fortress",
    "dense_compound": "Dense Compound",
    "hub_quest": "Hub Quest (Non-Linear)",
}

CORRIDOR_WIDTHS: tuple[int, ...] = (64, 128, 192)
ROOM_DETAILS: tuple[str, ...] = ("minimal", "balanced", "rich")
VERTICALITIES: tuple[str, ...] = ("flat", "low", "medium", "high")
DOOR_FREQUENCIES: tuple[str, ...] = ("none", "low", "medium", "high")
LIGHTING_MOODS: tuple[str, ...] = ("bright", "balanced", "moody", "dark")
MONSTER_DENSITIES: tuple[str, ...] = ("none", "low", "medium", "high", "slaughter")
MONSTER_TIERS: tuple[str, ...] = ("low", "balanced", "heavy", "boss")
AMMO_BALANCES: tuple[str, ...] = ("scarce", "standard", "generous")
HEALTH_BALANCES: tuple[str, ...] = ("scarce", "standard", "generous")
DECORATION_DENSITIES: tuple[str, ...] = ("none", "low", "medium", "high")

HAZARD_TYPES: tuple[str, ...] = ("nukage", "lava", "blood", "none")

# Map size index for scaling monster/weapon progression
DIFFICULTY_CURVE: dict[str, float] = {
    "none": 0.0,
    "low": 0.55,
    "medium": 1.0,
    "high": 1.55,
    "slaughter": 2.45,
}

LIGHT_MOOD_OFFSETS: dict[str, tuple[int, int]] = {
    # (base_light, outdoor_light)
    "bright": (184, 232),
    "balanced": (152, 216),
    "moody": (128, 192),
    "dark": (104, 160),
}

VERTICALITY_STEPS: dict[str, int] = {
    # max height delta between rooms (in multiples of 16)
    "flat": 0,
    "low": 16,
    "medium": 32,
    "high": 64,
}


def random_seed() -> int:
    """Return a clean random 31-bit integer seed."""
    return random.SystemRandom().randint(1, 2_147_483_646)


def parse_seed(value: str | int) -> int:
    """Parse an integer or string seed deterministically into a positive int."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return abs(value) % 2_147_483_647 or 1
    text = str(value).strip()
    if not text:
        return random_seed()
    try:
        return abs(int(text)) % 2_147_483_647 or 1
    except ValueError:
        # Deterministic string hash (avoid Python's salted hash())
        h = 2166136261
        for ch in text.encode("utf-8"):
            h ^= ch
            h = (h * 16777619) & 0xFFFFFFFF
        return (h % 2_147_483_646) + 1


PROTECTED_ROOM_ROLES: frozenset[str] = frozenset({"start", "exit", "key_shrine", "secret"})
EDITABLE_ROOM_ROLES: tuple[str, ...] = (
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
    "overlook_hall",
    "boss_arena",
    "grand_plaza",
    "concentric_ring",
    "cross_bridge_hall",
    "watchtower_court",
    "flared_bastion",
    "causeway_nave",
    "cavern",
    "rotunda",
    "balcony_court",
)


def compatible_roles_for_room(width_cells: int, height_cells: int) -> list[str]:
    """Return editable room archetypes whose geometry fits cleanly in the room."""
    roles = ["standard"]
    if width_cells >= 12 and height_cells >= 12:
        roles.extend(["pillar_hall", "octagon", "computer_lab"])
    if width_cells >= 14 and height_cells >= 14:
        roles.extend(["courtyard", "hazard_chamber", "spiral_tower", "nukage_bridge", "overlook_hall", "cavern"])
    if width_cells >= 16 and height_cells >= 16:
        roles.extend(["arena", "tiered_arena", "boss_arena", "rotunda"])
    if (width_cells >= 18 and height_cells >= 16) or (width_cells >= 16 and height_cells >= 18):
        roles.append("causeway_nave")
    if width_cells >= 18 and height_cells >= 18:
        roles.extend(["flared_bastion", "balcony_court"])
    if width_cells >= 20 and height_cells >= 20:
        roles.append("watchtower_court")
    if width_cells >= 22 and height_cells >= 22:
        roles.append("cross_bridge_hall")
    if width_cells >= 24 and height_cells >= 24:
        roles.extend(["grand_plaza", "concentric_ring"])
    return roles


def _snap_16(value: int, lo: int, hi: int) -> int:
    snapped = int(round(value / 16.0)) * 16
    return max(lo, min(hi, snapped))


EDGE_DOOR_MODES: tuple[str, ...] = ("auto", "open", "door", "double_door")
EDGE_KEY_LOCKS: tuple[str, ...] = ("auto", "none", "blue", "yellow", "red")
EDGE_LIFT_MODES: tuple[str, ...] = ("auto", "force_lift", "force_stairs")
EDGE_BAR_MODES: tuple[str, ...] = ("auto", "force_bar", "no_bar")


def canonical_edge_key(a: int, b: int) -> str:
    """Return canonical undirected edge key 'lo-hi'."""
    ia, ib = int(a), int(b)
    return f"{ia}-{ib}" if ia <= ib else f"{ib}-{ia}"


@dataclass
class EdgeOverride:
    """Per-corridor designer override for doors, key locks, lifts/stairs, and security bars."""

    room_a: int
    room_b: int
    door_mode: str = "auto"
    key_lock: str = "auto"
    lift_mode: str = "auto"
    switch_bar: str = "auto"

    @property
    def edge_key(self) -> str:
        return canonical_edge_key(self.room_a, self.room_b)

    def normalize(self) -> "EdgeOverride":
        ia, ib = int(self.room_a), int(self.room_b)
        self.room_a, self.room_b = (ia, ib) if ia <= ib else (ib, ia)
        self.door_mode = self.door_mode if self.door_mode in EDGE_DOOR_MODES else "auto"
        self.key_lock = self.key_lock if self.key_lock in EDGE_KEY_LOCKS else "auto"
        self.lift_mode = self.lift_mode if self.lift_mode in EDGE_LIFT_MODES else "auto"
        self.switch_bar = self.switch_bar if self.switch_bar in EDGE_BAR_MODES else "auto"
        return self

    def is_default(self) -> bool:
        return (
            self.door_mode == "auto"
            and self.key_lock == "auto"
            and self.lift_mode == "auto"
            and self.switch_bar == "auto"
        )

    def copy(self) -> "EdgeOverride":
        return EdgeOverride(**asdict(self))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], edge_key: str | None = None) -> "EdgeOverride":
        ra = data.get("room_a")
        rb = data.get("room_b")
        if (ra is None or rb is None) and edge_key and "-" in edge_key:
            pa, pb = edge_key.split("-", 1)
            ra, rb = int(pa), int(pb)
        return cls(
            room_a=int(ra or 0),
            room_b=int(rb or 0),
            door_mode=str(data.get("door_mode", "auto")),
            key_lock=str(data.get("key_lock", "auto")),
            lift_mode=str(data.get("lift_mode", "auto")),
            switch_bar=str(data.get("switch_bar", "auto")),
        ).normalize()


@dataclass
class RoomOverride:
    """Per-room designer override and pin state."""

    room_id: int
    pinned: bool = False
    role: str | None = None
    theme_name: str | None = None
    floor_h: int | None = None
    ceil_delta: int | None = None
    light: int | None = None
    monster_scale: float = 1.0
    is_outdoor: bool | None = None
    has_pillars: bool | None = None
    is_octagon: bool | None = None
    custom_name: str | None = None
    prefab_name: str | None = None
    gx0: int | None = None
    gy0: int | None = None
    width_cells: int | None = None
    height_cells: int | None = None

    def normalize(self) -> "RoomOverride":
        self.room_id = int(self.room_id)
        self.pinned = bool(self.pinned)
        if self.role is not None:
            r = str(self.role).strip()
            self.role = r if r in EDITABLE_ROOM_ROLES else None
        if self.theme_name is not None:
            t = str(self.theme_name).strip().lower()
            self.theme_name = t if t else None
        if self.floor_h is not None:
            self.floor_h = _snap_16(int(self.floor_h), -96, 160)
        if self.ceil_delta is not None:
            self.ceil_delta = _snap_16(int(self.ceil_delta), 128, 256)
        if self.light is not None:
            self.light = max(80, min(248, int(self.light)))
        self.monster_scale = max(0.0, min(2.5, round(float(self.monster_scale), 2)))
        if self.custom_name is not None:
            cleaned = str(self.custom_name).strip()
            self.custom_name = cleaned if cleaned else None
        if self.prefab_name is not None:
            pf = str(self.prefab_name).strip().lower()
            self.prefab_name = pf if pf else None
        if self.gx0 is not None:
            self.gx0 = (int(self.gx0) // 2) * 2
        if self.gy0 is not None:
            self.gy0 = (int(self.gy0) // 2) * 2
        if self.width_cells is not None:
            w = max(8, min(30, int(self.width_cells)))
            self.width_cells = (w // 2) * 2
        if self.height_cells is not None:
            h = max(8, min(30, int(self.height_cells)))
            self.height_cells = (h // 2) * 2
        return self

    def copy(self) -> "RoomOverride":
        return RoomOverride(**asdict(self))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], room_id: int | None = None) -> "RoomOverride":
        valid_names = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in valid_names}
        if room_id is not None:
            filtered["room_id"] = int(room_id)
        return cls(**filtered).normalize()


def _default_campaign_settings() -> Any:
    from .campaign import CampaignSettings
    return CampaignSettings()


@dataclass
class MapConfig:
    """All customizable parameters controlling DoomForge generation."""

    # General & Layout
    game: str = "doom2"
    map_count: int = 1
    seed: int = 1337
    variation_seed: int = 0
    episode: int = 1
    wad_title: str = "DoomForge Generated WAD"
    size: str = "medium"
    theme: str = "techbase"
    layout: str = "tech_complex"
    loop_factor: float = 0.25
    corridor_width: int = 128

    # Architecture
    room_detail: str = "balanced"
    verticality: str = "medium"
    door_frequency: str = "medium"
    lighting: str = "balanced"
    include_outdoor: bool = True
    include_hazards: bool = True
    include_windows: bool = True
    include_pillars: bool = True
    include_octagons: bool = True
    include_lifts: bool = True
    include_teleporters: bool = True
    include_traps: bool = True
    include_switch_bars: bool = True
    include_setpieces: bool = True
    include_dynamic_lights: bool = True
    include_bridges: bool = True
    include_crushers: bool = True
    include_parapets: bool = True
    include_sound_blocking: bool = True
    include_shaped_rooms: bool = True
    include_boss_arena: bool = True
    include_secret_exits: bool = True
    include_walkover_traps: bool = True
    include_remote_switches: bool = True
    include_caverns: bool = True
    include_rotundas: bool = True
    include_balconies: bool = True
    decoration_density: str = "medium"

    # Progression & Combat
    game_mode: str = "singleplayer"
    map_format: str = "vanilla"
    mutator: str = "standard"
    include_boom_conveyors: bool = True
    include_boom_translucent: bool = True
    include_boom_silent_tp: bool = True
    include_boom_voodoo: bool = True
    include_udmf_3d_floors: bool = True
    include_udmf_slopes: bool = True
    include_udmf_colored_lights: bool = True
    include_udmf_dynamic_lights: bool = True
    include_udmf_overpasses: bool = True
    include_oneway_shortcuts: bool = False
    include_multi_switches: bool = False
    include_key_door_framing: bool = False
    include_monster_cages: bool = False
    include_vignettes: bool = False
    include_teleport_waves: bool = False
    include_udmf_water_pools: bool = True
    bundle_title_graphics: bool = False
    bundle_skies: bool = False
    bundle_dehacked: bool = False
    bundle_music: bool = False
    bundle_external_textures: bool = True
    key_count: int = 2
    secret_count: int = 2
    monster_density: str = "medium"
    monster_tier: str = "balanced"
    ammo_balance: str = "standard"
    health_balance: str = "standard"
    include_barrels: bool = True
    include_coop_starts: bool = True
    include_dm_starts: bool = False
    progressive_difficulty: bool = True
    allow_cyber_spider: bool = False

    # Interactive Designer, Blueprint Edits, Custom Themes, Prefabs & Campaign
    room_overrides: dict[int, RoomOverride] = field(default_factory=dict)
    edge_overrides: dict[str, EdgeOverride] = field(default_factory=dict)
    custom_rooms: list[dict[str, Any]] = field(default_factory=list)
    deleted_room_ids: list[int] = field(default_factory=list)
    custom_edges: list[str] = field(default_factory=list)
    deleted_edges: list[str] = field(default_factory=list)
    custom_things: list[dict[str, Any]] = field(default_factory=list)
    deleted_things: list[dict[str, int]] = field(default_factory=list)
    extra_map_overrides: dict[int, dict[str, Any]] = field(default_factory=dict)
    custom_themes: dict[str, dict[str, Any]] = field(default_factory=dict)
    enabled_prefabs: list[str] = field(default_factory=list)
    custom_prefabs: dict[str, dict[str, Any]] = field(default_factory=dict)
    campaign: Any = field(default_factory=_default_campaign_settings)

    def _ensure_extra_bucket(self, map_index: int) -> dict[str, Any]:
        bucket = self.extra_map_overrides.setdefault(
            map_index,
            {
                "rooms": {},
                "edges": {},
                "custom_rooms": [],
                "deleted_room_ids": [],
                "custom_edges": [],
                "deleted_edges": [],
                "custom_things": [],
                "deleted_things": [],
            },
        )
        bucket.setdefault("rooms", {})
        bucket.setdefault("edges", {})
        bucket.setdefault("custom_rooms", [])
        bucket.setdefault("deleted_room_ids", [])
        bucket.setdefault("custom_edges", [])
        bucket.setdefault("deleted_edges", [])
        bucket.setdefault("custom_things", [])
        bucket.setdefault("deleted_things", [])
        return bucket

    def get_room_overrides(self, map_index: int = 0) -> dict[int, RoomOverride]:
        if map_index == 0:
            return self.room_overrides
        bucket = self.extra_map_overrides.get(map_index)
        if not isinstance(bucket, dict):
            return {}
        return bucket.get("rooms", {})

    def get_edge_overrides(self, map_index: int = 0) -> dict[str, EdgeOverride]:
        if map_index == 0:
            return self.edge_overrides
        bucket = self.extra_map_overrides.get(map_index)
        if not isinstance(bucket, dict):
            return {}
        return bucket.get("edges", {})

    def get_blueprint_edits(self, map_index: int = 0) -> dict[str, Any]:
        if map_index == 0:
            return {
                "custom_rooms": copy.deepcopy(self.custom_rooms),
                "deleted_room_ids": list(self.deleted_room_ids),
                "custom_edges": list(self.custom_edges),
                "deleted_edges": list(self.deleted_edges),
                "custom_things": copy.deepcopy(self.custom_things),
                "deleted_things": copy.deepcopy(self.deleted_things),
            }
        bucket = self.extra_map_overrides.get(map_index)
        if not isinstance(bucket, dict):
            return {
                "custom_rooms": [], "deleted_room_ids": [], "custom_edges": [], "deleted_edges": [],
                "custom_things": [], "deleted_things": [],
            }
        return {
            "custom_rooms": copy.deepcopy(bucket.get("custom_rooms", [])),
            "deleted_room_ids": list(bucket.get("deleted_room_ids", [])),
            "custom_edges": list(bucket.get("custom_edges", [])),
            "deleted_edges": list(bucket.get("deleted_edges", [])),
            "custom_things": copy.deepcopy(bucket.get("custom_things", [])),
            "deleted_things": copy.deepcopy(bucket.get("deleted_things", [])),
        }

    def add_custom_room(
        self,
        map_index: int,
        gx0: int,
        gy0: int,
        width_cells: int = 12,
        height_cells: int = 12,
        name: str | None = None,
        role: str = "standard",
        room_id: int | None = None,
    ) -> dict[str, Any]:
        w = (max(8, min(30, int(width_cells))) // 2) * 2
        h = (max(8, min(30, int(height_cells))) // 2) * 2
        x0 = (int(gx0) // 2) * 2
        y0 = (int(gy0) // 2) * 2
        clean_role = role if role in EDITABLE_ROOM_ROLES else "standard"
        if map_index == 0:
            c_list = self.custom_rooms
        else:
            c_list = self._ensure_extra_bucket(map_index)["custom_rooms"]
        used_custom = {int(cr.get("room_id", -1)) for cr in c_list}
        rid = int(room_id) if (room_id is not None and int(room_id) not in used_custom) else max([100, *used_custom]) + 1
        entry = {
            "room_id": rid,
            "gx0": x0,
            "gy0": y0,
            "width_cells": w,
            "height_cells": h,
            "name": (str(name).strip() if name else f"Custom Room {len(c_list) + 1}"),
            "role": clean_role,
        }
        c_list.append(entry)
        return copy.deepcopy(entry)

    def delete_room(self, map_index: int, room_id: int) -> None:
        rid = int(room_id)
        if map_index == 0:
            c_list = self.custom_rooms
            del_list = self.deleted_room_ids
            r_map = self.room_overrides
        else:
            bucket = self._ensure_extra_bucket(map_index)
            c_list = bucket["custom_rooms"]
            del_list = bucket["deleted_room_ids"]
            r_map = bucket["rooms"]
        rem = [cr for cr in c_list if int(cr.get("room_id", -1)) != rid]
        if len(rem) != len(c_list):
            c_list[:] = rem
        elif rid not in del_list:
            del_list.append(rid)
        r_map.pop(rid, None)

    def add_custom_thing(
        self,
        map_index: int,
        x: int,
        y: int,
        type_id: int,
        angle: int = 0,
        flags: int = 7,
        thing_id: int | None = None,
    ) -> dict[str, Any]:
        c_list = self.custom_things if map_index == 0 else self._ensure_extra_bucket(map_index)["custom_things"]
        used = {int(t.get("id", -1)) for t in c_list}
        nid = int(thing_id) if (thing_id is not None and int(thing_id) not in used) else max([1000, *used]) + 1
        entry = {
            "id": nid,
            "x": int(x),
            "y": int(y),
            "angle": int(angle) % 360,
            "type_id": int(type_id),
            "flags": int(flags),
        }
        c_list.append(entry)
        return copy.deepcopy(entry)

    def move_custom_thing(self, map_index: int, thing_id: int, x: int, y: int) -> bool:
        c_list = self.custom_things if map_index == 0 else self._ensure_extra_bucket(map_index)["custom_things"]
        for entry in c_list:
            if int(entry.get("id", -1)) == int(thing_id):
                entry["x"] = int(x)
                entry["y"] = int(y)
                return True
        return False

    def delete_thing_at(self, map_index: int, x: int, y: int, type_id: int, tol: int = 16) -> bool:
        if int(type_id) in (1, 14, 5, 6, 13, 38, 39, 40):
            return False
        if map_index == 0:
            c_list = self.custom_things
            d_list = self.deleted_things
        else:
            bucket = self._ensure_extra_bucket(map_index)
            c_list = bucket["custom_things"]
            d_list = bucket["deleted_things"]
        for idx, entry in enumerate(c_list):
            if int(entry.get("type_id", -1)) == int(type_id) and abs(int(entry.get("x", 0)) - int(x)) <= tol and abs(int(entry.get("y", 0)) - int(y)) <= tol:
                c_list.pop(idx)
                return True
        rec = {"x": int(x), "y": int(y), "type_id": int(type_id)}
        if rec not in d_list:
            d_list.append(rec)
        return True

    def toggle_custom_edge(
        self,
        map_index: int,
        room_a: int,
        room_b: int,
        *,
        currently_connected: bool = False,
    ) -> str:
        ek = canonical_edge_key(room_a, room_b)
        if map_index == 0:
            c_edges = self.custom_edges
            d_edges = self.deleted_edges
        else:
            bucket = self._ensure_extra_bucket(map_index)
            c_edges = bucket["custom_edges"]
            d_edges = bucket["deleted_edges"]
        if currently_connected:
            if ek in c_edges:
                c_edges.remove(ek)
                return "removed_custom"
            if ek not in d_edges:
                d_edges.append(ek)
            return "deleted"
        if ek in d_edges:
            d_edges.remove(ek)
            return "restored"
        if ek not in c_edges:
            c_edges.append(ek)
            return "added"
        c_edges.remove(ek)
        return "removed_custom"

    def clear_blueprint_edits(self, map_index: int = 0) -> None:
        if map_index == 0:
            self.custom_rooms.clear()
            self.deleted_room_ids.clear()
            self.custom_edges.clear()
            self.deleted_edges.clear()
            self.custom_things.clear()
            self.deleted_things.clear()
            for ov in self.room_overrides.values():
                ov.gx0 = None
                ov.gy0 = None
                ov.width_cells = None
                ov.height_cells = None
        else:
            bucket = self.extra_map_overrides.get(map_index)
            if isinstance(bucket, dict):
                bucket["custom_rooms"] = []
                bucket["deleted_room_ids"] = []
                bucket["custom_edges"] = []
                bucket["deleted_edges"] = []
                bucket["custom_things"] = []
                bucket["deleted_things"] = []
                for ov in bucket.get("rooms", {}).values():
                    ov.gx0 = None
                    ov.gy0 = None
                    ov.width_cells = None
                    ov.height_cells = None

    def set_room_override(self, map_index: int, ov: RoomOverride) -> None:
        if map_index == 0:
            self.room_overrides[ov.room_id] = ov
        else:
            self._ensure_extra_bucket(map_index)["rooms"][ov.room_id] = ov

    def remove_room_override(self, map_index: int, room_id: int) -> None:
        if map_index == 0:
            self.room_overrides.pop(room_id, None)
        else:
            bucket = self.extra_map_overrides.get(map_index)
            if isinstance(bucket, dict):
                bucket.get("rooms", {}).pop(room_id, None)

    def set_edge_override(self, map_index: int, ov: EdgeOverride) -> None:
        ov.normalize()
        if map_index == 0:
            if ov.is_default():
                self.edge_overrides.pop(ov.edge_key, None)
            else:
                self.edge_overrides[ov.edge_key] = ov
        else:
            edges = self._ensure_extra_bucket(map_index)["edges"]
            if ov.is_default():
                edges.pop(ov.edge_key, None)
            else:
                edges[ov.edge_key] = ov

    def remove_edge_override(self, map_index: int, edge_key: str) -> None:
        if map_index == 0:
            self.edge_overrides.pop(edge_key, None)
        else:
            bucket = self.extra_map_overrides.get(map_index)
            if isinstance(bucket, dict):
                bucket.get("edges", {}).pop(edge_key, None)

    def clear_map_overrides(self, map_index: int | None = None) -> None:
        if map_index is None:
            self.room_overrides.clear()
            self.edge_overrides.clear()
            self.custom_rooms.clear()
            self.deleted_room_ids.clear()
            self.custom_edges.clear()
            self.deleted_edges.clear()
            self.custom_things.clear()
            self.deleted_things.clear()
            self.extra_map_overrides.clear()
        elif map_index == 0:
            self.room_overrides.clear()
            self.edge_overrides.clear()
            self.custom_rooms.clear()
            self.deleted_room_ids.clear()
            self.custom_edges.clear()
            self.deleted_edges.clear()
            self.custom_things.clear()
            self.deleted_things.clear()
        else:
            self.extra_map_overrides.pop(map_index, None)

    def validate(self) -> "MapConfig":
        """Normalize and validate all fields, raising ValueError on fatal issues."""
        from .campaign import CampaignSettings
        from .themes import CUSTOM_THEMES

        if self.game not in GAMES:
            raise ValueError(f"Unsupported game '{self.game}'. Expected one of {GAMES}.")
        if self.game_mode not in GAME_MODES:
            self.game_mode = "singleplayer"
        if self.map_format not in MAP_FORMATS:
            self.map_format = "vanilla"
        self.map_count = int(self.map_count)
        max_maps = 32 if self.game == "doom2" else 9
        if not 1 <= self.map_count <= max_maps:
            raise ValueError(f"map_count must be between 1 and {max_maps} for {self.game}.")
        self.episode = max(1, min(4, int(self.episode)))
        self.seed = parse_seed(self.seed)
        self.variation_seed = max(0, int(self.variation_seed))
        if self.size not in MAP_SIZES:
            raise ValueError(f"Unsupported size '{self.size}'. Expected one of {MAP_SIZES}.")
        self.theme = str(self.theme).strip().lower()
        allowed_themes = set(THEMES) | set(CUSTOM_THEMES.keys()) | {k.lower() for k in self.custom_themes.keys()}
        if self.theme not in allowed_themes:
            raise ValueError(f"Unsupported theme '{self.theme}'. Expected one of {sorted(allowed_themes)}.")
        if self.layout not in LAYOUT_STYLES:
            raise ValueError(f"Unsupported layout '{self.layout}'. Expected one of {LAYOUT_STYLES}.")
        self.loop_factor = max(0.0, min(1.0, float(self.loop_factor)))
        if int(self.corridor_width) not in CORRIDOR_WIDTHS:
            raise ValueError(f"corridor_width must be one of {CORRIDOR_WIDTHS}.")
        self.corridor_width = int(self.corridor_width)
        if self.room_detail not in ROOM_DETAILS:
            raise ValueError(f"Unsupported room_detail '{self.room_detail}'.")
        if self.verticality not in VERTICALITIES:
            raise ValueError(f"Unsupported verticality '{self.verticality}'.")
        if self.door_frequency not in DOOR_FREQUENCIES:
            raise ValueError(f"Unsupported door_frequency '{self.door_frequency}'.")
        if self.lighting not in LIGHTING_MOODS:
            raise ValueError(f"Unsupported lighting '{self.lighting}'.")
        if self.decoration_density not in DECORATION_DENSITIES:
            raise ValueError(f"Unsupported decoration_density '{self.decoration_density}'.")
        self.key_count = max(0, min(3, int(self.key_count)))
        self.secret_count = max(0, min(5, int(self.secret_count)))
        if self.monster_density not in MONSTER_DENSITIES:
            raise ValueError(f"Unsupported monster_density '{self.monster_density}'.")
        if self.monster_tier not in MONSTER_TIERS:
            raise ValueError(f"Unsupported monster_tier '{self.monster_tier}'.")
        if self.ammo_balance not in AMMO_BALANCES:
            raise ValueError(f"Unsupported ammo_balance '{self.ammo_balance}'.")
        if self.health_balance not in HEALTH_BALANCES:
            raise ValueError(f"Unsupported health_balance '{self.health_balance}'.")
        self.wad_title = str(self.wad_title or "DoomForge Generated WAD").strip()
        self.include_dynamic_lights = bool(self.include_dynamic_lights)
        self.include_bridges = bool(self.include_bridges)
        self.include_crushers = bool(self.include_crushers)
        self.include_parapets = bool(self.include_parapets)
        self.include_sound_blocking = bool(self.include_sound_blocking)
        self.include_shaped_rooms = bool(self.include_shaped_rooms)
        self.include_boss_arena = bool(self.include_boss_arena)
        self.include_secret_exits = bool(self.include_secret_exits)
        self.include_walkover_traps = bool(self.include_walkover_traps)
        self.include_remote_switches = bool(self.include_remote_switches)
        self.include_caverns = bool(self.include_caverns)
        self.include_rotundas = bool(self.include_rotundas)
        self.include_balconies = bool(self.include_balconies)
        self.include_boom_conveyors = bool(self.include_boom_conveyors)
        self.include_boom_translucent = bool(self.include_boom_translucent)
        self.include_boom_silent_tp = bool(self.include_boom_silent_tp)
        self.include_boom_voodoo = bool(self.include_boom_voodoo)
        self.include_udmf_dynamic_lights = bool(self.include_udmf_dynamic_lights)
        self.include_udmf_overpasses = bool(self.include_udmf_overpasses)
        self.include_oneway_shortcuts = bool(self.include_oneway_shortcuts)
        self.include_multi_switches = bool(self.include_multi_switches)
        self.include_key_door_framing = bool(self.include_key_door_framing)
        self.include_monster_cages = bool(self.include_monster_cages)
        self.include_vignettes = bool(self.include_vignettes)
        self.include_teleport_waves = bool(self.include_teleport_waves)
        self.include_udmf_water_pools = bool(self.include_udmf_water_pools)
        self.bundle_title_graphics = bool(self.bundle_title_graphics)
        self.bundle_music = bool(self.bundle_music)
        self.bundle_external_textures = bool(self.bundle_external_textures)
        if self.game_mode == "deathmatch":
            self.include_dm_starts = True
        elif self.game_mode == "coop":
            self.include_coop_starts = True

        # Normalize map-0 room overrides (accept string keys from JSON cleanly)
        norm_ov: dict[int, RoomOverride] = {}
        for rk, rv in (self.room_overrides or {}).items():
            rid = int(rk)
            if isinstance(rv, RoomOverride):
                norm_ov[rid] = rv.copy().normalize()
                norm_ov[rid].room_id = rid
            elif isinstance(rv, dict):
                norm_ov[rid] = RoomOverride.from_dict(rv, room_id=rid)
        self.room_overrides = norm_ov

        # Normalize map-0 edge overrides
        norm_eov: dict[str, EdgeOverride] = {}
        for ek, ev in (self.edge_overrides or {}).items():
            if isinstance(ev, EdgeOverride):
                cp = ev.copy().normalize()
                if not cp.is_default():
                    norm_eov[cp.edge_key] = cp
            elif isinstance(ev, dict):
                cp = EdgeOverride.from_dict(ev, edge_key=str(ek))
                if not cp.is_default():
                    norm_eov[cp.edge_key] = cp
        self.edge_overrides = norm_eov

        def _norm_custom_rooms(raw_list: Any) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for idx_cr, cr in enumerate(raw_list or []):
                if not isinstance(cr, dict):
                    continue
                rid = int(cr.get("room_id", 101 + idx_cr))
                w = (max(8, min(30, int(cr.get("width_cells", 12)))) // 2) * 2
                h = (max(8, min(30, int(cr.get("height_cells", 12)))) // 2) * 2
                role = str(cr.get("role", "standard")).strip()
                if role not in EDITABLE_ROOM_ROLES:
                    role = "standard"
                out.append({
                    "room_id": rid,
                    "gx0": (int(cr.get("gx0", 0)) // 2) * 2,
                    "gy0": (int(cr.get("gy0", 0)) // 2) * 2,
                    "width_cells": w,
                    "height_cells": h,
                    "name": str(cr.get("name") or f"Custom Room {idx_cr + 1}").strip(),
                    "role": role,
                })
            return out

        def _norm_edge_list(raw_list: Any) -> list[str]:
            seen: list[str] = []
            for item in raw_list or []:
                s = str(item).strip()
                if "-" not in s:
                    continue
                pa, pb = s.split("-", 1)
                try:
                    ek = canonical_edge_key(int(pa), int(pb))
                except ValueError:
                    continue
                if ek not in seen:
                    seen.append(ek)
            return seen

        self.custom_rooms = _norm_custom_rooms(self.custom_rooms)
        self.deleted_room_ids = list(dict.fromkeys(int(x) for x in (self.deleted_room_ids or [])))
        self.custom_edges = _norm_edge_list(self.custom_edges)
        self.deleted_edges = _norm_edge_list(self.deleted_edges)

        def _norm_custom_things(raw_list: Any) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            seen_ids: set[int] = set()
            for idx_ct, ct in enumerate(raw_list or []):
                if not isinstance(ct, dict):
                    continue
                try:
                    tid_raw = int(ct.get("id", 1001 + idx_ct))
                except (TypeError, ValueError):
                    tid_raw = 1001 + idx_ct
                while tid_raw in seen_ids:
                    tid_raw += 1
                seen_ids.add(tid_raw)
                try:
                    type_id = int(ct.get("type_id", 2011))
                    x = int(ct.get("x", 0))
                    y = int(ct.get("y", 0))
                    ang = int(ct.get("angle", 0)) % 360
                    flags = int(ct.get("flags", 7))
                except (TypeError, ValueError):
                    continue
                out.append({"id": tid_raw, "x": x, "y": y, "angle": ang, "type_id": type_id, "flags": flags})
            return out

        def _norm_deleted_things(raw_list: Any) -> list[dict[str, int]]:
            out: list[dict[str, int]] = []
            seen_dt: set[tuple[int, int, int]] = set()
            for dt in raw_list or []:
                if not isinstance(dt, dict):
                    continue
                try:
                    key = (int(dt["x"]), int(dt["y"]), int(dt["type_id"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if key not in seen_dt:
                    seen_dt.add(key)
                    out.append({"x": key[0], "y": key[1], "type_id": key[2]})
            return out

        self.custom_things = _norm_custom_things(self.custom_things)
        self.deleted_things = _norm_deleted_things(self.deleted_things)

        # Normalize extra_map_overrides (map_index > 0)
        norm_extra: dict[int, dict[str, Any]] = {}
        for mk, mv in (self.extra_map_overrides or {}).items():
            midx = int(mk)
            if midx <= 0 or not isinstance(mv, dict):
                continue
            r_map: dict[int, RoomOverride] = {}
            for rk, rv in (mv.get("rooms") or {}).items():
                rid = int(rk)
                if isinstance(rv, RoomOverride):
                    r_map[rid] = rv.copy().normalize()
                    r_map[rid].room_id = rid
                elif isinstance(rv, dict):
                    r_map[rid] = RoomOverride.from_dict(rv, room_id=rid)
            e_map: dict[str, EdgeOverride] = {}
            for ek, ev in (mv.get("edges") or {}).items():
                if isinstance(ev, EdgeOverride):
                    cp = ev.copy().normalize()
                    if not cp.is_default():
                        e_map[cp.edge_key] = cp
                elif isinstance(ev, dict):
                    cp = EdgeOverride.from_dict(ev, edge_key=str(ek))
                    if not cp.is_default():
                        e_map[cp.edge_key] = cp
            c_rooms = _norm_custom_rooms(mv.get("custom_rooms"))
            d_rooms = list(dict.fromkeys(int(x) for x in (mv.get("deleted_room_ids") or [])))
            c_edges = _norm_edge_list(mv.get("custom_edges"))
            d_edges = _norm_edge_list(mv.get("deleted_edges"))
            c_things = _norm_custom_things(mv.get("custom_things"))
            d_things = _norm_deleted_things(mv.get("deleted_things"))
            if r_map or e_map or c_rooms or d_rooms or c_edges or d_edges or c_things or d_things:
                norm_extra[midx] = {
                    "rooms": r_map,
                    "edges": e_map,
                    "custom_rooms": c_rooms,
                    "deleted_room_ids": d_rooms,
                    "custom_edges": c_edges,
                    "deleted_edges": d_edges,
                    "custom_things": c_things,
                    "deleted_things": d_things,
                }
        self.extra_map_overrides = norm_extra

        # Normalize embedded custom themes dict keys
        self.custom_themes = {
            str(k).strip().lower(): copy.deepcopy(v)
            for k, v in (self.custom_themes or {}).items()
            if isinstance(v, dict)
        }

        # Normalize prefabs
        self.enabled_prefabs = list(
            dict.fromkeys(str(p).strip().lower() for p in (self.enabled_prefabs or []) if str(p).strip())
        )
        self.custom_prefabs = {
            str(k).strip().lower(): copy.deepcopy(v)
            for k, v in (self.custom_prefabs or {}).items()
            if isinstance(v, dict)
        }

        # Normalize campaign settings
        if isinstance(self.campaign, CampaignSettings):
            self.campaign = self.campaign.copy().normalize(self.game, self.map_count)
        elif isinstance(self.campaign, dict):
            self.campaign = CampaignSettings.from_dict(self.campaign, game=self.game, map_count=self.map_count)
        else:
            self.campaign = CampaignSettings().normalize(self.game, self.map_count)
        return self

    def map_slot_name(self, map_index: int) -> str:
        """Return Doom lump slot name ('MAP01' or 'E1M1') for zero-based index."""
        idx = map_index + 1
        if self.game == "doom2":
            return f"MAP{idx:02d}"
        return f"E{self.episode}M{idx}"

    def copy(self) -> "MapConfig":
        from .campaign import CampaignSettings

        raw = {f.name: getattr(self, f.name) for f in fields(self)}
        raw["room_overrides"] = {k: v.copy() for k, v in self.room_overrides.items()}
        raw["edge_overrides"] = {k: v.copy() for k, v in self.edge_overrides.items()}
        raw["custom_rooms"] = copy.deepcopy(self.custom_rooms)
        raw["deleted_room_ids"] = list(self.deleted_room_ids)
        raw["custom_edges"] = list(self.custom_edges)
        raw["deleted_edges"] = list(self.deleted_edges)
        raw["custom_things"] = copy.deepcopy(self.custom_things)
        raw["deleted_things"] = copy.deepcopy(self.deleted_things)
        raw["extra_map_overrides"] = {
            mk: {
                "rooms": {rk: rv.copy() for rk, rv in mv.get("rooms", {}).items()},
                "edges": {ek: ev.copy() for ek, ev in mv.get("edges", {}).items()},
                "custom_rooms": copy.deepcopy(mv.get("custom_rooms", [])),
                "deleted_room_ids": list(mv.get("deleted_room_ids", [])),
                "custom_edges": list(mv.get("custom_edges", [])),
                "deleted_edges": list(mv.get("deleted_edges", [])),
                "custom_things": copy.deepcopy(mv.get("custom_things", [])),
                "deleted_things": copy.deepcopy(mv.get("deleted_things", [])),
            }
            for mk, mv in self.extra_map_overrides.items()
        }
        raw["custom_themes"] = copy.deepcopy(self.custom_themes)
        raw["enabled_prefabs"] = list(self.enabled_prefabs)
        raw["custom_prefabs"] = copy.deepcopy(self.custom_prefabs)
        raw["campaign"] = (
            self.campaign.copy()
            if isinstance(self.campaign, CampaignSettings)
            else CampaignSettings.from_dict(self.campaign or {}, game=self.game, map_count=self.map_count)
        )
        return MapConfig(**raw)

    def to_dict(self) -> dict[str, Any]:
        raw: dict[str, Any] = {}
        for f in fields(self):
            val = getattr(self, f.name)
            if f.name == "room_overrides":
                raw[f.name] = {str(k): v.to_dict() for k, v in sorted(self.room_overrides.items())}
            elif f.name == "edge_overrides":
                raw[f.name] = {k: v.to_dict() for k, v in sorted(self.edge_overrides.items())}
            elif f.name in ("custom_rooms", "custom_things", "deleted_things"):
                raw[f.name] = copy.deepcopy(val)
            elif f.name in ("deleted_room_ids", "custom_edges", "deleted_edges"):
                raw[f.name] = list(val)
            elif f.name == "extra_map_overrides":
                raw[f.name] = {
                    str(mk): {
                        "rooms": {str(rk): rv.to_dict() for rk, rv in sorted(mv.get("rooms", {}).items())},
                        "edges": {ek: ev.to_dict() for ek, ev in sorted(mv.get("edges", {}).items())},
                        "custom_rooms": copy.deepcopy(mv.get("custom_rooms", [])),
                        "deleted_room_ids": list(mv.get("deleted_room_ids", [])),
                        "custom_edges": list(mv.get("custom_edges", [])),
                        "deleted_edges": list(mv.get("deleted_edges", [])),
                        "custom_things": copy.deepcopy(mv.get("custom_things", [])),
                        "deleted_things": copy.deepcopy(mv.get("deleted_things", [])),
                    }
                    for mk, mv in sorted(self.extra_map_overrides.items())
                }
            elif f.name == "custom_themes":
                raw[f.name] = copy.deepcopy(self.custom_themes)
            elif f.name == "enabled_prefabs":
                raw[f.name] = list(self.enabled_prefabs)
            elif f.name == "custom_prefabs":
                raw[f.name] = copy.deepcopy(self.custom_prefabs)
            elif f.name == "campaign":
                raw[f.name] = self.campaign.to_dict() if hasattr(self.campaign, "to_dict") else copy.deepcopy(self.campaign)
            else:
                raw[f.name] = val
        return raw

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MapConfig":
        valid_names = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in valid_names}
        return cls(**filtered).validate()

    def save_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load_json(cls, path: str | Path) -> "MapConfig":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Preset file must contain a JSON object.")
        return cls.from_dict(raw)


PRESETS: dict[str, MapConfig] = {
    "Classic E1": MapConfig(
        game="doom1",
        map_count=1,
        episode=1,
        size="medium",
        theme="techbase",
        layout="tech_complex",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="balanced",
        verticality="medium",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="medium",
        key_count=2,
        secret_count=3,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Classic E1 Base",
    ),
    "Hell on Earth": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="hell",
        layout="dungeon",
        loop_factor=0.25,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="high",
        key_count=3,
        secret_count=3,
        monster_density="high",
        monster_tier="heavy",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=True,
        wad_title="Hell on Earth Citadel",
    ),
    "Fast Skirmish": MapConfig(
        game="doom2",
        map_count=1,
        size="tiny",
        theme="industrial",
        layout="arena_hub",
        loop_factor=0.50,
        corridor_width=128,
        room_detail="balanced",
        verticality="low",
        door_frequency="low",
        lighting="bright",
        include_outdoor=True,
        include_hazards=False,
        include_windows=False,
        include_pillars=True,
        include_octagons=True,
        include_switch_bars=False,
        decoration_density="low",
        key_count=1,
        secret_count=1,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="generous",
        health_balance="generous",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Fast Skirmish",
    ),
    "Sprawling Citadel": MapConfig(
        game="doom2",
        map_count=1,
        size="huge",
        theme="fortress",
        layout="labyrinth",
        loop_factor=0.30,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="high",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="high",
        key_count=3,
        secret_count=5,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Sprawling Citadel",
    ),
    "Slaughter Arena": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="hell",
        layout="open_courtyard",
        loop_factor=0.60,
        corridor_width=192,
        room_detail="balanced",
        verticality="medium",
        door_frequency="low",
        lighting="bright",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="low",
        key_count=2,
        secret_count=2,
        monster_density="slaughter",
        monster_tier="boss",
        ammo_balance="generous",
        health_balance="generous",
        include_barrels=True,
        allow_cyber_spider=True,
        wad_title="Slaughter Arena",
    ),
    "Architecture Tour": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="mixed",
        layout="tech_complex",
        loop_factor=0.45,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_traps=False,
        decoration_density="high",
        key_count=3,
        secret_count=4,
        monster_density="none",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=False,
        allow_cyber_spider=False,
        wad_title="Architecture Tour",
    ),
    "Grand Courtyard": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="fortress",
        layout="grand_courtyard",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="medium",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="medium",
        key_count=2,
        secret_count=3,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Grand Courtyard Keep",
    ),
    "Citadel Ring": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="hell",
        layout="concentric_citadel",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="medium",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="high",
        key_count=3,
        secret_count=3,
        monster_density="high",
        monster_tier="heavy",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Citadel Ring",
    ),
    "Cross-Bridge Keep": MapConfig(
        game="doom2",
        map_count=1,
        size="large",
        theme="industrial",
        layout="cross_bridge_fortress",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="medium",
        key_count=2,
        secret_count=3,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Cross-Bridge Keep",
    ),
    "Deathmatch Arena": MapConfig(
        game="doom2",
        game_mode="deathmatch",
        map_count=1,
        size="medium",
        theme="industrial",
        layout="cross_bridge_fortress",
        loop_factor=0.80,
        corridor_width=128,
        room_detail="rich",
        verticality="medium",
        door_frequency="low",
        lighting="bright",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_traps=False,
        include_switch_bars=False,
        include_secret_exits=False,
        include_remote_switches=False,
        decoration_density="low",
        key_count=0,
        secret_count=1,
        monster_density="none",
        monster_tier="balanced",
        ammo_balance="generous",
        health_balance="generous",
        include_barrels=True,
        include_dm_starts=True,
        allow_cyber_spider=False,
        wad_title="Deathmatch Arena",
    ),
    "Co-op Assault": MapConfig(
        game="doom2",
        game_mode="coop",
        map_count=1,
        size="large",
        theme="fortress",
        layout="grand_courtyard",
        loop_factor=0.40,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        decoration_density="medium",
        key_count=3,
        secret_count=3,
        monster_density="high",
        monster_tier="heavy",
        ammo_balance="generous",
        health_balance="generous",
        include_barrels=True,
        include_coop_starts=True,
        allow_cyber_spider=True,
        wad_title="Co-op Assault Citadel",
    ),
    "Boom Sci-Fi Complex": MapConfig(
        game="doom2",
        map_format="boom",
        map_count=1,
        size="large",
        theme="techbase",
        layout="cross_bridge_fortress",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_boom_conveyors=True,
        include_boom_translucent=True,
        include_boom_silent_tp=True,
        include_boom_voodoo=True,
        decoration_density="medium",
        key_count=3,
        secret_count=3,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=False,
        wad_title="Boom Sci-Fi Complex",
    ),
    "MBF21 Citadel": MapConfig(
        game="doom2",
        map_format="mbf21",
        map_count=1,
        size="large",
        theme="fortress",
        layout="concentric_citadel",
        loop_factor=0.30,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_boom_conveyors=True,
        include_boom_translucent=True,
        include_boom_silent_tp=True,
        include_boom_voodoo=True,
        decoration_density="high",
        key_count=3,
        secret_count=3,
        monster_density="high",
        monster_tier="heavy",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=True,
        wad_title="MBF21 Citadel",
    ),
    "GZDoom UDMF Sanctuary": MapConfig(
        game="doom2",
        map_format="udmf",
        map_count=1,
        size="large",
        theme="fortress",
        layout="cross_bridge_fortress",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_caverns=True,
        include_rotundas=True,
        include_balconies=True,
        include_udmf_3d_floors=True,
        include_udmf_slopes=True,
        include_udmf_colored_lights=True,
        decoration_density="high",
        key_count=3,
        secret_count=3,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        allow_cyber_spider=True,
        wad_title="GZDoom UDMF Sanctuary",
    ),
    "Tyson Brawl": MapConfig(
        game="doom2",
        map_format="vanilla",
        mutator="tyson",
        map_count=1,
        size="medium",
        theme="industrial",
        layout="arena_hub",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="balanced",
        verticality="medium",
        door_frequency="low",
        lighting="balanced",
        include_outdoor=True,
        include_hazards=True,
        include_pillars=True,
        decoration_density="medium",
        key_count=2,
        secret_count=2,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="scarce",
        health_balance="generous",
        include_barrels=True,
        wad_title="Tyson Brawl",
    ),
    "Hub Quest Citadel": MapConfig(
        game="doom2",
        map_format="vanilla",
        map_count=1,
        seed=2401,
        size="large",
        theme="fortress",
        layout="hub_quest",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_switch_bars=True,
        include_remote_switches=True,
        include_oneway_shortcuts=True,
        include_multi_switches=True,
        decoration_density="medium",
        key_count=3,
        secret_count=2,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        wad_title="Hub Quest Citadel",
    ),
    "Romero's Sanctuary": MapConfig(
        game="doom2",
        seed=2801,
        size="large",
        theme="fortress",
        layout="concentric_citadel",
        loop_factor=0.35,
        corridor_width=128,
        room_detail="rich",
        verticality="high",
        door_frequency="medium",
        lighting="moody",
        include_outdoor=True,
        include_hazards=True,
        include_windows=True,
        include_pillars=True,
        include_octagons=True,
        include_switch_bars=True,
        include_remote_switches=True,
        include_oneway_shortcuts=True,
        include_multi_switches=True,
        include_key_door_framing=True,
        include_monster_cages=True,
        include_vignettes=True,
        include_teleport_waves=True,
        decoration_density="medium",
        key_count=3,
        secret_count=2,
        monster_density="medium",
        monster_tier="balanced",
        ammo_balance="standard",
        health_balance="standard",
        include_barrels=True,
        wad_title="Romero's Sanctuary",
    ),
}


def encode_share_code(cfg: MapConfig) -> str:
    """Encode a MapConfig into a compact copy/pasteable 'DF1-...' share code."""
    import base64
    import zlib

    defaults = MapConfig().to_dict()
    cur = cfg.to_dict()
    diff: dict[str, Any] = {}
    for k, v in cur.items():
        if defaults.get(k) != v:
            diff[k] = v
    raw = json.dumps(diff, separators=(",", ":"), sort_keys=True).encode("utf-8")
    comp = zlib.compress(raw, level=9)
    b64 = base64.urlsafe_b64encode(comp).decode("ascii").rstrip("=")
    return f"DF1-{b64}"


def decode_share_code(code: str) -> MapConfig:
    """Decode a 'DF1-...' share code back into a validated MapConfig."""
    import base64
    import zlib

    s = str(code or "").strip()
    if not s.startswith("DF1-"):
        raise ValueError("Share code must start with 'DF1-'.")
    b64 = s[4:].strip()
    if not b64:
        raise ValueError("Share code payload is empty.")
    pad = "=" * ((4 - len(b64) % 4) % 4)
    try:
        comp = base64.urlsafe_b64decode((b64 + pad).encode("ascii"))
        decomp = zlib.decompress(comp)
    except Exception as exc:
        raise ValueError(f"Invalid share code encoding: {exc}") from exc
    if len(decomp) > 262144:
        raise ValueError("Decoded share code payload exceeds 256 KB safety limit.")
    try:
        diff = json.loads(decomp.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Invalid share code JSON: {exc}") from exc
    if not isinstance(diff, dict):
        raise ValueError("Share code payload must decode to a JSON object.")
    merged = MapConfig().to_dict()
    merged.update(diff)
    return MapConfig.from_dict(merged)
