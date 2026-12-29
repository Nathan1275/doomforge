"""Interactive Doom mechanics stampers: exits, traps, vaults, teleporters, bridges, lighting, Boom/UDMF."""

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
    ExitAlcoveInfo,
    RaisingBridgeInfo,
    RemoteSwitchInfo,
    SwitchBarInfo,
    TagAllocator,
    TeleporterPadInfo,
    TrapClosetInfo,
    _find_any_pad_patch,
    _find_exterior_wall_niche,
    _find_open_pad_patch,
    _new_sector,
    _niche_back_edges,
    _room_has_portal_near,
)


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


def _stamp_multi_switch_vault(
    target_r: RoomMeta,
    switch_rooms: list[RoomMeta],
    tags: TagAllocator,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    target_wall_tex: str,
) -> tuple[list[RemoteSwitchInfo], dict[str, Any]] | None:
    """Stamp a nested 2- or 3-shutter reward vault unlocked by separate S1 103 switches in different wings."""
    if len(switch_rooms) < 2:
        return None
    n_sw = min(3, len(switch_rooms))
    # Try depth for 3 shutters (8 cells), then 2 shutters (6 cells)
    niche = None
    if n_sw == 3:
        niche = _find_exterior_wall_niche(target_r, cells, portal_cells_by_room[target_r.room_id], width=3, depth=8)
        if niche is None:
            n_sw = 2
    if niche is None:
        niche = _find_exterior_wall_niche(target_r, cells, portal_cells_by_room[target_r.room_id], width=3, depth=6)
    if niche is None:
        return None

    t_side, all_cells, _t_ang = niche
    switch_rooms = switch_rooms[:n_sw]

    def _depth_slice(d: int) -> list[tuple[int, int]]:
        if t_side == "N":
            return sorted((c for c in all_cells if c[1] == target_r.gy1 + d), key=lambda c: c[0])
        if t_side == "S":
            return sorted((c for c in all_cells if c[1] == target_r.gy0 - 1 - d), key=lambda c: c[0])
        if t_side == "E":
            return sorted((c for c in all_cells if c[0] == target_r.gx1 + d), key=lambda c: c[1])
        return sorted((c for c in all_cells if c[0] == target_r.gx0 - 1 - d), key=lambda c: c[1])

    # Reserve target niche cells before hunting switch alcoves
    reserved: list[tuple[int, int]] = []
    for c in all_cells:
        if c not in cells:
            cells[c] = ("full", 0)
            reserved.append(c)

    sw_placements: list[tuple[RoomMeta, int, list[tuple[int, int]], tuple[int, int]]] = []
    sw_reserved: list[tuple[int, int]] = []
    sw_created_sids: list[int] = []
    for sw_r in switch_rooms:
        sw_portals = portal_cells_by_room[sw_r.room_id]
        sw_niche = _find_exterior_wall_niche(sw_r, cells, sw_portals, width=2, depth=1)
        if sw_niche is None:
            # Roll back reserved cells on failure
            for c in sw_reserved:
                cells.pop(c, None)
            for c in reserved:
                cells.pop(c, None)
            for _ in sw_created_sids:
                sid_p = len(sectors) - 1
                sectors.pop()
                cell_theme.pop(sid_p, None)
                sector_wall_tex.pop(sid_p, None)
            return None
        s_side, s_alc, _ang = sw_niche
        sw_theme = get_theme(sw_r.theme_name)
        sw_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=sw_r.floor_h,
            ceil_h=max(sw_r.floor_h + 112, min(sw_r.ceil_h, sw_r.floor_h + 128)),
            floor_tex=sw_theme.pedestal_floor,
            ceil_tex=sw_theme.light_flat,
            light=232,
            role="switch_alcove",
            room_id=sw_r.room_id,
            theme_name=sw_r.theme_name,
            wall_tex=sw_theme.support_tex,
        )
        sw_created_sids.append(sw_sid)
        for c in s_alc:
            cells[c] = ("full", sw_sid)
            sw_reserved.append(c)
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
        sw_placements.append((sw_r, sw_sid, back_edges, sw_pos))

    theme = get_theme(target_r.theme_name)
    target_r.ceil_h = max(target_r.ceil_h, target_r.floor_h + 128)
    door_sids: list[int] = []
    door_tags: list[int] = []
    for k in range(n_sw):
        d_tag = tags.next_tag()
        d_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=target_r.floor_h,
            ceil_h=target_r.floor_h,
            floor_tex=theme.corridor_floor[0],
            ceil_tex=theme.corridor_ceil[0],
            light=target_r.light,
            tag=d_tag,
            role="remote_door",
            room_id=target_r.room_id,
            theme_name=target_r.theme_name,
            wall_tex=target_wall_tex,
        )
        for c in _depth_slice(k * 2):
            cells[c] = ("full", d_sid)
        door_sids.append(d_sid)
        door_tags.append(d_tag)
        if k < n_sw - 1:
            vest_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=target_r.floor_h,
                ceil_h=max(target_r.floor_h + 104, target_r.ceil_h - 16),
                floor_tex=theme.floor_secondary[0],
                ceil_tex=theme.corridor_ceil[0],
                light=184,
                special=SECTOR_NORMAL,
                role="remote_vault",
                room_id=target_r.room_id,
                theme_name=target_r.theme_name,
                wall_tex=theme.support_tex,
            )
            for c in _depth_slice(k * 2 + 1):
                cells[c] = ("full", vest_sid)

    # Master vault interior starts after the final shutter
    vault_depth_start = n_sw * 2 - 1
    depth_total = 8 if n_sw == 3 else 6
    master_cells: list[tuple[int, int]] = []
    for d in range(vault_depth_start, depth_total):
        master_cells.extend(_depth_slice(d))
    master_sid = _new_sector(
        sectors, cell_theme, sector_wall_tex,
        floor_h=target_r.floor_h,
        ceil_h=max(target_r.floor_h + 112, target_r.ceil_h - 16),
        floor_tex=theme.pedestal_floor,
        ceil_tex=theme.corridor_ceil[0],
        light=228,
        special=SECTOR_NORMAL,
        role="remote_vault",
        room_id=target_r.room_id,
        theme_name=target_r.theme_name,
        wall_tex=theme.support_tex,
    )
    for c in master_cells:
        cells[c] = ("full", master_sid)
    vx = int(sum((c[0] + 0.5) * MICRO_CELL for c in master_cells) / max(1, len(master_cells)))
    vy = int(sum((c[1] + 0.5) * MICRO_CELL for c in master_cells) / max(1, len(master_cells)))

    infos: list[RemoteSwitchInfo] = []
    sw_entries: list[dict[str, Any]] = []
    for idx_s, (sw_r, sw_sid, back_edges, sw_pos) in enumerate(sw_placements):
        v_cells = master_cells if idx_s == n_sw - 1 else []
        infos.append(RemoteSwitchInfo(
            tag=door_tags[idx_s],
            door_sid=door_sids[idx_s],
            vault_sid=master_sid,
            vault_cells=v_cells,
            switch_room_id=sw_r.room_id,
            switch_sector_id=sw_sid,
            switch_back_edges=back_edges,
            switch_pos=sw_pos,
            vault_pos=(vx, vy),
            wall_tex=target_wall_tex,
        ))
        sw_entries.append({
            "step": idx_s + 1,
            "total": n_sw,
            "pos": sw_pos,
            "room_id": sw_r.room_id,
            "tag": door_tags[idx_s],
        })
    puzzle = {
        "vault_pos": (vx, vy),
        "target_room_id": target_r.room_id,
        "total": n_sw,
        "switches": sw_entries,
    }
    return infos, puzzle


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
    if getattr(config, "include_vignettes", False) and getattr(config, "include_dynamic_lights", False):
        flickered = 0
        for s in sectors:
            if flickered >= 2:
                break
            if s.special == SECTOR_NORMAL and s.role in ("corridor", "foyer") and s.light <= 176:
                s.special = SECTOR_LIGHT_BLINK_RAND if s.theme_name in ("techbase", "industrial") else SECTOR_LIGHT_FLICKER
                animated += 1
                flickered += 1
    return animated


