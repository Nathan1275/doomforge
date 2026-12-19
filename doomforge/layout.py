"""Deterministic macro-layout generator: room placement, MST, progression zones, loops, and secrets."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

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


def _room_center_dist(a: RoomMeta, b: RoomMeta) -> float:
    acx = (a.gx0 + a.gx1) * 0.5
    acy = (a.gy0 + a.gy1) * 0.5
    bcx = (b.gx0 + b.gx1) * 0.5
    bcy = (b.gy0 + b.gy1) * 0.5
    dx = abs(acx - bcx)
    dy = abs(acy - bcy)
    # Slight bonus for aligned cardinal pairs so corridors are cleaner
    align_bonus = 0.0
    x_overlap = min(a.gx1, b.gx1) - max(a.gx0, b.gx0)
    y_overlap = min(a.gy1, b.gy1) - max(a.gy0, b.gy0)
    if x_overlap >= 6 or y_overlap >= 6:
        align_bonus = -5.0
    return dx + dy + align_bonus


def _choose_room_size(rng: random.Random, layout: str, is_first: bool = False) -> tuple[int, int]:
    """Return (width_cells, height_cells) as even integers in 32-unit micro-cells."""
    if layout == "arena_hub":
        if is_first:
            w = rng.choice((20, 22, 24))
            h = rng.choice((20, 22, 24))
        else:
            w = rng.choice((12, 14, 16, 18))
            h = rng.choice((12, 14, 16, 18))
    elif layout == "labyrinth":
        w = rng.choice((10, 12, 14, 16))
        h = rng.choice((10, 12, 14, 16))
    elif layout == "open_courtyard":
        w = rng.choice((16, 18, 20, 22, 24))
        h = rng.choice((16, 18, 20, 22, 24))
    elif layout == "tech_complex":
        w = rng.choice((12, 14, 16, 18, 20))
        h = rng.choice((12, 14, 16, 18))
    else:  # dungeon
        w = rng.choice((10, 12, 14, 16, 18, 20))
        h = rng.choice((10, 12, 14, 16, 18, 20))
    return w, h


def _place_rooms(config: MapConfig, rng: random.Random) -> list[RoomMeta]:
    target = SIZE_ROOM_COUNTS[config.size]
    # Minimum gap between non-secret rooms in 32-unit micro-cells.
    # 8 cells (256 units) guarantees flat doors + up to 4 stair steps cleanly.
    min_gap = 8
    if config.corridor_width >= 192:
        min_gap = 10

    rooms: list[RoomMeta] = []

    def can_place(gx0: int, gy0: int, gx1: int, gy1: int, gap: int = min_gap) -> bool:
        # Keep well inside Doom's safe world coordinates (-12000..+12000 -> -375..+375 cells)
        if gx0 < -280 or gy0 < -280 or gx1 > 280 or gy1 > 280:
            return False
        for r in rooms:
            if _rooms_overlap(gx0, gy0, gx1, gy1, r.gx0, r.gy0, r.gx1, r.gy1, gap):
                return False
        return True

    # Place initial room centered at (0, 0)
    w0, h0 = _choose_room_size(rng, config.layout, is_first=True)
    # Keep even alignment (64-unit macro grid)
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
    max_attempts = target * 120

    while len(rooms) < target and attempts < max_attempts:
        attempts += 1
        if config.layout == "arena_hub" and len(rooms) <= 4:
            parent = rooms[0]
        elif config.layout == "arena_hub":
            parent = rng.choice(rooms[: min(len(rooms), max(2, len(rooms) // 2 + 1))])
        elif config.layout == "labyrinth":
            parent = rooms[-1] if rng.random() < 0.55 else rng.choice(rooms)
        elif config.layout == "open_courtyard":
            parent = rng.choice(rooms)
        else:
            # Prefer recent frontier rooms with occasional branching
            parent = rng.choice(rooms[max(0, len(rooms) - 4) :]) if rng.random() < 0.65 else rng.choice(rooms)

        w, h = _choose_room_size(rng, config.layout)
        dx, dy = rng.choice(dirs)

        if config.layout == "tech_complex":
            gap = rng.choice((min_gap, min_gap + 2))
        elif config.layout == "open_courtyard":
            gap = rng.choice((min_gap, min_gap + 2, min_gap + 4))
        elif config.layout == "labyrinth":
            gap = rng.choice((min_gap, min_gap + 2, min_gap + 4))
        else:
            gap = rng.choice((min_gap, min_gap + 2, min_gap + 4))

        # Slight alignment jitter (even integer offsets keep 64-unit alignment)
        if dx != 0:
            nx0 = parent.gx1 + gap if dx > 0 else parent.gx0 - gap - w
            jitter = rng.choice((-2, 0, 0, 2)) if config.layout != "arena_hub" else 0
            ny0 = ((parent.gy0 + parent.gy1 - h) // 2 + jitter) & ~1
        else:
            ny0 = parent.gy1 + gap if dy > 0 else parent.gy0 - gap - h
            jitter = rng.choice((-2, 0, 0, 2)) if config.layout != "arena_hub" else 0
            nx0 = ((parent.gx0 + parent.gx1 - w) // 2 + jitter) & ~1

        if can_place(nx0, ny0, nx0 + w, ny0 + h, min_gap):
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

    # Guarantee at least a tiny fallback count even in tight seeds
    while len(rooms) < min(target, 4):
        parent = rooms[-1]
        w, h = 12, 12
        nx0 = parent.gx1 + min_gap
        ny0 = parent.gy0
        if can_place(nx0, ny0, nx0 + w, ny0 + h, min_gap):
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
        else:
            break

    return rooms


def _build_mst(rooms: list[RoomMeta], rng: random.Random) -> list[LayoutEdge]:
    n = len(rooms)
    if n <= 1:
        return []
    visited = {0}
    edges: list[LayoutEdge] = []
    while len(visited) < n:
        best_pair: tuple[int, int] | None = None
        best_cost = float("inf")
        for u in visited:
            for v in range(n):
                if v in visited:
                    continue
                d = _room_center_dist(rooms[u], rooms[v]) + rng.uniform(0.0, 2.5)
                if d < best_cost:
                    best_cost = d
                    best_pair = (u, v)
        assert best_pair is not None
        u, v = best_pair
        visited.add(v)
        edges.append(LayoutEdge(a=u, b=v, is_mst=True))
    return edges


def _tree_adj(n: int, edges: list[LayoutEdge]) -> list[list[int]]:
    adj: list[list[int]] = [[] for _ in range(n)]
    for e in edges:
        if not e.is_secret:
            adj[e.a].append(e.b)
            adj[e.b].append(e.a)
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
) -> tuple[int, int, dict[str, int], int]:
    """Select start/exit rooms and partition MST into K+1 single-bridge progression zones."""
    n = len(rooms)
    adj = _tree_adj(n, mst_edges)

    if config.layout == "arena_hub":
        # Start in an outer room or keep hub central in zone 0; pick farthest room as exit
        start_id, _ = _farthest_node(adj, 0)
        exit_id, spine = _farthest_node(adj, start_id)
    else:
        # Diameter endpoints make great Start and Exit rooms
        end_a, _ = _farthest_node(adj, 0)
        exit_id, spine = _farthest_node(adj, end_a)
        start_id = end_a

    # Keep effective key count <= number of spine edges and room count - 2
    eff_keys = min(config.key_count, max(0, len(spine) - 1), max(0, n - 2))
    if eff_keys == 0:
        for r in rooms:
            r.zone = 0
        return start_id, exit_id, {}, 0

    # Pick K evenly-spaced bridge edges along the spine from start to exit
    spine_edge_count = len(spine) - 1
    chosen_indices: list[int] = []
    for k in range(eff_keys):
        idx = int(round((k + 1) * spine_edge_count / (eff_keys + 1)))
        idx = max(0, min(spine_edge_count - 1, idx))
        if chosen_indices and idx <= chosen_indices[-1]:
            idx = chosen_indices[-1] + 1
        if idx >= spine_edge_count:
            break
        chosen_indices.append(idx)

    # Re-adjust backwards if bumped past end
    eff_keys = len(chosen_indices)
    edge_lookup: dict[tuple[int, int], LayoutEdge] = {}
    for e in mst_edges:
        edge_lookup[(e.a, e.b)] = e
        edge_lookup[(e.b, e.a)] = e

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
    # Prefer side/leaf rooms away from start & exit for engaging exploration!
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
        # Rank: prefer off-spine leaves, then off-spine, then farthest from bridge
        candidates.sort(
            key=lambda r: (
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
    if not config.include_switch_bars or len(rooms) < 6:
        return switch_bar_rooms

    target_bars = 2 if config.size in ("large", "huge") and len(rooms) >= 14 else 1
    rooms_by_id = {r.room_id: r for r in rooms}
    adj = _tree_adj(len(rooms), mst_edges)
    spine = set(_bfs_path(adj, start_id, exit_id))
    key_room_ids = set(keys_placed.values())

    candidates = [
        e for e in mst_edges
        if e.key_color is None and not e.is_secret and e.switch_bar_id is None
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
    """Mark 1-3 unlocked/non-secret MST edges to prefer dramatic corridor lifts."""
    if not config.include_lifts or config.verticality == "flat":
        return
    eligible = [e for e in mst_edges if not e.is_secret]
    rng.shuffle(eligible)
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
) -> None:
    if config.loop_factor <= 0.0:
        return
    sub_zones = _compute_subzones(rooms, edges)
    existing = {frozenset((e.a, e.b)) for e in edges}
    candidates: list[tuple[float, int, int]] = []
    n = len(rooms)
    for i in range(n):
        for j in range(i + 1, n):
            if sub_zones[rooms[i].room_id] != sub_zones[rooms[j].room_id]:
                continue  # NEVER bypass a key lock OR switch-bar gate!
            if frozenset((i, j)) in existing:
                continue
            d = _room_center_dist(rooms[i], rooms[j])
            if d <= 48.0:
                candidates.append((d, i, j))
    candidates.sort()
    max_loops = max(0, int(round(len(candidates) * config.loop_factor * 0.6)))
    # Cap loops so layout remains clean and readable
    max_loops = min(max_loops, max(1, n // 3))
    added = 0
    for d, i, j in candidates:
        if added >= max_loops:
            break
        if rng.random() < max(0.35, config.loop_factor):
            edges.append(LayoutEdge(a=i, b=j, is_mst=False, is_loop=True))
            existing.add(frozenset((i, j)))
            added += 1


def _assign_room_roles(
    rooms: list[RoomMeta],
    start_id: int,
    exit_id: int,
    keys_placed: dict[str, int],
    max_zone: int,
    config: MapConfig,
    rng: random.Random,
    map_index: int = 0,
) -> None:
    key_rooms = set(keys_placed.values())
    setpiece_count = 0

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
        else:
            # Pick varied architectural archetypes based on flags & size
            options: list[str] = ["standard", "standard"]
            setpiece_opts: list[str] = []
            if config.include_pillars and r.width_cells >= 12 and r.height_cells >= 12:
                options.append("pillar_hall")
            if config.include_octagons and r.width_cells >= 12 and r.height_cells >= 12:
                options.append("octagon")
            if config.include_hazards and r.width_cells >= 14 and r.height_cells >= 14:
                options.append("hazard_chamber")
            if config.include_outdoor and r.width_cells >= 14 and r.height_cells >= 14:
                options.append("courtyard")
                if config.layout == "open_courtyard":
                    options.extend(["courtyard", "courtyard"])
            if r.width_cells >= 16 and r.height_cells >= 16:
                options.append("arena")
            if config.include_setpieces:
                if r.width_cells >= 16 and r.height_cells >= 16:
                    setpiece_opts.append("tiered_arena")
                if r.width_cells >= 14 and r.height_cells >= 14:
                    setpiece_opts.append("spiral_tower")
                    setpiece_opts.append("overlook_hall")
                if config.include_hazards and r.width_cells >= 14 and r.height_cells >= 14:
                    setpiece_opts.append("nukage_bridge")
                if r.width_cells >= 12 and r.height_cells >= 12:
                    setpiece_opts.append("computer_lab")
                if (
                    config.include_boss_arena
                    and r.zone == max_zone
                    and r.width_cells >= 16
                    and r.height_cells >= 16
                ):
                    setpiece_opts.append("boss_arena")
                options.extend(setpiece_opts)
            # Bias slightly toward setpieces if none placed yet on small+ maps
            if setpiece_opts and setpiece_count == 0 and config.size != "tiny":
                r.role = rng.choice(setpiece_opts)
            else:
                r.role = rng.choice(options)

            if r.role == "computer_lab":
                if r.theme_name in ("techbase", "industrial"):
                    r.name = "Control Room"
                elif r.theme_name == "fortress":
                    r.name = "Reliquary"
                else:
                    r.name = "Blood Sanctum"
            elif r.role == "nukage_bridge":
                r.name = "Hazard Bridge" if r.theme_name != "techbase" else "Nukage Bridge"
            elif r.role == "overlook_hall":
                r.name = "Overlook Hall"
            elif r.role == "boss_arena":
                r.name = "Boss Arena"
                r.is_boss_arena = True
            else:
                r.name = r.role.replace("_", " ").title()

            if r.role in ("tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab", "overlook_hall", "boss_arena"):
                setpiece_count += 1

        # Apply feature flags
        if r.role == "courtyard":
            r.is_outdoor = True
            r.has_pillars = config.include_pillars and rng.random() < 0.45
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
            if r.role == "courtyard":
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

        if ov.is_outdoor is not None and r.role not in ("secret", "spiral_tower"):
            r.is_outdoor = bool(ov.is_outdoor)
        if ov.has_pillars is not None and not r.is_boss_arena and r.role not in ("secret", "spiral_tower", "nukage_bridge", "overlook_hall", "boss_arena"):
            r.has_pillars = bool(ov.has_pillars)
        if ov.is_octagon is not None and not r.is_boss_arena and r.role not in ("secret", "spiral_tower", "nukage_bridge", "computer_lab", "overlook_hall", "boss_arena"):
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
        if e.is_secret:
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


def generate_layout(
    config: MapConfig,
    rng: random.Random,
    detail_rng: random.Random | None = None,
    room_overrides: dict[int, RoomOverride] | None = None,
    edge_overrides: dict[str, EdgeOverride] | None = None,
    map_index: int = 0,
) -> LayoutPlan:
    """Build complete room layout plan with guaranteed key-lock and switch-bar solvability."""
    d_rng = detail_rng if detail_rng is not None else rng
    r_ov = room_overrides if room_overrides is not None else config.room_overrides
    e_ov = edge_overrides if edge_overrides is not None else config.edge_overrides
    edge_warnings: dict[str, str] = {}

    rooms = _place_rooms(config, rng)
    mst_edges = _build_mst(rooms, rng)
    start_id, exit_id, keys_placed, max_zone = _assign_start_exit_and_zones(
        rooms, mst_edges, config, rng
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
    _add_same_zone_loops(rooms, edges, config, rng)
    if e_ov:
        loop_edges = [e for e in edges if e.is_loop]
        if loop_edges:
            _apply_edge_overrides_layout(
                rooms, loop_edges, edges, start_id, exit_id, keys_placed, switch_bar_rooms, e_ov, edge_warnings
            )
    _assign_room_roles(rooms, start_id, exit_id, keys_placed, max_zone, config, d_rng, map_index=map_index)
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
    )
    if not verify_solvability(plan):
        raise RuntimeError("Generated layout failed BFS solvability check.")
    return plan
