"""Core geometry dataclasses, tag allocator, and low-level cell/sector helpers."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from ..config import LIGHT_MOOD_OFFSETS, MapConfig
from ..corridors import CorridorStrip, WindowStrip
from ..layout import LayoutPlan, _compute_subzones
from ..map_data import (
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
from ..themes import SKY_FLAT, get_theme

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
    boom_voodoo_waves: int = 0
    udmf_3d_floors: list[dict[str, Any]] = field(default_factory=list)
    udmf_slope_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int]] = field(default_factory=dict)
    udmf_colored_count: int = 0
    udmf_overpass_count: int = 0
    udmf_water_pool_count: int = 0
    dropoff_markers: list[dict[str, Any]] = field(default_factory=list)
    multi_switch_puzzles: list[dict[str, Any]] = field(default_factory=list)
    key_door_frame_count: int = 0
    monster_cage_count: int = 0
    wall_detail_count: int = 0
    include_key_door_framing: bool = False
    cage_monster_positions: list[tuple[int, int, int, int]] = field(default_factory=list)
    teleport_wave_links: list[dict[str, Any]] = field(default_factory=list)
    key_door_beacons: list[tuple[int, int, str]] = field(default_factory=list)
    tp_wave_line_tags: dict[int, int] = field(default_factory=dict)  # tp_wave_line_sid -> dest_tag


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
