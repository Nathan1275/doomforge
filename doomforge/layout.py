"""Deterministic macro-layout generator: room placement, MST, progression zones, loops, and secrets."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .config import (
    EdgeOverride,
    MapConfig,
    PROTECTED_ROOM_ROLES,
    RoomOverride,
    SIZE_ROOM_COUNTS,
    canonical_edge_key,
    compatible_roles_for_room,
)
from .map_data import RoomMeta
from .prefabs import RoomPrefab, get_prefab
from .themes import resolve_room_theme

KEY_COLORS: tuple[str, ...] = ("blue", "yellow", "red")


@dataclass
class LayoutEdge:
    a: int
    b: int
    is_mst: bool = True
    is_secret: bool = False
    key_color: str | None = None
    is_loop: bool = False
    switch_bar_id: int | None = None
    bar_entry_room: int | None = None
    prefer_lift: bool = False
    is_teleport: bool = False
    prefer_diagonal: bool = False


@dataclass
class _MacroPlacement:
    rooms: list[RoomMeta]
    preferred_mst_edges: list[tuple[int, int, dict[str, bool]]] = field(default_factory=list)
    blueprint_loop_edges: list[tuple[int, int, dict[str, bool]]] = field(default_factory=list)
    preset_roles: dict[int, tuple[str, str]] = field(default_factory=dict)
    satellite_room_ids: set[int] = field(default_factory=set)
    anchor_room_ids: set[int] = field(default_factory=set)


@dataclass
class LayoutPlan:
    rooms: list[RoomMeta]
    edges: list[LayoutEdge]
    start_room_id: int
    exit_room_id: int
    keys_placed: dict[str, int] = field(default_factory=dict)  # color -> room_id
    max_zone: int = 0
    secret_room_ids: list[int] = field(default_factory=list)
    switch_bar_rooms: dict[int, int] = field(default_factory=dict)  # bar_id -> switch_room_id
    edge_warnings: dict[str, str] = field(default_factory=dict)
    satellite_room_ids: list[int] = field(default_factory=list)


def _rooms_overlap(
    ax0: int, ay0: int, ax1: int, ay1: int,
    bx0: int, by0: int, bx1: int, by1: int,
    margin: int,
) -> bool:
    return not (
        ax1 + margin <= bx0
        or bx1 + margin <= ax0
        or ay1 + margin <= by0
        or by1 + margin <= ay0
    )


def _shared_wall_metrics(a: RoomMeta, b: RoomMeta) -> tuple[int, int]:
    """Return (edge_gap_cells, perpendicular_overlap_cells) if rooms face cardinally, else (999, 0)."""
    x_ov = min(a.gx1, b.gx1) - max(a.gx0, b.gx0)
    y_ov = min(a.gy1, b.gy1) - max(a.gy0, b.gy0)
    if x_ov > 0:
        if b.gy0 >= a.gy1:
            return b.gy0 - a.gy1, x_ov
        if a.gy0 >= b.gy1:
            return a.gy0 - b.gy1, x_ov
    if y_ov > 0:
        if b.gx0 >= a.gx1:
            return b.gx0 - a.gx1, y_ov
        if a.gx0 >= b.gx1:
            return a.gx0 - b.gx1, y_ov
    return 999, 0


def _room_center_dist(a: RoomMeta, b: RoomMeta) -> float:
    acx = (a.gx0 + a.gx1) * 0.5
    acy = (a.gy0 + a.gy1) * 0.5
    bcx = (b.gx0 + b.gx1) * 0.5
    bcy = (b.gy0 + b.gy1) * 0.5
    dx = abs(acx - bcx)
    dy = abs(acy - bcy)
    gap, ov = _shared_wall_metrics(a, b)
    align_bonus = 0.0
    if ov >= 6:
        if gap == 1:
            align_bonus = -28.0
        elif gap in (2, 3):
            align_bonus = -20.0
        else:
            align_bonus = -5.0
    return dx + dy + align_bonus


def _choose_room_size(rng: random.Random, layout: str, is_first: bool = False) -> tuple[int, int]:
    """Return varied human-proportioned (width_cells, height_cells) as even integers in 32u micro-cells."""
    if layout == "arena_hub":
        if is_first:
            return rng.choice(((22, 20), (20, 22), (24, 20), (20, 24), (22, 22)))
        return rng.choice((
            (18, 12), (12, 18), (20, 14), (14, 20),
            (14, 14), (16, 12), (12, 16), (18, 16), (16, 18), (12, 12),
        ))
    if layout == "labyrinth":
        return rng.choice((
            (10, 10), (12, 10), (10, 12), (16, 10), (10, 16),
            (18, 12), (12, 18), (14, 12), (12, 14), (16, 14),
        ))
    if layout == "open_courtyard":
        if is_first:
            return rng.choice(((20, 16), (16, 20), (22, 18), (18, 22)))
        return rng.choice((
            (22, 16), (16, 22), (24, 18), (18, 24), (20, 18),
            (18, 20), (20, 14), (14, 20), (22, 20), (16, 16),
        ))
    if layout == "tech_complex":
        if is_first:
            return rng.choice(((16, 12), (14, 14), (18, 12), (12, 16)))
        return rng.choice((
            (18, 12), (12, 18), (20, 12), (12, 20), (22, 14), (14, 22),
            (16, 12), (12, 16), (18, 16), (16, 18), (14, 12), (12, 14),
            (10, 12), (12, 10), (20, 16), (16, 20),
        ))
    # dungeon
    if is_first:
        return rng.choice(((14, 12), (12, 14), (16, 12), (12, 12)))
    return rng.choice((
        (10, 10), (12, 10), (10, 12), (18, 12), (12, 18), (20, 14), (14, 20),
        (16, 14), (14, 16), (22, 14), (14, 22), (18, 16), (16, 18), (16, 12), (12, 16),
    ))


def _place_rooms(config: MapConfig, rng: random.Random) -> list[RoomMeta]:
    """Place interlocking architectural wing clusters: mostly direct shared-wall links plus intentional connectors."""
    target = SIZE_ROOM_COUNTS[config.size]
    wing_gap_base = 8 if config.corridor_width >= 192 else 7

    # Desired intentional inter-wing connector probability & guaranteed minimum count
    if config.layout == "labyrinth":
        wing_prob = 0.34
    elif config.layout in ("open_courtyard", "arena_hub"):
        wing_prob = 0.16
    else:
        wing_prob = 0.22
    min_wings = 1 if config.size == "tiny" else (2 if config.size == "small" else (3 if config.size == "medium" else 4))
    placed_wings = 0

    rooms: list[RoomMeta] = []

    def can_place(gx0: int, gy0: int, gx1: int, gy1: int, gap: int = 1, parent_id: int | None = None) -> bool:
        if gx0 < -280 or gy0 < -280 or gx1 > 280 or gy1 > 280:
            return False
        for r in rooms:
            req_gap = gap if (parent_id is None or r.room_id != parent_id) else 1
            if _rooms_overlap(gx0, gy0, gx1, gy1, r.gx0, r.gy0, r.gx1, r.gy1, req_gap):
                return False
        return True

    def close_neighbor_count(rm: RoomMeta) -> int:
        cnt = 0
        for other in rooms:
            if other.room_id == rm.room_id:
                continue
            g, ov = _shared_wall_metrics(rm, other)
            if g <= 3 and ov >= 4:
                cnt += 1
        return cnt

    # Place initial room centered at (0, 0)
    w0, h0 = _choose_room_size(rng, config.layout, is_first=True)
    gx0 = -(w0 // 2) & ~1
    gy0 = -(h0 // 2) & ~1
    rooms.append(
        RoomMeta(
            room_id=0,
            name="Hub" if config.layout == "arena_hub" else "Entry",
            role="hub" if config.layout == "arena_hub" else "start",
            zone=0,
            gx0=gx0,
            gy0=gy0,
            gx1=gx0 + w0,
            gy1=gy0 + h0,
        )
    )

    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    attempts = 0
    max_attempts = target * 220

    while len(rooms) < target and attempts < max_attempts:
        attempts += 1
        if config.layout == "arena_hub" and len(rooms) <= 4:
            parent = rooms[0]
        elif config.layout == "arena_hub":
            parent = rng.choice(rooms[: min(len(rooms), max(2, len(rooms) // 2 + 1))])
        elif config.layout == "labyrinth":
            parent = rooms[-1] if rng.random() < 0.62 else rng.choice(rooms)
        elif config.layout == "open_courtyard":
            parent = rng.choice(rooms)
        else:
            parent = rng.choice(rooms[max(0, len(rooms) - 4):]) if rng.random() < 0.68 else rng.choice(rooms)

        w, h = _choose_room_size(rng, config.layout)
        dx, dy = rng.choice(dirs)

        remaining_slots = target - len(rooms)
        need_wing = placed_wings < min_wings and remaining_slots <= (min_wings - placed_wings + 1)
        is_wing_jump = need_wing or (rng.random() < wing_prob and len(rooms) >= 2)

        if is_wing_jump:
            gap = rng.choice((wing_gap_base, wing_gap_base + 1))
            margin_other = 2
            stagger_choices = (-2, 0, 2)
        else:
            # Direct shared-wall (gap=1, ~72%) or broad stepped foyer/vestibule (gap=2..3, ~28%)
            if close_neighbor_count(parent) >= 3:
                continue
            gap = 1 if rng.random() < 0.72 else rng.choice((2, 3))
            margin_other = 1
            stagger_choices = (-4, -2, 0, 2, 4, 6, -6)

        stagger = rng.choice(stagger_choices) if config.layout != "arena_hub" else rng.choice((-2, 0, 0, 2))
        if dx != 0:
            nx0 = parent.gx1 + gap if dx > 0 else parent.gx0 - gap - w
            ny0 = ((parent.gy0 + parent.gy1 - h) // 2 + stagger) & ~1
            ov = min(ny0 + h, parent.gy1) - max(ny0, parent.gy0)
        else:
            ny0 = parent.gy1 + gap if dy > 0 else parent.gy0 - gap - h
            nx0 = ((parent.gx0 + parent.gx1 - w) // 2 + stagger) & ~1
            ov = min(nx0 + w, parent.gx1) - max(nx0, parent.gx0)

        if ov < 6:
            # Re-center cleanly if stagger exceeded wall overlap
            if dx != 0:
                ny0 = ((parent.gy0 + parent.gy1 - h) // 2) & ~1
                ov = min(ny0 + h, parent.gy1) - max(ny0, parent.gy0)
            else:
                nx0 = ((parent.gx0 + parent.gx1 - w) // 2) & ~1
                ov = min(nx0 + w, parent.gx1) - max(nx0, parent.gx0)
            if ov < 6:
                continue

        if can_place(nx0, ny0, nx0 + w, ny0 + h, gap=margin_other, parent_id=parent.room_id):
            rooms.append(
                RoomMeta(
                    room_id=len(rooms),
                    name=f"Room {len(rooms)}",
                    role="standard",
                    zone=0,
                    gx0=nx0,
                    gy0=ny0,
                    gx1=nx0 + w,
                    gy1=ny0 + h,
                )
            )
            if is_wing_jump:
                placed_wings += 1

    # Fallback ensuring minimum playable room count even in tight seeds
    while len(rooms) < min(target, 6):
        parent = rooms[-1]
        w, h = 14, 12
        placed_fb = False
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            for gap in (1, 2, wing_gap_base):
                nx0 = parent.gx1 + gap if dx > 0 else (parent.gx0 - gap - w if dx < 0 else parent.gx0)
                ny0 = parent.gy1 + gap if dy > 0 else (parent.gy0 - gap - h if dy < 0 else parent.gy0)
                if can_place(nx0, ny0, nx0 + w, ny0 + h, gap=1):
                    rooms.append(
                        RoomMeta(
                            room_id=len(rooms),
                            name=f"Room {len(rooms)}",
                            role="standard",
                            zone=0,
                            gx0=nx0,
                            gy0=ny0,
                            gx1=nx0 + w,
                            gy1=ny0 + h,
                        )
                    )
                    placed_fb = True
                    break
            if placed_fb:
                break
        if not placed_fb:
            break

    return rooms


def _make_room(
    rooms: list[RoomMeta],
    gx0: int,
    gy0: int,
    w: int,
    h: int,
    *,
    name: str | None = None,
    role: str = "standard",
) -> RoomMeta:
    rid = len(rooms)
    rm = RoomMeta(
        room_id=rid,
        name=name or f"Room {rid}",
        role=role,
        zone=0,
        gx0=gx0,
        gy0=gy0,
        gx1=gx0 + w,
        gy1=gy0 + h,
    )
    rooms.append(rm)
    return rm


def _can_place_in(
    rooms: list[RoomMeta],
    gx0: int,
    gy0: int,
    gx1: int,
    gy1: int,
    gap: int = 1,
    parent_id: int | None = None,
    exclude_ids: set[int] | None = None,
) -> bool:
    if gx0 < -280 or gy0 < -280 or gx1 > 280 or gy1 > 280:
        return False
    for r in rooms:
        if exclude_ids and r.room_id in exclude_ids:
            continue
        req_gap = gap if (parent_id is None or r.room_id != parent_id) else 1
        if _rooms_overlap(gx0, gy0, gx1, gy1, r.gx0, r.gy0, r.gx1, r.gy1, req_gap):
            return False
    return True


def _close_neighbor_count(rooms: list[RoomMeta], rm: RoomMeta) -> int:
    cnt = 0
    for other in rooms:
        if other.room_id == rm.room_id:
            continue
        g, ov = _shared_wall_metrics(rm, other)
        if g <= 3 and ov >= 4:
            cnt += 1
    return cnt


def _expand_organic_rooms(
    rooms: list[RoomMeta],
    target: int,
    config: MapConfig,
    rng: random.Random,
    mp: _MacroPlacement,
    *,
    allow_diag_jumps: bool = True,
) -> None:
    """Expand remaining room slots organically around non-satellite rooms."""
    wing_gap_base = 8 if config.corridor_width >= 192 else 7
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    diags = [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    attempts = 0
    max_attempts = max(200, (target - len(rooms)) * 260)

    while len(rooms) < target and attempts < max_attempts:
        attempts += 1
        eligible_parents = [r for r in rooms if r.room_id not in mp.satellite_room_ids]
        if not eligible_parents:
            break
        parent = rng.choice(eligible_parents[max(0, len(eligible_parents) - 5):]) if rng.random() < 0.65 else rng.choice(eligible_parents)
        w, h = _choose_room_size(rng, "tech_complex" if config.layout in ("dense_compound", "grand_courtyard") else "dungeon")

        # Occasional 45-degree diagonally offset wing chamber
        if allow_diag_jumps and len(rooms) >= 4 and rng.random() < 0.16:
            sdx, sdy = rng.choice(diags)
            off = rng.choice((5, 6, 7, 8))
            nx0 = (parent.gx1 + off) if sdx > 0 else (parent.gx0 - off - w)
            ny0 = (parent.gy1 + off) if sdy > 0 else (parent.gy0 - off - h)
            nx0 &= ~1
            ny0 &= ~1
            if _can_place_in(rooms, nx0, ny0, nx0 + w, ny0 + h, gap=2):
                _make_room(rooms, nx0, ny0, w, h)
                continue

        dx, dy = rng.choice(dirs)
        is_wing_jump = rng.random() < 0.20 and len(rooms) >= 3
        if is_wing_jump:
            gap = rng.choice((wing_gap_base, wing_gap_base + 1))
            margin_other = 2
            stagger = rng.choice((-4, -2, 0, 2, 4))
        else:
            if _close_neighbor_count(rooms, parent) >= 3 and parent.room_id not in mp.anchor_room_ids:
                continue
            gap = 1 if rng.random() < 0.72 else rng.choice((2, 3))
            margin_other = 1
            stagger = rng.choice((-4, -2, 0, 2, 4, 6, -6))

        if dx != 0:
            nx0 = parent.gx1 + gap if dx > 0 else parent.gx0 - gap - w
            ny0 = ((parent.gy0 + parent.gy1 - h) // 2 + stagger) & ~1
            ov = min(ny0 + h, parent.gy1) - max(ny0, parent.gy0)
        else:
            ny0 = parent.gy1 + gap if dy > 0 else parent.gy0 - gap - h
            nx0 = ((parent.gx0 + parent.gx1 - w) // 2 + stagger) & ~1
            ov = min(nx0 + w, parent.gx1) - max(nx0, parent.gx0)

        if ov < 6:
            if dx != 0:
                ny0 = ((parent.gy0 + parent.gy1 - h) // 2) & ~1
                ov = min(ny0 + h, parent.gy1) - max(ny0, parent.gy0)
            else:
                nx0 = ((parent.gx0 + parent.gx1 - w) // 2) & ~1
                ov = min(nx0 + w, parent.gx1) - max(nx0, parent.gx0)
            if ov < 6:
                continue

        if _can_place_in(rooms, nx0, ny0, nx0 + w, ny0 + h, gap=margin_other, parent_id=parent.room_id):
            _make_room(rooms, nx0, ny0, w, h)


def _attach_satellite_wing(
    rooms: list[RoomMeta],
    host_room: RoomMeta,
    config: MapConfig,
    rng: random.Random,
    mp: _MacroPlacement,
    count: int = 3,
) -> bool:
    """Attach a detached 2-3 room satellite wing linked via a bidirectional teleport edge."""
    if not config.include_teleporters or config.size in ("tiny", "small"):
        return False
    dirs = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    rng.shuffle(dirs)
    sat_sizes = [(12, 12), (12, 10), (14, 12), (10, 12)]
    max_x = max(r.gx1 for r in rooms)
    min_x = min(r.gx0 for r in rooms)
    max_y = max(r.gy1 for r in rooms)
    min_y = min(r.gy0 for r in rooms)
    for dx, dy in dirs:
        off = rng.choice((14, 16, 18))
        w0, h0 = rng.choice(sat_sizes)
        if dx > 0:
            gx0 = (max_x + off) & ~1
            gy0 = ((host_room.gy0 + host_room.gy1 - h0) // 2) & ~1
        elif dx < 0:
            gx0 = (min_x - off - w0) & ~1
            gy0 = ((host_room.gy0 + host_room.gy1 - h0) // 2) & ~1
        elif dy > 0:
            gx0 = ((host_room.gx0 + host_room.gx1 - w0) // 2) & ~1
            gy0 = (max_y + off) & ~1
        else:
            gx0 = ((host_room.gx0 + host_room.gx1 - w0) // 2) & ~1
            gy0 = (min_y - off - h0) & ~1

        if not _can_place_in(rooms, gx0, gy0, gx0 + w0, gy0 + h0, gap=10):
            continue

        s0 = _make_room(rooms, gx0, gy0, w0, h0, name="Satellite Entry")
        mp.satellite_room_ids.add(s0.room_id)
        mp.preferred_mst_edges.append((host_room.room_id, s0.room_id, {"is_teleport": True}))

        # Attach 1-2 tightly interlocking companion rooms (gap=1)
        prev = s0
        sat_dirs = [(dx, dy), (-dy, dx), (dy, -dx)]
        for k in range(1, count):
            placed = False
            wk, hk = rng.choice(((12, 10), (10, 12), (10, 10), (12, 12)))
            for sdx, sdy in sat_dirs:
                if sdx != 0:
                    nx0 = prev.gx1 + 1 if sdx > 0 else prev.gx0 - 1 - wk
                    ny0 = ((prev.gy0 + prev.gy1 - hk) // 2) & ~1
                else:
                    ny0 = prev.gy1 + 1 if sdy > 0 else prev.gy0 - 1 - hk
                    nx0 = ((prev.gx0 + prev.gx1 - wk) // 2) & ~1
                if _can_place_in(rooms, nx0, ny0, nx0 + wk, ny0 + hk, gap=1, parent_id=prev.room_id):
                    # Verify satellite wing stays well separated from main compound (>= 8 cells)
                    too_close = any(
                        r.room_id not in mp.satellite_room_ids
                        and _rooms_overlap(nx0, ny0, nx0 + wk, ny0 + hk, r.gx0, r.gy0, r.gx1, r.gy1, 8)
                        for r in rooms
                    )
                    if too_close:
                        continue
                    sk = _make_room(rooms, nx0, ny0, wk, hk, name=f"Satellite {k + 1}")
                    mp.satellite_room_ids.add(sk.room_id)
                    mp.preferred_mst_edges.append((prev.room_id, sk.room_id, {}))
                    prev = sk
                    placed = True
                    break
            if not placed:
                break
        return True
    return False


def _place_grand_courtyard(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    """Monumental Grand Plaza anchor with 3 parallel south rooms, 2x2 subdivided block, and feature wing."""
    target = SIZE_ROOM_COUNTS[config.size]
    rooms: list[RoomMeta] = []
    mp = _MacroPlacement(rooms=rooms)

    if config.size == "tiny":
        pw, ph = 24, 24
    elif config.size == "small":
        pw, ph = 28, 26
    else:
        pw, ph = 32, 28
    px0, py0 = -(pw // 2) & ~1, -(ph // 2) & ~1
    plaza = _make_room(rooms, px0, py0, pw, ph, name="Grand Plaza", role="grand_plaza")
    mp.preset_roles[plaza.room_id] = ("grand_plaza", "Grand Plaza")
    mp.anchor_room_ids.add(plaza.room_id)

    # Parallel southern facade rooms (3 on small+, 2 on tiny)
    n_par = 2 if config.size == "tiny" else 3
    sub_w = ((pw - (n_par - 1)) // n_par) & ~1
    sub_w = max(8, min(10, sub_w))
    total_w = n_par * sub_w + (n_par - 1)
    start_x = (px0 + (pw - total_w) // 2) & ~1
    sh = 10 if config.size == "tiny" else 12
    sy0 = py0 - 1 - sh
    par_ids: list[int] = []
    for i in range(n_par):
        rx0 = start_x + i * (sub_w + 1)
        if _can_place_in(rooms, rx0, sy0, rx0 + sub_w, sy0 + sh, gap=1):
            rm = _make_room(rooms, rx0, sy0, sub_w, sh, name=f"Court Entry {i + 1}")
            par_ids.append(rm.room_id)
            mp.preferred_mst_edges.append((plaza.room_id, rm.room_id, {}))
    for i in range(len(par_ids) - 1):
        mp.blueprint_loop_edges.append((par_ids[i], par_ids[i + 1], {}))

    # Compact 2x2 4-quadrant subdivided block on East or West flank
    if len(rooms) + 4 <= target and config.size != "tiny":
        east = rng.random() < 0.5
        bw = 10 if config.size in ("large", "huge") else 8
        bh = 10 if config.size in ("large", "huge") else 8
        bx_base = (plaza.gx1 + 1) if east else (plaza.gx0 - 1 - (2 * bw + 1))
        by_base = (plaza.gy0 + (ph - (2 * bh + 1)) // 2) & ~1
        q_ids: list[int] = []
        for qi in range(2):
            for qj in range(2):
                qx0 = bx_base + qi * (bw + 1)
                qy0 = by_base + qj * (bh + 1)
                if _can_place_in(rooms, qx0, qy0, qx0 + bw, qy0 + bh, gap=1):
                    rm = _make_room(rooms, qx0, qy0, bw, bh, name=f"Quad {qi * 2 + qj + 1}")
                    q_ids.append(rm.room_id)
        if len(q_ids) == 4:
            entry_q = q_ids[0] if east else q_ids[2]
            mp.preferred_mst_edges.append((plaza.room_id, entry_q, {}))
            mp.preferred_mst_edges.append((q_ids[0], q_ids[1], {}))
            mp.preferred_mst_edges.append((q_ids[0], q_ids[2], {}))
            mp.preferred_mst_edges.append((q_ids[2], q_ids[3], {}))
            mp.blueprint_loop_edges.append((q_ids[1], q_ids[3], {}))
            # Second doorway into plaza for the adjacent quadrant
            entry_q2 = q_ids[1] if east else q_ids[3]
            mp.blueprint_loop_edges.append((plaza.room_id, entry_q2, {}))

    # Symmetrical feature arena off North flank
    if len(rooms) < target and config.size != "tiny":
        feat_role = rng.choice(("watchtower_court", "flared_bastion"))
        fw, fh = (20, 20) if feat_role == "watchtower_court" else (18, 18)
        fx0 = (plaza.gx0 + (pw - fw) // 2) & ~1
        fy0 = plaza.gy1 + 2
        if _can_place_in(rooms, fx0, fy0, fx0 + fw, fy0 + fh, gap=1):
            feat = _make_room(
                rooms, fx0, fy0, fw, fh,
                name="Watchtower Court" if feat_role == "watchtower_court" else "Flared Bastion",
                role=feat_role,
            )
            mp.preset_roles[feat.room_id] = (feat_role, feat.name)
            mp.preferred_mst_edges.append((plaza.room_id, feat.room_id, {}))

    _expand_organic_rooms(rooms, target, config, rng, mp, allow_diag_jumps=True)
    return mp


def _place_concentric_citadel(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    """Monumental concentric octagonal ring arena with bilaterally symmetrical twin-loop shrine wing."""
    target = SIZE_ROOM_COUNTS[config.size]
    rooms: list[RoomMeta] = []
    mp = _MacroPlacement(rooms=rooms)

    if config.size == "tiny":
        cw = ch = 24
    elif config.size in ("small", "medium"):
        cw = ch = 28
    else:
        cw = ch = 30
    cx0, cy0 = -(cw // 2) & ~1, -(ch // 2) & ~1
    ring = _make_room(rooms, cx0, cy0, cw, ch, name="Concentric Citadel", role="concentric_ring")
    mp.preset_roles[ring.room_id] = ("concentric_ring", "Concentric Citadel")
    mp.anchor_room_ids.add(ring.room_id)

    # Bilaterally symmetrical twin-loop shrine wing along N or E axis (exact >=6-cell overlap with both galleries)
    axis = rng.choice(("N", "E"))
    if axis == "N":
        vs = 8 if config.size == "tiny" else 10
        vx0, vy0 = (ring.gx0 + (cw - vs) // 2) & ~1, ring.gy1 + 1
        vest = _make_room(rooms, vx0, vy0, vs, vs, name="Twin Vestibule")
        mp.preferred_mst_edges.append((ring.room_id, vest.room_id, {}))
        lw, lh = (8, 10) if config.size == "tiny" else (10, 12)
        left = _make_room(rooms, vest.gx0 - 1 - lw, vest.gy0, lw, lh, name="West Gallery")
        right = _make_room(rooms, vest.gx1 + 1, vest.gy0, lw, lh, name="East Gallery")
        mp.preferred_mst_edges.append((vest.room_id, left.room_id, {}))
        mp.preferred_mst_edges.append((vest.room_id, right.room_id, {}))
        sw, sh = (22, 14) if config.size == "tiny" else (24, 18)
        sx0 = vest.gx0 - 7
        sy0 = left.gy1 + 1
        if _can_place_in(rooms, sx0, sy0, sx0 + sw, sy0 + sh, gap=1):
            shrine_role = "flared_bastion" if (sw >= 18 and sh >= 18) else "octagon"
            shrine = _make_room(rooms, sx0, sy0, sw, sh, name="Climax Shrine", role=shrine_role)
            mp.preset_roles[shrine.room_id] = (shrine_role, "Climax Shrine")
            mp.preferred_mst_edges.append((left.room_id, shrine.room_id, {}))
            mp.blueprint_loop_edges.append((right.room_id, shrine.room_id, {}))
    else:
        vs = 8 if config.size == "tiny" else 10
        vx0, vy0 = ring.gx1 + 1, (ring.gy0 + (ch - vs) // 2) & ~1
        vest = _make_room(rooms, vx0, vy0, vs, vs, name="Twin Vestibule")
        mp.preferred_mst_edges.append((ring.room_id, vest.room_id, {}))
        lw, lh = (10, 8) if config.size == "tiny" else (12, 10)
        left = _make_room(rooms, vest.gx0, vest.gy1 + 1, lw, lh, name="North Gallery")
        right = _make_room(rooms, vest.gx0, vest.gy0 - 1 - lh, lw, lh, name="South Gallery")
        mp.preferred_mst_edges.append((vest.room_id, left.room_id, {}))
        mp.preferred_mst_edges.append((vest.room_id, right.room_id, {}))
        sw, sh = (14, 22) if config.size == "tiny" else (18, 24)
        sx0 = left.gx1 + 1
        sy0 = vest.gy0 - 7
        if _can_place_in(rooms, sx0, sy0, sx0 + sw, sy0 + sh, gap=1):
            shrine_role = "flared_bastion" if (sw >= 18 and sh >= 18) else "octagon"
            shrine = _make_room(rooms, sx0, sy0, sw, sh, name="Climax Shrine", role=shrine_role)
            mp.preset_roles[shrine.room_id] = (shrine_role, "Climax Shrine")
            mp.preferred_mst_edges.append((left.room_id, shrine.room_id, {}))
            mp.blueprint_loop_edges.append((right.room_id, shrine.room_id, {}))

    # Colonnaded causeway nave on the opposite cardinal face (medium+)
    if config.size in ("medium", "large", "huge") and len(rooms) < target:
        if axis == "N":
            nw, nh = 16, 18
            nx0 = (ring.gx0 + (cw - nw) // 2) & ~1
            ny0 = ring.gy0 - 2 - nh
        else:
            nw, nh = 18, 16
            nx0 = ring.gx0 - 2 - nw
            ny0 = (ring.gy0 + (ch - nh) // 2) & ~1
        if _can_place_in(rooms, nx0, ny0, nx0 + nw, ny0 + nh, gap=1):
            nave = _make_room(rooms, nx0, ny0, nw, nh, name="Causeway Nave", role="causeway_nave")
            mp.preset_roles[nave.room_id] = ("causeway_nave", "Causeway Nave")
            mp.preferred_mst_edges.append((ring.room_id, nave.room_id, {}))

    # Compact side chambers hugging remaining cardinal faces of central ring
    for side in (("E", "W") if axis == "N" else ("N", "S")):
        if len(rooms) >= target:
            break
        rw, rh = (12, 14) if side in ("E", "W") else (14, 12)
        if side == "E":
            rx0, ry0 = ring.gx1 + 1, (ring.gy0 + (ch - rh) // 2) & ~1
        elif side == "W":
            rx0, ry0 = ring.gx0 - 1 - rw, (ring.gy0 + (ch - rh) // 2) & ~1
        elif side == "N":
            rx0, ry0 = (ring.gx0 + (cw - rw) // 2) & ~1, ring.gy1 + 1
        else:
            rx0, ry0 = (ring.gx0 + (cw - rw) // 2) & ~1, ring.gy0 - 1 - rh
        if _can_place_in(rooms, rx0, ry0, rx0 + rw, ry0 + rh, gap=1):
            sr = _make_room(rooms, rx0, ry0, rw, rh)
            mp.preferred_mst_edges.append((ring.room_id, sr.room_id, {}))

    _expand_organic_rooms(rooms, target, config, rng, mp, allow_diag_jumps=True)
    return mp


def _place_cross_bridge_fortress(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    """Sunken cross-bridge hall with twin horseshoe basilica loop, watchtower court, diagonal flanks & optional satellite wing."""
    target = SIZE_ROOM_COUNTS[config.size]
    rooms: list[RoomMeta] = []
    mp = _MacroPlacement(rooms=rooms)

    if config.size == "tiny":
        bw, bh = 22, 22
    elif config.size == "small":
        bw, bh = 26, 24
    else:
        bw, bh = 28, 26
    bx0, by0 = -(bw // 2) & ~1, -(bh // 2) & ~1
    hall = _make_room(rooms, bx0, by0, bw, bh, name="Cross-Bridge Hall", role="cross_bridge_hall")
    mp.preset_roles[hall.room_id] = ("cross_bridge_hall", "Cross-Bridge Hall")
    mp.anchor_room_ids.add(hall.room_id)

    # Twin horseshoe loop on East flank -> Causeway Nave basilica (nh = bh - 4 ensures 8-cell overlap on both arms!)
    arm_h = 10
    arm_w = 10
    arm_n = _make_room(rooms, hall.gx1 + 1, hall.gy1 - arm_h, arm_w, arm_h, name="North Horseshoe")
    arm_s = _make_room(rooms, hall.gx1 + 1, hall.gy0, arm_w, arm_h, name="South Horseshoe")
    mp.preferred_mst_edges.append((hall.room_id, arm_n.room_id, {}))
    mp.blueprint_loop_edges.append((hall.room_id, arm_s.room_id, {}))

    nw = 16 if config.size == "tiny" else 18
    nh = bh - 4
    nx0 = arm_n.gx1 + 1
    ny0 = hall.gy0 + 2
    if _can_place_in(rooms, nx0, ny0, nx0 + nw, ny0 + nh, gap=1):
        n_role = "causeway_nave" if nw >= 18 and nh >= 16 else "pillar_hall"
        nave = _make_room(rooms, nx0, ny0, nw, nh, name="Basilica Nave" if n_role == "causeway_nave" else "Basilica Hall", role=n_role)
        if n_role == "causeway_nave":
            mp.preset_roles[nave.room_id] = (n_role, nave.name)
        mp.preferred_mst_edges.append((arm_n.room_id, nave.room_id, {}))
        mp.preferred_mst_edges.append((arm_s.room_id, nave.room_id, {}))

    # Opposite West flank: Watchtower Court or Flared Bastion
    if config.size != "tiny" and len(rooms) < target:
        w_role = "watchtower_court" if rng.random() < 0.6 else "flared_bastion"
        ww, wh = (20, 20) if w_role == "watchtower_court" else (18, 18)
        wx0 = hall.gx0 - 2 - ww
        wy0 = (hall.gy0 + (bh - wh) // 2) & ~1
        if _can_place_in(rooms, wx0, wy0, wx0 + ww, wy0 + wh, gap=1):
            wc = _make_room(
                rooms, wx0, wy0, ww, wh,
                name="Watchtower Court" if w_role == "watchtower_court" else "Flared Bastion",
                role=w_role,
            )
            mp.preset_roles[wc.room_id] = (w_role, wc.name)
            mp.preferred_mst_edges.append((hall.room_id, wc.room_id, {}))

    # Unobstructed symmetrical 45-degree Y-fork flank galleries off North face
    if config.size != "tiny":
        y_fork = (hall.gy1 + 8) & ~1
        diag_specs = [
            ((hall.gx0 - 10) & ~1, y_fork, 12, 12, "NW Flank Gallery"),
            ((hall.gx1 - 2) & ~1, y_fork, 12, 12, "NE Flank Gallery"),
        ]
        for dx0, dy0, dw, dh, dname in diag_specs:
            if len(rooms) >= target:
                break
            if _can_place_in(rooms, dx0, dy0, dx0 + dw, dy0 + dh, gap=2):
                dr = _make_room(rooms, dx0, dy0, dw, dh, name=dname)
                mp.preferred_mst_edges.append((hall.room_id, dr.room_id, {"prefer_diagonal": True}))

    # Optional detached teleport satellite wing on medium+
    sat_reserve = 3 if (config.include_teleporters and config.size in ("medium", "large", "huge")) else 0
    _expand_organic_rooms(rooms, max(len(rooms), target - sat_reserve), config, rng, mp, allow_diag_jumps=True)
    if sat_reserve > 0 and len(rooms) < target:
        _attach_satellite_wing(rooms, hall, config, rng, mp, count=min(3, target - len(rooms)))
    _expand_organic_rooms(rooms, target, config, rng, mp, allow_diag_jumps=True)
    return mp


def _place_dense_compound(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    """BSP-subdivided multi-room compound with 1-cell shared walls, diagonal bastion wing & optional teleport satellite."""
    target = SIZE_ROOM_COUNTS[config.size]
    rooms: list[RoomMeta] = []
    mp = _MacroPlacement(rooms=rooms)

    dims_map = {
        "tiny": (26, 22),
        "small": (34, 26),
        "medium": (42, 32),
        "large": (50, 38),
        "huge": (58, 44),
    }
    fw, fh = dims_map[config.size]
    sat_reserve = 3 if (config.include_teleporters and config.size in ("medium", "large", "huge")) else 0
    feat_reserve = 1 if config.size != "tiny" else 0
    bsp_target = max(4, target - sat_reserve - feat_reserve)

    # Start with single rectangle and BSP-split along longer axis with 1-cell solid partition wall
    rects: list[tuple[int, int, int, int]] = [(-(fw // 2) & ~1, -(fh // 2) & ~1, fw, fh)]
    keep_focal_idx = 0
    guard = 0
    while len(rects) < bsp_target and guard < 200:
        guard += 1
        # Split the largest rectangle first (skip keeping a focal hall only after we have >= 4 rooms)
        splittable = []
        for idx, (rx, ry, rw, rh) in enumerate(rects):
            if rw >= 18 or rh >= 18:
                splittable.append((rw * rh, idx))
        if not splittable:
            break
        splittable.sort(reverse=True)
        # Preserve one focal hall (>= 18x16) unsplit once we already have several partitioned blocks
        chosen_idx = splittable[0][1]
        if len(rects) >= 4 and len(splittable) >= 2:
            rx0, ry0, rw0, rh0 = rects[splittable[0][1]]
            if rw0 >= 18 and rh0 >= 16 and rw0 <= 24 and rh0 <= 22:
                chosen_idx = splittable[1][1]
        rx, ry, rw, rh = rects[chosen_idx]
        split_x = (rw > rh) if rw != rh else rng.random() < 0.5
        if split_x and rw < 18:
            split_x = False
        elif not split_x and rh < 18:
            split_x = True

        if split_x:
            if rw < 18:
                break
            valid_w1 = [w1 for w1 in range(8, rw - 8, 2) if (rw - 1 - w1) >= 8]
            if not valid_w1:
                break
            mid = rw // 2
            valid_w1.sort(key=lambda v: abs(v - mid))
            w1 = rng.choice(valid_w1[:3])
            w2 = rw - 1 - w1
            if w1 < 8 or w2 < 8:
                break
            rects.pop(chosen_idx)
            rects.append((rx, ry, w1, rh))
            rects.append((rx + w1 + 1, ry, w2, rh))
        else:
            if rh < 18:
                break
            valid_h1 = [h1 for h1 in range(8, rh - 8, 2) if (rh - 1 - h1) >= 8]
            if not valid_h1:
                break
            mid = rh // 2
            valid_h1.sort(key=lambda v: abs(v - mid))
            h1 = rng.choice(valid_h1[:3])
            h2 = rh - 1 - h1
            if h1 < 8 or h2 < 8:
                break
            rects.pop(chosen_idx)
            rects.append((rx, ry, rw, h1))
            rects.append((rx, ry + h1 + 1, rw, h2))

    for idx, (rx, ry, rw, rh) in enumerate(rects):
        rm = _make_room(rooms, rx, ry, rw, rh, name=f"Block {idx + 1}")
        if idx == keep_focal_idx:
            pass

    # Promote largest compound room to a focal courtyard/bastion/nave
    if rooms:
        largest = max(rooms, key=lambda r: (r.width_cells * r.height_cells))
        if largest.width_cells >= 18 and largest.height_cells >= 18:
            frole = rng.choice(("watchtower_court", "flared_bastion")) if (largest.width_cells >= 20 and largest.height_cells >= 20) else "flared_bastion"
            fname = "Watchtower Court" if frole == "watchtower_court" else "Flared Bastion"
            largest.role = frole
            largest.name = fname
            mp.preset_roles[largest.room_id] = (frole, fname)
            mp.anchor_room_ids.add(largest.room_id)
        elif (largest.width_cells >= 18 and largest.height_cells >= 16) or (largest.width_cells >= 16 and largest.height_cells >= 18):
            largest.role = "causeway_nave"
            largest.name = "Central Nave"
            mp.preset_roles[largest.room_id] = ("causeway_nave", "Central Nave")
            mp.anchor_room_ids.add(largest.room_id)

    # Seed dense shared-wall adjacency loops inside the compound
    for i in range(len(rooms)):
        for j in range(i + 1, len(rooms)):
            g, ov = _shared_wall_metrics(rooms[i], rooms[j])
            if g <= 2 and ov >= 6 and rng.random() < 0.65:
                mp.blueprint_loop_edges.append((i, j, {}))

    # Attach 1 exterior architectural bastion across a 45-degree diagonal connector
    if config.size != "tiny" and len(rooms) < target:
        c_max_x = max(r.gx1 for r in rooms)
        c_max_y = max(r.gy1 for r in rooms)
        c_min_x = min(r.gx0 for r in rooms)
        c_min_y = min(r.gy0 for r in rooms)
        bw, bh = 18, 18
        diag_cands = [
            (c_max_x + 6, c_max_y + 6, max(rooms, key=lambda r: r.gx1 + r.gy1)),
            (c_min_x - 6 - bw, c_max_y + 6, max(rooms, key=lambda r: -r.gx0 + r.gy1)),
            (c_max_x + 6, c_min_y - 6 - bh, max(rooms, key=lambda r: r.gx1 - r.gy0)),
            (c_min_x - 6 - bw, c_min_y - 6 - bh, max(rooms, key=lambda r: -r.gx0 - r.gy0)),
        ]
        rng.shuffle(diag_cands)
        for bx0, by0, corner_rm in diag_cands:
            bx0 &= ~1
            by0 &= ~1
            if _can_place_in(rooms, bx0, by0, bx0 + bw, by0 + bh, gap=2):
                bast = _make_room(rooms, bx0, by0, bw, bh, name="Outer Bastion", role="flared_bastion")
                mp.preset_roles[bast.room_id] = ("flared_bastion", "Outer Bastion")
                mp.preferred_mst_edges.append((corner_rm.room_id, bast.room_id, {"prefer_diagonal": True}))
                break

    # Optional detached teleport-linked satellite wing
    if sat_reserve > 0 and rooms and len(rooms) < target:
        host = max((r for r in rooms if r.room_id not in mp.satellite_room_ids), key=lambda r: r.width_cells * r.height_cells)
        _attach_satellite_wing(rooms, host, config, rng, mp, count=min(3, target - len(rooms)))

    _expand_organic_rooms(rooms, target, config, rng, mp, allow_diag_jumps=True)
    return mp


def _place_hub_quest_macro(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    """Monumental Central Hub radiating West/East key wings and a gated North Sanctum finale."""
    target = SIZE_ROOM_COUNTS[config.size]
    mp = _MacroPlacement(rooms=[])
    rooms = mp.rooms

    hub_sz = 22 if config.size in ("tiny", "small") else 24
    hx0, hy0 = -(hub_sz // 2), -(hub_sz // 2)
    hub = RoomMeta(
        room_id=0, name="Central Hub", role="concentric_ring", zone=0,
        gx0=hx0, gy0=hy0, gx1=hx0 + hub_sz, gy1=hy0 + hub_sz,
    )
    rooms.append(hub)
    hub_role = "concentric_ring" if config.size != "tiny" else "grand_plaza"
    mp.preset_roles[0] = (hub_role, "Central Hub")
    mp.anchor_room_ids.add(0)

    # Room 1: South Entry Porch directly attached at 1-cell shared wall
    sw, sh = (12, 10) if config.size in ("tiny", "small") else (14, 10)
    sx0 = -sw // 2
    sy0 = hy0 - sh - 1
    rooms.append(RoomMeta(room_id=1, name="Entry Gatehouse", role="start", zone=0, gx0=sx0, gy0=sy0, gx1=sx0 + sw, gy1=sy0 + sh))
    mp.preferred_mst_edges.append((1, 0, {"prefer_lift": False, "is_teleport": False, "prefer_diagonal": False}))

    # North Sanctum spine (3 rooms on medium+, 2 on tiny/small) leading to Exit Sanctum
    n_count = 3 if target >= 12 else 2
    n_prev = 0
    ny_cur = hy0 + hub_sz
    for ni in range(n_count):
        rid = len(rooms)
        nw, nh = (14, 12) if ni < n_count - 1 else (16, 12)
        if ni == 0:
            gap = 1
        else:
            gap = 1 if ni % 2 == 1 else 2
        nx0 = -nw // 2
        ny0 = ny_cur + gap
        rname = "Sanctum Exit" if ni == n_count - 1 else ("North Vestibule" if ni == 0 else "Inner Sanctum")
        rrole = "standard" if ni < n_count - 1 else "exit"
        rooms.append(RoomMeta(room_id=rid, name=rname, role=rrole, zone=0, gx0=nx0, gy0=ny0, gx1=nx0 + nw, gy1=ny0 + nh))
        mp.preferred_mst_edges.append((n_prev, rid, {"prefer_lift": False, "is_teleport": False, "prefer_diagonal": False}))
        if ni == n_count - 1:
            mp.anchor_room_ids.add(rid)
        n_prev = rid
        ny_cur = ny0 + nh

    # West & East radiating key wings (balanced symmetry around Hub)
    wing_len = 1 if target <= 7 else (2 if target <= 12 else (3 if target <= 18 else 4))
    for side_sign, side_name in ((-1, "West"), (1, "East")):
        prev_id = 0
        wx_edge = hx0 if side_sign < 0 else hx0 + hub_sz
        wy_mid = 0
        wing_ids: list[int] = []
        for wi in range(wing_len):
            if len(rooms) >= target:
                break
            rid = len(rooms)
            ww = rng.choice((12, 14)) if wi < wing_len - 1 else rng.choice((14, 16))
            wh = rng.choice((12, 14)) if wi < wing_len - 1 else 14
            gap = 1 if wi % 2 == 0 else 4
            if side_sign < 0:
                rx1 = wx_edge - gap
                rx0 = rx1 - ww
                wx_edge = rx0
            else:
                rx0 = wx_edge + gap
                rx1 = rx0 + ww
                wx_edge = rx1
            ry0 = wy_mid - wh // 2 + (0 if wi == 0 else rng.choice((-2, 0, 2)))
            ry1 = ry0 + wh
            if any(_rooms_overlap(rx0, ry0, rx1, ry1, o.gx0, o.gy0, o.gx1, o.gy1, 1) for o in rooms):
                break
            wname = f"{side_name} Vault" if wi == wing_len - 1 else f"{side_name} Wing {wi + 1}"
            wrole = "arena" if wi == wing_len - 1 else "standard"
            rooms.append(RoomMeta(room_id=rid, name=wname, role=wrole, zone=0, gx0=rx0, gy0=ry0, gx1=rx1, gy1=ry1))
            mp.preset_roles[rid] = (wrole, wname)
            mp.preferred_mst_edges.append((prev_id, rid, {"prefer_lift": False, "is_teleport": False, "prefer_diagonal": False}))
            wing_ids.append(rid)
            prev_id = rid
            wy_mid = (ry0 + ry1) // 2

        # Add a side loop-back gallery flanking Entry Gatehouse 1 at gap=3 so loop bridges route cleanly
        if len(wing_ids) >= 1 and len(rooms) < target:
            rid = len(rooms)
            lw, lh = 12, sh
            lx0 = (sx0 - 3 - lw) if side_sign < 0 else (sx0 + sw + 3)
            ly0 = sy0
            if not any(_rooms_overlap(lx0, ly0, lx0 + lw, ly0 + lh, o.gx0, o.gy0, o.gx1, o.gy1, 1) for o in rooms):
                rooms.append(RoomMeta(room_id=rid, name=f"{side_name} Return Gallery", role="standard", zone=0, gx0=lx0, gy0=ly0, gx1=lx0 + lw, gy1=ly0 + lh))
                mp.preferred_mst_edges.append((wing_ids[0], rid, {"prefer_lift": False, "is_teleport": False, "prefer_diagonal": False}))
                mp.blueprint_loop_edges.append((rid, 1, {"prefer_lift": False, "is_teleport": False, "prefer_diagonal": False}))

    _expand_organic_rooms(rooms, target, config, rng, mp, allow_diag_jumps=True)
    return mp


def _place_rooms_macro(config: MapConfig, rng: random.Random) -> _MacroPlacement:
    if config.layout == "grand_courtyard":
        return _place_grand_courtyard(config, rng)
    if config.layout == "concentric_citadel":
        return _place_concentric_citadel(config, rng)
    if config.layout == "cross_bridge_fortress":
        return _place_cross_bridge_fortress(config, rng)
    if config.layout == "dense_compound":
        return _place_dense_compound(config, rng)
    if config.layout == "hub_quest":
        return _place_hub_quest_macro(config, rng)
    return _MacroPlacement(rooms=_place_rooms(config, rng))


def _build_mst(
    rooms: list[RoomMeta],
    rng: random.Random,
    preferred_edges: list[tuple[int, int, dict[str, bool]]] | None = None,
    satellite_ids: set[int] | None = None,
    allow_teleport: bool = True,
    deleted_edges: set[str] | None = None,
    edge_warnings: dict[str, str] | None = None,
) -> list[LayoutEdge]:
    n = len(rooms)
    if n <= 1:
        return []
    sat = satellite_ids or set()
    del_set = deleted_edges or set()
    id_to_idx = {r.room_id: i for i, r in enumerate(rooms)}
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> bool:
        ra, rb = find(a), find(b)
        if ra == rb:
            return False
        parent[rb] = ra
        return True

    def _ek(rid_a: int, rid_b: int) -> str:
        return f"{rid_a}-{rid_b}" if rid_a <= rid_b else f"{rid_b}-{rid_a}"

    edges: list[LayoutEdge] = []
    if preferred_edges:
        for u_id, v_id, flags in preferred_edges:
            if u_id == v_id or u_id not in id_to_idx or v_id not in id_to_idx:
                continue
            if _ek(u_id, v_id) in del_set:
                continue
            u, v = id_to_idx[u_id], id_to_idx[v_id]
            is_tp = bool(flags.get("is_teleport", False)) and allow_teleport
            is_diag = bool(flags.get("prefer_diagonal", False))
            if is_diag and not is_tp:
                ru, rv = rooms[u], rooms[v]
                ux, uy = (ru.gx0 + ru.gx1) * 0.5, (ru.gy0 + ru.gy1) * 0.5
                vx, vy = (rv.gx0 + rv.gx1) * 0.5, (rv.gy0 + rv.gy1) * 0.5
                blocked_by_other = False
                for s_idx in range(1, 8):
                    t = s_idx / 8.0
                    sx = ux + (vx - ux) * t
                    sy = uy + (vy - uy) * t
                    for k, rk in enumerate(rooms):
                        if k == u or k == v:
                            continue
                        if rk.gx0 - 1 <= sx <= rk.gx1 + 1 and rk.gy0 - 1 <= sy <= rk.gy1 + 1:
                            blocked_by_other = True
                            break
                    if blocked_by_other:
                        break
                if blocked_by_other:
                    continue
            if union(u, v):
                edges.append(LayoutEdge(a=u_id, b=v_id, is_mst=True, is_teleport=is_tp, prefer_diagonal=is_diag))

    # Connect remaining components with minimum cost (avoid non-teleport bridges into satellites & deleted edges)
    while len({find(i) for i in range(n)}) > 1:
        best_pair: tuple[int, int, bool, bool] | None = None
        best_cost = float("inf")
        for u in range(n):
            fu = find(u)
            rid_u = rooms[u].room_id
            for v in range(u + 1, n):
                if fu == find(v):
                    continue
                rid_v = rooms[v].room_id
                is_del = _ek(rid_u, rid_v) in del_set
                cross_sat = (rid_u in sat) != (rid_v in sat)
                d = _room_center_dist(rooms[u], rooms[v]) + rng.uniform(0.0, 2.5)
                if cross_sat and sat:
                    d += 100_000.0
                if is_del:
                    d += 1_000_000.0
                if d < best_cost:
                    best_cost = d
                    best_pair = (u, v, cross_sat and allow_teleport, is_del)
        assert best_pair is not None
        u, v, is_tp, was_del = best_pair
        rid_u, rid_v = rooms[u].room_id, rooms[v].room_id
        union(u, v)
        if was_del and edge_warnings is not None:
            edge_warnings[_ek(rid_u, rid_v)] = "Kept passage to preserve connectivity"
        edges.append(LayoutEdge(a=rid_u, b=rid_v, is_mst=True, is_teleport=is_tp))
    return edges


def _tree_adj(rooms_or_n: Any, edges: list[LayoutEdge]) -> dict[int, list[int]]:
    if isinstance(rooms_or_n, int):
        adj: dict[int, list[int]] = {i: [] for i in range(rooms_or_n)}
    else:
        adj = {r.room_id: [] for r in rooms_or_n}
    for e in edges:
        if not e.is_secret:
            adj.setdefault(e.a, []).append(e.b)
            adj.setdefault(e.b, []).append(e.a)
    return adj


def _bfs_path(adj: list[list[int]], src: int, dst: int) -> list[int]:
    prev: dict[int, int | None] = {src: None}
    q = deque([src])
    while q:
        u = q.popleft()
        if u == dst:
            break
        for v in adj[u]:
            if v not in prev:
                prev[v] = u
                q.append(v)
    if dst not in prev:
        return [src]
    path = []
    cur: int | None = dst
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    return path


def _farthest_node(adj: list[list[int]], src: int) -> tuple[int, list[int]]:
    dist: dict[int, int] = {src: 0}
    q = deque([src])
    far = src
    while q:
        u = q.popleft()
        if dist[u] > dist[far]:
            far = u
        for v in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return far, _bfs_path(adj, src, far)


def _assign_start_exit_and_zones(
    rooms: list[RoomMeta],
    mst_edges: list[LayoutEdge],
    config: MapConfig,
    rng: random.Random,
    anchor_room_ids: set[int] | None = None,
    satellite_ids: set[int] | None = None,
) -> tuple[int, int, dict[str, int], int]:
    """Select start/exit rooms and partition MST into K+1 single-bridge progression zones."""
    n = len(rooms)
    adj = _tree_adj(rooms, mst_edges)
    anchors = anchor_room_ids or set()
    sat = satellite_ids or set()

    def _dist_map(src: int) -> dict[int, int]:
        dist: dict[int, int] = {src: 0}
        q = deque([src])
        while q:
            u = q.popleft()
            for v in adj.get(u, ()):
                if v not in dist:
                    dist[v] = dist[u] + 1
                    q.append(v)
        return dist

    rooms_by_id = {r.room_id: r for r in rooms}
    seed_id = 0 if 0 in rooms_by_id else rooms[0].room_id
    if config.layout in ("arena_hub", "grand_courtyard", "concentric_citadel", "cross_bridge_fortress") or anchors:
        d0 = _dist_map(seed_id)
        start_cands = [r.room_id for r in rooms if r.room_id not in sat and r.room_id not in anchors]
        if not start_cands:
            start_cands = [r.room_id for r in rooms if r.room_id not in anchors] or [seed_id]
        if config.game_mode == "coop":
            roomy = [rid for rid in start_cands if rooms_by_id[rid].width_cells >= 12 and rooms_by_id[rid].height_cells >= 12]
            if roomy:
                start_cands = roomy
        start_id = max(start_cands, key=lambda rid: d0.get(rid, 0))
        ds = _dist_map(start_id)
        exit_cands = [r.room_id for r in rooms if r.room_id != start_id and r.room_id not in sat and r.room_id not in anchors]
        if not exit_cands:
            exit_cands = [r.room_id for r in rooms if r.room_id != start_id and r.room_id not in anchors] or [r.room_id for r in rooms if r.room_id != start_id] or [start_id]
        exit_id = max(exit_cands, key=lambda rid: ds.get(rid, 0))
        spine = _bfs_path(adj, start_id, exit_id)
    else:
        non_sat = [r.room_id for r in rooms if r.room_id not in sat]
        if non_sat:
            d0 = _dist_map(non_sat[0])
            start_cands = list(non_sat)
            if config.game_mode == "coop":
                roomy = [rid for rid in start_cands if rooms_by_id[rid].width_cells >= 12 and rooms_by_id[rid].height_cells >= 12]
                if roomy:
                    start_cands = roomy
            start_id = max(start_cands, key=lambda rid: d0.get(rid, 0))
            ds = _dist_map(start_id)
            exit_cands = [rid for rid in non_sat if rid != start_id] or [r.room_id for r in rooms if r.room_id != start_id] or [start_id]
            exit_id = max(exit_cands, key=lambda rid: ds.get(rid, 0))
            spine = _bfs_path(adj, start_id, exit_id)
        else:
            # Diameter endpoints make great Start and Exit rooms
            end_a, _ = _farthest_node(adj, seed_id)
            exit_id, spine = _farthest_node(adj, end_a)
            start_id = end_a

    # Keep effective key count <= number of spine edges and room count - 2 (0 in Deathmatch)
    eff_keys = 0 if config.game_mode == "deathmatch" else min(config.key_count, max(0, len(spine) - 1), max(0, n - 2))
    if eff_keys == 0:
        for r in rooms:
            r.zone = 0
        return start_id, exit_id, {}, 0

    edge_lookup: dict[tuple[int, int], LayoutEdge] = {}
    for e in mst_edges:
        edge_lookup[(e.a, e.b)] = e
        edge_lookup[(e.b, e.a)] = e

    # Non-linear Hub Quest: place Blue & Yellow keys in separate open Zone-0 wings radiating from Hub 0
    if (
        config.layout == "hub_quest"
        and config.game_mode != "deathmatch"
        and 0 in rooms_by_id
        and 1 in rooms_by_id
        and eff_keys == 3
    ):
        hub_id = 0
        hub_r = rooms_by_id[hub_id]
        hub_half_w = max(128, (hub_r.x1 - hub_r.x0) // 2)
        n_roots = [
            nid for nid in adj.get(hub_id, ())
            if nid != 1 and nid not in sat
            and rooms_by_id[nid].gy0 >= hub_r.gy1 - 1
            and abs(rooms_by_id[nid].cx - hub_r.cx) <= hub_half_w
        ]
        north_cands: list[int] = []
        if n_roots:
            # BFS strictly inside the North subtree (do not cross back through hub_id)
            n_vis = {hub_id, n_roots[0]}
            nq = deque([n_roots[0]])
            north_cands.append(n_roots[0])
            while nq:
                u = nq.popleft()
                for v in adj.get(u, ()):
                    if v not in n_vis and v not in sat:
                        n_vis.add(v)
                        nq.append(v)
                        north_cands.append(v)
        ds_hq = _dist_map(hub_id)
        if north_cands:
            hq_exit = max(north_cands, key=lambda rid: (ds_hq.get(rid, 0), rooms_by_id[rid].gy1))
            hq_spine = _bfs_path(adj, hub_id, hq_exit)
            hq_edges = [
                idx for idx in range(len(hq_spine) - 1)
                if not edge_lookup[(hq_spine[idx], hq_spine[idx + 1])].is_teleport
            ]
            if len(hq_edges) >= 3:
                # Clear any prior key marks on edges
                for e in mst_edges:
                    e.key_color = None
                e_blue = edge_lookup[(hq_spine[hq_edges[0]], hq_spine[hq_edges[0] + 1])]
                e_yel = edge_lookup[(hq_spine[hq_edges[1]], hq_spine[hq_edges[1] + 1])]
                e_red = edge_lookup[(hq_spine[hq_edges[-1]], hq_spine[hq_edges[-1] + 1])]
                e_blue.key_color = "blue"
                e_yel.key_color = "yellow"
                e_red.key_color = "red"
                bp = {
                    frozenset((e_blue.a, e_blue.b)),
                    frozenset((e_yel.a, e_yel.b)),
                    frozenset((e_red.a, e_red.b)),
                }
                zmap_hq: dict[int, int] = {1: 0}
                q_hq = deque([1])
                while q_hq:
                    u = q_hq.popleft()
                    for v in adj[u]:
                        if v in zmap_hq:
                            continue
                        zmap_hq[v] = zmap_hq[u] + (1 if frozenset((u, v)) in bp else 0)
                        q_hq.append(v)
                z0_west = [r for r in rooms if zmap_hq.get(r.room_id, -1) == 0 and r.room_id not in (1, hub_id) and r.cx < rooms_by_id[hub_id].cx]
                z0_east = [r for r in rooms if zmap_hq.get(r.room_id, -1) == 0 and r.room_id not in (1, hub_id) and r.cx > rooms_by_id[hub_id].cx]
                z2_red = [r for r in rooms if zmap_hq.get(r.room_id, -1) == 2 and r.room_id != hq_exit]
                if z0_west and z0_east and z2_red:
                    for r in rooms:
                        r.zone = zmap_hq.get(r.room_id, 0)
                        r.key_color = None
                    w_pick = min(z0_west, key=lambda r: (r.cx, r.room_id))
                    e_pick = max(z0_east, key=lambda r: (r.cx, -r.room_id))
                    r_pick = z2_red[0]
                    w_pick.key_color = "blue"
                    e_pick.key_color = "yellow"
                    r_pick.key_color = "red"
                    return 1, hq_exit, {"blue": w_pick.room_id, "yellow": e_pick.room_id, "red": r_pick.room_id}, 3
                # Fallback cleanup
                for e in mst_edges:
                    e.key_color = None

    # Pick K evenly-spaced non-teleport bridge edges along the spine from start to exit
    spine_edge_count = len(spine) - 1
    eligible_spine = [
        idx for idx in range(spine_edge_count)
        if not edge_lookup[(spine[idx], spine[idx + 1])].is_teleport
    ]
    eff_keys = min(eff_keys, len(eligible_spine))
    if eff_keys == 0:
        for r in rooms:
            r.zone = 0
        return start_id, exit_id, {}, 0

    chosen_indices: list[int] = []
    for k in range(eff_keys):
        pos = int(round((k + 1) * len(eligible_spine) / (eff_keys + 1))) - 1
        pos = max(0, min(len(eligible_spine) - 1, pos))
        idx = eligible_spine[pos]
        if chosen_indices and idx <= chosen_indices[-1]:
            nxt = next((si for si in eligible_spine if si > chosen_indices[-1]), None)
            if nxt is None:
                break
            idx = nxt
        chosen_indices.append(idx)

    eff_keys = len(chosen_indices)
    bridge_pairs: set[frozenset[int]] = set()
    active_colors = KEY_COLORS[:eff_keys]
    for i, s_idx in enumerate(chosen_indices):
        u, v = spine[s_idx], spine[s_idx + 1]
        color = active_colors[i]
        e = edge_lookup[(u, v)]
        e.key_color = color
        bridge_pairs.add(frozenset((u, v)))

    # BFS from start_id; crossing a bridge edge increments zone by 1
    zone_map: dict[int, int] = {start_id: 0}
    q = deque([start_id])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v in zone_map:
                continue
            step = 1 if frozenset((u, v)) in bridge_pairs else 0
            zone_map[v] = zone_map[u] + step
            q.append(v)

    for r in rooms:
        r.zone = zone_map.get(r.room_id, 0)

    # Place key i inside zone i (so player acquires key before crossing bridge to zone i+1)
    # Prefer side/leaf rooms away from start, exit, and centerpiece anchors!
    spine_set = set(spine)
    keys_placed: dict[str, int] = {}
    for i, color in enumerate(active_colors):
        candidates = [
            r
            for r in rooms
            if r.zone == i and r.room_id not in (start_id, exit_id)
        ]
        if not candidates:
            candidates = [r for r in rooms if r.zone == i and r.room_id != exit_id]
        if not candidates:
            candidates = [r for r in rooms if r.zone == i]
        candidates.sort(
            key=lambda r: (
                1 if r.room_id in anchors else 0,
                0 if len(adj[r.room_id]) == 1 and r.room_id not in spine_set else
                1 if r.room_id not in spine_set else 2,
                -len(adj[r.room_id]),
                rng.random(),
            )
        )
        chosen = candidates[0]
        chosen.key_color = color
        keys_placed[color] = chosen.room_id

    return start_id, exit_id, keys_placed, eff_keys


def _compute_reachable(
    rooms: list[RoomMeta],
    edges: list[LayoutEdge],
    start_id: int,
    keys_placed: dict[str, int],
    switch_bar_rooms: dict[int, int],
    blocked_edge: LayoutEdge | None = None,
) -> set[int]:
    """BFS reachability simulating keys AND switch-bar unlocks."""
    adj: dict[int, list[tuple[int, str | None, int | None]]] = {r.room_id: [] for r in rooms}
    for e in edges:
        if e.is_secret or e is blocked_edge:
            continue
        adj[e.a].append((e.b, e.key_color, e.switch_bar_id))
        adj[e.b].append((e.a, e.key_color, e.switch_bar_id))

    room_key: dict[int, str] = {rid: color for color, rid in keys_placed.items()}
    room_switches: dict[int, list[int]] = {}
    for bid, srid in switch_bar_rooms.items():
        room_switches.setdefault(srid, []).append(bid)

    collected_keys: set[str] = set()
    opened_bars: set[int] = set()
    visited: set[int] = set()

    while True:
        q = deque([start_id])
        seen = {start_id}
        changed = False
        while q:
            u = q.popleft()
            if u in room_key and room_key[u] not in collected_keys:
                collected_keys.add(room_key[u])
                changed = True
            for bid in room_switches.get(u, ()):
                if bid not in opened_bars:
                    opened_bars.add(bid)
                    changed = True
            for v, lock, bar_id in adj[u]:
                if v in seen:
                    continue
                if lock is not None and lock not in collected_keys:
                    continue
                if bar_id is not None and bar_id not in opened_bars:
                    continue
                seen.add(v)
                q.append(v)
        visited = seen
        if not changed:
            break
    return visited


def _assign_switch_bars(
    rooms: list[RoomMeta],
    mst_edges: list[LayoutEdge],
    start_id: int,
    exit_id: int,
    keys_placed: dict[str, int],
    config: MapConfig,
    rng: random.Random,
) -> dict[int, int]:
    """Place 1 (or 2 on large/huge) switch-operated security bars on unlocked MST edges."""
    switch_bar_rooms: dict[int, int] = {}
    if not config.include_switch_bars or config.game_mode == "deathmatch" or len(rooms) < 6:
        return switch_bar_rooms

    target_bars = 2 if config.size in ("large", "huge") and len(rooms) >= 14 else 1
    rooms_by_id = {r.room_id: r for r in rooms}
    adj = _tree_adj(rooms, mst_edges)
    spine = set(_bfs_path(adj, start_id, exit_id))
    key_room_ids = set(keys_placed.values())

    candidates = [
        e for e in mst_edges
        if e.key_color is None and not e.is_secret and not e.is_teleport and e.switch_bar_id is None
        and not (config.layout == "hub_quest" and {e.a, e.b} == {0, 1})
    ]
    # Prefer unlocked spine edges or edges connected to key/exit rooms for dramatic bar gates
    candidates.sort(
        key=lambda e: (
            0 if (e.a in spine and e.b in spine) else 1,
            0 if (e.a in key_room_ids or e.b in key_room_ids or e.a == exit_id or e.b == exit_id) else 1,
            rng.random(),
        )
    )

    used_switch_rooms: set[int] = set()
    next_bar_id = 0
    for e in candidates:
        if len(switch_bar_rooms) >= target_bars:
            break
        # Find rooms reachable from start_id without crossing candidate edge `e`
        before = _compute_reachable(rooms, mst_edges, start_id, keys_placed, switch_bar_rooms, blocked_edge=e)
        if (e.a in before) == (e.b in before):
            continue
        entry_id = e.a if e.a in before else e.b
        entry_zone = rooms_by_id[entry_id].zone

        # Prefer a non-start, non-exit, same-zone reachable room (branch room if available!)
        sw_cands = [
            rooms_by_id[rid]
            for rid in before
            if rid != start_id
            and rid != exit_id
            and rid not in used_switch_rooms
            and rooms_by_id[rid].zone == entry_zone
        ]
        if not sw_cands:
            continue
        sw_cands.sort(
            key=lambda r: (
                0 if r.room_id != entry_id else 1,
                0 if r.room_id not in spine else 1,
                rng.random(),
            )
        )
        chosen_sw = sw_cands[0]

        # Test placing this bar and confirm full solvability
        e.switch_bar_id = next_bar_id
        e.bar_entry_room = entry_id
        switch_bar_rooms[next_bar_id] = chosen_sw.room_id
        after = _compute_reachable(rooms, mst_edges, start_id, keys_placed, switch_bar_rooms)
        ok = (exit_id in after) and all(kr in after for kr in key_room_ids)
        if ok:
            used_switch_rooms.add(chosen_sw.room_id)
            next_bar_id += 1
        else:
            e.switch_bar_id = None
            e.bar_entry_room = None
            switch_bar_rooms.pop(next_bar_id, None)

    return switch_bar_rooms


def _mark_lift_edges(
    rooms: list[RoomMeta],
    mst_edges: list[LayoutEdge],
    config: MapConfig,
    rng: random.Random,
) -> None:
    """Mark 1-3 unlocked/non-secret MST edges (strongly favoring >=6-cell wing connectors) for corridor lifts."""
    if not config.include_lifts or config.verticality == "flat":
        return
    rooms_by_id = {r.room_id: r for r in rooms}
    eligible = [e for e in mst_edges if not e.is_secret and not e.is_teleport and not e.prefer_diagonal]
    # Prefer long wing connectors so lifts land inside dedicated shafts instead of 1-cell archways
    def _lift_rank(e: LayoutEdge) -> tuple[int, int, float]:
        gap, ov = _shared_wall_metrics(rooms_by_id[e.a], rooms_by_id[e.b])
        long_enough = 0 if (gap >= 6 and ov >= 4) else (1 if gap >= 4 else 2)
        return (long_enough, -gap, rng.random())

    eligible.sort(key=_lift_rank)
    target = 1 if config.size in ("tiny", "small") else (2 if config.size == "medium" else 3)
    for e in eligible[:target]:
        e.prefer_lift = True


def _compute_subzones(rooms: list[RoomMeta], edges: list[LayoutEdge]) -> dict[int, int]:
    """Partition rooms into connected components with ALL key locks and switch bars removed."""
    adj: dict[int, list[int]] = {r.room_id: [] for r in rooms}
    for e in edges:
        if e.is_secret or e.key_color is not None or e.switch_bar_id is not None:
            continue
        adj[e.a].append(e.b)
        adj[e.b].append(e.a)
    comp: dict[int, int] = {}
    cid = 0
    for r in rooms:
        if r.room_id in comp:
            continue
        q = deque([r.room_id])
        comp[r.room_id] = cid
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in comp:
                    comp[v] = cid
                    q.append(v)
        cid += 1
    return comp


def _add_same_zone_loops(
    rooms: list[RoomMeta],
    edges: list[LayoutEdge],
    config: MapConfig,
    rng: random.Random,
    blueprint_loop_edges: list[tuple[int, int, dict[str, bool]]] | None = None,
    satellite_ids: set[int] | None = None,
    deleted_edges: set[str] | None = None,
) -> None:
    sub_zones = _compute_subzones(rooms, edges)
    existing = {frozenset((e.a, e.b)) for e in edges}
    sat = satellite_ids or set()
    del_set = deleted_edges or set()
    rooms_by_id = {r.room_id: r for r in rooms}
    n = len(rooms)

    def _ek(a: int, b: int) -> str:
        return f"{a}-{b}" if a <= b else f"{b}-{a}"

    # First honor authored symmetrical / subdivided blueprint loop edges within the same sub-zone
    if blueprint_loop_edges:
        for u_id, v_id, flags in blueprint_loop_edges:
            if u_id == v_id or u_id not in rooms_by_id or v_id not in rooms_by_id:
                continue
            if frozenset((u_id, v_id)) in existing or _ek(u_id, v_id) in del_set:
                continue
            if (u_id in sat) != (v_id in sat):
                continue
            if sub_zones[u_id] != sub_zones[v_id]:
                continue
            edges.append(
                LayoutEdge(
                    a=u_id, b=v_id, is_mst=False, is_loop=True,
                    prefer_diagonal=bool(flags.get("prefer_diagonal", False)),
                )
            )
            existing.add(frozenset((u_id, v_id)))

    eff_loop = max(config.loop_factor, 0.72) if config.game_mode == "deathmatch" else config.loop_factor
    if eff_loop <= 0.0:
        return
    candidates: list[tuple[int, float, int, int]] = []
    for i in range(n):
        rid_i = rooms[i].room_id
        for j in range(i + 1, n):
            rid_j = rooms[j].room_id
            if (rid_i in sat) != (rid_j in sat):
                continue  # NEVER bridge void gaps into detached teleport satellite wings!
            if sub_zones[rid_i] != sub_zones[rid_j]:
                continue  # NEVER bypass a key lock OR switch-bar gate!
            if frozenset((rid_i, rid_j)) in existing or _ek(rid_i, rid_j) in del_set:
                continue
            gap, ov = _shared_wall_metrics(rooms[i], rooms[j])
            d = _room_center_dist(rooms[i], rooms[j])
            if gap <= 3 and ov >= 6:
                candidates.append((0, float(gap), rid_i, rid_j))
            elif gap <= 10 and ov >= 4:
                candidates.append((1, d, rid_i, rid_j))
    candidates.sort()
    max_loops = max(0, int(round(len(candidates) * max(eff_loop, 0.25) * 0.75)))
    max_loops = min(max_loops, max(2, n // 2))
    added = 0
    for tier, _d, rid_i, rid_j in candidates:
        if added >= max_loops:
            break
        prob = max(0.65, eff_loop) if tier == 0 else max(0.25, eff_loop * 0.7)
        if rng.random() < prob:
            edges.append(LayoutEdge(a=rid_i, b=rid_j, is_mst=False, is_loop=True))
            existing.add(frozenset((rid_i, rid_j)))
            added += 1
    if getattr(config, "include_oneway_shortcuts", False) and candidates:
        def _is_direct_pair(rid_a: int, rid_b: int) -> bool:
            if rid_a not in rooms_by_id or rid_b not in rooms_by_id:
                return False
            ra, rb = rooms_by_id[rid_a], rooms_by_id[rid_b]
            if ra.role == "secret" or rb.role == "secret":
                return False
            g, ov_m = _shared_wall_metrics(ra, rb)
            return g <= 3 and ov_m >= 6

        has_direct_loop = any(e.is_loop and _is_direct_pair(e.a, e.b) for e in edges)
        if not has_direct_loop:
            tier0 = [c for c in candidates if c[0] == 0 and _is_direct_pair(c[2], c[3])]
            if tier0:
                _t, _d, rid_i, rid_j = tier0[0]
                edges.append(LayoutEdge(a=rid_i, b=rid_j, is_mst=False, is_loop=True))
                existing.add(frozenset((rid_i, rid_j)))


def _assign_room_roles(
    rooms: list[RoomMeta],
    start_id: int,
    exit_id: int,
    keys_placed: dict[str, int],
    max_zone: int,
    config: MapConfig,
    rng: random.Random,
    map_index: int = 0,
    preset_roles: dict[int, tuple[str, str]] | None = None,
) -> None:
    key_rooms = set(keys_placed.values())
    preset_map = preset_roles or {}
    setpiece_count = 0
    role_counts: dict[str, int] = {}
    used_names: set[str] = set()

    tech_names = [
        "Control Room", "Server Core", "Reactor Bay", "Cargo Hold",
        "Armory", "Barracks", "Turbine Hall", "Security Hub",
        "Docking Bay", "Relay Room", "Cooling Plant", "Comms Deck",
        "Storage Vault", "Assembly Floor", "Medbay", "Substation",
    ]
    hell_names = [
        "Reliquary", "Nave", "Cloister", "Guardhouse",
        "Blood Sanctum", "Crypt", "Oubliette", "Citadel Hall",
        "Ossuary", "Charnel Pit", "Iron Keep", "Nave Gallery",
        "Bell Tower", "Sacristy", "Catacomb", "Brazier Hall",
    ]

    def _pick_room_name(role: str, theme_name: str) -> str:
        if role == "computer_lab":
            pool = ["Control Room", "Server Core", "Comms Deck", "Security Hub"] if theme_name in ("techbase", "industrial") else (
                ["Reliquary", "Scriptorium", "Sacristy"] if theme_name == "fortress" else ["Blood Sanctum", "Ritual Altar", "Ossuary"]
            )
        elif role == "nukage_bridge":
            pool = ["Nukage Bridge", "Sludge Span", "Cooling Vat"] if theme_name == "techbase" else ["Hazard Bridge", "Lava Crossing", "Brimstone Span"]
        elif role == "overlook_hall":
            pool = ["Overlook Hall", "Gallery Deck", "Upper Promenade"]
        elif role == "boss_arena":
            return "Boss Arena"
        elif role == "grand_plaza":
            pool = ["Grand Plaza", "Great Courtyard", "Citadel Yard"]
        elif role == "concentric_ring":
            pool = ["Concentric Citadel", "Ring Arena", "Sanctum Ring"]
        elif role == "cross_bridge_hall":
            pool = ["Cross-Bridge Hall", "Canyon Span", "Causeway Crossing"]
        elif role == "watchtower_court":
            pool = ["Watchtower Court", "Bastion Yard", "Keep Courtyard"]
        elif role == "flared_bastion":
            pool = ["Flared Bastion", "Trapezoid Keep", "Iron Prow"]
        elif role == "causeway_nave":
            pool = ["Causeway Nave", "Pillared Basilica", "Procession Hall"]
        elif role == "cavern":
            pool = ["Stone Cavern", "Fissure Grotto", "Magma Hollow", "Rock Chasm"]
        elif role == "rotunda":
            pool = ["Grand Rotunda", "Dome Sanctum", "Oculus Hall", "Circular Vault"]
        elif role == "balcony_court":
            pool = ["Balcony Court", "Overlook Atrium", "Gallery Yard", "Sniper Terrace"]
        elif role == "courtyard":
            pool = ["Courtyard", "Sky Atrium", "Outer Yard", "Central Plaza"]
        elif role == "hazard_chamber":
            pool = ["Reactor Vat", "Waste Basin", "Cooling Pit"] if theme_name in ("techbase", "industrial") else ["Magma Basin", "Blood Pool", "Trial Pit"]
        elif role == "tiered_arena":
            pool = ["Tiered Arena", "Amphitheater", "Combat Pit"]
        elif role == "spiral_tower":
            pool = ["Spiral Tower", "Ascent Shaft", "Helix Keep"]
        else:
            pool = tech_names if theme_name in ("techbase", "industrial") else hell_names
        unused = [nm for nm in pool if nm not in used_names]
        choice = rng.choice(unused) if unused else f"{rng.choice(pool)} {len(used_names) + 1}"
        used_names.add(choice)
        return choice

    for r in rooms:
        r.theme_name = resolve_room_theme(config.theme, r.zone, max_zone)
        if r.room_id == start_id:
            r.role = "start"
            r.name = "Start"
        elif r.room_id == exit_id:
            r.role = "exit"
            r.name = "Exit"
        elif r.room_id in key_rooms:
            r.role = "key_shrine"
            color = (r.key_color or "key").title()
            r.name = f"{color} Shrine"
        elif config.layout == "arena_hub" and r.room_id == 0:
            r.role = "hub"
            r.name = "Central Hub"
        elif r.room_id in preset_map and preset_map[r.room_id][0] in compatible_roles_for_room(r.width_cells, r.height_cells):
            p_role, p_name = preset_map[r.room_id]
            r.role = p_role
            r.name = p_name
            used_names.add(p_name)
            role_counts[r.role] = role_counts.get(r.role, 0) + 1
            if r.role in (
                "tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab",
                "overlook_hall", "boss_arena",
                "grand_plaza", "concentric_ring", "cross_bridge_hall",
                "watchtower_court", "flared_bastion", "causeway_nave",
                "cavern", "rotunda", "balcony_court",
            ):
                setpiece_count += 1
        else:
            options: list[str] = ["standard", "standard", "standard"]
            setpiece_opts: list[str] = []
            if config.include_pillars and r.width_cells >= 12 and r.height_cells >= 12:
                options.append("pillar_hall")
            if config.include_octagons and r.width_cells >= 12 and r.height_cells >= 12:
                options.append("octagon")
            if config.include_hazards and r.width_cells >= 14 and r.height_cells >= 14:
                options.extend(["hazard_chamber", "hazard_chamber"])
            if config.include_outdoor and r.width_cells >= 14 and r.height_cells >= 14:
                options.extend(["courtyard", "courtyard"])
                if config.layout == "open_courtyard":
                    options.extend(["courtyard", "courtyard"])
            if r.width_cells >= 16 and r.height_cells >= 14:
                options.append("arena")
            if config.include_setpieces:
                if r.width_cells >= 16 and r.height_cells >= 16 and role_counts.get("tiered_arena", 0) < 2:
                    setpiece_opts.append("tiered_arena")
                if r.width_cells >= 14 and r.height_cells >= 14:
                    if role_counts.get("spiral_tower", 0) < 2:
                        setpiece_opts.append("spiral_tower")
                    if role_counts.get("overlook_hall", 0) < 2:
                        setpiece_opts.append("overlook_hall")
                    if config.include_caverns and role_counts.get("cavern", 0) < 2:
                        setpiece_opts.append("cavern")
                        if r.theme_name in ("hell", "fortress") or config.layout in ("dungeon", "labyrinth"):
                            setpiece_opts.append("cavern")
                if r.width_cells >= 16 and r.height_cells >= 16 and config.include_rotundas and role_counts.get("rotunda", 0) < 2:
                    setpiece_opts.append("rotunda")
                    if r.theme_name == "fortress" or config.layout in ("arena_hub", "concentric_citadel"):
                        setpiece_opts.append("rotunda")
                if r.width_cells >= 18 and r.height_cells >= 18 and config.include_balconies and role_counts.get("balcony_court", 0) < 1:
                    setpiece_opts.append("balcony_court")
                    if config.layout in ("open_courtyard", "grand_courtyard", "tech_complex"):
                        setpiece_opts.append("balcony_court")
                if ((r.width_cells >= 18 and r.height_cells >= 16) or (r.width_cells >= 16 and r.height_cells >= 18)) and role_counts.get("causeway_nave", 0) < 1:
                    setpiece_opts.append("causeway_nave")
                if r.width_cells >= 18 and r.height_cells >= 18 and role_counts.get("flared_bastion", 0) < 1:
                    setpiece_opts.append("flared_bastion")
                if config.include_outdoor and r.width_cells >= 20 and r.height_cells >= 20 and role_counts.get("watchtower_court", 0) < 1:
                    setpiece_opts.append("watchtower_court")
                if config.include_hazards and r.width_cells >= 14 and r.height_cells >= 14 and role_counts.get("nukage_bridge", 0) < 2:
                    setpiece_opts.append("nukage_bridge")
                if r.width_cells >= 12 and r.height_cells >= 12 and role_counts.get("computer_lab", 0) < 2:
                    setpiece_opts.append("computer_lab")
                if (
                    config.include_boss_arena
                    and r.zone == max_zone
                    and r.width_cells >= 16
                    and r.height_cells >= 16
                    and role_counts.get("boss_arena", 0) < 1
                ):
                    setpiece_opts.append("boss_arena")
                options.extend(setpiece_opts)
            if setpiece_opts and setpiece_count == 0 and config.size != "tiny":
                r.role = rng.choice(setpiece_opts)
            else:
                r.role = rng.choice(options)

            role_counts[r.role] = role_counts.get(r.role, 0) + 1
            r.name = _pick_room_name(r.role, r.theme_name)
            if r.role == "boss_arena":
                r.is_boss_arena = True

            if r.role in (
                "tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab",
                "overlook_hall", "boss_arena",
                "grand_plaza", "concentric_ring", "cross_bridge_hall",
                "watchtower_court", "flared_bastion", "causeway_nave",
                "cavern", "rotunda", "balcony_court",
            ):
                setpiece_count += 1

        # Apply feature flags
        if r.role == "courtyard":
            r.is_outdoor = True
            r.has_pillars = config.include_pillars and rng.random() < 0.45
        elif r.role == "grand_plaza":
            r.is_outdoor = True
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "watchtower_court":
            r.is_outdoor = True
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "concentric_ring":
            r.is_outdoor = config.include_outdoor and rng.random() < 0.35
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "cross_bridge_hall":
            r.is_outdoor = config.include_outdoor and rng.random() < 0.25
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "flared_bastion":
            r.is_outdoor = config.include_outdoor and rng.random() < 0.30
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "causeway_nave":
            r.is_outdoor = False
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "arena":
            r.is_outdoor = config.include_outdoor and rng.random() < 0.45
            r.is_octagon = config.include_octagons and r.width_cells >= 14 and r.height_cells >= 14 and rng.random() < 0.5
            r.has_pillars = config.include_pillars and r.width_cells >= 14 and r.height_cells >= 14
        elif r.role == "tiered_arena":
            r.is_outdoor = config.include_outdoor and rng.random() < 0.35
            r.is_octagon = config.include_octagons and r.width_cells >= 16 and r.height_cells >= 16 and rng.random() < 0.5
        elif r.role == "spiral_tower":
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "overlook_hall":
            r.is_octagon = False
            r.has_pillars = False
        elif r.role == "boss_arena":
            r.is_boss_arena = True
            r.is_octagon = False
            r.has_pillars = False
            r.is_outdoor = config.include_outdoor and rng.random() < 0.35
        elif r.role == "nukage_bridge":
            r.has_hazard = True
            r.is_octagon = False
        elif r.role == "computer_lab":
            r.is_octagon = False
        elif r.role == "octagon":
            r.is_octagon = True
            r.has_pillars = config.include_pillars and r.width_cells >= 16 and r.height_cells >= 16 and rng.random() < 0.5
        elif r.role == "pillar_hall":
            r.has_pillars = True
        elif r.role == "hazard_chamber":
            r.has_hazard = True
        elif r.role == "hub":
            r.has_pillars = config.include_pillars
            r.is_octagon = config.include_octagons and rng.random() < 0.65
            r.is_outdoor = config.include_outdoor and rng.random() < 0.35
        elif r.role == "key_shrine":
            r.is_octagon = config.include_octagons and r.width_cells >= 12 and r.height_cells >= 12
            r.has_pillars = config.include_pillars and r.width_cells >= 14 and r.height_cells >= 14 and rng.random() < 0.6
        elif r.role == "exit":
            r.is_octagon = config.include_octagons and r.width_cells >= 12 and r.height_cells >= 12 and rng.random() < 0.5
        elif r.role == "standard" and config.room_detail == "rich":
            if config.include_pillars and r.width_cells >= 14 and r.height_cells >= 14 and rng.random() < 0.35:
                r.has_pillars = True
            if config.include_octagons and r.width_cells >= 12 and r.height_cells >= 12 and rng.random() < 0.25:
                r.is_octagon = True

    # Guarantee a bridge-eligible hazard_chamber on medium+ maps when hazards & bridges are enabled
    if (
        config.include_hazards
        and config.include_bridges
        and config.size in ("medium", "large", "huge")
        and not any(r.has_hazard and r.role not in ("nukage_bridge", "start", "exit", "secret") for r in rooms)
    ):
        haz_cands = [
            r for r in rooms
            if r.role in ("standard", "pillar_hall", "octagon")
            and not r.is_outdoor
            and r.width_cells >= 14
            and r.height_cells >= 14
        ]
        if haz_cands:
            haz_cands.sort(key=lambda r: (abs(r.zone - max_zone * 0.5), -(r.width_cells * r.height_cells)))
            hr = haz_cands[0]
            hr.role = "hazard_chamber"
            hr.has_hazard = True
            hr.is_outdoor = False
            hr.is_octagon = False
            hr.has_pillars = False
            hr.name = _pick_room_name("hazard_chamber", hr.theme_name)

    # Finale / Boss-tier auto-upgrade to dedicated Boss Arena setpiece
    if config.include_boss_arena and config.include_setpieces and not any(rm.is_boss_arena for rm in rooms):
        is_finale = (
            (config.campaign.enabled and config.map_count > 1 and map_index == config.map_count - 1)
            or config.monster_tier == "boss"
            or config.allow_cyber_spider
        )
        if is_finale:
            exit_room = next((rm for rm in rooms if rm.room_id == exit_id), None)
            if exit_room is not None and exit_room.width_cells >= 16 and exit_room.height_cells >= 16:
                exit_room.is_boss_arena = True
                exit_room.is_octagon = False
                exit_room.has_pillars = False
                exit_room.name = "Boss Arena"
            else:
                cands = [
                    rm for rm in rooms
                    if rm.role not in PROTECTED_ROOM_ROLES
                    and rm.zone >= max(0, max_zone - 1)
                    and rm.width_cells >= 16
                    and rm.height_cells >= 16
                ]
                if cands:
                    cands.sort(key=lambda rm: (rm.zone, rm.area_units), reverse=True)
                    pick = cands[0]
                    pick.role = "boss_arena"
                    pick.is_boss_arena = True
                    pick.is_octagon = False
                    pick.has_pillars = False
                    pick.name = "Boss Arena"


def _attach_secret_rooms(
    rooms: list[RoomMeta],
    edges: list[LayoutEdge],
    config: MapConfig,
    rng: random.Random,
) -> list[int]:
    """Attach 0..secret_count secret rooms directly adjacent to reachable non-locked rooms (gap = 1 cell)."""
    if config.secret_count <= 0:
        return []
    secret_ids: list[int] = []
    eligible = [r for r in rooms if r.role not in ("start", "exit")]
    if not eligible:
        eligible = list(rooms)
    rng.shuffle(eligible)

    w, h = 8, 8  # 256x256 compact secret vault
    gap = 1  # exactly 1 micro-cell (32 units) = flush secret door sector!

    for parent in eligible:
        if len(secret_ids) >= config.secret_count:
            break
        sides = [("E", 1, 0), ("W", -1, 0), ("N", 0, 1), ("S", 0, -1)]
        rng.shuffle(sides)
        for _side, dx, dy in sides:
            if dx > 0:
                nx0 = parent.gx1 + gap
                ny0 = (parent.gy0 + parent.gy1 - h) // 2
            elif dx < 0:
                nx0 = parent.gx0 - gap - w
                ny0 = (parent.gy0 + parent.gy1 - h) // 2
            elif dy > 0:
                nx0 = (parent.gx0 + parent.gx1 - w) // 2
                ny0 = parent.gy1 + gap
            else:
                nx0 = (parent.gx0 + parent.gx1 - w) // 2
                ny0 = parent.gy0 - gap - h

            if nx0 < -300 or ny0 < -300 or nx0 + w > 300 or ny0 + h > 300:
                continue
            # Require at least 2-cell margin against all other rooms (parent excepted)
            blocked = False
            for other in rooms:
                if other.room_id == parent.room_id:
                    continue
                if _rooms_overlap(nx0, ny0, nx0 + w, ny0 + h, other.gx0, other.gy0, other.gx1, other.gy1, 2):
                    blocked = True
                    break
            if blocked:
                continue

            sid = len(rooms)
            secret = RoomMeta(
                room_id=sid,
                name=f"Secret {len(secret_ids) + 1}",
                role="secret",
                zone=parent.zone,
                gx0=nx0,
                gy0=ny0,
                gx1=nx0 + w,
                gy1=ny0 + h,
                theme_name=parent.theme_name,
                secret_parent=parent.room_id,
            )
            rooms.append(secret)
            edges.append(LayoutEdge(a=parent.room_id, b=sid, is_mst=False, is_secret=True))
            secret_ids.append(sid)
            break

    return secret_ids


def verify_solvability(plan: LayoutPlan) -> bool:
    """BFS solvability verification ensuring every key, switch, and Exit is reachable."""
    visited = _compute_reachable(
        plan.rooms, plan.edges, plan.start_room_id, plan.keys_placed, plan.switch_bar_rooms
    )
    if plan.exit_room_id not in visited:
        return False
    for _color, rid in plan.keys_placed.items():
        if rid not in visited:
            return False
    for _bid, srid in plan.switch_bar_rooms.items():
        if srid not in visited:
            return False
    return True


def _role_display_name(role: str, theme_name: str) -> str:
    if role == "computer_lab":
        if theme_name in ("techbase", "industrial"):
            return "Control Room"
        if theme_name == "fortress":
            return "Reliquary"
        return "Blood Sanctum"
    if role == "nukage_bridge":
        return "Nukage Bridge" if theme_name == "techbase" else "Hazard Bridge"
    return role.replace("_", " ").title()


def _apply_prefab_to_room(r: RoomMeta, pf: RoomPrefab) -> None:
    """Apply a RoomPrefab's role, theme, flags, and label onto a compatible RoomMeta."""
    if r.role not in PROTECTED_ROOM_ROLES and pf.role in compatible_roles_for_room(r.width_cells, r.height_cells):
        r.role = pf.role
        r.is_outdoor = False
        r.is_octagon = False
        r.has_pillars = False
        r.has_hazard = False
    if pf.theme_name is not None:
        r.theme_name = pf.theme_name
    if r.role not in ("secret", "spiral_tower"):
        r.is_outdoor = bool(pf.is_outdoor)
    if r.role not in ("secret", "spiral_tower", "nukage_bridge"):
        r.has_pillars = bool(pf.has_pillars)
    if r.role not in ("secret", "spiral_tower", "nukage_bridge", "computer_lab"):
        r.is_octagon = bool(pf.is_octagon)
    if r.role not in ("secret", "spiral_tower", "computer_lab"):
        if pf.has_hazard or r.role in ("hazard_chamber", "nukage_bridge"):
            r.has_hazard = True
    r.prefab_name = pf.name
    if r.role not in PROTECTED_ROOM_ROLES:
        r.name = pf.display_name or _role_display_name(r.role, r.theme_name)


