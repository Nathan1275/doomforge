"""Read-only playability diagnostics, combat/resource heatmaps, chokepoints, and sightlines."""

from __future__ import annotations

import math
from typing import Any

from .map_data import MTF_HARD, MTF_MEDIUM, MapData, RoomMeta
from .things_catalog import get_thing_def

# Combat heat ramp (low -> high HP density)
_COMBAT_STOPS: tuple[tuple[float, tuple[int, int, int]], ...] = (
    (0.0, (32, 42, 56)),     # #202a38
    (0.35, (45, 90, 123)),   # #2d5a7b
    (0.70, (217, 138, 30)),  # #d98a1e
    (1.0, (224, 49, 49)),    # #e03131
)

# Resource richness ramp (low -> high supplies)
_RESOURCE_STOPS: tuple[tuple[float, tuple[int, int, int]], ...] = (
    (0.0, (28, 36, 48)),     # #1c2430
    (0.35, (30, 96, 115)),   # #1e6073
    (0.70, (32, 168, 123)),  # #20a87b
    (1.0, (64, 217, 123)),   # #40d97b
)

# Approximate damage value included with weapon pickups
_WEAPON_BONUS_AMMO: dict[int, int] = {
    2001: 240,   # Shotgun (8 shells)
    82: 240,     # Super Shotgun (8 shells)
    2002: 200,   # Chaingun (20 bullets)
    2003: 180,   # Rocket Launcher (2 rockets)
    2004: 720,   # Plasma Gun (40 cells)
    2006: 720,   # BFG9000 (40 cells)
}


