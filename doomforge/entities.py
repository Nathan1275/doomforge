"""Entity population: starts, keys, progressive weapons, monsters, balanced ammo/health, barrels, and decor."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .config import DIFFICULTY_CURVE, MapConfig
from .geometry import BuiltGeometry
from .layout import LayoutPlan
from .map_data import (
    MICRO_CELL,
    MTF_EASY,
    MTF_HARD,
    MTF_MEDIUM,
    MTF_MULTIPLAYER,
    RoomMeta,
    Thing,
)
from .things_catalog import (
    THEME_DECORATIONS,
    get_key_thing_id,
    get_monster_pool,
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
                if not allow_door and sec.role in ("door", "trap_door", "trap_closet", "lift", "bar", "teleporter", "console"):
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
        # Verify clearance against already placed things
        for px, py, pr in self.placed:
            min_d = radius + pr + 8
            if (x - px) * (x - px) + (y - py) * (y - py) < min_d * min_d:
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

    if config.include_coop_starts:
        offsets = [(-48, -48), (48, -48), (-48, 48), (48, 48), (0, -64), (0, 64)]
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

    if config.include_dm_starts:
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


def _place_weapons_and_secrets(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> list[int]:
    """Place progressive weapons across zones and generous rewards inside secret vaults."""
    is_d2 = config.game == "doom2"
    placed_weapons: list[int] = []

    # Always give a shotgun (2001) near the start room!
    start_room = next(r for r in plan.rooms if r.room_id == plan.start_room_id)
    sg_pos = _random_spot_in_room(start_room, tracker, 20, rng)
    if sg_pos:
        things.append(Thing(sg_pos[0], sg_pos[1], 0, 2001, MTF_EASY | MTF_MEDIUM | MTF_HARD))
        tracker.register(sg_pos[0], sg_pos[1], 20)
        placed_weapons.append(2001)

    # Progression weapon sequence by zone
    if is_d2:
        progression = [82, 2002, 2003, 2004, 2005, 2006]  # SSG, CG, RL, Plasma, Chainsaw, BFG
    else:
        progression = [2002, 2003, 2004, 2005, 2006]      # CG, RL, Plasma, Chainsaw, BFG

    non_start_rooms = [
        r for r in plan.rooms if r.role not in ("start", "secret")
    ]
    non_start_rooms.sort(key=lambda r: (r.zone, rng.random()))

    # Decide how many weapons to scatter based on map size & monster density
    target_weapons = min(len(progression), max(2, len(non_start_rooms) // 4))
    if config.monster_density in ("high", "slaughter"):
        target_weapons = len(progression)

    for idx in range(target_weapons):
        w_id = progression[idx]
        target_room = non_start_rooms[min(len(non_start_rooms) - 1, int(idx * len(non_start_rooms) / max(1, target_weapons)))]
        pos = _random_spot_in_room(target_room, tracker, 20, rng)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, w_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 20)
            placed_weapons.append(w_id)

    # Secret rooms: high-value rewards on pedestals!
    secret_rewards_power = [2013, 2019, 8, 2026]  # Soulsphere, Blue Armor, Backpack, Computer Map
    if is_d2:
        secret_rewards_power.insert(0, 83)  # Megasphere
    secret_rewards_weapon = [2006, 2004, 2003] + ([82] if is_d2 else [2002])

    for idx, sid in enumerate(plan.secret_room_ids):
        r = next(rm for rm in plan.rooms if rm.room_id == sid)
        ped = geom.pedestal_positions.get(sid, (r.cx, r.cy))
        reward_id = secret_rewards_power[idx % len(secret_rewards_power)]
        if tracker.is_clear(ped[0], ped[1], 18):
            things.append(Thing(ped[0], ped[1], 0, reward_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(ped[0], ped[1], 22)
        # Bonus weapon or ammo box
        bonus_w = secret_rewards_weapon[idx % len(secret_rewards_weapon)]
        bw_pos = _random_spot_in_room(r, tracker, 20, rng)
        if bw_pos:
            things.append(Thing(bw_pos[0], bw_pos[1], 0, bonus_w, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(bw_pos[0], bw_pos[1], 20)
            placed_weapons.append(bonus_w)
        # Extra cell pack / shell box
        ammo_pos = _random_spot_in_room(r, tracker, 20, rng)
        if ammo_pos:
            things.append(Thing(ammo_pos[0], ammo_pos[1], 0, 2049, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(ammo_pos[0], ammo_pos[1], 20)

    return placed_weapons


def _place_monsters(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    map_index: int,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
) -> tuple[int, int, int, int]:
    """Populate monsters scaled by room area, zone, density, tier, and game.

    Returns (total_hp_budget, count_easy, count_medium, count_hard).
    """
    from .prefabs import get_prefab

    r_ov_map = room_overrides if room_overrides is not None else config.room_overrides
    density_mult = DIFFICULTY_CURVE[config.monster_density]
    if density_mult <= 0.0:
        return 0, 0, 0, 0

    if config.progressive_difficulty and map_index > 0:
        density_mult *= 1.0 + min(0.6, map_index * 0.12)

    total_hp = 0
    c_easy = 0
    c_med = 0
    c_hard = 0

    # Place a pair of gentle guards in start room only on high/slaughter? Keep start room safe!
    start_room = next(r for r in plan.rooms if r.room_id == plan.start_room_id)
    start_pt = (start_room.cx, start_room.cy)

    for r in plan.rooms:
        if r.role in ("start", "secret"):
            continue
        # Rough area in 64x64 tiles
        tiles = r.area_units / (64.0 * 64.0)
        base_count = max(1, int(round(tiles * 0.08 * density_mult)))
        if r.role in ("arena", "hub", "key_shrine", "exit"):
            base_count = max(2, int(round(base_count * 1.45)))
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
        if ov is not None and ov.monster_scale != 1.0:
            scale = ov.monster_scale
        if ov is not None or r.prefab_name:
            if scale <= 0.0:
                continue
            base_count = max(0, min(28, int(round(base_count * scale))))
            if base_count == 0:
                continue

        eff_zone = r.zone + (1 if (config.progressive_difficulty and map_index >= 2) else 0)
        pool = get_monster_pool(config.game, config.monster_tier, eff_zone, config.allow_cyber_spider)
        if not pool:
            continue

        # Ensure at most one huge boss per room
        placed_boss = False
        for i in range(base_count):
            tdef = rng.choice(pool)
            if tdef.tier == 4 and placed_boss:
                lower = [m for m in pool if m.tier < 4]
                if not lower:
                    continue
                tdef = rng.choice(lower)
            # Check room ceiling height vs monster height
            if r.ceil_h - r.floor_h < tdef.height + 16:
                continue

            pos = _random_spot_in_room(r, tracker, tdef.radius, rng, attempts=24)
            if pos is None:
                continue
            ang = _angle_deg(pos, start_pt)

            # Authentic Doom skill flag distribution!
            if i < max(1, int(base_count * 0.50)):
                flags = MTF_EASY | MTF_MEDIUM | MTF_HARD
                c_easy += 1
                c_med += 1
                c_hard += 1
            elif i < max(1, int(base_count * 0.80)):
                flags = MTF_MEDIUM | MTF_HARD
                c_med += 1
                c_hard += 1
            else:
                flags = MTF_HARD
                c_hard += 1

            things.append(Thing(pos[0], pos[1], ang, tdef.type_id, flags))
            tracker.register(pos[0], pos[1], tdef.radius)
            total_hp += tdef.hp
            if tdef.tier == 4:
                placed_boss = True

    return total_hp, c_easy, c_med, c_hard


def _place_ammo_health_decor(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    placed_weapons: list[int],
    total_monster_hp: int,
    tracker: PlacementTracker,
    things: list[Thing],
    rng: random.Random,
) -> None:
    """Place ammo proportional to HP budget, health/armor, radsuits near hazards, barrels, and decor."""
    ammo_mult = {"scarce": 1.15, "standard": 1.75, "generous": 2.65}[config.ammo_balance]
    health_mult = {"scarce": 0.6, "standard": 1.0, "generous": 1.65}[config.health_balance]

    non_secret = [r for r in plan.rooms if r.role != "secret"]
    if not non_secret:
        return

    # Ensure player gets at least a starter ammo cache even on 0-monster tours
    target_ammo_value = max(600, int(total_monster_hp * ammo_mult))
    ammo_choices: list[tuple[int, int]] = [(2007, 100), (2008, 240), (2048, 500), (2049, 1200)]
    if 2003 in placed_weapons:
        ammo_choices.extend([(2010, 180), (2046, 900)])
    if 2004 in placed_weapons or 2006 in placed_weapons:
        ammo_choices.extend([(2047, 360), (17, 1800)])

    ammo_sum = 0
    attempts = 0
    while ammo_sum < target_ammo_value and attempts < 200:
        attempts += 1
        r = rng.choice(non_secret)
        t_id, val = rng.choice(ammo_choices)
        pos = _random_spot_in_room(r, tracker, 18, rng, attempts=12, prefer_edge=True)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 18)
            ammo_sum += val

    # Health & Armor scaled by room count & monster HP
    med_count = max(2, int(round((len(non_secret) * 0.75 + total_monster_hp / 900.0) * health_mult)))
    med_count = min(48, med_count)
    for i in range(med_count):
        r = rng.choice(non_secret)
        if i % 4 == 0:
            t_id = 2012  # Medikit
        elif i % 4 == 1:
            t_id = 2011  # Stimpack
        elif i % 4 == 2:
            t_id = 2014  # Health bonus
        else:
            t_id = 2018 if rng.random() < 0.7 else 2015  # Green armor or bonus
        pos = _random_spot_in_room(r, tracker, 18, rng, attempts=12, prefer_edge=True)
        if pos:
            things.append(Thing(pos[0], pos[1], 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(pos[0], pos[1], 18)

    # Radiation suits beside every hazard chamber!
    for r in non_secret:
        if r.has_hazard:
            pos = _random_spot_in_room(r, tracker, 18, rng, attempts=16, prefer_edge=True)
            if pos:
                things.append(Thing(pos[0], pos[1], 0, 2025, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                tracker.register(pos[0], pos[1], 18)

    # Explosive barrels
    if config.include_barrels:
        for r in non_secret:
            if r.role == "start":
                continue
            barrel_n = rng.choice((0, 0, 1, 2, 3)) if r.theme_name in ("techbase", "industrial") else rng.choice((0, 0, 1))
            for _ in range(barrel_n):
                pos = _random_spot_in_room(r, tracker, 14, rng, attempts=12, prefer_edge=True)
                if pos:
                    things.append(Thing(pos[0], pos[1], 0, 2035, MTF_EASY | MTF_MEDIUM | MTF_HARD))
                    tracker.register(pos[0], pos[1], 14)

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
        # Reserve 48-unit bubble so monsters/items never block entry or telefrag players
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
) -> tuple[int, int, int, int]:
    """Spawn 1-3 monsters (radius <= 30) inside every ambush trap closet facing the doorway."""
    density_mult = DIFFICULTY_CURVE[config.monster_density]
    if density_mult <= 0.0 or not geom.traps:
        return 0, 0, 0, 0

    rooms_by_id = {r.room_id: r for r in plan.rooms}
    total_hp = 0
    c_easy = 0
    c_med = 0
    c_hard = 0

    for t_info in geom.traps:
        rm = rooms_by_id[t_info.room_id]
        pool = get_monster_pool(config.game, config.monster_tier, max(1, rm.zone), False)
        closet_pool = [m for m in pool if m.radius <= 30 and m.height <= 64]
        if not closet_pool:
            closet_pool = [m for m in get_monster_pool(config.game, "low", 0, False) if m.radius <= 30]
        if not closet_pool:
            continue

        count = 1 if config.monster_density == "low" else (2 if config.monster_density == "medium" else 3)
        # Pick spread-out closet cells
        xs = sorted({c[0] for c in t_info.closet_cells})
        ys = sorted({c[1] for c in t_info.closet_cells})
        spots: list[tuple[int, int]] = []
        if len(xs) >= 3 and len(ys) >= 3:
            mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
            candidates = [(mx, my), (xs[0], my), (xs[-1], my)]
            for gx, gy in candidates:
                spots.append((gx * MICRO_CELL + 16, gy * MICRO_CELL + 16))
        else:
            for gx, gy in t_info.closet_cells:
                spots.append((gx * MICRO_CELL + 16, gy * MICRO_CELL + 16))

        for i in range(min(count, len(spots))):
            tdef = rng.choice(closet_pool)
            px, py = spots[i]
            if i == 0:
                flags = MTF_EASY | MTF_MEDIUM | MTF_HARD
                c_easy += 1
                c_med += 1
                c_hard += 1
            elif i == 1:
                flags = MTF_MEDIUM | MTF_HARD
                c_med += 1
                c_hard += 1
            else:
                flags = MTF_HARD
                c_hard += 1
            things.append(Thing(px, py, t_info.facing_angle, tdef.type_id, flags))
            tracker.register(px, py, tdef.radius)
            total_hp += tdef.hp

    return total_hp, c_easy, c_med, c_hard


def _place_setpiece_rewards(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    tracker: PlacementTracker,
    things: list[Thing],
) -> None:
    """Reward players for climbing spiral tower overlook balconies."""
    rewards = [2019, 2013, 2004 if config.game == "doom1" else 82, 2012]
    idx = 0
    for r in plan.rooms:
        if r.role == "spiral_tower" and r.room_id in geom.pedestal_positions:
            bx, by = geom.pedestal_positions[r.room_id]
            t_id = rewards[idx % len(rewards)]
            things.append(Thing(bx, by, 0, t_id, MTF_EASY | MTF_MEDIUM | MTF_HARD))
            tracker.register(bx, by, 20)
            idx += 1


def populate_entities(
    plan: LayoutPlan,
    geom: BuiltGeometry,
    config: MapConfig,
    map_index: int,
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
) -> tuple[list[Thing], tuple[int, int], int, int, int]:
    """Place all map entities with collision clearance and balanced combat resources."""
    tracker = PlacementTracker(placed=[], geom=geom)
    things: list[Thing] = []

    start_pos = _place_starts(plan, geom, config, tracker, things)
    _place_teleporter_dests(plan, geom, tracker, things)
    _place_keys(plan, geom, tracker, things)
    _place_setpiece_rewards(plan, geom, config, tracker, things)
    placed_weapons = _place_weapons_and_secrets(plan, geom, config, tracker, things, rng)
    total_hp, c_easy, c_med, c_hard = _place_monsters(
        plan, geom, config, map_index, tracker, things, rng, room_overrides=room_overrides
    )
    trap_hp, t_easy, t_med, t_hard = _place_trap_monsters(
        plan, geom, config, tracker, things, rng
    )
    total_hp += trap_hp
    c_easy += t_easy
    c_med += t_med
    c_hard += t_hard
    _place_ammo_health_decor(
        plan, geom, config, placed_weapons, total_hp, tracker, things, rng
    )
    return things, start_pos, c_easy, c_med, c_hard