def _apply_prefabs_to_rooms(
    rooms: list[RoomMeta],
    config: MapConfig,
    room_overrides: dict[int, RoomOverride],
    rng: random.Random,
) -> None:
    """Auto-stamp enabled prefabs into compatible, non-protected, non-overridden rooms."""
    if not config.enabled_prefabs:
        return
    used_rooms: set[int] = set()
    for pname in config.enabled_prefabs:
        pf = get_prefab(pname)
        if pf is None:
            continue
        cands = [
            r for r in rooms
            if r.room_id not in used_rooms
            and r.room_id not in room_overrides
            and r.role not in PROTECTED_ROOM_ROLES
            and r.width_cells >= pf.min_width_cells
            and r.height_cells >= pf.min_height_cells
        ]
        if not cands:
            continue
        # Prefer standard or non-setpiece rooms so built-in variety stays high
        cands.sort(
            key=lambda r: (
                0 if r.role in ("standard", "pillar_hall", "octagon") else 1,
                rng.random(),
            )
        )
        chosen = cands[0]
        _apply_prefab_to_room(chosen, pf)
        used_rooms.add(chosen.room_id)


def _apply_room_overrides(
    rooms: list[RoomMeta],
    room_overrides: dict[int, RoomOverride],
) -> None:
    """Apply per-room designer overrides, prefabs & pin flags while protecting progression roles."""
    if not room_overrides:
        return
    for r in rooms:
        ov = room_overrides.get(r.room_id)
        if ov is None:
            continue
        r.pinned = bool(ov.pinned)
        if ov.prefab_name:
            pf = get_prefab(ov.prefab_name)
            if pf is not None:
                _apply_prefab_to_room(r, pf)
        if ov.theme_name is not None:
            r.theme_name = ov.theme_name
        if (
            ov.role is not None
            and r.role not in PROTECTED_ROOM_ROLES
            and ov.role in compatible_roles_for_room(r.width_cells, r.height_cells)
        ):
            r.role = ov.role
            # Reset role-driven flags cleanly before applying explicit overrides
            r.is_outdoor = False
            r.is_octagon = False
            r.has_pillars = False
            r.has_hazard = False
            r.is_boss_arena = (r.role == "boss_arena")
            if r.role in ("courtyard", "grand_plaza", "watchtower_court"):
                r.is_outdoor = True
            elif r.role == "octagon":
                r.is_octagon = True
            elif r.role == "pillar_hall":
                r.has_pillars = True
            elif r.role == "hazard_chamber":
                r.has_hazard = True
            elif r.role == "nukage_bridge":
                r.has_hazard = True
            elif r.role == "arena":
                r.has_pillars = r.width_cells >= 14 and r.height_cells >= 14
            r.name = _role_display_name(r.role, r.theme_name)
        elif ov.theme_name is not None and r.role in ("computer_lab", "nukage_bridge"):
            r.name = _role_display_name(r.role, r.theme_name)

        _self_struct = (
            "secret", "spiral_tower", "nukage_bridge", "overlook_hall", "boss_arena",
            "grand_plaza", "concentric_ring", "cross_bridge_hall",
            "watchtower_court", "flared_bastion", "causeway_nave",
        )
        if ov.is_outdoor is not None and r.role not in ("secret", "spiral_tower", "causeway_nave"):
            r.is_outdoor = bool(ov.is_outdoor)
        if ov.has_pillars is not None and not r.is_boss_arena and r.role not in _self_struct:
            r.has_pillars = bool(ov.has_pillars)
        if ov.is_octagon is not None and not r.is_boss_arena and r.role not in (_self_struct + ("computer_lab",)):
            r.is_octagon = bool(ov.is_octagon)
        if ov.custom_name:
            r.name = ov.custom_name.strip()


