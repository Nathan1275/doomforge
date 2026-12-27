"""Micro-cell geometry builder (32-unit grid with exact 45-degree triangular chamfers)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from .config import LIGHT_MOOD_OFFSETS, MapConfig
from .corridors import CorridorStrip, WindowStrip
from .layout import LayoutPlan, _compute_subzones
from .map_data import (
    MICRO_CELL,
    RoomMeta,
    SECTOR_LIGHT_BLINK_FULL,
    SECTOR_LIGHT_BLINK_RAND,
    SECTOR_LIGHT_FLICKER,
    SECTOR_LIGHT_OSCILLATE,
    SECTOR_NORMAL,
    SECTOR_SECRET,
    SPECIAL_BOOM_DEEP_WATER,
    SPECIAL_BOOM_SCROLL_CARRY,
    SPECIAL_W1_FLOOR_LOWER_LOWEST,
    Sector,
)
from .themes import SKY_FLAT, get_theme

# Cell representation:
#   ("full", sector_id)
#   ("tri", tri_kind, sector_id)  where tri_kind in {"NW", "NE", "SW", "SE"}
CellEntry = tuple[Any, ...]


class TagAllocator:
    """Monotonic sector tag allocator starting at 1 (0 means untagged)."""

    def __init__(self) -> None:
        self._next = 1

    def next_tag(self) -> int:
        tag = self._next
        self._next += 1
        return tag


@dataclass
class DoorInfo:
    sector_id: int
    cells: list[tuple[int, int]]
    key_color: str | None
    is_secret: bool
    axis: str  # "x" (corridor travels E/W, doors face W/E) or "y" (N/S)
    room_a_id: int
    room_b_id: int
    tex: str
    normal_wall_tex: str = "STARTAN2"


@dataclass
class LiftInfo:
    sector_id: int
    tag: int
    low_floor: int
    high_floor: int
    cells: list[tuple[int, int]]
    cx: int
    cy: int


@dataclass
class TeleporterPadInfo:
    sector_id: int
    room_id: int
    dest_tag: int
    target_tag: int
    cells: list[tuple[int, int]]
    cx: int
    cy: int
    is_source: bool
    is_dest: bool


@dataclass
class TrapClosetInfo:
    room_id: int
    trap_tag: int
    trigger_pedestal_sid: int
    door_sid: int
    closet_sid: int
    closet_cells: list[tuple[int, int]]
    facing_angle: int
    trigger_pos: tuple[int, int]
    closet_pos: tuple[int, int]
    wall_tex: str
    trap_style: str = "door"  # "door" (W1 2) or "lower_wall" (W1 38)


@dataclass
class RemoteSwitchInfo:
    tag: int
    door_sid: int
    vault_sid: int
    vault_cells: list[tuple[int, int]]
    switch_room_id: int
    switch_sector_id: int
    switch_back_edges: list[tuple[tuple[int, int], tuple[int, int]]]
    switch_pos: tuple[int, int]
    vault_pos: tuple[int, int]
    wall_tex: str


@dataclass
class SwitchBarInfo:
    bar_id: int
    tag: int
    bar_sid: int
    switch_room_id: int
    switch_sector_id: int
    switch_back_edges: list[tuple[tuple[int, int], tuple[int, int]]]
    switch_pos: tuple[int, int]
    bar_pos: tuple[int, int]


@dataclass
class ExitAlcoveInfo:
    back_edge_cells: list[tuple[tuple[int, int], tuple[int, int]]]  # directed grid-vertex edges for SW1EXIT
    sign_edges: list[tuple[tuple[int, int], tuple[int, int]]]       # doorway edges for EXITSIGN upper lintel
    sector_id: int
    alcove_pos: tuple[int, int]  # world center (x, y)
    facing_angle: int            # direction player faces when looking at exit switch


@dataclass
class RaisingBridgeInfo:
    bridge_sid: int
    tag: int
    switch_room_id: int
    switch_sector_id: int
    switch_back_edges: list[tuple[tuple[int, int], tuple[int, int]]]
    switch_pos: tuple[int, int]
    bridge_pos: tuple[int, int]


@dataclass
class CrusherInfo:
    sector_id: int
    tag: int
    cells: list[tuple[int, int]]
    trigger_sids: list[int]
    cx: int
    cy: int


@dataclass
class BuiltGeometry:
    sectors: list[Sector]
    cells: dict[tuple[int, int], CellEntry]
    doors: dict[int, DoorInfo] = field(default_factory=dict)  # door sector_id -> DoorInfo
    lifts: dict[int, LiftInfo] = field(default_factory=dict)  # lift sector_id -> LiftInfo
    bars: dict[int, SwitchBarInfo] = field(default_factory=dict)  # bar sector_id -> SwitchBarInfo
    bridges: dict[int, RaisingBridgeInfo] = field(default_factory=dict)  # bridge_sid -> info
    crushers: dict[int, CrusherInfo] = field(default_factory=dict)  # crusher_sid -> info
    crusher_triggers: dict[int, CrusherInfo] = field(default_factory=dict)  # crusher_trig_sid -> info
    teleporters: dict[int, TeleporterPadInfo] = field(default_factory=dict)  # pad sector_id -> info
    traps: list[TrapClosetInfo] = field(default_factory=list)
    trap_doors: dict[int, TrapClosetInfo] = field(default_factory=dict)  # door_sid -> info
    trap_triggers: dict[int, TrapClosetInfo] = field(default_factory=dict)  # trigger_pedestal_sid -> info
    remote_switches: dict[int, RemoteSwitchInfo] = field(default_factory=dict)  # door_sid -> info
    remote_doors: dict[int, RemoteSwitchInfo] = field(default_factory=dict)  # door_sid -> info
    window_sectors: set[int] = field(default_factory=set)
    exit_info: ExitAlcoveInfo | None = None
    secret_exit_info: ExitAlcoveInfo | None = None
    room_main_sector: dict[int, int] = field(default_factory=dict)
    pedestal_positions: dict[int, tuple[int, int]] = field(default_factory=dict)  # room_id -> (x, y)
    room_pedestal_sector: dict[int, int] = field(default_factory=dict)
    pillar_cells: dict[int, set[tuple[int, int]]] = field(default_factory=dict)
    hazard_cells: dict[int, set[tuple[int, int]]] = field(default_factory=dict)
    portal_cells_by_room: dict[int, set[tuple[int, int]]] = field(default_factory=dict)
    door_markers: list[dict[str, Any]] = field(default_factory=list)
    lift_markers: list[dict[str, Any]] = field(default_factory=list)
    teleporter_links: list[dict[str, Any]] = field(default_factory=list)
    switch_bar_links: list[dict[str, Any]] = field(default_factory=list)
    remote_switch_links: list[dict[str, Any]] = field(default_factory=list)
    trap_markers: list[dict[str, Any]] = field(default_factory=list)
    bridge_links: list[dict[str, Any]] = field(default_factory=list)
    crusher_markers: list[dict[str, Any]] = field(default_factory=list)
    stair_sector_count: int = 0
    setpiece_count: int = 0
    dynamic_light_count: int = 0
    parapet_count: int = 0
    walkover_trap_count: int = 0
    balcony_cells: dict[int, set[tuple[int, int]]] = field(default_factory=dict)
    boss_dais_pos: dict[int, tuple[int, int]] = field(default_factory=dict)
    shaped_room_count: int = 0
    overlook_count: int = 0
    boss_arena_count: int = 0
    enable_sound_blocking: bool = True
    cell_theme: dict[int, str] = field(default_factory=dict)  # sector_id -> theme_name
    room_wall_tex: dict[int, str] = field(default_factory=dict)
    room_wall_sec_tex: dict[int, str] = field(default_factory=dict)
    sector_wall_tex: dict[int, str] = field(default_factory=dict)
    map_format: str = "vanilla"
    boom_silent_tp: set[int] = field(default_factory=set)
    boom_translucent: set[int] = field(default_factory=set)
    boom_control_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = field(default_factory=dict)
    voodoo_trigger_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = field(default_factory=dict)
    voodoo_doll_positions: list[tuple[int, int]] = field(default_factory=list)
    boom_conveyor_count: int = 0
    boom_deep_water_count: int = 0
    boom_translucent_count: int = 0
    boom_voodoo_count: int = 0


def _new_sector(
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    *,
    floor_h: int,
    ceil_h: int,
    floor_tex: str,
    ceil_tex: str,
    light: int,
    special: int = SECTOR_NORMAL,
    tag: int = 0,
    role: str = "room",
    room_id: int = -1,
    theme_name: str = "techbase",
    wall_tex: str = "STARTAN2",
) -> int:
    sid = len(sectors)
    sectors.append(
        Sector(
            floor_h=floor_h,
            ceil_h=ceil_h,
            floor_tex=floor_tex,
            ceil_tex=ceil_tex,
            light=max(80, min(255, int(light))),
            special=special,
            tag=tag,
            role=role,
            room_id=room_id,
            theme_name=theme_name,
        )
    )
    cell_theme[sid] = theme_name
    sector_wall_tex[sid] = wall_tex
    return sid


def _room_has_portal_near(
    room: RoomMeta,
    corner_x: int,
    corner_y: int,
    radius_cells: int,
    portal_cells: set[tuple[int, int]],
) -> bool:
    for px, py in portal_cells:
        if abs(px - corner_x) <= radius_cells and abs(py - corner_y) <= radius_cells:
            return True
    return False


def _stamp_octagon_corners(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    main_sid: int,
    portal_cells: set[tuple[int, int]],
) -> None:
    """Chamfer room corners using exact 45-degree triangular micro-cells (avoiding portals)."""
    min_dim = min(room.width_cells, room.height_cells)
    chamfer = 4 if min_dim >= 20 else (3 if min_dim >= 14 else 2)
    # (corner_x, corner_y, sx, sy, tri_kind)
    # In Doom Y-up coordinates:
    #   BL corner cuts off BL -> triangle keeps NE ("NE")
    #   BR corner cuts off BR -> triangle keeps NW ("NW")
    #   TL corner cuts off TL -> triangle keeps SE ("SE")
    #   TR corner cuts off TR -> triangle keeps SW ("SW")
    corners = [
        (room.gx0, room.gy0, 1, 1, "NE"),
        (room.gx1 - 1, room.gy0, -1, 1, "NW"),
        (room.gx0, room.gy1 - 1, 1, -1, "SE"),
        (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW"),
    ]
    for cx, cy, sx, sy, tri_kind in corners:
        if _room_has_portal_near(room, cx, cy, chamfer + 1, portal_cells):
            continue
        for dx in range(chamfer):
            for dy in range(chamfer):
                gx = cx + sx * dx
                gy = cy + sy * dy
                s = dx + dy
                if s < chamfer - 1:
                    cells.pop((gx, gy), None)
                elif s == chamfer - 1:
                    cells[(gx, gy)] = ("tri", tri_kind, main_sid)


def _stamp_pillars(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    portal_cells: set[tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
) -> None:
    """Place symmetrical 2x2 (64x64) solid pillars with >= 96-unit (3-cell) clearance."""
    w = room.width_cells
    h = room.height_cells
    if w < 12 or h < 12:
        return
    # Guarantee at least 3 cells (96 units) from room wall and 3 cells between pillars
    p_size = 2
    candidates: list[tuple[int, int]] = []
    # Check 2x2 grid of pillars for larger rooms, else 1x2 or 2x1
    ox = 3
    oy = 3
    if w >= 16 and h >= 16:
        xs = [room.gx0 + ox, room.gx1 - ox - p_size]
        ys = [room.gy0 + oy, room.gy1 - oy - p_size]
        candidates = [(x, y) for x in xs for y in ys]
        # Extra middle pair on huge halls
        if w >= 22:
            mx = (room.gx0 + room.gx1 - p_size) // 2
            candidates.extend([(mx, room.gy0 + oy), (mx, room.gy1 - oy - p_size)])
    elif w >= 14:
        my = (room.gy0 + room.gy1 - p_size) // 2
        candidates = [(room.gx0 + ox, my), (room.gx1 - ox - p_size, my)]
    elif h >= 14:
        mx = (room.gx0 + room.gx1 - p_size) // 2
        candidates = [(mx, room.gy0 + oy), (mx, room.gy1 - oy - p_size)]
    else:
        mx = (room.gx0 + room.gx1 - p_size) // 2
        my = (room.gy0 + room.gy1 - p_size) // 2
        if room.role not in ("key_shrine", "start", "exit"):
            candidates = [(mx, my)]

    placed: set[tuple[int, int]] = set()
    for px, py in candidates:
        # Never block any portal or chamfer corner
        block_ok = True
        footprint = [(px + ix, py + iy) for ix in range(p_size) for iy in range(p_size)]
        for fx, fy in footprint:
            entry = cells.get((fx, fy))
            if not entry or entry[0] != "full":
                block_ok = False
                break
            for port_x, port_y in portal_cells:
                if abs(fx - port_x) <= 2 and abs(fy - port_y) <= 2:
                    block_ok = False
                    break
            if not block_ok:
                break
        if block_ok:
            for fx, fy in footprint:
                cells.pop((fx, fy), None)
                placed.add((fx, fy))
    if placed:
        pillar_cells_map[room.room_id] = placed


def _stamp_skylight_or_light(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    base_floor_tex: str,
    theme_name: str,
    wall_tex: str,
    config: MapConfig,
    rng: random.Random,
    pillar_set: set[tuple[int, int]],
    portal_cells: set[tuple[int, int]] | None = None,
) -> None:
    """Create a recessed bright ceiling light patch or F_SKY1 skylight with a light-gradient halo."""
    if room.is_outdoor or room.role == "secret":
        return
    if room.width_cells < 10 or room.height_cells < 10:
        return
    theme = get_theme(theme_name)
    use_sky = (
        config.include_outdoor
        and config.room_detail == "rich"
        and room.role in ("arena", "hub", "pillar_hall")
        and rng.random() < 0.40
    )
    lw = min(4, max(2, room.width_cells // 4))
    lh = min(4, max(2, room.height_cells // 4))
    sx = (room.gx0 + room.gx1 - lw) // 2
    sy = (room.gy0 + room.gy1 - lh) // 2
    patch = [(sx + ix, sy + iy) for ix in range(lw) for iy in range(lh)]
    if any((c in pillar_set) or cells.get(c, ("none",))[0] != "full" for c in patch):
        return
    main_sid = cells[patch[0]][-1]
    ceil_tex = SKY_FLAT if use_sky else theme.light_flat
    ceil_h = room.ceil_h + (64 if use_sky else 16)
    light = min(240, room.light + (64 if use_sky else 48))
    special = SECTOR_NORMAL
    if not use_sky and config.lighting in ("moody", "dark") and rng.random() < 0.25:
        special = SECTOR_LIGHT_FLICKER
    sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=ceil_h,
        floor_tex=base_floor_tex,
        ceil_tex=ceil_tex,
        light=light,
        special=special,
        role="skylight" if use_sky else "light",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for c in patch:
        cells[c] = ("full", sid)

    # 1-cell skylight/light gradient halo ring for smooth light falloff
    if room.width_cells >= 12 and room.height_cells >= 12:
        p_set = portal_cells or set()
        patch_set = set(patch)
        halo_cells: list[tuple[int, int]] = []
        for hx in range(sx - 1, sx + lw + 1):
            for hy in range(sy - 1, sy + lh + 1):
                c = (hx, hy)
                if c in patch_set or c in pillar_set or c in p_set:
                    continue
                if cells.get(c) == ("full", main_sid):
                    halo_cells.append(c)
        if halo_cells:
            halo_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=room.floor_h,
                ceil_h=room.ceil_h,
                floor_tex=base_floor_tex,
                ceil_tex=sectors[main_sid].ceil_tex,
                light=min(224, room.light + (32 if use_sky else 24)),
                special=SECTOR_NORMAL,
                role="light_halo",
                room_id=room.room_id,
                theme_name=theme_name,
                wall_tex=wall_tex,
            )
            for c in halo_cells:
                cells[c] = ("full", halo_sid)


def _stamp_pedestal(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    pedestal_positions: dict[int, tuple[int, int]],
    room_pedestal_sector: dict[int, int],
    pillar_set: set[tuple[int, int]],
) -> int | None:
    """Stamp a raised +16 pedestal (2x2) for key shrines, secrets, or trap triggers."""
    theme = get_theme(theme_name)
    pw = 2
    ph = 2
    px = (room.gx0 + room.gx1 - pw) // 2
    py = (room.gy0 + room.gy1 - ph) // 2
    patch = [(px + ix, py + iy) for ix in range(pw) for iy in range(ph)]
    if any((c in pillar_set) or cells.get(c, ("none",))[0] != "full" for c in patch):
        return None
    ped_ceil_h = max(room.ceil_h + 16, room.floor_h + 128)
    sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=ped_ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=min(248, room.light + 56),
        role="pedestal",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for c in patch:
        cells[c] = ("full", sid)
    pedestal_positions[room.room_id] = (
        int((px + pw * 0.5) * MICRO_CELL),
        int((py + ph * 0.5) * MICRO_CELL),
    )
    room_pedestal_sector[room.room_id] = sid
    return sid


def _stamp_tiered_arena(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_floor_tex: str,
    base_ceil_tex: str,
) -> None:
    """Stamp a stepped amphitheater arena: perimeter -> -16 ring -> -32 pit -> -16 bright center dais."""
    if room.width_cells < 16 or room.height_cells < 16:
        return
    theme = get_theme(theme_name)
    ceil_tex = SKY_FLAT if room.is_outdoor else base_ceil_tex

    mid_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h + (0 if room.is_outdoor else 16),
        floor_tex=theme.floor_secondary[0],
        ceil_tex=ceil_tex,
        light=min(240, room.light + 16),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    pit_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 32,
        ceil_h=room.ceil_h + (0 if room.is_outdoor else 32),
        floor_tex=theme.floor_secondary[-1],
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=min(248, room.light + 32),
        role="arena_pit",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    dais_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h + (0 if room.is_outdoor else 48),
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=min(248, room.light + 48),
        role="pedestal",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    for gx in range(room.gx0 + 3, room.gx1 - 3):
        for gy in range(room.gy0 + 3, room.gy1 - 3):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", mid_sid)
    for gx in range(room.gx0 + 5, room.gx1 - 5):
        for gy in range(room.gy0 + 5, room.gy1 - 5):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", pit_sid)
    cx0 = (room.gx0 + room.gx1) // 2 - 1
    cy0 = (room.gy0 + room.gy1) // 2 - 1
    for gx in range(cx0, cx0 + 2):
        for gy in range(cy0, cy0 + 2):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", dais_sid)


def _stamp_spiral_tower(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    pedestal_positions: dict[int, tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
) -> None:
    """Stamp a wrapping 4-stage ascending staircase around a solid central core (+16 -> +32 -> +48 -> +64)."""
    if room.width_cells < 14 or room.height_cells < 14:
        return
    theme = get_theme(theme_name)
    # Raise ceiling generously so standing at +64 has >= 128 headroom!
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    main_sid = cells.get((room.gx0 + 1, room.gy0 + 1), ("full", -1))[-1]
    if main_sid >= 0:
        sectors[main_sid].ceil_h = room.ceil_h

    core_w = 4 if min(room.width_cells, room.height_cells) >= 16 else 2
    cx0 = (room.gx0 + room.gx1 - core_w) // 2
    cy0 = (room.gy0 + room.gy1 - core_w) // 2
    cx1 = cx0 + core_w
    cy1 = cy0 + core_w

    # Carve solid central core column
    core_set: set[tuple[int, int]] = set()
    for gx in range(cx0, cx1):
        for gy in range(cy0, cy1):
            cells.pop((gx, gy), None)
            core_set.add((gx, gy))
    pillar_cells_map[room.room_id] = core_set

    # 2-cell wide wrapping stair ring around the core
    rw = 2
    rx0, rx1 = cx0 - rw, cx1 + rw
    ry0, ry1 = cy0 - rw, cy1 + rw

    step_sids: list[int] = []
    for idx, delta in enumerate((16, 32, 48, 64)):
        sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h + delta,
            ceil_h=room.ceil_h,
            floor_tex=theme.pedestal_floor if idx == 3 else theme.floor_secondary[0],
            ceil_tex=theme.light_flat if idx == 3 else base_ceil_tex,
            light=min(248, room.light + (idx + 1) * 14),
            role="pedestal" if idx == 3 else "stair",
            room_id=room.room_id,
            theme_name=theme_name,
            wall_tex=wall_tex,
        )
        step_sids.append(sid)

    # South ramp (+16), East landing (+32), North ramp (+48), West balcony (+64)
    for gx in range(rx0, rx1):
        for gy in range(ry0, cy0):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", step_sids[0])
    for gx in range(cx1, rx1):
        for gy in range(cy0, cy1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", step_sids[1])
    for gx in range(cx0, rx1):
        for gy in range(cy1, ry1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", step_sids[2])
    for gx in range(rx0, cx0):
        for gy in range(cy0, ry1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", step_sids[3])

    # Place reward spot centered on top West overlook balcony
    bx = int(((rx0 + cx0) * 0.5) * MICRO_CELL)
    by = int(((cy0 + ry1) * 0.5) * MICRO_CELL)
    pedestal_positions[room.room_id] = (bx, by)


def _stamp_nukage_bridge(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_floor_tex: str,
    base_ceil_tex: str,
    hazard_cells_map: dict[int, set[tuple[int, int]]],
) -> None:
    """Flood interior with -32 damaging hazard and build a 3-cell cross catwalk bridge with -16 escape steps."""
    if room.width_cells < 14 or room.height_cells < 14:
        return
    theme = get_theme(theme_name)
    margin = 2
    hx0, hy0 = room.gx0 + margin, room.gy0 + margin
    hx1, hy1 = room.gx1 - margin, room.gy1 - margin
    mx = (room.gx0 + room.gx1) // 2 - 1  # 3-cell wide bridge: mx, mx+1, mx+2
    my = (room.gy0 + room.gy1) // 2 - 1

    haz_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 32,
        ceil_h=room.ceil_h,
        floor_tex=theme.hazard_flat,
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(232, room.light + 24),
        special=theme.hazard_special,
        role="hazard",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    step_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(224, room.light + 16),
        role="stair",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    pit_cells: set[tuple[int, int]] = set()
    for gx in range(hx0, hx1):
        for gy in range(hy0, hy1):
            if mx <= gx < mx + 3 or my <= gy < my + 3:
                continue  # keep cross catwalk bridge flush at room.floor_h!
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", haz_sid)
                pit_cells.add((gx, gy))

    # Place two -16 escape stair steps along opposite corners so falling off never softlocks
    escape_patches = [
        (hx0, hy0), (hx0 + 1, hy0),
        (hx1 - 2, hy1 - 1), (hx1 - 1, hy1 - 1),
    ]
    for c in escape_patches:
        if c in pit_cells:
            cells[c] = ("full", step_sid)
            pit_cells.discard(c)

    if pit_cells:
        hazard_cells_map[room.room_id] = pit_cells


def _stamp_room_silhouette_cutout(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    portal_cells: set[tuple[int, int]],
    rng: random.Random,
) -> str:
    """Carve portal-safe non-blocky silhouettes: bevel_diag, l_shape, t_shape, z_shape, or cross."""
    w, h = room.width_cells, room.height_cells
    if w < 12 or h < 12:
        return ""

    def _rect_clear_of_portals(rx0: int, ry0: int, rx1: int, ry1: int, pad: int = 2) -> bool:
        for px, py in portal_cells:
            if (rx0 - pad) <= px <= (rx1 + pad - 1) and (ry0 - pad) <= py <= (ry1 + pad - 1):
                return False
        return True

    def _apply_cutout(rx0: int, ry0: int, rx1: int, ry1: int) -> None:
        for gx in range(rx0, rx1):
            for gy in range(ry0, ry1):
                cells.pop((gx, gy), None)
        room.cutout_rects.append((rx0 * MICRO_CELL, ry0 * MICRO_CELL, rx1 * MICRO_CELL, ry1 * MICRO_CELL))

    def _apply_bevel(cx: int, cy: int, sx: int, sy: int, tri_kind: str, depth: int) -> bool:
        if _room_has_portal_near(room, cx, cy, depth + 2, portal_cells):
            return False
        for dx in range(depth):
            for dy in range(depth):
                gx = cx + sx * dx
                gy = cy + sy * dy
                s = dx + dy
                if s < depth - 1:
                    cells.pop((gx, gy), None)
                elif s == depth - 1:
                    cells[(gx, gy)] = ("tri", tri_kind, main_sid)
        return True

    # Candidate silhouettes weighted by room size
    choices: list[str] = ["bevel_diag", "bevel_diag"]
    if w >= 14 and h >= 14:
        choices.extend(["l_shape", "l_shape", "z_shape"])
    if w >= 16 or h >= 16:
        choices.append("t_shape")
    if w >= 16 and h >= 16:
        choices.append("cross")
    rng.shuffle(choices)

    corners_tri = [
        (room.gx0, room.gy0, 1, 1, "NE"),
        (room.gx1 - 1, room.gy0, -1, 1, "NW"),
        (room.gx0, room.gy1 - 1, 1, -1, "SE"),
        (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW"),
    ]

    for kind in choices:
        if kind == "bevel_diag":
            depth = min(4 if min(w, h) >= 16 else 3, max(2, min(w, h) // 4))
            idxs = [0, 1, 2, 3]
            rng.shuffle(idxs)
            want_n = rng.choice((1, 2, 2, 3))
            done = 0
            for idx in idxs:
                if done >= want_n:
                    break
                cx, cy, sx, sy, tk = corners_tri[idx]
                if _apply_bevel(cx, cy, sx, sy, tk, depth):
                    done += 1
            if done > 0:
                return "bevel_diag"

        elif kind == "cross" and w >= 16 and h >= 16:
            nw = rng.randint(3, min(4, (w - 8) // 2))
            nh = rng.randint(3, min(4, (h - 8) // 2))
            rects = [
                (room.gx0, room.gy0, room.gx0 + nw, room.gy0 + nh),
                (room.gx1 - nw, room.gy0, room.gx1, room.gy0 + nh),
                (room.gx0, room.gy1 - nh, room.gx0 + nw, room.gy1),
                (room.gx1 - nw, room.gy1 - nh, room.gx1, room.gy1),
            ]
            if all(_rect_clear_of_portals(*r) for r in rects):
                for r in rects:
                    _apply_cutout(*r)
                return "cross"

        elif kind == "z_shape" and w >= 14 and h >= 14:
            nw = rng.randint(3, min(4, (w - 6) // 2))
            nh = rng.randint(3, min(4, (h - 6) // 2))
            pairs = [
                ((room.gx0, room.gy0, room.gx0 + nw, room.gy0 + nh), (room.gx1 - nw, room.gy1 - nh, room.gx1, room.gy1)),
                ((room.gx1 - nw, room.gy0, room.gx1, room.gy0 + nh), (room.gx0, room.gy1 - nh, room.gx0 + nw, room.gy1)),
            ]
            rng.shuffle(pairs)
            for r1, r2 in pairs:
                if _rect_clear_of_portals(*r1) and _rect_clear_of_portals(*r2):
                    _apply_cutout(*r1)
                    _apply_cutout(*r2)
                    return "z_shape"

        elif kind == "t_shape" and (w >= 16 or h >= 16):
            max_nw = w - 6
            max_nh = h - 6
            sides = ["S", "N", "W", "E"]
            rng.shuffle(sides)
            for side in sides:
                if side in ("S", "N"):
                    max_each = (w - 6) // 2
                    if max_each < 3 or max_nh < 3:
                        continue
                    nw = rng.randint(3, min(5, max_each))
                    nh = rng.randint(3, min(5, max_nh))
                    ry0, ry1 = (room.gy0, room.gy0 + nh) if side == "S" else (room.gy1 - nh, room.gy1)
                    r1 = (room.gx0, ry0, room.gx0 + nw, ry1)
                    r2 = (room.gx1 - nw, ry0, room.gx1, ry1)
                else:
                    max_each = (h - 6) // 2
                    if max_each < 3 or max_nw < 3:
                        continue
                    nw = rng.randint(3, min(5, max_nw))
                    nh = rng.randint(3, min(5, max_each))
                    rx0, rx1 = (room.gx0, room.gx0 + nw) if side == "W" else (room.gx1 - nw, room.gx1)
                    r1 = (rx0, room.gy0, rx1, room.gy0 + nh)
                    r2 = (rx0, room.gy1 - nh, rx1, room.gy1)
                if _rect_clear_of_portals(*r1) and _rect_clear_of_portals(*r2):
                    _apply_cutout(*r1)
                    _apply_cutout(*r2)
                    return "t_shape"

        elif kind == "l_shape" and w >= 14 and h >= 14:
            max_nw = w - 7
            max_nh = h - 7
            if max_nw < 3 or max_nh < 3:
                continue
            nw = rng.randint(3, min(6, max_nw))
            nh = rng.randint(3, min(6, max_nh))
            corner_defs = [
                ((room.gx0, room.gy0, room.gx0 + nw, room.gy0 + nh), corners_tri[3]),
                ((room.gx1 - nw, room.gy0, room.gx1, room.gy0 + nh), corners_tri[2]),
                ((room.gx0, room.gy1 - nh, room.gx0 + nw, room.gy1), corners_tri[1]),
                ((room.gx1 - nw, room.gy1 - nh, room.gx1, room.gy1), corners_tri[0]),
            ]
            rng.shuffle(corner_defs)
            for rect, opp_tri in corner_defs:
                if _rect_clear_of_portals(*rect):
                    _apply_cutout(*rect)
                    if rng.random() < 0.60:
                        _apply_bevel(opp_tri[0], opp_tri[1], opp_tri[2], opp_tri[3], opp_tri[4], 2)
                    return "l_shape"
    return ""


def _stamp_wall_articulation(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    floor_t: str,
    ceil_t: str,
    wall_t: str,
    config: MapConfig,
    rng: random.Random,
) -> None:
    """Add human architectural articulation: wall pilasters, ceiling cross-beams, and contrasting floor runners."""
    if config.room_detail not in ("balanced", "rich") or room.is_outdoor or room.role == "secret":
        return
    if room.role in (
        "spiral_tower", "tiered_arena", "nukage_bridge", "computer_lab",
        "overlook_hall", "boss_arena",
        "grand_plaza", "concentric_ring", "cross_bridge_hall",
        "watchtower_court", "flared_bastion", "causeway_nave",
    ) or room.is_boss_arena:
        return
    theme = get_theme(room.theme_name)
    w, h = room.width_cells, room.height_cells
    pset = pillar_cells_map.setdefault(room.room_id, set())

    # 1. Inward 1x1 wall pilasters along long straight blank walls (leaves >=8-cell clear interior)
    if w >= 12 and h >= 12:
        def _can_pilaster(gx: int, gy: int) -> bool:
            if cells.get((gx, gy)) != ("full", main_sid):
                return False
            if any(abs(gx - px) <= 2 and abs(gy - py) <= 2 for px, py in portal_cells):
                return False
            if any(abs(gx - cx) <= 1 and abs(gy - cy) <= 1 for cx, cy in pset):
                return False
            return True

        step = 5 if max(w, h) >= 16 else 4
        if w >= 10:
            for gx in range(room.gx0 + 3, room.gx1 - 3, step):
                for gy in (room.gy0, room.gy1 - 1):
                    if _can_pilaster(gx, gy) and cells.get((gx - 1, gy)) == ("full", main_sid) and cells.get((gx + 1, gy)) == ("full", main_sid):
                        cells.pop((gx, gy), None)
                        pset.add((gx, gy))
        if h >= 10:
            for gy in range(room.gy0 + 3, room.gy1 - 3, step):
                for gx in (room.gx0, room.gx1 - 1):
                    if _can_pilaster(gx, gy) and cells.get((gx, gy - 1)) == ("full", main_sid) and cells.get((gx, gy + 1)) == ("full", main_sid):
                        cells.pop((gx, gy), None)
                        pset.add((gx, gy))

    # 2. Overhead ceiling cross-beams (walkable soffits, ceil_h - 24)
    if (w >= 14 or h >= 14) and (room.ceil_h - room.floor_h >= 144) and rng.random() < 0.72:
        beam_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.ceil_h - 24,
            floor_tex=theme.floor_secondary[0],
            ceil_tex=theme.corridor_ceil[0],
            light=max(96, room.light - 12),
            role="beam",
            room_id=room.room_id,
            theme_name=room.theme_name,
            wall_tex=theme.trim_upper,
        )
        stamped_any = False
        if w >= h and w >= 14:
            beam_xs = [room.gx0 + w // 3, room.gx0 + (2 * w) // 3 - 1] if w >= 18 else [(room.gx0 + room.gx1) // 2 - 1]
            for bx in beam_xs:
                for gx in (bx, bx + 1):
                    for gy in range(room.gy0 + 1, room.gy1 - 1):
                        if cells.get((gx, gy)) == ("full", main_sid):
                            cells[(gx, gy)] = ("full", beam_sid)
                            stamped_any = True
        elif h >= 14:
            beam_ys = [room.gy0 + h // 3, room.gy0 + (2 * h) // 3 - 1] if h >= 18 else [(room.gy0 + room.gy1) // 2 - 1]
            for by in beam_ys:
                for gy in (by, by + 1):
                    for gx in range(room.gx0 + 1, room.gx1 - 1):
                        if cells.get((gx, gy)) == ("full", main_sid):
                            cells[(gx, gy)] = ("full", beam_sid)
                            stamped_any = True
        if not stamped_any:
            pass

    # 3. Contrasting central floor runner on standard / pillar halls without hazard pits
    if room.role in ("standard", "pillar_hall") and not room.has_hazard and min(w, h) >= 12 and rng.random() < 0.65:
        run_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.ceil_h,
            floor_tex=theme.floor_secondary[0],
            ceil_tex=ceil_t,
            light=min(240, room.light + 8),
            role="room",
            room_id=room.room_id,
            theme_name=room.theme_name,
            wall_tex=wall_t,
        )
        for gx in range(room.gx0 + 3, room.gx1 - 3):
            for gy in range(room.gy0 + 3, room.gy1 - 3):
                if cells.get((gx, gy)) == ("full", main_sid):
                    cells[(gx, gy)] = ("full", run_sid)


def _stamp_overlook_hall(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    balcony_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Stamp a split-level overlook hall with a +48u sniper balcony and 16u-step ascending stairs."""
    if room.width_cells < 14 or room.height_cells < 14:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    sectors[main_sid].ceil_h = room.ceil_h

    def _area_clear(x0: int, y0: int, x1: int, y1: int, pad: int = 0) -> bool:
        for px, py in portal_cells:
            if (x0 - pad) <= px < (x1 + pad) and (y0 - pad) <= py < (y1 + pad):
                return False
        return True

    # Find a portal-free wall side for the 3-cell-deep balcony (+1-cell portal buffer)
    chosen_side: str | None = None
    bal_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    for side in ("N", "S", "E", "W"):
        if side == "N":
            rect = (room.gx0, room.gy1 - 3, room.gx1, room.gy1)
        elif side == "S":
            rect = (room.gx0, room.gy0, room.gx1, room.gy0 + 3)
        elif side == "E":
            rect = (room.gx1 - 3, room.gy0, room.gx1, room.gy1)
        else:
            rect = (room.gx0, room.gy0, room.gx0 + 3, room.gy1)
        if _area_clear(*rect, pad=1):
            chosen_side = side
            bal_rect = rect
            break
    if chosen_side is None:
        return False

    ceil_tex = SKY_FLAT if room.is_outdoor else theme.light_flat
    bal_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 48,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=ceil_tex,
        light=min(248, room.light + 24),
        role="balcony",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    st32_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 32,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(240, room.light + 16),
        role="stair",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    st16_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(232, room.light + 8),
        role="stair",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    bset: set[tuple[int, int]] = set()
    for gx in range(bal_rect[0], bal_rect[2]):
        for gy in range(bal_rect[1], bal_rect[3]):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", bal_sid)
                bset.add((gx, gy))
    if bset:
        balcony_cells_map[room.room_id] = bset

    # Stamp 4-cell-wide, 2-cell-deep ascending stair landings (+16 -> +32 -> +48) clear of portals
    stair_w = 4
    if chosen_side in ("N", "S"):
        candidates_x = sorted(
            range(room.gx0 + 2, room.gx1 - stair_w - 1),
            key=lambda x: abs(x + stair_w * 0.5 - (room.gx0 + room.gx1) * 0.5),
        )
        for sx0 in candidates_x:
            if chosen_side == "N":
                r32 = (sx0, room.gy1 - 5, sx0 + stair_w, room.gy1 - 3)
                r16 = (sx0, room.gy1 - 7, sx0 + stair_w, room.gy1 - 5)
            else:
                r32 = (sx0, room.gy0 + 3, sx0 + stair_w, room.gy0 + 5)
                r16 = (sx0, room.gy0 + 5, sx0 + stair_w, room.gy0 + 7)
            if _area_clear(*r32, pad=1) and _area_clear(*r16, pad=1):
                for gx in range(r32[0], r32[2]):
                    for gy in range(r32[1], r32[3]):
                        if cells.get((gx, gy), ("none",))[0] == "full":
                            cells[(gx, gy)] = ("full", st32_sid)
                for gx in range(r16[0], r16[2]):
                    for gy in range(r16[1], r16[3]):
                        if cells.get((gx, gy), ("none",))[0] == "full":
                            cells[(gx, gy)] = ("full", st16_sid)
                break
    else:
        candidates_y = sorted(
            range(room.gy0 + 2, room.gy1 - stair_w - 1),
            key=lambda y: abs(y + stair_w * 0.5 - (room.gy0 + room.gy1) * 0.5),
        )
        for sy0 in candidates_y:
            if chosen_side == "E":
                r32 = (room.gx1 - 5, sy0, room.gx1 - 3, sy0 + stair_w)
                r16 = (room.gx1 - 7, sy0, room.gx1 - 5, sy0 + stair_w)
            else:
                r32 = (room.gx0 + 3, sy0, room.gx0 + 5, sy0 + stair_w)
                r16 = (room.gx0 + 5, sy0, room.gx0 + 7, sy0 + stair_w)
            if _area_clear(*r32, pad=1) and _area_clear(*r16, pad=1):
                for gx in range(r32[0], r32[2]):
                    for gy in range(r32[1], r32[3]):
                        if cells.get((gx, gy), ("none",))[0] == "full":
                            cells[(gx, gy)] = ("full", st32_sid)
                for gx in range(r16[0], r16[2]):
                    for gy in range(r16[1], r16[3]):
                        if cells.get((gx, gy), ("none",))[0] == "full":
                            cells[(gx, gy)] = ("full", st16_sid)
                break
    return True