def _stamp_monster_cages_and_details(
    plan: LayoutPlan,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    room_main_sector: dict[int, int],
    room_wall_tex: dict[int, str],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    config: MapConfig,
    rng: random.Random,
) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Stamp windowed MIDBARS3 monster cages, recessed wall consoles, and animated liquid cascades."""
    del config
    cands = [
        r for r in plan.rooms
        if r.room_id in room_main_sector
        and r.role not in ("start", "exit", "secret")
        and r.width_cells >= 12
        and r.height_cells >= 12
    ]
    rng.shuffle(cands)

    def _find_wall_pocket(
        r: RoomMeta,
        width: int,
        depth: int,
    ) -> tuple[list[tuple[int, int]], int, tuple[int, int]] | None:
        portals = portal_cells_by_room.get(r.room_id, set())
        main_sid = room_main_sector[r.room_id]
        sides = [("N", 0, 1), ("S", 0, -1), ("E", 1, 0), ("W", -1, 0)]
        rng.shuffle(sides)
        for side, dx, dy in sides:
            if side in ("N", "S"):
                span = r.gx1 - r.gx0 - width - 2
                if span < 0:
                    continue
                offsets = list(range(r.gx0 + 2, r.gx1 - width - 1))
                rng.shuffle(offsets)
                wy = r.gy1 if side == "N" else (r.gy0 - depth)
                in_y = r.gy1 - 1 if side == "N" else r.gy0
                for ox in offsets[:6]:
                    inner = [(ox + i, in_y) for i in range(width)]
                    if any(cells.get(c) != ("full", main_sid) for c in inner):
                        continue
                    if any(abs(ix - px) <= 1 and abs(iy - py) <= 1 for ix, iy in inner for px, py in portals):
                        continue
                    pocket = [(ox + i, wy + j) for i in range(width) for j in range(depth)]
                    halo = [
                        (ox + i, wy + j)
                        for i in range(-1, width + 1)
                        for j in range(-1, depth + 1)
                        if (ox + i, wy + j) not in pocket
                        and not (side == "N" and j == -1)
                        and not (side == "S" and j == depth)
                    ]
                    if any(c in cells for c in pocket) or any(c in cells for c in halo):
                        continue
                    ang = 270 if side == "N" else 90
                    return pocket, ang, (dx, dy)
            else:
                span = r.gy1 - r.gy0 - width - 2
                if span < 0:
                    continue
                offsets = list(range(r.gy0 + 2, r.gy1 - width - 1))
                rng.shuffle(offsets)
                wx = r.gx1 if side == "E" else (r.gx0 - depth)
                in_x = r.gx1 - 1 if side == "E" else r.gx0
                for oy in offsets[:6]:
                    inner = [(in_x, oy + i) for i in range(width)]
                    if any(cells.get(c) != ("full", main_sid) for c in inner):
                        continue
                    if any(abs(ix - px) <= 1 and abs(iy - py) <= 1 for ix, iy in inner for px, py in portals):
                        continue
                    pocket = [(wx + j, oy + i) for i in range(width) for j in range(depth)]
                    halo = [
                        (wx + j, oy + i)
                        for i in range(-1, width + 1)
                        for j in range(-1, depth + 1)
                        if (wx + j, oy + i) not in pocket
                        and not (side == "E" and j == -1)
                        and not (side == "W" and j == depth)
                    ]
                    if any(c in cells for c in pocket) or any(c in cells for c in halo):
                        continue
                    ang = 180 if side == "E" else 0
                    return pocket, ang, (dx, dy)
        return None

    cage_count = 0
    detail_count = 0
    cage_spawns: list[tuple[int, int, int, int]] = []

    # 1. Stamp 1-2 windowed monster cages (4x2 void pocket, floor +32u, MIDBARS3 front)
    for r in cands:
        if cage_count >= 2:
            break
        hit = _find_wall_pocket(r, width=4, depth=2)
        if hit is None:
            continue
        pocket, ang, _dir = hit
        theme = get_theme(r.theme_name)
        csid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h + 32,
            ceil_h=max(r.floor_h + 120, r.floor_h + 112),
            floor_tex=theme.floor_secondary[0],
            ceil_tex=theme.ceil_secondary[0],
            light=min(240, r.light + 24),
            role="monster_cage",
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=theme.support_tex,
        )
        for c in pocket:
            cells[c] = ("full", csid)
        xs = [c[0] for c in pocket]
        ys = [c[1] for c in pocket]
        if (max(xs) - min(xs)) >= (max(ys) - min(ys)):
            mid_y = int((min(ys) + max(ys) + 1) * 0.5 * MICRO_CELL)
            cage_spawns.append((int((min(xs) + 1.0) * MICRO_CELL), mid_y, ang, r.room_id))
            cage_spawns.append((int((max(xs) + 0.0) * MICRO_CELL), mid_y, ang, r.room_id))
        else:
            mid_x = int((min(xs) + max(xs) + 1) * 0.5 * MICRO_CELL)
            cage_spawns.append((mid_x, int((min(ys) + 1.0) * MICRO_CELL), ang, r.room_id))
            cage_spawns.append((mid_x, int((max(ys) + 0.0) * MICRO_CELL), ang, r.room_id))
        cage_count += 1

    # 2. Stamp 1-2 recessed wall consoles (2x1 void pocket)
    consoles = 0
    for r in cands:
        if consoles >= 2:
            break
        hit = _find_wall_pocket(r, width=2, depth=1)
        if hit is None:
            continue
        pocket, _ang, _dir = hit
        theme = get_theme(r.theme_name)
        con_tex = "COMPSTA2" if r.theme_name in ("techbase", "industrial") else "COMPUTE1"
        csid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h + 16,
            ceil_h=max(r.floor_h + 96, r.ceil_h - 32),
            floor_tex=theme.pedestal_floor,
            ceil_tex=theme.light_flat,
            light=min(240, r.light + 32),
            role="wall_console",
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=con_tex,
        )
        for c in pocket:
            cells[c] = ("full", csid)
        consoles += 1
        detail_count += 1

    # 3. Stamp 1-2 animated liquid cascades (2x1 void pocket)
    falls = 0
    for r in cands:
        if falls >= 2:
            break
        hit = _find_wall_pocket(r, width=2, depth=1)
        if hit is None:
            continue
        pocket, _ang, _dir = hit
        t_l = (r.theme_name or "").lower()
        if "hell" in t_l or "fortress" in t_l:
            f_flat, f_wall = "BLOOD1", "BFALL1"
        elif "industrial" in t_l or "slime" in t_l or "tech" in t_l:
            f_flat, f_wall = "NUKAGE1", "SFALL1"
        else:
            f_flat, f_wall = "FWATER1", "WFALL1"
        lsid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h - 8,
            ceil_h=r.ceil_h,
            floor_tex=f_flat,
            ceil_tex=get_theme(r.theme_name).ceil_primary[0],
            light=min(232, r.light + 20),
            role="liquid_fall",
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=f_wall,
        )
        for c in pocket:
            cells[c] = ("full", lsid)
        falls += 1
        detail_count += 1

    return cage_count, detail_count, cage_spawns


def _stamp_vanilla_teleport_waves(
    plan: LayoutPlan,
    tags: TagAllocator,
    cells: dict[tuple[int, int], CellEntry],
    sectors: list[Sector],
    cell_theme: dict[int, str],
    sector_wall_tex: dict[int, str],
    room_main_sector: dict[int, int],
    room_wall_tex: dict[int, str],
    pillar_cells: dict[int, set[tuple[int, int]]],
    portal_cells_by_room: dict[int, set[tuple[int, int]]],
    config: MapConfig,
    rng: random.Random,
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """Stamp 1-2 Vanilla-compatible sound-tunnel teleport ambush closets (W1 38 + WR 97)."""
    if config.monster_density == "none":
        return [], {}
    cands = [
        r for r in plan.rooms
        if r.room_id in room_main_sector
        and r.role not in ("start", "exit", "secret")
        and r.width_cells >= 12
        and r.height_cells >= 12
    ]
    # Prefer mid/late rooms for memorable reinforcement waves
    cands.sort(key=lambda r: (-r.progress, -r.width_cells * r.height_cells))
    target_waves = 2 if config.size in ("large", "huge") else 1
    waves: list[dict[str, Any]] = []
    tp_wave_line_tags: dict[int, int] = {}

    for r in cands:
        if len(waves) >= target_waves:
            break
        main_sid = room_main_sector[r.room_id]
        theme = get_theme(r.theme_name)
        portals = portal_cells_by_room.get(r.room_id, set())
        pset = pillar_cells.get(r.room_id, set())

        # Find a clear 2x2 interior landing pad
        dest_cells: list[tuple[int, int]] | None = None
        for ox in (r.gx0 + 3, r.gx1 - 5, (r.gx0 + r.gx1) // 2 - 1):
            for oy in (r.gy0 + 3, r.gy1 - 5, (r.gy0 + r.gy1) // 2 - 1):
                cand_d = [(ox + i, oy + j) for i in (0, 1) for j in (0, 1)]
                if all(cells.get(c) == ("full", main_sid) and c not in pset for c in cand_d) and not any(
                    abs(cx - px) <= 1 and abs(cy - py) <= 1 for cx, cy in cand_d for px, py in portals
                ):
                    dest_cells = cand_d
                    break
            if dest_cells is not None:
                break
        if dest_cells is None:
            continue

        # Find a clear 2x2 interior walkover trigger pad separated from dest_cells
        trig_cells: list[tuple[int, int]] | None = None
        for ox in ((r.gx0 + r.gx1) // 2 - 1, r.gx0 + 2, r.gx1 - 4):
            for oy in ((r.gy0 + r.gy1) // 2 - 1, r.gy0 + 2, r.gy1 - 4):
                cand_t = [(ox + i, oy + j) for i in (0, 1) for j in (0, 1)]
                if any(c in dest_cells for c in cand_t):
                    continue
                if all(cells.get(c) == ("full", main_sid) and c not in pset for c in cand_t) and not any(
                    abs(cx - px) <= 1 and abs(cy - py) <= 1 for cx, cy in cand_t for px, py in portals
                ):
                    trig_cells = cand_t
                    break
            if trig_cells is not None:
                break
        if trig_cells is None:
            continue

        # Find a clear 4x4 exterior void pocket perpendicular to a straight room wall
        placed_pocket = False
        sides = [("N", 0, 1), ("S", 0, -1), ("E", 1, 0), ("W", -1, 0)]
        rng.shuffle(sides)
        for side, _dx, _dy in sides:
            width, depth = 4, 4
            if side in ("N", "S"):
                if r.gx1 - r.gx0 < width + 4:
                    continue
                for ox in range(r.gx0 + 2, r.gx1 - width - 1):
                    in_y = r.gy1 - 1 if side == "N" else r.gy0
                    inner = [(ox + i, in_y) for i in range(width)]
                    if any(cells.get(c) != ("full", main_sid) for c in inner):
                        continue
                    if any(abs(ix - px) <= 1 and abs(iy - py) <= 1 for ix, iy in inner for px, py in portals):
                        continue
                    rows = [
                        [(ox + i, (r.gy1 + d) if side == "N" else (r.gy0 - 1 - d)) for i in range(width)]
                        for d in range(depth)
                    ]
                    all_p = [c for row in rows for c in row]
                    halo = [
                        (cx + hx, cy + hy)
                        for cx, cy in all_p
                        for hx in (-1, 0, 1)
                        for hy in (-1, 0, 1)
                        if (cx + hx, cy + hy) not in all_p and (cx + hx, cy + hy) not in inner
                    ]
                    if any(c in cells for c in all_p) or any(c in cells for c in halo):
                        continue
                    spawn_ang = 270 if side == "N" else 90
                    placed_pocket = True
                    break
            else:
                if r.gy1 - r.gy0 < width + 4:
                    continue
                for oy in range(r.gy0 + 2, r.gy1 - width - 1):
                    in_x = r.gx1 - 1 if side == "E" else r.gx0
                    inner = [(in_x, oy + i) for i in range(width)]
                    if any(cells.get(c) != ("full", main_sid) for c in inner):
                        continue
                    if any(abs(ix - px) <= 1 and abs(iy - py) <= 1 for ix, iy in inner for px, py in portals):
                        continue
                    rows = [
                        [((r.gx1 + d) if side == "E" else (r.gx0 - 1 - d), oy + i) for i in range(width)]
                        for d in range(depth)
                    ]
                    all_p = [c for row in rows for c in row]
                    halo = [
                        (cx + hx, cy + hy)
                        for cx, cy in all_p
                        for hx in (-1, 0, 1)
                        for hy in (-1, 0, 1)
                        if (cx + hx, cy + hy) not in all_p and (cx + hx, cy + hy) not in inner
                    ]
                    if any(c in cells for c in all_p) or any(c in cells for c in halo):
                        continue
                    spawn_ang = 180 if side == "E" else 0
                    placed_pocket = True
                    break
            if not placed_pocket:
                continue

            rel_tag = tags.next_tag()
            dest_tag = tags.next_tag()
            wtex = room_wall_tex[r.room_id]

            # Interior destination pad (Thing 14 lands here)
            d_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=r.floor_h, ceil_h=sectors[main_sid].ceil_h,
                floor_tex=theme.teleporter_flat, ceil_tex=sectors[main_sid].ceil_tex,
                light=min(240, r.light + 32), role="tp_wave_dest", room_id=r.room_id,
                theme_name=r.theme_name, wall_tex=wtex, tag=dest_tag,
            )
            for c in dest_cells:
                cells[c] = ("full", d_sid)

            # Walkover trigger pad (W1 38 lowers barrier flush to r.floor_h; keep sector tag=0 so validator targets only barrier!)
            t_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=r.floor_h, ceil_h=sectors[main_sid].ceil_h,
                floor_tex=theme.pedestal_floor, ceil_tex=sectors[main_sid].ceil_tex,
                light=min(232, r.light + 16), role="tp_wave_trigger", room_id=r.room_id,
                theme_name=r.theme_name, wall_tex=wtex, tag=0,
            )
            for c in trig_cells:
                cells[c] = ("full", t_sid)
            tp_wave_line_tags[t_sid] = rel_tag

            # Row 0: lowering barrier with 8u top sound slit for Vanilla gunfire wakeup
            bar_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=r.floor_h + 96, ceil_h=r.floor_h + 104,
                floor_tex=theme.floor_primary[0], ceil_tex=theme.ceil_primary[0],
                light=r.light, role="tp_wave_barrier", room_id=r.room_id,
                theme_name=r.theme_name, wall_tex=wtex, tag=rel_tag,
            )
            for c in rows[0]:
                cells[c] = ("full", bar_sid)

            # Row 1: teleport threshold sector (WR 97 line sits between Row 2 and Row 1)
            line_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=r.floor_h, ceil_h=r.floor_h + 104,
                floor_tex=theme.teleporter_flat, ceil_tex=theme.ceil_primary[0],
                light=min(224, r.light + 16), role="tp_wave_line", room_id=r.room_id,
                theme_name=r.theme_name, wall_tex=wtex,
            )
            for c in rows[1]:
                cells[c] = ("full", line_sid)
            tp_wave_line_tags[line_sid] = dest_tag

            # Rows 2-3: monster holding chamber
            closet_cells = rows[2] + rows[3]
            closet_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=r.floor_h, ceil_h=r.floor_h + 104,
                floor_tex=theme.floor_secondary[0], ceil_tex=theme.ceil_secondary[0],
                light=r.light, role="tp_wave_closet", room_id=r.room_id,
                theme_name=r.theme_name, wall_tex=wtex,
            )
            for c in closet_cells:
                cells[c] = ("full", closet_sid)

            dest_x = int(sum((c[0] + 0.5) * MICRO_CELL for c in dest_cells) / len(dest_cells))
            dest_y = int(sum((c[1] + 0.5) * MICRO_CELL for c in dest_cells) / len(dest_cells))
            trig_x = int(sum((c[0] + 0.5) * MICRO_CELL for c in trig_cells) / len(trig_cells))
            trig_y = int(sum((c[1] + 0.5) * MICRO_CELL for c in trig_cells) / len(trig_cells))
            closet_x = int(sum((c[0] + 0.5) * MICRO_CELL for c in closet_cells) / len(closet_cells))
            closet_y = int(sum((c[1] + 0.5) * MICRO_CELL for c in closet_cells) / len(closet_cells))

            # Center 2 well-spaced spawns inside rows[2]+rows[3] (>=32u wall clearance, >=64u apart)
            cxs = [c[0] for c in closet_cells]
            cys = [c[1] for c in closet_cells]
            if (max(cxs) - min(cxs)) >= (max(cys) - min(cys)):
                mid_y = int((min(cys) + max(cys) + 1) * 0.5 * MICRO_CELL)
                spawns = [
                    (int((min(cxs) + 1.0) * MICRO_CELL), mid_y, spawn_ang),
                    (int((max(cxs) + 0.0) * MICRO_CELL), mid_y, spawn_ang),
                ]
            else:
                mid_x = int((min(cxs) + max(cxs) + 1) * 0.5 * MICRO_CELL)
                spawns = [
                    (mid_x, int((min(cys) + 1.0) * MICRO_CELL), spawn_ang),
                    (mid_x, int((max(cys) + 0.0) * MICRO_CELL), spawn_ang),
                ]
            waves.append({
                "trigger_pos": (trig_x, trig_y),
                "closet_pos": (closet_x, closet_y),
                "dest_pos": (dest_x, dest_y),
                "dest_tag": dest_tag,
                "rel_tag": rel_tag,
                "room_id": r.room_id,
                "spawn_positions": spawns,
            })
            break

    return waves, tp_wave_line_tags

