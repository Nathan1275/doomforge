"""Corridor routing, door insertion, staircases, elevation assignment, and lookout windows."""

from __future__ import annotations

import heapq
import random
from collections import deque
from dataclasses import dataclass, field

from .config import EdgeOverride, MapConfig, RoomOverride, VERTICALITY_STEPS, canonical_edge_key
from .layout import LayoutEdge, LayoutPlan
from .map_data import RoomMeta


@dataclass
class CorridorStrip:
    edge: LayoutEdge
    cells: list[tuple[int, int]]  # ordered centerline cells (from room_a outside wall to room_b outside wall)
    width_cells: int
    dir_start: tuple[int, int]  # unit direction entering corridor from room_a
    dir_end: tuple[int, int]    # unit direction entering corridor from room_b (pointing into corridor)
    footprints: list[list[tuple[int, int]]] = field(default_factory=list)  # per step slice: list of (gx, gy)
    door_indices: dict[int, str | None] = field(default_factory=dict)  # slice index -> key_color (or None for normal)
    bar_indices: dict[int, int] = field(default_factory=dict)          # slice index -> switch_bar_id
    lift_slices: list[int] = field(default_factory=list)               # 2 consecutive straight interior slice indices
    is_secret: bool = False
    room_a_id: int = 0
    room_b_id: int = 0
    step_heights: list[int] = field(default_factory=list)  # floor_h per slice
    slice_ceils: list[int] = field(default_factory=list)   # ceil_h per slice
    connection_type: str = "corridor"  # archway, threshold, foyer, corridor, diagonal
    is_diagonal: bool = False
    diag_triangles: list[tuple[tuple[int, int], str, int]] = field(default_factory=list)  # ((gx, gy), tri_kind, slice_idx)


@dataclass
class WindowStrip:
    room_a_id: int
    room_b_id: int
    cells: list[tuple[int, int]]
    floor_h: int
    ceil_h: int


def direct_shared_wall_gap(
    ra: RoomMeta,
    rb: RoomMeta,
    *,
    max_gap: int = 3,
    min_overlap: int = 6,
) -> tuple[str, str, int, int, int] | None:
    """If ra and rb face cardinally across 1..max_gap cells with >=min_overlap, return (side_a, side_b, gap, ov_lo, ov_hi)."""
    y_lo = max(ra.gy0, rb.gy0)
    y_hi = min(ra.gy1, rb.gy1)
    if y_hi - y_lo >= min_overlap:
        if 1 <= rb.gx0 - ra.gx1 <= max_gap:
            return ("E", "W", rb.gx0 - ra.gx1, y_lo, y_hi)
        if 1 <= ra.gx0 - rb.gx1 <= max_gap:
            return ("W", "E", ra.gx0 - rb.gx1, y_lo, y_hi)
    x_lo = max(ra.gx0, rb.gx0)
    x_hi = min(ra.gx1, rb.gx1)
    if x_hi - x_lo >= min_overlap:
        if 1 <= rb.gy0 - ra.gy1 <= max_gap:
            return ("N", "S", rb.gy0 - ra.gy1, x_lo, x_hi)
        if 1 <= ra.gy0 - rb.gy1 <= max_gap:
            return ("S", "N", ra.gy0 - rb.gy1, x_lo, x_hi)
    return None