def _apply_edge_overrides_layout(
    rooms: list[RoomMeta],
    target_edges: list[LayoutEdge],
    all_edges: list[LayoutEdge],
    start_id: int,
    exit_id: int,
    keys_placed: dict[str, int],
    switch_bar_rooms: dict[int, int],
    edge_overrides: dict[str, EdgeOverride],
    edge_warnings: dict[str, str],
) -> None:
    """Apply user corridor overrides (key locks, switch bars, lift mode) safely with BFS solvability."""
    if not edge_overrides:
        return
    rooms_by_id = {r.room_id: r for r in rooms}

    def _is_solvable() -> bool:
        vis = _compute_reachable(rooms, all_edges, start_id, keys_placed, switch_bar_rooms)
        if exit_id not in vis:
            return False
        if not all(kr in vis for kr in keys_placed.values()):
            return False
        if not all(sr in vis for sr in switch_bar_rooms.values()):
            return False
        return True

    for e in target_edges:
        if e.is_secret or e.is_teleport:
            continue
        ek = canonical_edge_key(e.a, e.b)
        ov = edge_overrides.get(ek)
        if ov is None:
            continue

        # 1. Lift / Stairs preference
        if ov.lift_mode == "force_lift":
            e.prefer_lift = True
        elif ov.lift_mode == "force_stairs":
            e.prefer_lift = False

        # 2. Key lock override (never soft-lock map!)
        if ov.key_lock == "none":
            e.key_color = None
        elif ov.key_lock in KEY_COLORS:
            color = ov.key_lock
            prev_color = e.key_color
            placed_new_key = False
            prev_key_room_id = keys_placed.get(color)
            if color not in keys_placed:
                before = _compute_reachable(rooms, all_edges, start_id, keys_placed, switch_bar_rooms, blocked_edge=e)
                existing_key_rooms = set(keys_placed.values())
                cands = [
                    rooms_by_id[rid]
                    for rid in before
                    if rid not in (start_id, exit_id) and rid not in existing_key_rooms
                ]
                if not cands:
                    edge_warnings[ek] = f"Cannot place {color} key before corridor {ek}; lock ignored."
                    continue
                chosen = cands[0]
                chosen.key_color = color
                keys_placed[color] = chosen.room_id
                placed_new_key = True

            e.key_color = color
            if not _is_solvable():
                e.key_color = prev_color
                if placed_new_key and prev_key_room_id is None:
                    rid = keys_placed.pop(color, None)
                    if rid is not None and rid in rooms_by_id:
                        rooms_by_id[rid].key_color = None
                edge_warnings[ek] = f"Locking corridor {ek} with {color} key would soft-lock the map; reverted."

        # 3. Switch-operated security bar override
        if ov.switch_bar == "no_bar":
            if e.switch_bar_id is not None:
                switch_bar_rooms.pop(e.switch_bar_id, None)
                e.switch_bar_id = None
                e.bar_entry_room = None
        elif ov.switch_bar == "force_bar" and e.switch_bar_id is None:
            before = _compute_reachable(rooms, all_edges, start_id, keys_placed, switch_bar_rooms, blocked_edge=e)
            used_sw = set(switch_bar_rooms.values())
            entry_id = e.a if e.a in before else (e.b if e.b in before else None)
            if entry_id is None:
                edge_warnings[ek] = f"Corridor {ek} has no reachable entry room for a security bar."
                continue
            entry_zone = rooms_by_id[entry_id].zone
            sw_cands = [
                rooms_by_id[rid]
                for rid in before
                if rid not in (start_id, exit_id)
                and rid not in used_sw
                and rooms_by_id[rid].zone == entry_zone
            ]
            if not sw_cands:
                sw_cands = [
                    rooms_by_id[rid]
                    for rid in before
                    if rid not in (start_id, exit_id) and rid not in used_sw
                ]
            if not sw_cands:
                edge_warnings[ek] = f"No eligible room available for switch to unlock corridor {ek}."
                continue
            sw_cands.sort(key=lambda r: (0 if r.room_id != entry_id else 1, r.room_id))
            chosen_sw = sw_cands[0]
            new_bid = (max(switch_bar_rooms.keys()) + 1) if switch_bar_rooms else 0
            e.switch_bar_id = new_bid
            e.bar_entry_room = entry_id
            switch_bar_rooms[new_bid] = chosen_sw.room_id
            if not _is_solvable():
                e.switch_bar_id = None
                e.bar_entry_room = None
                switch_bar_rooms.pop(new_bid, None)
                edge_warnings[ek] = f"Adding security bar on corridor {ek} would soft-lock the map; reverted."