def _lerp_color(stops: tuple[tuple[float, tuple[int, int, int]], ...], t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1 or i == len(stops) - 2:
            span = (t1 - t0) or 1.0
            u = max(0.0, min(1.0, (t - t0) / span))
            r = int(round(c0[0] + (c1[0] - c0[0]) * u))
            g = int(round(c0[1] + (c1[1] - c0[1]) * u))
            b = int(round(c0[2] + (c1[2] - c0[2]) * u))
            return f"#{r:02x}{g:02x}{b:02x}"
    r, g, b = stops[-1][1]
    return f"#{r:02x}{g:02x}{b:02x}"


def _assign_room_id(x: int, y: int, rooms: list[RoomMeta]) -> int | None:
    """Assign a world point to its containing room, or nearest room center within 192u."""
    for rm in rooms:
        if rm.x0 <= x <= rm.x1 and rm.y0 <= y <= rm.y1:
            return rm.room_id
    best_rid: int | None = None
    best_d2 = 192.0 * 192.0
    for rm in rooms:
        dx = x - rm.cx
        dy = y - rm.cy
        d2 = dx * dx + dy * dy
        if d2 <= best_d2:
            best_d2 = d2
            best_rid = rm.room_id
    return best_rid


def _corridor_center(cm: dict[str, Any], rooms_by_id: dict[int, RoomMeta]) -> tuple[float, float]:
    boxes = cm.get("slice_boxes") or ()
    if boxes:
        mid = boxes[len(boxes) // 2]
        return ((mid[0] + mid[2]) * 0.5, (mid[1] + mid[3]) * 0.5)
    ra = rooms_by_id.get(int(cm.get("room_a", -1)))
    rb = rooms_by_id.get(int(cm.get("room_b", -1)))
    if ra and rb:
        return ((ra.cx + rb.cx) * 0.5, (ra.cy + rb.cy) * 0.5)
    return (0.0, 0.0)


def analyze_map(map_data: MapData) -> dict[str, Any]:
    """Perform pure read-only playability diagnostics on a generated MapData."""
    rooms = map_data.rooms
    rooms_by_id = {rm.room_id: rm for rm in rooms}

    room_metrics: dict[int, dict[str, Any]] = {}
    for rm in rooms:
        area_sq_k = rm.effective_area_units / 65536.0
        room_metrics[rm.room_id] = {
            "room_id": rm.room_id,
            "name": rm.name,
            "zone": int(rm.zone),
            "role": rm.role,
            "area_sq_k": round(area_sq_k, 2),
            "monster_count_med": 0,
            "monster_count_hard": 0,
            "monster_hp_med": 0,
            "monster_hp_hard": 0,
            "hp_density": 0.0,
            "ammo_damage": 0,
            "health_value": 0,
            "armor_value": 0,
            "weapons": [],
            "resource_score": 0.0,
            "heat_norm": 0.0,
            "resource_norm": 0.0,
            "heat_color": _lerp_color(_COMBAT_STOPS, 0.0),
            "resource_color": _lerp_color(_RESOURCE_STOPS, 0.0),
        }

    # Accumulate entity stats into owning rooms
    for th in map_data.things:
        tdef = get_thing_def(th.type_id)
        if tdef is None:
            continue
        rid = _assign_room_id(th.x, th.y, rooms)
        if rid is None or rid not in room_metrics:
            continue
        m = room_metrics[rid]
        cat = tdef.category
        if cat == "monster":
            if th.flags & MTF_MEDIUM:
                m["monster_count_med"] += 1
                m["monster_hp_med"] += tdef.hp
            if th.flags & MTF_HARD:
                m["monster_count_hard"] += 1
                m["monster_hp_hard"] += tdef.hp
        elif cat == "ammo":
            m["ammo_damage"] += tdef.damage_value
        elif cat == "weapon":
            if tdef.name not in m["weapons"]:
                m["weapons"].append(tdef.name)
            m["ammo_damage"] += _WEAPON_BONUS_AMMO.get(th.type_id, 0)
        elif cat == "health":
            m["health_value"] += tdef.damage_value
        elif cat == "armor":
            m["armor_value"] += tdef.damage_value
        elif cat == "powerup":
            m["health_value"] += tdef.damage_value

    # Compute per-room densities & normalized heatmaps
    max_density = 0.0
    max_res = 0.0
    for m in room_metrics.values():
        denom = max(1.0, float(m["area_sq_k"]))
        dens = m["monster_hp_hard"] / denom
        res_score = (m["ammo_damage"] / 300.0) + ((m["health_value"] + 0.5 * m["armor_value"]) / 25.0)
        m["hp_density"] = round(dens, 1)
        m["resource_score"] = round(res_score, 2)
        if dens > max_density:
            max_density = dens
        if res_score > max_res:
            max_res = res_score

    for m in room_metrics.values():
        h_norm = (m["hp_density"] / max_density) if max_density > 0.0 else 0.0
        r_norm = (m["resource_score"] / max_res) if max_res > 0.0 else 0.0
        m["heat_norm"] = round(h_norm, 3)
        m["resource_norm"] = round(r_norm, 3)
        m["heat_color"] = _lerp_color(_COMBAT_STOPS, h_norm)
        m["resource_color"] = _lerp_color(_RESOURCE_STOPS, r_norm)

    # Per-zone summaries
    zones_map: dict[int, dict[str, Any]] = {}
    for m in room_metrics.values():
        z = m["zone"]
        zs = zones_map.setdefault(z, {
            "zone": z,
            "rooms": 0,
            "monster_count_med": 0,
            "monster_count_hard": 0,
            "monster_hp_med": 0,
            "monster_hp_hard": 0,
            "ammo_damage": 0,
            "ammo_ratio_med": 0.0,
            "ammo_ratio_hard": 0.0,
            "health_value": 0,
            "armor_value": 0,
            "heal_per_1k_hp": 0.0,
        })
        zs["rooms"] += 1
        zs["monster_count_med"] += m["monster_count_med"]
        zs["monster_count_hard"] += m["monster_count_hard"]
        zs["monster_hp_med"] += m["monster_hp_med"]
        zs["monster_hp_hard"] += m["monster_hp_hard"]
        zs["ammo_damage"] += m["ammo_damage"]
        zs["health_value"] += m["health_value"]
        zs["armor_value"] += m["armor_value"]

    zone_summaries: list[dict[str, Any]] = []
    for z in sorted(zones_map.keys()):
        zs = zones_map[z]
        hp_m = zs["monster_hp_med"]
        hp_h = zs["monster_hp_hard"]
        zs["ammo_ratio_med"] = round(zs["ammo_damage"] / hp_m, 2) if hp_m > 0 else 0.0
        zs["ammo_ratio_hard"] = round(zs["ammo_damage"] / hp_h, 2) if hp_h > 0 else 0.0
        eff_heal = zs["health_value"] + 0.5 * zs["armor_value"]
        zs["heal_per_1k_hp"] = round((eff_heal / hp_h) * 1000.0, 1) if hp_h > 0 else 0.0
        zone_summaries.append(zs)

    # Chokepoint detection across corridors
    chokepoints: list[dict[str, Any]] = []
    for cm in map_data.corridor_meta:
        ek = str(cm.get("edge_key", ""))
        ra_id = int(cm.get("room_a", -1))
        rb_id = int(cm.get("room_b", -1))
        width_u = int(cm.get("width_units", 128))
        kind = str(cm.get("kind", "mst"))
        kc = cm.get("key_color")
        has_bar = bool(cm.get("has_bar"))
        ma = room_metrics.get(ra_id)
        mb = room_metrics.get(rb_id)
        comb_dens = ((ma["hp_density"] if ma else 0.0) + (mb["hp_density"] if mb else 0.0)) * 0.5

        reasons: list[str] = []
        score = 0.0
        if width_u <= 64:
            reasons.append("Narrow 64u")
            score += 2.0
        if kind == "mst" and (kc or has_bar):
            reasons.append(f"Locked MST ({kc.title() if kc else 'Bar'})")
            score += 2.5
        elif kind == "mst":
            score += 0.5
        if comb_dens >= 160.0:
            reasons.append(f"High pressure ({comb_dens:.0f} HP/k)")
            score += comb_dens / 140.0
        if reasons:
            cx, cy = _corridor_center(cm, rooms_by_id)
            sev = "high" if score >= 3.2 else "medium"
            chokepoints.append({
                "edge_key": ek,
                "room_a": ra_id,
                "room_b": rb_id,
                "x": round(cx, 1),
                "y": round(cy, 1),
                "severity": sev,
                "reason": ", ".join(reasons),
                "_score": score,
            })
    chokepoints.sort(key=lambda c: (-c["_score"], c["edge_key"]))
    chokepoints = chokepoints[:8]
    for cp in chokepoints:
        cp.pop("_score", None)

    # Sightlines: corridor spans + large room major spans
    sightlines: list[dict[str, Any]] = []
    for cm in map_data.corridor_meta:
        boxes = cm.get("slice_boxes") or ()
        if len(boxes) < 2:
            continue
        p0 = ((boxes[0][0] + boxes[0][2]) * 0.5, (boxes[0][1] + boxes[0][3]) * 0.5)
        p1 = ((boxes[-1][0] + boxes[-1][2]) * 0.5, (boxes[-1][1] + boxes[-1][3]) * 0.5)
        length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if length >= 512.0:
            sightlines.append({
                "x0": round(p0[0], 1),
                "y0": round(p0[1], 1),
                "x1": round(p1[0], 1),
                "y1": round(p1[1], 1),
                "length": int(round(length)),
                "label": f"{int(round(length))}u",
                "room_a": int(cm.get("room_a", -1)),
                "room_b": int(cm.get("room_b", -1)),
            })

    for rm in rooms:
        w = rm.x1 - rm.x0
        h = rm.y1 - rm.y0
        if max(w, h) >= 576:
            if w >= h:
                p0, p1 = (rm.x0 + 32, rm.cy), (rm.x1 - 32, rm.cy)
                length = max(0, w - 64)
            else:
                p0, p1 = (rm.cx, rm.y0 + 32), (rm.cx, rm.y1 - 32)
                length = max(0, h - 64)
            if length >= 512:
                sightlines.append({
                    "x0": float(p0[0]),
                    "y0": float(p0[1]),
                    "x1": float(p1[0]),
                    "y1": float(p1[1]),
                    "length": int(length),
                    "label": f"{int(length)}u",
                    "room_a": rm.room_id,
                    "room_b": rm.room_id,
                })

    sightlines.sort(key=lambda s: -s["length"])
    sightlines = sightlines[:8]

    # Overall summary & grading
    total_hp_med = sum(m["monster_hp_med"] for m in room_metrics.values())
    total_hp_hard = sum(m["monster_hp_hard"] for m in room_metrics.values())
    total_ammo = sum(m["ammo_damage"] for m in room_metrics.values())
    total_heal = sum(m["health_value"] + 0.5 * m["armor_value"] for m in room_metrics.values())
    total_area_k = sum(max(0.1, float(m["area_sq_k"])) for m in room_metrics.values())

    ammo_ratio_med = round(total_ammo / total_hp_med, 2) if total_hp_med > 0 else 0.0
    ammo_ratio_hard = round(total_ammo / total_hp_hard, 2) if total_hp_hard > 0 else 0.0
    heal_per_1k_hp = round((total_heal / total_hp_hard) * 1000.0, 1) if total_hp_hard > 0 else 0.0
    avg_hp_density = round(total_hp_hard / total_area_k, 1) if total_area_k > 0 else 0.0
    max_sightline = max((s["length"] for s in sightlines), default=0)

    hotspot = max(room_metrics.values(), key=lambda m: m["hp_density"], default=None)
    hotspot_id = hotspot["room_id"] if (hotspot and hotspot["hp_density"] > 0) else None
    hotspot_name = hotspot["name"] if hotspot_id is not None else "None"

    # Multiplayer / mode metrics
    game_mode = str(getattr(map_data, "game_mode", "singleplayer") or "singleplayer")
    dm_pts = [(th.x, th.y) for th in map_data.things if th.type_id == 11]
    dm_start_count = len(dm_pts)
    dm_min_spacing = 0
    if len(dm_pts) >= 2:
        dm_min_spacing = int(round(min(
            math.hypot(dm_pts[i][0] - dm_pts[j][0], dm_pts[i][1] - dm_pts[j][1])
            for i in range(len(dm_pts))
            for j in range(i + 1, len(dm_pts))
        )))
    coop_start_count = sum(1 for th in map_data.things if th.type_id in (1, 2, 3, 4))
    mp_extra_monsters = int(getattr(map_data.stats, "mp_extra_monsters", 0)) if map_data.stats else 0
    weapon_types = len({
        th.type_id for th in map_data.things
        if (td := get_thing_def(th.type_id)) is not None and td.category == "weapon"
    })
    loop_count = sum(1 for cm in map_data.corridor_meta if cm.get("kind") == "loop")

    alerts: list[dict[str, Any]] = []
    score = 100
    if game_mode == "deathmatch" and total_hp_hard == 0:
        if dm_start_count < 4:
            alerts.append({
                "severity": "warn",
                "message": f"Only {dm_start_count} Deathmatch starts placed (target 8–12).",
                "room_id": None,
                "edge_key": None,
            })
            score -= 28
        elif dm_start_count < 8:
            alerts.append({
                "severity": "info",
                "message": f"{dm_start_count} Deathmatch starts placed (8+ recommended for lively FFA).",
                "room_id": None,
                "edge_key": None,
            })
            score -= 8
        if len(dm_pts) >= 2 and dm_min_spacing < 256:
            alerts.append({
                "severity": "warn",
                "message": f"Tight DM spawn spacing ({dm_min_spacing}u < 256u).",
                "room_id": None,
                "edge_key": None,
            })
            score -= 14
        if weapon_types < 3:
            alerts.append({
                "severity": "warn",
                "message": f"Limited DM weapon variety ({weapon_types} weapon types).",
                "room_id": None,
                "edge_key": None,
            })
            score -= 16
        if loop_count < 1 and len(rooms) >= 4:
            alerts.append({
                "severity": "info",
                "message": "Few looping paths detected — raise Loop Factor for better DM flow.",
                "room_id": None,
                "edge_key": None,
            })
            score -= 10
    elif total_hp_hard > 0:
        if ammo_ratio_hard < 1.35:
            alerts.append({
                "severity": "warn",
                "message": f"Low overall ammo ratio on Hard ({ammo_ratio_hard:.2f}x). Increase Ammo Balance.",
                "room_id": None,
                "edge_key": None,
            })
            score -= 22
        elif ammo_ratio_hard < 1.70:
            alerts.append({
                "severity": "info",
                "message": f"Tight ammo economy on Hard ({ammo_ratio_hard:.2f}x) — encourages infighting.",
                "room_id": None,
                "edge_key": None,
            })
            score -= 8

        for zs in zone_summaries:
            if zs["monster_hp_hard"] >= 300 and zs["ammo_ratio_hard"] < 1.10:
                z_rooms = [r.room_id for r in rooms if r.zone == zs["zone"]]
                alerts.append({
                    "severity": "warn",
                    "message": f"Zone {zs['zone']} ammo ratio is low ({zs['ammo_ratio_hard']:.2f}x for {zs['monster_hp_hard']} HP).",
                    "room_id": z_rooms[0] if z_rooms else None,
                    "edge_key": None,
                })
                score -= 12

        if heal_per_1k_hp < 45.0:
            alerts.append({
                "severity": "warn",
                "message": f"Scarce healing ({heal_per_1k_hp:.0f} per 1k HP). Consider raising Health Balance.",
                "room_id": None,
                "edge_key": None,
            })
            score -= 16
        elif heal_per_1k_hp > 450.0:
            alerts.append({
                "severity": "info",
                "message": f"Abundant healing ({heal_per_1k_hp:.0f} per 1k HP) makes encounters forgiving.",
                "room_id": None,
                "edge_key": None,
            })
            score -= 4

        if hotspot is not None and hotspot["hp_density"] > 450.0:
            alerts.append({
                "severity": "warn" if hotspot["hp_density"] > 700.0 else "info",
                "message": f"Extreme combat density in {hotspot['name']} ({hotspot['hp_density']:.0f} HP/k).",
                "room_id": hotspot["room_id"],
                "edge_key": None,
            })
            score -= 10 if hotspot["hp_density"] > 700.0 else 4

    high_chokes = [cp for cp in chokepoints if cp["severity"] == "high"]
    if len(high_chokes) >= 4:
        alerts.append({
            "severity": "info",
            "message": f"{len(high_chokes)} high-pressure chokepoints detected; consider wider corridors or loops.",
            "room_id": None,
            "edge_key": high_chokes[0]["edge_key"],
        })
        score -= 8

    score = max(0, min(100, score))
    if score >= 88:
        grade = "A"
    elif score >= 74:
        grade = "B"
    elif score >= 58:
        grade = "C"
    else:
        grade = "D"

    summary = {
        "grade": grade,
        "score": score,
        "game_mode": game_mode,
        "dm_start_count": dm_start_count,
        "dm_min_spacing": dm_min_spacing,
        "coop_start_count": coop_start_count,
        "mp_extra_monsters": mp_extra_monsters,
        "total_hp_med": total_hp_med,
        "total_hp_hard": total_hp_hard,
        "ammo_ratio_med": ammo_ratio_med,
        "ammo_ratio_hard": ammo_ratio_hard,
        "heal_per_1k_hp": heal_per_1k_hp,
        "avg_hp_density": avg_hp_density,
        "max_sightline": max_sightline,
        "chokepoint_count": len(chokepoints),
        "hotspot_room_id": hotspot_id,
        "hotspot_room_name": hotspot_name,
        "alerts": alerts,
    }

    return {
        "room_metrics": room_metrics,
        "zone_summaries": zone_summaries,
        "chokepoints": chokepoints,
        "sightlines": sightlines,
        "summary": summary,
    }


def compute_balance_autofix(
    config: Any,
    map_data: MapData,
    map_index: int = 0,
) -> tuple[Any, list[str]]:
    """Return a tuned copy of MapConfig and human-readable change list addressing diagnostics alerts."""
    from .config import PROTECTED_ROOM_ROLES, RoomOverride

    fixed = config.copy().validate()
    diag = map_data.diagnostics or analyze_map(map_data)
    summary = diag.get("summary") or {}
    zone_summaries = diag.get("zone_summaries") or []
    chokepoints = diag.get("chokepoints") or []
    room_metrics = diag.get("room_metrics") or {}
    changes: list[str] = []

    ammo_steps = ("scarce", "standard", "generous")
    health_steps = ("scarce", "standard", "generous")
    total_hp_hard = int(summary.get("total_hp_hard", 0))

    # 1. Ammo economy tuning
    if total_hp_hard > 0:
        low_zone_ammo = any(
            int(zs.get("monster_hp_hard", 0)) >= 300 and float(zs.get("ammo_ratio_hard", 0.0)) < 1.15
            for zs in zone_summaries
        )
        if float(summary.get("ammo_ratio_hard", 0.0)) < 1.70 or low_zone_ammo:
            if fixed.ammo_balance in ammo_steps and fixed.ammo_balance != "generous":
                old_ammo = fixed.ammo_balance
                new_ammo = ammo_steps[ammo_steps.index(old_ammo) + 1]
                fixed.ammo_balance = new_ammo
                changes.append(f"Ammo balance: {old_ammo} -> {new_ammo}")

        # 2. Health economy tuning
        heal_per_1k = float(summary.get("heal_per_1k_hp", 0.0))
        if heal_per_1k < 55.0:
            if fixed.health_balance in health_steps and fixed.health_balance != "generous":
                old_hp = fixed.health_balance
                new_hp = health_steps[health_steps.index(old_hp) + 1]
                fixed.health_balance = new_hp
                changes.append(f"Health balance: {old_hp} -> {new_hp}")
        elif heal_per_1k > 450.0 and fixed.health_balance == "generous":
            fixed.health_balance = "standard"
            changes.append("Health balance: generous -> standard")

    # 3. Chokepoint relief (widen narrow 64u corridors or add loops)
    high_chokes = [cp for cp in chokepoints if cp.get("severity") == "high"]
    has_narrow = any("Narrow 64u" in str(cp.get("reason", "")) for cp in chokepoints)
    if len(high_chokes) >= 4 or has_narrow:
        if fixed.corridor_width < 128:
            fixed.corridor_width = 128
            changes.append("Corridor width: 64u -> 128u")
        elif fixed.loop_factor < 0.35:
            old_loop = fixed.loop_factor
            fixed.loop_factor = min(0.45, round(old_loop + 0.12, 2))
            changes.append(f"Loop factor: {old_loop:.2f} -> {fixed.loop_factor:.2f}")

    # 4. Extreme hotspot relief on the hottest non-protected room
    if total_hp_hard > 0 and room_metrics:
        candidates = [
            m for m in room_metrics.values()
            if m.get("role") not in PROTECTED_ROOM_ROLES and float(m.get("hp_density", 0.0)) > 700.0
        ]
        if candidates:
            hottest = max(candidates, key=lambda m: float(m.get("hp_density", 0.0)))
            rid = int(hottest["room_id"])
            r_ovs = fixed.get_room_overrides(map_index)
            existing = r_ovs.get(rid)
            cur_scale = float(existing.monster_scale) if existing is not None else 1.0
            target_scale = min(cur_scale, 0.75)
            if target_scale < cur_scale - 1e-6 or existing is None:
                if existing is not None:
                    ov = existing.copy()
                else:
                    ov = RoomOverride(room_id=rid)
                ov.monster_scale = target_scale
                ov.normalize()
                fixed.set_room_override(map_index, ov)
                changes.append(f"Reduced monster scale in {hottest['name']} to {target_scale:.2f}x")

    fixed.validate()
    return fixed, changes