def _room_side_portal(
    room: RoomMeta,
    side: str,
    width_cells: int,
    target_coord: int,
) -> tuple[tuple[int, int], tuple[int, int], list[tuple[int, int]]]:
    """Return (center_cell_outside, outward_dir, slice_cells) aligned to a room wall."""
    # Ensure width fits cleanly inside room minus 2 cells on each side (avoid corner chamfers)
    margin = 3 if room.is_octagon else 2
    if side in ("E", "W"):
        lo = room.gy0 + margin
        hi = room.gy1 - margin - width_cells
        if hi < lo:
            lo = room.gy0 + 1
            hi = max(lo, room.gy1 - 1 - width_cells)
        sy = max(lo, min(hi, target_coord - width_cells // 2))
        gx = room.gx1 if side == "E" else room.gx0 - 1
        dx = 1 if side == "E" else -1
        cells = [(gx, sy + i) for i in range(width_cells)]
        return (gx, sy + width_cells // 2), (dx, 0), cells
    else:
        lo = room.gx0 + margin
        hi = room.gx1 - margin - width_cells
        if hi < lo:
            lo = room.gx0 + 1
            hi = max(lo, room.gx1 - 1 - width_cells)
        sx = max(lo, min(hi, target_coord - width_cells // 2))
        gy = room.gy1 if side == "N" else room.gy0 - 1
        dy = 1 if side == "N" else -1
        cells = [(sx + i, gy) for i in range(width_cells)]
        return (sx + width_cells // 2, gy), (0, dy), cells


def _choose_facing_sides(a: RoomMeta, b: RoomMeta) -> tuple[str, str]:
    acx = (a.gx0 + a.gx1) * 0.5
    acy = (a.gy0 + a.gy1) * 0.5
    bcx = (b.gx0 + b.gx1) * 0.5
    bcy = (b.gy0 + b.gy1) * 0.5
    dx = bcx - acx
    dy = bcy - acy
    if abs(dx) >= abs(dy):
        return ("E", "W") if dx >= 0 else ("W", "E")
    return ("N", "S") if dy >= 0 else ("S", "N")


def assign_room_elevations(
    plan: LayoutPlan,
    config: MapConfig,
    rng: random.Random,
    room_overrides: dict[int, RoomOverride] | None = None,
    edge_overrides: dict[str, EdgeOverride] | None = None,
) -> None:
    """Assign floor & ceiling heights in multiples of 16 units with clean headroom."""
    r_ov_map = room_overrides if room_overrides is not None else config.room_overrides
    e_ov_map = edge_overrides if edge_overrides is not None else config.edge_overrides
    max_step = VERTICALITY_STEPS[config.verticality]
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    locked_floor_ids: set[int] = set()
    locked_ceil_ids: set[int] = set()

    for r in plan.rooms:
        ov = r_ov_map.get(r.room_id) if r_ov_map else None
        if r.role == "secret":
            continue
        if max_step == 0:
            r.floor_h = 0
        else:
            zone_bias = r.zone * min(16, max_step // 2)
            jitter = rng.choice((-max_step, -max_step // 2, 0, max_step // 2, max_step))
            r.floor_h = int(round((zone_bias + jitter) / 16.0)) * 16
            r.floor_h = max(-96, min(160, r.floor_h))

        if ov is not None and ov.floor_h is not None:
            r.floor_h = ov.floor_h
            locked_floor_ids.add(r.room_id)

        if ov is not None and ov.ceil_delta is not None:
            if r.role == "boss_arena" or r.is_boss_arena or r.role in ("grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court"):
                min_cd = 224
            elif r.role in ("spiral_tower", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
                min_cd = 192
            elif r.role == "cavern":
                min_cd = 144
            else:
                min_cd = 128
            r.ceil_h = r.floor_h + max(ov.ceil_delta, min_cd)
            locked_ceil_ids.add(r.room_id)
        elif r.is_outdoor or r.role in ("grand_plaza", "watchtower_court"):
            r.ceil_h = r.floor_h + 256
        elif r.role == "boss_arena" or r.is_boss_arena or r.role in ("concentric_ring", "cross_bridge_hall"):
            r.ceil_h = r.floor_h + 224
        elif r.role in ("arena", "hub", "tiered_arena", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
            r.ceil_h = r.floor_h + rng.choice((192, 224))
        elif r.role == "spiral_tower":
            r.ceil_h = r.floor_h + rng.choice((192, 224))
        elif r.role == "cavern":
            r.ceil_h = r.floor_h + rng.choice((144, 160, 192))
        elif r.role in ("pillar_hall", "key_shrine", "exit"):
            r.ceil_h = r.floor_h + rng.choice((160, 192))
        elif r.role == "octagon":
            r.ceil_h = r.floor_h + rng.choice((144, 160, 192))
        else:
            r.ceil_h = r.floor_h + rng.choice((128, 144, 160))

    forced_lift_keys: set[str] = set()
    forced_stairs_keys: set[str] = set()
    if e_ov_map:
        for ek, eov in e_ov_map.items():
            if eov.lift_mode == "force_lift":
                forced_lift_keys.add(ek)
            elif eov.lift_mode == "force_stairs":
                forced_stairs_keys.add(ek)

    # Direct shared-wall edges and diagonal edges should stay steppable rather than requesting lifts (unless forced)
    for e in plan.edges:
        if e.is_secret or e.is_teleport:
            continue
        ek = canonical_edge_key(e.a, e.b)
        if ek in forced_lift_keys:
            continue
        if e.prefer_diagonal:
            e.prefer_lift = False
            continue
        ra = rooms_by_id[e.a]
        rb = rooms_by_id[e.b]
        if direct_shared_wall_gap(ra, rb, max_gap=3, min_overlap=6) is not None:
            e.prefer_lift = False

    # Encourage dramatic height deltas on edges marked prefer_lift (or explicitly forced to lift)
    if (config.include_lifts and config.verticality != "flat") or forced_lift_keys:
        lift_target = 64 if config.verticality in ("flat", "low", "medium") else 96
        for e in plan.edges:
            if e.is_secret or e.is_teleport:
                continue
            ek = canonical_edge_key(e.a, e.b)
            is_forced = ek in forced_lift_keys
            if ek in forced_stairs_keys:
                e.prefer_lift = False
                continue
            if is_forced:
                e.prefer_lift = True
            elif not (config.include_lifts and config.verticality != "flat" and e.prefer_lift):
                continue
            ra = rooms_by_id[e.a]
            rb = rooms_by_id[e.b]
            if ra.room_id in locked_floor_ids and rb.room_id in locked_floor_ids:
                continue
            diff = rb.floor_h - ra.floor_h
            if abs(diff) < 48:
                if rb.room_id in locked_floor_ids:
                    ra, rb = rb, ra
                sign = 1 if (ra.zone <= rb.zone and (is_forced or rng.random() < 0.7)) else -1
                if ra.floor_h + sign * lift_target > 160 or ra.floor_h + sign * lift_target < -96:
                    sign = -sign
                desired = ra.floor_h + sign * lift_target
                shift = desired - rb.floor_h
                rb.floor_h += shift
                rb.ceil_h += shift

    # Promote high-delta edges involving custom-height rooms to lifts when possible
    for e in plan.edges:
        if e.is_secret or e.is_teleport:
            continue
        ek = canonical_edge_key(e.a, e.b)
        if ek in forced_stairs_keys:
            e.prefer_lift = False
            continue
        if e.a in locked_floor_ids or e.b in locked_floor_ids:
            ra = rooms_by_id[e.a]
            rb = rooms_by_id[e.b]
            if abs(rb.floor_h - ra.floor_h) > 64 and (config.include_lifts or ek in forced_lift_keys):
                e.prefer_lift = True

    def _edge_max_delta(e: LayoutEdge, ra: RoomMeta, rb: RoomMeta) -> int:
        ek = canonical_edge_key(e.a, e.b)
        is_forced_lift = ek in forced_lift_keys
        is_forced_stairs = ek in forced_stairs_keys
        involves_locked = (ra.room_id in locked_floor_ids or rb.room_id in locked_floor_ids)
        direct_info = direct_shared_wall_gap(ra, rb, max_gap=3, min_overlap=6)
        if direct_info is not None:
            d_gap = direct_info[2]
            has_portal_mech = (e.key_color is not None or e.switch_bar_id is not None)
            if d_gap == 1:
                return 0 if has_portal_mech else 16
            if d_gap == 2:
                return 16 if has_portal_mech else 32
            return 32 if has_portal_mech else 48
        if (not is_forced_stairs) and e.prefer_lift and (is_forced_lift or (config.include_lifts and (config.verticality != "flat" or involves_locked))):
            return 160 if (involves_locked or is_forced_lift) else 96
        return 64

    # Clamp adjacent floor deltas so stairs always fit (<= 64) and lifts fit (<= 96, or <= 160 if locked)
    for pass_idx in range(96):
        changed = False
        for e in plan.edges:
            if e.is_secret or e.is_teleport:
                continue
            ek = canonical_edge_key(e.a, e.b)
            is_forced_lift = ek in forced_lift_keys
            ra = rooms_by_id[e.a]
            rb = rooms_by_id[e.b]
            max_delta = _edge_max_delta(e, ra, rb)
            diff = rb.floor_h - ra.floor_h
            if abs(diff) <= max_delta:
                continue
            shift = ((abs(diff) - max_delta) // 16) * 16
            if shift == 0:
                continue
            ra_locked = ra.room_id in locked_floor_ids
            rb_locked = rb.room_id in locked_floor_ids
            if not ra_locked and not rb_locked:
                # Split shift evenly and alternate the odd 16u remainder so dense shared-wall meshes converge
                half_units = (shift // 16) // 2
                if pass_idx % 2 == 0:
                    sa = half_units * 16
                    sb = shift - sa
                else:
                    sb = half_units * 16
                    sa = shift - sb
                sgn = 1 if diff > 0 else -1
                if sa:
                    ra.floor_h += sgn * sa
                    ra.ceil_h += sgn * sa
                if sb:
                    rb.floor_h -= sgn * sb
                    rb.ceil_h -= sgn * sb
                changed = True
            elif not rb_locked:
                if diff > 0:
                    rb.floor_h -= shift
                    rb.ceil_h -= shift
                else:
                    rb.floor_h += shift
                    rb.ceil_h += shift
                changed = True
            elif not ra_locked:
                if diff > 0:
                    ra.floor_h += shift
                    ra.ceil_h += shift
                else:
                    ra.floor_h -= shift
                    ra.ceil_h -= shift
                changed = True
            elif not config.include_lifts and not is_forced_lift:
                # Both locked and lifts disabled: clamp rb gently so stairs never break
                if diff > 0:
                    rb.floor_h -= shift
                    rb.ceil_h -= shift
                else:
                    rb.floor_h += shift
                    rb.ceil_h += shift
                changed = True
        if not changed:
            break

    # Monotone pull-down pass guarantees termination with zero remaining unlocked edge violations
    for _ in range(len(plan.rooms) + 4):
        changed = False
        for e in plan.edges:
            if e.is_secret or e.is_teleport:
                continue
            ra = rooms_by_id[e.a]
            rb = rooms_by_id[e.b]
            max_delta = _edge_max_delta(e, ra, rb)
            diff = rb.floor_h - ra.floor_h
            if abs(diff) <= max_delta:
                continue
            shift = ((abs(diff) - max_delta) // 16) * 16
            if shift == 0:
                continue
            hi_r, lo_r = (rb, ra) if diff > 0 else (ra, rb)
            if hi_r.room_id not in locked_floor_ids:
                hi_r.floor_h -= shift
                hi_r.ceil_h -= shift
                changed = True
            elif lo_r.room_id not in locked_floor_ids:
                lo_r.floor_h += shift
                lo_r.ceil_h += shift
                changed = True
        if not changed:
            break

    # Keep secret rooms flush in elevation with their parent room
    for r in plan.rooms:
        if r.role == "secret" and r.secret_parent is not None:
            p = rooms_by_id[r.secret_parent]
            r.floor_h = p.floor_h
            r.ceil_h = p.floor_h + 128


def _astar_corridor(
    start_anchor: tuple[int, int],
    end_anchor: tuple[int, int],
    dir_start: tuple[int, int],
    dir_end: tuple[int, int],
    half_neg: int,
    half_pos: int,
    room_blocked: set[tuple[int, int]],
    corridor_used: set[tuple[int, int]],
    corridor_halo: set[tuple[int, int]],
    bounds: tuple[int, int, int, int],
    *,
    allow_cells: set[tuple[int, int]] | None = None,
    use_halo_block: bool = False,
    max_expansions: int = 8000,
) -> list[tuple[int, int]] | None:
    """Route a non-overlapping corridor anchor path across the micro-grid using A*."""
    # Start 1 cell ahead of start_anchor and end 1 cell ahead of end_anchor so portals remain flat
    first = (start_anchor[0] + dir_start[0], start_anchor[1] + dir_start[1])
    goal = (end_anchor[0] + dir_end[0], end_anchor[1] + dir_end[1])
    exempt = allow_cells or set()

    def footprint_ok(cx: int, cy: int) -> bool:
        if not (bounds[0] <= cx <= bounds[2] and bounds[1] <= cy <= bounds[3]):
            return False
        for ox in range(-half_neg, half_pos + 1):
            for oy in range(-half_neg, half_pos + 1):
                pt = (cx + ox, cy + oy)
                if pt in exempt:
                    continue
                if pt in room_blocked:
                    return False
                if use_halo_block and (pt in corridor_used or pt in corridor_halo):
                    return False
        return True

    def penalty_for(cx: int, cy: int) -> int:
        pen = 0
        for ox in range(-half_neg, half_pos + 1):
            for oy in range(-half_neg, half_pos + 1):
                pt = (cx + ox, cy + oy)
                if pt in exempt:
                    continue
                if pt in corridor_used:
                    pen += 2000
                elif pt in corridor_halo:
                    pen += 400
        return pen

    # State: (cx, cy, prev_dx, prev_dy)
    open_heap: list[tuple[int, int, tuple[int, int, int, int]]] = []
    start_state = (first[0], first[1], dir_start[0], dir_start[1])
    heapq.heappush(open_heap, (0, 0, start_state))
    came_from: dict[tuple[int, int, int, int], tuple[int, int, int, int] | None] = {start_state: None}
    g_score: dict[tuple[int, int, int, int], int] = {start_state: 0}

    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    expansions = 0
    goal_state = None

    while open_heap and expansions < max_expansions:
        expansions += 1
        _f, g, cur = heapq.heappop(open_heap)
        cx, cy, pdx, pdy = cur
        if (cx, cy) == goal:
            goal_state = cur
            break
        if g > g_score.get(cur, 10**9):
            continue
        for dx, dy in dirs:
            if dx == -pdx and dy == -pdy:
                continue  # no 180 reversal
            nx, ny = cx + dx, cy + dy
            if (nx, ny) != goal and not footprint_ok(nx, ny):
                continue
            turn_pen = 6 if (dx != pdx or dy != pdy) else 0
            step_cost = 1 + turn_pen + (0 if (nx, ny) == goal else penalty_for(nx, ny))
            ng = g + step_cost
            nxt = (nx, ny, dx, dy)
            if ng < g_score.get(nxt, 10**9):
                g_score[nxt] = ng
                h = abs(goal[0] - nx) + abs(goal[1] - ny)
                heapq.heappush(open_heap, (ng + h, ng, nxt))
                came_from[nxt] = cur

    if goal_state is None:
        return None
    rev = []
    cur_s: tuple[int, int, int, int] | None = goal_state
    while cur_s is not None:
        rev.append((cur_s[0], cur_s[1]))
        cur_s = came_from[cur_s]
    rev.reverse()
    return [start_anchor] + rev + [end_anchor]


def _pick_clear_portal(
    room: RoomMeta,
    partner: RoomMeta,
    preferred_side: str,
    width_cells: int,
    target_coord: int,
    forbidden_cells: set[tuple[int, int]],
    room_blocked_other: set[tuple[int, int]],
) -> tuple[tuple[int, int], tuple[int, int], list[tuple[int, int]], str] | None:
    """Pick a portal slice on room that keeps at least 1 solid cell clear of existing portals & other rooms."""
    # Prefer facing side, then perpendicular sides ordered toward partner center
    rcx = (room.gx0 + room.gx1) * 0.5
    rcy = (room.gy0 + room.gy1) * 0.5
    pcx = (partner.gx0 + partner.gx1) * 0.5
    pcy = (partner.gy0 + partner.gy1) * 0.5
    side_order = [preferred_side]
    if preferred_side in ("E", "W"):
        perp = ["N", "S"] if pcy >= rcy else ["S", "N"]
        opp = ["W" if preferred_side == "E" else "E"]
    else:
        perp = ["E", "W"] if pcx >= rcx else ["W", "E"]
        opp = ["S" if preferred_side == "N" else "N"]
    side_order.extend(perp + opp)

    for side in side_order:
        if side in ("E", "W"):
            tc = (max(room.gy0, partner.gy0) + min(room.gy1, partner.gy1)) // 2
            if min(room.gy1, partner.gy1) <= max(room.gy0, partner.gy0):
                tc = (room.gy0 + room.gy1) // 2
            lo = room.gy0 + (3 if room.is_octagon else 2)
            hi = room.gy1 - (3 if room.is_octagon else 2) - width_cells
            if hi < lo:
                lo = room.gy0 + 1
                hi = max(lo, room.gy1 - 1 - width_cells)
            base = target_coord if side == preferred_side else tc
            max_off = max(abs(hi - (base - width_cells // 2)), abs((base - width_cells // 2) - lo)) + 1
        else:
            tc = (max(room.gx0, partner.gx0) + min(room.gx1, partner.gx1)) // 2
            if min(room.gx1, partner.gx1) <= max(room.gx0, partner.gx0):
                tc = (room.gx0 + room.gx1) // 2
            lo = room.gx0 + (3 if room.is_octagon else 2)
            hi = room.gx1 - (3 if room.is_octagon else 2) - width_cells
            if hi < lo:
                lo = room.gx0 + 1
                hi = max(lo, room.gx1 - 1 - width_cells)
            base = target_coord if side == preferred_side else tc
            max_off = max(abs(hi - (base - width_cells // 2)), abs((base - width_cells // 2) - lo)) + 1

        seen_slices: set[tuple[tuple[int, int], ...]] = set()
        offsets = [0]
        for k in range(1, max_off + 2):
            offsets.append(k)
            offsets.append(-k)
        for off in offsets:
            anc, d_vec, sl = _room_side_portal(room, side, width_cells, base + off)
            key = tuple(sl)
            if key in seen_slices:
                continue
            seen_slices.add(key)
            ok = True
            first = (anc[0] + d_vec[0], anc[1] + d_vec[1])
            for c in sl:
                if c in forbidden_cells or c in room_blocked_other:
                    ok = False
                    break
            if ok and (first in room_blocked_other or first in forbidden_cells):
                ok = False
            if ok:
                return anc, d_vec, sl, side
    return None


def _build_slices_from_path(
    path: list[tuple[int, int]],
    start_slice: list[tuple[int, int]],
    end_slice: list[tuple[int, int]],
    width_cells: int,
    dir_start: tuple[int, int],
    dir_end: tuple[int, int],
) -> list[list[tuple[int, int]]]:
    """Expand centerline anchor path into per-step footprint slices preserving width and clean corners."""
    anchor0 = path[0]
    if dir_start[0] != 0:
        offsets_y = [cy - anchor0[1] for _cx, cy in start_slice]
        lo_off, hi_off = min(offsets_y), max(offsets_y)
    else:
        offsets_x = [cx - anchor0[0] for cx, _cy in start_slice]
        lo_off, hi_off = min(offsets_x), max(offsets_x)

    slices: list[list[tuple[int, int]]] = [list(start_slice)]
    n = len(path)
    for i in range(1, n - 1):
        cx, cy = path[i]
        px, py = path[i - 1]
        nx, ny = path[i + 1]
        dx1, dy1 = cx - px, cy - py
        dx2, dy2 = nx - cx, ny - cy
        if dx1 != dx2 or dy1 != dy2:
            sq = []
            for ox in range(lo_off, hi_off + 1):
                for oy in range(lo_off, hi_off + 1):
                    sq.append((cx + ox, cy + oy))
            slices.append(sq)
        elif dx1 != 0:
            slices.append([(cx, cy + o) for o in range(lo_off, hi_off + 1)])
        else:
            slices.append([(cx + o, cy) for o in range(lo_off, hi_off + 1)])
    slices.append(list(end_slice))
    return slices


def _try_diagonal_corridor(
    ra: RoomMeta,
    rb: RoomMeta,
    anc_a: tuple[int, int],
    anc_b: tuple[int, int],
    dir_a: tuple[int, int],
    dir_b: tuple[int, int],
    slice_a: list[tuple[int, int]],
    slice_b: list[tuple[int, int]],
    w_cells: int,
    strict_blocked: set[tuple[int, int]],
    corridor_used: set[tuple[int, int]],
    exempt: set[tuple[int, int]],
    bounds: tuple[int, int, int, int],
    *,
    corridor_halo: set[tuple[int, int]] | None = None,
    is_loop: bool = False,
) -> tuple[list[tuple[int, int]], list[list[tuple[int, int]]], list[tuple[tuple[int, int], str, int]]] | None:
    """Attempt a clean 45-degree diagonal corridor with continuous exterior flank triangles."""
    landing_a = [(c[0] + dir_a[0], c[1] + dir_a[1]) for c in slice_a]
    landing_b = [(c[0] + dir_b[0], c[1] + dir_b[1]) for c in slice_b]
    p1 = (anc_a[0] + dir_a[0], anc_a[1] + dir_a[1])
    p2 = (anc_b[0] + dir_b[0], anc_b[1] + dir_b[1])
    q1 = (anc_a[0] + 2 * dir_a[0], anc_a[1] + 2 * dir_a[1])
    q2 = (anc_b[0] + 2 * dir_b[0], anc_b[1] + 2 * dir_b[1])
    dx = q2[0] - q1[0]
    dy = q2[1] - q1[1]
    if abs(dx) < 3 or abs(dy) < 3:
        return None
    d_diag = min(abs(dx), abs(dy))
    if d_diag < 3:
        return None
    sx = 1 if dx > 0 else -1
    sy = 1 if dy > 0 else -1
    rem_x = abs(dx) - d_diag
    rem_y = abs(dy) - d_diag

    # Build lead-in / lead-out aligned with exit directions so corridors never hug room walls
    if rem_x > 0:
        if dir_a[0] == sx and dir_b[0] == -sx:
            lead_a = rem_x // 2
        elif dir_a[0] == sx:
            lead_a = rem_x
        elif dir_b[0] == -sx:
            lead_a = 0
        else:
            lead_a = rem_x // 2
        lead_b = rem_x - lead_a
        lead_pts = [(q1[0] + sx * i, q1[1]) for i in range(lead_a + 1)]
        d_start = (q1[0] + sx * lead_a, q1[1])
        d_end = (d_start[0] + sx * d_diag, d_start[1] + sy * d_diag)
        tail_pts = [(d_end[0] + sx * i, d_end[1]) for i in range(1, lead_b + 1)]
    elif rem_y > 0:
        if dir_a[1] == sy and dir_b[1] == -sy:
            lead_a = rem_y // 2
        elif dir_a[1] == sy:
            lead_a = rem_y
        elif dir_b[1] == -sy:
            lead_a = 0
        else:
            lead_a = rem_y // 2
        lead_b = rem_y - lead_a
        lead_pts = [(q1[0], q1[1] + sy * i) for i in range(lead_a + 1)]
        d_start = (q1[0], q1[1] + sy * lead_a)
        d_end = (d_start[0] + sx * d_diag, d_start[1] + sy * d_diag)
        tail_pts = [(d_end[0], d_end[1] + sy * i) for i in range(1, lead_b + 1)]
    else:
        lead_pts = [q1]
        d_start = q1
        d_end = q2
        tail_pts = []

    half_candidates = [2, 1] if w_cells >= 4 else [1]
    for half in half_candidates:
        slices: list[list[tuple[int, int]]] = [list(slice_a), list(landing_a)]
        path_pts: list[tuple[int, int]] = [anc_a, p1]
        tris: list[tuple[tuple[int, int], str, int]] = []
        used_local: set[tuple[int, int]] = set(slice_a) | set(landing_a)

        def _append_orth_slice(pt: tuple[int, int], axis_x: bool) -> None:
            if axis_x:
                sl = [(pt[0], pt[1] + oy) for oy in range(-half, half)] if half == 2 else [(pt[0], pt[1] + oy) for oy in range(-1, 1)]
            else:
                sl = [(pt[0] + ox, pt[1]) for ox in range(-half, half)] if half == 2 else [(pt[0] + ox, pt[1]) for ox in range(-1, 1)]
            slices.append(sl)
            path_pts.append(pt)
            used_local.update(sl)

        def _append_junction(pt: tuple[int, int]) -> None:
            sq = [(pt[0] + ox, pt[1] + oy) for ox in range(-half, half + 1) for oy in range(-half, half + 1) if abs(ox) + abs(oy) <= half + 1]
            slices.append(sq)
            path_pts.append(pt)
            used_local.update(sq)

        # Orthogonal lead-in (excluding d_start)
        for i in range(len(lead_pts) - 1):
            pt = lead_pts[i]
            _append_orth_slice(pt, axis_x=(rem_x > 0))
        _append_junction(d_start)

        # Pure 45° diagonal band with exact exterior flank triangles
        if sx * sy > 0:
            u0 = d_start[0] - d_start[1]
            p_start = d_start[0] + d_start[1]
            p_end = d_end[0] + d_end[1]
            step_p = 1 if sx > 0 else -1
            for p in range(p_start + step_p, p_end, step_p):
                band: list[tuple[int, int]] = []
                for u in range(u0 - half, u0 + half + 1):
                    if (p + u) % 2 == 0:
                        band.append(((p + u) // 2, (p - u) // 2))
                cx = (p + u0) // 2
                cy = (p - u0) // 2
                s_idx = len(slices)
                if band:
                    slices.append(band)
                    path_pts.append((cx, cy))
                    used_local.update(band)
                    u_nw = u0 - (half + 1)
                    if (p + u_nw) % 2 == 0:
                        tris.append((((p + u_nw) // 2, (p - u_nw) // 2), "SE", s_idx))
                    u_se = u0 + (half + 1)
                    if (p + u_se) % 2 == 0:
                        tris.append((((p + u_se) // 2, (p - u_se) // 2), "NW", s_idx))
        else:
            u0 = d_start[0] + d_start[1]
            p_start = d_start[0] - d_start[1]
            p_end = d_end[0] - d_end[1]
            step_p = 1 if sx > 0 else -1
            for p in range(p_start + step_p, p_end, step_p):
                band = []
                for u in range(u0 - half, u0 + half + 1):
                    if (u + p) % 2 == 0:
                        band.append(((u + p) // 2, (u - p) // 2))
                cx = (u0 + p) // 2
                cy = (u0 - p) // 2
                s_idx = len(slices)
                if band:
                    slices.append(band)
                    path_pts.append((cx, cy))
                    used_local.update(band)
                    u_ne = u0 + (half + 1)
                    if (u_ne + p) % 2 == 0:
                        tris.append((((u_ne + p) // 2, (u_ne - p) // 2), "SW", s_idx))
                    u_sw = u0 - (half + 1)
                    if (u_sw + p) % 2 == 0:
                        tris.append((((u_sw + p) // 2, (u_sw - p) // 2), "NE", s_idx))

        _append_junction(d_end)
        for pt in tail_pts:
            _append_orth_slice(pt, axis_x=(rem_x > 0))
        slices.append(list(landing_b))
        path_pts.append(p2)
        used_local.update(landing_b)
        slices.append(list(slice_b))
        path_pts.append(anc_b)

        if len(slices) > (24 if is_loop else 40):
            continue
        if _slice_touches_room(slices[0], rb) or _slice_touches_room(slices[-1], ra):
            continue

        halo_set = corridor_halo or set()
        # Validate every full cell (outside exempt) and every triangle flank cell
        ok = True
        for sl in slices[1:-1]:
            for pt in sl:
                if not (bounds[0] <= pt[0] <= bounds[2] and bounds[1] <= pt[1] <= bounds[3]):
                    ok = False
                    break
                if pt in exempt:
                    continue
                if pt in strict_blocked or pt in corridor_used or pt in halo_set:
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue

        valid_tris: list[tuple[tuple[int, int], str, int]] = []
        seen_t: set[tuple[int, int]] = set()
        for pt, tk, s_idx in tris:
            if pt in used_local or pt in seen_t:
                continue
            if not (bounds[0] <= pt[0] <= bounds[2] and bounds[1] <= pt[1] <= bounds[3]):
                continue
            if pt in strict_blocked or pt in corridor_used or pt in halo_set:
                continue
            seen_t.add(pt)
            valid_tris.append((pt, tk, s_idx))

        if len(valid_tris) < 2:
            continue
        return path_pts, slices, valid_tris
    return None


def _is_straight_slice(path: list[tuple[int, int]], idx: int) -> bool:
    if idx <= 0 or idx >= len(path) - 1:
        return False
    px, py = path[idx - 1]
    cx, cy = path[idx]
    nx, ny = path[idx + 1]
    return (cx - px == nx - cx) and (cy - py == ny - cy)


def _distribute_heights(start_h: int, end_h: int, movable: list[int], n: int) -> list[int]:
    """Spread elevation change start_h -> end_h evenly across movable slice indices in 8u/16u steps (<=24u each)."""
    heights = [start_h] * n
    if not movable:
        return heights
    diff = end_h - start_h
    if diff == 0:
        return heights
    transitions = len(movable) + 1
    sign = 1 if diff > 0 else -1
    adiff = abs(diff)
    movable_pos = {idx: pos for pos, idx in enumerate(movable)}

    # Prefer classic 16u steps when they fit comfortably; otherwise spread in 8u increments (<= 24u)
    if adiff <= transitions * 16:
        step_unit = 16
        needed = (adiff + 15) // 16
        mid_start = (len(movable) - needed) // 2
        cur = start_h
        for i in range(n):
            if i in movable_pos and movable_pos[i] >= mid_start and cur != end_h:
                nxt = cur + sign * step_unit
                if (sign > 0 and nxt > end_h) or (sign < 0 and nxt < end_h):
                    nxt = end_h
                cur = nxt
            elif i > movable[-1]:
                cur = end_h
            heights[i] = cur
    else:
        total_8 = (adiff + 7) // 8
        base_q, rem = divmod(total_8, transitions)
        cur = start_h
        for i in range(n):
            if i in movable_pos:
                pos = movable_pos[i]
                inc_8 = base_q + (1 if pos < rem else 0)
                cur += sign * inc_8 * 8
                if (sign > 0 and cur > end_h) or (sign < 0 and cur < end_h):
                    cur = end_h
            elif i > movable[-1]:
                cur = end_h
            heights[i] = cur
    return heights


def _slice_touches_room(sl: list[tuple[int, int]], r: RoomMeta) -> bool:
    """Return True if any cell in sl is outside r and 4-adjacent to r's interior."""
    for cx, cy in sl:
        if r.gx0 <= cx < r.gx1 and r.gy0 <= cy < r.gy1:
            continue
        if (cx == r.gx0 - 1 or cx == r.gx1) and (r.gy0 <= cy < r.gy1):
            return True
        if (cy == r.gy0 - 1 or cy == r.gy1) and (r.gx0 <= cx < r.gx1):
            return True
    return False


def _slices_adjacent(sl_a: list[tuple[int, int]], sl_b: list[tuple[int, int]]) -> bool:
    set_b = set(sl_b)
    for cx, cy in sl_a:
        if (cx, cy) in set_b or (cx + 1, cy) in set_b or (cx - 1, cy) in set_b or (cx, cy + 1) in set_b or (cx, cy - 1) in set_b:
            return True
    return False


def _assign_doors_and_stairs(
    strip: CorridorStrip,
    ra: RoomMeta,
    rb: RoomMeta,
    config: MapConfig,
    rng: random.Random,
    edge_ov: EdgeOverride | None = None,
    edge_warnings: dict[str, str] | None = None,
    routed_rooms: set[int] | None = None,
) -> bool:
    """Assign door sectors (flat portals only!) and walkable stair/lift steps (<= 24 rise per seam).

    Returns False if a loop edge cannot be bridged walkably and should be skipped.
    """
    n = len(strip.footprints)
    if strip.is_secret:
        strip.door_indices[0] = None
        strip.step_heights = [ra.floor_h] * n
        strip.slice_ceils = [ra.floor_h + 128] * n
        return True

    ek = canonical_edge_key(ra.room_id, rb.room_id)
    bar_portal_idx: int | None = None
    if strip.edge.switch_bar_id is not None:
        bar_portal_idx = 0 if strip.edge.bar_entry_room == ra.room_id else (n - 1)
        strip.bar_indices[bar_portal_idx] = strip.edge.switch_bar_id

    door_mode = edge_ov.door_mode if edge_ov is not None else "auto"
    lift_mode = edge_ov.lift_mode if edge_ov is not None else "auto"

    if strip.edge.key_color is not None:
        d_idx = 0 if ra.zone <= rb.zone else n - 1
        if d_idx != bar_portal_idx:
            strip.door_indices[d_idx] = strip.edge.key_color
    elif door_mode == "open":
        pass
    elif door_mode == "door":
        if 0 != bar_portal_idx:
            strip.door_indices[0] = None
        elif n > 1 and (n - 1) != bar_portal_idx:
            strip.door_indices[n - 1] = None
    elif door_mode == "double_door":
        if 0 != bar_portal_idx:
            strip.door_indices[0] = None
        if n >= 4 and (n - 1) != bar_portal_idx:
            strip.door_indices[n - 1] = None
    elif config.door_frequency != "none" and not (ra.is_outdoor and rb.is_outdoor):
        if strip.connection_type == "archway" or n == 1:
            prob = {"low": 0.12, "medium": 0.30, "high": 0.70}[config.door_frequency]
        else:
            prob = {"low": 0.25, "medium": 0.55, "high": 0.90}[config.door_frequency]
        if rng.random() < prob:
            if 0 != bar_portal_idx:
                strip.door_indices[0] = None
            if config.door_frequency == "high" and n >= 5 and (n - 1) != bar_portal_idx and rng.random() < 0.55:
                strip.door_indices[n - 1] = None

    # Update connection_type accurately if a door/bar/lock was placed on a 1-cell transition
    if n == 1:
        strip.connection_type = "threshold" if (strip.door_indices or strip.bar_indices) else "archway"
    elif n in (2, 3) and strip.connection_type != "diagonal":
        strip.connection_type = "foyer"

    diff = rb.floor_h - ra.floor_h
    high_fl = max(ra.floor_h, rb.floor_h)

    if n == 1:
        # Direct shared-wall transition: flush or <=16u step, framed archway lintel ceiling
        strip.step_heights = [min(ra.floor_h, rb.floor_h)]
        framed_ceil = max(high_fl + 112, min(ra.ceil_h, rb.ceil_h) - 16)
        if strip.bar_indices:
            framed_ceil = max(framed_ceil, high_fl + 128)
        strip.slice_ceils = [framed_ceil]
        ra.ceil_h = max(ra.ceil_h, max(strip.step_heights[0], ra.floor_h) + 112)
        rb.ceil_h = max(rb.ceil_h, max(strip.step_heights[0], rb.floor_h) + 112)
        if lift_mode == "force_lift" and edge_warnings is not None:
            edge_warnings[ek] = "Forced lift could not fit (1-cell shared wall); keeping direct threshold."
        return True

    def _try_place_lift(min_len: int = 6, allow_single: bool = False) -> bool:
        if strip.is_secret or abs(diff) < 32 or n < min_len or len(strip.cells) != n:
            return False
        fp_s = [set(sl) for sl in strip.footprints]

        def _lift_is_airtight(lift_idxs: tuple[int, ...]) -> bool:
            mid_lo, mid_hi = lift_idxs[0], lift_idxs[-1]
            lift_cells = set().union(*(fp_s[k] for k in lift_idxs))
            before_cells = set().union(*(fp_s[k] for k in range(0, mid_lo))) if mid_lo > 0 else set()
            after_cells = set().union(*(fp_s[k] for k in range(mid_hi + 1, n))) if mid_hi + 1 < n else set()
            if not lift_cells:
                return False
            if lift_cells & (before_cells | after_cells):
                return False
            if before_cells and after_cells and _slices_adjacent(list(before_cells), list(after_cells)):
                return False
            if before_cells and _slice_touches_room(list(before_cells), rb):
                return False
            if after_cells and _slice_touches_room(list(after_cells), ra):
                return False
            return True

        straight_pairs: list[int] = []
        for idx in range(2, n - 3):
            if _is_straight_slice(strip.cells, idx) and _is_straight_slice(strip.cells, idx + 1):
                dx1 = strip.cells[idx][0] - strip.cells[idx - 1][0]
                dy1 = strip.cells[idx][1] - strip.cells[idx - 1][1]
                dx2 = strip.cells[idx + 1][0] - strip.cells[idx][0]
                dy2 = strip.cells[idx + 1][1] - strip.cells[idx][1]
                if (dx1, dy1) == (dx2, dy2) and _lift_is_airtight((idx, idx + 1)):
                    straight_pairs.append(idx)
        if straight_pairs:
            mid = straight_pairs[len(straight_pairs) // 2]
            strip.lift_slices = [mid, mid + 1]
            heights = [ra.floor_h] * n
            heights[mid] = high_fl
            heights[mid + 1] = high_fl
            for i in range(mid + 2, n):
                heights[i] = rb.floor_h
            strip.step_heights = heights
            return True
        if allow_single and n >= 4:
            singles = [
                idx for idx in range(1, n - 1)
                if idx not in strip.door_indices
                and idx not in strip.bar_indices
                and _is_straight_slice(strip.cells, idx)
                and _lift_is_airtight((idx,))
            ]
            if singles:
                mid = singles[len(singles) // 2]
                strip.lift_slices = [mid]
                heights = [ra.floor_h] * n
                heights[mid] = high_fl
                for i in range(mid + 1, n):
                    heights[i] = rb.floor_h
                strip.step_heights = heights
                return True
        return False

    placed_lift = False
    allow_lift = (lift_mode == "force_lift") or (config.include_lifts and lift_mode != "force_stairs" and not strip.is_diagonal)
    want_lift = (lift_mode == "force_lift") or strip.edge.prefer_lift or abs(diff) > 64
    if allow_lift and want_lift and abs(diff) >= 48:
        placed_lift = _try_place_lift(min_len=6, allow_single=False)

    if lift_mode == "force_lift" and not placed_lift and edge_warnings is not None:
        reasons = []
        if abs(diff) < 48:
            reasons.append(f"height delta {abs(diff)} < 48")
        if n < 6:
            reasons.append(f"corridor too short ({n} < 6 cells)")
        elif abs(diff) >= 48:
            reasons.append("no straight 2-cell interior section")
        edge_warnings[ek] = "Forced lift could not fit (" + ", ".join(reasons) + "); using stairs."

    if not placed_lift:
        # Exclude any slice whose footprint overlaps the previous slice (corner squares swallow overlapping cells in geometry.py)
        fp_sets = [set(sl) for sl in strip.footprints]
        disjoint_interior = [
            i for i in range(1, max(1, n - 1))
            if not (fp_sets[i] & fp_sets[i - 1]) and (i + 1 >= n or not (fp_sets[i] & fp_sets[i + 1]))
        ]
        fallback_interior = [
            i for i in range(1, max(1, n - 1))
            if not (fp_sets[i] & fp_sets[i - 1])
        ]
        interior = disjoint_interior if len(disjoint_interior) * 16 + 16 >= abs(diff) else fallback_interior
        if not interior:
            interior = list(range(1, max(1, n - 1)))
        max_16_cap = (len(interior) + 1) * 16
        movable = list(interior)
        if abs(diff) > max_16_cap:
            if 0 not in strip.door_indices and 0 not in strip.bar_indices and 0 not in movable:
                movable.insert(0, 0)
            if (n - 1) not in strip.door_indices and (n - 1) not in strip.bar_indices and (n - 1) not in movable and (n - 1) > 0:
                if not (fp_sets[n - 1] & fp_sets[n - 2]):
                    movable.append(n - 1)
        transitions = len(movable) + 1
        max_walkable = transitions * 24

        if abs(diff) > max_walkable:
            # Emergency lift promotion before dropping a loop or clamping an MST room
            if lift_mode != "force_stairs" and _try_place_lift(min_len=4, allow_single=True):
                placed_lift = True
            elif strip.edge.is_loop:
                return False
            elif routed_rooms is None or rb.room_id not in routed_rooms:
                safe_delta = (max_walkable // 16) * 16 * (1 if diff > 0 else -1)
                shift = (ra.floor_h + safe_delta) - rb.floor_h
                rb.floor_h += shift
                rb.ceil_h += shift
                diff = rb.floor_h - ra.floor_h
                high_fl = max(ra.floor_h, rb.floor_h)

        if not placed_lift:
            strip.step_heights = _distribute_heights(ra.floor_h, rb.floor_h, movable, n)

            # Compute effective non-swallowed cell footprint per slice in geometry.py's exact first-come order
            seen_cells: set[tuple[int, int]] = set()
            eff_fp: list[list[tuple[int, int]]] = []
            for i in range(n):
                cur = [c for c in strip.footprints[i] if c not in seen_cells]
                eff_fp.append(cur)
                seen_cells.update(cur)

            touch_a = [i for i in range(n) if eff_fp[i] and _slice_touches_room(eff_fp[i], ra)]
            touch_b = [i for i in range(n) if eff_fp[i] and _slice_touches_room(eff_fp[i], rb)]
            special_idxs = set(strip.door_indices) | set(strip.bar_indices) | set(strip.lift_slices)
            adj_pairs = [
                (i, j)
                for i in range(n)
                for j in range(i + 1, n)
                if eff_fp[i] and eff_fp[j] and i not in special_idxs and j not in special_idxs and _slices_adjacent(eff_fp[i], eff_fp[j])
            ]

            def _has_steep_seam() -> bool:
                if any(abs(strip.step_heights[i] - ra.floor_h) > 24 for i in touch_a):
                    return True
                if any(abs(strip.step_heights[i] - rb.floor_h) > 24 for i in touch_b):
                    return True
                return any(abs(strip.step_heights[i] - strip.step_heights[j]) > 24 for i, j in adj_pairs)

            if _has_steep_seam():
                if strip.edge.is_loop:
                    return False
                if lift_mode != "force_stairs" and _try_place_lift(min_len=4, allow_single=True):
                    placed_lift = True
                else:
                    # Exact 0-1 BFS distances across effective-slice graph guarantees |step| <= 24u everywhere
                    adj_g: dict[Any, list[tuple[Any, int]]] = {"RA": [], "RB": []}
                    for i in range(n):
                        if eff_fp[i]:
                            adj_g[i] = []
                    for i in touch_a:
                        w = 0 if (i in strip.door_indices or i in strip.bar_indices) else 1
                        adj_g["RA"].append((i, w))
                        adj_g[i].append(("RA", w))
                    for i in touch_b:
                        w = 0 if (i in strip.door_indices or i in strip.bar_indices) else 1
                        adj_g[i].append(("RB", w))
                        adj_g["RB"].append((i, w))
                    for i, j in adj_pairs:
                        adj_g[i].append((j, 1))
                        adj_g[j].append((i, 1))

                    d_a: dict[Any, int] = {"RA": 0}
                    dq: deque[Any] = deque(["RA"])
                    while dq:
                        u = dq.popleft()
                        du = d_a[u]
                        for v, w in adj_g.get(u, ()):
                            nd = du + w
                            if nd < d_a.get(v, 10**9):
                                d_a[v] = nd
                                if w == 0:
                                    dq.appendleft(v)
                                else:
                                    dq.append(v)

                    dist_rb = d_a.get("RB", 1)
                    if dist_rb > 0:
                        if abs(rb.floor_h - ra.floor_h) > 24 * dist_rb and (routed_rooms is None or rb.room_id not in routed_rooms):
                            cap = ((24 * dist_rb) // 16) * 16
                            safe_delta = cap if rb.floor_h > ra.floor_h else -cap
                            shift = (ra.floor_h + safe_delta) - rb.floor_h
                            rb.floor_h += shift
                            rb.ceil_h += shift
                            diff = rb.floor_h - ra.floor_h
                            high_fl = max(ra.floor_h, rb.floor_h)
                        for i in range(n):
                            if eff_fp[i] and i in d_a:
                                t = min(d_a[i], dist_rb) / float(dist_rb)
                                strip.step_heights[i] = ra.floor_h + int(round(((rb.floor_h - ra.floor_h) * t) / 8.0)) * 8
                            else:
                                strip.step_heights[i] = strip.step_heights[max(0, i - 1)]

    # Ensure generous headroom (>= 128 above floor and adjacent floors; lift shafts >= high_fl + 128)
    strip.slice_ceils = []
    lift_set = set(strip.lift_slices)
    lift_neighbors = set()
    if strip.lift_slices:
        lift_neighbors = {strip.lift_slices[0] - 1, strip.lift_slices[-1] + 1}

    for i in range(n):
        fl = strip.step_heights[i]
        adj_max = fl
        if i > 0:
            adj_max = max(adj_max, strip.step_heights[i - 1])
        if i + 1 < n:
            adj_max = max(adj_max, strip.step_heights[i + 1])
        if i == 0:
            adj_max = max(adj_max, ra.floor_h)
        if i == n - 1:
            adj_max = max(adj_max, rb.floor_h)
        base_ceil = adj_max + 128
        if i in lift_set or i in lift_neighbors:
            base_ceil = max(base_ceil, high_fl + 128)
        if i == 0:
            ra.ceil_h = max(ra.ceil_h, max(fl, ra.floor_h) + 112)
        elif i == n - 1:
            rb.ceil_h = max(rb.ceil_h, max(fl, rb.floor_h) + 112)
        strip.slice_ceils.append(base_ceil)

    for d_idx in strip.door_indices:
        d_fl = strip.step_heights[d_idx]
        if d_idx == 0:
            ra.ceil_h = max(ra.ceil_h, d_fl + 112)
        if d_idx == n - 1:
            rb.ceil_h = max(rb.ceil_h, d_fl + 112)
    for b_idx in strip.bar_indices:
        b_fl = strip.step_heights[b_idx]
        if b_idx == 0:
            ra.ceil_h = max(ra.ceil_h, b_fl + 128)
        if b_idx == n - 1:
            rb.ceil_h = max(rb.ceil_h, b_fl + 128)
    return True


def _add_neighbors_4(target: set[tuple[int, int]], cells: list[tuple[int, int]] | set[tuple[int, int]]) -> None:
    for gx, gy in cells:
        target.add((gx, gy))
        target.add((gx + 1, gy))
        target.add((gx - 1, gy))
        target.add((gx, gy + 1))
        target.add((gx, gy - 1))


def route_corridors(
    plan: LayoutPlan,
    config: MapConfig,
    rng: random.Random,
    edge_overrides: dict[str, EdgeOverride] | None = None,
) -> tuple[list[CorridorStrip], list[WindowStrip]]:
    """Route all MST, loop, secret corridors and optional lookout windows."""
    e_ov_map = edge_overrides if edge_overrides is not None else config.edge_overrides
    rooms_by_id = {r.room_id: r for r in plan.rooms}

    room_interior: dict[int, set[tuple[int, int]]] = {}
    room_shell: dict[int, set[tuple[int, int]]] = {}
    room_blocked: set[tuple[int, int]] = set()
    for r in plan.rooms:
        interior = {(gx, gy) for gx in range(r.gx0, r.gx1) for gy in range(r.gy0, r.gy1)}
        outer = {(gx, gy) for gx in range(r.gx0 - 1, r.gx1 + 1) for gy in range(r.gy0 - 1, r.gy1 + 1)}
        room_interior[r.room_id] = interior
        room_shell[r.room_id] = outer - interior
        room_blocked |= interior

    corridor_used: set[tuple[int, int]] = set()
    corridor_halo: set[tuple[int, int]] = set()
    protected_portal_cells: set[tuple[int, int]] = set()
    min_x = min(r.gx0 for r in plan.rooms) - 24
    min_y = min(r.gy0 for r in plan.rooms) - 24
    max_x = max(r.gx1 for r in plan.rooms) + 24
    max_y = max(r.gy1 for r in plan.rooms) + 24
    bounds = (min_x, min_y, max_x, max_y)

    strips: list[CorridorStrip] = []
    portal_cells: dict[int, set[tuple[int, int]]] = {r.room_id: set() for r in plan.rooms}
    routed_rooms: set[int] = set()

    ordered_edges = sorted(
        plan.edges,
        key=lambda e: (
            1 if e.is_secret else 0,
            1 if e.is_loop else 0,
            0 if direct_shared_wall_gap(rooms_by_id[e.a], rooms_by_id[e.b]) is not None else 1,
        ),
    )

    for e in ordered_edges:
        if e.is_teleport:
            continue
        ra = rooms_by_id[e.a]
        rb = rooms_by_id[e.b]

        if e.is_secret:
            w_cells = 2
            if rb.gx0 == ra.gx1 + 1:
                gx = ra.gx1
                sy = (max(ra.gy0, rb.gy0) + min(ra.gy1, rb.gy1) - w_cells) // 2
                slice_cells = [(gx, sy + i) for i in range(w_cells)]
                dir_s, dir_e = (1, 0), (-1, 0)
            elif ra.gx0 == rb.gx1 + 1:
                gx = rb.gx1
                sy = (max(ra.gy0, rb.gy0) + min(ra.gy1, rb.gy1) - w_cells) // 2
                slice_cells = [(gx, sy + i) for i in range(w_cells)]
                dir_s, dir_e = (-1, 0), (1, 0)
            elif rb.gy0 == ra.gy1 + 1:
                gy = ra.gy1
                sx = (max(ra.gx0, rb.gx0) + min(ra.gx1, rb.gx1) - w_cells) // 2
                slice_cells = [(sx + i, gy) for i in range(w_cells)]
                dir_s, dir_e = (0, 1), (0, -1)
            else:
                gy = rb.gy1
                sx = (max(ra.gx0, rb.gx0) + min(ra.gx1, rb.gx1) - w_cells) // 2
                slice_cells = [(sx + i, gy) for i in range(w_cells)]
                dir_s, dir_e = (0, -1), (0, 1)

            strip = CorridorStrip(
                edge=e,
                cells=[slice_cells[0]],
                width_cells=w_cells,
                dir_start=dir_s,
                dir_end=dir_e,
                footprints=[slice_cells],
                is_secret=True,
                room_a_id=ra.room_id,
                room_b_id=rb.room_id,
            )
            _assign_doors_and_stairs(strip, ra, rb, config, rng)
            strips.append(strip)
            for c in slice_cells:
                corridor_used.add(c)
                portal_cells[ra.room_id].add(c)
                portal_cells[rb.room_id].add(c)
            _add_neighbors_4(corridor_halo, slice_cells)
            _add_neighbors_4(protected_portal_cells, slice_cells)
            continue

        edge_ov = e_ov_map.get(canonical_edge_key(ra.room_id, rb.room_id)) if e_ov_map else None

        # Fast path: direct shared-wall archway / threshold / foyer (zero hallway detour!)
        direct_info = direct_shared_wall_gap(ra, rb, max_gap=3, min_overlap=6)
        if direct_info is not None:
            side_a, side_b, d_gap, ov_lo, ov_hi = direct_info
            max_direct_delta = 16 if d_gap == 1 else (32 if d_gap == 2 else 48)
            if abs(rb.floor_h - ra.floor_h) <= max_direct_delta:
                is_forced_door = (edge_ov is not None and edge_ov.door_mode in ("door", "double_door"))
                has_mech = (e.key_color is not None or e.switch_bar_id is not None or is_forced_door)
                if not has_mech and config.corridor_width >= 128:
                    want_w = min(6, max(4, (ov_hi - ov_lo) - 2))
                else:
                    want_w = min(max(2, config.corridor_width // 32), 4)
                if want_w > 2 and want_w % 2 == 1:
                    want_w -= 1
                want_w = max(2, want_w)

                forbidden_direct = set(corridor_used) | protected_portal_cells
                for rid_p in (ra.room_id, rb.room_id):
                    _add_neighbors_4(forbidden_direct, portal_cells[rid_p])

                best_direct: tuple[list[list[tuple[int, int]]], list[tuple[int, int]], tuple[int, int], tuple[int, int]] | None = None
                for try_w in ([want_w, 4, 2] if want_w > 4 else ([want_w, 2] if want_w > 2 else [2])):
                    lo_p = ov_lo + 1
                    hi_p = ov_hi - 1 - try_w
                    if hi_p < lo_p:
                        lo_p, hi_p = ov_lo, ov_hi - try_w
                    if hi_p < lo_p:
                        continue
                    mid_p = (lo_p + hi_p) // 2
                    p_order = sorted(range(lo_p, hi_p + 1), key=lambda p: abs(p - mid_p))
                    for sp in p_order:
                        if side_a in ("E", "W"):
                            xs = range(ra.gx1, rb.gx0) if side_a == "E" else range(ra.gx0 - 1, rb.gx1 - 1, -1)
                            sl_list = [[(gx, sp + k) for k in range(try_w)] for gx in xs]
                            dir_s, dir_e = ((1, 0), (-1, 0)) if side_a == "E" else ((-1, 0), (1, 0))
                            path_pts = [(gx, sp + try_w // 2) for gx in xs]
                        else:
                            ys = range(ra.gy1, rb.gy0) if side_a == "N" else range(ra.gy0 - 1, rb.gy1 - 1, -1)
                            sl_list = [[(sp + k, gy) for k in range(try_w)] for gy in ys]
                            dir_s, dir_e = ((0, 1), (0, -1)) if side_a == "N" else ((0, -1), (0, 1))
                            path_pts = [(sp + try_w // 2, gy) for gy in ys]
                        all_pts = [c for sl in sl_list for c in sl]
                        if any(c in room_blocked or c in forbidden_direct for c in all_pts):
                            continue
                        best_direct = (sl_list, path_pts, dir_s, dir_e)
                        break
                    if best_direct is not None:
                        break

                if best_direct is not None:
                    sl_list, path_pts, dir_s, dir_e = best_direct
                    conn_kind = "archway" if (d_gap == 1 and not has_mech) else ("threshold" if d_gap == 1 else "foyer")
                    strip = CorridorStrip(
                        edge=e,
                        cells=path_pts,
                        width_cells=len(sl_list[0]),
                        dir_start=dir_s,
                        dir_end=dir_e,
                        footprints=sl_list,
                        is_secret=False,
                        room_a_id=ra.room_id,
                        room_b_id=rb.room_id,
                        connection_type=conn_kind,
                    )
                    ok_dir = _assign_doors_and_stairs(
                        strip, ra, rb, config, rng, edge_ov=edge_ov, edge_warnings=plan.edge_warnings, routed_rooms=routed_rooms
                    )
                    if ok_dir:
                        strips.append(strip)
                        routed_rooms.add(ra.room_id)
                        routed_rooms.add(rb.room_id)
                        for sl in sl_list:
                            for c in sl:
                                corridor_used.add(c)
                            _add_neighbors_4(corridor_halo, sl)
                        for c in sl_list[0]:
                            portal_cells[ra.room_id].add(c)
                        for c in sl_list[-1]:
                            portal_cells[rb.room_id].add(c)
                        _add_neighbors_4(protected_portal_cells, sl_list[0])
                        _add_neighbors_4(protected_portal_cells, sl_list[-1])
                        continue
            elif e.is_loop:
                continue

        # Block ALL room interiors AND 1-cell solid shells (including ra/rb except at their portal entries)
        all_shells: set[tuple[int, int]] = set()
        for sh in room_shell.values():
            all_shells |= sh
        strict_blocked = room_blocked | all_shells | protected_portal_cells

        side_a, side_b = _choose_facing_sides(ra, rb)
        max_w = config.corridor_width // 32
        fit_a = (ra.gy1 - ra.gy0 - 4) if side_a in ("E", "W") else (ra.gx1 - ra.gx0 - 4)
        fit_b = (rb.gy1 - rb.gy0 - 4) if side_b in ("E", "W") else (rb.gx1 - rb.gx0 - 4)
        w_cells = max(2, min(max_w, fit_a, fit_b))
        if w_cells > 2 and w_cells % 2 == 1:
            w_cells -= 1

        if side_a in ("E", "W"):
            t_a = (max(ra.gy0, rb.gy0) + min(ra.gy1, rb.gy1)) // 2
            if min(ra.gy1, rb.gy1) <= max(ra.gy0, rb.gy0):
                t_a = (ra.gy0 + ra.gy1) // 2
            t_b = t_a
        else:
            t_a = (max(ra.gx0, rb.gx0) + min(ra.gx1, rb.gx1)) // 2
            if min(ra.gx1, rb.gx1) <= max(ra.gx0, rb.gx0):
                t_a = (ra.gx0 + ra.gx1) // 2
            t_b = t_a

        forbidden_portals = set(corridor_used) | protected_portal_cells
        for rid_p in (ra.room_id, rb.room_id):
            _add_neighbors_4(forbidden_portals, portal_cells[rid_p])

        other_shells: set[tuple[int, int]] = set()
        for rid, sh in room_shell.items():
            if rid != ra.room_id and rid != rb.room_id:
                other_shells |= sh

        pa = _pick_clear_portal(ra, rb, side_a, w_cells, t_a, forbidden_portals, other_shells | room_blocked)
        pb = _pick_clear_portal(rb, ra, side_b, w_cells, t_b, forbidden_portals, other_shells | room_blocked)
        if pa is None or pb is None:
            if w_cells > 2:
                w_cells = 2
                pa = _pick_clear_portal(ra, rb, side_a, 2, t_a, forbidden_portals, other_shells | room_blocked)
                pb = _pick_clear_portal(rb, ra, side_b, 2, t_b, forbidden_portals, other_shells | room_blocked)
        if pa is None:
            pa = _pick_clear_portal(ra, rb, side_a, w_cells, t_a, forbidden_portals, room_blocked)
        if pb is None:
            pb = _pick_clear_portal(rb, ra, side_b, w_cells, t_b, forbidden_portals, room_blocked)
        if pa is None or pb is None:
            if e.is_loop:
                continue
            anc_a, dir_a, slice_a = _room_side_portal(ra, side_a, w_cells, t_a)
            anc_b, dir_b, slice_b = _room_side_portal(rb, side_b, w_cells, t_b)
        else:
            anc_a, dir_a, slice_a, _sa = pa
            anc_b, dir_b, slice_b, _sb = pb

        half_neg = w_cells // 2
        half_pos = w_cells - 1 - half_neg

        def _portal_exempt(sa_l: list[tuple[int, int]], sb_l: list[tuple[int, int]], da: tuple[int, int], db: tuple[int, int]) -> set[tuple[int, int]]:
            ex = set(sa_l) | set(sb_l)
            for cx, cy in sa_l:
                ex.add((cx + da[0], cy + da[1]))
            for cx, cy in sb_l:
                ex.add((cx + db[0], cy + db[1]))
            return ex

        exempt = _portal_exempt(slice_a, slice_b, dir_a, dir_b)

        # Attempt crisp 45-degree stepped-chamfer diagonal gallery before orthogonal A*
        try_diag = (
            (not e.prefer_lift)
            and (edge_ov is None or edge_ov.lift_mode != "force_lift")
            and (
                e.prefer_diagonal
                or config.layout in ("grand_courtyard", "concentric_citadel", "cross_bridge_fortress", "dense_compound")
                or (config.include_shaped_rooms and rng.random() < 0.45)
            )
        )
        if try_diag:
            diag_res = _try_diagonal_corridor(
                ra, rb, anc_a, anc_b, dir_a, dir_b, slice_a, slice_b,
                w_cells, strict_blocked, corridor_used, exempt, bounds,
                corridor_halo=corridor_halo,
                is_loop=e.is_loop,
            )
            if diag_res is not None:
                d_path, d_slices, d_tris = diag_res
                d_strip = CorridorStrip(
                    edge=e,
                    cells=d_path,
                    width_cells=w_cells,
                    dir_start=dir_a,
                    dir_end=dir_b,
                    footprints=d_slices,
                    is_secret=False,
                    room_a_id=ra.room_id,
                    room_b_id=rb.room_id,
                    connection_type="diagonal",
                    is_diagonal=True,
                    diag_triangles=d_tris,
                )
                ok_diag = _assign_doors_and_stairs(
                    d_strip, ra, rb, config, rng, edge_ov=edge_ov, edge_warnings=plan.edge_warnings, routed_rooms=routed_rooms
                )
                if ok_diag:
                    strips.append(d_strip)
                    routed_rooms.add(ra.room_id)
                    routed_rooms.add(rb.room_id)
                    for sl in d_slices:
                        for c in sl:
                            corridor_used.add(c)
                        _add_neighbors_4(corridor_halo, sl)
                    for pt, _tk, _si in d_tris:
                        corridor_used.add(pt)
                        _add_neighbors_4(corridor_halo, [pt])
                    for c in slice_a:
                        portal_cells[ra.room_id].add(c)
                    for c in slice_b:
                        portal_cells[rb.room_id].add(c)
                    _add_neighbors_4(protected_portal_cells, slice_a)
                    _add_neighbors_4(protected_portal_cells, slice_b)
                    continue

        path = _astar_corridor(
            anc_a, anc_b, dir_a, dir_b, half_neg, half_pos,
            strict_blocked, corridor_used, corridor_halo, bounds,
            allow_cells=exempt, use_halo_block=True, max_expansions=8000,
        )
        if path is None and w_cells > 2:
            w_cells = 2
            half_neg, half_pos = 1, 0
            pa2 = _pick_clear_portal(ra, rb, side_a, 2, t_a, forbidden_portals, other_shells | room_blocked)
            pb2 = _pick_clear_portal(rb, ra, side_b, 2, t_b, forbidden_portals, other_shells | room_blocked)
            if pa2 is not None and pb2 is not None:
                anc_a, dir_a, slice_a, _sa = pa2
                anc_b, dir_b, slice_b, _sb = pb2
            else:
                anc_a, dir_a, slice_a = _room_side_portal(ra, side_a, 2, t_a)
                anc_b, dir_b, slice_b = _room_side_portal(rb, side_b, 2, t_b)
            exempt = _portal_exempt(slice_a, slice_b, dir_a, dir_b)
            path = _astar_corridor(
                anc_a, anc_b, dir_a, dir_b, 1, 0,
                strict_blocked, corridor_used, corridor_halo, bounds,
                allow_cells=exempt, use_halo_block=True, max_expansions=12000,
            )
        if path is None:
            if e.is_loop:
                continue
            # Pass 3 (MST only): keep 1-cell solid wall from unrelated rooms AND existing corridors
            path = _astar_corridor(
                anc_a, anc_b, dir_a, dir_b, half_neg, half_pos,
                other_shells | room_blocked | protected_portal_cells, corridor_used, corridor_halo, bounds,
                allow_cells=exempt, use_halo_block=True, max_expansions=16000,
            )
            if path is None:
                # Pass 4 (MST fallback): relax corridor halo with high soft penalties, keeping shells blocked
                path = _astar_corridor(
                    anc_a, anc_b, dir_a, dir_b, half_neg, half_pos,
                    other_shells | room_blocked | protected_portal_cells, corridor_used, corridor_halo, bounds,
                    allow_cells=exempt, use_halo_block=False, max_expansions=12000,
                )
            if path is None:
                # Pass 5 (last resort): 1-cell clearance keeping unrelated room interiors & portals blocked
                path = _astar_corridor(
                    anc_a, anc_b, dir_a, dir_b, 0, 0,
                    room_blocked | protected_portal_cells, corridor_used, corridor_halo, bounds,
                    allow_cells=exempt, use_halo_block=False, max_expansions=12000,
                )
            if path is None:
                continue

        if e.is_loop and len(path) > 16:
            continue

        slices = _build_slices_from_path(path, slice_a, slice_b, w_cells, dir_a, dir_b)
        strip = CorridorStrip(
            edge=e,
            cells=path,
            width_cells=w_cells,
            dir_start=dir_a,
            dir_end=dir_b,
            footprints=slices,
            is_secret=False,
            room_a_id=ra.room_id,
            room_b_id=rb.room_id,
        )
        edge_ov = e_ov_map.get(canonical_edge_key(ra.room_id, rb.room_id)) if e_ov_map else None
        ok_bridge = _assign_doors_and_stairs(
            strip, ra, rb, config, rng, edge_ov=edge_ov, edge_warnings=plan.edge_warnings, routed_rooms=routed_rooms
        )
        if not ok_bridge:
            continue
        strips.append(strip)
        routed_rooms.add(ra.room_id)
        routed_rooms.add(rb.room_id)
        for sl in slices:
            for c in sl:
                corridor_used.add(c)
            _add_neighbors_4(corridor_halo, sl)
        for c in slice_a:
            portal_cells[ra.room_id].add(c)
        for c in slice_b:
            portal_cells[rb.room_id].add(c)
        _add_neighbors_4(protected_portal_cells, slice_a)
        _add_neighbors_4(protected_portal_cells, slice_b)

    # Optional lookout windows between close aligned non-secret rooms (including 1-cell shared walls!)
    windows: list[WindowStrip] = []
    if config.include_windows and config.room_detail in ("balanced", "rich"):
        max_windows = 4 if config.room_detail == "balanced" else 8
        non_secrets = [r for r in plan.rooms if r.role != "secret"]
        win_pairs: list[tuple[int, int, RoomMeta, RoomMeta]] = []
        for i in range(len(non_secrets)):
            ra = non_secrets[i]
            for j in range(i + 1, len(non_secrets)):
                rb = non_secrets[j]
                if abs(ra.floor_h - rb.floor_h) > 32:
                    continue
                prio = 0
                if ra.zone != rb.zone:
                    prio += 2
                if ra.is_outdoor or rb.is_outdoor:
                    prio += 2
                g_info = direct_shared_wall_gap(ra, rb, max_gap=6, min_overlap=6)
                if g_info is not None:
                    win_pairs.append((-prio, g_info[2], ra, rb))
        win_pairs.sort(key=lambda t: (t[0], t[1], t[2].room_id, t[3].room_id))

        all_portals: set[tuple[int, int]] = set()
        for pset in portal_cells.values():
            all_portals |= pset

        for _prio, _g, ra, rb in win_pairs:
            if len(windows) >= max_windows:
                break
            win_cells: list[tuple[int, int]] | None = None
            # Check horizontal gap
            y_lo = max(ra.gy0, rb.gy0) + 2
            y_hi = min(ra.gy1, rb.gy1) - 2
            if y_hi - y_lo >= 2:
                gap_x = rb.gx0 - ra.gx1 if rb.gx0 > ra.gx1 else ra.gx0 - rb.gx1
                if 1 <= gap_x <= 6:
                    x_start = ra.gx1 if rb.gx0 > ra.gx1 else rb.gx1
                    x_end = rb.gx0 if rb.gx0 > ra.gx1 else ra.gx0
                    mid_y = (y_lo + y_hi - 2) // 2
                    for sy in sorted(range(y_lo, y_hi - 1), key=lambda y: abs(y - mid_y)):
                        cand = [(gx, gy) for gx in range(x_start, x_end) for gy in (sy, sy + 1)]
                        if any(c in room_blocked or c in corridor_used for c in cand):
                            continue
                        if any(abs(cx - px) <= 2 and abs(cy - py) <= 2 for cx, cy in cand for px, py in all_portals):
                            continue
                        win_cells = cand
                        break
            if win_cells is None:
                x_lo = max(ra.gx0, rb.gx0) + 2
                x_hi = min(ra.gx1, rb.gx1) - 2
                if x_hi - x_lo >= 2:
                    gap_y = rb.gy0 - ra.gy1 if rb.gy0 > ra.gy1 else ra.gy0 - rb.gy1
                    if 1 <= gap_y <= 6:
                        y_start = ra.gy1 if rb.gy0 > ra.gy1 else rb.gy1
                        y_end = rb.gy0 if rb.gy0 > ra.gy1 else ra.gy0
                        mid_x = (x_lo + x_hi - 2) // 2
                        for sx in sorted(range(x_lo, x_hi - 1), key=lambda x: abs(x - mid_x)):
                            cand = [(gx, gy) for gy in range(y_start, y_end) for gx in (sx, sx + 1)]
                            if any(c in room_blocked or c in corridor_used for c in cand):
                                continue
                            if any(abs(cx - px) <= 2 and abs(cy - py) <= 2 for cx, cy in cand for px, py in all_portals):
                                continue
                            win_cells = cand
                            break
            if win_cells is None:
                continue
            fl = max(ra.floor_h, rb.floor_h) + 40
            cl = min(ra.ceil_h, rb.ceil_h) - 24
            if cl - fl < 32:
                continue
            windows.append(WindowStrip(ra.room_id, rb.room_id, win_cells, fl, cl))
            for c in win_cells:
                corridor_used.add(c)

    return strips, windows