def compute_progression_flow(plan: LayoutPlan) -> dict:
    """Compute ordered Start -> Switches/Keys -> Exit milestones and MST flow path segments."""
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    mst_adj: dict[int, list[int]] = {r.room_id: [] for r in plan.rooms}
    for e in plan.edges:
        if e.is_mst and not e.is_secret:
            mst_adj[e.a].append(e.b)
            mst_adj[e.b].append(e.a)

    # Fallback: include all non-secret edges if MST empty
    if not any(mst_adj.values()):
        for e in plan.edges:
            if not e.is_secret:
                mst_adj[e.a].append(e.b)
                mst_adj[e.b].append(e.a)

    adj_list = [mst_adj.get(i, []) for i in range(max((r.room_id for r in plan.rooms), default=0) + 1)]

    ordered_targets: list[tuple[int, str, str]] = [(plan.start_room_id, "START", "start")]
    seen_targets = {plan.start_room_id}

    for z in range(plan.max_zone + 1):
        # Switch bars located in zone z
        for bid, srid in sorted(plan.switch_bar_rooms.items()):
            sr = rooms_by_id.get(srid)
            if sr and sr.zone == z and srid not in seen_targets:
                ordered_targets.append((srid, f"SW{bid + 1}", "switch"))
                seen_targets.add(srid)
        # Keys located in zone z
        for color, krid in plan.keys_placed.items():
            kr = rooms_by_id.get(krid)
            if kr and kr.zone == z and krid not in seen_targets:
                ordered_targets.append((krid, f"{color.upper()} KEY", f"key_{color}"))
                seen_targets.add(krid)

    if plan.exit_room_id not in seen_targets:
        ordered_targets.append((plan.exit_room_id, "EXIT", "exit"))

    milestones: list[dict] = []
    for idx, (rid, label, kind) in enumerate(ordered_targets, start=1):
        rm = rooms_by_id[rid]
        milestones.append({
            "order": idx,
            "room_id": rid,
            "x": rm.cx,
            "y": rm.cy,
            "label": label,
            "kind": kind,
            "zone": rm.zone,
        })

    segments: list[dict] = []
    seg_idx = 0
    for i in range(len(ordered_targets) - 1):
        src = ordered_targets[i][0]
        dst = ordered_targets[i + 1][0]
        hop_path = _bfs_path(adj_list, src, dst)
        for h in range(len(hop_path) - 1):
            ru = rooms_by_id[hop_path[h]]
            rv = rooms_by_id[hop_path[h + 1]]
            segments.append({
                "from": (ru.cx, ru.cy),
                "to": (rv.cx, rv.cy),
                "zone": ru.zone,
                "order": seg_idx,
            })
            seg_idx += 1

    return {"milestones": milestones, "segments": segments}