def _stamp_boss_arena(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    boss_dais_pos_map: dict[int, tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Stamp a finale boss arena: soaring ceiling, sunken battle ring, 4 cover monoliths, bright central 4x4 dais."""
    if room.width_cells < 16 or room.height_cells < 16:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 224)
    sectors[main_sid].ceil_h = room.ceil_h

    ceil_tex = SKY_FLAT if room.is_outdoor else base_ceil_tex
    ring_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=ceil_tex,
        light=min(232, room.light + 8),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    dais_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=248,
        role="boss_dais",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    # Sunken -16u battle ring (leaves outer 2-cell flanking loop flush at room.floor_h)
    for gx in range(room.gx0 + 2, room.gx1 - 2):
        for gy in range(room.gy0 + 2, room.gy1 - 2):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", ring_sid)

    # Central bright 4x4 boss dais
    dx0 = (room.gx0 + room.gx1) // 2 - 2
    dy0 = (room.gy0 + room.gy1) // 2 - 2
    dx1, dy1 = dx0 + 4, dy0 + 4
    for gx in range(dx0, dx1):
        for gy in range(dy0, dy1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", dais_sid)
    boss_dais_pos_map[room.room_id] = (
        int(((dx0 + dx1) * 0.5) * MICRO_CELL),
        int(((dy0 + dy1) * 0.5) * MICRO_CELL),
    )

    # 4 symmetrical 2x2 cover monoliths clear of portals & central dais
    pset = pillar_cells_map.setdefault(room.room_id, set())
    monolith_origins = [
        (room.gx0 + 3, room.gy0 + 3),
        (room.gx1 - 5, room.gy0 + 3),
        (room.gx0 + 3, room.gy1 - 5),
        (room.gx1 - 5, room.gy1 - 5),
    ]
    for mx, my in monolith_origins:
        if any(abs(mx - px) <= 3 and abs(my - py) <= 3 for px, py in portal_cells):
            continue
        if (mx + 2 > dx0 - 1 and mx < dx1 + 1) and (my + 2 > dy0 - 1 and my < dy1 + 1):
            continue
        for ix in range(2):
            for iy in range(2):
                c = (mx + ix, my + iy)
                cells.pop(c, None)
                pset.add(c)
    return True


def _stamp_grand_plaza(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    portal_cells: set[tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
) -> bool:
    """Monumental sky plaza with 3-cell roofed perimeter colonnade, spaced piers, and enterable central pavilion."""
    if room.width_cells < 24 or room.height_cells < 24:
        return False
    theme = get_theme(theme_name)
    room.is_outdoor = True
    room.ceil_h = max(room.ceil_h, room.floor_h + 256)
    sectors[main_sid].ceil_h = room.ceil_h
    sectors[main_sid].ceil_tex = SKY_FLAT
    sectors[main_sid].floor_tex = theme.outdoor_floor

    colon_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.floor_h + 160,
        floor_tex=theme.floor_primary[0],
        ceil_tex=theme.ceil_primary[0],
        light=max(144, room.light - 32),
        role="room",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    pav_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.floor_h + 152,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=theme.ceil_primary[0],
        light=max(152, room.light - 16),
        role="room",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    plinth_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT,
        light=240,
        role="skylight",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )

    # Outer 3-cell roofed perimeter colonnade
    rim = 3
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if gx < room.gx0 + rim or gx >= room.gx1 - rim or gy < room.gy0 + rim or gy >= room.gy1 - rim:
                if cells.get((gx, gy), ("none",))[0] == "full":
                    cells[(gx, gy)] = ("full", colon_sid)

    # Symmetrical 2x2 colonnade piers along inner rim (skip near portals)
    pset = pillar_cells_map.setdefault(room.room_id, set())

    def _clear_portal_2(ox: int, oy: int, dist: int = 3) -> bool:
        return not any(abs(ox + ix - px) <= dist and abs(oy + iy - py) <= dist for ix in (0, 1) for iy in (0, 1) for px, py in portal_cells)

    pier_coords: list[tuple[int, int]] = []
    xs_span = list(range(room.gx0 + 3, room.gx1 - 4, 6))
    ys_span = list(range(room.gy0 + 3, room.gy1 - 4, 6))
    for px in xs_span:
        pier_coords.append((px, room.gy0 + 2))
        pier_coords.append((px, room.gy1 - 4))
    for py in ys_span:
        pier_coords.append((room.gx0 + 2, py))
        pier_coords.append((room.gx1 - 4, py))

    for px, py in set(pier_coords):
        if _clear_portal_2(px, py, dist=3):
            for ix in (0, 1):
                for iy in (0, 1):
                    c = (px + ix, py + iy)
                    if c in cells:
                        cells.pop(c, None)
                        pset.add(c)

    # Enterable freestanding central pavilion (10x10 on >=28x28, else 8x8)
    ps = 10 if min(room.width_cells, room.height_cells) >= 28 else 8
    pvx0 = (room.gx0 + room.gx1 - ps) // 2
    pvy0 = (room.gy0 + room.gy1 - ps) // 2
    pvx1, pvy1 = pvx0 + ps, pvy0 + ps
    for gx in range(pvx0, pvx1):
        for gy in range(pvy0, pvy1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", pav_sid)
    # 4 corner 2x2 pavilion piers
    for cx, cy in (
        (pvx0, pvy0),
        (pvx1 - 2, pvy0),
        (pvx0, pvy1 - 2),
        (pvx1 - 2, pvy1 - 2),
    ):
        for ix in (0, 1):
            for iy in (0, 1):
                c = (cx + ix, cy + iy)
                if c in cells:
                    cells.pop(c, None)
                    pset.add(c)
    # Central +16u skylight plinth (2x2)
    mx = (pvx0 + pvx1) // 2 - 1
    my = (pvy0 + pvy1) // 2 - 1
    for ix in (0, 1):
        for iy in (0, 1):
            cells[(mx + ix, my + iy)] = ("full", plinth_sid)
    return True


def _stamp_concentric_ring(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    boss_dais_pos_map: dict[int, tuple[int, int]],
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Monumental concentric octagonal colonnaded ring wrapping a sunken inner arena and central dais."""
    if room.width_cells < 24 or room.height_cells < 24:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 224)
    sectors[main_sid].ceil_h = room.ceil_h
    ceil_tex = SKY_FLAT if room.is_outdoor else base_ceil_tex

    # Deep 45° outer octagonal chamfer (skipping corners near portals)
    chamfer = 5 if min(room.width_cells, room.height_cells) >= 28 else 4
    corners = [
        (room.gx0, room.gy0, 1, 1, "NE"),
        (room.gx1 - 1, room.gy0, -1, 1, "NW"),
        (room.gx0, room.gy1 - 1, 1, -1, "SE"),
        (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW"),
    ]
    for cx, cy, sx, sy, tri_kind in corners:
        if _room_has_portal_near(room, cx, cy, chamfer + 1, portal_cells):
            continue
        for dx in range(chamfer):
            for dy in range(chamfer):
                gx, gy = cx + sx * dx, cy + sy * dy
                s = dx + dy
                if s < chamfer - 1:
                    cells.pop((gx, gy), None)
                elif s == chamfer - 1:
                    cells[(gx, gy)] = ("tri", tri_kind, main_sid)

    ring_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=ceil_tex,
        light=max(112, room.light - 16),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    dais_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=240,
        role="boss_dais" if room.is_boss_arena else "arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )

    inset = 5
    ax0, ay0 = room.gx0 + inset, room.gy0 + inset
    ax1, ay1 = room.gx1 - inset, room.gy1 - inset
    mid_x = (room.gx0 + room.gx1) // 2
    mid_y = (room.gy0 + room.gy1) // 2
    inner_ch = 3
    for gx in range(ax0, ax1):
        for gy in range(ay0, ay1):
            # Keep 4 cardinal causeways (3 cells wide) flush at room.floor_h
            if abs(gx - mid_x) <= 1 or abs(gy - mid_y) <= 1:
                continue
            dx_c = min(gx - ax0, ax1 - 1 - gx)
            dy_c = min(gy - ay0, ay1 - 1 - gy)
            if dx_c + dy_c < inner_ch:
                continue
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", ring_sid)

    # Central 6x6 chamfered command dais (+16u, stepped from 0u cardinal causeways)
    dx0, dx1 = mid_x - 3, mid_x + 3
    dy0, dy1 = mid_y - 3, mid_y + 3
    for gx in range(dx0, dx1):
        for gy in range(dy0, dy1):
            if (gx in (dx0, dx1 - 1)) and (gy in (dy0, dy1 - 1)):
                continue
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", dais_sid)
    boss_dais_pos_map[room.room_id] = (mid_x * MICRO_CELL, mid_y * MICRO_CELL)

    # 8 symmetrical 2x2 colonnade pillars along outer edge of inner ring
    pset = pillar_cells_map.setdefault(room.room_id, set())
    ring_piers = [
        (ax0 - 1, ay0 + 2), (ax1 - 1, ay0 + 2),
        (ax0 - 1, ay1 - 4), (ax1 - 1, ay1 - 4),
        (ax0 + 2, ay0 - 1), (ax1 - 4, ay0 - 1),
        (ax0 + 2, ay1 - 1), (ax1 - 4, ay1 - 1),
    ]
    for px, py in ring_piers:
        if any(abs(px + ix - qx) <= 2 and abs(py + iy - qy) <= 2 for ix in (0, 1) for iy in (0, 1) for qx, qy in portal_cells):
            continue
        if any(abs(px - mid_x) <= 2 and abs(py - mid_y) <= 2 for _ in (0,)):
            continue
        for ix in (0, 1):
            for iy in (0, 1):
                c = (px + ix, py + iy)
                if c in cells and cells[c][0] == "full":
                    cells.pop(c, None)
                    pset.add(c)
    return True


def _stamp_cross_bridge_hall(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    boss_dais_pos_map: dict[int, tuple[int, int]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Monumental sunken canyon hall spanned by raised intersecting N-S and E-W cross-bridges."""
    if room.width_cells < 22 or room.height_cells < 22:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 224)
    sectors[main_sid].ceil_h = room.ceil_h
    ceil_tex = SKY_FLAT if room.is_outdoor else base_ceil_tex

    pit_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 32,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=ceil_tex,
        light=max(104, room.light - 24),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    step_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=ceil_tex,
        light=room.light,
        role="stair",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    span_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=min(240, room.light + 32),
        role="room",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    hub_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=248,
        role="boss_dais" if room.is_boss_arena else "arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )

    mid_x = (room.gx0 + room.gx1) // 2
    mid_y = (room.gy0 + room.gy1) // 2

    # Sunken canyon interior (leaves 2-cell flush outer perimeter rim)
    for gx in range(room.gx0 + 2, room.gx1 - 2):
        for gy in range(room.gy0 + 2, room.gy1 - 2):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", pit_sid)

    # Intersecting N-S and E-W cross-bridges (4 cells wide)
    for gx in range(room.gx0 + 2, room.gx1 - 2):
        for gy in range(mid_y - 2, mid_y + 2):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", span_sid)
    for gy in range(room.gy0 + 2, room.gy1 - 2):
        for gx in range(mid_x - 2, mid_x + 2):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", span_sid)

    # Central 6x6 chamfered hub dais (+16u)
    for gx in range(mid_x - 3, mid_x + 3):
        for gy in range(mid_y - 3, mid_y + 3):
            if (gx in (mid_x - 3, mid_x + 2)) and (gy in (mid_y - 3, mid_y + 2)):
                continue
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", hub_sid)
    boss_dais_pos_map[room.room_id] = (mid_x * MICRO_CELL, mid_y * MICRO_CELL)

    # 4 escape stair landings (-16u) tucked into each sunken quadrant against the outer walkway
    quad_steps = [
        (room.gx0 + 2, room.gy0 + 2),
        (room.gx1 - 4, room.gy0 + 2),
        (room.gx0 + 2, room.gy1 - 4),
        (room.gx1 - 4, room.gy1 - 4),
    ]
    for sx0, sy0 in quad_steps:
        for ix in (0, 1):
            for iy in (0, 1):
                c = (sx0 + ix, sy0 + iy)
                if cells.get(c, ("none",))[0] == "full":
                    cells[c] = ("full", step_sid)
    return True


def _stamp_watchtower_court(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    balcony_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Symmetrical outdoor courtyard with 4 corner +32u watchtowers, +16u access steps, and sunken court ring."""
    if room.width_cells < 20 or room.height_cells < 20:
        return False
    theme = get_theme(theme_name)
    room.is_outdoor = True
    room.ceil_h = max(room.ceil_h, room.floor_h + 256)
    sectors[main_sid].ceil_h = room.ceil_h
    sectors[main_sid].ceil_tex = SKY_FLAT
    sectors[main_sid].floor_tex = theme.outdoor_floor

    tower_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 32,
        ceil_h=room.floor_h + 176,
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.ceil_primary[0],
        light=max(168, room.light - 16),
        role="balcony",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    step_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT,
        light=room.light,
        role="stair",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    ring_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=SKY_FLAT,
        light=room.light,
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    bal_set = balcony_cells_map.setdefault(room.room_id, set())
    towers = [
        (room.gx0, room.gy0, room.gx0 + 4, room.gy0 + 1),            # SW tower + E-facing step
        (room.gx1 - 4, room.gy0, room.gx1 - 6, room.gy0 + 1),        # SE tower + W-facing step
        (room.gx0, room.gy1 - 4, room.gx0 + 4, room.gy1 - 3),        # NW tower + E-facing step
        (room.gx1 - 4, room.gy1 - 4, room.gx1 - 6, room.gy1 - 3),    # NE tower + W-facing step
    ]
    for tx0, ty0, sx0, sy0 in towers:
        if any(
            tx0 - 2 <= px < tx0 + 6 and ty0 - 2 <= py < ty0 + 6
            for px, py in portal_cells
        ):
            continue
        for ix in range(4):
            for iy in range(4):
                c = (tx0 + ix, ty0 + iy)
                if cells.get(c, ("none",))[0] == "full":
                    cells[c] = ("full", tower_sid)
                    bal_set.add(c)
        for ix in (0, 1):
            for iy in (0, 1):
                sc = (sx0 + ix, sy0 + iy)
                if cells.get(sc, ("none",))[0] == "full":
                    cells[sc] = ("full", step_sid)

    # Central sunken stone ring (-16u) with flush 2x2 central plinth
    mid_x = (room.gx0 + room.gx1) // 2
    mid_y = (room.gy0 + room.gy1) // 2
    for gx in range(mid_x - 3, mid_x + 3):
        for gy in range(mid_y - 3, mid_y + 3):
            if mid_x - 1 <= gx < mid_x + 1 and mid_y - 1 <= gy < mid_y + 1:
                continue
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", ring_sid)
    return True


def _stamp_flared_bastion(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """45-degree flared trapezoidal bastion fortress with raised +16u command deck and twin piers."""
    if room.width_cells < 18 or room.height_cells < 18:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    sectors[main_sid].ceil_h = room.ceil_h
    ceil_tex = SKY_FLAT if room.is_outdoor else base_ceil_tex

    prow_ch = min(6, min(room.width_cells, room.height_cells) // 3)
    back_ch = 2

    # Choose a portal-free end for the deep 45° bastion prow
    sides_cfg = [
        ("N", [(room.gx0, room.gy1 - 1, 1, -1, "SE"), (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW")],
              [(room.gx0, room.gy0, 1, 1, "NE"), (room.gx1 - 1, room.gy0, -1, 1, "NW")]),
        ("S", [(room.gx0, room.gy0, 1, 1, "NE"), (room.gx1 - 1, room.gy0, -1, 1, "NW")],
              [(room.gx0, room.gy1 - 1, 1, -1, "SE"), (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW")]),
        ("E", [(room.gx1 - 1, room.gy0, -1, 1, "NW"), (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW")],
              [(room.gx0, room.gy0, 1, 1, "NE"), (room.gx0, room.gy1 - 1, 1, -1, "SE")]),
        ("W", [(room.gx0, room.gy0, 1, 1, "NE"), (room.gx0, room.gy1 - 1, 1, -1, "SE")],
              [(room.gx1 - 1, room.gy0, -1, 1, "NW"), (room.gx1 - 1, room.gy1 - 1, -1, -1, "SW")]),
    ]
    chosen_side = "N"
    prow_corners, back_corners = sides_cfg[0][1], sides_cfg[0][2]
    for s_name, pc, bc in sides_cfg:
        if all(not _room_has_portal_near(room, cx, cy, prow_ch + 1, portal_cells) for cx, cy, _sx, _sy, _tk in pc):
            chosen_side, prow_corners, back_corners = s_name, pc, bc
            break

    for cx, cy, sx, sy, tri_kind in prow_corners:
        if _room_has_portal_near(room, cx, cy, prow_ch + 1, portal_cells):
            continue
        for dx in range(prow_ch):
            for dy in range(prow_ch):
                gx, gy = cx + sx * dx, cy + sy * dy
                if dx + dy < prow_ch - 1:
                    cells.pop((gx, gy), None)
                elif dx + dy == prow_ch - 1:
                    cells[(gx, gy)] = ("tri", tri_kind, main_sid)
    for cx, cy, sx, sy, tri_kind in back_corners:
        if _room_has_portal_near(room, cx, cy, back_ch + 1, portal_cells):
            continue
        for dx in range(back_ch):
            for dy in range(back_ch):
                gx, gy = cx + sx * dx, cy + sy * dy
                if dx + dy < back_ch - 1:
                    cells.pop((gx, gy), None)
                elif dx + dy == back_ch - 1:
                    cells[(gx, gy)] = ("tri", tri_kind, main_sid)

    deck_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if room.is_outdoor else theme.light_flat,
        light=min(240, room.light + 24),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    mid_x = (room.gx0 + room.gx1) // 2
    mid_y = (room.gy0 + room.gy1) // 2
    if chosen_side == "N":
        dx0, dy0, dx1, dy1 = room.gx0 + 4, mid_y, room.gx1 - 4, room.gy1 - 4
    elif chosen_side == "S":
        dx0, dy0, dx1, dy1 = room.gx0 + 4, room.gy0 + 4, room.gx1 - 4, mid_y
    elif chosen_side == "E":
        dx0, dy0, dx1, dy1 = mid_x, room.gy0 + 4, room.gx1 - 4, room.gy1 - 4
    else:
        dx0, dy0, dx1, dy1 = room.gx0 + 4, room.gy0 + 4, mid_x, room.gy1 - 4

    for gx in range(dx0, dx1):
        for gy in range(dy0, dy1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", deck_sid)

    # Twin symmetrical 2x2 solid bastion piers flanking deck center
    pset = pillar_cells_map.setdefault(room.room_id, set())
    if chosen_side in ("N", "S"):
        piers = [(mid_x - 5, mid_y - 1), (mid_x + 3, mid_y - 1)]
    else:
        piers = [(mid_x - 1, mid_y - 5), (mid_x - 1, mid_y + 3)]
    for px, py in piers:
        if any(abs(px + ix - qx) <= 2 and abs(py + iy - qy) <= 2 for ix in (0, 1) for iy in (0, 1) for qx, qy in portal_cells):
            continue
        for ix in (0, 1):
            for iy in (0, 1):
                c = (px + ix, py + iy)
                if cells.get(c, ("none",))[0] == "full":
                    cells.pop(c, None)
                    pset.add(c)
    return True


def _stamp_causeway_nave(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    portal_cells: set[tuple[int, int]],
) -> bool:
    """Symmetrical temple basilica split by a raised bright central causeway over sunken side aisles."""
    if not ((room.width_cells >= 18 and room.height_cells >= 16) or (room.width_cells >= 16 and room.height_cells >= 18)):
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    sectors[main_sid].ceil_h = room.ceil_h
    horiz = room.width_cells >= room.height_cells

    aisle_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=base_ceil_tex,
        light=max(104, room.light - 16),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    nave_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h + 32,
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.light_flat,
        light=min(240, room.light + 32),
        role="room",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )
    apse_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16,
        ceil_h=room.ceil_h + 32,
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.light_flat,
        light=248,
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.support_tex,
    )

    mid_x = (room.gx0 + room.gx1) // 2
    mid_y = (room.gy0 + room.gy1) // 2
    pset = pillar_cells_map.setdefault(room.room_id, set())

    if horiz:
        for gx in range(room.gx0 + 2, room.gx1 - 2):
            for gy in range(room.gy0 + 2, room.gy1 - 2):
                if cells.get((gx, gy), ("none",))[0] != "full":
                    continue
                if mid_y - 2 <= gy < mid_y + 2:
                    cells[(gx, gy)] = ("full", nave_sid)
                else:
                    cells[(gx, gy)] = ("full", aisle_sid)
        for gx in range(room.gx1 - 5, room.gx1 - 2):
            for gy in range(mid_y - 2, mid_y + 2):
                if cells.get((gx, gy), ("none",))[0] == "full":
                    cells[(gx, gy)] = ("full", apse_sid)
        for px in range(room.gx0 + 4, room.gx1 - 6, 5):
            for py in (mid_y - 4, mid_y + 2):
                if any(abs(px + ix - qx) <= 2 and abs(py + iy - qy) <= 2 for ix in (0, 1) for iy in (0, 1) for qx, qy in portal_cells):
                    continue
                for ix in (0, 1):
                    for iy in (0, 1):
                        c = (px + ix, py + iy)
                        if cells.get(c, ("none",))[0] == "full":
                            cells.pop(c, None)
                            pset.add(c)
    else:
        for gx in range(room.gx0 + 2, room.gx1 - 2):
            for gy in range(room.gy0 + 2, room.gy1 - 2):
                if cells.get((gx, gy), ("none",))[0] != "full":
                    continue
                if mid_x - 2 <= gx < mid_x + 2:
                    cells[(gx, gy)] = ("full", nave_sid)
                else:
                    cells[(gx, gy)] = ("full", aisle_sid)
        for gy in range(room.gy1 - 5, room.gy1 - 2):
            for gx in range(mid_x - 2, mid_x + 2):
                if cells.get((gx, gy), ("none",))[0] == "full":
                    cells[(gx, gy)] = ("full", apse_sid)
        for py in range(room.gy0 + 4, room.gy1 - 6, 5):
            for px in (mid_x - 4, mid_x + 2):
                if any(abs(px + ix - qx) <= 2 and abs(py + iy - qy) <= 2 for ix in (0, 1) for iy in (0, 1) for qx, qy in portal_cells):
                    continue
                for ix in (0, 1):
                    for iy in (0, 1):
                        c = (px + ix, py + iy)
                        if cells.get(c, ("none",))[0] == "full":
                            cells.pop(c, None)
                            pset.add(c)
    return True


def _stamp_cavern(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    floor_tex: str,
    ceil_tex: str,
    portal_cells: set[tuple[int, int]],
    pillar_cells: dict[int, set[tuple[int, int]]],
    hazard_cells: dict[int, set[tuple[int, int]]],
    config: MapConfig,
    rng: random.Random,
) -> bool:
    """Organic jagged rock cavern with 45° corners, terraced floor/ceiling, stalagmites & optional fissure."""
    w, h = room.width_cells, room.height_cells
    if w < 14 or h < 14:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 144)
    sectors[main_sid].ceil_h = room.ceil_h
    cx = (room.gx0 + room.gx1 - 1) * 0.5
    cy = (room.gy0 + room.gy1 - 1) * 0.5
    rx = w * 0.5
    ry = h * 0.5

    def _near_portal(gx: int, gy: int, dist: int = 3) -> bool:
        return any(abs(gx - px) <= dist and abs(gy - py) <= dist for px, py in portal_cells)

    # 1. Carve jagged rock perimeter & 45° triangle rock corners (strictly preserving portals)
    cut_set: set[tuple[int, int]] = set()
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if _near_portal(gx, gy, 3):
                continue
            dx = (gx - cx) / max(1.0, rx)
            dy = (gy - cy) / max(1.0, ry)
            r_ell = dx * dx + dy * dy
            on_edge = (
                gx in (room.gx0, room.gx1 - 1)
                or gy in (room.gy0, room.gy1 - 1)
            )
            jag = 0.08 * (((gx * 7 + gy * 13 + room.room_id * 5) % 5) - 2)
            if r_ell > 1.08 + jag:
                cells.pop((gx, gy), None)
                cut_set.add((gx, gy))
            elif on_edge and rng.random() < 0.16:
                cells.pop((gx, gy), None)
                cut_set.add((gx, gy))

    # Fill crisp 45° rock bevels where two adjacent orthogonal sides are cut out
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if (gx, gy) in cut_set or _near_portal(gx, gy, 2):
                continue
            if cells.get((gx, gy)) != ("full", main_sid):
                continue
            n_cut = (gx, gy + 1) in cut_set
            s_cut = (gx, gy - 1) in cut_set
            e_cut = (gx + 1, gy) in cut_set
            w_cut = (gx - 1, gy) in cut_set
            # Never cut if 3+ sides removed (keep solid silhouette)
            if sum((n_cut, s_cut, e_cut, w_cut)) != 2:
                continue
            if s_cut and w_cut:
                cells[(gx, gy)] = ("tri", "NE", main_sid)
            elif s_cut and e_cut:
                cells[(gx, gy)] = ("tri", "NW", main_sid)
            elif n_cut and w_cut:
                cells[(gx, gy)] = ("tri", "SE", main_sid)
            elif n_cut and e_cut:
                cells[(gx, gy)] = ("tri", "SW", main_sid)

    # 2. Smooth 16u rock overhang outer terrace and vaulted center (never >16u adjacent floor step)
    outer_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=max(room.floor_h + 112, room.ceil_h - 16),
        floor_tex=theme.outdoor_floor,
        ceil_tex=ceil_tex,
        light=max(88, room.light - 16),
        role="room",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    basin_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h + 16,
        floor_tex=floor_tex,
        ceil_tex=ceil_tex,
        light=min(224, room.light + 8),
        role="arena_tier",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            ent = cells.get((gx, gy))
            if ent is None or ent[0] != "full" or ent[-1] != main_sid or _near_portal(gx, gy, 1):
                continue
            dx = (gx - cx) / max(1.0, rx)
            dy = (gy - cy) / max(1.0, ry)
            r_ell = dx * dx + dy * dy
            if r_ell <= 0.28:
                cells[(gx, gy)] = ("full", basin_sid)
            elif r_ell >= 0.72:
                cells[(gx, gy)] = ("full", outer_sid)

    # 3. 2-3 irregular 2x2 stalagmite rock pillars with wide clearance
    pset = pillar_cells.setdefault(room.room_id, set())
    cand_offsets = [(-w // 5, -h // 5), (w // 5, h // 5), (-w // 5, h // 5), (w // 5, -h // 5)]
    rng.shuffle(cand_offsets)
    placed_st = 0
    for ox, oy in cand_offsets:
        if placed_st >= (3 if min(w, h) >= 18 else 2):
            break
        px0 = int(round(cx + ox))
        py0 = int(round(cy + oy))
        st_cells = [(px0 + ix, py0 + iy) for ix in (0, 1) for iy in (0, 1)]
        if any(
            c not in cells
            or cells[c][0] != "full"
            or _near_portal(c[0], c[1], 3)
            or any(abs(c[0] - p[0]) <= 2 and abs(c[1] - p[1]) <= 2 for p in pset)
            for c in st_cells
        ):
            continue
        for c in st_cells:
            cells.pop(c, None)
            pset.add(c)
        placed_st += 1

    # 4. Optional shallow recessed hazard fissure along a safe interior strip (hell/fortress/industrial)
    if config.include_hazards and theme_name in ("hell", "fortress", "industrial") and w >= 16 and h >= 16:
        f_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h - 16,
            ceil_h=room.ceil_h + 16,
            floor_tex=theme.hazard_flat,
            ceil_tex=ceil_tex,
            light=min(224, room.light + 16),
            special=theme.hazard_special,
            role="hazard",
            room_id=room.room_id,
            theme_name=theme_name,
            wall_tex=wall_tex,
        )
        hset = hazard_cells.setdefault(room.room_id, set())
        fy = int(round(cy))
        fx0 = int(round(cx)) - 2
        fissure = [(fx0 + i, fy) for i in range(4)]
        if all(cells.get(c) is not None and cells[c][0] == "full" and c not in pset and not _near_portal(c[0], c[1], 3) for c in fissure):
            for c in fissure:
                cells[c] = ("full", f_sid)
                hset.add(c)

    return True


def _stamp_rotunda(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    floor_tex: str,
    ceil_tex: str,
    portal_cells: set[tuple[int, int]],
    balcony_cells: dict[int, set[tuple[int, int]]],
    pedestal_positions: dict[int, tuple[int, int]],
    config: MapConfig,
) -> bool:
    """Circular rotunda with stepped 45° perimeter, curved 4-step arc staircase to crescent balcony, and oculus."""
    w, h = room.width_cells, room.height_cells
    if w < 16 or h < 16:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    sectors[main_sid].ceil_h = room.ceil_h
    cx = (room.gx0 + room.gx1 - 1) * 0.5
    cy = (room.gy0 + room.gy1 - 1) * 0.5
    rx = w * 0.5
    ry = h * 0.5

    def _near_portal(gx: int, gy: int, dist: int = 2) -> bool:
        return any(abs(gx - px) <= dist and abs(gy - py) <= dist for px, py in portal_cells)

    # 1. Stepped-circular ellipse mask preserving portal access
    cut_set: set[tuple[int, int]] = set()
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if _near_portal(gx, gy, 2):
                continue
            dx = (gx - cx) / max(1.0, rx)
            dy = (gy - cy) / max(1.0, ry)
            if dx * dx + dy * dy > 1.02:
                cells.pop((gx, gy), None)
                cut_set.add((gx, gy))

    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if (gx, gy) in cut_set or _near_portal(gx, gy, 2):
                continue
            if cells.get((gx, gy)) != ("full", main_sid):
                continue
            n_cut = (gx, gy + 1) in cut_set
            s_cut = (gx, gy - 1) in cut_set
            e_cut = (gx + 1, gy) in cut_set
            w_cut = (gx - 1, gy) in cut_set
            if sum((n_cut, s_cut, e_cut, w_cut)) != 2:
                continue
            if s_cut and w_cut:
                cells[(gx, gy)] = ("tri", "NE", main_sid)
            elif s_cut and e_cut:
                cells[(gx, gy)] = ("tri", "NW", main_sid)
            elif n_cut and w_cut:
                cells[(gx, gy)] = ("tri", "SE", main_sid)
            elif n_cut and e_cut:
                cells[(gx, gy)] = ("tri", "SW", main_sid)

    # 2. Pick portal-free quadrant center angle for sweeping curved arc staircase & +48u crescent balcony
    import math
    best_ang = math.pi * 0.5
    best_score = -1.0
    for cand_deg in (0, 90, 180, 270):
        ang = math.radians(cand_deg)
        tx = cx + math.cos(ang) * rx * 0.78
        ty = cy + math.sin(ang) * ry * 0.78
        score = min((math.hypot(tx - px, ty - py) for px, py in portal_cells), default=99.0)
        if score > best_score:
            best_score = score
            best_ang = ang

    step1_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex, light=room.light,
        role="stair", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    step2_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 32, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex, light=min(224, room.light + 8),
        role="stair", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    balc_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 48, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex, light=min(224, room.light + 16),
        role="balcony", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    bset = balcony_cells.setdefault(room.room_id, set())
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if cells.get((gx, gy)) != ("full", main_sid) or _near_portal(gx, gy, 2):
                continue
            dx = (gx - cx) / max(1.0, rx)
            dy = (gy - cy) / max(1.0, ry)
            r_norm = math.hypot(dx, dy)
            if not (0.64 <= r_norm <= 0.96):
                continue
            ang = math.atan2(dy, dx)
            delta = abs((ang - best_ang + math.pi) % (2.0 * math.pi) - math.pi)
            if delta <= 0.42:
                cells[(gx, gy)] = ("full", balc_sid)
                bset.add((gx, gy))
            elif delta <= 0.62:
                cells[(gx, gy)] = ("full", step2_sid)
            elif delta <= 0.80:
                cells[(gx, gy)] = ("full", step1_sid)

    if bset:
        bx = int(sum((c[0] + 0.5) * MICRO_CELL for c in bset) / len(bset))
        by = int(sum((c[1] + 0.5) * MICRO_CELL for c in bset) / len(bset))
        pedestal_positions[room.room_id] = (bx, by)

    # 3. Bright central circular oculus + 1-cell light-gradient halo
    use_sky = config.include_outdoor
    oc_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h + 48,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT if use_sky else theme.light_flat,
        light=min(240, room.light + 56),
        role="skylight" if use_sky else "light",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    halo_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h,
        floor_tex=floor_tex,
        ceil_tex=ceil_tex,
        light=min(224, room.light + 24),
        role="light_halo",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if cells.get((gx, gy)) != ("full", main_sid):
                continue
            dx = (gx - cx) / max(1.0, rx)
            dy = (gy - cy) / max(1.0, ry)
            r_norm = math.hypot(dx, dy)
            if r_norm <= 0.24:
                cells[(gx, gy)] = ("full", oc_sid)
            elif r_norm <= 0.38:
                cells[(gx, gy)] = ("full", halo_sid)

    return True


def _stamp_balcony_court(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    floor_tex: str,
    ceil_tex: str,
    portal_cells: set[tuple[int, int]],
    balcony_cells: dict[int, set[tuple[int, int]]],
    pillar_cells: dict[int, set[tuple[int, int]]],
    config: MapConfig,
) -> bool:
    """Wrap-around +48u perimeter sniper balcony with flanking stair ramps & central skylight/sky court."""
    w, h = room.width_cells, room.height_cells
    if w < 18 or h < 18:
        return False
    theme = get_theme(theme_name)
    room.ceil_h = max(room.ceil_h, room.floor_h + 192)
    sectors[main_sid].ceil_h = room.ceil_h

    def _near_portal(gx: int, gy: int, dist: int = 2) -> bool:
        return any(abs(gx - px) <= dist and abs(gy - py) <= dist for px, py in portal_cells)

    # Choose 3 perimeter walls with the fewest nearby portals
    wall_scores: list[tuple[int, str]] = []
    for side in ("N", "S", "E", "W"):
        if side == "N":
            cnt = sum(1 for px, py in portal_cells if py >= room.gy1 - 3)
        elif side == "S":
            cnt = sum(1 for px, py in portal_cells if py <= room.gy0 + 2)
        elif side == "E":
            cnt = sum(1 for px, py in portal_cells if px >= room.gx1 - 3)
        else:
            cnt = sum(1 for px, py in portal_cells if px <= room.gx0 + 2)
        wall_scores.append((cnt, side))
    wall_scores.sort()
    chosen_sides = {s for _, s in wall_scores[:3]}

    balc_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 48, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex,
        light=min(224, room.light + 16),
        role="balcony", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    bset = balcony_cells.setdefault(room.room_id, set())
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            in_band = (
                ("N" in chosen_sides and gy >= room.gy1 - 2)
                or ("S" in chosen_sides and gy < room.gy0 + 2)
                or ("E" in chosen_sides and gx >= room.gx1 - 2)
                or ("W" in chosen_sides and gx < room.gx0 + 2)
            )
            if in_band and not _near_portal(gx, gy, 2) and cells.get((gx, gy)) == ("full", main_sid):
                cells[(gx, gy)] = ("full", balc_sid)
                bset.add((gx, gy))

    if not bset:
        return False

    # Stamp 2 flanking 3-step (16/32/48) stair ramps leading from courtyard floor up to balcony edges
    ramps_made = 0
    st32_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 32, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex, light=room.light,
        role="stair", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    st16_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 16, ceil_h=room.ceil_h,
        floor_tex=theme.floor_secondary[0], ceil_tex=ceil_tex, light=room.light,
        role="stair", room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
    )
    mid_x = (room.gx0 + room.gx1) // 2 - 1
    mid_y = (room.gy0 + room.gy1) // 2 - 1
    ramp_specs = [
        ("N", [(mid_x, room.gy1 - 3), (mid_x + 1, room.gy1 - 3)], [(mid_x, room.gy1 - 4), (mid_x + 1, room.gy1 - 4)], [(mid_x, room.gy1 - 2), (mid_x + 1, room.gy1 - 2)]),
        ("S", [(mid_x, room.gy0 + 2), (mid_x + 1, room.gy0 + 2)], [(mid_x, room.gy0 + 3), (mid_x + 1, room.gy0 + 3)], [(mid_x, room.gy0 + 1), (mid_x + 1, room.gy0 + 1)]),
        ("E", [(room.gx1 - 3, mid_y), (room.gx1 - 3, mid_y + 1)], [(room.gx1 - 4, mid_y), (room.gx1 - 4, mid_y + 1)], [(room.gx1 - 2, mid_y), (room.gx1 - 2, mid_y + 1)]),
        ("W", [(room.gx0 + 2, mid_y), (room.gx0 + 2, mid_y + 1)], [(room.gx0 + 3, mid_y), (room.gx0 + 3, mid_y + 1)], [(room.gx0 + 1, mid_y), (room.gx0 + 1, mid_y + 1)]),
    ]
    for side, s32, s16, back_b in ramp_specs:
        if side not in chosen_sides or ramps_made >= 2:
            continue
        if all(c in bset for c in back_b) and all(cells.get(c) == ("full", main_sid) and not _near_portal(c[0], c[1], 1) for c in s32 + s16):
            for c in s32:
                cells[c] = ("full", st32_sid)
            for c in s16:
                cells[c] = ("full", st16_sid)
            ramps_made += 1

    # Central open sky court (or vaulted skylight atrium) + 1-cell light-spill halo
    use_sky = config.include_outdoor
    ix0, ix1 = room.gx0 + 5, room.gx1 - 5
    iy0, iy1 = room.gy0 + 5, room.gy1 - 5
    if ix1 > ix0 + 2 and iy1 > iy0 + 2:
        court_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.ceil_h + 64,
            floor_tex=theme.outdoor_floor if use_sky else floor_tex,
            ceil_tex=SKY_FLAT if use_sky else theme.light_flat,
            light=min(240, room.light + 56),
            role="skylight" if use_sky else "light",
            room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
        )
        halo_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.ceil_h,
            floor_tex=floor_tex,
            ceil_tex=ceil_tex,
            light=min(224, room.light + 24),
            role="light_halo",
            room_id=room.room_id, theme_name=theme_name, wall_tex=wall_tex,
        )
        for gx in range(ix0 - 1, ix1 + 1):
            for gy in range(iy0 - 1, iy1 + 1):
                if cells.get((gx, gy)) != ("full", main_sid):
                    continue
                if ix0 <= gx < ix1 and iy0 <= gy < iy1:
                    cells[(gx, gy)] = ("full", court_sid)
                else:
                    cells[(gx, gy)] = ("full", halo_sid)

        # 4 slender 1x1 corner support columns framing the atrium
        pset = pillar_cells.setdefault(room.room_id, set())
        for px, py in ((ix0 - 1, iy0 - 1), (ix1, iy0 - 1), (ix0 - 1, iy1), (ix1, iy1)):
            if (px, py) in cells and not _near_portal(px, py, 2) and (px, py) not in bset:
                cells.pop((px, py), None)
                pset.add((px, py))

    return True


def _stamp_computer_lab(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_floor_tex: str,
    base_ceil_tex: str,
    portal_cells: set[tuple[int, int]],
) -> None:
    """Stamp symmetrical +32 raised console/altar banks with wide aisles and bright ceiling strips."""
    if room.width_cells < 12 or room.height_cells < 12:
        return
    theme = get_theme(theme_name)
    console_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h + 32,
        ceil_h=room.ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.light_flat,
        light=min(248, room.light + 48),
        role="console",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.console_tex,
    )
    light_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.ceil_h + 16,
        floor_tex=base_floor_tex,
        ceil_tex=theme.light_flat,
        light=min(240, room.light + 40),
        role="light",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )

    # Central horizontal spine light strip
    mid_y = (room.gy0 + room.gy1) // 2 - 1
    for gx in range(room.gx0 + 2, room.gx1 - 2):
        for gy in (mid_y, mid_y + 1):
            if cells.get((gx, gy), ("none",))[0] == "full":
                cells[(gx, gy)] = ("full", light_sid)

    # Two symmetrical flanking console banks (kept >= 3 cells away from portals & walls)
    bank_w = max(2, min(4, (room.width_cells - 8) // 2))
    xs = (room.gx0 + 3, room.gx1 - 3 - bank_w)
    ys = (room.gy0 + 3, room.gy1 - 4)
    for bx in xs:
        for by in ys:
            patch = [(bx + ix, by) for ix in range(bank_w)]
            blocked = False
            for fx, fy in patch:
                if cells.get((fx, fy), ("none",))[0] != "full":
                    blocked = True
                    break
                if any(abs(fx - px) <= 2 and abs(fy - py) <= 2 for px, py in portal_cells):
                    blocked = True
                    break
            if not blocked:
                for c in patch:
                    cells[c] = ("full", console_sid)


def _stamp_hazard_pit(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    theme_name: str,
    wall_tex: str,
    base_ceil_tex: str,
    pillar_set: set[tuple[int, int]],
    hazard_cells_map: dict[int, set[tuple[int, int]]],
) -> None:
    """Stamp a lowered -16 damaging hazard pit with >= 3-cell safe perimeter walkway."""
    if room.width_cells < 14 or room.height_cells < 14:
        return
    theme = get_theme(theme_name)
    margin = 3  # 96-unit wide safe walkway around entire pit!
    hx0 = room.gx0 + margin
    hy0 = room.gy0 + margin
    hx1 = room.gx1 - margin
    hy1 = room.gy1 - margin
    pit_cells: list[tuple[int, int]] = []
    # Leave center island if large enough so players can cross cleanly or fight on island!
    cx_lo = (room.gx0 + room.gx1) // 2 - 1
    cx_hi = cx_lo + 2
    cy_lo = (room.gy0 + room.gy1) // 2 - 1
    cy_hi = cy_lo + 2
    make_island = (hx1 - hx0 >= 8 and hy1 - hy0 >= 8)
    for gx in range(hx0, hx1):
        for gy in range(hy0, hy1):
            if (gx, gy) in pillar_set:
                continue
            if make_island and cx_lo <= gx < cx_hi and cy_lo <= gy < cy_hi:
                continue
            entry = cells.get((gx, gy))
            if entry and entry[0] == "full":
                pit_cells.append((gx, gy))
    if len(pit_cells) < 8:
        return
    sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 16,
        ceil_h=room.ceil_h,
        floor_tex=theme.hazard_flat,
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(224, room.light + 24),
        special=theme.hazard_special,
        role="hazard",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for c in pit_cells:
        cells[c] = ("full", sid)
    hazard_cells_map[room.room_id] = set(pit_cells)


def _find_exterior_wall_niche(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    portal_cells: set[tuple[int, int]],
    width: int,
    depth: int,
) -> tuple[str, list[tuple[int, int]], int] | None:
    """Find an unoccupied exterior wall slot for a protruding alcove (returns side, cells, facing_angle)."""
    sides = [
        ("N", 0, 1, 90),
        ("S", 0, -1, 270),
        ("E", 1, 0, 0),
        ("W", -1, 0, 180),
    ]
    best: tuple[int, str, list[tuple[int, int]], int] | None = None
    for side, dx, dy, angle in sides:
        # Try center offset, then +/- 2 cells along wall
        for offset in (0, -2, 2, -4, 4):
            if side in ("N", "S"):
                mx = (room.gx0 + room.gx1 - width) // 2 + offset
                if mx < room.gx0 + 2 or mx + width > room.gx1 - 2:
                    continue
                y_start = room.gy1 if dy > 0 else room.gy0 - 1
                alc = [(mx + ix, y_start + dy * d) for ix in range(width) for d in range(depth)]
                check = [(mx + ix, y_start + dy * d) for ix in range(-1, width + 1) for d in range(depth + 1)]
                cx, cy = mx + width // 2, y_start
            else:
                my = (room.gy0 + room.gy1 - width) // 2 + offset
                if my < room.gy0 + 2 or my + width > room.gy1 - 2:
                    continue
                x_start = room.gx1 if dx > 0 else room.gx0 - 1
                alc = [(x_start + dx * d, my + iy) for iy in range(width) for d in range(depth)]
                check = [(x_start + dx * d, my + iy) for iy in range(-1, width + 1) for d in range(depth + 1)]
                cx, cy = x_start, my + width // 2

            if any(c in cells for c in check):
                continue
            # Ensure wall attachment cells exist inside room and are full squares (not bevel triangles)
            if side == "N" and any(cells.get((mx + ix, room.gy1 - 1), ("none",))[0] != "full" for ix in range(width)):
                continue
            if side == "S" and any(cells.get((mx + ix, room.gy0), ("none",))[0] != "full" for ix in range(width)):
                continue
            if side == "E" and any(cells.get((room.gx1 - 1, my + iy), ("none",))[0] != "full" for iy in range(width)):
                continue
            if side == "W" and any(cells.get((room.gx0, my + iy), ("none",))[0] != "full" for iy in range(width)):
                continue
            pdist = min((abs(cx - px) + abs(cy - py) for px, py in portal_cells), default=999)
            if pdist < 3:
                continue
            if best is None or pdist > best[0]:
                best = (pdist, side, alc, angle)
    if best is None:
        return None
    return best[1], best[2], best[3]


def _stamp_bar_switch_alcove(
    sw_room: RoomMeta,
    bar_id: int,
    bar_tag: int,
    bar_sid: int,
    bar_pos: tuple[int, int],
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
) -> SwitchBarInfo:
    """Stamp a 2x1 exterior switch alcove (or interior kiosk fallback) linked to a security bar."""
    theme = get_theme(sw_room.theme_name)
    niche = _find_exterior_wall_niche(sw_room, cells, portal_cells, width=2, depth=1)

    if niche is not None:
        side, alc_cells, _angle = niche
        sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=sw_room.floor_h,
            ceil_h=max(sw_room.floor_h + 112, min(sw_room.ceil_h, sw_room.floor_h + 128)),
            floor_tex=theme.pedestal_floor,
            ceil_tex=theme.light_flat,
            light=232,
            role="switch_alcove",
            room_id=sw_room.room_id,
            theme_name=sw_room.theme_name,
            wall_tex=theme.support_tex,
        )
        for c in alc_cells:
            cells[c] = ("full", sid)
        xs = sorted({c[0] for c in alc_cells})
        ys = sorted({c[1] for c in alc_cells})
        x0, x1 = xs[0], xs[-1] + 1
        y0, y1 = ys[0], ys[-1] + 1
        if side == "N":
            back_edges = [((x0, y1), (x1, y1))]
        elif side == "S":
            back_edges = [((x1, y0), (x0, y0))]
        elif side == "E":
            back_edges = [((x1, y1), (x1, y0))]
        else:
            back_edges = [((x0, y0), (x0, y1))]
        sw_pos = (((x0 + x1) * MICRO_CELL) // 2, ((y0 + y1) * MICRO_CELL) // 2)
        return SwitchBarInfo(
            bar_id=bar_id,
            tag=bar_tag,
            bar_sid=bar_sid,
            switch_room_id=sw_room.room_id,
            switch_sector_id=sid,
            switch_back_edges=back_edges,
            switch_pos=sw_pos,
            bar_pos=bar_pos,
        )

    # Fallback: clear a 2x1 solid switch kiosk pillar inside the room (facing South -> room on right)
    mx = (sw_room.gx0 + sw_room.gx1 - 2) // 2
    my = (sw_room.gy0 + sw_room.gy1) // 2 + 2
    kiosk = [(mx, my), (mx + 1, my)]
    for c in kiosk:
        cells.pop(c, None)
    main_sid = cells.get((mx, my - 1), ("full", 0))[-1]
    back_edges = [((mx, my), (mx + 2, my))]
    sw_pos = ((mx + 1) * MICRO_CELL, (my - 1) * MICRO_CELL)
    return SwitchBarInfo(
        bar_id=bar_id,
        tag=bar_tag,
        bar_sid=bar_sid,
        switch_room_id=sw_room.room_id,
        switch_sector_id=main_sid,
        switch_back_edges=back_edges,
        switch_pos=sw_pos,
        bar_pos=bar_pos,
    )


def _stamp_trap_closet(
    room: RoomMeta,
    trigger_ped_sid: int,
    trigger_pos: tuple[int, int],
    trap_tag: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    room_wall_tex: str,
    *,
    trap_style: str = "door",
) -> TrapClosetInfo | None:
    """Attach a 3x1 ambush shutter/door + 5x3 (or 3x3 fallback) monster closet on a clear exterior wall."""
    theme = get_theme(room.theme_name)
    # Prefer wider 5x3 (160x96) closet with centered 3-cell doorframe; fallback to 3x3 (96x96)
    niche = _find_exterior_wall_niche(room, cells, portal_cells, width=5, depth=4)
    niche_w = 5
    if niche is None:
        niche = _find_exterior_wall_niche(room, cells, portal_cells, width=3, depth=4)
        niche_w = 3
    if niche is None:
        return None
    side, all_cells, out_angle = niche
    if side == "N":
        door_all = sorted((c for c in all_cells if c[1] == room.gy1), key=lambda c: c[0])
        closet_cells = [c for c in all_cells if c[1] > room.gy1]
        face_into_room = 270
    elif side == "S":
        door_all = sorted((c for c in all_cells if c[1] == room.gy0 - 1), key=lambda c: c[0])
        closet_cells = [c for c in all_cells if c[1] < room.gy0 - 1]
        face_into_room = 90
    elif side == "E":
        door_all = sorted((c for c in all_cells if c[0] == room.gx1), key=lambda c: c[1])
        closet_cells = [c for c in all_cells if c[0] > room.gx1]
        face_into_room = 180
    else:
        door_all = sorted((c for c in all_cells if c[0] == room.gx0 - 1), key=lambda c: c[1])
        closet_cells = [c for c in all_cells if c[0] < room.gx0 - 1]
        face_into_room = 0
    door_cells = door_all[1:4] if niche_w == 5 else door_all

    if trap_style == "lower_wall":
        room.ceil_h = max(room.ceil_h, room.floor_h + 128)
        door_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h + 96,
            ceil_h=max(room.ceil_h, room.floor_h + 112),
            floor_tex=theme.corridor_floor[0],
            ceil_tex=theme.corridor_ceil[0],
            light=room.light,
            tag=trap_tag,
            role="lowering_wall",
            room_id=room.room_id,
            theme_name=room.theme_name,
            wall_tex=room_wall_tex,
        )
    else:
        # Closed ambush door (ceil_h == floor_h) tagged with trap_tag
        door_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.floor_h,
            floor_tex=theme.corridor_floor[0],
            ceil_tex=theme.corridor_ceil[0],
            light=room.light,
            tag=trap_tag,
            role="trap_door",
            room_id=room.room_id,
            theme_name=room.theme_name,
            wall_tex=room_wall_tex,
        )
    closet_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=max(room.ceil_h, room.floor_h + 128) if trap_style == "lower_wall" else room.floor_h + 128,
        floor_tex=theme.floor_secondary[0],
        ceil_tex=theme.corridor_ceil[0],
        light=max(96, room.light - 24),
        role="trap_closet",
        room_id=room.room_id,
        theme_name=room.theme_name,
        wall_tex=room_wall_tex,
    )
    # Guarantee parent room ceiling >= room.floor_h + 128 so trap door/shutter opens cleanly
    room.ceil_h = max(room.ceil_h, room.floor_h + 128)
    for c in door_cells:
        cells[c] = ("full", door_sid)
    for c in closet_cells:
        cells[c] = ("full", closet_sid)

    cx = int(sum((c[0] + 0.5) * MICRO_CELL for c in closet_cells) / len(closet_cells))
    cy = int(sum((c[1] + 0.5) * MICRO_CELL for c in closet_cells) / len(closet_cells))
    return TrapClosetInfo(
        room_id=room.room_id,
        trap_tag=trap_tag,
        trigger_pedestal_sid=trigger_ped_sid,
        door_sid=door_sid,
        closet_sid=closet_sid,
        closet_cells=closet_cells,
        facing_angle=face_into_room,
        trigger_pos=trigger_pos,
        closet_pos=(cx, cy),
        wall_tex=room_wall_tex,
        trap_style=trap_style,
    )


def _find_open_pad_patch(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    portal_cells: set[tuple[int, int]],
    used_centers: list[tuple[int, int]],
) -> list[tuple[int, int]] | None:
    """Find a 2x2 patch strictly inside main_sid with a 1-cell open halo around it."""
    best: tuple[int, list[tuple[int, int]]] | None = None
    for gx in range(room.gx0 + 2, room.gx1 - 3):
        for gy in range(room.gy0 + 2, room.gy1 - 3):
            patch = [(gx + ix, gy + iy) for ix in range(2) for iy in range(2)]
            # Check 4x4 halo is strictly full main_sid (guarantees walkable apron on every side)
            ok = True
            for hx in range(gx - 1, gx + 3):
                for hy in range(gy - 1, gy + 3):
                    entry = cells.get((hx, hy))
                    if entry is None or entry[0] != "full" or entry[-1] != main_sid:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                continue
            if any(abs(gx - px) <= 2 and abs(gy - py) <= 2 for px, py in portal_cells):
                continue
            cx = (gx + 1) * MICRO_CELL
            cy = (gy + 1) * MICRO_CELL
            if any((cx - ux) ** 2 + (cy - uy) ** 2 < 128 * 128 for ux, uy in used_centers):
                continue
            # Prefer room corners away from exact center
            dist_center = abs(gx + 1 - (room.gx0 + room.gx1) * 0.5) + abs(gy + 1 - (room.gy0 + room.gy1) * 0.5)
            score = int(dist_center)
            if best is None or score > best[0]:
                best = (score, patch)
    return best[1] if best is not None else None


def _find_any_pad_patch(
    room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    portal_cells: set[tuple[int, int]],
    used_centers: list[tuple[int, int]],
) -> list[tuple[int, int]] | None:
    """Fallback 2x2 walkable pad patch inside any room sector (used for mandatory satellite teleporters)."""
    best: tuple[int, list[tuple[int, int]]] | None = None
    allowed = ("room", "arena_tier", "light", "skylight")
    for gx in range(room.gx0 + 1, room.gx1 - 2):
        for gy in range(room.gy0 + 1, room.gy1 - 2):
            patch = [(gx + ix, gy + iy) for ix in range(2) for iy in range(2)]
            base_sid: int | None = None
            ok = True
            for c in patch:
                entry = cells.get(c)
                if entry is None or entry[0] != "full":
                    ok = False
                    break
                sid = entry[-1]
                if sectors[sid].role not in allowed:
                    ok = False
                    break
                if base_sid is None:
                    base_sid = sid
                elif sid != base_sid:
                    ok = False
                    break
            if not ok:
                continue
            if any(abs(gx - px) <= 1 and abs(gy - py) <= 1 for px, py in portal_cells):
                continue
            cx = (gx + 1) * MICRO_CELL
            cy = (gy + 1) * MICRO_CELL
            if any((cx - ux) ** 2 + (cy - uy) ** 2 < 96 * 96 for ux, uy in used_centers):
                continue
            dist_center = abs(gx + 1 - (room.gx0 + room.gx1) * 0.5) + abs(gy + 1 - (room.gy0 + room.gy1) * 0.5)
            score = -int(dist_center)
            if best is None or score > best[0]:
                best = (score, patch)
    return best[1] if best is not None else None


def _place_teleporters(
    plan: LayoutPlan,
    config: MapConfig,
    tags: TagAllocator,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    room_main_sector: dict[int, int],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    teleporters: dict[int, TeleporterPadInfo],
    teleporter_links: list[dict[str, Any]],
    rng: random.Random,
) -> None:
    """Stamp mandatory satellite-wing teleporters and optional same-subzone shortcut teleporters."""
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    used_rooms: set[int] = set()
    used_centers: list[tuple[int, int]] = []

    def _stamp_tp_pair(src_r: RoomMeta, dst_r: RoomMeta, bidirectional: bool, *, is_satellite: bool = False) -> bool:
        src_patch = _find_open_pad_patch(
            src_r, room_main_sector[src_r.room_id], cells, portal_cells_by_room[src_r.room_id], used_centers
        )
        if src_patch is None and is_satellite:
            src_patch = _find_any_pad_patch(src_r, cells, sectors, portal_cells_by_room[src_r.room_id], used_centers)
        dst_patch = _find_open_pad_patch(
            dst_r, room_main_sector[dst_r.room_id], cells, portal_cells_by_room[dst_r.room_id], used_centers
        )
        if dst_patch is None and is_satellite:
            dst_patch = _find_any_pad_patch(dst_r, cells, sectors, portal_cells_by_room[dst_r.room_id], used_centers)
        if src_patch is None or dst_patch is None:
            return False

        src_theme = get_theme(src_r.theme_name)
        dst_theme = get_theme(dst_r.theme_name)
        src_base_fl = sectors[cells[src_patch[0]][-1]].floor_h
        dst_base_fl = sectors[cells[dst_patch[0]][-1]].floor_h

        dst_tag = tags.next_tag()
        src_tag = tags.next_tag() if bidirectional else 0

        src_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=src_base_fl + 8,
            ceil_h=src_r.ceil_h,
            floor_tex=src_theme.teleporter_flat,
            ceil_tex=SKY_FLAT if src_r.is_outdoor else src_theme.light_flat,
            light=240,
            tag=src_tag,
            role="teleporter",
            room_id=src_r.room_id,
            theme_name=src_r.theme_name,
            wall_tex=src_theme.support_tex,
        )
        dst_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=dst_base_fl + 8,
            ceil_h=dst_r.ceil_h,
            floor_tex=dst_theme.teleporter_flat,
            ceil_tex=SKY_FLAT if dst_r.is_outdoor else dst_theme.light_flat,
            light=240,
            tag=dst_tag,
            role="teleporter",
            room_id=dst_r.room_id,
            theme_name=dst_r.theme_name,
            wall_tex=dst_theme.support_tex,
        )
        for c in src_patch:
            cells[c] = ("full", src_sid)
        for c in dst_patch:
            cells[c] = ("full", dst_sid)

        scx = int(sum((c[0] + 0.5) * MICRO_CELL for c in src_patch) / len(src_patch))
        scy = int(sum((c[1] + 0.5) * MICRO_CELL for c in src_patch) / len(src_patch))
        dcx = int(sum((c[0] + 0.5) * MICRO_CELL for c in dst_patch) / len(dst_patch))
        dcy = int(sum((c[1] + 0.5) * MICRO_CELL for c in dst_patch) / len(dst_patch))

        teleporters[src_sid] = TeleporterPadInfo(
            sector_id=src_sid,
            room_id=src_r.room_id,
            dest_tag=src_tag,
            target_tag=dst_tag,
            cells=src_patch,
            cx=scx,
            cy=scy,
            is_source=True,
            is_dest=bidirectional,
        )
        teleporters[dst_sid] = TeleporterPadInfo(
            sector_id=dst_sid,
            room_id=dst_r.room_id,
            dest_tag=dst_tag,
            target_tag=src_tag,
            cells=dst_patch,
            cx=dcx,
            cy=dcy,
            is_source=bidirectional,
            is_dest=True,
        )
        link_entry: dict[str, Any] = {
            "src": (scx, scy),
            "dst": (dcx, dcy),
            "bidirectional": bidirectional,
        }
        if is_satellite:
            link_entry["satellite_link"] = True
        teleporter_links.append(link_entry)
        used_rooms.add(src_r.room_id)
        used_rooms.add(dst_r.room_id)
        used_centers.extend([(scx, scy), (dcx, dcy)])
        return True

    # 1. Mandatory bidirectional WR teleporter pairs for detached satellite wings
    for e in plan.edges:
        if not e.is_teleport:
            continue
        _stamp_tp_pair(rooms_by_id[e.a], rooms_by_id[e.b], True, is_satellite=True)

    # 2. Optional random same-subzone shortcut teleporters
    if not config.include_teleporters:
        return
    sub_zones = _compute_subzones(plan.rooms, plan.edges)
    sat_set = set(plan.satellite_room_ids)
    eligible = [
        r for r in plan.rooms
        if r.role not in ("secret", "start", "exit")
        and r.room_id not in sat_set
        and r.width_cells >= 10
        and r.height_cells >= 10
    ]
    if len(eligible) < 2:
        return

    by_sz: dict[int, list[RoomMeta]] = {}
    for r in eligible:
        by_sz.setdefault(sub_zones[r.room_id], []).append(r)

    candidate_pairs: list[tuple[int, RoomMeta, RoomMeta, bool]] = []
    for _sz, grp in by_sz.items():
        if len(grp) < 2:
            continue
        for i in range(len(grp)):
            for j in range(i + 1, len(grp)):
                ra, rb = grp[i], grp[j]
                dist = abs(ra.cx - rb.cx) + abs(ra.cy - rb.cy)
                is_return = (ra.role == "key_shrine") ^ (rb.role == "key_shrine")
                if ra.role == "key_shrine":
                    candidate_pairs.append((dist + (800 if is_return else 0), ra, rb, is_return))
                else:
                    candidate_pairs.append((dist + (800 if is_return else 0), rb, ra, is_return))

    if not candidate_pairs:
        return
    candidate_pairs.sort(key=lambda t: (-t[0], rng.random()))

    max_pairs = 2 if config.size in ("large", "huge") else 1
    placed_pairs = 0
    for _score, src_r, dst_r, is_return in candidate_pairs:
        if placed_pairs >= max_pairs:
            break
        if src_r.room_id in used_rooms or dst_r.room_id in used_rooms:
            continue
        if _stamp_tp_pair(src_r, dst_r, not is_return, is_satellite=False):
            placed_pairs += 1


def _stamp_exit_alcove(
    exit_room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    wall_tex: str,
) -> ExitAlcoveInfo:
    """Build an unmistakable 64-wide Exit Alcove with EXITSIGN upper lintel & SW1EXIT switch."""
    theme = get_theme(exit_room.theme_name)
    # Try protruding 2x2 alcove on a clear exterior wall farthest from doorway portals
    sides = [
        ("N", 0, 1, 90),
        ("S", 0, -1, 270),
        ("E", 1, 0, 0),
        ("W", -1, 0, 180),
    ]

    def portal_dist(cx: int, cy: int) -> int:
        if not portal_cells:
            return 999
        return min(abs(cx - px) + abs(cy - py) for px, py in portal_cells)

    best_candidate: tuple[int, str, list[tuple[int, int]], int] | None = None
    for side, dx, dy, angle in sides:
        if side in ("N", "S"):
            mx = (exit_room.gx0 + exit_room.gx1 - 2) // 2
            y_start = exit_room.gy1 if dy > 0 else exit_room.gy0 - 1
            alc_cells = [
                (mx + ix, y_start + dy * d)
                for ix in range(2)
                for d in range(2)
            ]
            # Check empty + 1-cell border clear outside
            check_cells = [
                (mx + ix, y_start + dy * d)
                for ix in range(-1, 3)
                for d in range(3)
            ]
            cx, cy = mx + 1, y_start
        else:
            my = (exit_room.gy0 + exit_room.gy1 - 2) // 2
            x_start = exit_room.gx1 if dx > 0 else exit_room.gx0 - 1
            alc_cells = [
                (x_start + dx * d, my + iy)
                for iy in range(2)
                for d in range(2)
            ]
            check_cells = [
                (x_start + dx * d, my + iy)
                for iy in range(-1, 3)
                for d in range(3)
            ]
            cx, cy = x_start, my + 1

        if any(c in cells for c in check_cells):
            continue
        if side == "N" and any(cells.get((mx + ix, exit_room.gy1 - 1), ("none",))[0] != "full" for ix in range(2)):
            continue
        if side == "S" and any(cells.get((mx + ix, exit_room.gy0), ("none",))[0] != "full" for ix in range(2)):
            continue
        if side == "E" and any(cells.get((exit_room.gx1 - 1, my + iy), ("none",))[0] != "full" for iy in range(2)):
            continue
        if side == "W" and any(cells.get((exit_room.gx0, my + iy), ("none",))[0] != "full" for iy in range(2)):
            continue
        score = portal_dist(cx, cy)
        if best_candidate is None or score > best_candidate[0]:
            best_candidate = (score, side, alc_cells, angle)

    # Lower lintel ceiling to room.floor_h + 96 so EXITSIGN renders boldly above doorway!
    alc_floor_h = exit_room.floor_h + 16
    alc_ceil_h = max(alc_floor_h + 80, exit_room.floor_h + 96)
    exit_room.ceil_h = max(exit_room.ceil_h, alc_ceil_h + 32)  # guarantee upper step >= 32 for EXITSIGN!

    if best_candidate is not None:
        _score, side, alc_cells, angle = best_candidate
        sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=alc_floor_h,
            ceil_h=alc_ceil_h,
            floor_tex=theme.pedestal_floor,
            ceil_tex=theme.light_flat,
            light=240,
            special=SECTOR_NORMAL,
            role="exit",
            room_id=exit_room.room_id,
            theme_name=exit_room.theme_name,
            wall_tex=theme.exit_door_tex,
        )
        for c in alc_cells:
            cells[c] = ("full", sid)

        # Compute exact back-wall grid-vertex directed edges (clockwise around alcove interior!)
        xs = sorted({c[0] for c in alc_cells})
        ys = sorted({c[1] for c in alc_cells})
        x0, x1 = xs[0], xs[-1] + 1
        y0, y1 = ys[0], ys[-1] + 1
        if side == "N":
            back_edges = [((x0, y1), (x1, y1))]
            sign_edges = [((x0, y0), (x1, y0)), ((x1, y0), (x0, y0))]
        elif side == "S":
            back_edges = [((x1, y0), (x0, y0))]
            sign_edges = [((x0, y1), (x1, y1)), ((x1, y1), (x0, y1))]
        elif side == "E":
            back_edges = [((x1, y1), (x1, y0))]
            sign_edges = [((x0, y0), (x0, y1)), ((x0, y1), (x0, y0))]
        else:
            back_edges = [((x0, y0), (x0, y1))]
            sign_edges = [((x1, y0), (x1, y1)), ((x1, y1), (x1, y0))]

        cx_w = ((x0 + x1) * MICRO_CELL) // 2
        cy_w = ((y0 + y1) * MICRO_CELL) // 2
        return ExitAlcoveInfo(
            back_edge_cells=back_edges,
            sign_edges=sign_edges,
            sector_id=sid,
            alcove_pos=(cx_w, cy_w),
            facing_angle=angle,
        )

    # Fallback: centered 2x2 raised exit pad inside the room with a 2x1 solid exit switch kiosk behind it
    mx = (exit_room.gx0 + exit_room.gx1 - 2) // 2
    my = (exit_room.gy0 + exit_room.gy1 - 2) // 2
    # Clear 2x1 solid block on North edge of center for switch face
    kiosk = [(mx, my + 2), (mx + 1, my + 2)]
    for c in kiosk:
        cells.pop(c, None)
    sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=alc_floor_h,
        ceil_h=alc_ceil_h,
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.light_flat,
        light=240,
        role="exit",
        room_id=exit_room.room_id,
        theme_name=exit_room.theme_name,
        wall_tex=theme.exit_door_tex,
    )
    pad = [(mx, my), (mx + 1, my), (mx, my + 1), (mx + 1, my + 1)]
    for c in pad:
        cells[c] = ("full", sid)
    back_edges = [((mx, my + 2), (mx + 2, my + 2))]
    sign_edges = [((mx, my), (mx + 2, my)), ((mx + 2, my), (mx, my))]
    return ExitAlcoveInfo(
        back_edge_cells=back_edges,
        sign_edges=sign_edges,
        sector_id=sid,
        alcove_pos=((mx + 1) * MICRO_CELL, (my + 1) * MICRO_CELL),
        facing_angle=90,
    )


def _stamp_secret_exit_alcove(
    target_room: RoomMeta,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    wall_tex: str,
) -> ExitAlcoveInfo:
    """Stamp a distinct secret exit alcove (SPECIAL_S1_SECRET_EXIT = 51) reusing safe exit alcove geometry."""
    info = _stamp_exit_alcove(
        target_room,
        cells,
        sectors,
        cell_theme,
        sector_wall_tex,
        portal_cells,
        wall_tex,
    )
    sectors[info.sector_id].role = "secret_exit"
    return info


def _stamp_remote_switch_vault(
    target_r: RoomMeta,
    switch_r: RoomMeta,
    rem_tag: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    target_portals: set[tuple[int, int]],
    switch_portals: set[tuple[int, int]],
    target_wall_tex: str,
) -> RemoteSwitchInfo | None:
    """Attach a 2x1 closed remote door + 3x3 bonus vault (SECTOR_NORMAL) and a remote S1 103 switch alcove."""
    theme = get_theme(target_r.theme_name)
    niche = _find_exterior_wall_niche(target_r, cells, target_portals, width=3, depth=4)
    if niche is None:
        niche = _find_exterior_wall_niche(target_r, cells, target_portals, width=2, depth=4)
        niche_w = 2
    else:
        niche_w = 3
    if niche is None:
        return None
    side, all_cells, _angle = niche
    if side == "N":
        door_all = sorted((c for c in all_cells if c[1] == target_r.gy1), key=lambda c: c[0])
        vault_cells = [c for c in all_cells if c[1] > target_r.gy1]
    elif side == "S":
        door_all = sorted((c for c in all_cells if c[1] == target_r.gy0 - 1), key=lambda c: c[0])
        vault_cells = [c for c in all_cells if c[1] < target_r.gy0 - 1]
    elif side == "E":
        door_all = sorted((c for c in all_cells if c[0] == target_r.gx1), key=lambda c: c[1])
        vault_cells = [c for c in all_cells if c[0] > target_r.gx1]
    else:
        door_all = sorted((c for c in all_cells if c[0] == target_r.gx0 - 1), key=lambda c: c[1])
        vault_cells = [c for c in all_cells if c[0] < target_r.gx0 - 1]
    door_cells = door_all[:2] if niche_w >= 2 else door_all
    if not door_cells or not vault_cells:
        return None

    # Reserve the vault/door cells on a switch niche lookup so same-room fallback won't overlap
    reserved = set(door_cells) | set(vault_cells)
    sw_niche = _find_exterior_wall_niche(switch_r, {**cells, **{c: ("full", 0) for c in reserved}}, switch_portals, width=2, depth=1)

    target_r.ceil_h = max(target_r.ceil_h, target_r.floor_h + 112)
    door_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=target_r.floor_h,
        ceil_h=target_r.floor_h,
        floor_tex=theme.corridor_floor[0],
        ceil_tex=theme.corridor_ceil[0],
        light=target_r.light,
        tag=rem_tag,
        role="remote_door",
        room_id=target_r.room_id,
        theme_name=target_r.theme_name,
        wall_tex=target_wall_tex,
    )
    vault_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=target_r.floor_h,
        ceil_h=max(target_r.floor_h + 104, target_r.ceil_h - 16),
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.corridor_ceil[0],
        light=216,
        special=SECTOR_NORMAL,  # NEVER SECTOR_SECRET so secret_count stays exact
        role="remote_vault",
        room_id=target_r.room_id,
        theme_name=target_r.theme_name,
        wall_tex=theme.support_tex,
    )
    for c in door_cells:
        cells[c] = ("full", door_sid)
    for c in vault_cells:
        cells[c] = ("full", vault_sid)
    vx = int(sum((c[0] + 0.5) * MICRO_CELL for c in vault_cells) / len(vault_cells))
    vy = int(sum((c[1] + 0.5) * MICRO_CELL for c in vault_cells) / len(vault_cells))

    sw_theme = get_theme(switch_r.theme_name)
    if sw_niche is not None:
        s_side, s_alc, _ang = sw_niche
        sw_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=switch_r.floor_h,
            ceil_h=max(switch_r.floor_h + 112, min(switch_r.ceil_h, switch_r.floor_h + 128)),
            floor_tex=sw_theme.pedestal_floor,
            ceil_tex=sw_theme.light_flat,
            light=232,
            role="switch_alcove",
            room_id=switch_r.room_id,
            theme_name=switch_r.theme_name,
            wall_tex=sw_theme.support_tex,
        )
        for c in s_alc:
            cells[c] = ("full", sw_sid)
        xs = sorted({c[0] for c in s_alc})
        ys = sorted({c[1] for c in s_alc})
        x0, x1 = xs[0], xs[-1] + 1
        y0, y1 = ys[0], ys[-1] + 1
        if s_side == "N":
            back_edges = [((x0, y1), (x1, y1))]
        elif s_side == "S":
            back_edges = [((x1, y0), (x0, y0))]
        elif s_side == "E":
            back_edges = [((x1, y1), (x1, y0))]
        else:
            back_edges = [((x0, y0), (x0, y1))]
        sw_pos = (((x0 + x1) * MICRO_CELL) // 2, ((y0 + y1) * MICRO_CELL) // 2)
    else:
        mx = (switch_r.gx0 + switch_r.gx1 - 2) // 2
        my = (switch_r.gy0 + switch_r.gy1) // 2 - 2
        kiosk = [(mx, my), (mx + 1, my)]
        front_cells = [(mx, my + 1), (mx + 1, my + 1)]
        f_entries = [cells.get(c) for c in front_cells]
        k_entries = [cells.get(c) for c in kiosk]
        kiosk_ok = (
            not any(c in switch_portals for c in kiosk + front_cells)
            and all(e is not None and e[0] == "full" for e in f_entries + k_entries)
            and len({e[-1] for e in f_entries if e is not None}) == 1
            and all(sectors[e[-1]].role in ("room", "arena_tier", "light", "light_halo", "skylight") for e in f_entries + k_entries if e is not None)
        )
        if not kiosk_ok:
            sectors.pop()
            cell_theme.pop(vault_sid, None)
            sector_wall_tex.pop(vault_sid, None)
            sectors.pop()
            cell_theme.pop(door_sid, None)
            sector_wall_tex.pop(door_sid, None)
            for c in reserved:
                cells.pop(c, None)
            return None
        for c in kiosk:
            cells.pop(c, None)
        sw_sid = f_entries[0][-1]  # type: ignore[index]
        back_edges = [((mx + 2, my + 1), (mx, my + 1))]
        sw_pos = ((mx + 1) * MICRO_CELL, (my + 2) * MICRO_CELL)

    return RemoteSwitchInfo(
        tag=rem_tag,
        door_sid=door_sid,
        vault_sid=vault_sid,
        vault_cells=vault_cells,
        switch_room_id=switch_r.room_id,
        switch_sector_id=sw_sid,
        switch_back_edges=back_edges,
        switch_pos=sw_pos,
        vault_pos=(vx, vy),
        wall_tex=target_wall_tex,
    )


def _stamp_prefab_features(
    room: RoomMeta,
    features: tuple[str, ...],
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    wall_t: str,
    floor_t: str,
    ceil_t: str,
    pillar_cells_map: dict[int, set[tuple[int, int]]],
    hazard_cells_map: dict[int, set[tuple[int, int]]],
) -> None:
    """Stamp custom interior prefab features strictly inside [gx0+3, gx1-3) x [gy0+3, gy1-3)."""
    if not features:
        return
    theme = get_theme(room.theme_name)
    ix0, ix1 = room.gx0 + 3, room.gx1 - 3
    iy0, iy1 = room.gy0 + 3, room.gy1 - 3
    if ix1 - ix0 < 2 or iy1 - iy0 < 2:
        return
    cx0 = (ix0 + ix1) // 2 - 1
    cy0 = (iy0 + iy1) // 2 - 1

    # Do not overwrite existing pillars, hazards, or non-full cells
    pset = pillar_cells_map.setdefault(room.room_id, set())
    hset = hazard_cells_map.setdefault(room.room_id, set())

    def _safe_rect(rx0: int, ry0: int, rx1: int, ry1: int) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for gx in range(max(ix0, rx0), min(ix1, rx1)):
            for gy in range(max(iy0, ry0), min(iy1, ry1)):
                c = (gx, gy)
                if c in pset or c in hset:
                    continue
                ent = cells.get(c)
                if ent and ent[0] == "full":
                    out.append(c)
        return out

    for feat in features:
        if feat == "raised_platform":
            sz = 4 if (ix1 - ix0 >= 6 and iy1 - iy0 >= 6) else 2
            rx0 = (ix0 + ix1 - sz) // 2
            ry0 = (iy0 + iy1 - sz) // 2
            pts = _safe_rect(rx0, ry0, rx0 + sz, ry0 + sz)
            if pts:
                sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=room.floor_h + 16,
                    ceil_h=max(room.ceil_h, room.floor_h + 144),
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=ceil_t,
                    light=min(248, room.light + 16),
                    role="pedestal",
                    room_id=room.room_id,
                    theme_name=room.theme_name,
                    wall_tex=theme.trim_lower,
                )
                for c in pts:
                    cells[c] = ("full", sid)
        elif feat == "sunken_pit":
            sz = 4 if (ix1 - ix0 >= 6 and iy1 - iy0 >= 6) else 2
            rx0 = (ix0 + ix1 - sz) // 2
            ry0 = (iy0 + iy1 - sz) // 2
            pts = _safe_rect(rx0, ry0, rx0 + sz, ry0 + sz)
            if pts:
                sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=room.floor_h - 16,
                    ceil_h=room.ceil_h,
                    floor_tex=theme.hazard_flat,
                    ceil_tex=ceil_t,
                    light=min(248, room.light + 8),
                    special=theme.hazard_special,
                    role="hazard",
                    room_id=room.room_id,
                    theme_name=room.theme_name,
                    wall_tex=theme.trim_lower,
                )
                for c in pts:
                    cells[c] = ("full", sid)
                    hset.add(c)
        elif feat == "pillar_ring":
            if room.width_cells >= 14 and room.height_cells >= 14 and not room.has_pillars:
                for px in (room.gx0 + 3, room.gx1 - 5):
                    for py in (room.gy0 + 3, room.gy1 - 5):
                        for dx in range(2):
                            for dy in range(2):
                                c = (px + dx, py + dy)
                                if c in cells and cells[c][0] == "full":
                                    cells.pop(c, None)
                                    pset.add(c)
        elif feat == "light_strip":
            if ix1 - ix0 >= iy1 - iy0:
                pts = _safe_rect(ix0 + 1, cy0, ix1 - 1, cy0 + 2)
            else:
                pts = _safe_rect(cx0, iy0 + 1, cx0 + 2, iy1 - 1)
            if pts:
                sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=room.floor_h,
                    ceil_h=room.ceil_h + 16,
                    floor_tex=floor_t,
                    ceil_tex=theme.light_flat,
                    light=min(248, room.light + 32),
                    role="room",
                    room_id=room.room_id,
                    theme_name=room.theme_name,
                    wall_tex=wall_t,
                )
                for c in pts:
                    cells[c] = ("full", sid)
        elif feat == "console_cluster":
            pts = _safe_rect(cx0, cy0, cx0 + 2, cy0 + 2)
            if pts:
                sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=room.floor_h + 40,
                    ceil_h=room.ceil_h,
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=ceil_t,
                    light=min(248, room.light + 24),
                    role="pedestal",
                    room_id=room.room_id,
                    theme_name=room.theme_name,
                    wall_tex=theme.console_tex,
                )
                for c in pts:
                    cells[c] = ("full", sid)
                    pset.add(c)
        elif feat == "sky_atrium":
            sz = 4 if (ix1 - ix0 >= 6 and iy1 - iy0 >= 6) else 2
            rx0 = (ix0 + ix1 - sz) // 2
            ry0 = (iy0 + iy1 - sz) // 2
            pts = _safe_rect(rx0, ry0, rx0 + sz, ry0 + sz)
            if pts:
                sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=room.floor_h,
                    ceil_h=room.ceil_h + 64,
                    floor_tex=floor_t,
                    ceil_tex=SKY_FLAT,
                    light=min(240, room.light + 24),
                    role="skylight",
                    room_id=room.room_id,
                    theme_name=room.theme_name,
                    wall_tex=theme.outdoor_wall,
                )
                for c in pts:
                    cells[c] = ("full", sid)


