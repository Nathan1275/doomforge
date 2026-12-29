"""Entity population: starts, keys, progressive weapons, monsters, balanced ammo/health, barrels, and decor."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

from .config import DIFFICULTY_CURVE, MapConfig
from .geometry import BuiltGeometry
from .layout import LayoutPlan
from .map_data import (
    MICRO_CELL,
    MTF_AMBUSH,
    MTF_EASY,
    MTF_HARD,
    MTF_MEDIUM,
    MTF_MULTIPLAYER,
    RoomMeta,
    Thing,
)
from .things_catalog import (
    DOOM2_ONLY_IDS,
    THEME_DECORATIONS,
    get_key_thing_id,
    get_monster_pool,
    get_progressive_monster_pool,
    get_thing_def,
)


@dataclass
class PlacementTracker:
    placed: list[tuple[int, int, int]]  # (x, y, radius)
    geom: BuiltGeometry

    def is_clear(self, x: int, y: int, radius: int, *, allow_hazard: bool = False, allow_door: bool = False) -> bool:
        gx = x // MICRO_CELL
        gy = y // MICRO_CELL
        # Check footprint cells around (x, y)
        pad = radius + 4
        gx_min = (x - pad) // MICRO_CELL
        gx_max = (x + pad) // MICRO_CELL
        gy_min = (y - pad) // MICRO_CELL
        gy_max = (y + pad) // MICRO_CELL
        for cx in range(gx_min, gx_max + 1):
            for cy in range(gy_min, gy_max + 1):
                entry = self.geom.cells.get((cx, cy))
                if entry is None or entry[0] != "full":
                    return False
                sid = entry[-1]
                sec = self.geom.sectors[sid]
                if not allow_door and sec.role in (
                    "door", "trap_door", "lowering_wall", "trap_closet", "lift", "bar",
                    "remote_door", "remote_vault", "secret_exit",
                    "bridge", "crusher", "crusher_trig", "tripwire",
                    "teleporter", "console", "archway", "foyer", "corridor", "stair",
                    "monster_cage", "wall_console", "liquid_fall",
                    "tp_wave_barrier", "tp_wave_line", "tp_wave_closet", "tp_wave_trigger",
                    "udmf_water_basin",
                ):
                    return False
                if sec.role == "window":
                    return False
                if not allow_hazard and sec.role == "hazard":
                    return False
        # Verify center cell exists and has enough headroom for typical things
        center = self.geom.cells.get((gx, gy))
        if center is None:
            return False
        sec_c = self.geom.sectors[center[-1]]
        if sec_c.ceil_h - sec_c.floor_h < 64:
            return False
        # Verify clearance against already placed things using Doom's square AABB collision
        for px, py, pr in self.placed:
            min_sep = radius + pr + 8
            if abs(x - px) < min_sep and abs(y - py) < min_sep:
                return False
        return True

    def register(self, x: int, y: int, radius: int) -> None:
        self.placed.append((x, y, radius))


def _angle_deg(from_pt: tuple[int, int], to_pt: tuple[int, int]) -> int:
    deg = math.degrees(math.atan2(to_pt[1] - from_pt[1], to_pt[0] - from_pt[0]))
    # Snap cleanly to nearest 45 degrees (classic Doom style)
    return int(round(deg / 45.0) * 45) % 360


def _random_spot_in_room(
    room: RoomMeta,
    tracker: PlacementTracker,
    radius: int,
    rng: random.Random,
    *,
    attempts: int = 32,
    avoid_center_radius: int = 0,
    prefer_edge: bool = False,
) -> tuple[int, int] | None:
    margin = max(MICRO_CELL + radius, 48)
    x_lo = room.x0 + margin
    x_hi = room.x1 - margin
    y_lo = room.y0 + margin
    y_hi = room.y1 - margin
    if x_hi <= x_lo or y_hi <= y_lo:
        return None
    rcx, rcy = room.cx, room.cy

    for _ in range(attempts):
        if prefer_edge:
            side = rng.choice((0, 1, 2, 3))
            band = 64
            if side == 0:
                x = rng.randint(x_lo, min(x_hi, x_lo + band))
                y = rng.randint(y_lo, y_hi)
            elif side == 1:
                x = rng.randint(max(x_lo, x_hi - band), x_hi)
                y = rng.randint(y_lo, y_hi)
            elif side == 2:
                x = rng.randint(x_lo, x_hi)
                y = rng.randint(y_lo, min(y_hi, y_lo + band))
            else:
                x = rng.randint(x_lo, x_hi)
                y = rng.randint(max(y_lo, y_hi - band), y_hi)
        else:
            x = rng.randint(x_lo, x_hi)
            y = rng.randint(y_lo, y_hi)

        if avoid_center_radius > 0:
            if (x - rcx) ** 2 + (y - rcy) ** 2 < avoid_center_radius ** 2:
                continue

        if tracker.is_clear(x, y, radius):
            return (x, y)
    return None


def _place_starts(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
) -> tuple[int, int]:
    start_room = next(r for r in plan.rooms if r.room_id == plan.start_room_id)
    # Face toward start room's doorway (or room center if multiple)
    portals = geom.portal_cells_by_room.get(start_room.room_id, set())
    if portals:
        px = int(sum((c[0] + 0.5) * MICRO_CELL for c in portals) / len(portals))
        py = int(sum((c[1] + 0.5) * MICRO_CELL for c in portals) / len(portals))
        target = (px, py)
    else:
        target = (start_room.cx + 64, start_room.cy)

    p1_pos = (start_room.cx, start_room.cy)
    if not tracker.is_clear(p1_pos[0], p1_pos[1], 24):
        for off in ((0, 0), (32, 0), (-32, 0), (0, 32), (0, -32), (64, 0), (-64, 0)):
            cand = (start_room.cx + off[0], start_room.cy + off[1])
            if tracker.is_clear(cand[0], cand[1], 20):
                p1_pos = cand
                break
    p1_ang = _angle_deg(p1_pos, target)
    things.append(Thing(p1_pos[0], p1_pos[1], p1_ang, 1, MTF_EASY | MTF_MEDIUM | MTF_HARD))
    tracker.register(p1_pos[0], p1_pos[1], 24)

    if config.include_coop_starts or config.game_mode == "coop":
        offsets = [(-48, -48), (48, -48), (-48, 48), (48, 48), (0, -64), (0, 64), (-64, 0), (64, 0)]
        coop_idx = 0
        for ox, oy in offsets:
            if coop_idx >= 3:
                break
            cx, cy = p1_pos[0] + ox, p1_pos[1] + oy
            if tracker.is_clear(cx, cy, 20):
                things.append(
                    Thing(cx, cy, p1_ang, 2 + coop_idx, MTF_EASY | MTF_MEDIUM | MTF_HARD)
                )
                tracker.register(cx, cy, 20)
                coop_idx += 1
        if coop_idx < 3:
            for wx in range(start_room.x0 + 48, start_room.x1 - 47, 32):
                for wy in range(start_room.y0 + 48, start_room.y1 - 47, 32):
                    if coop_idx >= 3:
                        break
                    if tracker.is_clear(wx, wy, 18):
                        things.append(
                            Thing(wx, wy, p1_ang, 2 + coop_idx, MTF_EASY | MTF_MEDIUM | MTF_HARD)
                        )
                        tracker.register(wx, wy, 18)
                        coop_idx += 1
                if coop_idx >= 3:
                    break

    if config.game_mode == "deathmatch":
        dm_target = 12 if config.size in ("large", "huge") else 10
        dm_cands: list[tuple[int, int, int, int]] = []  # (x, y, ang, room_id)
        for r in plan.rooms:
            if r.role == "secret":
                continue
            r_portals = geom.portal_cells_by_room.get(r.room_id, set())
            if r_portals:
                pt_x = int(sum((c[0] + 0.5) * MICRO_CELL for c in r_portals) / len(r_portals))
                pt_y = int(sum((c[1] + 0.5) * MICRO_CELL for c in r_portals) / len(r_portals))
            else:
                pt_x, pt_y = r.cx, r.cy
            # Sample center and corner quadrant anchor spots inside room
            if r.width_cells >= 14 and r.height_cells >= 14:
                dx = max(96, (r.x1 - r.x0) // 4)
                dy = max(96, (r.y1 - r.y0) // 4)
                spots = [(r.cx - dx, r.cy - dy), (r.cx + dx, r.cy + dy), (r.cx - dx, r.cy + dy), (r.cx + dx, r.cy - dy), (r.cx, r.cy)]
            else:
                spots = [(r.cx, r.cy), (r.x0 + 64, r.y0 + 64), (r.x1 - 64, r.y1 - 64)]
            for sx, sy in spots:
                dm_cands.append((sx, sy, _angle_deg((sx, sy), (pt_x, pt_y)), r.room_id))

        chosen_dm: list[tuple[int, int]] = []
        room_dm_cnt: dict[int, int] = {}
        while len(chosen_dm) < dm_target:
            best_pt: tuple[int, int, int, int] | None = None
            best_score = -1.0
            for sx, sy, ang, rid in dm_cands:
                if room_dm_cnt.get(rid, 0) >= 2:
                    continue
                if not tracker.is_clear(sx, sy, 20):
                    continue
                min_d = min((math.hypot(sx - cx, sy - cy) for cx, cy in chosen_dm), default=9999.0)
                if chosen_dm and min_d < 288.0:
                    continue
                score = min_d - room_dm_cnt.get(rid, 0) * 400.0
                if score > best_score:
                    best_score = score
                    best_pt = (sx, sy, ang, rid)
            if best_pt is None:
                break
            sx, sy, ang, rid = best_pt
            things.append(Thing(sx, sy, ang, 11, MTF_EASY | MTF_MEDIUM | MTF_HARD | MTF_MULTIPLAYER))
            tracker.register(sx, sy, 20)
            chosen_dm.append((sx, sy))
            room_dm_cnt[rid] = room_dm_cnt.get(rid, 0) + 1
    elif config.include_dm_starts:
        dm_candidates = [r for r in plan.rooms if r.role != "secret"]
        dm_placed = 0
        for r in dm_candidates:
            if dm_placed >= 6:
                break
            pos = (r.cx, r.cy)
            if not tracker.is_clear(pos[0], pos[1], 20):
                continue
            things.append(
                Thing(pos[0], pos[1], 0, 11, MTF_EASY | MTF_MEDIUM | MTF_HARD | MTF_MULTIPLAYER)
            )
            tracker.register(pos[0], pos[1], 20)
            dm_placed += 1

    return p1_pos


def _place_keys(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    tracker: PlacementTracker,
    things: list[Thing],
) -> None:
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    for color, rid in plan.keys_placed.items():
        r = rooms_by_id[rid]
        type_id = get_key_thing_id(color, r.theme_name)
        pos = geom.pedestal_positions.get(rid, (r.cx, r.cy))
        if not tracker.is_clear(pos[0], pos[1], 18):
            pos = (r.cx, r.cy)
        things.append(Thing(pos[0], pos[1], 0, type_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
        tracker.register(pos[0], pos[1], 24)


def _place_nearby_ammo(
    room: RoomMeta,
    anchor: tuple[int, int],
    ammo_type_ids: tuple[int, ...],
    count: int,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> int:
    """Romero rule: place matching ammo right beside a newly introduced weapon."""
    placed = 0
    offsets = [
        (64, 0), (-64, 0), (0, 64), (0, -64),
        (64, 64), (-64, 64), (64, -64), (-64, -64),
        (96, 0), (-96, 0), (0, 96), (0, -96),
        (96, 48), (-96, 48), (48, 96), (-48, -96),
    ]
    rng.shuffle(offsets)
    for ox, oy in offsets:
        if placed >= count:
            break
        px, py = anchor[0] + ox, anchor[1] + oy
        if not (room.x0 + 40 <= px <= room.x1 - 40 and room.y0 + 40 <= py <= room.y1 - 40):
            continue
        if tracker.is_clear(px, py, 18):
            aid = ammo_type_ids[placed % len(ammo_type_ids)]
            things.append(Thing(px, py, 0, aid, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(px, py, 18)
            placed += 1
    return placed


def _place_weapons_and_secrets(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> tuple[dict[int, int], dict[int, float], list[int], dict[int, int]]:
    """Place weapons at intentional progression milestones with immediate matching ammo and scaled secret rewards.

    Returns (main_weapon_min_zone, weapon_min_progress, all_placed_weapons, ammo_already_placed_by_zone).
    """
    is_d2 = config.game == "doom2"
    main_weapon_min_zone: dict[int, int] = {}
    weapon_min_progress: dict[int, float] = {}
    placed_weapons: list[int] = []
    bonus_ammo_by_zone: dict[int, int] = {}

    weapon_ammo_pairs: dict[int, tuple[tuple[int, ...], tuple[int, ...]]] = {
        2001: ((2008,), (240,)),            # Shotgun -> Shells
        82: ((2049, 2008), (1200, 240)),    # SSG -> Box of Shells + Shells
        2002: ((2048, 2007), (500, 100)),   # Chaingun -> Box of Bullets + Clip
        2003: ((2046, 2010), (900, 180)),   # Rocket Launcher -> Box of Rockets + Rocket
        2004: ((2047, 17), (360, 1800)),    # Plasma -> Cell + Cell Pack
        2006: ((17,), (1800,)),             # BFG -> Cell Pack
    }

    # Always give a Shotgun (2001) + Shells in the Start room
    start_room = next(r for r in plan.rooms if r.room_id == plan.start_room_id)
    sg_pos = _random_spot_in_room(start_room, tracker, 20, rng)
    if sg_pos:
        things.append(Thing(sg_pos[0], sg_pos[1], 0, 2001, MTF_EASY | MTF_MEDIUM | MTF_HARD))
        tracker.register(sg_pos[0], sg_pos[1], 20)
        placed_weapons.append(2001)
        main_weapon_min_zone[2001] = start_room.zone
        weapon_min_progress[2001] = 0.0
        n_sh = _place_nearby_ammo(start_room, sg_pos, (2008,), 1, tracker, things, rng)
        if n_sh:
            bonus_ammo_by_zone[start_room.zone] = bonus_ammo_by_zone.get(start_room.zone, 0) + 240

    non_start_rooms = [r for r in plan.rooms if r.role not in ("start", "secret")]
    non_start_rooms.sort(key=lambda r: (r.zone, r.progress, r.room_id))
    if non_start_rooms:
        # Structured ladder: (weapon_id, target_progress, prefer_large, ammo_count)
        ladder: list[tuple[int, float, bool, int]] = [
            (2005, 0.16, False, 0),  # Chainsaw (early optional side room)
            (2002, 0.24, False, 1),  # Chaingun
        ]
        if is_d2:
            ladder.append((82, 0.36, False, 2))  # Super Shotgun
        ladder.append((2003, 0.56, True, 2))     # Rocket Launcher
        ladder.append((2004, 0.76, True, 1))     # Plasma Gun
        want_bfg = (
            config.size in ("large", "huge")
            or config.monster_density in ("high", "slaughter")
            or config.monster_tier == "boss"
            or any(rm.is_boss_arena or rm.role == "boss_arena" for rm in non_start_rooms)
        )
        if want_bfg:
            ladder.append((2006, 0.88, True, 1))

        # Scale ladder cleanly on tiny maps while keeping early-to-late order
        max_w = len(ladder) if len(non_start_rooms) >= 8 else max(2, min(len(ladder), len(non_start_rooms) - 1))
        if len(ladder) > max_w:
            keep = [w for w in ladder if w[0] != 2005][:max_w]
            ladder = keep

        used_w_rooms: set[int] = set()
        for w_id, target_p, prefer_large, ammo_n in ladder:
            cands = [r for r in non_start_rooms if r.room_id not in used_w_rooms]
            if not cands:
                cands = list(non_start_rooms)
            cands.sort(
                key=lambda r: (
                    abs(r.progress - target_p)
                    - (0.08 if (prefer_large and r.width_cells >= 14 and r.height_cells >= 14) else 0.0)
                    - (0.06 if (w_id == 2005 and r.role not in ("exit", "boss_arena")) else 0.0)
                    + rng.uniform(0.0, 0.03),
                )
            )
            chosen = cands[0]
            pos = _random_spot_in_room(chosen, tracker, 20, rng)
            if pos is None:
                continue
            things.append(Thing(pos[0], pos[1], 0, w_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 20)
            placed_weapons.append(w_id)
            used_w_rooms.add(chosen.room_id)
            prev_z = main_weapon_min_zone.get(w_id)
            if prev_z is None or chosen.zone < prev_z:
                main_weapon_min_zone[w_id] = chosen.zone
            prev_p = weapon_min_progress.get(w_id)
            if prev_p is None or chosen.progress < prev_p:
                weapon_min_progress[w_id] = chosen.progress
            if ammo_n > 0 and w_id in weapon_ammo_pairs:
                a_ids, a_vals = weapon_ammo_pairs[w_id]
                placed_a = _place_nearby_ammo(chosen, pos, a_ids, ammo_n, tracker, things, rng)
                for k in range(placed_a):
                    bonus_ammo_by_zone[chosen.zone] = bonus_ammo_by_zone.get(chosen.zone, 0) + a_vals[k % len(a_vals)]

    # Secret rooms: reward tier scales intentionally with secret room's progress!
    for idx, sid in enumerate(plan.secret_room_ids):
        r = next(rm for rm in plan.rooms if rm.room_id == sid)
        ped = geom.pedestal_positions.get(sid, (r.cx, r.cy))
        if r.progress < 0.35:
            power_pool = (2018, 8, 2026)  # Green Armor, Backpack, Computer Map
            weap_pool = (82, 2002) if is_d2 else (2002, 2005)
            ammo_bonus = 2008
        elif r.progress < 0.70:
            power_pool = (2013, 2019, 8)  # Soulsphere, Blue Armor, Backpack
            weap_pool = (2003, 2004)
            ammo_bonus = 2049
        else:
            power_pool = (83, 2013, 2019) if is_d2 else (2013, 2019, 2026)
            weap_pool = (2006, 2004)
            ammo_bonus = 17
        reward_id = power_pool[idx % len(power_pool)]
        if tracker.is_clear(ped[0], ped[1], 18):
            things.append(Thing(ped[0], ped[1], 0, reward_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(ped[0], ped[1], 22)
        bonus_w = weap_pool[idx % len(weap_pool)]
        bw_pos = _random_spot_in_room(r, tracker, 20, rng)
        if bw_pos:
            things.append(Thing(bw_pos[0], bw_pos[1], 0, bonus_w, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(bw_pos[0], bw_pos[1], 20)
            placed_weapons.append(bonus_w)
        ammo_pos = _random_spot_in_room(r, tracker, 20, rng)
        if ammo_pos:
            things.append(Thing(ammo_pos[0], ammo_pos[1], 0, ammo_bonus, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(ammo_pos[0], ammo_pos[1], 20)

    return main_weapon_min_zone, weapon_min_progress, placed_weapons, bonus_ammo_by_zone


def _compute_entry_points(plan: LayoutPlan) -> dict[int, tuple[int, int]]:
    """Find each room's incoming doorway reference point (BFS parent room center from Start)."""
    from collections import deque

    rooms_by_id = {r.room_id: r for r in plan.rooms}
    adj: dict[int, list[int]] = {r.room_id: [] for r in plan.rooms}
    for e in plan.edges:
        if e.is_secret:
            continue
        adj[e.a].append(e.b)
        adj[e.b].append(e.a)

    entry: dict[int, tuple[int, int]] = {}
    start_rm = rooms_by_id.get(plan.start_room_id)
    if start_rm is None:
        return entry
    entry[start_rm.room_id] = (start_rm.cx, start_rm.cy)
    q = deque([start_rm.room_id])
    seen = {start_rm.room_id}
    while q:
        u = q.popleft()
        ru = rooms_by_id[u]
        for v in adj[u]:
            if v in seen:
                continue
            seen.add(v)
            entry[v] = (ru.cx, ru.cy)
            q.append(v)
    return entry