def _assign_room_progress(plan: LayoutPlan) -> None:
    """Compute continuous monotonic progression depth [0.0..1.0] across zones and BFS hops from Start."""
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    adj: dict[int, list[int]] = {r.room_id: [] for r in plan.rooms}
    for e in plan.edges:
        if e.is_secret:
            continue
        adj[e.a].append(e.b)
        adj[e.b].append(e.a)

    dist: dict[int, int] = {plan.start_room_id: 0}
    q = deque([plan.start_room_id])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)

    non_secret = [r for r in plan.rooms if r.role != "secret"]
    max_z = max((r.zone for r in non_secret), default=0)
    span = 1.0 / float(max_z + 1)

    for z in range(max_z + 1):
        z_rooms = [r for r in non_secret if r.zone == z]
        if not z_rooms:
            continue
        d_vals = [dist.get(r.room_id, 0) for r in z_rooms]
        d_min, d_max = min(d_vals), max(d_vals)
        d_span = float(max(1, d_max - d_min))
        for r in z_rooms:
            local = (dist.get(r.room_id, d_min) - d_min) / d_span if d_max > d_min else 0.5
            r.progress = round(max(0.0, min(1.0, (z + local * 0.92) * span)), 3)

    if plan.start_room_id in rooms_by_id:
        rooms_by_id[plan.start_room_id].progress = 0.0
    if plan.exit_room_id in rooms_by_id:
        rooms_by_id[plan.exit_room_id].progress = 1.0
    for r in plan.rooms:
        if r.role == "secret" and r.secret_parent is not None and r.secret_parent in rooms_by_id:
            r.progress = rooms_by_id[r.secret_parent].progress


