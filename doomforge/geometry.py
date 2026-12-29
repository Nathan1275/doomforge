"""Micro-cell geometry builder (32-unit grid with exact 45-degree triangular chamfers).

Phase 23: Implementation helpers are organized in `doomforge/geom/` (`types.py`,
`archetypes.py`, `mechanics.py`). All symbols remain re-exported here for compatibility.
"""

from __future__ import annotations

import random
from typing import Any

from .config import LIGHT_MOOD_OFFSETS, MapConfig
from .corridors import CorridorStrip, WindowStrip
from .geom.archetypes import (
    _stamp_octagon_corners,
    _stamp_pillars,
    _stamp_skylight_or_light,
    _stamp_pedestal,
    _stamp_tiered_arena,
    _stamp_spiral_tower,
    _stamp_nukage_bridge,
    _stamp_room_silhouette_cutout,
    _stamp_wall_articulation,
    _stamp_overlook_hall,
    _stamp_boss_arena,
    _stamp_grand_plaza,
    _stamp_concentric_ring,
    _stamp_cross_bridge_hall,
    _stamp_watchtower_court,
    _stamp_flared_bastion,
    _stamp_causeway_nave,
    _stamp_cavern,
    _stamp_rotunda,
    _stamp_balcony_court,
    _stamp_computer_lab,
    _stamp_hazard_pit,
    _stamp_prefab_features,
    _stamp_courtyard_parapets,
)
from .geom.mechanics import (
    _stamp_bar_switch_alcove,
    _stamp_trap_closet,
    _place_teleporters,
    _stamp_exit_alcove,
    _stamp_secret_exit_alcove,
    _stamp_remote_switch_vault,
    _stamp_multi_switch_vault,
    _stamp_raising_bridge,
    _stamp_room_entry_traps,
    _apply_dynamic_lighting,
    _stamp_monster_cages_and_details,
    _stamp_vanilla_teleport_waves,
)
from .geom.types import (
    CellEntry,
    TagAllocator,
    DoorInfo,
    LiftInfo,
    TeleporterPadInfo,
    TrapClosetInfo,
    RemoteSwitchInfo,
    SwitchBarInfo,
    ExitAlcoveInfo,
    RaisingBridgeInfo,
    CrusherInfo,
    BuiltGeometry,
    _new_sector,
    _room_has_portal_near,
    _find_exterior_wall_niche,
    _find_open_pad_patch,
    _find_any_pad_patch,
    _niche_back_edges,
)
from .layout import LayoutPlan
from .map_data import (
    MICRO_CELL,
    RoomMeta,
    SECTOR_NORMAL,
    SECTOR_SECRET,
    SPECIAL_BOOM_DEEP_WATER,
    SPECIAL_BOOM_SCROLL_CARRY,
    SPECIAL_W1_FLOOR_LOWER_LOWEST,
    Sector,
)
from .themes import SKY_FLAT, get_theme


