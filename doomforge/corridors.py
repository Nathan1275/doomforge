"""Corridor routing, door insertion, staircases, elevation assignment, and lookout windows."""

from __future__ import annotations

import heapq
import random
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


@dataclass
class WindowStrip:
    room_a_id: int
    room_b_id: int
    cells: list[tuple[int, int]]
    floor_h: int
    ceil_h: int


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
            min_cd = 224 if (r.role == "boss_arena" or r.is_boss_arena) else (192 if r.role in ("spiral_tower", "overlook_hall") else 128)
            r.ceil_h = r.floor_h + max(ov.ceil_delta, min_cd)
            locked_ceil_ids.add(r.room_id)
        elif r.is_outdoor:
            r.ceil_h = r.floor_h + 256
        elif r.role == "boss_arena" or r.is_boss_arena:
            r.ceil_h = r.floor_h + 224
        elif r.role in ("arena", "hub", "tiered_arena", "overlook_hall"):
            r.ceil_h = r.floor_h + rng.choice((192, 224))
        elif r.role == "spiral_tower":
            r.ceil_h = r.floor_h + rng.choice((192, 224))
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

    # Encourage dramatic height deltas on edges marked prefer_lift (or explicitly forced to lift)
    if (config.include_lifts and config.verticality != "flat") or forced_lift_keys:
        lift_target = 64 if config.verticality in ("flat", "low", "medium") else 96
        for e in plan.edges:
            if e.is_secret:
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
        if e.is_secret:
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

    # Clamp adjacent floor deltas so stairs always fit (<= 64) and lifts fit (<= 96, or <= 160 if locked)
    for _ in range(4):
        for e in plan.edges:
            if e.is_secret:
                continue
            ek = canonical_edge_key(e.a, e.b)
            is_forced_lift = ek in forced_lift_keys
            is_forced_stairs = ek in forced_stairs_keys
            ra = rooms_by_id[e.a]
            rb = rooms_by_id[e.b]
            involves_locked = (ra.room_id in locked_floor_ids or rb.room_id in locked_floor_ids)
            if (not is_forced_stairs) and e.prefer_lift and (is_forced_lift or (config.include_lifts and (config.verticality != "flat" or involves_locked))):
                max_delta = 160 if (involves_locked or is_forced_lift) else 96
            else:
                max_delta = 64
            diff = rb.floor_h - ra.floor_h
            if abs(diff) <= max_delta:
                continue
            shift = ((abs(diff) - max_delta) // 16) * 16
            if rb.room_id not in locked_floor_ids:
                if diff > 0:
                    rb.floor_h -= shift
                    rb.ceil_h -= shift
                else:
                    rb.floor_h += shift
                    rb.ceil_h += shift
            elif ra.room_id not in locked_floor_ids:
                if diff > 0:
                    ra.floor_h += shift
                    ra.ceil_h += shift
                else:
                    ra.floor_h -= shift
                    ra.ceil_h -= shift
            elif not config.include_lifts and not is_forced_lift:
                # Both locked and lifts disabled: clamp rb gently so stairs never break
                if diff > 0:
                    rb.floor_h -= shift
                    rb.ceil_h -= shift
                else:
                    rb.floor_h += shift
                    rb.ceil_h += shift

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
                if use_halo_block and pt in corridor_used:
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
                    pen += 120
                elif pt in corridor_halo:
                    pen += 40
        return pen

    # State: (cx, cy, prev_dx, prev_dy)
    open_heap: list[tuple[int, int, tuple[int, int, int, int]]] = []
    start_state = (first[0], first[1], dir_start[0], dir_start[1])
    heapq.heappush(open_heap, (0, 0, start_state))
    came_from: dict[tuple[int, int, int, int], tuple[int, int, int, int] | None] = {start_state: None}
    g_score: dict[tuple[int, int, int, int], int] = {start_state: 0}

    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    expansions = 0
    max_expansions = 6500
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


def _assign_doors_and_stairs(
    strip: CorridorStrip,
    ra: RoomMeta,
    rb: RoomMeta,
    config: MapConfig,
    rng: random.Random,
    edge_ov: EdgeOverride | None = None,
    edge_warnings: dict[str, str] | None = None,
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
        prob = {"low": 0.25, "medium": 0.55, "high": 0.90}[config.door_frequency]
        if rng.random() < prob:
            if 0 != bar_portal_idx:
                strip.door_indices[0] = None
            if config.door_frequency == "high" and n >= 5 and (n - 1) != bar_portal_idx and rng.random() < 0.55:
                strip.door_indices[n - 1] = None

    diff = rb.floor_h - ra.floor_h
    high_fl = max(ra.floor_h, rb.floor_h)

    def _try_place_lift(min_len: int = 6, allow_single: bool = False) -> bool:
        if strip.is_secret or abs(diff) < 32 or n < min_len or len(strip.cells) != n:
            return False
        straight_pairs: list[int] = []
        for idx in range(2, n - 3):
            if _is_straight_slice(strip.cells, idx) and _is_straight_slice(strip.cells, idx + 1):
                dx1 = strip.cells[idx][0] - strip.cells[idx - 1][0]
                dy1 = strip.cells[idx][1] - strip.cells[idx - 1][1]
                dx2 = strip.cells[idx + 1][0] - strip.cells[idx][0]
                dy2 = strip.cells[idx + 1][1] - strip.cells[idx][1]
                if (dx1, dy1) == (dx2, dy2):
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
                if idx not in strip.door_indices and idx not in strip.bar_indices and _is_straight_slice(strip.cells, idx)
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
    allow_lift = (lift_mode == "force_lift") or (config.include_lifts and lift_mode != "force_stairs")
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
            else:
                safe_delta = (max_walkable // 16) * 16 * (1 if diff > 0 else -1)
                shift = (ra.floor_h + safe_delta) - rb.floor_h
                rb.floor_h += shift
                rb.ceil_h += shift
                diff = rb.floor_h - ra.floor_h
                high_fl = max(ra.floor_h, rb.floor_h)

        if not placed_lift:
            strip.step_heights = _distribute_heights(ra.floor_h, rb.floor_h, movable, n)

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

    ordered_edges = sorted(plan.edges, key=lambda e: (1 if e.is_secret else 0, 1 if e.is_loop else 0))

    for e in ordered_edges:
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
        if pa is None or pb is None:
            anc_a, dir_a, slice_a = _room_side_portal(ra, side_a, w_cells, t_a)
            anc_b, dir_b, slice_b = _room_side_portal(rb, side_b, w_cells, t_b)
            if e.is_loop and any(c in protected_portal_cells for c in slice_a + slice_b):
                continue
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

        path = _astar_corridor(
            anc_a, anc_b, dir_a, dir_b, half_neg, half_pos,
            strict_blocked, corridor_used, corridor_halo, bounds,
            allow_cells=exempt, use_halo_block=True,
        )
        if path is None and w_cells > 2:
            w_cells = 2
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
                allow_cells=exempt, use_halo_block=True,
            )
        if path is None:
            if e.is_loop:
                continue
            # Relax non-door corridor overlap for MST edges, still guarding rooms & existing doors/bars
            path = _astar_corridor(
                anc_a, anc_b, dir_a, dir_b, 0, 0,
                strict_blocked, corridor_used, corridor_halo, bounds,
                allow_cells=exempt, use_halo_block=False,
            )
            if path is None:
                # Absolute fallback keeping unrelated room interiors blocked
                path = _astar_corridor(
                    anc_a, anc_b, dir_a, dir_b, 0, 0,
                    room_blocked | protected_portal_cells, set(), set(), bounds,
                    allow_cells=exempt, use_halo_block=False,
                )
            if path is None:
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
            strip, ra, rb, config, rng, edge_ov=edge_ov, edge_warnings=plan.edge_warnings
        )
        if not ok_bridge:
            continue
        strips.append(strip)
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

    # Optional lookout windows between close aligned non-secret rooms
    windows: list[WindowStrip] = []
    if config.include_windows and config.room_detail in ("balanced", "rich"):
        max_windows = 2 if config.room_detail == "balanced" else 5
        non_secrets = [r for r in plan.rooms if r.role != "secret"]
        for i in range(len(non_secrets)):
            if len(windows) >= max_windows:
                break
            ra = non_secrets[i]
            for j in range(i + 1, len(non_secrets)):
                if len(windows) >= max_windows:
                    break
                rb = non_secrets[j]
                if abs(ra.floor_h - rb.floor_h) > 32:
                    continue
                win_cells: list[tuple[int, int]] | None = None
                # Check horizontal gap
                y_lo = max(ra.gy0, rb.gy0) + 3
                y_hi = min(ra.gy1, rb.gy1) - 3
                if y_hi - y_lo >= 2:
                    gap_x = rb.gx0 - ra.gx1 if rb.gx0 > ra.gx1 else ra.gx0 - rb.gx1
                    if 2 <= gap_x <= 10:
                        mid_y = (y_lo + y_hi - 2) // 2
                        x_start = ra.gx1 if rb.gx0 > ra.gx1 else rb.gx1
                        x_end = rb.gx0 if rb.gx0 > ra.gx1 else ra.gx0
                        cand = [(gx, gy) for gx in range(x_start, x_end) for gy in (mid_y, mid_y + 1)]
                        if all(c not in room_blocked and c not in corridor_used for c in cand):
                            win_cells = cand
                if win_cells is None:
                    # Check vertical gap
                    x_lo = max(ra.gx0, rb.gx0) + 3
                    x_hi = min(ra.gx1, rb.gx1) - 3
                    if x_hi - x_lo >= 2:
                        gap_y = rb.gy0 - ra.gy1 if rb.gy0 > ra.gy1 else ra.gy0 - rb.gy1
                        if 2 <= gap_y <= 10:
                            mid_x = (x_lo + x_hi - 2) // 2
                            y_start = ra.gy1 if rb.gy0 > ra.gy1 else rb.gy1
                            y_end = rb.gy0 if rb.gy0 > ra.gy1 else ra.gy0
                            cand = [(gx, gy) for gy in range(y_start, y_end) for gx in (mid_x, mid_x + 1)]
                            if all(c not in room_blocked and c not in corridor_used for c in cand):
                                win_cells = cand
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