def _niche_back_edges(
    side: str, alc_cells: list[tuple[int, int]]
) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Return clockwise directed back-wall edges for an exterior wall niche."""
    xs = sorted({c[0] for c in alc_cells})
    ys = sorted({c[1] for c in alc_cells})
    x0, x1 = xs[0], xs[-1] + 1
    y0, y1 = ys[0], ys[-1] + 1
    if side == "N":
        return [((x0, y1), (x1, y1))]
    if side == "S":
        return [((x1, y0), (x0, y0))]
    if side == "E":
        return [((x1, y1), (x1, y0))]
    return [((x0, y0), (x0, y1))]


def _stamp_courtyard_parapets(
    room: RoomMeta,
    main_sid: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    theme_name: str,
    wall_tex: str,
) -> bool:
    """Stamp alternating sky-to-sky battlements/parapets along the perimeter of outdoor courtyards."""
    if not room.is_outdoor or room.width_cells < 12 or room.height_cells < 12:
        return False
    if room.role in ("start", "secret", "spiral_tower", "nukage_bridge"):
        return False

    eligible: list[tuple[int, int]] = []
    for gx in range(room.gx0, room.gx1):
        for gy in range(room.gy0, room.gy1):
            if gx not in (room.gx0, room.gx1 - 1) and gy not in (room.gy0, room.gy1 - 1):
                continue
            if cells.get((gx, gy)) != ("full", main_sid):
                continue
            if any(abs(gx - px) <= 2 and abs(gy - py) <= 2 for px, py in portal_cells):
                continue
            eligible.append((gx, gy))

    if len(eligible) < 4:
        return False

    theme = get_theme(theme_name)
    low_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.floor_h + 128,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT,
        light=max(112, room.light - 16),
        role="parapet",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=theme.trim_upper,
    )
    high_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h,
        ceil_h=room.floor_h + 160,
        floor_tex=theme.pedestal_floor,
        ceil_tex=SKY_FLAT,
        light=room.light,
        role="parapet",
        room_id=room.room_id,
        theme_name=theme_name,
        wall_tex=wall_tex,
    )
    for gx, gy in eligible:
        idx = gx if gy in (room.gy0, room.gy1 - 1) else gy
        cells[(gx, gy)] = ("full", low_sid if ((idx // 2) % 2 == 0) else high_sid)
    return True


def _stamp_raising_bridge(
    room: RoomMeta,
    main_sid: int,
    base_floor_tex: str,
    base_ceil_tex: str,
    wall_tex: str,
    bridge_tag: int,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells: set[tuple[int, int]],
    hazard_cells_map: dict[int, set[tuple[int, int]]],
) -> RaisingBridgeInfo | None:
    """Convert a hazard pit into a -24u escapable moat with a submerged switch-raised bridge (S1 20)."""
    if room.width_cells < 14 or room.height_cells < 14:
        return None
    hset = hazard_cells_map.get(room.room_id)
    if not hset:
        return None
    xs = sorted({c[0] for c in hset})
    ys = sorted({c[1] for c in hset})
    if len(xs) < 4 or len(ys) < 4:
        return None
    hx0, hx1 = xs[0], xs[-1] + 1
    my = (ys[0] + ys[-1]) // 2
    bridge_cells = [(gx, gy) for gx in range(hx0, hx1) for gy in (my, my + 1) if (gx, gy) in hset]
    if len(bridge_cells) < 6:
        return None
    touches_left = any(cells.get((hx0 - 1, gy)) == ("full", main_sid) for gy in (my, my + 1))
    touches_right = any(cells.get((hx1, gy)) == ("full", main_sid) for gy in (my, my + 1))
    if not (touches_left and touches_right):
        return None

    # Validate switch placement BEFORE mutating hazard sectors or stamping the bridge
    niche = _find_exterior_wall_niche(room, cells, portal_cells, width=2, depth=1)
    kiosk: list[tuple[int, int]] | None = None
    if niche is None:
        kx = (room.gx0 + room.gx1 - 2) // 2
        ky = room.gy0 + 1
        cand_kiosk = [(kx, ky), (kx + 1, ky)]
        if any(cells.get((kx + ix, ky + 1)) != ("full", main_sid) for ix in (0, 1)):
            return None
        if any(c in hset or cells.get(c) != ("full", main_sid) for c in cand_kiosk):
            return None
        kiosk = cand_kiosk

    theme = get_theme(room.theme_name)
    # Lower existing hazard sectors in this room to room.floor_h - 24 (directly steppable out via MAXSTEPHEIGHT=24)
    # so the ONLY strictly higher adjacent floor touching the bridge is main_sid at room.floor_h.
    haz_sids = {cells[c][-1] for c in hset if c in cells}
    for hsid in haz_sids:
        sectors[hsid].floor_h = room.floor_h - 24

    br_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=room.floor_h - 24,
        ceil_h=room.ceil_h,
        floor_tex=theme.hazard_flat,
        ceil_tex=SKY_FLAT if room.is_outdoor else base_ceil_tex,
        light=min(232, room.light + 24),
        special=theme.hazard_special,
        tag=bridge_tag,
        role="bridge",
        room_id=room.room_id,
        theme_name=room.theme_name,
        wall_tex=theme.step_tex,
    )
    for c in bridge_cells:
        cells[c] = ("full", br_sid)
        hset.discard(c)

    bx = int(sum((c[0] + 0.5) * MICRO_CELL for c in bridge_cells) / len(bridge_cells))
    by = int(sum((c[1] + 0.5) * MICRO_CELL for c in bridge_cells) / len(bridge_cells))

    if niche is not None:
        side, alc_cells, _ang = niche
        # S1 20 copies floor_tex and special from the switch linedef's front sector, so alcove uses base_floor_tex & SECTOR_NORMAL
        sw_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=room.floor_h,
            ceil_h=room.floor_h + 112,
            floor_tex=base_floor_tex,
            ceil_tex=theme.corridor_ceil[0],
            light=min(224, room.light + 24),
            special=SECTOR_NORMAL,
            role="switch_alcove",
            room_id=room.room_id,
            theme_name=room.theme_name,
            wall_tex=theme.support_tex,
        )
        for c in alc_cells:
            cells[c] = ("full", sw_sid)
        back_edges = _niche_back_edges(side, alc_cells)
        sw_pos = (
            int(sum((c[0] + 0.5) * MICRO_CELL for c in alc_cells) / len(alc_cells)),
            int(sum((c[1] + 0.5) * MICRO_CELL for c in alc_cells) / len(alc_cells)),
        )
        return RaisingBridgeInfo(
            bridge_sid=br_sid,
            tag=bridge_tag,
            switch_room_id=room.room_id,
            switch_sector_id=sw_sid,
            switch_back_edges=back_edges,
            switch_pos=sw_pos,
            bridge_pos=(bx, by),
        )

    assert kiosk is not None
    kx, ky = kiosk[0]
    for c in kiosk:
        cells.pop(c, None)
    # Face North into room (interior on RIGHT side of directed edge (kx+2, ky+1) -> (kx, ky+1))
    back_edges = [((kx + 2, ky + 1), (kx, ky + 1))]
    sw_pos = ((kx + 1) * MICRO_CELL, (ky + 2) * MICRO_CELL)
    return RaisingBridgeInfo(
        bridge_sid=br_sid,
        tag=bridge_tag,
        switch_room_id=room.room_id,
        switch_sector_id=main_sid,
        switch_back_edges=back_edges,
        switch_pos=sw_pos,
        bridge_pos=(bx, by),
    )


def _stamp_room_entry_traps(
    plan: LayoutPlan,
    config: MapConfig,
    tags: TagAllocator,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    room_main_sector: dict[int, int],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    room_wall_tex: dict[int, str],
    traps: list[TrapClosetInfo],
    trap_doors: dict[int, TrapClosetInfo],
    trap_triggers: dict[int, TrapClosetInfo],
    trap_markers: list[dict[str, Any]],
) -> int:
    """Add flush 2x2 floor tripwire ambush closets (W1 38 lowering wall or W1 2 door) to combat rooms."""
    used_rooms = {t.room_id for t in traps}
    cap = 3 if config.size in ("large", "huge") else (2 if config.size == "medium" else 1)
    if cap <= 0:
        return 0
    cands = [
        r for r in plan.rooms
        if r.room_id not in used_rooms
        and r.role in (
            "arena", "tiered_arena", "hub", "exit", "computer_lab",
            "cavern", "rotunda", "balcony_court",
            "grand_plaza", "concentric_ring", "cross_bridge_hall",
            "watchtower_court", "flared_bastion", "causeway_nave",
        )
        and r.width_cells >= 12 and r.height_cells >= 12
    ]
    placed = 0
    walkover_placed = 0
    use_lower = bool(config.include_walkover_traps)
    for r in cands:
        if placed >= cap:
            break
        main_sid = room_main_sector[r.room_id]
        theme = get_theme(r.theme_name)
        portals = portal_cells_by_room[r.room_id]
        mx = (r.gx0 + r.gx1) // 2 - 1
        my = (r.gy0 + r.gy1) // 2 - 1
        patch = None
        for ox, oy in ((0, 0), (-2, 0), (2, 0), (0, -2), (0, 2)):
            cand = [(mx + ox + ix, my + oy + iy) for ix in (0, 1) for iy in (0, 1)]
            if all(cells.get(c) == ("full", main_sid) for c in cand) and not any(
                abs(cx - px) <= 2 and abs(cy - py) <= 2 for cx, cy in cand for px, py in portals
            ):
                patch = cand
                break
        if patch is None:
            continue
        trig_pos = (
            int(sum((c[0] + 0.5) * MICRO_CELL for c in patch) / len(patch)),
            int(sum((c[1] + 0.5) * MICRO_CELL for c in patch) / len(patch)),
        )
        trap_tag = tags.next_tag()
        trip_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h,
            ceil_h=r.ceil_h,
            floor_tex=theme.pedestal_floor,
            ceil_tex=sectors[main_sid].ceil_tex,
            light=min(224, r.light + 16),
            role="tripwire",
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=room_wall_tex[r.room_id],
        )
        style = "lower_wall" if use_lower else "door"
        t_info = _stamp_trap_closet(
            r, trip_sid, trig_pos, trap_tag,
            cells, sectors, cell_theme, sector_wall_tex,
            portals, room_wall_tex[r.room_id],
            trap_style=style,
        )
        if t_info is None:
            sectors.pop()
            cell_theme.pop(trip_sid, None)
            sector_wall_tex.pop(trip_sid, None)
            continue
        for c in patch:
            cells[c] = ("full", trip_sid)
        traps.append(t_info)
        trap_doors[t_info.door_sid] = t_info
        trap_triggers[trip_sid] = t_info
        trap_markers.append({
            "trigger_pos": t_info.trigger_pos,
            "closet_pos": t_info.closet_pos,
            "tag": trap_tag,
            "trap_style": style,
        })
        placed += 1
        if style == "lower_wall":
            walkover_placed += 1
    return walkover_placed


def _apply_dynamic_lighting(
    plan: LayoutPlan,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    room_main_sector: dict[int, int],
    pillar_cells: dict[int, set[tuple[int, int]]],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    config: MapConfig,
    rng: random.Random,
) -> int:
    """Apply authentic Doom blinking/flickering/glowing sector specials to contrasting light features."""
    if config.room_detail == "rich" or config.lighting in ("moody", "dark"):
        rooms_with_light = {s.room_id for s in sectors if s.role == "light"}
        added_rooms = 0
        for r in plan.rooms:
            if added_rooms >= 4:
                break
            if r.is_outdoor or r.room_id in rooms_with_light:
                continue
            if r.role not in ("standard", "pillar_hall", "octagon") or r.width_cells < 12 or r.height_cells < 12:
                continue
            main_sid = room_main_sector[r.room_id]
            theme = get_theme(r.theme_name)
            pset = pillar_cells.get(r.room_id, set())
            portals = portal_cells_by_room.get(r.room_id, set())
            sconce = [(r.gx0 + 2 + ix, r.gy0 + 2 + iy) for ix in (0, 1) for iy in (0, 1)]
            if all(cells.get(c) == ("full", main_sid) and c not in pset for c in sconce) and not any(
                abs(cx - px) <= 1 and abs(cy - py) <= 1 for cx, cy in sconce for px, py in portals
            ):
                lsid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=r.floor_h,
                    ceil_h=sectors[main_sid].ceil_h,
                    floor_tex=sectors[main_sid].floor_tex,
                    ceil_tex=theme.light_flat,
                    light=min(248, r.light + 48),
                    role="light",
                    room_id=r.room_id,
                    theme_name=r.theme_name,
                    wall_tex=sector_wall_tex.get(main_sid, theme.wall_primary[0]),
                )
                for c in sconce:
                    cells[c] = ("full", lsid)
                added_rooms += 1

    animated = 0
    room_light_lookup = {r.room_id: r.light for r in plan.rooms}
    for s in sectors:
        if s.special != SECTOR_NORMAL:
            continue
        if s.role not in ("light", "console", "pedestal"):
            continue
        base_l = room_light_lookup.get(s.room_id, s.light)
        if s.light < base_l + 24:
            continue
        if s.theme_name in ("techbase", "industrial"):
            if s.role in ("light", "console") and rng.random() < 0.60:
                s.special = rng.choice((SECTOR_LIGHT_BLINK_RAND, SECTOR_LIGHT_BLINK_FULL, SECTOR_LIGHT_OSCILLATE))
                animated += 1
        else:
            if s.role in ("light", "pedestal") and rng.random() < 0.65:
                s.special = rng.choice((SECTOR_LIGHT_FLICKER, SECTOR_LIGHT_OSCILLATE))
                animated += 1
    return animated


def build_geometry(
    plan: LayoutPlan,
    corridors: list[CorridorStrip],
    windows: list[WindowStrip],
    config: MapConfig,
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
    *,
    force_secret_exit: bool = False,
) -> BuiltGeometry:
    """Stamp all rooms, setpieces, prefabs, corridors, doors, lifts, bars, bridges, crushers, traps, remote switches, teleporters, windows, and exits."""
    from .prefabs import get_prefab

    r_ov_map = room_overrides if room_overrides is not None else config.room_overrides
    tags = TagAllocator()
    sectors: list[Sector] = []
    cells: dict[tuple[int, int], CellEntry] = {}
    doors: dict[int, DoorInfo] = {}
    lifts: dict[int, LiftInfo] = {}
    bars: dict[int, SwitchBarInfo] = {}
    bridges: dict[int, RaisingBridgeInfo] = {}
    crushers: dict[int, CrusherInfo] = {}
    crusher_triggers: dict[int, CrusherInfo] = {}
    teleporters: dict[int, TeleporterPadInfo] = {}
    traps: list[TrapClosetInfo] = []
    trap_doors: dict[int, TrapClosetInfo] = {}
    trap_triggers: dict[int, TrapClosetInfo] = {}
    remote_switches: dict[int, RemoteSwitchInfo] = {}
    remote_doors: dict[int, RemoteSwitchInfo] = {}
    window_sectors: set[int] = set()
    cell_theme: dict[int, str] = {}
    sector_wall_tex: dict[int, str] = {}
    room_main_sector: dict[int, int] = {}
    room_wall_tex: dict[int, str] = {}
    room_wall_sec_tex: dict[int, str] = {}
    pedestal_positions: dict[int, tuple[int, int]] = {}
    room_pedestal_sector: dict[int, int] = {}
    pillar_cells: dict[int, set[tuple[int, int]]] = {}
    hazard_cells: dict[int, set[tuple[int, int]]] = {}
    portal_cells_by_room: dict[int, set[tuple[int, int]]] = {r.room_id: set() for r in plan.rooms}
    door_markers: list[dict[str, Any]] = []
    lift_markers: list[dict[str, Any]] = []
    teleporter_links: list[dict[str, Any]] = []
    switch_bar_links: list[dict[str, Any]] = []
    remote_switch_links: list[dict[str, Any]] = []
    trap_markers: list[dict[str, Any]] = []
    bridge_links: list[dict[str, Any]] = []
    crusher_markers: list[dict[str, Any]] = []
    stair_sector_count = 0
    setpiece_count = 0
    dynamic_light_count = 0
    parapet_count = 0
    walkover_trap_count = 0
    balcony_cells: dict[int, set[tuple[int, int]]] = {}
    boss_dais_pos: dict[int, tuple[int, int]] = {}
    shaped_room_count = 0
    overlook_count = 0
    boss_arena_count = 0

    base_light, outdoor_light = LIGHT_MOOD_OFFSETS[config.lighting]
    rooms_by_id = {r.room_id: r for r in plan.rooms}

    # Collect portal cells (first & last slice of each corridor, plus windows)
    for st in corridors:
        if not st.footprints:
            continue
        for c in st.footprints[0]:
            portal_cells_by_room[st.room_a_id].add(c)
        for c in st.footprints[-1]:
            portal_cells_by_room[st.room_b_id].add(c)
    for w in windows:
        for c in w.cells:
            portal_cells_by_room[w.room_a_id].add(c)
            portal_cells_by_room[w.room_b_id].add(c)

    # 1. Stamp rooms, setpieces & prefabs
    for r in plan.rooms:
        theme = get_theme(r.theme_name)
        wall_t = rng.choice(theme.wall_primary)
        sec_t = rng.choice(theme.wall_secondary)
        room_wall_tex[r.room_id] = wall_t
        room_wall_sec_tex[r.room_id] = sec_t

        ov = r_ov_map.get(r.room_id) if r_ov_map else None
        pf = get_prefab(r.prefab_name) if r.prefab_name else None
        if r.is_outdoor:
            floor_t = theme.outdoor_floor
            ceil_t = SKY_FLAT
            r.light = outdoor_light
            wall_t = theme.outdoor_wall
            room_wall_tex[r.room_id] = wall_t
        else:
            floor_t = rng.choice(theme.floor_primary)
            ceil_t = rng.choice(theme.ceil_primary)
            jitter = rng.choice((-16, 0, 0, 16))
            r.light = max(96, min(224, base_light + jitter))

        if r.role == "secret":
            special = SECTOR_SECRET
            role = "secret"
            r.light = max(96, base_light - 16)
        else:
            special = SECTOR_NORMAL
            role = "room"

        if pf is not None:
            if pf.light is not None:
                r.light = max(80, min(248, int(pf.light)))
            if r.role == "boss_arena" or r.is_boss_arena or r.role in ("grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court"):
                min_cd = 224
            elif r.role in ("spiral_tower", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
                min_cd = 192
            elif r.role == "cavern":
                min_cd = 144
            else:
                min_cd = 128
            r.ceil_h = max(r.floor_h + pf.ceil_delta, r.floor_h + min_cd)

        if ov is not None:
            if ov.light is not None:
                r.light = max(80, min(248, int(ov.light)))
            if ov.ceil_delta is not None:
                if r.role == "boss_arena" or r.is_boss_arena or r.role in ("grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court"):
                    min_cd = 224
                elif r.role in ("spiral_tower", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
                    min_cd = 192
                elif r.role == "cavern":
                    min_cd = 144
                else:
                    min_cd = 128
                r.ceil_h = max(r.floor_h + ov.ceil_delta, r.floor_h + min_cd)

        main_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h,
            ceil_h=r.ceil_h,
            floor_tex=floor_t,
            ceil_tex=ceil_t,
            light=r.light,
            special=special,
            role=role,
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=wall_t,
        )
        room_main_sector[r.room_id] = main_sid
        for gx in range(r.gx0, r.gx1):
            for gy in range(r.gy0, r.gy1):
                cells[(gx, gy)] = ("full", main_sid)

        r.cutout_rects = []
        r.shape_kind = "octagon" if r.is_octagon else "rect"

        _monumental_roles = (
            "grand_plaza", "concentric_ring", "cross_bridge_hall",
            "watchtower_court", "flared_bastion", "causeway_nave",
            "cavern", "rotunda", "balcony_court",
        )

        # Architectural details
        if r.is_octagon and r.role not in ("cavern", "rotunda", "balcony_court"):
            _stamp_octagon_corners(r, cells, main_sid, portal_cells_by_room[r.room_id])
        elif (
            config.include_shaped_rooms
            and r.role not in (
                "start", "exit", "secret", "boss_arena", "overlook_hall",
                "spiral_tower", "tiered_arena", "nukage_bridge", "computer_lab",
                "hazard_chamber",
            ) + _monumental_roles
            and not r.is_boss_arena
            and r.width_cells >= 12
            and r.height_cells >= 12
            and rng.random() < 0.70
        ):
            shape = _stamp_room_silhouette_cutout(r, main_sid, cells, portal_cells_by_room[r.room_id], rng)
            if shape:
                r.shape_kind = shape
                shaped_room_count += 1

        if r.has_pillars and not r.is_boss_arena and r.role not in ("boss_arena", "overlook_hall") + _monumental_roles:
            _stamp_pillars(r, cells, portal_cells_by_room[r.room_id], pillar_cells)

        pset = pillar_cells.get(r.room_id, set())

        # Setpiece & Monumental room archetypes
        if r.role == "boss_arena" or r.is_boss_arena:
            if _stamp_boss_arena(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                boss_arena_count += 1
        elif r.role == "grand_plaza":
            if _stamp_grand_plaza(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, portal_cells_by_room[r.room_id], pillar_cells,
            ):
                setpiece_count += 1
        elif r.role == "concentric_ring":
            if _stamp_concentric_ring(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                r.shape_kind = "octagon"
        elif r.role == "cross_bridge_hall":
            if _stamp_cross_bridge_hall(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "watchtower_court":
            if _stamp_watchtower_court(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, balcony_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "flared_bastion":
            if _stamp_flared_bastion(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                r.shape_kind = "bevel_diag"
        elif r.role == "causeway_nave":
            if _stamp_causeway_nave(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "cavern":
            if _stamp_cavern(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], pillar_cells, hazard_cells,
                config, rng,
            ):
                setpiece_count += 1
                r.shape_kind = "cavern"
        elif r.role == "rotunda":
            if _stamp_rotunda(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], balcony_cells, pedestal_positions,
                config,
            ):
                setpiece_count += 1
                r.shape_kind = "rotunda"
        elif r.role == "balcony_court":
            if _stamp_balcony_court(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], balcony_cells, pillar_cells,
                config,
            ):
                setpiece_count += 1
                overlook_count += 1
        elif r.role == "overlook_hall":
            if _stamp_overlook_hall(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, balcony_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                overlook_count += 1
        elif r.role == "tiered_arena":
            _stamp_tiered_arena(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
            )
            setpiece_count += 1
        elif r.role == "spiral_tower":
            _stamp_spiral_tower(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pedestal_positions, pillar_cells,
            )
            setpiece_count += 1
        elif r.role == "nukage_bridge":
            _stamp_nukage_bridge(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t, hazard_cells,
            )
            setpiece_count += 1
        elif r.role == "computer_lab":
            _stamp_computer_lab(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t, portal_cells_by_room[r.room_id],
            )
            setpiece_count += 1
        else:
            if r.has_hazard:
                _stamp_hazard_pit(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, wall_t, ceil_t, pset, hazard_cells,
                )

            if r.role in ("key_shrine", "secret"):
                _stamp_pedestal(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, wall_t, ceil_t, pedestal_positions, room_pedestal_sector, pset,
                )
            elif config.room_detail in ("balanced", "rich"):
                _stamp_skylight_or_light(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    floor_t, r.theme_name, wall_t, config, rng, pset,
                    portal_cells=portal_cells_by_room[r.room_id],
                )

        if not r.has_hazard and r.role not in ("start", "exit", "key_shrine", "secret") + _monumental_roles:
            _stamp_wall_articulation(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], pillar_cells,
                floor_t, ceil_t, wall_t, config, rng,
            )

        if pf is not None and pf.features and r.role not in ("start", "exit", "key_shrine", "secret"):
            _stamp_prefab_features(
                r, pf.features, cells, sectors, cell_theme, sector_wall_tex,
                wall_t, floor_t, ceil_t, pillar_cells, hazard_cells,
            )

        if config.include_parapets and r.is_outdoor:
            if _stamp_courtyard_parapets(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], r.theme_name, wall_t,
            ):
                parapet_count += 1

    # 2. Stamp corridors, doors, security bars, lifts, crushers, and stairs
    pending_bars: list[tuple[int, int, int, tuple[int, int]]] = []  # (bar_id, tag, bar_sid, bar_pos)
    crusher_cap = 2 if config.size in ("large", "huge") else 1
    crushers_placed = 0
    pending_turn_chamfers: list[tuple[list[tuple[int, int]], set[tuple[int, int]], int]] = []
    for st in corridors:
        ra = rooms_by_id[st.room_a_id]
        rb = rooms_by_id[st.room_b_id]
        theme_name = ra.theme_name
        theme = get_theme(theme_name)
        corr_wall = rng.choice(theme.corridor_wall)
        corr_floor = rng.choice(theme.corridor_floor)
        corr_ceil = rng.choice(theme.corridor_ceil)
        door_tex = rng.choice(theme.door_tex)

        height_to_sid: dict[tuple[int, int, bool], int] = {}
        lift_set = set(st.lift_slices)
        lift_sid: int | None = None
        lift_cells_all: list[tuple[int, int]] = []
        lift_tag = 0

        crusher_idx: int | None = None
        crusher_sid: int | None = None
        crusher_tag = 0
        crusher_trig_sids: dict[int, int] = {}
        crusher_cells_all: list[tuple[int, int]] = []

        if st.lift_slices:
            high_fl = max(ra.floor_h, rb.floor_h)
            low_fl = min(ra.floor_h, rb.floor_h)
            lift_tag = tags.next_tag()
            lift_ceil = max(st.slice_ceils[st.lift_slices[0]], high_fl + 128)
            lift_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=high_fl,
                ceil_h=lift_ceil,
                floor_tex=theme.lift_floor,
                ceil_tex=corr_ceil,
                light=min(224, base_light + 24),
                tag=lift_tag,
                role="lift",
                room_id=ra.room_id,
                theme_name=theme_name,
                wall_tex=theme.support_tex,
            )
        elif (
            config.include_crushers
            and not st.is_secret
            and not st.is_diagonal
            and crushers_placed < crusher_cap
            and len(st.footprints) >= 7
        ):
            for mid in range(2, len(st.footprints) - 2):
                idxs = (mid - 1, mid, mid + 1)
                if any(i in st.door_indices or i in st.bar_indices or i in lift_set for i in idxs):
                    continue
                fls = [st.step_heights[i] for i in idxs]
                if not (fls[0] == fls[1] == fls[2]):
                    continue
                sets = [set(st.footprints[i]) for i in idxs]
                if (sets[0] & sets[1]) or (sets[1] & sets[2]) or (sets[0] & sets[2]):
                    continue
                if any(c in cells for s in sets for c in s):
                    continue
                # Verify 3 consecutive slices travel along a straight axis
                cents = [
                    (sum(c[0] for c in sl) / len(sl), sum(c[1] for c in sl) / len(sl))
                    for sl in (st.footprints[mid - 1], st.footprints[mid], st.footprints[mid + 1])
                ]
                dx1, dy1 = cents[1][0] - cents[0][0], cents[1][1] - cents[0][1]
                dx2, dy2 = cents[2][0] - cents[1][0], cents[2][1] - cents[1][1]
                if (abs(dx1 * dy2 - dy1 * dx2) > 1e-4) or (dx1 * dx2 + dy1 * dy2 <= 0):
                    continue
                crusher_idx = mid
                c_fl = fls[1]
                crusher_tag = tags.next_tag()
                c_ceil = max(st.slice_ceils[mid], c_fl + 104)
                crusher_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=c_fl,
                    ceil_h=c_ceil,
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=theme.lift_floor,
                    light=min(224, base_light + 24),
                    tag=crusher_tag,
                    role="crusher",
                    room_id=ra.room_id,
                    theme_name=theme_name,
                    wall_tex=theme.support_tex,
                )
                for ti in (mid - 1, mid + 1):
                    crusher_trig_sids[ti] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=c_fl,
                        ceil_h=st.slice_ceils[ti],
                        floor_tex=theme.pedestal_floor,
                        ceil_tex=corr_ceil,
                        light=min(224, base_light + 16),
                        role="crusher_trig",
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                break

        for idx, sl in enumerate(st.footprints):
            fl = st.step_heights[idx]
            cl = st.slice_ceils[idx]

            if idx in st.bar_indices:
                if any(c in cells and sectors[cells[c][-1]].role in ("door", "trap_door", "bar", "lift") for c in sl):
                    continue
                bar_id = st.bar_indices[idx]
                bar_tag = tags.next_tag()
                adj_ceil = max(cl, fl + 128)
                bar_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=fl + 80,
                    ceil_h=adj_ceil,
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=corr_ceil,
                    light=min(224, base_light + 16),
                    tag=bar_tag,
                    role="bar",
                    room_id=ra.room_id,
                    theme_name=theme_name,
                    wall_tex=theme.bar_tex,
                )
                for c in sl:
                    cells[c] = ("full", bar_sid)
                mx = int(sum((c[0] + 0.5) * MICRO_CELL for c in sl) / len(sl))
                my = int(sum((c[1] + 0.5) * MICRO_CELL for c in sl) / len(sl))
                pending_bars.append((bar_id, bar_tag, bar_sid, (mx, my)))
                continue

            if idx in lift_set and lift_sid is not None:
                for c in sl:
                    if c not in cells:
                        cells[c] = ("full", lift_sid)
                        lift_cells_all.append(c)
                continue

            if crusher_idx is not None and crusher_sid is not None:
                if idx == crusher_idx:
                    for c in sl:
                        if c not in cells:
                            cells[c] = ("full", crusher_sid)
                            crusher_cells_all.append(c)
                    continue
                if idx in crusher_trig_sids:
                    tsid = crusher_trig_sids[idx]
                    for c in sl:
                        if c not in cells:
                            cells[c] = ("full", tsid)
                    continue

            stamped_door = False
            if idx in st.door_indices:
                key_color = st.door_indices[idx]

                def _door_slice_clear(cand_sl: list[tuple[int, int]]) -> bool:
                    for cx, cy in cand_sl:
                        if (cx, cy) in cells and sectors[cells[(cx, cy)][-1]].role in ("door", "trap_door", "bar", "lift"):
                            return False
                        for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nb = cells.get((cx + ox, cy + oy))
                            if nb is not None and sectors[nb[-1]].role in ("door", "trap_door"):
                                return False
                    return True

                target_sl = sl
                if not _door_slice_clear(target_sl):
                    if key_color is not None:
                        shifted_idx = idx + (1 if idx == 0 else -1)
                        if 0 <= shifted_idx < len(st.footprints) and _door_slice_clear(st.footprints[shifted_idx]):
                            target_sl = st.footprints[shifted_idx]
                        else:
                            target_sl = []
                    else:
                        target_sl = []

                if target_sl:
                    d_sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=fl,
                        ceil_h=fl,
                        floor_tex=corr_floor,
                        ceil_tex=corr_ceil,
                        light=max(112, base_light - 8),
                        role="door",
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                    if idx == 0:
                        sectors[room_main_sector[ra.room_id]].ceil_h = max(
                            sectors[room_main_sector[ra.room_id]].ceil_h, fl + 112
                        )
                    if idx == len(st.footprints) - 1:
                        sectors[room_main_sector[rb.room_id]].ceil_h = max(
                            sectors[room_main_sector[rb.room_id]].ceil_h, fl + 112
                        )

                    axis = "x" if (st.dir_start[0] != 0 if idx == 0 else st.dir_end[0] != 0) else "y"
                    parent_wall = room_wall_tex.get(ra.room_id, corr_wall)
                    d_info = DoorInfo(
                        sector_id=d_sid,
                        cells=list(target_sl),
                        key_color=key_color,
                        is_secret=st.is_secret,
                        axis=axis,
                        room_a_id=ra.room_id,
                        room_b_id=rb.room_id,
                        tex=parent_wall if st.is_secret else door_tex,
                        normal_wall_tex=parent_wall,
                    )
                    doors[d_sid] = d_info
                    for c in target_sl:
                        cells[c] = ("full", d_sid)
                    mx = int(sum((c[0] + 0.5) * MICRO_CELL for c in target_sl) / len(target_sl))
                    my = int(sum((c[1] + 0.5) * MICRO_CELL for c in target_sl) / len(target_sl))
                    door_markers.append({
                        "x": mx,
                        "y": my,
                        "key_color": key_color,
                        "is_secret": st.is_secret,
                    })
                    stamped_door = (target_sl is sl)

            if not stamped_door:
                prev_fl = st.step_heights[idx - 1] if idx > 0 else fl
                is_stair = (not lift_set) and (
                    (fl != prev_fl) or (idx + 1 < len(st.footprints) and st.step_heights[idx + 1] != fl)
                )
                if is_stair:
                    c_role = "stair"
                    c_fl_tex = theme.pedestal_floor
                elif st.connection_type == "archway":
                    c_role = "archway"
                    c_fl_tex = theme.pedestal_floor
                elif st.connection_type == "foyer":
                    c_role = "foyer"
                    c_fl_tex = theme.floor_secondary[0]
                else:
                    c_role = "corridor"
                    c_fl_tex = corr_floor
                key = (fl, cl, c_role)
                sid = height_to_sid.get(key)
                if sid is None:
                    sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=fl,
                        ceil_h=cl,
                        floor_tex=c_fl_tex,
                        ceil_tex=corr_ceil,
                        light=min(224, base_light) if c_role in ("archway", "foyer") else max(104, base_light - 16),
                        role=c_role,
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                    height_to_sid[key] = sid
                    if is_stair:
                        stair_sector_count += 1
                is_turn_sq = (
                    st.connection_type == "corridor"
                    and not st.is_diagonal
                    and len(sl) > st.width_cells
                    and idx not in st.door_indices
                    and idx not in st.bar_indices
                    and idx not in lift_set
                    and idx != crusher_idx
                    and idx not in crusher_trig_sids
                )
                new_turn_cells: list[tuple[int, int]] = []
                for c in sl:
                    if c not in cells:
                        cells[c] = ("full", sid)
                        if is_turn_sq:
                            new_turn_cells.append(c)
                if is_turn_sq and len(new_turn_cells) >= 4:
                    pending_turn_chamfers.append((list(sl), set(new_turn_cells), sid))

        if st.is_diagonal and st.diag_triangles:
            tri_leg_offsets = {
                "SE": ((1, 0), (0, -1)),
                "NW": ((-1, 0), (0, 1)),
                "SW": ((-1, 0), (0, -1)),
                "NE": ((1, 0), (0, 1)),
            }
            excluded_tri_roles = ("door", "trap_door", "bar", "lift", "window")
            for (tx, ty), tri_kind, _s_idx in st.diag_triangles:
                if (tx, ty) in cells:
                    continue
                offs = tri_leg_offsets.get(tri_kind)
                if not offs:
                    continue
                n1 = (tx + offs[0][0], ty + offs[0][1])
                n2 = (tx + offs[1][0], ty + offs[1][1])
                e1 = cells.get(n1)
                e2 = cells.get(n2)
                if e1 is None or e2 is None or e1[0] != "full" or e2[0] != "full":
                    continue
                sid1, sid2 = e1[-1], e2[-1]
                if sectors[sid1].role in excluded_tri_roles or sectors[sid2].role in excluded_tri_roles:
                    continue
                if abs(sectors[sid1].floor_h - sectors[sid2].floor_h) > 24:
                    continue
                cells[(tx, ty)] = ("tri", tri_kind, sid1)

        if lift_sid is not None and lift_cells_all:
            lx = int(sum((c[0] + 0.5) * MICRO_CELL for c in lift_cells_all) / len(lift_cells_all))
            ly = int(sum((c[1] + 0.5) * MICRO_CELL for c in lift_cells_all) / len(lift_cells_all))
            lifts[lift_sid] = LiftInfo(
                sector_id=lift_sid,
                tag=lift_tag,
                low_floor=min(ra.floor_h, rb.floor_h),
                high_floor=max(ra.floor_h, rb.floor_h),
                cells=lift_cells_all,
                cx=lx,
                cy=ly,
            )
            lift_markers.append({"x": lx, "y": ly, "tag": lift_tag})

        if crusher_sid is not None and crusher_cells_all:
            cx_cr = int(sum((c[0] + 0.5) * MICRO_CELL for c in crusher_cells_all) / len(crusher_cells_all))
            cy_cr = int(sum((c[1] + 0.5) * MICRO_CELL for c in crusher_cells_all) / len(crusher_cells_all))
            c_info = CrusherInfo(
                sector_id=crusher_sid,
                tag=crusher_tag,
                cells=crusher_cells_all,
                trigger_sids=list(crusher_trig_sids.values()),
                cx=cx_cr,
                cy=cy_cr,
            )
            crushers[crusher_sid] = c_info
            for tsid in crusher_trig_sids.values():
                crusher_triggers[tsid] = c_info
            crusher_markers.append({"x": cx_cr, "y": cy_cr, "tag": crusher_tag})
            crushers_placed += 1

    # 3. Stamp lookout windows
    for w in windows:
        ra = rooms_by_id[w.room_a_id]
        theme = get_theme(ra.theme_name)
        w_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=w.floor_h,
            ceil_h=w.ceil_h,
            floor_tex=theme.pedestal_floor,
            ceil_tex=rng.choice(theme.corridor_ceil),
            light=min(224, base_light + 16),
            role="window",
            room_id=ra.room_id,
            theme_name=ra.theme_name,
            wall_tex=theme.trim_lower,
        )
        window_sectors.add(w_sid)
        for c in w.cells:
            if c not in cells:
                cells[c] = ("full", w_sid)

    # 3b. Deferred corridor bend chamfers (after all corridor legs and windows are stamped)
    _excluded_chamfer_adj = ("door", "trap_door", "bar", "lift", "window", "crusher")
    for sl_t, new_t_set, c_sid in pending_turn_chamfers:
        xs_t = {c[0] for c in sl_t}
        ys_t = {c[1] for c in sl_t}
        if len(xs_t) < 2 or len(ys_t) < 2:
            continue
        tx0, tx1 = min(xs_t), max(xs_t)
        ty0, ty1 = min(ys_t), max(ys_t)
        corner_specs = (
            (tx0, ty0, "NE", ((-1, 0), (0, -1)), ((1, 0), (0, 1))),
            (tx1, ty0, "NW", ((1, 0), (0, -1)), ((-1, 0), (0, 1))),
            (tx0, ty1, "SE", ((-1, 0), (0, 1)), ((1, 0), (0, -1))),
            (tx1, ty1, "SW", ((1, 0), (0, 1)), ((-1, 0), (0, -1))),
        )
        outer_matches = [
            spec for spec in corner_specs
            if all((spec[0] + ox, spec[1] + oy) not in cells for ox, oy in spec[3])
        ]
        if len(outer_matches) != 1:
            continue
        cx, cy, tk, _empty_dirs, inside_dirs = outer_matches[0]
        if (cx, cy) not in new_t_set or cells.get((cx, cy)) != ("full", c_sid):
            continue
        if not all(cells.get((cx + ix, cy + iy)) == ("full", c_sid) for ix, iy in inside_dirs):
            continue
        if any(
            (e_nb := cells.get((cx + dx, cy + dy))) is not None
            and sectors[e_nb[-1]].role in _excluded_chamfer_adj
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1))
        ):
            continue
        cells[(cx, cy)] = ("tri", tk, c_sid)

    # 4. Stamp Exit Alcove on exit room
    exit_room = rooms_by_id[plan.exit_room_id]
    exit_info = _stamp_exit_alcove(
        exit_room,
        cells,
        sectors,
        cell_theme,
        sector_wall_tex,
        portal_cells_by_room[exit_room.room_id],
        room_wall_tex[exit_room.room_id],
    )

    # 4b. Stamp Secret Exit Alcove (S1 51)
    secret_exit_info: ExitAlcoveInfo | None = None
    if config.include_secret_exits or force_secret_exit:
        sec_exit_room: RoomMeta | None = None
        if plan.secret_room_ids:
            sec_cands = [rooms_by_id[rid] for rid in plan.secret_room_ids if rid in rooms_by_id]
            sec_cands.sort(key=lambda r: (r.progress, r.room_id), reverse=True)
            sec_exit_room = sec_cands[0]
        elif force_secret_exit:
            alt = [
                r for r in plan.rooms
                if r.room_id not in (plan.start_room_id, plan.exit_room_id) and r.role != "secret"
            ]
            if alt:
                alt.sort(key=lambda r: (r.progress, r.room_id), reverse=True)
                sec_exit_room = alt[0]
        if sec_exit_room is not None:
            secret_exit_info = _stamp_secret_exit_alcove(
                sec_exit_room,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[sec_exit_room.room_id],
                room_wall_tex[sec_exit_room.room_id],
            )
            sectors[room_main_sector[sec_exit_room.room_id]].ceil_h = max(
                sectors[room_main_sector[sec_exit_room.room_id]].ceil_h,
                sectors[secret_exit_info.sector_id].ceil_h + 32,
            )

    # 5. Stamp release switch alcoves for security bars
    for bar_id, bar_tag, bar_sid, bar_pos in pending_bars:
        sw_room_id = plan.switch_bar_rooms.get(bar_id)
        if sw_room_id is None:
            continue
        sw_room = rooms_by_id[sw_room_id]
        sb_info = _stamp_bar_switch_alcove(
            sw_room, bar_id, bar_tag, bar_sid, bar_pos,
            cells, sectors, cell_theme, sector_wall_tex,
            portal_cells_by_room[sw_room_id],
        )
        bars[bar_sid] = sb_info
        switch_bar_links.append({
            "switch_pos": sb_info.switch_pos,
            "bar_pos": sb_info.bar_pos,
            "tag": bar_tag,
        })

    # 5a. Stamp remote switch-unlocked bonus vaults (S1 103)
    if config.include_remote_switches and len(plan.rooms) >= 5:
        rem_cap = 2 if config.size in ("large", "huge") else 1
        adj_zone: dict[int, set[int]] = {r.room_id: set() for r in plan.rooms}
        for e in plan.edges:
            if not e.is_teleport:
                adj_zone[e.a].add(e.b)
                adj_zone[e.b].add(e.a)
        rem_targets = [
            r for r in plan.rooms
            if r.role not in ("start", "exit", "secret")
            and r.width_cells >= 10 and r.height_cells >= 10
        ]
        used_rem_rooms: set[int] = set()
        rem_placed = 0
        for target_r in rem_targets:
            if rem_placed >= rem_cap:
                break
            if target_r.room_id in used_rem_rooms:
                continue
            # Pick a switch room in the same zone (prefer neighbor)
            same_z = [
                r for r in plan.rooms
                if r.zone == target_r.zone
                and r.role not in ("secret", "exit")
                and r.room_id != target_r.room_id
                and r.room_id not in used_rem_rooms
            ]
            nbs = [r for r in same_z if r.room_id in adj_zone[target_r.room_id]]
            sw_r = nbs[0] if nbs else (same_z[0] if same_z else target_r)
            rem_tag = tags.next_tag()
            rs_info = _stamp_remote_switch_vault(
                target_r,
                sw_r,
                rem_tag,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[target_r.room_id],
                portal_cells_by_room[sw_r.room_id],
                room_wall_tex[target_r.room_id],
            )
            if rs_info is None:
                continue
            remote_switches[rs_info.door_sid] = rs_info
            remote_doors[rs_info.door_sid] = rs_info
            remote_switch_links.append({
                "switch_pos": rs_info.switch_pos,
                "vault_pos": rs_info.vault_pos,
                "tag": rem_tag,
            })
            used_rem_rooms.add(target_r.room_id)
            used_rem_rooms.add(sw_r.room_id)
            rem_placed += 1

    # 5b. Stamp switch-raised hazard bridges (S1 20)
    if config.include_bridges and config.include_hazards:
        bridge_placed = 0
        for r in plan.rooms:
            if bridge_placed >= 2:
                break
            if r.role in ("start", "exit", "secret", "nukage_bridge"):
                continue
            if r.room_id not in hazard_cells:
                continue
            main_sid = room_main_sector[r.room_id]
            br_tag = tags.next_tag()
            br_info = _stamp_raising_bridge(
                r,
                main_sid,
                sectors[main_sid].floor_tex,
                sectors[main_sid].ceil_tex,
                room_wall_tex[r.room_id],
                br_tag,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[r.room_id],
                hazard_cells,
            )
            if br_info is not None:
                bridges[br_info.bridge_sid] = br_info
                bridge_links.append({
                    "switch_pos": br_info.switch_pos,
                    "bridge_pos": br_info.bridge_pos,
                    "tag": br_tag,
                })
                bridge_placed += 1

    # 6. Stamp Key-Pickup Ambush Trap Closets & Walkover Lowering-Wall Traps
    if config.include_traps and config.monster_density != "none":
        trap_candidates = [r for r in plan.rooms if r.role == "key_shrine" and r.room_id in room_pedestal_sector]
        if not trap_candidates:
            # No keys? Pick up to 1 arena or exit room with a fresh 2x2 trigger pad
            fb = [r for r in plan.rooms if r.role in ("arena", "exit") and r.width_cells >= 12 and r.height_cells >= 12]
            if fb:
                r = fb[0]
                ped_sid = _stamp_pedestal(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, room_wall_tex[r.room_id],
                    sectors[room_main_sector[r.room_id]].ceil_tex,
                    pedestal_positions, room_pedestal_sector,
                    pillar_cells.get(r.room_id, set()),
                )
                if ped_sid is not None:
                    trap_candidates = [r]
        for r in trap_candidates:
            ped_sid = room_pedestal_sector[r.room_id]
            trig_pos = pedestal_positions[r.room_id]
            trap_tag = tags.next_tag()
            t_info = _stamp_trap_closet(
                r, ped_sid, trig_pos, trap_tag,
                cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], room_wall_tex[r.room_id],
                trap_style="door",
            )
            if t_info is not None:
                traps.append(t_info)
                trap_doors[t_info.door_sid] = t_info
                trap_triggers[ped_sid] = t_info
                trap_markers.append({
                    "trigger_pos": t_info.trigger_pos,
                    "closet_pos": t_info.closet_pos,
                    "tag": trap_tag,
                    "trap_style": "door",
                })

        walkover_trap_count = _stamp_room_entry_traps(
            plan, config, tags, cells, sectors, cell_theme, sector_wall_tex,
            room_main_sector, portal_cells_by_room, room_wall_tex,
            traps, trap_doors, trap_triggers, trap_markers,
        )

    # 7. Place safe same-subzone Teleporter pads
    _place_teleporters(
        plan, config, tags, cells, sectors, cell_theme, sector_wall_tex,
        room_main_sector, portal_cells_by_room, teleporters, teleporter_links, rng,
    )

    # 8. Apply dynamic sector lighting (flicker / blink / oscillate)
    if config.include_dynamic_lights:
        dynamic_light_count = _apply_dynamic_lighting(
            plan, cells, sectors, cell_theme, sector_wall_tex,
            room_main_sector, pillar_cells, portal_cells_by_room,
            config, rng,
        )

    # Guarantee adjacent room/corridor ceilings are >= door/trap_door/remote_door floor + 112
    for d_info in doors.values():
        d_fl = sectors[d_info.sector_id].floor_h
        for c in d_info.cells:
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = cells.get((c[0] + ox, c[1] + oy))
                if not nb:
                    continue
                nb_sid = nb[-1]
                if nb_sid != d_info.sector_id and nb_sid not in doors:
                    sectors[nb_sid].ceil_h = max(sectors[nb_sid].ceil_h, d_fl + 112)
    for t_info in traps:
        if t_info.trap_style == "lower_wall":
            rm_fl = rooms_by_id[t_info.room_id].floor_h
            sectors[room_main_sector[t_info.room_id]].ceil_h = max(
                sectors[room_main_sector[t_info.room_id]].ceil_h, rm_fl + 128
            )
            sectors[t_info.door_sid].ceil_h = max(
                sectors[t_info.door_sid].ceil_h, sectors[t_info.door_sid].floor_h + 16
            )
            sectors[t_info.closet_sid].ceil_h = max(sectors[t_info.closet_sid].ceil_h, rm_fl + 128)
        else:
            d_fl = sectors[t_info.door_sid].floor_h
            sectors[room_main_sector[t_info.room_id]].ceil_h = max(
                sectors[room_main_sector[t_info.room_id]].ceil_h, d_fl + 112
            )
            sectors[t_info.closet_sid].ceil_h = max(sectors[t_info.closet_sid].ceil_h, d_fl + 112)
    for rs_info in remote_doors.values():
        d_fl = sectors[rs_info.door_sid].floor_h
        parent_rm_id = sectors[rs_info.door_sid].room_id
        if parent_rm_id in room_main_sector:
            sectors[room_main_sector[parent_rm_id]].ceil_h = max(
                sectors[room_main_sector[parent_rm_id]].ceil_h, d_fl + 112
            )
        sectors[rs_info.vault_sid].ceil_h = max(sectors[rs_info.vault_sid].ceil_h, d_fl + 104)

    # 9. Stamp Boom / MBF21 control sectors, conveyors, deep water, translucent windows, silent teleporters & voodoo scripts
    boom_silent_tp: set[int] = set()
    boom_translucent: set[int] = set()
    boom_control_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = {}
    voodoo_trigger_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = {}
    voodoo_doll_positions: list[tuple[int, int]] = []
    boom_conveyor_count = 0
    boom_deep_water_count = 0
    boom_voodoo_count = 0

    if config.map_format in ("boom", "mbf21") and cells:
        if config.include_boom_translucent:
            boom_translucent.update(window_sectors)
        if config.include_boom_silent_tp:
            for sid, tp in teleporters.items():
                if tp.is_source:
                    boom_silent_tp.add(sid)

        max_gx = max(c[0] for c in cells) + 16
        by_cur = min(c[1] for c in cells)
        base_theme_name = plan.rooms[0].theme_name if plan.rooms else "techbase"
        base_theme = get_theme(base_theme_name)

        def _stamp_dummy_2x2(
            fl_h: int, cl_h: int, fl_tex: str, cl_tex: str, lt: int,
            special: int, tag: int, kind: str,
        ) -> None:
            nonlocal by_cur
            dsid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=fl_h, ceil_h=cl_h, floor_tex=fl_tex, ceil_tex=cl_tex,
                light=lt, special=SECTOR_NORMAL, tag=0,
                role="boom_control", room_id=-1,
                theme_name=base_theme_name, wall_tex=base_theme.wall_primary[0],
            )
            for ix in (0, 1):
                for iy in (0, 1):
                    cells[(max_gx + ix, by_cur + iy)] = ("full", dsid)
            # West edge goes BL -> TL (+Y north, 2 cells = 64u -> 2 u/tic for special 253)
            boom_control_lines[((max_gx, by_cur), (max_gx, by_cur + 1))] = (special, tag, kind)
            boom_control_lines[((max_gx, by_cur + 1), (max_gx, by_cur + 2))] = (special, tag, kind)
            by_cur += 6

        haz_sids = [
            sid for sid, sec in enumerate(sectors)
            if sec.role == "hazard" and sec.tag == 0
        ]
        water_sid: int | None = None
        conv_sids: list[int] = []
        if haz_sids:
            # Reserve 1 hazard pit for Boom 242 deep water and up to 2 others for 253 conveyors
            water_sid = haz_sids[0]
            if config.include_boom_conveyors:
                conv_sids = haz_sids[1:3]

        if config.include_boom_conveyors and not conv_sids:
            # Fallback: pick 1 clean corridor strip with tag == 0
            corr_cands = [
                sid for sid, sec in enumerate(sectors)
                if sec.role == "corridor" and sec.tag == 0
            ]
            if corr_cands:
                conv_sids = [corr_cands[0]]

        if water_sid is not None:
            w_sec = sectors[water_sid]
            w_tag = tags.next_tag()
            w_sec.tag = w_tag
            _stamp_dummy_2x2(
                w_sec.floor_h + 16,
                max(w_sec.ceil_h, w_sec.floor_h + 128),
                w_sec.floor_tex,
                w_sec.ceil_tex,
                max(96, w_sec.light - 24),
                SPECIAL_BOOM_DEEP_WATER,
                w_tag,
                "boom_deep_water",
            )
            boom_deep_water_count += 1

        for c_sid in conv_sids:
            c_sec = sectors[c_sid]
            c_tag = tags.next_tag()
            c_sec.tag = c_tag
            _stamp_dummy_2x2(
                c_sec.floor_h,
                max(c_sec.ceil_h, c_sec.floor_h + 128),
                c_sec.floor_tex,
                c_sec.ceil_tex,
                c_sec.light,
                SPECIAL_BOOM_SCROLL_CARRY,
                c_tag,
                "boom_conveyor",
            )
            boom_conveyor_count += 1

        if config.include_boom_voodoo and config.monster_density != "none":
            v_cands = [
                r for r in plan.rooms
                if r.room_id in room_main_sector
                and r.role in (
                    "arena", "tiered_arena", "hub", "grand_plaza", "concentric_ring",
                    "cross_bridge_hall", "watchtower_court", "flared_bastion",
                    "causeway_nave", "rotunda", "balcony_court", "standard", "exit",
                )
                and r.width_cells >= 12 and r.height_cells >= 12
            ]
            # Prefer non-trap rooms first, then any arena
            used_trap_rids = {t.room_id for t in traps}
            v_cands.sort(key=lambda r: (r.room_id in used_trap_rids, r.role != "arena", r.room_id))
            for vr in v_cands:
                main_sid = room_main_sector[vr.room_id]
                v_theme = get_theme(vr.theme_name)
                portals = portal_cells_by_room[vr.room_id]
                mx = (vr.gx0 + vr.gx1) // 2 - 1
                my = (vr.gy0 + vr.gy1) // 2 - 1
                patch = None
                for ox, oy in ((0, 0), (-3, 0), (3, 0), (0, -3), (0, 3), (-3, -3), (3, 3)):
                    cand = [(mx + ox + ix, my + oy + iy) for ix in (0, 1) for iy in (0, 1)]
                    if all(cells.get(c) == ("full", main_sid) for c in cand) and not any(
                        abs(cx - px) <= 2 and abs(cy - py) <= 2 for cx, cy in cand for px, py in portals
                    ):
                        patch = cand
                        break
                if patch is None:
                    continue
                trig_pos = (
                    int(sum((c[0] + 0.5) * MICRO_CELL for c in patch) / len(patch)),
                    int(sum((c[1] + 0.5) * MICRO_CELL for c in patch) / len(patch)),
                )
                closet_tag = tags.next_tag()
                pad_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=vr.floor_h,
                    ceil_h=vr.ceil_h,
                    floor_tex=v_theme.pedestal_floor,
                    ceil_tex=sectors[main_sid].ceil_tex,
                    light=min(224, vr.light + 24),
                    role="tripwire",
                    room_id=vr.room_id,
                    theme_name=vr.theme_name,
                    wall_tex=room_wall_tex[vr.room_id],
                )
                closet_t_info = _stamp_trap_closet(
                    vr, pad_sid, trig_pos, closet_tag,
                    cells, sectors, cell_theme, sector_wall_tex,
                    portals, room_wall_tex[vr.room_id],
                    trap_style="lower_wall",
                )
                if closet_t_info is None:
                    sectors.pop()
                    cell_theme.pop(pad_sid, None)
                    sector_wall_tex.pop(pad_sid, None)
                    continue
                for c in patch:
                    cells[c] = ("full", pad_sid)

                belt_tag = tags.next_tag()
                gate_tag = tags.next_tag()
                by0 = by_cur
                by_cur += 14
                fl_t = base_theme.floor_primary[0]
                cl_t = base_theme.ceil_primary[0]
                wl_t = base_theme.wall_primary[0]

                track_south_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                gate_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=0, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=gate_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                track_mid_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                track_north_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                for ix in (0, 1):
                    for ry in range(0, 3):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_south_sid)
                    cells[(max_gx + ix, by0 + 3)] = ("full", gate_sid)
                    for ry in range(4, 7):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_mid_sid)
                    for ry in range(7, 12):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_north_sid)

                # Dummy 2x2 conveyor driver sector for the voodoo belt (2 u/tic north)
                _stamp_dummy_2x2(
                    0, 128, fl_t, cl_t, 160,
                    SPECIAL_BOOM_SCROLL_CARRY, belt_tag, "boom_conveyor",
                )

                # South-facing W1 38 line between rows +6 (south/front) and +7 (north/back)
                voodoo_trigger_lines[((max_gx, by0 + 7), (max_gx + 1, by0 + 7))] = (
                    SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag, "voodoo_trigger",
                )
                voodoo_trigger_lines[((max_gx + 1, by0 + 7), (max_gx + 2, by0 + 7))] = (
                    SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag, "voodoo_trigger",
                )
                voodoo_doll_positions.append(((max_gx + 1) * MICRO_CELL, int((by0 + 1.5) * MICRO_CELL)))

                sectors[main_sid].ceil_h = max(sectors[main_sid].ceil_h, vr.floor_h + 128)
                sectors[closet_t_info.door_sid].ceil_h = max(
                    sectors[closet_t_info.door_sid].ceil_h,
                    sectors[closet_t_info.door_sid].floor_h + 16,
                )
                sectors[closet_t_info.closet_sid].ceil_h = max(
                    sectors[closet_t_info.closet_sid].ceil_h, vr.floor_h + 128
                )

                voodoo_t_info = TrapClosetInfo(
                    room_id=vr.room_id,
                    trap_tag=gate_tag,
                    trigger_pedestal_sid=pad_sid,
                    door_sid=gate_sid,
                    closet_sid=track_mid_sid,
                    closet_cells=[],
                    facing_angle=90,
                    trigger_pos=trig_pos,
                    closet_pos=((max_gx + 1) * MICRO_CELL, (by0 + 8) * MICRO_CELL),
                    wall_tex=room_wall_tex[vr.room_id],
                    trap_style="door",
                )
                trap_doors[gate_sid] = voodoo_t_info
                trap_triggers[pad_sid] = voodoo_t_info
                traps.append(closet_t_info)
                trap_doors[closet_t_info.door_sid] = closet_t_info
                trap_markers.append({
                    "trigger_pos": trig_pos,
                    "closet_pos": closet_t_info.closet_pos,
                    "tag": closet_tag,
                    "trap_style": "lower_wall",
                })
                boom_voodoo_count = 1
                break

    return BuiltGeometry(
        sectors=sectors,
        cells=cells,
        doors=doors,
        lifts=lifts,
        bars=bars,
        bridges=bridges,
        crushers=crushers,
        crusher_triggers=crusher_triggers,
        teleporters=teleporters,
        traps=traps,
        trap_doors=trap_doors,
        trap_triggers=trap_triggers,
        remote_switches=remote_switches,
        remote_doors=remote_doors,
        window_sectors=window_sectors,
        exit_info=exit_info,
        secret_exit_info=secret_exit_info,
        room_main_sector=room_main_sector,
        pedestal_positions=pedestal_positions,
        room_pedestal_sector=room_pedestal_sector,
        pillar_cells=pillar_cells,
        hazard_cells=hazard_cells,
        portal_cells_by_room=portal_cells_by_room,
        door_markers=door_markers,
        lift_markers=lift_markers,
        teleporter_links=teleporter_links,
        switch_bar_links=switch_bar_links,
        remote_switch_links=remote_switch_links,
        trap_markers=trap_markers,
        bridge_links=bridge_links,
        crusher_markers=crusher_markers,
        stair_sector_count=stair_sector_count,
        setpiece_count=setpiece_count,
        dynamic_light_count=dynamic_light_count,
        parapet_count=parapet_count,
        walkover_trap_count=walkover_trap_count,
        balcony_cells=balcony_cells,
        boss_dais_pos=boss_dais_pos,
        shaped_room_count=shaped_room_count,
        overlook_count=overlook_count,
        boss_arena_count=boss_arena_count,
        enable_sound_blocking=config.include_sound_blocking,
        cell_theme=cell_theme,
        room_wall_tex=room_wall_tex,
        room_wall_sec_tex=room_wall_sec_tex,
        sector_wall_tex=sector_wall_tex,
        map_format=config.map_format,
        boom_silent_tp=boom_silent_tp,
        boom_translucent=boom_translucent,
        boom_control_lines=boom_control_lines,
        voodoo_trigger_lines=voodoo_trigger_lines,
        voodoo_doll_positions=voodoo_doll_positions,
        boom_conveyor_count=boom_conveyor_count,
        boom_deep_water_count=boom_deep_water_count,
        boom_voodoo_count=boom_voodoo_count,
    )