def build_geometry(
    plan: LayoutPlan,
    corridors: list[CorridorStrip],
    windows: list[WindowStrip],
    config: MapConfig,
    rng: random.Random,
    room_overrides: dict[int, Any] | None = None,
    *,
    force_secret_exit: bool = False,
) -> BuiltGeometry:
    """Stamp all rooms, setpieces, prefabs, corridors, doors, lifts, bars, bridges, crushers, traps, remote switches, teleporters, windows, and exits."""
    from .prefabs import get_prefab

    r_ov_map = room_overrides if room_overrides is not None else config.room_overrides
    tags = TagAllocator()
    sectors: list[Sector] = []
    cells: dict[tuple[int, int], CellEntry] = {}
    doors: dict[int, DoorInfo] = {}
    lifts: dict[int, LiftInfo] = {}
    bars: dict[int, SwitchBarInfo] = {}
    bridges: dict[int, RaisingBridgeInfo] = {}
    crushers: dict[int, CrusherInfo] = {}
    crusher_triggers: dict[int, CrusherInfo] = {}
    teleporters: dict[int, TeleporterPadInfo] = {}
    traps: list[TrapClosetInfo] = []
    trap_doors: dict[int, TrapClosetInfo] = {}
    trap_triggers: dict[int, TrapClosetInfo] = {}
    remote_switches: dict[int, RemoteSwitchInfo] = {}
    remote_doors: dict[int, RemoteSwitchInfo] = {}
    window_sectors: set[int] = set()
    cell_theme: dict[int, str] = {}
    sector_wall_tex: dict[int, str] = {}
    room_main_sector: dict[int, int] = {}
    room_wall_tex: dict[int, str] = {}
    room_wall_sec_tex: dict[int, str] = {}
    pedestal_positions: dict[int, tuple[int, int]] = {}
    room_pedestal_sector: dict[int, int] = {}
    pillar_cells: dict[int, set[tuple[int, int]]] = {}
    hazard_cells: dict[int, set[tuple[int, int]]] = {}
    portal_cells_by_room: dict[int, set[tuple[int, int]]] = {r.room_id: set() for r in plan.rooms}
    door_markers: list[dict[str, Any]] = []
    lift_markers: list[dict[str, Any]] = []
    teleporter_links: list[dict[str, Any]] = []
    switch_bar_links: list[dict[str, Any]] = []
    remote_switch_links: list[dict[str, Any]] = []
    dropoff_markers: list[dict[str, Any]] = []
    multi_switch_puzzles: list[dict[str, Any]] = []
    trap_markers: list[dict[str, Any]] = []
    bridge_links: list[dict[str, Any]] = []
    crusher_markers: list[dict[str, Any]] = []
    stair_sector_count = 0
    setpiece_count = 0
    dynamic_light_count = 0
    parapet_count = 0
    walkover_trap_count = 0
    balcony_cells: dict[int, set[tuple[int, int]]] = {}
    boss_dais_pos: dict[int, tuple[int, int]] = {}
    shaped_room_count = 0
    overlook_count = 0
    boss_arena_count = 0
    udmf_overpass_count = 0
    udmf_water_pool_count = 0
    key_door_frame_count = 0
    monster_cage_count = 0
    wall_detail_count = 0
    cage_monster_positions: list[tuple[int, int, int, int]] = []
    teleport_wave_links: list[dict[str, Any]] = []
    key_door_beacons: list[tuple[int, int, str]] = []
    tp_wave_line_tags: dict[int, int] = {}

    base_light, outdoor_light = LIGHT_MOOD_OFFSETS[config.lighting]
    rooms_by_id = {r.room_id: r for r in plan.rooms}

    # Collect portal cells (first & last slice of each corridor, plus windows)
    for st in corridors:
        if not st.footprints:
            continue
        for c in st.footprints[0]:
            portal_cells_by_room[st.room_a_id].add(c)
        for c in st.footprints[-1]:
            portal_cells_by_room[st.room_b_id].add(c)
    for w in windows:
        for c in w.cells:
            portal_cells_by_room[w.room_a_id].add(c)
            portal_cells_by_room[w.room_b_id].add(c)

    # 1. Stamp rooms, setpieces & prefabs
    for r in plan.rooms:
        theme = get_theme(r.theme_name)
        wall_t = rng.choice(theme.wall_primary)
        sec_t = rng.choice(theme.wall_secondary)
        room_wall_tex[r.room_id] = wall_t
        room_wall_sec_tex[r.room_id] = sec_t

        ov = r_ov_map.get(r.room_id) if r_ov_map else None
        pf = get_prefab(r.prefab_name) if r.prefab_name else None
        if r.is_outdoor:
            floor_t = theme.outdoor_floor
            ceil_t = SKY_FLAT
            r.light = outdoor_light
            wall_t = theme.outdoor_wall
            room_wall_tex[r.room_id] = wall_t
        else:
            floor_t = rng.choice(theme.floor_primary)
            ceil_t = rng.choice(theme.ceil_primary)
            jitter = rng.choice((-16, 0, 0, 16))
            r.light = max(96, min(224, base_light + jitter))

        if r.role == "secret":
            special = SECTOR_SECRET
            role = "secret"
            r.light = max(96, base_light - 16)
        else:
            special = SECTOR_NORMAL
            role = "room"

        if pf is not None:
            if pf.light is not None:
                r.light = max(80, min(248, int(pf.light)))
            if r.role == "boss_arena" or r.is_boss_arena or r.role in ("grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court"):
                min_cd = 224
            elif r.role in ("spiral_tower", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
                min_cd = 192
            elif r.role == "cavern":
                min_cd = 144
            else:
                min_cd = 128
            r.ceil_h = max(r.floor_h + pf.ceil_delta, r.floor_h + min_cd)

        if ov is not None:
            if ov.light is not None:
                r.light = max(80, min(248, int(ov.light)))
            if ov.ceil_delta is not None:
                if r.role == "boss_arena" or r.is_boss_arena or r.role in ("grand_plaza", "concentric_ring", "cross_bridge_hall", "watchtower_court"):
                    min_cd = 224
                elif r.role in ("spiral_tower", "overlook_hall", "flared_bastion", "causeway_nave", "rotunda", "balcony_court"):
                    min_cd = 192
                elif r.role == "cavern":
                    min_cd = 144
                else:
                    min_cd = 128
                r.ceil_h = max(r.floor_h + ov.ceil_delta, r.floor_h + min_cd)

        main_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=r.floor_h,
            ceil_h=r.ceil_h,
            floor_tex=floor_t,
            ceil_tex=ceil_t,
            light=r.light,
            special=special,
            role=role,
            room_id=r.room_id,
            theme_name=r.theme_name,
            wall_tex=wall_t,
        )
        room_main_sector[r.room_id] = main_sid
        for gx in range(r.gx0, r.gx1):
            for gy in range(r.gy0, r.gy1):
                cells[(gx, gy)] = ("full", main_sid)

        r.cutout_rects = []
        r.shape_kind = "octagon" if r.is_octagon else "rect"

        _monumental_roles = (
            "grand_plaza", "concentric_ring", "cross_bridge_hall",
            "watchtower_court", "flared_bastion", "causeway_nave",
            "cavern", "rotunda", "balcony_court",
        )

        # Architectural details
        if r.is_octagon and r.role not in ("cavern", "rotunda", "balcony_court"):
            _stamp_octagon_corners(r, cells, main_sid, portal_cells_by_room[r.room_id])
        elif (
            config.include_shaped_rooms
            and r.role not in (
                "start", "exit", "secret", "boss_arena", "overlook_hall",
                "spiral_tower", "tiered_arena", "nukage_bridge", "computer_lab",
                "hazard_chamber",
            ) + _monumental_roles
            and not r.is_boss_arena
            and r.width_cells >= 12
            and r.height_cells >= 12
            and rng.random() < 0.70
        ):
            shape = _stamp_room_silhouette_cutout(r, main_sid, cells, portal_cells_by_room[r.room_id], rng)
            if shape:
                r.shape_kind = shape
                shaped_room_count += 1

        if r.has_pillars and not r.is_boss_arena and r.role not in ("boss_arena", "overlook_hall") + _monumental_roles:
            _stamp_pillars(r, cells, portal_cells_by_room[r.room_id], pillar_cells)

        pset = pillar_cells.get(r.room_id, set())

        # Setpiece & Monumental room archetypes
        if r.role == "boss_arena" or r.is_boss_arena:
            if _stamp_boss_arena(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                boss_arena_count += 1
        elif r.role == "grand_plaza":
            if _stamp_grand_plaza(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, portal_cells_by_room[r.room_id], pillar_cells,
            ):
                setpiece_count += 1
        elif r.role == "concentric_ring":
            if _stamp_concentric_ring(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                r.shape_kind = "octagon"
        elif r.role == "cross_bridge_hall":
            if _stamp_cross_bridge_hall(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, boss_dais_pos,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "watchtower_court":
            if _stamp_watchtower_court(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, balcony_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "flared_bastion":
            if _stamp_flared_bastion(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                r.shape_kind = "bevel_diag"
        elif r.role == "causeway_nave":
            if _stamp_causeway_nave(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pillar_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
        elif r.role == "cavern":
            if _stamp_cavern(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], pillar_cells, hazard_cells,
                config, rng,
            ):
                setpiece_count += 1
                r.shape_kind = "cavern"
        elif r.role == "rotunda":
            if _stamp_rotunda(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], balcony_cells, pedestal_positions,
                config,
            ):
                setpiece_count += 1
                r.shape_kind = "rotunda"
        elif r.role == "balcony_court":
            if _stamp_balcony_court(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
                portal_cells_by_room[r.room_id], balcony_cells, pillar_cells,
                config,
            ):
                setpiece_count += 1
                overlook_count += 1
        elif r.role == "overlook_hall":
            if _stamp_overlook_hall(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, balcony_cells,
                portal_cells_by_room[r.room_id],
            ):
                setpiece_count += 1
                overlook_count += 1
        elif r.role == "tiered_arena":
            _stamp_tiered_arena(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t,
            )
            setpiece_count += 1
        elif r.role == "spiral_tower":
            _stamp_spiral_tower(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, ceil_t, pedestal_positions, pillar_cells,
            )
            setpiece_count += 1
        elif r.role == "nukage_bridge":
            _stamp_nukage_bridge(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t, hazard_cells,
            )
            setpiece_count += 1
        elif r.role == "computer_lab":
            _stamp_computer_lab(
                r, cells, sectors, cell_theme, sector_wall_tex,
                r.theme_name, wall_t, floor_t, ceil_t, portal_cells_by_room[r.room_id],
            )
            setpiece_count += 1
        else:
            if r.has_hazard:
                _stamp_hazard_pit(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, wall_t, ceil_t, pset, hazard_cells,
                )

            if r.role in ("key_shrine", "secret"):
                _stamp_pedestal(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, wall_t, ceil_t, pedestal_positions, room_pedestal_sector, pset,
                )
            elif config.room_detail in ("balanced", "rich"):
                _stamp_skylight_or_light(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    floor_t, r.theme_name, wall_t, config, rng, pset,
                    portal_cells=portal_cells_by_room[r.room_id],
                )

        if not r.has_hazard and r.role not in ("start", "exit", "key_shrine", "secret") + _monumental_roles:
            _stamp_wall_articulation(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], pillar_cells,
                floor_t, ceil_t, wall_t, config, rng,
            )

        if pf is not None and (pf.features or getattr(pf, "grid_cells", None)) and r.role not in ("start", "exit", "key_shrine", "secret"):
            _stamp_prefab_features(
                r, pf.features, cells, sectors, cell_theme, sector_wall_tex,
                wall_t, floor_t, ceil_t, pillar_cells, hazard_cells,
                grid_cells=getattr(pf, "grid_cells", None),
                portal_cells=portal_cells_by_room[r.room_id],
            )

        if config.include_parapets and r.is_outdoor:
            if _stamp_courtyard_parapets(
                r, main_sid, cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], r.theme_name, wall_t,
            ):
                parapet_count += 1

    # 2. Stamp corridors, doors, security bars, lifts, crushers, and stairs
    pending_bars: list[tuple[int, int, int, tuple[int, int]]] = []  # (bar_id, tag, bar_sid, bar_pos)
    crusher_cap = 2 if config.size in ("large", "huge") else 1
    crushers_placed = 0
    pending_turn_chamfers: list[tuple[list[tuple[int, int]], set[tuple[int, int]], int]] = []
    for st in corridors:
        ra = rooms_by_id[st.room_a_id]
        rb = rooms_by_id[st.room_b_id]
        theme_name = ra.theme_name
        theme = get_theme(theme_name)
        corr_wall = rng.choice(theme.corridor_wall)
        corr_floor = rng.choice(theme.corridor_floor)
        corr_ceil = rng.choice(theme.corridor_ceil)
        door_tex = rng.choice(theme.door_tex)

        height_to_sid: dict[tuple[int, int, bool], int] = {}
        lift_set = set(st.lift_slices)
        lift_sid: int | None = None
        lift_cells_all: list[tuple[int, int]] = []
        lift_tag = 0

        crusher_idx: int | None = None
        crusher_sid: int | None = None
        crusher_tag = 0
        crusher_trig_sids: dict[int, int] = {}
        crusher_cells_all: list[tuple[int, int]] = []

        if st.lift_slices:
            high_fl = max(ra.floor_h, rb.floor_h)
            low_fl = min(ra.floor_h, rb.floor_h)
            lift_tag = tags.next_tag()
            lift_ceil = max(st.slice_ceils[st.lift_slices[0]], high_fl + 128)
            lift_sid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=high_fl,
                ceil_h=lift_ceil,
                floor_tex=theme.lift_floor,
                ceil_tex=corr_ceil,
                light=min(224, base_light + 24),
                tag=lift_tag,
                role="lift",
                room_id=ra.room_id,
                theme_name=theme_name,
                wall_tex=theme.support_tex,
            )
        elif (
            config.include_crushers
            and not st.is_secret
            and not st.is_diagonal
            and crushers_placed < crusher_cap
            and len(st.footprints) >= 7
        ):
            for mid in range(2, len(st.footprints) - 2):
                idxs = (mid - 1, mid, mid + 1)
                if any(i in st.door_indices or i in st.bar_indices or i in lift_set for i in idxs):
                    continue
                fls = [st.step_heights[i] for i in idxs]
                if not (fls[0] == fls[1] == fls[2]):
                    continue
                sets = [set(st.footprints[i]) for i in idxs]
                if (sets[0] & sets[1]) or (sets[1] & sets[2]) or (sets[0] & sets[2]):
                    continue
                if any(c in cells for s in sets for c in s):
                    continue
                # Verify 3 consecutive slices travel along a straight axis
                cents = [
                    (sum(c[0] for c in sl) / len(sl), sum(c[1] for c in sl) / len(sl))
                    for sl in (st.footprints[mid - 1], st.footprints[mid], st.footprints[mid + 1])
                ]
                dx1, dy1 = cents[1][0] - cents[0][0], cents[1][1] - cents[0][1]
                dx2, dy2 = cents[2][0] - cents[1][0], cents[2][1] - cents[1][1]
                if (abs(dx1 * dy2 - dy1 * dx2) > 1e-4) or (dx1 * dx2 + dy1 * dy2 <= 0):
                    continue
                crusher_idx = mid
                c_fl = fls[1]
                crusher_tag = tags.next_tag()
                c_ceil = max(st.slice_ceils[mid], c_fl + 104)
                crusher_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=c_fl,
                    ceil_h=c_ceil,
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=theme.lift_floor,
                    light=min(224, base_light + 24),
                    tag=crusher_tag,
                    role="crusher",
                    room_id=ra.room_id,
                    theme_name=theme_name,
                    wall_tex=theme.support_tex,
                )
                for ti in (mid - 1, mid + 1):
                    crusher_trig_sids[ti] = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=c_fl,
                        ceil_h=st.slice_ceils[ti],
                        floor_tex=theme.pedestal_floor,
                        ceil_tex=corr_ceil,
                        light=min(224, base_light + 16),
                        role="crusher_trig",
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                break

        for idx, sl in enumerate(st.footprints):
            fl = st.step_heights[idx]
            cl = st.slice_ceils[idx]

            if idx in st.bar_indices:
                if any(c in cells and sectors[cells[c][-1]].role in ("door", "trap_door", "bar", "lift") for c in sl):
                    continue
                bar_id = st.bar_indices[idx]
                bar_tag = tags.next_tag()
                adj_ceil = max(cl, fl + 128)
                bar_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=fl + 80,
                    ceil_h=adj_ceil,
                    floor_tex=theme.pedestal_floor,
                    ceil_tex=corr_ceil,
                    light=min(224, base_light + 16),
                    tag=bar_tag,
                    role="bar",
                    room_id=ra.room_id,
                    theme_name=theme_name,
                    wall_tex=theme.bar_tex,
                )
                for c in sl:
                    cells[c] = ("full", bar_sid)
                mx = int(sum((c[0] + 0.5) * MICRO_CELL for c in sl) / len(sl))
                my = int(sum((c[1] + 0.5) * MICRO_CELL for c in sl) / len(sl))
                pending_bars.append((bar_id, bar_tag, bar_sid, (mx, my)))
                continue

            if idx in lift_set and lift_sid is not None:
                for c in sl:
                    if c not in cells:
                        cells[c] = ("full", lift_sid)
                        lift_cells_all.append(c)
                continue

            if crusher_idx is not None and crusher_sid is not None:
                if idx == crusher_idx:
                    for c in sl:
                        if c not in cells:
                            cells[c] = ("full", crusher_sid)
                            crusher_cells_all.append(c)
                    continue
                if idx in crusher_trig_sids:
                    tsid = crusher_trig_sids[idx]
                    for c in sl:
                        if c not in cells:
                            cells[c] = ("full", tsid)
                    continue

            stamped_door = False
            if idx in st.door_indices:
                key_color = st.door_indices[idx]

                def _door_slice_clear(cand_sl: list[tuple[int, int]]) -> bool:
                    for cx, cy in cand_sl:
                        if (cx, cy) in cells and sectors[cells[(cx, cy)][-1]].role in ("door", "trap_door", "bar", "lift"):
                            return False
                        for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nb = cells.get((cx + ox, cy + oy))
                            if nb is not None and sectors[nb[-1]].role in ("door", "trap_door"):
                                return False
                    return True

                target_sl = sl
                if not _door_slice_clear(target_sl):
                    if key_color is not None:
                        shifted_idx = idx + (1 if idx == 0 else -1)
                        if 0 <= shifted_idx < len(st.footprints) and _door_slice_clear(st.footprints[shifted_idx]):
                            target_sl = st.footprints[shifted_idx]
                        else:
                            target_sl = []
                    else:
                        target_sl = []

                if target_sl:
                    d_sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=fl,
                        ceil_h=fl,
                        floor_tex=corr_floor,
                        ceil_tex=corr_ceil,
                        light=max(112, base_light - 8),
                        role="door",
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                    if idx == 0:
                        sectors[room_main_sector[ra.room_id]].ceil_h = max(
                            sectors[room_main_sector[ra.room_id]].ceil_h, fl + 112
                        )
                    if idx == len(st.footprints) - 1:
                        sectors[room_main_sector[rb.room_id]].ceil_h = max(
                            sectors[room_main_sector[rb.room_id]].ceil_h, fl + 112
                        )

                    axis = "x" if (st.dir_start[0] != 0 if idx == 0 else st.dir_end[0] != 0) else "y"
                    parent_wall = room_wall_tex.get(ra.room_id, corr_wall)
                    d_info = DoorInfo(
                        sector_id=d_sid,
                        cells=list(target_sl),
                        key_color=key_color,
                        is_secret=st.is_secret,
                        axis=axis,
                        room_a_id=ra.room_id,
                        room_b_id=rb.room_id,
                        tex=parent_wall if st.is_secret else door_tex,
                        normal_wall_tex=parent_wall,
                    )
                    doors[d_sid] = d_info
                    for c in target_sl:
                        cells[c] = ("full", d_sid)
                    mx = int(sum((c[0] + 0.5) * MICRO_CELL for c in target_sl) / len(target_sl))
                    my = int(sum((c[1] + 0.5) * MICRO_CELL for c in target_sl) / len(target_sl))
                    door_markers.append({
                        "x": mx,
                        "y": my,
                        "key_color": key_color,
                        "is_secret": st.is_secret,
                    })
                    stamped_door = (target_sl is sl)

            if not stamped_door:
                prev_fl = st.step_heights[idx - 1] if idx > 0 else fl
                is_stair = (not lift_set) and (
                    (fl != prev_fl) or (idx + 1 < len(st.footprints) and st.step_heights[idx + 1] != fl)
                )
                if is_stair:
                    c_role = "stair"
                    c_fl_tex = theme.pedestal_floor
                elif st.connection_type == "archway":
                    c_role = "archway"
                    c_fl_tex = theme.pedestal_floor
                elif st.connection_type == "foyer":
                    c_role = "foyer"
                    c_fl_tex = theme.floor_secondary[0]
                else:
                    c_role = "corridor"
                    c_fl_tex = corr_floor
                key = (fl, cl, c_role)
                sid = height_to_sid.get(key)
                if sid is None:
                    sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=fl,
                        ceil_h=cl,
                        floor_tex=c_fl_tex,
                        ceil_tex=corr_ceil,
                        light=min(224, base_light) if c_role in ("archway", "foyer") else max(104, base_light - 16),
                        role=c_role,
                        room_id=ra.room_id,
                        theme_name=theme_name,
                        wall_tex=corr_wall,
                    )
                    height_to_sid[key] = sid
                    if is_stair:
                        stair_sector_count += 1
                is_turn_sq = (
                    st.connection_type == "corridor"
                    and not st.is_diagonal
                    and len(sl) > st.width_cells
                    and idx not in st.door_indices
                    and idx not in st.bar_indices
                    and idx not in lift_set
                    and idx != crusher_idx
                    and idx not in crusher_trig_sids
                )
                new_turn_cells: list[tuple[int, int]] = []
                for c in sl:
                    if c not in cells:
                        cells[c] = ("full", sid)
                        if is_turn_sq:
                            new_turn_cells.append(c)
                if is_turn_sq and len(new_turn_cells) >= 4:
                    pending_turn_chamfers.append((list(sl), set(new_turn_cells), sid))

        if st.is_diagonal and st.diag_triangles:
            tri_leg_offsets = {
                "SE": ((1, 0), (0, -1)),
                "NW": ((-1, 0), (0, 1)),
                "SW": ((-1, 0), (0, -1)),
                "NE": ((1, 0), (0, 1)),
            }
            excluded_tri_roles = ("door", "trap_door", "bar", "lift", "window")
            for (tx, ty), tri_kind, _s_idx in st.diag_triangles:
                if (tx, ty) in cells:
                    continue
                offs = tri_leg_offsets.get(tri_kind)
                if not offs:
                    continue
                n1 = (tx + offs[0][0], ty + offs[0][1])
                n2 = (tx + offs[1][0], ty + offs[1][1])
                e1 = cells.get(n1)
                e2 = cells.get(n2)
                if e1 is None or e2 is None or e1[0] != "full" or e2[0] != "full":
                    continue
                sid1, sid2 = e1[-1], e2[-1]
                if sectors[sid1].role in excluded_tri_roles or sectors[sid2].role in excluded_tri_roles:
                    continue
                if abs(sectors[sid1].floor_h - sectors[sid2].floor_h) > 24:
                    continue
                cells[(tx, ty)] = ("tri", tri_kind, sid1)

        if lift_sid is not None and lift_cells_all:
            lx = int(sum((c[0] + 0.5) * MICRO_CELL for c in lift_cells_all) / len(lift_cells_all))
            ly = int(sum((c[1] + 0.5) * MICRO_CELL for c in lift_cells_all) / len(lift_cells_all))
            lifts[lift_sid] = LiftInfo(
                sector_id=lift_sid,
                tag=lift_tag,
                low_floor=min(ra.floor_h, rb.floor_h),
                high_floor=max(ra.floor_h, rb.floor_h),
                cells=lift_cells_all,
                cx=lx,
                cy=ly,
            )
            lift_markers.append({"x": lx, "y": ly, "tag": lift_tag})

        if crusher_sid is not None and crusher_cells_all:
            cx_cr = int(sum((c[0] + 0.5) * MICRO_CELL for c in crusher_cells_all) / len(crusher_cells_all))
            cy_cr = int(sum((c[1] + 0.5) * MICRO_CELL for c in crusher_cells_all) / len(crusher_cells_all))
            c_info = CrusherInfo(
                sector_id=crusher_sid,
                tag=crusher_tag,
                cells=crusher_cells_all,
                trigger_sids=list(crusher_trig_sids.values()),
                cx=cx_cr,
                cy=cy_cr,
            )
            crushers[crusher_sid] = c_info
            for tsid in crusher_trig_sids.values():
                crusher_triggers[tsid] = c_info
            crusher_markers.append({"x": cx_cr, "y": cy_cr, "tag": crusher_tag})
            crushers_placed += 1

    # 2b. Phase 24: One-way dropoff loop shortcuts (elevated high ledge dropping >=48u to lower wing)
    if config.include_oneway_shortcuts:
        drop_placed = 0
        for st in corridors:
            if drop_placed >= 2:
                break
            if not st.edge.is_loop or st.is_secret or st.edge.key_color is not None or st.edge.switch_bar_id is not None:
                continue
            if st.bar_indices or st.lift_slices or len(st.footprints) < 2:
                continue
            # Skip locked doors (unlocked doors on loop chute are converted to open dropoff)
            if any(v is not None for v in st.door_indices.values()):
                continue
            ra = rooms_by_id[st.room_a_id]
            rb = rooms_by_id[st.room_b_id]
            if ra.zone != rb.zone or ra.role == "secret" or rb.role == "secret":
                continue
            valid_slices = []
            for sl in st.footprints:
                if not sl or any(c not in cells for c in sl):
                    valid_slices = []
                    break
                if any(sectors[cells[c][-1]].role in ("bar", "lift", "crusher", "crusher_trig") for c in sl):
                    valid_slices = []
                    break
                valid_slices.append(sl)
            n_sl = len(valid_slices)
            if n_sl < 2:
                continue
            # Ensure dropoff chute isn't overwriting a keyed door sector
            if any(sectors[cells[c][-1]].role == "door" and cells[c][-1] in doors and doors[cells[c][-1]].key_color for sl in valid_slices for c in sl):
                continue
            target_low = rb.floor_h
            theme_name = ra.theme_name
            theme = get_theme(theme_name)
            reverse_drop = False
            if n_sl == 2:
                # 2-slice dropoff: strictly one-way in Doom physics (>24u climb limit)
                if ra.floor_h - target_low >= 32:
                    apex_fl = ra.floor_h
                    last_fl = target_low
                    s_info_list = [(0, apex_fl, "dropoff"), (1, last_fl, "dropoff")]
                elif target_low - ra.floor_h >= 32:
                    # Drop from B down to A if B is higher
                    reverse_drop = True
                    apex_fl = target_low
                    last_fl = ra.floor_h
                    s_info_list = [(0, last_fl, "dropoff"), (1, apex_fl, "dropoff")]
                else:
                    # Flat/gentle pair: raise higher side +24u, lower lower side -24u => >=32u strictly one-way drop
                    if rb.floor_h > ra.floor_h:
                        reverse_drop = True
                        apex_fl = rb.floor_h + 24
                        last_fl = ra.floor_h - 24
                        if apex_fl - last_fl < 32:
                            continue
                        s_info_list = [(0, last_fl, "dropoff"), (1, apex_fl, "dropoff")]
                    else:
                        apex_fl = ra.floor_h + 24
                        last_fl = target_low - 24
                        if apex_fl - last_fl < 32:
                            continue
                        s_info_list = [(0, apex_fl, "dropoff"), (1, last_fl, "dropoff")]
                if (
                    abs(s_info_list[0][1] - ra.floor_h) > 24
                    or abs(s_info_list[1][1] - rb.floor_h) > 24
                    or abs(s_info_list[0][1] - s_info_list[1][1]) < 32
                ):
                    continue
                min_drop_req = 32
            else:
                reverse_drop = rb.floor_h > ra.floor_h
                hi_fl = max(ra.floor_h, rb.floor_h)
                lo_fl = min(ra.floor_h, rb.floor_h)
                apex_fl = hi_fl if (hi_fl - lo_fl >= 48) else (hi_fl + 48)
                step1_fl = hi_fl + 24 if (hi_fl < apex_fl) else hi_fl
                drop_idx = n_sl - 2
                raw_slices: list[tuple[int, int, str]] = (
                    [(0, step1_fl, "dropoff"), (1, apex_fl, "dropoff")]
                    if apex_fl > hi_fl
                    else []
                )
                for k in range(len(raw_slices), drop_idx + 1):
                    raw_slices.append((k, apex_fl, "dropoff"))
                last_fl = lo_fl
                raw_slices.append((n_sl - 1, last_fl, "dropoff"))
                s_info_list = (
                    [(n_sl - 1 - k, sfl, srole) for k, sfl, srole in raw_slices]
                    if reverse_drop
                    else raw_slices
                )
                min_drop_req = 48
                # Verify entry step from the higher room is <= 24u and drop >= 48u
                entry_fl = s_info_list[-1][1] if reverse_drop else s_info_list[0][1]
                if abs(entry_fl - hi_fl) > 24 or (apex_fl - last_fl) < min_drop_req:
                    continue
            drop_ceil = max(ra.ceil_h, rb.ceil_h, apex_fl + 96)
            for si, sfl, srole in s_info_list:
                sl = valid_slices[si]
                # Remove any unlocked DoorInfo overwritten by this dropoff slice
                for c in sl:
                    old_sid = cells[c][-1]
                    if old_sid in doors and not doors[old_sid].key_color:
                        doors.pop(old_sid, None)
                nsid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=sfl,
                    ceil_h=drop_ceil,
                    floor_tex=theme.pedestal_floor if sfl == apex_fl else theme.corridor_floor[0],
                    ceil_tex=theme.corridor_ceil[0],
                    light=min(224, ra.light + 16),
                    role=srole,
                    room_id=ra.room_id,
                    theme_name=theme_name,
                    wall_tex=theme.support_tex if sfl == apex_fl else room_wall_tex[ra.room_id],
                )
                for c in sl:
                    cells[c] = ("full", nsid)
            p_from = valid_slices[-1] if reverse_drop else valid_slices[0]
            p_to = valid_slices[0] if reverse_drop else valid_slices[-1]
            fx = int(sum((c[0] + 0.5) * MICRO_CELL for c in p_from) / len(p_from))
            fy = int(sum((c[1] + 0.5) * MICRO_CELL for c in p_from) / len(p_from))
            tx = int(sum((c[0] + 0.5) * MICRO_CELL for c in p_to) / len(p_to))
            ty = int(sum((c[1] + 0.5) * MICRO_CELL for c in p_to) / len(p_to))
            ek = f"{min(ra.room_id, rb.room_id)}-{max(ra.room_id, rb.room_id)}"
            dropoff_markers.append({
                "from_pos": (fx, fy),
                "to_pos": (tx, ty),
                "drop_u": int(apex_fl - last_fl),
                "edge_key": ek,
            })
            drop_placed += 1

    # 3. Stamp lookout windows
    for w in windows:
        ra = rooms_by_id[w.room_a_id]
        theme = get_theme(ra.theme_name)
        w_sid = _new_sector(
            sectors, cell_theme, sector_wall_tex,
            floor_h=w.floor_h,
            ceil_h=w.ceil_h,
            floor_tex=theme.pedestal_floor,
            ceil_tex=rng.choice(theme.corridor_ceil),
            light=min(224, base_light + 16),
            role="window",
            room_id=ra.room_id,
            theme_name=ra.theme_name,
            wall_tex=theme.trim_lower,
        )
        window_sectors.add(w_sid)
        for c in w.cells:
            if c not in cells:
                cells[c] = ("full", w_sid)

    # 3b. Deferred corridor bend chamfers (after all corridor legs and windows are stamped)
    _excluded_chamfer_adj = ("door", "trap_door", "bar", "lift", "window", "crusher")
    for sl_t, new_t_set, c_sid in pending_turn_chamfers:
        xs_t = {c[0] for c in sl_t}
        ys_t = {c[1] for c in sl_t}
        if len(xs_t) < 2 or len(ys_t) < 2:
            continue
        tx0, tx1 = min(xs_t), max(xs_t)
        ty0, ty1 = min(ys_t), max(ys_t)
        corner_specs = (
            (tx0, ty0, "NE", ((-1, 0), (0, -1)), ((1, 0), (0, 1))),
            (tx1, ty0, "NW", ((1, 0), (0, -1)), ((-1, 0), (0, 1))),
            (tx0, ty1, "SE", ((-1, 0), (0, 1)), ((1, 0), (0, -1))),
            (tx1, ty1, "SW", ((1, 0), (0, 1)), ((-1, 0), (0, -1))),
        )
        outer_matches = [
            spec for spec in corner_specs
            if all((spec[0] + ox, spec[1] + oy) not in cells for ox, oy in spec[3])
        ]
        if len(outer_matches) != 1:
            continue
        cx, cy, tk, _empty_dirs, inside_dirs = outer_matches[0]
        if (cx, cy) not in new_t_set or cells.get((cx, cy)) != ("full", c_sid):
            continue
        if not all(cells.get((cx + ix, cy + iy)) == ("full", c_sid) for ix, iy in inside_dirs):
            continue
        if any(
            (e_nb := cells.get((cx + dx, cy + dy))) is not None
            and sectors[e_nb[-1]].role in _excluded_chamfer_adj
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1))
        ):
            continue
        cells[(cx, cy)] = ("tri", tk, c_sid)

    # 4. Stamp Exit Alcove on exit room
    exit_room = rooms_by_id[plan.exit_room_id]
    exit_info = _stamp_exit_alcove(
        exit_room,
        cells,
        sectors,
        cell_theme,
        sector_wall_tex,
        portal_cells_by_room[exit_room.room_id],
        room_wall_tex[exit_room.room_id],
    )

    # 4b. Stamp Secret Exit Alcove (S1 51)
    secret_exit_info: ExitAlcoveInfo | None = None
    if config.include_secret_exits or force_secret_exit:
        sec_exit_room: RoomMeta | None = None
        if plan.secret_room_ids:
            sec_cands = [rooms_by_id[rid] for rid in plan.secret_room_ids if rid in rooms_by_id]
            sec_cands.sort(key=lambda r: (r.progress, r.room_id), reverse=True)
            sec_exit_room = sec_cands[0]
        elif force_secret_exit:
            alt = [
                r for r in plan.rooms
                if r.room_id not in (plan.start_room_id, plan.exit_room_id) and r.role != "secret"
            ]
            if alt:
                alt.sort(key=lambda r: (r.progress, r.room_id), reverse=True)
                sec_exit_room = alt[0]
        if sec_exit_room is not None:
            secret_exit_info = _stamp_secret_exit_alcove(
                sec_exit_room,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[sec_exit_room.room_id],
                room_wall_tex[sec_exit_room.room_id],
            )
            sectors[room_main_sector[sec_exit_room.room_id]].ceil_h = max(
                sectors[room_main_sector[sec_exit_room.room_id]].ceil_h,
                sectors[secret_exit_info.sector_id].ceil_h + 32,
            )

    # 5. Stamp release switch alcoves for security bars
    for bar_id, bar_tag, bar_sid, bar_pos in pending_bars:
        sw_room_id = plan.switch_bar_rooms.get(bar_id)
        if sw_room_id is None:
            continue
        sw_room = rooms_by_id[sw_room_id]
        sb_info = _stamp_bar_switch_alcove(
            sw_room, bar_id, bar_tag, bar_sid, bar_pos,
            cells, sectors, cell_theme, sector_wall_tex,
            portal_cells_by_room[sw_room_id],
        )
        bars[bar_sid] = sb_info
        switch_bar_links.append({
            "switch_pos": sb_info.switch_pos,
            "bar_pos": sb_info.bar_pos,
            "tag": bar_tag,
        })

    # 5a. Stamp remote switch-unlocked bonus vaults (S1 103)
    if config.include_remote_switches and len(plan.rooms) >= 5:
        rem_cap = 2 if config.size in ("large", "huge") else 1
        adj_zone: dict[int, set[int]] = {r.room_id: set() for r in plan.rooms}
        for e in plan.edges:
            if not e.is_teleport:
                adj_zone[e.a].add(e.b)
                adj_zone[e.b].add(e.a)
        rem_targets = [
            r for r in plan.rooms
            if r.role not in ("start", "exit", "secret")
            and r.width_cells >= 10 and r.height_cells >= 10
        ]
        used_rem_rooms: set[int] = set()
        rem_placed = 0
        for target_r in rem_targets:
            if rem_placed >= rem_cap:
                break
            if target_r.room_id in used_rem_rooms:
                continue
            # Pick a switch room in the same zone (prefer neighbor)
            same_z = [
                r for r in plan.rooms
                if r.zone == target_r.zone
                and r.role not in ("secret", "exit")
                and r.room_id != target_r.room_id
                and r.room_id not in used_rem_rooms
            ]
            nbs = [r for r in same_z if r.room_id in adj_zone[target_r.room_id]]
            sw_r = nbs[0] if nbs else (same_z[0] if same_z else target_r)
            rem_tag = tags.next_tag()
            rs_info = _stamp_remote_switch_vault(
                target_r,
                sw_r,
                rem_tag,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[target_r.room_id],
                portal_cells_by_room[sw_r.room_id],
                room_wall_tex[target_r.room_id],
            )
            if rs_info is None:
                continue
            remote_switches[rs_info.door_sid] = rs_info
            remote_doors[rs_info.door_sid] = rs_info
            remote_switch_links.append({
                "switch_pos": rs_info.switch_pos,
                "vault_pos": rs_info.vault_pos,
                "tag": rem_tag,
            })
            used_rem_rooms.add(target_r.room_id)
            used_rem_rooms.add(sw_r.room_id)
            rem_placed += 1

    # 5a-ii. Phase 24: Multi-switch sequence lock vault (2-3 separate S1 103 switches across wings)
    if config.include_multi_switches and len(plan.rooms) >= 4:
        ms_target_cands = [
            r for r in plan.rooms
            if r.role not in ("start", "exit", "secret")
            and r.width_cells >= 10 and r.height_cells >= 10
        ]
        # Prefer Hub / arena / higher-zone rooms as the multi-switch target
        ms_target_cands.sort(key=lambda r: (1 if r.room_id == 0 else 0, r.zone, r.width_cells * r.height_cells), reverse=True)
        for target_r in ms_target_cands:
            sw_cands = [
                r for r in plan.rooms
                if r.room_id != target_r.room_id
                and r.zone <= target_r.zone
                and r.role not in ("secret", "exit")
            ]
            # Prefer distinct wings (spread across zones/coordinates)
            sw_cands.sort(key=lambda r: (r.zone == target_r.zone, abs(r.cx - target_r.cx) + abs(r.cy - target_r.cy)), reverse=True)
            want_n = 3 if (config.size in ("large", "huge") and len(sw_cands) >= 3) else 2
            res_ms = _stamp_multi_switch_vault(
                target_r,
                sw_cands[: max(want_n, 2)],
                tags,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room,
                room_wall_tex[target_r.room_id],
            )
            if res_ms is None:
                continue
            ms_infos, ms_puzzle = res_ms
            for rs_info in ms_infos:
                remote_switches[rs_info.door_sid] = rs_info
                remote_doors[rs_info.door_sid] = rs_info
                remote_switch_links.append({
                    "switch_pos": rs_info.switch_pos,
                    "vault_pos": rs_info.vault_pos,
                    "tag": rs_info.tag,
                })
            multi_switch_puzzles.append(ms_puzzle)
            break

    # 5a-2. Phase 28: Romero-style Key Door Framing beacon markers
    if config.include_key_door_framing:
        for _dsid, d_info in doors.items():
            if not d_info.key_color or not d_info.cells:
                continue
            key_door_frame_count += 1
            xs_d = [c[0] for c in d_info.cells]
            ys_d = [c[1] for c in d_info.cells]
            if d_info.axis == "y":
                # Corridor travels N/S -> door spans X; beacons flank W & E on room side
                for bx, by in ((min(xs_d) - 1, min(ys_d) - 1), (max(xs_d) + 1, min(ys_d) - 1), (min(xs_d) - 1, max(ys_d) + 1), (max(xs_d) + 1, max(ys_d) + 1)):
                    ent = cells.get((bx, by))
                    if ent and ent[0] == "full" and sectors[ent[-1]].role in ("room", "corridor", "foyer", "archway"):
                        key_door_beacons.append((int((bx + 0.5) * MICRO_CELL), int((by + 0.5) * MICRO_CELL), d_info.key_color))
            else:
                for bx, by in ((min(xs_d) - 1, min(ys_d) - 1), (min(xs_d) - 1, max(ys_d) + 1), (max(xs_d) + 1, min(ys_d) - 1), (max(xs_d) + 1, max(ys_d) + 1)):
                    ent = cells.get((bx, by))
                    if ent and ent[0] == "full" and sectors[ent[-1]].role in ("room", "corridor", "foyer", "archway"):
                        key_door_beacons.append((int((bx + 0.5) * MICRO_CELL), int((by + 0.5) * MICRO_CELL), d_info.key_color))

    # 5a-3. Phase 28: Windowed MIDBARS3 monster cages, wall consoles, and liquid cascades
    if config.include_monster_cages:
        monster_cage_count, wall_detail_count, cage_monster_positions = _stamp_monster_cages_and_details(
            plan,
            cells,
            sectors,
            cell_theme,
            sector_wall_tex,
            room_main_sector,
            room_wall_tex,
            portal_cells_by_room,
            config,
            rng,
        )

    # 5a-4. Phase 29: Vanilla-compatible sound-tunnel teleport ambush waves
    if config.include_teleport_waves:
        teleport_wave_links, tp_wave_line_tags = _stamp_vanilla_teleport_waves(
            plan,
            tags,
            cells,
            sectors,
            cell_theme,
            sector_wall_tex,
            room_main_sector,
            room_wall_tex,
            pillar_cells,
            portal_cells_by_room,
            config,
            rng,
        )

    # 5b. Stamp switch-raised hazard bridges (S1 20)
    if config.include_bridges and config.include_hazards:
        bridge_placed = 0
        for r in plan.rooms:
            if bridge_placed >= 2:
                break
            if r.role in ("start", "exit", "secret", "nukage_bridge"):
                continue
            if r.room_id not in hazard_cells:
                continue
            main_sid = room_main_sector[r.room_id]
            br_tag = tags.next_tag()
            br_info = _stamp_raising_bridge(
                r,
                main_sid,
                sectors[main_sid].floor_tex,
                sectors[main_sid].ceil_tex,
                room_wall_tex[r.room_id],
                br_tag,
                cells,
                sectors,
                cell_theme,
                sector_wall_tex,
                portal_cells_by_room[r.room_id],
                hazard_cells,
            )
            if br_info is not None:
                bridges[br_info.bridge_sid] = br_info
                bridge_links.append({
                    "switch_pos": br_info.switch_pos,
                    "bridge_pos": br_info.bridge_pos,
                    "tag": br_tag,
                })
                bridge_placed += 1

    # 6. Stamp Key-Pickup Ambush Trap Closets & Walkover Lowering-Wall Traps
    if config.include_traps and config.monster_density != "none":
        trap_candidates = [r for r in plan.rooms if r.role == "key_shrine" and r.room_id in room_pedestal_sector]
        if not trap_candidates:
            # No keys? Pick up to 1 arena or exit room with a fresh 2x2 trigger pad
            fb = [r for r in plan.rooms if r.role in ("arena", "exit") and r.width_cells >= 12 and r.height_cells >= 12]
            if fb:
                r = fb[0]
                ped_sid = _stamp_pedestal(
                    r, cells, sectors, cell_theme, sector_wall_tex,
                    r.theme_name, room_wall_tex[r.room_id],
                    sectors[room_main_sector[r.room_id]].ceil_tex,
                    pedestal_positions, room_pedestal_sector,
                    pillar_cells.get(r.room_id, set()),
                )
                if ped_sid is not None:
                    trap_candidates = [r]
        for r in trap_candidates:
            ped_sid = room_pedestal_sector[r.room_id]
            trig_pos = pedestal_positions[r.room_id]
            trap_tag = tags.next_tag()
            t_info = _stamp_trap_closet(
                r, ped_sid, trig_pos, trap_tag,
                cells, sectors, cell_theme, sector_wall_tex,
                portal_cells_by_room[r.room_id], room_wall_tex[r.room_id],
                trap_style="door",
            )
            if t_info is not None:
                traps.append(t_info)
                trap_doors[t_info.door_sid] = t_info
                trap_triggers[ped_sid] = t_info
                trap_markers.append({
                    "trigger_pos": t_info.trigger_pos,
                    "closet_pos": t_info.closet_pos,
                    "tag": trap_tag,
                    "trap_style": "door",
                })

        walkover_trap_count = _stamp_room_entry_traps(
            plan, config, tags, cells, sectors, cell_theme, sector_wall_tex,
            room_main_sector, portal_cells_by_room, room_wall_tex,
            traps, trap_doors, trap_triggers, trap_markers,
        )

    # 7. Place safe same-subzone Teleporter pads
    _place_teleporters(
        plan, config, tags, cells, sectors, cell_theme, sector_wall_tex,
        room_main_sector, portal_cells_by_room, teleporters, teleporter_links, rng,
    )

    # 8. Apply dynamic sector lighting (flicker / blink / oscillate)
    if config.include_dynamic_lights:
        dynamic_light_count = _apply_dynamic_lighting(
            plan, cells, sectors, cell_theme, sector_wall_tex,
            room_main_sector, pillar_cells, portal_cells_by_room,
            config, rng,
        )

    # Guarantee adjacent room/corridor ceilings are >= door/trap_door/remote_door floor + 112
    for d_info in doors.values():
        d_fl = sectors[d_info.sector_id].floor_h
        for c in d_info.cells:
            for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = cells.get((c[0] + ox, c[1] + oy))
                if not nb:
                    continue
                nb_sid = nb[-1]
                if nb_sid != d_info.sector_id and nb_sid not in doors:
                    sectors[nb_sid].ceil_h = max(sectors[nb_sid].ceil_h, d_fl + 112)
    for t_info in traps:
        if t_info.trap_style == "lower_wall":
            rm_fl = rooms_by_id[t_info.room_id].floor_h
            sectors[room_main_sector[t_info.room_id]].ceil_h = max(
                sectors[room_main_sector[t_info.room_id]].ceil_h, rm_fl + 128
            )
            sectors[t_info.door_sid].ceil_h = max(
                sectors[t_info.door_sid].ceil_h, sectors[t_info.door_sid].floor_h + 16
            )
            sectors[t_info.closet_sid].ceil_h = max(sectors[t_info.closet_sid].ceil_h, rm_fl + 128)
        else:
            d_fl = sectors[t_info.door_sid].floor_h
            sectors[room_main_sector[t_info.room_id]].ceil_h = max(
                sectors[room_main_sector[t_info.room_id]].ceil_h, d_fl + 112
            )
            sectors[t_info.closet_sid].ceil_h = max(sectors[t_info.closet_sid].ceil_h, d_fl + 112)
    for rs_info in remote_doors.values():
        d_fl = sectors[rs_info.door_sid].floor_h
        parent_rm_id = sectors[rs_info.door_sid].room_id
        if parent_rm_id in room_main_sector:
            sectors[room_main_sector[parent_rm_id]].ceil_h = max(
                sectors[room_main_sector[parent_rm_id]].ceil_h, d_fl + 112
            )
        sectors[rs_info.vault_sid].ceil_h = max(sectors[rs_info.vault_sid].ceil_h, d_fl + 104)

    # Survival mutator subtly darkens ambient lighting for tension
    if config.mutator == "survival":
        for sec in sectors:
            if sec.role not in ("boom_control", "udmf_control", "light", "skylight"):
                sec.light = max(88, sec.light - 16)

    # 9. Stamp Boom / MBF21 multi-wave voodoo scripts AND UDMF 3D floors / slopes / colored lighting
    boom_silent_tp: set[int] = set()
    boom_translucent: set[int] = set()
    boom_control_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = {}
    voodoo_trigger_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int, str]] = {}
    voodoo_doll_positions: list[tuple[int, int]] = []
    boom_conveyor_count = 0
    boom_deep_water_count = 0
    boom_voodoo_count = 0
    boom_voodoo_waves = 0
    udmf_3d_floors: list[dict[str, Any]] = []
    udmf_slope_lines: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int]] = {}
    udmf_colored_count = 0

    if config.map_format in ("boom", "mbf21") and cells:
        if config.include_boom_translucent:
            boom_translucent.update(window_sectors)
        if config.include_boom_silent_tp:
            for sid, tp in teleporters.items():
                if tp.is_source:
                    boom_silent_tp.add(sid)

        max_gx = max(c[0] for c in cells) + 16
        by_cur = min(c[1] for c in cells)
        base_theme_name = plan.rooms[0].theme_name if plan.rooms else "techbase"
        base_theme = get_theme(base_theme_name)

        def _stamp_dummy_2x2(
            fl_h: int, cl_h: int, fl_tex: str, cl_tex: str, lt: int,
            special: int, tag: int, kind: str,
        ) -> None:
            nonlocal by_cur
            dsid = _new_sector(
                sectors, cell_theme, sector_wall_tex,
                floor_h=fl_h, ceil_h=cl_h, floor_tex=fl_tex, ceil_tex=cl_tex,
                light=lt, special=SECTOR_NORMAL, tag=0,
                role="boom_control", room_id=-1,
                theme_name=base_theme_name, wall_tex=base_theme.wall_primary[0],
            )
            for ix in (0, 1):
                for iy in (0, 1):
                    cells[(max_gx + ix, by_cur + iy)] = ("full", dsid)
            # West edge goes BL -> TL (+Y north, 2 cells = 64u -> 2 u/tic for special 253)
            boom_control_lines[((max_gx, by_cur), (max_gx, by_cur + 1))] = (special, tag, kind)
            boom_control_lines[((max_gx, by_cur + 1), (max_gx, by_cur + 2))] = (special, tag, kind)
            by_cur += 6

        haz_sids = [
            sid for sid, sec in enumerate(sectors)
            if sec.role == "hazard" and sec.tag == 0
        ]
        water_sid: int | None = None
        conv_sids: list[int] = []
        if haz_sids:
            water_sid = haz_sids[0]
            if config.include_boom_conveyors:
                conv_sids = haz_sids[1:3]

        if config.include_boom_conveyors and not conv_sids:
            corr_cands = [
                sid for sid, sec in enumerate(sectors)
                if sec.role == "corridor" and sec.tag == 0
            ]
            if corr_cands:
                conv_sids = [corr_cands[0]]

        if water_sid is not None:
            w_sec = sectors[water_sid]
            w_tag = tags.next_tag()
            w_sec.tag = w_tag
            _stamp_dummy_2x2(
                w_sec.floor_h + 16,
                max(w_sec.ceil_h, w_sec.floor_h + 128),
                w_sec.floor_tex,
                w_sec.ceil_tex,
                max(96, w_sec.light - 24),
                SPECIAL_BOOM_DEEP_WATER,
                w_tag,
                "boom_deep_water",
            )
            boom_deep_water_count += 1

        for c_sid in conv_sids:
            c_sec = sectors[c_sid]
            c_tag = tags.next_tag()
            c_sec.tag = c_tag
            _stamp_dummy_2x2(
                c_sec.floor_h,
                max(c_sec.ceil_h, c_sec.floor_h + 128),
                c_sec.floor_tex,
                c_sec.ceil_tex,
                c_sec.light,
                SPECIAL_BOOM_SCROLL_CARRY,
                c_tag,
                "boom_conveyor",
            )
            boom_conveyor_count += 1

        if config.include_boom_voodoo and config.monster_density != "none":
            v_cands = [
                r for r in plan.rooms
                if r.room_id in room_main_sector
                and r.role in (
                    "arena", "tiered_arena", "hub", "grand_plaza", "concentric_ring",
                    "cross_bridge_hall", "watchtower_court", "flared_bastion",
                    "causeway_nave", "rotunda", "balcony_court", "standard", "exit",
                )
                and r.width_cells >= 12 and r.height_cells >= 12
            ]
            used_trap_rids = {t.room_id for t in traps}
            v_cands.sort(key=lambda r: (r.room_id in used_trap_rids, r.role != "arena", r.room_id))
            for vr in v_cands:
                main_sid = room_main_sector[vr.room_id]
                v_theme = get_theme(vr.theme_name)
                portals = portal_cells_by_room[vr.room_id]
                mx = (vr.gx0 + vr.gx1) // 2 - 1
                my = (vr.gy0 + vr.gy1) // 2 - 1
                patch = None
                for ox, oy in ((0, 0), (-3, 0), (3, 0), (0, -3), (0, 3), (-3, -3), (3, 3)):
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
                closet_tag_1 = tags.next_tag()
                pad_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=vr.floor_h,
                    ceil_h=vr.ceil_h,
                    floor_tex=v_theme.pedestal_floor,
                    ceil_tex=sectors[main_sid].ceil_tex,
                    light=min(224, vr.light + 24),
                    role="tripwire",
                    room_id=vr.room_id,
                    theme_name=vr.theme_name,
                    wall_tex=room_wall_tex[vr.room_id],
                )
                closet_t1 = _stamp_trap_closet(
                    vr, pad_sid, trig_pos, closet_tag_1,
                    cells, sectors, cell_theme, sector_wall_tex,
                    portals, room_wall_tex[vr.room_id],
                    trap_style="lower_wall",
                )
                if closet_t1 is None:
                    sectors.pop()
                    cell_theme.pop(pad_sid, None)
                    sector_wall_tex.pop(pad_sid, None)
                    continue
                for c in patch:
                    cells[c] = ("full", pad_sid)

                # Phase 22: Try stamping a 2nd reinforcement wave closet for multi-wave lock-in arenas!
                closet_tag_2: int | None = None
                closet_t2: TrapClosetInfo | None = None
                c2_tag_cand = tags.next_tag()
                closet_t2_try = _stamp_trap_closet(
                    vr, pad_sid, trig_pos, c2_tag_cand,
                    cells, sectors, cell_theme, sector_wall_tex,
                    portals, room_wall_tex[vr.room_id],
                    trap_style="lower_wall",
                )
                if closet_t2_try is not None:
                    closet_tag_2 = c2_tag_cand
                    closet_t2 = closet_t2_try

                belt_tag = tags.next_tag()
                gate_tag = tags.next_tag()
                track_len = 18 if closet_t2 is not None else 12
                by0 = by_cur
                by_cur += track_len + 4
                fl_t = base_theme.floor_primary[0]
                cl_t = base_theme.ceil_primary[0]
                wl_t = base_theme.wall_primary[0]

                track_south_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                gate_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=0, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=gate_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                track_mid_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                track_north_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                    light=160, tag=belt_tag, role="boom_control",
                    room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                )
                track_wave2_sid = (
                    _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=0, ceil_h=128, floor_tex=fl_t, ceil_tex=cl_t,
                        light=160, tag=belt_tag, role="boom_control",
                        room_id=-1, theme_name=base_theme_name, wall_tex=wl_t,
                    )
                    if closet_t2 is not None
                    else track_north_sid
                )
                for ix in (0, 1):
                    for ry in range(0, 3):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_south_sid)
                    cells[(max_gx + ix, by0 + 3)] = ("full", gate_sid)
                    for ry in range(4, 7):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_mid_sid)
                    for ry in range(7, min(13, track_len)):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_north_sid)
                    for ry in range(13, track_len):
                        cells[(max_gx + ix, by0 + ry)] = ("full", track_wave2_sid)

                _stamp_dummy_2x2(
                    0, 128, fl_t, cl_t, 160,
                    SPECIAL_BOOM_SCROLL_CARRY, belt_tag, "boom_conveyor",
                )

                # Wave 1 trigger (W1 38 lowering wall) at row +7
                voodoo_trigger_lines[((max_gx, by0 + 7), (max_gx + 1, by0 + 7))] = (
                    SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag_1, "voodoo_trigger",
                )
                voodoo_trigger_lines[((max_gx + 1, by0 + 7), (max_gx + 2, by0 + 7))] = (
                    SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag_1, "voodoo_trigger",
                )
                # Wave 2 timed trigger (W1 38 lowering wall) at row +13
                if closet_t2 is not None and closet_tag_2 is not None:
                    voodoo_trigger_lines[((max_gx, by0 + 13), (max_gx + 1, by0 + 13))] = (
                        SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag_2, "voodoo_trigger",
                    )
                    voodoo_trigger_lines[((max_gx + 1, by0 + 13), (max_gx + 2, by0 + 13))] = (
                        SPECIAL_W1_FLOOR_LOWER_LOWEST, closet_tag_2, "voodoo_trigger",
                    )

                voodoo_doll_positions.append(((max_gx + 1) * MICRO_CELL, int((by0 + 1.5) * MICRO_CELL)))

                sectors[main_sid].ceil_h = max(sectors[main_sid].ceil_h, vr.floor_h + 128)
                for cinfo, ctag in ((closet_t1, closet_tag_1), (closet_t2, closet_tag_2)):
                    if cinfo is None or ctag is None:
                        continue
                    sectors[cinfo.door_sid].ceil_h = max(
                        sectors[cinfo.door_sid].ceil_h,
                        sectors[cinfo.door_sid].floor_h + 16,
                    )
                    sectors[cinfo.closet_sid].ceil_h = max(
                        sectors[cinfo.closet_sid].ceil_h, vr.floor_h + 128
                    )
                    traps.append(cinfo)
                    trap_doors[cinfo.door_sid] = cinfo
                    trap_markers.append({
                        "trigger_pos": trig_pos,
                        "closet_pos": cinfo.closet_pos,
                        "tag": ctag,
                        "trap_style": "lower_wall",
                    })

                voodoo_t_info = TrapClosetInfo(
                    room_id=vr.room_id,
                    trap_tag=gate_tag,
                    trigger_pedestal_sid=pad_sid,
                    door_sid=gate_sid,
                    closet_sid=track_mid_sid,
                    closet_cells=[],
                    facing_angle=90,
                    trigger_pos=trig_pos,
                    closet_pos=((max_gx + 1) * MICRO_CELL, (by0 + 8) * MICRO_CELL),
                    wall_tex=room_wall_tex[vr.room_id],
                    trap_style="door",
                )
                trap_doors[gate_sid] = voodoo_t_info
                trap_triggers[pad_sid] = voodoo_t_info
                boom_voodoo_count = 1
                boom_voodoo_waves = 2 if closet_t2 is not None else 1
                break

    elif config.map_format == "udmf" and cells:
        base_theme_name = plan.rooms[0].theme_name if plan.rooms else "techbase"
        base_theme = get_theme(base_theme_name)

        # 9a. Colored sector lighting & subtle atmospheric fog (Phase 21)
        if config.include_udmf_colored_lights:
            for sid, sec in enumerate(sectors):
                if sec.role == "hazard":
                    ft_l = (sec.floor_tex or "").lower()
                    if "lava" in ft_l:
                        sec.light_color, sec.fade_color = "#ff7838", "#3a0e06"
                    elif "blood" in ft_l:
                        sec.light_color, sec.fade_color = "#e03840", "#2a080c"
                    elif "water" in ft_l:
                        sec.light_color, sec.fade_color = "#4898ff", "#0a1c38"
                    else:
                        sec.light_color, sec.fade_color = "#58ff68", "#0c2610"
                    udmf_colored_count += 1
                elif sec.role == "teleporter":
                    sec.light_color = "#48e0ff"
                    udmf_colored_count += 1
                elif sec.role == "secret_exit":
                    sec.light_color = "#d468ff"
                    udmf_colored_count += 1
                elif sec.role == "exit":
                    sec.light_color = "#ff5848"
                    udmf_colored_count += 1
                elif sec.role == "skylight":
                    t_l = (sec.theme_name or "").lower()
                    sec.light_color = "#ffaa78" if "hell" in t_l else "#c8e0ff"
                    udmf_colored_count += 1
                elif sec.role == "console":
                    sec.light_color = "#68d8ff"
                    udmf_colored_count += 1
                elif sec.role in ("cavern", "outdoor"):
                    t_l = (sec.theme_name or "").lower()
                    if "hell" in t_l:
                        sec.fade_color = "#280808"
                    elif "fortress" in t_l:
                        sec.fade_color = "#141022"
                    else:
                        sec.fade_color = "#101824"
                    udmf_colored_count += 1

        # 9b. True Room-Over-Room 3D Floors & Multi-Story Overpasses (Sector_Set3dFloor, action 160)
        udmf_overpass_count = 0
        if config.include_udmf_3d_floors:
            max_gx = max(c[0] for c in cells) + 16
            by_cur = min(c[1] for c in cells)
            f3d_cands = [
                r for r in plan.rooms
                if r.room_id in room_main_sector
                and r.role not in ("start", "exit", "secret", "key_shrine")
                and (sectors[room_main_sector[r.room_id]].ceil_h - sectors[room_main_sector[r.room_id]].floor_h) >= 128
                and r.width_cells >= 10 and r.height_cells >= 10
            ]
            # Prefer larger rooms first so True Overpasses get dramatic headroom
            f3d_cands.sort(key=lambda r: r.width_cells * r.height_cells, reverse=True)
            f3d_placed = 0
            for fr in f3d_cands:
                if f3d_placed >= 2:
                    break
                main_sid = room_main_sector[fr.room_id]
                f_sec = sectors[main_sid]
                portals = portal_cells_by_room.get(fr.room_id, set())
                my = (fr.gy0 + fr.gy1) // 2
                best_strip: list[tuple[int, int]] = []
                best_y = my
                for y_base in (my - 1, my - 3, my + 1, fr.gy0 + 2, fr.gy1 - 4):
                    if y_base < fr.gy0 + 1 or y_base + 1 >= fr.gy1 - 1:
                        continue
                    cur_run: list[int] = []
                    for gx in range(fr.gx0 + 2, fr.gx1 - 2):
                        ok_col = (
                            cells.get((gx, y_base)) == ("full", main_sid)
                            and cells.get((gx, y_base + 1)) == ("full", main_sid)
                            and not any(abs(gx - px) <= 1 and abs(y_base - py) <= 1 for px, py in portals)
                            and not any(abs(gx - px) <= 1 and abs(y_base + 1 - py) <= 1 for px, py in portals)
                        )
                        if ok_col:
                            cur_run.append(gx)
                            if len(cur_run) >= 4:
                                cand_strip = [(rx, ry) for rx in cur_run for ry in (y_base, y_base + 1)]
                                if len(cand_strip) > len(best_strip):
                                    best_strip = cand_strip
                                    best_y = y_base
                        else:
                            cur_run = []
                    if best_strip:
                        break
                if not best_strip:
                    continue
                is_overpass = (
                    config.include_udmf_overpasses
                    and udmf_overpass_count == 0
                    and fr.width_cells >= 12
                    and fr.height_cells >= 12
                )
                if is_overpass:
                    # Ensure dramatic clearance underneath (72u) AND above overpass deck (>=104u)
                    f_sec.ceil_h = max(f_sec.ceil_h, f_sec.floor_h + 192)
                t_3d = tags.next_tag()
                s_theme = get_theme(fr.theme_name)
                target_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=f_sec.floor_h,
                    ceil_h=f_sec.ceil_h,
                    floor_tex=f_sec.floor_tex,
                    ceil_tex=f_sec.ceil_tex,
                    light=f_sec.light,
                    tag=t_3d,
                    role="room",
                    room_id=fr.room_id,
                    theme_name=fr.theme_name,
                    wall_tex=room_wall_tex[fr.room_id],
                )
                sectors[target_sid].light_color = f_sec.light_color
                sectors[target_sid].fade_color = f_sec.fade_color
                for c in best_strip:
                    cells[c] = ("full", target_sid)

                if is_overpass:
                    # Optional 3-step approach stairs along one flank of the overpass strip
                    strip_xs = sorted({c[0] for c in best_strip})
                    for st_dy in (2, -1):
                        if not (fr.gy0 + 2 <= best_y + st_dy < fr.gy1 - 2):
                            continue
                        st_cells = [(strip_xs[0] + ox, best_y + st_dy) for ox in range(min(3, len(strip_xs)))]
                        if all(cells.get(sc) == ("full", main_sid) and sc not in portals for sc in st_cells):
                            for step_i, sc in enumerate(st_cells):
                                st_sid = _new_sector(
                                    sectors, cell_theme, sector_wall_tex,
                                    floor_h=f_sec.floor_h + (step_i + 1) * 24,
                                    ceil_h=f_sec.ceil_h,
                                    floor_tex=s_theme.pedestal_floor,
                                    ceil_tex=f_sec.ceil_tex,
                                    light=min(240, f_sec.light + 8),
                                    role="stair",
                                    room_id=fr.room_id,
                                    theme_name=fr.theme_name,
                                    wall_tex=s_theme.support_tex,
                                )
                                cells[sc] = ("full", st_sid)
                                stair_sector_count += 1
                            break
                    udmf_overpass_count += 1

                ctrl_sid = _new_sector(
                    sectors, cell_theme, sector_wall_tex,
                    floor_h=f_sec.floor_h + 72,
                    ceil_h=f_sec.floor_h + 88,
                    floor_tex=s_theme.pedestal_floor,
                    ceil_tex=s_theme.lift_floor,
                    light=min(240, f_sec.light + 16),
                    role="udmf_control",
                    room_id=-1,
                    theme_name=fr.theme_name,
                    wall_tex=s_theme.support_tex,
                )
                for ix in (0, 1):
                    for iy in (0, 1):
                        cells[(max_gx + ix, by_cur + iy)] = ("full", ctrl_sid)
                boom_control_lines[((max_gx, by_cur), (max_gx, by_cur + 1))] = (160, t_3d, "udmf_3d_floor")
                boom_control_lines[((max_gx, by_cur + 1), (max_gx, by_cur + 2))] = (160, t_3d, "udmf_3d_floor")
                edge_world = ((max_gx * MICRO_CELL, by_cur * MICRO_CELL), (max_gx * MICRO_CELL, (by_cur + 2) * MICRO_CELL))
                xs_b = [c[0] for c in best_strip]
                ys_b = [c[1] for c in best_strip]
                rect_w = (min(xs_b) * MICRO_CELL, min(ys_b) * MICRO_CELL, (max(xs_b) + 1) * MICRO_CELL, (max(ys_b) + 1) * MICRO_CELL)
                udmf_3d_floors.append({
                    "target_tag": t_3d,
                    "edge": edge_world,
                    "floor_z": f_sec.floor_h + 72,
                    "ceil_z": f_sec.floor_h + 88,
                    "base_floor_z": f_sec.floor_h,
                    "rects": [rect_w],
                    "floor_tex": s_theme.pedestal_floor,
                    "ceil_tex": s_theme.lift_floor,
                    "wall_tex": s_theme.support_tex,
                    "alpha": 255,
                    "room_id": fr.room_id,
                    "is_overpass": is_overpass,
                })
                by_cur += 6
                f3d_placed += 1

            # 9b-2. Phase 30: Swimmable translucent 3D liquid pool (floor_type=2, alpha=160)
            if config.include_udmf_water_pools:
                used_f3d_rooms = {int(e.get("room_id", -1)) for e in udmf_3d_floors}
                w_cands = [
                    r for r in plan.rooms
                    if r.room_id in room_main_sector
                    and r.room_id not in used_f3d_rooms
                    and r.role not in ("start", "exit", "secret", "key_shrine")
                    and r.width_cells >= 10
                    and r.height_cells >= 10
                ]
                w_cands.sort(key=lambda r: -r.width_cells * r.height_cells)
                for wr in w_cands:
                    w_main = room_main_sector[wr.room_id]
                    w_sec = sectors[w_main]
                    w_theme = get_theme(wr.theme_name)
                    w_portals = portal_cells_by_room.get(wr.room_id, set())
                    w_pset = pillar_cells.get(wr.room_id, set())
                    def _is_pool_cell(cc: tuple[int, int]) -> bool:
                        ent = cells.get(cc)
                        if not ent or ent[0] != "full" or cc in w_pset:
                            return False
                        sc = sectors[ent[-1]]
                        return (
                            sc.room_id == wr.room_id
                            and sc.floor_h == w_sec.floor_h
                            and sc.tag == 0
                            and sc.role in ("room", "light", "light_halo", "beam")
                        )
                    basin_outer = None
                    basin_inner = None
                    wx0 = wy0 = 0
                    for cx_o in ((wr.gx0 + wr.gx1) // 2 - 2, wr.gx0 + 2, wr.gx1 - 6):
                        for cy_o in ((wr.gy0 + wr.gy1) // 2 - 2, wr.gy0 + 2, wr.gy1 - 6):
                            bo = [(cx_o + ix, cy_o + iy) for ix in range(4) for iy in range(4)]
                            if not all(_is_pool_cell(c) for c in bo):
                                continue
                            if any(abs(cx - px) <= 1 and abs(cy - py) <= 1 for cx, cy in bo for px, py in w_portals):
                                continue
                            wx0, wy0 = cx_o, cy_o
                            basin_outer = bo
                            basin_inner = [(cx_o + ix, cy_o + iy) for ix in (1, 2) for iy in (1, 2)]
                            break
                        if basin_outer is not None:
                            break
                    if basin_outer is None or basin_inner is None:
                        continue
                    w_tag = tags.next_tag()
                    base_fl = w_sec.floor_h
                    # Outer 1-cell rim step at base_fl - 24 ensures player can always walk straight out
                    rim_sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=base_fl - 24,
                        ceil_h=w_sec.ceil_h,
                        floor_tex="FWATER1",
                        ceil_tex=w_sec.ceil_tex,
                        light=min(224, w_sec.light + 8),
                        role="udmf_water_basin",
                        room_id=wr.room_id,
                        theme_name=wr.theme_name,
                        wall_tex=w_theme.support_tex,
                        tag=w_tag,
                    )
                    sectors[rim_sid].light_color = "#3898ff"
                    sectors[rim_sid].fade_color = "#081c3a"
                    deep_sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=base_fl - 48,
                        ceil_h=w_sec.ceil_h,
                        floor_tex="FWATER1",
                        ceil_tex=w_sec.ceil_tex,
                        light=max(96, w_sec.light - 16),
                        role="udmf_water_basin",
                        room_id=wr.room_id,
                        theme_name=wr.theme_name,
                        wall_tex=w_theme.support_tex,
                        tag=w_tag,
                    )
                    sectors[deep_sid].light_color = "#228be6"
                    sectors[deep_sid].fade_color = "#061630"
                    for c in basin_outer:
                        cells[c] = ("full", deep_sid if c in basin_inner else rim_sid)
                    ctrl_sid = _new_sector(
                        sectors, cell_theme, sector_wall_tex,
                        floor_h=base_fl - 48,
                        ceil_h=base_fl - 8,
                        floor_tex="FWATER1",
                        ceil_tex="FWATER1",
                        light=176,
                        role="udmf_control",
                        room_id=wr.room_id,
                        theme_name=wr.theme_name,
                        wall_tex="WFALL1",
                    )
                    sectors[ctrl_sid].light_color = "#3898ff"
                    sectors[ctrl_sid].fade_color = "#081c3a"
                    for ix in (0, 1):
                        for iy in (0, 1):
                            cells[(max_gx + ix, by_cur + iy)] = ("full", ctrl_sid)
                    boom_control_lines[((max_gx, by_cur), (max_gx, by_cur + 1))] = (160, w_tag, "udmf_3d_floor")
                    boom_control_lines[((max_gx, by_cur + 1), (max_gx, by_cur + 2))] = (160, w_tag, "udmf_3d_floor")
                    edge_world = ((max_gx * MICRO_CELL, by_cur * MICRO_CELL), (max_gx * MICRO_CELL, (by_cur + 2) * MICRO_CELL))
                    rect_w = (wx0 * MICRO_CELL, wy0 * MICRO_CELL, (wx0 + 4) * MICRO_CELL, (wy0 + 4) * MICRO_CELL)
                    udmf_3d_floors.append({
                        "target_tag": w_tag,
                        "edge": edge_world,
                        "floor_z": base_fl - 48,
                        "ceil_z": base_fl - 8,
                        "base_floor_z": base_fl - 48,
                        "rects": [rect_w],
                        "floor_tex": "FWATER1",
                        "ceil_tex": "FWATER1",
                        "wall_tex": "WFALL1",
                        "floor_type": 2,
                        "alpha": 160,
                        "room_id": wr.room_id,
                        "is_overpass": False,
                        "is_water": True,
                    })
                    udmf_water_pool_count += 1
                    by_cur += 6
                    break

        # 9c. Sloped ramps & transitions (Plane_Align, action 181)
        if config.include_udmf_slopes:
            for (gx, gy), ent in cells.items():
                if ent[0] != "full":
                    continue
                s1 = sectors[ent[-1]]
                if s1.role not in ("stair", "corridor", "archway"):
                    continue
                for ox, oy, e_pts in (
                    (1, 0, ((gx + 1, gy), (gx + 1, gy + 1))),
                    (0, 1, ((gx, gy + 1), (gx + 1, gy + 1))),
                ):
                    nb = cells.get((gx + ox, gy + oy))
                    if not nb or nb[0] != "full" or nb[-1] == ent[-1]:
                        continue
                    s2 = sectors[nb[-1]]
                    if s2.role in ("door", "trap_door", "bar", "lift", "window", "boom_control", "udmf_control"):
                        continue
                    df = abs(s1.floor_h - s2.floor_h)
                    if 8 <= df <= 24:
                        w_edge = (
                            (e_pts[0][0] * MICRO_CELL, e_pts[0][1] * MICRO_CELL),
                            (e_pts[1][0] * MICRO_CELL, e_pts[1][1] * MICRO_CELL),
                        )
                        if w_edge not in udmf_slope_lines:
                            udmf_slope_lines[w_edge] = (1, 0)
                            if len(udmf_slope_lines) >= 48:
                                break
                if len(udmf_slope_lines) >= 48:
                    break

    return BuiltGeometry(
        sectors=sectors,
        cells=cells,
        doors=doors,
        lifts=lifts,
        bars=bars,
        bridges=bridges,
        crushers=crushers,
        crusher_triggers=crusher_triggers,
        teleporters=teleporters,
        traps=traps,
        trap_doors=trap_doors,
        trap_triggers=trap_triggers,
        remote_switches=remote_switches,
        remote_doors=remote_doors,
        window_sectors=window_sectors,
        exit_info=exit_info,
        secret_exit_info=secret_exit_info,
        room_main_sector=room_main_sector,
        pedestal_positions=pedestal_positions,
        room_pedestal_sector=room_pedestal_sector,
        pillar_cells=pillar_cells,
        hazard_cells=hazard_cells,
        portal_cells_by_room=portal_cells_by_room,
        door_markers=door_markers,
        lift_markers=lift_markers,
        teleporter_links=teleporter_links,
        switch_bar_links=switch_bar_links,
        remote_switch_links=remote_switch_links,
        trap_markers=trap_markers,
        bridge_links=bridge_links,
        crusher_markers=crusher_markers,
        stair_sector_count=stair_sector_count,
        setpiece_count=setpiece_count,
        dynamic_light_count=dynamic_light_count,
        parapet_count=parapet_count,
        walkover_trap_count=walkover_trap_count,
        balcony_cells=balcony_cells,
        boss_dais_pos=boss_dais_pos,
        shaped_room_count=shaped_room_count,
        overlook_count=overlook_count,
        boss_arena_count=boss_arena_count,
        enable_sound_blocking=config.include_sound_blocking,
        cell_theme=cell_theme,
        room_wall_tex=room_wall_tex,
        room_wall_sec_tex=room_wall_sec_tex,
        sector_wall_tex=sector_wall_tex,
        map_format=config.map_format,
        boom_silent_tp=boom_silent_tp,
        boom_translucent=boom_translucent,
        boom_control_lines=boom_control_lines,
        voodoo_trigger_lines=voodoo_trigger_lines,
        voodoo_doll_positions=voodoo_doll_positions,
        boom_conveyor_count=boom_conveyor_count,
        boom_deep_water_count=boom_deep_water_count,
        boom_voodoo_count=boom_voodoo_count,
        boom_voodoo_waves=boom_voodoo_waves,
        udmf_3d_floors=udmf_3d_floors,
        udmf_slope_lines=udmf_slope_lines,
        udmf_colored_count=udmf_colored_count,
        udmf_overpass_count=udmf_overpass_count,
        udmf_water_pool_count=udmf_water_pool_count,
        dropoff_markers=dropoff_markers,
        multi_switch_puzzles=multi_switch_puzzles,
        key_door_frame_count=key_door_frame_count,
        monster_cage_count=monster_cage_count,
        wall_detail_count=wall_detail_count,
        include_key_door_framing=config.include_key_door_framing,
        cage_monster_positions=cage_monster_positions,
        teleport_wave_links=teleport_wave_links,
        key_door_beacons=key_door_beacons,
        tp_wave_line_tags=tp_wave_line_tags,
    )