def _pick_encounter_style(
    r: RoomMeta,
    tier: str,
    allow_boss: bool,
    archviles_left: bool,
    rng: random.Random,
) -> str:
    """Select an authored Doom encounter archetype matching room progress, role, and cover."""
    if r.is_boss_arena or r.role == "boss_arena":
        return "boss_showdown" if allow_boss else "hell_vanguard"
    if r.role == "key_shrine":
        return "shrine_guard"
    p = r.progress
    if p < 0.30:
        return rng.choice(("garrison_patrol", "imp_ambush", "hound_rush"))
    if p < 0.65:
        opts = ["crossfire_squad", "crossfire_squad", "hound_rush"]
        if r.ceil_h - r.floor_h >= 160 or r.is_outdoor:
            opts.append("aerial_pack")
        return rng.choice(opts)
    opts = ["heavy_battery", "hell_vanguard"]
    if r.ceil_h - r.floor_h >= 160 or r.is_outdoor:
        opts.append("aerial_pack")
    if archviles_left and tier in ("balanced", "heavy", "boss") and r.has_pillars:
        opts.append("archvile_setpiece")
    return rng.choice(opts)


def _spot_by_depth(
    room: RoomMeta,
    entry_pt: tuple[int, int],
    tracker: PlacementTracker,
    radius: int,
    rng: random.Random,
    *,
    zone_pref: str = "any",  # "front", "back", "any"
    attempts: int = 28,
) -> tuple[int, int] | None:
    """Pick a clear spot biased toward the front (near incoming portal) or back half of a room."""
    margin = max(MICRO_CELL + radius, 48)
    x_lo, x_hi = room.x0 + margin, room.x1 - margin
    y_lo, y_hi = room.y0 + margin, room.y1 - margin
    if x_hi <= x_lo or y_hi <= y_lo:
        return None
    if zone_pref == "any":
        return _random_spot_in_room(room, tracker, radius, rng, attempts=attempts)

    best: tuple[float, tuple[int, int]] | None = None
    for _ in range(attempts):
        x = rng.randint(x_lo, x_hi)
        y = rng.randint(y_lo, y_hi)
        if not tracker.is_clear(x, y, radius):
            continue
        d2 = float((x - entry_pt[0]) ** 2 + (y - entry_pt[1]) ** 2)
        if best is None:
            best = (d2, (x, y))
        elif zone_pref == "front" and d2 < best[0]:
            best = (d2, (x, y))
        elif zone_pref == "back" and d2 > best[0]:
            best = (d2, (x, y))
    return best[1] if best is not None else None


