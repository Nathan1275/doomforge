"""Room silhouette cutouts, monumental archetypes, prefabs, and wall articulation stampers."""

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
from .types import (
    CellEntry,
    _new_sector,
    _niche_back_edges,
    _room_has_portal_near,
)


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
    *,
    grid_cells: dict[str, str] | None = None,
    portal_cells: set[tuple[int, int]] | None = None,
) -> None:
    """Stamp custom interior prefab features strictly inside [gx0+3, gx1-3) x [gy0+3, gy1-3)."""
    if not features and not grid_cells:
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

    # Phase 27: Stamp custom 8x8 visual prefab grid cells safely centered inside interior
    if grid_cells:
        p_avoid = portal_cells or set()
        ox0 = (room.gx0 + room.gx1 - 8) // 2
        oy0 = (room.gy0 + room.gy1 - 8) // 2
        s_cache: dict[str, int] = {}
        for key, brush in grid_cells.items():
            if "," not in key:
                continue
            gx_s, gy_s = key.split(",", 1)
            try:
                lx, ly = int(gx_s), int(gy_s)
            except ValueError:
                continue
            wx = ox0 + lx
            wy = oy0 + (7 - ly)
            if not (room.gx0 + 2 <= wx < room.gx1 - 2 and room.gy0 + 2 <= wy < room.gy1 - 2):
                continue
            c = (wx, wy)
            if c in hset or any(abs(wx - px) <= 1 and abs(wy - py) <= 1 for px, py in p_avoid):
                continue
            ent = cells.get(c)
            if not ent or ent[0] != "full":
                continue
            if brush == "pillar":
                cells.pop(c, None)
                pset.add(c)
                continue
            if brush not in s_cache:
                if brush == "raised":
                    s_cache[brush] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=room.floor_h + 16, ceil_h=max(room.ceil_h, room.floor_h + 128),
                        floor_tex=theme.pedestal_floor, ceil_tex=ceil_t,
                        light=min(248, room.light + 12), role="pedestal",
                        room_id=room.room_id, theme_name=room.theme_name, wall_tex=theme.trim_lower,
                    )
                elif brush == "sunken":
                    s_cache[brush] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=room.floor_h - 16, ceil_h=room.ceil_h,
                        floor_tex=theme.hazard_flat, ceil_tex=ceil_t,
                        light=min(248, room.light + 8), special=theme.hazard_special, role="hazard",
                        room_id=room.room_id, theme_name=room.theme_name, wall_tex=theme.trim_lower,
                    )
                elif brush == "light":
                    s_cache[brush] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=room.floor_h, ceil_h=room.ceil_h + 16,
                        floor_tex=floor_t, ceil_tex=theme.light_flat,
                        light=min(248, room.light + 40), role="room",
                        room_id=room.room_id, theme_name=room.theme_name, wall_tex=wall_t,
                    )
                elif brush == "console":
                    s_cache[brush] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=room.floor_h + 36, ceil_h=room.ceil_h,
                        floor_tex=theme.pedestal_floor, ceil_tex=ceil_t,
                        light=min(248, room.light + 20), role="pedestal",
                        room_id=room.room_id, theme_name=room.theme_name, wall_tex=theme.console_tex,
                    )
            if brush in s_cache:
                cells[c] = ("full", s_cache[brush])
                if brush == "sunken":
                    hset.add(c)
                elif brush == "console":
                    pset.add(c)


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