def _spiral_nudge_clear(
    gx0: int,
    gy0: int,
    w: int,
    h: int,
    others: list[RoomMeta],
    pad: int = 1,
    max_ring: int = 12,
) -> tuple[int, int] | None:
    def _clear(x: int, y: int) -> bool:
        for o in others:
            if not (x + w + pad <= o.gx0 or x >= o.gx1 + pad or y + h + pad <= o.gy0 or y >= o.gy1 + pad):
                return False
        return True

    if _clear(gx0, gy0):
        return gx0, gy0
    for ring in range(1, max_ring + 1):
        step = ring * 2
        for dx in range(-step, step + 1, 2):
            for dy in (-step, step):
                if _clear(gx0 + dx, gy0 + dy):
                    return gx0 + dx, gy0 + dy
        for dy in range(-step + 2, step, 2):
            for dx in (-step, step):
                if _clear(gx0 + dx, gy0 + dy):
                    return gx0 + dx, gy0 + dy
    return None


def generate_layout(
    config: MapConfig,
    rng: random.Random,
    detail_rng: random.Random | None = None,
    room_overrides: dict[int, RoomOverride] | None = None,
    edge_overrides: dict[str, EdgeOverride] | None = None,
    map_index: int = 0,
    blueprint_edits: dict[str, Any] | None = None,
) -> LayoutPlan:
    """Build complete room layout plan with guaranteed key-lock, switch-bar, and blueprint-edit solvability."""
    d_rng = detail_rng if detail_rng is not None else rng
    r_ov = room_overrides if room_overrides is not None else config.room_overrides
    e_ov = edge_overrides if edge_overrides is not None else config.edge_overrides
    bp = blueprint_edits if blueprint_edits is not None else config.get_blueprint_edits(map_index)
    edge_warnings: dict[str, str] = {}

    mp = _place_rooms_macro(config, rng)
    rooms = mp.rooms

    # 1. Apply blueprint room deletions (preserve minimum of 3 rooms)
    del_room_ids = {int(x) for x in (bp.get("deleted_room_ids") or [])}
    if del_room_ids:
        kept: list[RoomMeta] = []
        removed_ids: set[int] = set()
        for r in rooms:
            if r.room_id in del_room_ids and (len(rooms) - len(removed_ids) > 3):
                removed_ids.add(r.room_id)
            else:
                kept.append(r)
        if removed_ids:
            rooms = kept
            mp.anchor_room_ids -= removed_ids
            mp.satellite_room_ids -= removed_ids
            mp.preferred_mst_edges = [
                (u, v, fl) for (u, v, fl) in mp.preferred_mst_edges
                if u not in removed_ids and v not in removed_ids
            ]
            mp.blueprint_loop_edges = [
                (u, v, fl) for (u, v, fl) in mp.blueprint_loop_edges
                if u not in removed_ids and v not in removed_ids
            ]
            for rid in removed_ids:
                mp.preset_roles.pop(rid, None)

    # 2. Apply RoomOverride geometry moves / resizes with spiral-nudge
    if r_ov:
        for r in rooms:
            ov = r_ov.get(r.room_id)
            if ov is None:
                continue
            if ov.gx0 is None and ov.gy0 is None and ov.width_cells is None and ov.height_cells is None:
                continue
            new_w = ov.width_cells if ov.width_cells is not None else r.width_cells
            new_h = ov.height_cells if ov.height_cells is not None else r.height_cells
            new_x0 = ov.gx0 if ov.gx0 is not None else r.gx0
            new_y0 = ov.gy0 if ov.gy0 is not None else r.gy0
            others = [o for o in rooms if o.room_id != r.room_id]
            spot = _spiral_nudge_clear(new_x0, new_y0, new_w, new_h, others, pad=1)
            if spot is not None:
                r.gx0, r.gy0 = spot
                r.gx1, r.gy1 = spot[0] + new_w, spot[1] + new_h
            else:
                edge_warnings[f"room-{r.room_id}"] = f"Could not move {r.name} without overlap"

    # 3. Append user-added custom rooms with collision-free spiral nudge
    custom_room_defs = bp.get("custom_rooms") or []
    existing_ids = {r.room_id for r in rooms}
    for idx_cr, cr in enumerate(custom_room_defs):
        if not isinstance(cr, dict):
            continue
        req_id = int(cr.get("room_id", 101 + idx_cr))
        rid = req_id if req_id not in existing_ids else max(existing_ids, default=100) + 1
        existing_ids.add(rid)
        w = (max(8, min(30, int(cr.get("width_cells", 12)))) // 2) * 2
        h = (max(8, min(30, int(cr.get("height_cells", 12)))) // 2) * 2
        x0 = (int(cr.get("gx0", 0)) // 2) * 2
        y0 = (int(cr.get("gy0", 0)) // 2) * 2
        spot = _spiral_nudge_clear(x0, y0, w, h, rooms, pad=1)
        if spot is None:
            edge_warnings[f"room-{rid}"] = "Skipped custom room (no clear space)"
            continue
        cr_role = str(cr.get("role", "standard")).strip()
        if cr_role not in compatible_roles_for_room(w, h):
            cr_role = "standard"
        cr_name = str(cr.get("name") or f"Custom Room {idx_cr + 1}").strip()
        rm = RoomMeta(
            room_id=rid,
            name=cr_name,
            role=cr_role,
            zone=0,
            gx0=spot[0],
            gy0=spot[1],
            gx1=spot[0] + w,
            gy1=spot[1] + h,
        )
        rooms.append(rm)
        mp.preset_roles[rid] = (cr_role, cr_name)

    del_edge_set = {str(ek).strip() for ek in (bp.get("deleted_edges") or []) if "-" in str(ek)}
    mst_edges = _build_mst(
        rooms,
        rng,
        preferred_edges=mp.preferred_mst_edges,
        satellite_ids=mp.satellite_room_ids,
        allow_teleport=config.include_teleporters,
        deleted_edges=del_edge_set,
        edge_warnings=edge_warnings,
    )
    start_id, exit_id, keys_placed, max_zone = _assign_start_exit_and_zones(
        rooms,
        mst_edges,
        config,
        rng,
        anchor_room_ids=mp.anchor_room_ids,
        satellite_ids=mp.satellite_room_ids,
    )
    switch_bar_rooms = _assign_switch_bars(
        rooms, mst_edges, start_id, exit_id, keys_placed, config, rng
    )
    _mark_lift_edges(rooms, mst_edges, config, rng)
    if e_ov:
        _apply_edge_overrides_layout(
            rooms, mst_edges, mst_edges, start_id, exit_id, keys_placed, switch_bar_rooms, e_ov, edge_warnings
        )
    edges = list(mst_edges)
    _add_same_zone_loops(
        rooms,
        edges,
        config,
        rng,
        blueprint_loop_edges=mp.blueprint_loop_edges,
        satellite_ids=mp.satellite_room_ids,
        deleted_edges=del_edge_set,
    )

    # 4. Honor user-requested custom_edges (same sub-zone or zero-key / DM mode)
    custom_edges_list = bp.get("custom_edges") or []
    if custom_edges_list:
        sub_zones = _compute_subzones(rooms, edges)
        existing_pairs = {frozenset((e.a, e.b)) for e in edges}
        room_ids_set = {r.room_id for r in rooms}
        for ek in custom_edges_list:
            if "-" not in str(ek):
                continue
            pa, pb = str(ek).split("-", 1)
            try:
                ua, ub = int(pa), int(pb)
            except ValueError:
                continue
            if ua == ub or ua not in room_ids_set or ub not in room_ids_set:
                continue
            if frozenset((ua, ub)) in existing_pairs:
                continue
            canon = f"{ua}-{ub}" if ua <= ub else f"{ub}-{ua}"
            if (ua in mp.satellite_room_ids) != (ub in mp.satellite_room_ids):
                edge_warnings[canon] = "Skipped bridge into detached teleport satellite wing"
                continue
            same_sz = sub_zones.get(ua) == sub_zones.get(ub)
            zero_key_mode = (config.key_count == 0 or config.game_mode == "deathmatch") and not switch_bar_rooms
            if not same_sz and not zero_key_mode:
                edge_warnings[canon] = "Skipped cross-zone link to protect key progression"
                continue
            cand_edge = LayoutEdge(a=ua, b=ub, is_mst=False, is_loop=True)
            edges.append(cand_edge)
            tmp_plan = LayoutPlan(
                rooms=rooms,
                edges=edges,
                start_room_id=start_id,
                exit_room_id=exit_id,
                keys_placed=keys_placed,
                max_zone=max_zone,
                secret_room_ids=[],
                switch_bar_rooms=switch_bar_rooms,
            )
            if not verify_solvability(tmp_plan):
                edges.pop()
                edge_warnings[canon] = "Skipped link that broke solvability"
            else:
                existing_pairs.add(frozenset((ua, ub)))

    if e_ov:
        loop_edges = [e for e in edges if e.is_loop]
        if loop_edges:
            _apply_edge_overrides_layout(
                rooms, loop_edges, edges, start_id, exit_id, keys_placed, switch_bar_rooms, e_ov, edge_warnings
            )
    _assign_room_roles(
        rooms,
        start_id,
        exit_id,
        keys_placed,
        max_zone,
        config,
        d_rng,
        map_index=map_index,
        preset_roles=mp.preset_roles,
    )
    secret_ids = _attach_secret_rooms(rooms, edges, config, rng)
    if config.enabled_prefabs:
        _apply_prefabs_to_rooms(rooms, config, r_ov, d_rng)
    _apply_room_overrides(rooms, r_ov)

    plan = LayoutPlan(
        rooms=rooms,
        edges=edges,
        start_room_id=start_id,
        exit_room_id=exit_id,
        keys_placed=keys_placed,
        max_zone=max_zone,
        secret_room_ids=secret_ids,
        switch_bar_rooms=switch_bar_rooms,
        edge_warnings=edge_warnings,
        satellite_room_ids=sorted(mp.satellite_room_ids),
    )
    if not verify_solvability(plan):
        raise RuntimeError("Generated layout failed BFS solvability check.")
    _assign_room_progress(plan)
    return plan