def _place_monsters(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    map_index: int,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
) -> tuple[int, int, int, int, dict[int, int], dict[int, int], dict[int, int]]:
    """Populate monsters using authored encounter squads, continuous progression, and spatial role staging.

    Returns (total_hp_hard, count_easy, count_medium, count_hard, room_hp_hard, zone_hp_med, zone_hp_hard).
    """
    from .prefabs import get_prefab

    r_ov_map = room_overrides if room_overrides is not None else config.room_overrides
    density_mult = DIFFICULTY_CURVE[config.monster_density]
    if density_mult <= 0.0:
        return 0, 0, 0, 0, {}, {}, {}

    if config.progressive_difficulty and map_index > 0:
        density_mult *= 1.0 + min(0.6, map_index * 0.12)

    total_hp_hard = 0
    c_easy = 0
    c_med = 0
    c_hard = 0
    room_hp_hard: dict[int, int] = {}
    zone_hp_med: dict[int, int] = {}
    zone_hp_hard: dict[int, int] = {}

    entry_pts = _compute_entry_points(plan)
    start_room = next(r for r in plan.rooms if r.room_id == plan.start_room_id)
    start_pt = (start_room.cx, start_room.cy)
    non_secret_rooms = [r for r in plan.rooms if r.role not in ("start", "secret")]
    max_zone = max((r.zone for r in non_secret_rooms), default=0)

    if not config.allow_cyber_spider:
        max_huge_bosses = 0
    elif config.monster_density == "slaughter" and config.monster_tier == "boss":
        max_huge_bosses = 3
    elif config.size in ("large", "huge"):
        max_huge_bosses = 2
    else:
        max_huge_bosses = 1
    max_archviles = 6 if config.monster_density == "slaughter" else 3
    huge_bosses_placed = 0
    archviles_placed = 0

    def _spawn_one(
        r: RoomMeta,
        tdef: Any,
        flags: int,
        *,
        preferred_pos: tuple[int, int] | None = None,
        zone_pref: str = "any",
        face_pt: tuple[int, int] = start_pt,
    ) -> bool:
        nonlocal total_hp_hard, c_easy, c_med, c_hard
        if r.ceil_h - r.floor_h < tdef.height + 16:
            return False
        pos: tuple[int, int] | None = None
        if preferred_pos is not None:
            for ox, oy in ((0, 0), (16, 0), (-16, 0), (0, 16), (0, -16), (32, 0), (-32, 0)):
                cand = (preferred_pos[0] + ox, preferred_pos[1] + oy)
                if tracker.is_clear(cand[0], cand[1], tdef.radius):
                    pos = cand
                    break
        if pos is None:
            pos = _spot_by_depth(r, face_pt, tracker, tdef.radius, rng, zone_pref=zone_pref, attempts=24)
        if pos is None:
            return False
        ang = _angle_deg(pos, face_pt)
        things.append(Thing(pos[0], pos[1], ang, tdef.type_id, flags))
        tracker.register(pos[0], pos[1], tdef.radius)
        if flags & MTF_EASY:
            c_easy += 1
        if flags & MTF_MEDIUM:
            c_med += 1
            zone_hp_med[r.zone] = zone_hp_med.get(r.zone, 0) + tdef.hp
        if flags & MTF_HARD:
            c_hard += 1
            total_hp_hard += tdef.hp
            room_hp_hard[r.room_id] = room_hp_hard.get(r.room_id, 0) + tdef.hp
            zone_hp_hard[r.zone] = zone_hp_hard.get(r.zone, 0) + tdef.hp
        return True

    def _random_spot_in_cells(
        cell_set: set[tuple[int, int]],
        radius: int,
        attempts: int = 24,
    ) -> tuple[int, int] | None:
        if not cell_set:
            return None
        clist = list(cell_set)
        for _ in range(attempts):
            gx, gy = rng.choice(clist)
            px = gx * MICRO_CELL + MICRO_CELL // 2
            py = gy * MICRO_CELL + MICRO_CELL // 2
            if tracker.is_clear(px, py, radius):
                return (px, py)
        return None

    # Guarantee 1 showcase boss in the boss arena or biggest late arena/exit when explicitly enabled
    showcase_room_id: int | None = None
    if max_huge_bosses > 0 and config.monster_tier == "boss":
        cands = [
            r for r in non_secret_rooms
            if r.width_cells >= 14 and r.height_cells >= 14
            and (
                r.role == "boss_arena"
                or r.is_boss_arena
                or r.zone >= max(1, max_zone - 1)
                or r.role in ("arena", "tiered_arena", "exit")
            )
        ]
        if cands:
            cands.sort(
                key=lambda r: (
                    2 if (r.role == "boss_arena" or r.is_boss_arena) else (1 if r.role in ("arena", "tiered_arena", "exit") else 0),
                    r.zone,
                    r.area_units,
                ),
                reverse=True,
            )
            showcase_room_id = cands[0].room_id

    for r in plan.rooms:
        if r.role in ("start", "secret"):
            continue
        face_pt = entry_pts.get(r.room_id, start_pt)
        tiles = r.effective_area_units / (64.0 * 64.0)
        base_count = max(1, int(round(tiles * 0.08 * density_mult)))
        if r.role == "boss_arena" or r.is_boss_arena:
            base_count = max(3, int(round(base_count * 1.55)))
        elif r.role in ("arena", "hub", "key_shrine", "exit"):
            base_count = max(2, int(round(base_count * 1.45)))
        elif r.role == "tiered_arena":
            base_count = max(2, int(round(base_count * 1.40)))
        elif r.role in (
            "nukage_bridge", "spiral_tower", "overlook_hall",
            "causeway_nave", "flared_bastion", "cavern", "rotunda",
        ):
            base_count = max(2, int(round(base_count * 1.15)))
        elif r.role in (
            "grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court", "balcony_court",
        ):
            base_count = max(3, int(round(base_count * 1.25)))
        elif tiles < 140 and r.role == "standard":
            # Breather / anteroom pacing: lighter skirmish
            base_count = max(1, int(round(base_count * 0.75)))
        if config.monster_density == "slaughter":
            base_count = min(22, max(6, int(round(base_count * 1.2))))
        else:
            base_count = min(14, base_count)

        ov = r_ov_map.get(r.room_id) if r_ov_map else None
        scale = 1.0
        if r.prefab_name:
            pf = get_prefab(r.prefab_name)
            if pf is not None:
                scale = pf.monster_scale
                if getattr(pf, "grid_things", None):
                    ox0 = (r.gx0 + r.gx1 - 8) // 2
                    oy0 = (r.gy0 + r.gy1 - 8) // 2
                    for gt in pf.grid_things:
                        tid = int(gt.get("type_id", 0))
                        if tid in (0, 1) or (config.game == "doom1" and tid in DOOM2_ONLY_IDS):
                            continue
                        wx = (ox0 + int(gt["gx"])) * MICRO_CELL + MICRO_CELL // 2
                        wy = (oy0 + (7 - int(gt["gy"]))) * MICRO_CELL + MICRO_CELL // 2
                        if r.x0 + 48 <= wx <= r.x1 - 48 and r.y0 + 48 <= wy <= r.y1 - 48:
                            things.append(Thing(wx, wy, 0, tid, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                            tracker.register(wx, wy, 16)
        if ov is not None and ov.monster_scale != 1.0:
            scale = ov.monster_scale
        if ov is not None or r.prefab_name:
            if scale <= 0.0:
                continue
            base_count = max(0, min(28, int(round(base_count * scale))))
            if base_count == 0:
                continue

        eff_prog = min(1.0, r.progress + (0.15 if (config.progressive_difficulty and map_index >= 2) else 0.0))
        eff_zone = r.zone + (1 if (config.progressive_difficulty and map_index >= 2) else 0)
        pool = get_progressive_monster_pool(config.game, config.monster_tier, eff_prog, eff_zone, config.allow_cyber_spider)
        if not pool:
            continue

        boss_pool = [m for m in pool if m.type_id in (16, 7)]
        av_pool = [m for m in pool if m.type_id == 64]
        regular_pool = [m for m in pool if m.type_id not in (16, 7, 64)]
        if not regular_pool:
            regular_pool = [m for m in get_monster_pool(config.game, "balanced", max(1, eff_zone), False) if m.type_id not in (16, 7, 64)]
        if not regular_pool:
            continue

        by_role: dict[str, list[Any]] = {}
        for m in regular_pool:
            by_role.setdefault(m.combat_role or "chaff", []).append(m)

        style = _pick_encounter_style(
            r, config.monster_tier, bool(boss_pool) and huge_bosses_placed < max_huge_bosses,
            bool(av_pool) and archviles_placed < max_archviles, rng,
        )
        r.encounter_style = style

        def _pick_from_roles(role_order: tuple[str, ...]) -> Any:
            for rk in role_order:
                if by_role.get(rk):
                    return rng.choice(by_role[rk])
            return rng.choice(regular_pool)

        placed_boss_in_room = False
        placed_av_in_room = False
        room_boss_eligible = (
            bool(boss_pool)
            and huge_bosses_placed < max_huge_bosses
            and r.width_cells >= 14
            and r.height_cells >= 14
            and (
                r.role == "boss_arena"
                or r.is_boss_arena
                or r.zone >= max(1, max_zone - 1)
                or r.role in (
                    "arena", "tiered_arena", "exit",
                    "grand_plaza", "concentric_ring", "cross_bridge_hall",
                    "watchtower_court", "flared_bastion",
                )
            )
        )

        # Optionally place showcase or rolled huge boss first while the room is open
        if room_boss_eligible and (r.room_id == showcase_room_id or r.role == "boss_arena" or r.is_boss_arena or rng.random() < 0.20):
            fit_bosses = [
                b for b in boss_pool
                if (b.type_id != 7 or (r.width_cells >= 18 and r.height_cells >= 18))
                and (r.ceil_h - r.floor_h >= b.height + 16)
            ]
            if fit_bosses:
                bdef = rng.choice(fit_bosses)
                b_flags = MTF_EASY | MTF_MEDIUM | MTF_HARD if (base_count <= 2 or r.role == "boss_arena" or r.is_boss_arena) else MTF_MEDIUM | MTF_HARD
                dais_pos = geom.boss_dais_pos.get(r.room_id)
                if _spawn_one(r, bdef, b_flags, preferred_pos=dais_pos, zone_pref="back", face_pt=face_pt):
                    placed_boss_in_room = True
                    huge_bosses_placed += 1

        # Overlook hall balcony snipers (ranged, ambush-flagged when sound blocking enabled)
        bal_cells = geom.balcony_cells.get(r.room_id)
        bal_snipers_placed = 0
        if bal_cells:
            ranged_ids = {3004, 9, 65, 3001, 69, 3003, 3005, 66}
            sniper_pool = [m for m in regular_pool if m.type_id in ranged_ids and m.radius <= 24]
            if not sniper_pool:
                sniper_pool = [m for m in regular_pool if m.radius <= 24]
            if sniper_pool:
                desired_snipers = 2 if (config.monster_density in ("high", "slaughter") or base_count >= 5) else 1
                for si in range(desired_snipers):
                    sdef = rng.choice(sniper_pool)
                    s_pos = _random_spot_in_cells(bal_cells, sdef.radius)
                    if s_pos is None:
                        break
                    s_flags = MTF_EASY | MTF_MEDIUM | MTF_HARD if si == 0 else MTF_MEDIUM | MTF_HARD
                    if config.include_sound_blocking:
                        s_flags |= MTF_AMBUSH
                    ang = _angle_deg(s_pos, face_pt)
                    things.append(Thing(s_pos[0], s_pos[1], ang, sdef.type_id, s_flags))
                    tracker.register(s_pos[0], s_pos[1], sdef.radius)
                    if s_flags & MTF_EASY:
                        c_easy += 1
                    if s_flags & MTF_MEDIUM:
                        c_med += 1
                        zone_hp_med[r.zone] = zone_hp_med.get(r.zone, 0) + sdef.hp
                    if s_flags & MTF_HARD:
                        c_hard += 1
                        total_hp_hard += sdef.hp
                        room_hp_hard[r.room_id] = room_hp_hard.get(r.room_id, 0) + sdef.hp
                        zone_hp_hard[r.zone] = zone_hp_hard.get(r.zone, 0) + sdef.hp
                    bal_snipers_placed += 1

        start_idx = (1 if placed_boss_in_room else 0) + bal_snipers_placed
        for i in range(start_idx, base_count):
            tdef = None
            slot_frac = (i - start_idx) / max(1, base_count - start_idx)
            # Authored squad composition by encounter_style
            if style == "archvile_setpiece" and av_pool and not placed_av_in_room and archviles_placed < max_archviles and i == start_idx:
                tdef = av_pool[0]
            elif style == "garrison_patrol":
                tdef = _pick_from_roles(("hitscan", "chaff") if slot_frac >= 0.4 else ("chaff", "hitscan"))
            elif style == "imp_ambush":
                tdef = _pick_from_roles(("chaff", "hitscan"))
            elif style == "hound_rush":
                tdef = _pick_from_roles(("rusher",) if slot_frac < 0.65 else ("chaff", "hitscan"))
            elif style == "crossfire_squad":
                tdef = _pick_from_roles(("rusher", "chaff") if slot_frac < 0.35 else (("hitscan", "skirmisher") if slot_frac < 0.75 else ("skirmisher", "turret")))
            elif style == "aerial_pack":
                tdef = _pick_from_roles(("skirmisher", "support") if slot_frac < 0.6 else ("chaff", "hitscan"))
            elif style == "shrine_guard":
                tdef = _pick_from_roles(("turret", "skirmisher") if i == start_idx else ("chaff", "hitscan", "skirmisher"))
            elif style == "heavy_battery":
                tdef = _pick_from_roles(("turret",) if slot_frac >= 0.55 else ("skirmisher", "chaff"))
            elif style == "hell_vanguard":
                tdef = _pick_from_roles(("skirmisher", "turret") if slot_frac < 0.7 else ("rusher", "support"))
            elif style == "boss_showdown":
                tdef = _pick_from_roles(("chaff", "skirmisher", "rusher"))
            else:
                tdef = rng.choice(regular_pool)

            if i < max(1, int(base_count * 0.50)):
                flags = MTF_EASY | MTF_MEDIUM | MTF_HARD
            elif i < max(1, int(base_count * 0.80)):
                flags = MTF_MEDIUM | MTF_HARD
            else:
                flags = MTF_HARD

            # Spatial staging by combat role relative to incoming portal
            c_role = tdef.combat_role or "chaff"
            if c_role in ("turret", "support"):
                z_pref = "back"
            elif c_role == "rusher" or (c_role == "chaff" and slot_frac < 0.45):
                z_pref = "front"
            elif c_role == "hitscan" and slot_frac >= 0.5:
                z_pref = "back"
            else:
                z_pref = "any"

            # Smart MTF_AMBUSH staging on turrets, supports, shrine guards, and back-row ambushers
            if config.include_sound_blocking and i > 0:
                if style in ("imp_ambush", "shrine_guard") and slot_frac >= 0.4:
                    flags |= MTF_AMBUSH
                elif c_role in ("turret", "support") and rng.random() < 0.65:
                    flags |= MTF_AMBUSH
                elif i >= max(1, base_count // 2) and rng.random() < 0.35:
                    flags |= MTF_AMBUSH

            if _spawn_one(r, tdef, flags, zone_pref=z_pref, face_pt=face_pt):
                if tdef.type_id == 64:
                    placed_av_in_room = True
                    archviles_placed += 1

    return total_hp_hard, c_easy, c_med, c_hard, room_hp_hard, zone_hp_med, zone_hp_hard


def _place_ammo_health_decor(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    main_weapon_min_zone: dict[int, int],
    weapon_min_progress: dict[int, float],
    bonus_ammo_by_zone: dict[int, int],
    total_hp_hard: int,
    room_hp_hard: dict[int, int],
    zone_hp_med: dict[int, int],
    zone_hp_hard: dict[int, int],
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> None:
    """Place starter cache, progress-gated ammo, capped armors, tuned health, radsuits, clustered barrels, and decor."""
    ammo_mult = {"scarce": 1.35, "standard": 1.85, "generous": 2.60}[config.ammo_balance]
    health_mult = {"scarce": 0.65, "standard": 1.0, "generous": 1.55}[config.health_balance]

    non_secret = [r for r in plan.rooms if r.role != "secret"]
    if not non_secret:
        return

    start_room = next((r for r in non_secret if r.role == "start"), non_secret[0])
    by_zone: dict[int, list[RoomMeta]] = {}
    for r in non_secret:
        by_zone.setdefault(r.zone, []).append(r)

    def _pick_combat_room(z_rooms: list[RoomMeta]) -> RoomMeta:
        weights = [max(40, room_hp_hard.get(rm.room_id, 0)) for rm in z_rooms]
        return rng.choices(z_rooms, weights=weights, k=1)[0]

    def _ammo_pool_for_room(r: RoomMeta, target_val: int, *, basic_only: bool = False) -> list[tuple[int, int]]:
        big = target_val > 4000
        if big:
            choices: list[tuple[int, int]] = [(2049, 1200), (2049, 1200), (2048, 500), (2008, 240)]
        else:
            choices = [(2007, 100), (2008, 240), (2048, 500), (2049, 1200)]
        if basic_only:
            return choices
        rl_p = weapon_min_progress.get(2003)
        if rl_p is not None and r.progress >= rl_p - 1e-6:
            choices.extend([(2046, 900), (2046, 900), (2010, 180)] if big else [(2010, 180), (2046, 900)])
        pl_p = weapon_min_progress.get(2004)
        bfg_p = weapon_min_progress.get(2006)
        has_cell_here = (pl_p is not None and r.progress >= pl_p - 1e-6) or (bfg_p is not None and r.progress >= bfg_p - 1e-6)
        if has_cell_here:
            choices.extend([(17, 1800), (17, 1800), (2047, 360)] if big else [(2047, 360), (17, 1800)])
        return choices

    # Guaranteed starter ammo cache in Start room / Zone 0 when combat is enabled
    z0_ammo_placed = bonus_ammo_by_zone.get(0, 0)
    if config.monster_density != "none":
        for t_id, val in ((2049, 1200), (2007, 100)):
            pos = _random_spot_in_room(start_room, tracker, 18, rng, attempts=18, prefer_edge=True)
            if pos:
                things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                tracker.register(pos[0], pos[1], 18)
                z0_ammo_placed += val

    # Per-zone ammo allocation matched to Hard monster HP (progress-gated to unlocked weapons!)
    if total_hp_hard <= 0:
        for _ in range(max(2, len(non_secret) // 3)):
            r = rng.choice(non_secret)
            pos = _random_spot_in_room(r, tracker, 18, rng, attempts=10, prefer_edge=True)
            if pos:
                things.append(Thing(pos[0], pos[1], 0, 2008, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                tracker.register(pos[0], pos[1], 18)
    else:
        for z in sorted(by_zone.keys()):
            z_rooms = by_zone[z]
            z_hp_h = zone_hp_hard.get(z, 0)
            if z_hp_h <= 0 and z > 0:
                continue
            target_z = int(z_hp_h * ammo_mult)
            if z == 0:
                target_z = max(target_z, int(z_hp_h * 1.55))
                placed_z = z0_ammo_placed
                basic_only = True
            else:
                placed_z = bonus_ammo_by_zone.get(z, 0)
                basic_only = False

            max_attempts = max(160, target_z // 120)
            attempts = 0
            while placed_z < target_z and attempts < max_attempts:
                attempts += 1
                r = _pick_combat_room(z_rooms)
                pool_r = _ammo_pool_for_room(r, target_z, basic_only=basic_only)
                t_id, val = rng.choice(pool_r)
                pos = _random_spot_in_room(r, tracker, 18, rng, attempts=12, prefer_edge=True)
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], 18)
                    placed_z += val

            # If tight rooms couldn't fit enough small boxes, top up with high-value packs in any room of z
            if placed_z < target_z and z_rooms:
                pl_p = weapon_min_progress.get(2004)
                bfg_p = weapon_min_progress.get(2006)
                for _ in range(40):
                    if placed_z >= target_z:
                        break
                    r = rng.choice(non_secret if attempts >= max_attempts else z_rooms)
                    allow_cell = (pl_p is not None and r.progress >= pl_p - 1e-6) or (bfg_p is not None and r.progress >= bfg_p - 1e-6)
                    t_id, val = (17, 1800) if allow_cell else (2049, 1200)
                    pos = _random_spot_in_room(r, tracker, 18, rng, attempts=16)
                    if pos:
                        things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                        tracker.register(pos[0], pos[1], 18)
                        placed_z += val

    # Capped Green Armors (1 tiny/small, 2 medium, 3 large/huge) spread across distinct zones
    armor_cap = 1 if config.size in ("tiny", "small") else (2 if config.size == "medium" else 3)
    sorted_zones = sorted(by_zone.keys())
    picked_armor_zones: list[int] = []
    if sorted_zones:
        for i in range(min(armor_cap, len(sorted_zones))):
            z_idx = int(i * (len(sorted_zones) - 1) / max(1, armor_cap - 1)) if armor_cap > 1 else 0
            picked_armor_zones.append(sorted_zones[z_idx])
    for z in picked_armor_zones:
        r = start_room if z == 0 else rng.choice(by_zone[z])
        pos = _random_spot_in_room(r, tracker, 18, rng, attempts=18, prefer_edge=True)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, 2018, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 18)

    # Late-zone Blue Armor / Soulsphere on high/slaughter density (when health_balance != scarce)
    if config.monster_density in ("high", "slaughter") and config.health_balance != "scarce":
        late_rooms = [
            r for r in non_secret
            if r.role in (
                "arena", "tiered_arena", "exit", "boss_arena",
                "grand_plaza", "concentric_ring", "cross_bridge_hall",
                "watchtower_court", "flared_bastion", "causeway_nave",
            )
            or r.is_boss_arena
            or r.zone == max(sorted_zones, default=0)
        ]
        if late_rooms:
            late_rooms.sort(key=lambda r: (r.zone, room_hp_hard.get(r.room_id, 0)), reverse=True)
            for t_id in ((2019, 2013) if config.monster_density == "slaughter" else (2019,)):
                pos = _random_spot_in_room(late_rooms[0], tracker, 18, rng, attempts=20, prefer_edge=True)
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], 18)

    # Health scaled from room count + Hard monster HP (tuned so standard large/boss maps hit 65-180 heal/1k HP)
    raw_heal = (len(non_secret) * 14 + total_hp_hard * 0.048) * health_mult
    if config.health_balance in ("standard", "generous") and total_hp_hard > 0:
        raw_heal = max(raw_heal, total_hp_hard * 0.055 * health_mult)
    target_heal_hp = min(2600, max(60, int(round(raw_heal))))
    placed_heal_hp = 0
    heal_pickups = 0
    attempts = 0
    while placed_heal_hp < target_heal_hp and heal_pickups < 110 and attempts < 280:
        attempts += 1
        r = _pick_combat_room(non_secret) if total_hp_hard > 0 else rng.choice(non_secret)
        if total_hp_hard > 14000 or rng.random() < 0.65:
            t_id, val = 2012, 25  # Medikit
        else:
            t_id, val = 2011, 10  # Stimpack
        pos = _random_spot_in_room(r, tracker, 18, rng, attempts=12, prefer_edge=True)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 18)
            placed_heal_hp += val
            heal_pickups += 1

    # Light health/armor bonus flavor pickups (separate from Medikit/Stimpack budget)
    bonus_count = min(12, max(2, len(non_secret) // 3))
    for i in range(bonus_count):
        r = rng.choice(non_secret)
        t_id = 2014 if i % 2 == 0 else 2015
        pos = _random_spot_in_room(r, tracker, 16, rng, attempts=8, prefer_edge=True)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 16)

    # Radiation suits beside every hazard chamber!
    for r in non_secret:
        if r.has_hazard:
            pos = _random_spot_in_room(r, tracker, 18, rng, attempts=16, prefer_edge=True)
            if pos:
                things.append(Thing(pos[0], pos[1], 0, 2025, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                tracker.register(pos[0], pos[1], 18)

    # Overlook hall upper balcony supply cache
    for r in non_secret:
        bal_cells = geom.balcony_cells.get(r.room_id)
        if bal_cells:
            clist = list(bal_cells)
            for _ in range(24):
                gx, gy = rng.choice(clist)
                px = gx * MICRO_CELL + MICRO_CELL // 2
                py = gy * MICRO_CELL + MICRO_CELL // 2
                if tracker.is_clear(px, py, 18):
                    cur_green = sum(1 for t in things if t.type_id == 2018 and (t.flags & 2))
                    cache_pool = (2012, 2049, 2018) if cur_green < 4 else (2012, 2049)
                    cache_id = rng.choice(cache_pool)
                    things.append(Thing(px, py, 0, cache_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(px, py, 18)
                    break

    # Boss arena perimeter supplies (2 bonus Medikits + 1-2 progress-gated heavy ammo pickups)
    for r in non_secret:
        if r.role == "boss_arena" or r.is_boss_arena:
            for _ in range(2):
                pos = _random_spot_in_room(r, tracker, 18, rng, attempts=20, prefer_edge=True)
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, 2012, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], 18)
            rl_p = weapon_min_progress.get(2003)
            pl_p = weapon_min_progress.get(2004)
            bfg_p = weapon_min_progress.get(2006)
            heavy_ammo_pool = [2049]
            if rl_p is not None and r.progress >= rl_p - 1e-6:
                heavy_ammo_pool.append(2046)
            if (pl_p is not None and r.progress >= pl_p - 1e-6) or (bfg_p is not None and r.progress >= bfg_p - 1e-6):
                heavy_ammo_pool.append(17)
            ammo_n = 2 if config.monster_density in ("high", "slaughter") else 1
            for _ in range(ammo_n):
                pos = _random_spot_in_room(r, tracker, 18, rng, attempts=20, prefer_edge=True)
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, rng.choice(heavy_ammo_pool), MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], 18)

    # Explosive barrels placed in small tactical clusters (2-3) near edges/cover lines
    if config.include_barrels:
        for r in non_secret:
            if r.role == "start":
                continue
            want_cluster = rng.random() < (0.48 if r.theme_name in ("techbase", "industrial") else 0.22)
            if not want_cluster:
                continue
            anchor = _random_spot_in_room(r, tracker, 14, rng, attempts=12, prefer_edge=True)
            if not anchor:
                continue
            things.append(Thing(anchor[0], anchor[1], 0, 2035, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(anchor[0], anchor[1], 14)
            extra_n = rng.choice((1, 2)) if r.theme_name in ("techbase", "industrial") else rng.choice((0, 1))
            for ox, oy in ((36, 0), (-36, 0), (0, 36), (0, -36), (36, 36), (-36, 36)):
                if extra_n <= 0:
                    break
                bx, by = anchor[0] + ox, anchor[1] + oy
                if tracker.is_clear(bx, by, 14):
                    things.append(Thing(bx, by, 0, 2035, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(bx, by, 14)
                    extra_n -= 1

    # Themed decorations (kept clear of center/doorways)
    if config.decoration_density != "none":
        per_room_cap = {"low": 1, "medium": 2, "high": 4}[config.decoration_density]
        for r in non_secret:
            if r.width_cells < 10 or r.height_cells < 10:
                continue
            t_pool = THEME_DECORATIONS.get(r.theme_name, THEME_DECORATIONS["techbase"])[config.game]
            n_decor = rng.randint(0, per_room_cap)
            for _ in range(n_decor):
                t_id = rng.choice(t_pool)
                tdef = get_thing_def(t_id)
                if tdef is None:
                    continue
                if r.ceil_h - r.floor_h < tdef.height + 16:
                    continue
                pos = _random_spot_in_room(
                    r, tracker, tdef.radius + 16, rng, attempts=12, prefer_edge=True, avoid_center_radius=96
                )
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], tdef.radius + 8)


def _place_teleporter_dests(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    tracker: PlacementTracker,
    things: list[Thing],
) -> None:
    """Register clearance around all teleporter pads and place Thing 14 on destination pads."""
    rooms_by_id = {r.room_id: r for r in plan.rooms}
    for tp in geom.teleporters.values():
        tracker.register(tp.cx, tp.cy, 48)
        if tp.is_dest:
            rm = rooms_by_id[tp.room_id]
            ang = _angle_deg((tp.cx, tp.cy), (rm.cx, rm.cy))
            things.append(Thing(tp.cx, tp.cy, ang, 14, MTF_EASY | MTF_MEDIUM | MTF_HARD))


def _place_trap_monsters(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> tuple[int, int, int, int, dict[int, int], dict[int, int], dict[int, int]]:
    """Spawn 1-3 monsters strictly inside each ambush trap closet with wall clearance & zero AABB overlap."""
    density_mult = DIFFICULTY_CURVE[config.monster_density]
    if density_mult <= 0.0 or not geom.traps:
        return 0, 0, 0, 0, {}, {}, {}

    rooms_by_id = {r.room_id: r for r in plan.rooms}
    total_hp_hard = 0
    c_easy = 0
    c_med = 0
    c_hard = 0
    room_hp_hard: dict[int, int] = {}
    zone_hp_med: dict[int, int] = {}
    zone_hp_hard: dict[int, int] = {}

    for t_info in geom.traps:
        rm = rooms_by_id[t_info.room_id]
        xs = sorted({c[0] for c in t_info.closet_cells})
        ys = sorted({c[1] for c in t_info.closet_cells})
        if not xs or not ys:
            continue
        x0 = xs[0] * MICRO_CELL
        x1 = (xs[-1] + 1) * MICRO_CELL
        y0 = ys[0] * MICRO_CELL
        y1 = (ys[-1] + 1) * MICRO_CELL
        cw = x1 - x0
        ch = y1 - y0
        max_rad = 30 if (cw >= 128 or ch >= 128) else 24

        pool = get_monster_pool(config.game, config.monster_tier, max(1, rm.zone), False)
        closet_pool = [m for m in pool if m.radius <= max_rad and m.height <= 64 and m.type_id not in (16, 7, 64)]
        if not closet_pool:
            closet_pool = [m for m in get_monster_pool(config.game, "low", 0, False) if m.radius <= max_rad]
        if not closet_pool:
            continue

        desired = 1 if config.monster_density == "low" else (2 if config.monster_density == "medium" else 3)
        placed_in_closet: list[tuple[int, int, int]] = []  # (px, py, radius)

        for i in range(desired):
            # Build candidate spots inside closet bounds depending on closet aspect
            tdef = rng.choice(closet_pool)
            rad = tdef.radius
            lo_x, hi_x = x0 + rad + 4, x1 - rad - 4
            lo_y, hi_y = y0 + rad + 4, y1 - rad - 4
            if hi_x < lo_x or hi_y < lo_y:
                # Fallback to smaller radius monster (r<=20) if available
                small_pool = [m for m in closet_pool if m.radius <= 20]
                if not small_pool:
                    break
                tdef = rng.choice(small_pool)
                rad = tdef.radius
                lo_x, hi_x = x0 + rad + 4, x1 - rad - 4
                lo_y, hi_y = y0 + rad + 4, y1 - rad - 4
                if hi_x < lo_x or hi_y < lo_y:
                    break

            mx, my = (x0 + x1) // 2, (y0 + y1) // 2
            candidates: list[tuple[int, int]] = []
            if i == 0 and desired == 1:
                candidates = [(mx, my)]
            elif cw >= ch:
                candidates = [(mx, my), (lo_x, my), (hi_x, my), (lo_x, lo_y), (hi_x, hi_y), (lo_x, hi_y), (hi_x, lo_y)]
            else:
                candidates = [(mx, my), (mx, lo_y), (mx, hi_y), (lo_x, lo_y), (hi_x, hi_y), (lo_x, hi_y), (hi_x, lo_y)]

            chosen: tuple[int, int] | None = None
            for px, py in candidates:
                px = max(lo_x, min(hi_x, px))
                py = max(lo_y, min(hi_y, py))
                if px - x0 < rad + 4 or x1 - px < rad + 4 or py - y0 < rad + 4 or y1 - py < rad + 4:
                    continue
                if any(abs(px - ox) < (rad + orad + 4) and abs(py - oy) < (rad + orad + 4) for ox, oy, orad in placed_in_closet):
                    continue
                chosen = (px, py)
                break

            if chosen is None:
                # Stop cleanly instead of forcing a stuck or overlapping ambush monster
                break

            px, py = chosen
            if i == 0:
                flags = MTF_EASY | MTF_MEDIUM | MTF_HARD
                c_easy += 1
                c_med += 1
                c_hard += 1
                zone_hp_med[rm.zone] = zone_hp_med.get(rm.zone, 0) + tdef.hp
            elif i == 1:
                flags = MTF_MEDIUM | MTF_HARD
                c_med += 1
                c_hard += 1
                zone_hp_med[rm.zone] = zone_hp_med.get(rm.zone, 0) + tdef.hp
            else:
                flags = MTF_HARD
                c_hard += 1
            things.append(Thing(px, py, t_info.facing_angle, tdef.type_id, flags))
            tracker.register(px, py, rad)
            placed_in_closet.append((px, py, rad))
            total_hp_hard += tdef.hp
            room_hp_hard[rm.room_id] = room_hp_hard.get(rm.room_id, 0) + tdef.hp
            zone_hp_hard[rm.zone] = zone_hp_hard.get(rm.zone, 0) + tdef.hp

    return total_hp_hard, c_easy, c_med, c_hard, room_hp_hard, zone_hp_med, zone_hp_hard


def _place_setpiece_rewards(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
) -> None:
    """Reward players for spiral towers, rotunda galleries, and remote switch bonus vaults."""
    rewards = [2019, 2013, 2004 if config.game == "doom1" else 82, 2012]
    idx = 0
    for r in plan.rooms:
        if r.role in ("spiral_tower", "rotunda") and r.room_id in geom.pedestal_positions:
            bx, by = geom.pedestal_positions[r.room_id]
            if tracker.is_clear(bx, by, 18):
                t_id = rewards[idx % len(rewards)]
                things.append(Thing(bx, by, 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                tracker.register(bx, by, 20)
                idx += 1

    vault_rewards = [2013, 2019, 8, 17, 2046]  # Soul Sphere, Megaarmor, Backpack, Cell Pack, Rocket Box
    for rs_info in geom.remote_switches.values():
        vx, vy = rs_info.vault_pos
        if rs_info.vault_cells and len(rs_info.vault_cells) >= 3:
            t_id = vault_rewards[idx % len(vault_rewards)]
            things.append(Thing(vx, vy, 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(vx, vy, 20)
            idx += 1


def _place_dm_roster(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> None:
    """Populate balanced contested Deathmatch weapons, armor, medikits, and matching ammo."""
    mp_flags = MTF_EASY | MTF_MEDIUM | MTF_HARD
    if config.game == "doom2":
        weapons = [2001, 82, 2002, 2003, 2004, 2006]
    else:
        weapons = [2001, 2002, 2003, 2004, 2006]
    ammo_for = {
        2001: 2049, 82: 2049,  # Box of Shells
        2002: 2048,            # Box of Bullets
        2003: 2046,            # Box of Rockets
        2004: 2047, 2006: 17,  # Energy Cell / Cell Pack
    }
    rooms = [r for r in plan.rooms if r.role != "secret"]
    rooms.sort(key=lambda r: r.width_cells * r.height_cells, reverse=True)
    if not rooms:
        return

    placed_weap_ids: set[int] = {
        th.type_id for th in things
        if (td := get_thing_def(th.type_id)) is not None and td.category == "weapon"
    }
    for w_idx, wid in enumerate(weapons):
        if wid in placed_weap_ids:
            continue
        rm = rooms[w_idx % len(rooms)]
        pos = _random_spot_in_room(rm, tracker, 20, rng, attempts=40)
        if pos is None:
            for alt in rooms:
                pos = _random_spot_in_room(alt, tracker, 20, rng, attempts=24)
                if pos is not None:
                    rm = alt
                    break
        if pos is None:
            continue
        things.append(Thing(pos[0], pos[1], 0, wid, mp_flags))
        tracker.register(pos[0], pos[1], 20)
        a_id = ammo_for.get(wid)
        if a_id:
            apos = _random_spot_in_room(rm, tracker, 16, rng, attempts=24)
            if apos is not None:
                things.append(Thing(apos[0], apos[1], 0, a_id, mp_flags))
                tracker.register(apos[0], apos[1], 16)

    # Armor + Medikit pickups distributed across arenas
    pickups = [2018, 2019, 2012, 2012, 2012, 2013]
    for p_idx, pid in enumerate(pickups):
        rm = rooms[p_idx % len(rooms)]
        pos = _random_spot_in_room(rm, tracker, 18, rng, attempts=28)
        if pos is not None:
            things.append(Thing(pos[0], pos[1], 0, pid, mp_flags))
            tracker.register(pos[0], pos[1], 18)


def _place_coop_reinforcements(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> int:
    """Spawn MTF_MULTIPLAYER spare weapons, ammo, medikits, and reinforcement monsters for Co-op."""
    mp_flags = MTF_EASY | MTF_MEDIUM | MTF_HARD | MTF_MULTIPLAYER
    spare_weapons = [2001, 2002, 2003]
    if config.game == "doom2":
        spare_weapons.append(82)
    combat_rooms = [r for r in plan.rooms if r.role not in ("secret", "start")]
    start_room = next((r for r in plan.rooms if r.room_id == plan.start_room_id), None)

    if start_room is not None:
        for wid in (2001, 2002):
            pos = _random_spot_in_room(start_room, tracker, 20, rng, attempts=24)
            if pos is not None:
                things.append(Thing(pos[0], pos[1], 0, wid, mp_flags))
                tracker.register(pos[0], pos[1], 20)

    for idx, wid in enumerate(spare_weapons):
        if not combat_rooms:
            break
        rm = combat_rooms[(idx * 2) % len(combat_rooms)]
        pos = _random_spot_in_room(rm, tracker, 20, rng, attempts=24)
        if pos is not None:
            things.append(Thing(pos[0], pos[1], 0, wid, mp_flags))
            tracker.register(pos[0], pos[1], 20)

    # Extra ammo & medikits (~40% supply bump for 2-4 players)
    extra_sup = [2049, 2048, 2046, 2012, 2011]
    for rm in combat_rooms[: max(3, len(combat_rooms) // 2)]:
        for _ in range(2):
            sid = rng.choice(extra_sup)
            pos = _random_spot_in_room(rm, tracker, 16, rng, attempts=20)
            if pos is not None:
                things.append(Thing(pos[0], pos[1], 0, sid, mp_flags))
                tracker.register(pos[0], pos[1], 16)

    # Extra multiplayer-flagged monsters in non-start combat rooms
    mp_mon_count = 0
    if config.monster_density != "none":
        target_extra = max(2, len(combat_rooms) // 2)
        for rm in combat_rooms:
            if mp_mon_count >= target_extra:
                break
            pool = get_monster_pool(config.game, config.monster_tier, max(1, rm.zone), False)
            pool = [m for m in pool if m.radius <= 30 and m.type_id not in (16, 7)]
            if not pool:
                continue
            tdef = rng.choice(pool)
            pos = _random_spot_in_room(rm, tracker, tdef.radius, rng, attempts=28)
            if pos is None:
                continue
            things.append(Thing(pos[0], pos[1], rng.choice((0, 90, 180, 270)), tdef.type_id, mp_flags))
            tracker.register(pos[0], pos[1], tdef.radius)
            mp_mon_count += 1
    return mp_mon_count


def populate_entities(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    map_index: int,
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
    blueprint_edits: dict[str, Any] | None = None,
) -> tuple[list[Thing], tuple[int, int], int, int, int, int]:
    """Place all map entities with collision clearance and balanced combat/multiplayer resources."""
    tracker = PlacementTracker(placed=[], geom=geom)
    things: list[Thing] = []

    # Doom assigns player control to the LAST Thing with type_id == 1,
    # so any Boom voodoo dolls MUST precede the real Player 1 Start.
    for vx, vy in getattr(geom, "voodoo_doll_positions", ()):
        things.append(Thing(int(vx), int(vy), 90, 1, MTF_EASY | MTF_MEDIUM | MTF_HARD))

    start_pos = _place_starts(plan, geom, config, tracker, things)
    _place_teleporter_dests(plan, geom, tracker, things)
    _place_keys(plan, geom, tracker, things)
    _place_setpiece_rewards(plan, geom, config, tracker, things)
    main_weapon_min_zone, weapon_min_progress, _placed_weapons, bonus_ammo_by_zone = _place_weapons_and_secrets(
        plan, geom, config, tracker, things, rng
    )
    total_hp_hard, c_easy, c_med, c_hard, room_hp_hard, zone_hp_med, zone_hp_hard = _place_monsters(
        plan, geom, config, map_index, tracker, things, rng, room_overrides=room_overrides
    )
    trap_hp, t_easy, t_med, t_hard, t_room_hp, t_zone_med, t_zone_hard = _place_trap_monsters(
        plan, geom, config, tracker, things, rng
    )
    total_hp_hard += trap_hp
    c_easy += t_easy
    c_med += t_med
    c_hard += t_hard
    for rid, hp in t_room_hp.items():
        room_hp_hard[rid] = room_hp_hard.get(rid, 0) + hp
    for z, hp in t_zone_med.items():
        zone_hp_med[z] = zone_hp_med.get(z, 0) + hp
    for z, hp in t_zone_hard.items():
        zone_hp_hard[z] = zone_hp_hard.get(z, 0) + hp
    _place_ammo_health_decor(
        plan, geom, config, main_weapon_min_zone, weapon_min_progress, bonus_ammo_by_zone,
        total_hp_hard, room_hp_hard, zone_hp_med, zone_hp_hard,
        tracker, things, rng,
    )
    mp_extra_monsters = 0
    if config.game_mode == "deathmatch":
        _place_dm_roster(plan, geom, config, tracker, things, rng)
    elif config.game_mode == "coop":
        mp_extra_monsters = _place_coop_reinforcements(plan, geom, config, tracker, things, rng)

    # Apply Blueprint Studio thing deletions and custom placements
    if isinstance(blueprint_edits, dict):
        protected_ids = {1, 14, 5, 6, 13, 38, 39, 40}
        for dt in blueprint_edits.get("deleted_things") or ():
            if not isinstance(dt, dict):
                continue
            try:
                tx, ty, tid = int(dt["x"]), int(dt["y"]), int(dt["type_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if tid in protected_ids:
                continue
            for idx, existing in enumerate(things):
                if existing.type_id == tid and abs(existing.x - tx) <= 8 and abs(existing.y - ty) <= 8:
                    removed = things.pop(idx)
                    tdef = get_thing_def(removed.type_id)
                    if tdef is not None and tdef.category == "monster":
                        if removed.flags & MTF_EASY:
                            c_easy = max(0, c_easy - 1)
                        if removed.flags & MTF_MEDIUM:
                            c_med = max(0, c_med - 1)
                        if removed.flags & MTF_HARD:
                            c_hard = max(0, c_hard - 1)
                    break

        custom_list = blueprint_edits.get("custom_things") or ()
        if custom_list:
            room_centers = [(r.cx, r.cy) for r in plan.rooms]
            for ct in custom_list:
                if not isinstance(ct, dict):
                    continue
                try:
                    tid = int(ct["type_id"])
                    x = int(ct["x"])
                    y = int(ct["y"])
                    ang = int(ct.get("angle", 0)) % 360
                    flags = int(ct.get("flags", MTF_EASY | MTF_MEDIUM | MTF_HARD))
                except (KeyError, TypeError, ValueError):
                    continue
                if config.game == "doom1" and tid in DOOM2_ONLY_IDS:
                    continue
                if tid in (1,):
                    # Never let custom thing override real Player 1 start
                    continue
                ent = geom.cells.get((x // MICRO_CELL, y // MICRO_CELL))
                if ent is None or geom.sectors[ent[-1]].role in ("boom_control", "udmf_control"):
                    if room_centers:
                        x, y = min(room_centers, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)
                things.append(Thing(x, y, ang, tid, flags))
                tdef = get_thing_def(tid)
                if tdef is not None and tdef.category == "monster":
                    if flags & MTF_EASY:
                        c_easy += 1
                    if flags & MTF_MEDIUM:
                        c_med += 1
                    if flags & MTF_HARD:
                        c_hard += 1

    # Phase 22: Apply optional challenge mutators (leaving `standard` 100% byte-identical!)
    mut = getattr(config, "mutator", "standard") or "standard"
    if mut != "standard":
        start_rm = next((r for r in plan.rooms if r.room_id == plan.start_room_id), plan.rooms[0] if plan.rooms else None)
        base_fl = MTF_EASY | MTF_MEDIUM | MTF_HARD

        def _spawn_near(rm: RoomMeta | None, tid: int) -> bool:
            if rm is None:
                return False
            if config.game == "doom1" and tid in DOOM2_ONLY_IDS:
                return False
            tdef = get_thing_def(tid)
            rad = tdef.radius if tdef else 20
            pos = _random_spot_in_room(rm, tracker, rad, rng, attempts=36)
            if pos is None:
                pos = (rm.cx, rm.cy)
            things.append(Thing(pos[0], pos[1], 0, tid, base_fl))
            tracker.register(pos[0], pos[1], min(rad, 16))
            return True

        if mut == "tyson":
            # Remove heavy ranged weapons; guarantee Berserk + Chainsaw in Start room
            things[:] = [t for t in things if t.type_id not in (2003, 2004, 2006, 2010, 2046, 2047, 17)]
            if start_rm is not None:
                if not any(t.type_id == 2023 for t in things):
                    _spawn_near(start_rm, 2023)
                if not any(t.type_id == 2005 for t in things):
                    _spawn_near(start_rm, 2005)
                _spawn_near(start_rm, 2018)  # Green Armor
            # Bias ranged turrets toward close-quarters brawlers
            for i_t, t in enumerate(things):
                if t.type_id in (65, 67, 68, 64, 71):
                    orig_td = get_thing_def(t.type_id)
                    orig_r = orig_td.radius if orig_td else 20
                    rep_id = 3002 if (orig_r >= 30 and i_t % 2 == 0) else 3001
                    things[i_t] = Thing(t.x, t.y, t.angle, rep_id, t.flags)
        elif mut == "pistol_start":
            if start_rm is not None:
                if not any(t.type_id == 2001 for t in things):
                    _spawn_near(start_rm, 2001)
                _spawn_near(start_rm, 2008)
                _spawn_near(start_rm, 2018)
        elif mut == "speedrun":
            if start_rm is not None:
                _spawn_near(start_rm, 82 if config.game == "doom2" else 2001)
                _spawn_near(start_rm, 2049)
                _spawn_near(start_rm, 2019)
            for rm in plan.rooms[: max(2, len(plan.rooms) // 3)]:
                if rm.role != "secret":
                    _spawn_near(rm, 2011)
        elif mut == "survival":
            # Tighten ammo & health pickups and downgrade Megaspheres
            kept: list[Thing] = []
            ammo_i = 0
            heal_i = 0
            for t in things:
                td = get_thing_def(t.type_id)
                if t.type_id == 83:
                    kept.append(Thing(t.x, t.y, t.angle, 2012, t.flags))
                    continue
                if td is not None and td.category == "ammo":
                    ammo_i += 1
                    if ammo_i % 3 == 0:
                        continue
                elif td is not None and td.category == "health":
                    heal_i += 1
                    if heal_i % 4 == 0:
                        continue
                kept.append(t)
            things[:] = kept
        elif mut == "slaughter":
            # Front-load heavy arsenal & generous supplies, plus ~1.5x extra monster waves
            if start_rm is not None:
                for w_id in (2003, 2004, 2046, 17, 2019):
                    _spawn_near(start_rm, w_id)
                if config.game == "doom2":
                    _spawn_near(start_rm, 82)
                    _spawn_near(start_rm, 83)
                else:
                    _spawn_near(start_rm, 2013)
            combat_rms = [r for r in plan.rooms if r.role not in ("start", "secret")]
            if combat_rms and config.monster_density != "none":
                extra_target = max(4, int(c_med * 0.55))
                added = 0
                for rm in combat_rms:
                    if added >= extra_target:
                        break
                    pool = get_monster_pool(config.game, config.monster_tier, max(1, rm.zone), False)
                    pool = [m for m in pool if m.radius <= 31 and m.type_id not in (16, 7)]
                    if not pool:
                        continue
                    for _ in range(max(1, extra_target // max(1, len(combat_rms)))):
                        if added >= extra_target:
                            break
                        td = rng.choice(pool)
                        pos = _random_spot_in_room(rm, tracker, td.radius, rng, attempts=20)
                        if pos is None:
                            break
                        things.append(Thing(pos[0], pos[1], rng.choice((0, 90, 180, 270)), td.type_id, base_fl))
                        tracker.register(pos[0], pos[1], td.radius)
                        c_easy += 1
                        c_med += 1
                        c_hard += 1
                        added += 1
                    _spawn_near(rm, 2046)
                    _spawn_near(rm, 17)

    # Phase 28: Romero-style Key Door Framing beacon torches (strict clearance check)
    base_fl = MTF_EASY | MTF_MEDIUM | MTF_HARD
    if getattr(geom, "key_door_beacons", ()):
        beacon_map = {"blue": 44, "yellow": 35, "red": 46}
        placed_b = 0
        for bx, by, kcol in geom.key_door_beacons:
            btid = beacon_map.get(kcol)
            if btid is None or placed_b >= 12:
                continue
            if tracker.is_clear(bx, by, 16):
                things.append(Thing(int(bx), int(by), 0, btid, base_fl))
                tracker.register(bx, by, 16)
                placed_b += 1

    # Phase 28: Windowed MIDBARS3 monster cage defenders (ranged monsters only, pre-centered in cage)
    if getattr(geom, "cage_monster_positions", ()):
        ranged_ids = (3001, 9)  # Imp, Shotgun Guy (universal Doom I & II)
        for cx_c, cy_c, ang_c, _rid_c in geom.cage_monster_positions:
            tid_c = rng.choice(ranged_ids)
            if all(abs(cx_c - px) >= 20 + pr + 8 or abs(cy_c - py) >= 20 + pr + 8 for px, py, pr in tracker.placed):
                things.append(Thing(int(cx_c), int(cy_c), int(ang_c) % 360, tid_c, base_fl))
                tracker.register(cx_c, cy_c, 20)
                c_easy += 1
                c_med += 1
                c_hard += 1

    # Phase 29: Vanilla-compatible sound-tunnel teleport wave destinations & ambush monsters
    if getattr(geom, "teleport_wave_links", ()):
        w_pool = [3001, 9, 3004]
        if config.game == "doom2":
            w_pool.append(65)  # Chaingunner
        for wv in geom.teleport_wave_links:
            dx_w, dy_w = wv["dest_pos"]
            things.append(Thing(int(dx_w), int(dy_w), 0, 14, base_fl))
            for sx_w, sy_w, sang_w in wv.get("spawn_positions", ()):
                mtid = rng.choice(w_pool)
                if all(abs(sx_w - px) >= 20 + pr + 8 or abs(sy_w - py) >= 20 + pr + 8 for px, py, pr in tracker.placed):
                    things.append(Thing(int(sx_w), int(sy_w), int(sang_w) % 360, mtid, base_fl))
                    tracker.register(sx_w, sy_w, 20)
                    c_easy += 1
                    c_med += 1
                    c_hard += 1

    # Phase 28: Environmental storytelling vignettes (Dead Player + Blood Pool + supply warning)
    vig_count = 0
    if getattr(config, "include_vignettes", False):
        vig_rooms = [
            rm for rm in plan.rooms
            if rm.role not in ("start", "exit", "secret")
            and rm.width_cells >= 10
            and rm.height_cells >= 10
        ]
        vig_rooms.sort(key=lambda rm: -rm.progress)
        target_vig = min(4, max(2, len(vig_rooms) // 3))
        for rm in vig_rooms:
            if vig_count >= target_vig:
                break
            pos = _random_spot_in_room(rm, tracker, 20, rng, attempts=18)
            if pos is None:
                continue
            vx, vy = pos
            # Non-blocking corpse/blood vignette props
            things.append(Thing(int(vx), int(vy), rng.choice((0, 90, 180, 270)), 24, base_fl))
            things.append(Thing(int(vx + 12), int(vy + 4), rng.choice((0, 90, 180, 270)), rng.choice((15, 10)), base_fl))
            # Small warning pickup beside the fallen marine
            if tracker.is_clear(vx - 18, vy, 12):
                things.append(Thing(int(vx - 18), int(vy), 0, rng.choice((2011, 2007)), base_fl))
            tracker.register(vx, vy, 18)
            vig_count += 1

    # Phase 25: Emit GZDoom UDMF dynamic point lights (9800/9801/9802) when map_format == "udmf"
    if config.map_format == "udmf" and getattr(config, "include_udmf_dynamic_lights", True):
        base_fl = MTF_EASY | MTF_MEDIUM | MTF_HARD
        dl_count = 0
        dl_cap = 24
        rooms_by_id = {r.room_id: r for r in plan.rooms}

        def _add_dl(lx: int, ly: int, lz: int, tid: int, rgb: tuple[int, int, int], r1: int, r2: int = 0) -> None:
            nonlocal dl_count
            if dl_count >= dl_cap:
                return
            things.append(Thing(int(lx), int(ly), 0, tid, base_fl, z_height=int(lz), udmf_args=(rgb[0], rgb[1], rgb[2], r1, r2)))
            dl_count += 1

        # 1. Key pedestals
        key_colors = {5: (40, 128, 255), 40: (40, 128, 255), 6: (255, 220, 48), 39: (255, 220, 48), 13: (255, 56, 56), 38: (255, 56, 56)}
        for t in list(things):
            if t.type_id in key_colors:
                _add_dl(t.x, t.y, 28, 9801, key_colors[t.type_id], 88, 112)
        # 2. Teleporter pads
        for tp in geom.teleporters.values():
            _add_dl(tp.cx, tp.cy, 24, 9801, (60, 224, 255), 76, 96)
        # 3. Exit / Secret exit alcoves
        if geom.exit_info is not None:
            ex, ey = geom.exit_info.alcove_pos
            _add_dl(ex, ey, 40, 9801, (255, 64, 48), 96, 120)
        if geom.secret_exit_info is not None:
            sx, sy = geom.secret_exit_info.alcove_pos
            _add_dl(sx, sy, 40, 9801, (212, 96, 255), 96, 120)
        # 4. Hazard chamber centers
        for rid, hcells in geom.hazard_cells.items():
            if not hcells or rid not in rooms_by_id:
                continue
            hx = int(sum((c[0] + 0.5) * MICRO_CELL for c in hcells) / len(hcells))
            hy = int(sum((c[1] + 0.5) * MICRO_CELL for c in hcells) / len(hcells))
            rm_h = rooms_by_id[rid]
            t_l = (rm_h.theme_name or "").lower()
            h_rgb = (255, 110, 42) if "hell" in t_l else ((220, 48, 56) if "fortress" in t_l else (72, 255, 92))
            _add_dl(hx, hy, 24, 9800, h_rgb, 112, 0)
        # 5. Torches / lamps / firesticks (flickering amber glow)
        lamp_ids = {2028: (255, 224, 140), 85: (255, 228, 156), 86: (255, 212, 128), 35: (255, 184, 80), 44: (80, 156, 255), 45: (96, 255, 128), 46: (255, 80, 72)}
        for t in list(things):
            if dl_count >= dl_cap:
                break
            if t.type_id in lamp_ids:
                _add_dl(t.x, t.y, 44, 9802, lamp_ids[t.type_id], 72, 92)

    return things, start_pos, c_easy, c_med, c_hard, mp_extra_monsters
