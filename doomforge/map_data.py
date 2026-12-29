"""Core Doom map dataclasses, binary flag constants, and generation statistics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Linedef flags
ML_IMPASSABLE = 0x0001
ML_BLOCKMONSTERS = 0x0002
ML_TWO_SIDED = 0x0004
ML_UPPER_UNPEGGED = 0x0008
ML_LOWER_UNPEGGED = 0x0010
ML_SECRET = 0x0020
ML_SOUNDBLOCK = 0x0040
ML_DONTDRAW = 0x0080
ML_MAPPED = 0x0100

# Thing flags
MTF_EASY = 0x0001
MTF_MEDIUM = 0x0002
MTF_HARD = 0x0004
MTF_AMBUSH = 0x0008
MTF_MULTIPLAYER = 0x0010

# Common linedef action specials (Doom I & II universal)
SPECIAL_NONE = 0
SPECIAL_DR_DOOR = 1                 # DR Door Open Wait Close (also monsters)
SPECIAL_W1_DOOR_OPEN_STAY = 2       # W1 Door Open Stay (ambush trap closets)
SPECIAL_S1_EXIT = 11                # S1 Exit Level
SPECIAL_S1_BRIDGE_RAISE = 20        # S1 Floor Raise to Next Higher Floor (changes texture)
SPECIAL_S1_FLOOR_LOWER_LOWEST = 23  # S1 Floor Lower to Lowest Floor (switch bars)
SPECIAL_DR_BLUE_DOOR = 26           # DR Door (Blue) Open Wait Close
SPECIAL_DR_YELLOW_DOOR = 27         # DR Door (Yellow) Open Wait Close
SPECIAL_DR_RED_DOOR = 28            # DR Door (Red) Open Wait Close
SPECIAL_W1_FLOOR_LOWER_LOWEST = 38  # W1 Floor Lower to Lowest Floor (lowering monster closets)
SPECIAL_S1_SECRET_EXIT = 51         # S1 Exit Level (Secret Exit)
SPECIAL_W1_EXIT = 52                # W1 Exit Level
SPECIAL_SR_LIFT = 62                # SR Lift Lower Wait Raise
SPECIAL_WR_CRUSHER_SLOW = 73        # WR Crusher Start with Slow Damage
SPECIAL_WR_LIFT = 88                # WR Lift Lower Wait Raise
SPECIAL_WR_TELEPORT = 97            # WR Teleport
SPECIAL_S1_DOOR_OPEN_STAY = 103     # S1 Door Open Stay (remote switch-unlocked bonus rooms)

# Boom / MBF21 extended linedef specials (used only when map_format in ("boom", "mbf21"))
SPECIAL_BOOM_SILENT_TELEPORT = 208  # WR Silent Teleport (same angle, no fog)
SPECIAL_BOOM_DEEP_WATER = 242       # Create Fake Ceiling and Floor (deep water / transfer heights)
SPECIAL_BOOM_SCROLL_CARRY = 253     # Scroll Floor, Move Things (conveyor belt)
SPECIAL_BOOM_TRANSLUCENT = 260      # Make Middle Texture Translucent (windows / forcefields)

KEY_DOOR_SPECIALS: dict[str, int] = {
    "blue": SPECIAL_DR_BLUE_DOOR,
    "yellow": SPECIAL_DR_YELLOW_DOOR,
    "red": SPECIAL_DR_RED_DOOR,
}

# Sector specials
SECTOR_NORMAL = 0
SECTOR_LIGHT_BLINK_RAND = 1
SECTOR_LIGHT_BLINK_HALF = 2
SECTOR_LIGHT_BLINK_FULL = 3
SECTOR_DAMAGE_LOW = 7          # 5% damage (nukage)
SECTOR_LIGHT_OSCILLATE = 8
SECTOR_SECRET = 9
SECTOR_DAMAGE_HIGH = 16        # 20% damage (lava/blood)
SECTOR_DAMAGE_MED = 5          # 10% damage
SECTOR_LIGHT_FLICKER = 17

# Grid constants (world units)
MICRO_CELL = 32
MACRO_CELL = 64

# Vanilla Doom safe limits
MAX_COORD = 12000
MAX_VERTICES = 32767
MAX_LINEDEFS = 32767
MAX_SIDEDEFS = 32767
MAX_SECTORS = 32767


@dataclass
class Vertex:
    x: int
    y: int


@dataclass
class Sector:
    floor_h: int
    ceil_h: int
    floor_tex: str
    ceil_tex: str
    light: int = 160
    special: int = 0
    tag: int = 0
    # Metadata (not serialized directly into WAD)
    role: str = "room"  # room, corridor, door, stair, pedestal, hazard, skylight, secret, exit
    room_id: int = -1
    theme_name: str = "techbase"
    light_color: str = ""
    fade_color: str = ""


@dataclass
class Sidedef:
    x_offset: int
    y_offset: int
    upper_tex: str
    lower_tex: str
    middle_tex: str
    sector_id: int


@dataclass
class Linedef:
    v1: int
    v2: int
    flags: int
    special: int
    tag: int
    front_side: int
    back_side: int = -1
    # Metadata for compiler / preview
    kind: str = "wall"  # wall, portal, door, secret_door, exit_switch, window
    key_color: str | None = None


@dataclass
class Thing:
    x: int
    y: int
    angle: int
    type_id: int
    flags: int = MTF_EASY | MTF_MEDIUM | MTF_HARD
    z_height: int = 0
    udmf_args: tuple[int, ...] = ()


@dataclass
class RoomMeta:
    room_id: int
    name: str
    role: str  # start, exit, hub, arena, courtyard, octagon, pillar_hall, hazard_chamber, key_shrine, standard, secret
    zone: int
    gx0: int  # micro-cell bounds (inclusive start, exclusive end)
    gy0: int
    gx1: int
    gy1: int
    floor_h: int = 0
    ceil_h: int = 128
    light: int = 160
    is_outdoor: bool = False
    is_octagon: bool = False
    has_pillars: bool = False
    has_hazard: bool = False
    key_color: str | None = None
    theme_name: str = "techbase"
    secret_parent: int | None = None
    pinned: bool = False
    prefab_name: str | None = None
    is_boss_arena: bool = False
    shape_kind: str = "rect"  # rect, octagon, bevel_diag, l_shape, t_shape, z_shape, cross
    cutout_rects: list[tuple[int, int, int, int]] = field(default_factory=list)
    progress: float = 0.0
    encounter_style: str = ""

    @property
    def width_cells(self) -> int:
        return self.gx1 - self.gx0

    @property
    def height_cells(self) -> int:
        return self.gy1 - self.gy0

    @property
    def x0(self) -> int:
        return self.gx0 * MICRO_CELL

    @property
    def y0(self) -> int:
        return self.gy0 * MICRO_CELL

    @property
    def x1(self) -> int:
        return self.gx1 * MICRO_CELL

    @property
    def y1(self) -> int:
        return self.gy1 * MICRO_CELL

    @property
    def cx(self) -> int:
        return (self.x0 + self.x1) // 2

    @property
    def cy(self) -> int:
        return (self.y0 + self.y1) // 2

    @property
    def area_units(self) -> int:
        return (self.x1 - self.x0) * (self.y1 - self.y0)

    @property
    def effective_area_units(self) -> int:
        cut = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in self.cutout_rects)
        return max(64 * 64, self.area_units - cut)


@dataclass
class GenerationStats:
    slot: str
    seed: int
    game: str
    theme: str
    layout: str
    rooms: int = 0
    secrets: int = 0
    keys: list[str] = field(default_factory=list)
    sectors: int = 0
    linedefs: int = 0
    sidedefs: int = 0
    vertices: int = 0
    subsectors: int = 0
    nodes: int = 0
    monsters_easy: int = 0
    monsters_medium: int = 0
    monsters_hard: int = 0
    total_things: int = 0
    doors: int = 0
    stairs: int = 0
    lifts: int = 0
    teleporters: int = 0
    traps: int = 0
    switch_bars: int = 0
    setpieces: int = 0
    dynamic_lights: int = 0
    bridges: int = 0
    crushers: int = 0
    parapets: int = 0
    soundblock_lines: int = 0
    ambush_monsters: int = 0
    shaped_rooms: int = 0
    overlooks: int = 0
    boss_arenas: int = 0
    direct_connections: int = 0
    corridor_connections: int = 0
    diagonal_corridors: int = 0
    teleport_wings: int = 0
    secret_exits: int = 0
    walkover_traps: int = 0
    remote_switches: int = 0
    mp_extra_monsters: int = 0
    map_format: str = "vanilla"
    boom_conveyors: int = 0
    boom_deep_water: int = 0
    boom_translucent: int = 0
    boom_voodoo_scripts: int = 0
    boom_voodoo_waves: int = 0
    udmf_3d_floors: int = 0
    udmf_slopes: int = 0
    udmf_colored_sectors: int = 0
    udmf_dynamic_lights: int = 0
    udmf_overpasses: int = 0
    oneway_dropoffs: int = 0
    multi_switch_puzzles: int = 0
    key_door_frames: int = 0
    monster_cages: int = 0
    wall_details: int = 0
    vignettes: int = 0
    teleport_waves: int = 0
    udmf_water_pools: int = 0
    mutator: str = "standard"
    estimated_minutes: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def summary_text(self) -> str:
        key_str = ", ".join(k.title() for k in self.keys) if self.keys else "None"
        mech_parts: list[str] = []
        if self.map_format != "vanilla":
            mech_parts.append(self.map_format.upper())
        if self.mutator and self.mutator != "standard":
            mech_parts.append(f"Mut:{self.mutator}")
        if self.lifts:
            mech_parts.append(f"Lifts:{self.lifts}")
        if self.teleporters:
            mech_parts.append(f"TP:{self.teleporters}")
        if self.teleport_wings:
            mech_parts.append(f"SatTP:{self.teleport_wings}")
        if self.traps:
            mech_parts.append(f"Traps:{self.traps}")
        if self.switch_bars:
            mech_parts.append(f"Bars:{self.switch_bars}")
        if self.bridges:
            mech_parts.append(f"Brg:{self.bridges}")
        if self.crushers:
            mech_parts.append(f"Cru:{self.crushers}")
        if self.setpieces:
            mech_parts.append(f"Set:{self.setpieces}")
        if self.secret_exits:
            mech_parts.append(f"SecEx:{self.secret_exits}")
        if self.remote_switches:
            mech_parts.append(f"RemSw:{self.remote_switches}")
        if self.oneway_dropoffs:
            mech_parts.append(f"Drop:{self.oneway_dropoffs}")
        if self.multi_switch_puzzles:
            mech_parts.append(f"MSw:{self.multi_switch_puzzles}")
        if self.key_door_frames:
            mech_parts.append(f"KDF:{self.key_door_frames}")
        if self.monster_cages:
            mech_parts.append(f"Cage:{self.monster_cages}")
        if self.wall_details:
            mech_parts.append(f"Det:{self.wall_details}")
        if self.vignettes:
            mech_parts.append(f"Vig:{self.vignettes}")
        if self.teleport_waves:
            mech_parts.append(f"TPW:{self.teleport_waves}")
        if self.diagonal_corridors:
            mech_parts.append(f"Diag:{self.diagonal_corridors}")
        if self.mp_extra_monsters:
            mech_parts.append(f"MP+:{self.mp_extra_monsters}")
        if self.boom_conveyors:
            mech_parts.append(f"Conv:{self.boom_conveyors}")
        if self.boom_deep_water:
            mech_parts.append(f"DW:{self.boom_deep_water}")
        if self.boom_translucent:
            mech_parts.append(f"Trns:{self.boom_translucent}")
        if self.boom_voodoo_scripts:
            mech_parts.append(f"Voodoo:{self.boom_voodoo_scripts}({self.boom_voodoo_waves or 1}w)")
        if self.udmf_3d_floors:
            mech_parts.append(f"3DF:{self.udmf_3d_floors}")
        if self.udmf_overpasses:
            mech_parts.append(f"Ovp:{self.udmf_overpasses}")
        if self.udmf_water_pools:
            mech_parts.append(f"W3D:{self.udmf_water_pools}")
        if self.udmf_slopes:
            mech_parts.append(f"Slp:{self.udmf_slopes}")
        if self.udmf_colored_sectors:
            mech_parts.append(f"Col:{self.udmf_colored_sectors}")
        if self.udmf_dynamic_lights:
            mech_parts.append(f"DLt:{self.udmf_dynamic_lights}")
        mech_str = f" | {' '.join(mech_parts)}" if mech_parts else ""
        conn_str = f" | Arch:{self.direct_connections} Hall:{self.corridor_connections}" if (self.direct_connections or self.corridor_connections) else ""
        return (
            f"{self.slot} | Seed {self.seed} | {self.rooms} rooms | "
            f"{self.sectors} sectors | {self.linedefs} linedefs | "
            f"{self.nodes} BSP nodes | E/M/H: "
            f"{self.monsters_easy}/{self.monsters_medium}/{self.monsters_hard} | "
            f"Sec:{self.secrets} | Keys:{key_str}{conn_str}{mech_str} | ~{self.estimated_minutes:.1f}m"
        )


@dataclass
class MapData:
    slot: str
    seed: int
    game: str
    theme: str
    layout: str
    vertices: list[Vertex] = field(default_factory=list)
    sectors: list[Sector] = field(default_factory=list)
    sidedefs: list[Sidedef] = field(default_factory=list)
    linedefs: list[Linedef] = field(default_factory=list)
    things: list[Thing] = field(default_factory=list)
    rooms: list[RoomMeta] = field(default_factory=list)
    door_markers: list[dict[str, Any]] = field(default_factory=list)
    lift_markers: list[dict[str, Any]] = field(default_factory=list)
    teleporter_links: list[dict[str, Any]] = field(default_factory=list)
    switch_bar_links: list[dict[str, Any]] = field(default_factory=list)
    trap_markers: list[dict[str, Any]] = field(default_factory=list)
    bridge_links: list[dict[str, Any]] = field(default_factory=list)
    crusher_markers: list[dict[str, Any]] = field(default_factory=list)
    remote_switch_links: list[dict[str, Any]] = field(default_factory=list)
    dropoff_markers: list[dict[str, Any]] = field(default_factory=list)
    multi_switch_puzzles: list[dict[str, Any]] = field(default_factory=list)
    cage_monster_positions: list[tuple[int, int, int, int]] = field(default_factory=list)
    teleport_wave_links: list[dict[str, Any]] = field(default_factory=list)
    key_door_beacons: list[tuple[int, int, str]] = field(default_factory=list)
    satellite_room_ids: list[int] = field(default_factory=list)
    game_mode: str = "singleplayer"
    map_format: str = "vanilla"
    udmf_3d_floors: list[dict[str, Any]] = field(default_factory=list)
    udmf_slope_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int]] = field(default_factory=dict)
    walkability: dict[str, Any] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)
    progression_flow: dict[str, Any] = field(default_factory=dict)
    corridor_meta: list[dict[str, Any]] = field(default_factory=list)
    iso_polys: list[dict[str, Any]] = field(default_factory=list)
    map_title: str = ""
    bsp_splits: list[tuple[int, int, int, int]] = field(default_factory=list)
    stats: GenerationStats | None = None
    # Internal layout metadata for preview / testing
    edges: list[tuple[int, int, str | None]] = field(default_factory=list)  # (room_a, room_b, key_color)
    exit_pos: tuple[int, int] | None = None
    secret_exit_pos: tuple[int, int] | None = None
    start_pos: tuple[int, int] | None = None
    bounds: tuple[int, int, int, int] = (0, 0, 0, 0)  # (min_x, min_y, max_x, max_y)

    def recompute_bounds(self) -> tuple[int, int, int, int]:
        if not self.vertices:
            self.bounds = (0, 0, 0, 0)
            return self.bounds
        # Exclude off-map Boom/UDMF control dummy sectors so viewport framing stays tight on playable space
        _ctrl = ("boom_control", "udmf_control")
        playable_verts: list[Vertex] = []
        if self.sectors and self.sidedefs and self.linedefs:
            seen_v: set[int] = set()
            for ld in self.linedefs:
                fs_sec = self.sectors[self.sidedefs[ld.front_side].sector_id]
                bs_ok = False
                if ld.back_side >= 0:
                    bs_sec = self.sectors[self.sidedefs[ld.back_side].sector_id]
                    bs_ok = bs_sec.role not in _ctrl
                if fs_sec.role not in _ctrl or bs_ok:
                    seen_v.add(ld.v1)
                    seen_v.add(ld.v2)
            playable_verts = [self.vertices[i] for i in seen_v if 0 <= i < len(self.vertices)]
        verts = playable_verts if playable_verts else self.vertices
        xs = [v.x for v in verts]
        ys = [v.y for v in verts]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))
        return self.bounds
