"""Top-level map and multi-map WAD generation orchestrator."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

from .bsp import CompiledBsp, compile_bsp
from .campaign import MapSlotPlan, generate_mapinfo, generate_umapinfo, resolve_slot_config
from .compiler import compile_linedefs
from .config import MapConfig, canonical_edge_key
from .corridors import assign_room_elevations, route_corridors
from .diagnostics import analyze_map
from .entities import populate_entities
from .geometry import build_geometry
from .iso_view import extract_iso_polys
from .layout import compute_progression_flow, generate_layout
from .map_data import GenerationStats, MICRO_CELL, ML_SOUNDBLOCK, MTF_AMBUSH, MapData
from .prefabs import BUILTIN_PREFAB_NAMES, prefab_from_dict, register_custom_prefab
from .themes import BUILTIN_THEME_NAMES, register_custom_theme, theme_from_dict
from .wad import serialize_pwad, write_pwad


@dataclass
class GeneratedMap:
    map_data: MapData
    bsp: CompiledBsp


@dataclass
class GeneratedWad:
    config: MapConfig
    maps: list[GeneratedMap] = field(default_factory=list)
    wad_bytes: bytes = b""
    umapinfo_text: str = ""
    mapinfo_text: str = ""

    def save(self, path: str | Path) -> Path:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.wad_bytes)
        return dest


def _derive_map_rng(base_seed: int, map_index: int) -> random.Random:
    # Deterministic per-map seed independent of dict/hash randomization
    mixed = ((base_seed * 6364136223846793005) + (map_index + 1) * 1442695040888963407) & ((1 << 64) - 1)
    return random.Random(mixed)


def _build_corridor_meta(corridors: list, rooms_by_id: dict, edge_warnings: dict[str, str]) -> list[dict]:
    meta: list[dict] = []
    for st in corridors:
        if st.is_secret:
            continue
        ra = rooms_by_id[st.room_a_id]
        rb = rooms_by_id[st.room_b_id]
        ek = canonical_edge_key(st.room_a_id, st.room_b_id)
        slice_boxes: list[tuple[int, int, int, int]] = []
        for sl in st.footprints:
            if not sl:
                continue
            gx0 = min(c[0] for c in sl)
            gy0 = min(c[1] for c in sl)
            gx1 = max(c[0] for c in sl) + 1
            gy1 = max(c[1] for c in sl) + 1
            slice_boxes.append((gx0 * MICRO_CELL, gy0 * MICRO_CELL, gx1 * MICRO_CELL, gy1 * MICRO_CELL))
        kind = "loop" if st.edge.is_loop else "mst"
        meta.append({
            "edge_key": ek,
            "room_a": st.room_a_id,
            "room_b": st.room_b_id,
            "room_a_name": ra.name,
            "room_b_name": rb.name,
            "kind": kind,
            "width_units": st.width_cells * MICRO_CELL,
            "elev_delta": rb.floor_h - ra.floor_h,
            "key_color": st.edge.key_color,
            "has_bar": bool(st.bar_indices),
            "has_lift": bool(st.lift_slices),
            "door_count": len(st.door_indices),
            "connection_type": st.connection_type,
            "is_diagonal": st.is_diagonal,
            "slice_boxes": slice_boxes,
            "warning": edge_warnings.get(ek, ""),
        })
    return meta


def generate_map(config: MapConfig, map_index: int = 0) -> GeneratedMap:
    """Generate and BSP-compile a single complete Doom map deterministically."""
    cfg = config.copy().validate()
    # Register any custom themes & prefabs embedded in config/preset JSON before resolving rooms
    for name, td in cfg.custom_themes.items():
        if name.lower() not in BUILTIN_THEME_NAMES:
            register_custom_theme(theme_from_dict({**td, "name": name}))
    for name, pd in cfg.custom_prefabs.items():
        if name.lower() not in BUILTIN_PREFAB_NAMES:
            register_custom_prefab(prefab_from_dict({**pd, "name": name}))

    slot_cfg, slot_plan = resolve_slot_config(cfg, map_index)
    room_ov = cfg.get_room_overrides(map_index)
    edge_ov = cfg.get_edge_overrides(map_index)

    layout_rng = _derive_map_rng(slot_cfg.seed, map_index)
    detail_rng = (
        layout_rng
        if slot_cfg.variation_seed == 0
        else _derive_map_rng(slot_cfg.seed ^ (slot_cfg.variation_seed * 2654435761), map_index + 997)
    )
    slot = slot_cfg.map_slot_name(map_index)

    # 1. Macro layout (rooms, MST, progression zones, loops, secrets, prefabs, edge overrides)
    plan = generate_layout(
        slot_cfg, layout_rng, detail_rng=detail_rng,
        room_overrides=room_ov, edge_overrides=edge_ov,
        map_index=map_index,
    )

    # 2. Elevations, corridor routing, flat doors, <=16-step stairs, lifts, lookout windows
    assign_room_elevations(plan, slot_cfg, detail_rng, room_overrides=room_ov, edge_overrides=edge_ov)
    corridors, windows = route_corridors(plan, slot_cfg, detail_rng, edge_overrides=edge_ov)

    # 3. Micro-cell geometry (squares, 45° triangles, pillars, skylights, pedestals, pits, prefabs, exit)
    geom = build_geometry(plan, corridors, windows, slot_cfg, detail_rng, room_overrides=room_ov)

    # 4. Half-edge compilation, collinear merging, textures & HOM prevention
    vertices, sidedefs, linedefs = compile_linedefs(geom)

    # 5. Entities (starts, keys, weapons, monsters, ammo, health, barrels, decor)
    things, start_pos, m_easy, m_med, m_hard = populate_entities(
        plan, geom, slot_cfg, map_index, detail_rng, room_overrides=room_ov
    )

    rooms_by_id = {r.room_id: r for r in plan.rooms}
    edge_tuples = [(e.a, e.b, e.key_color) for e in plan.edges]
    map_title = slot_plan.title if (slot_plan and slot_plan.title) else slot
    map_data = MapData(
        slot=slot,
        seed=slot_cfg.seed,
        game=slot_cfg.game,
        theme=slot_cfg.theme,
        layout=slot_cfg.layout,
        vertices=vertices,
        sectors=geom.sectors,
        sidedefs=sidedefs,
        linedefs=linedefs,
        things=things,
        rooms=plan.rooms,
        door_markers=geom.door_markers,
        lift_markers=geom.lift_markers,
        teleporter_links=geom.teleporter_links,
        switch_bar_links=geom.switch_bar_links,
        trap_markers=geom.trap_markers,
        bridge_links=geom.bridge_links,
        crusher_markers=geom.crusher_markers,
        progression_flow=compute_progression_flow(plan),
        corridor_meta=_build_corridor_meta(corridors, rooms_by_id, plan.edge_warnings),
        iso_polys=extract_iso_polys(geom, corridors=corridors),
        map_title=map_title,
        edges=edge_tuples,
        exit_pos=geom.exit_info.alcove_pos if geom.exit_info else None,
        start_pos=start_pos,
    )

    # 6. Built-in BSP, BLOCKMAP, REJECT compilation
    bsp = compile_bsp(map_data)
    map_data.vertices = bsp.vertices
    map_data.bsp_splits = bsp.split_segments
    map_data.recompute_bounds()

    non_secret_rooms = sum(1 for r in plan.rooms if r.role != "secret")
    est_minutes = max(1.0, round(non_secret_rooms * 0.45 + m_med * 0.06 + len(plan.keys_placed) * 0.8, 1))
    soundblock_lines = sum(1 for ld in map_data.linedefs if ld.flags & ML_SOUNDBLOCK)
    ambush_monsters = sum(1 for th in map_data.things if th.flags & MTF_AMBUSH)
    direct_conns = sum(1 for st in corridors if not st.is_secret and st.connection_type in ("archway", "threshold", "foyer"))
    hall_conns = sum(1 for st in corridors if not st.is_secret and st.connection_type in ("corridor", "diagonal"))
    diag_conns = sum(1 for st in corridors if not st.is_secret and st.is_diagonal)
    tp_wings = sum(1 for e in plan.edges if e.is_teleport)
    map_data.stats = GenerationStats(
        slot=slot,
        seed=slot_cfg.seed,
        game=slot_cfg.game,
        theme=slot_cfg.theme,
        layout=slot_cfg.layout,
        rooms=non_secret_rooms,
        secrets=len(plan.secret_room_ids),
        keys=list(plan.keys_placed.keys()),
        sectors=len(map_data.sectors),
        linedefs=len(map_data.linedefs),
        sidedefs=len(map_data.sidedefs),
        vertices=len(bsp.vertices),
        subsectors=len(bsp.subsectors),
        nodes=len(bsp.nodes),
        monsters_easy=m_easy,
        monsters_medium=m_med,
        monsters_hard=m_hard,
        total_things=len(map_data.things),
        doors=len(geom.doors),
        stairs=geom.stair_sector_count,
        lifts=len(geom.lifts),
        teleporters=len(geom.teleporter_links),
        traps=len(geom.traps),
        switch_bars=len(geom.bars),
        setpieces=geom.setpiece_count,
        dynamic_lights=geom.dynamic_light_count,
        bridges=len(geom.bridges),
        crushers=len(geom.crushers),
        parapets=geom.parapet_count,
        soundblock_lines=soundblock_lines,
        ambush_monsters=ambush_monsters,
        shaped_rooms=geom.shaped_room_count,
        overlooks=geom.overlook_count,
        boss_arenas=geom.boss_arena_count,
        direct_connections=direct_conns,
        corridor_connections=hall_conns,
        diagonal_corridors=diag_conns,
        teleport_wings=tp_wings,
        estimated_minutes=est_minutes,
        warnings=list(plan.edge_warnings.values()),
    )
    map_data.diagnostics = analyze_map(map_data)

    return GeneratedMap(map_data=map_data, bsp=bsp)


def generate_wad(config: MapConfig, output_path: str | Path | None = None) -> GeneratedWad:
    """Generate a single-map or multi-map PWAD (plus optional campaign UMAPINFO/MAPINFO)."""
    cfg = config.copy().validate()
    maps: list[GeneratedMap] = [
        generate_map(cfg, idx) for idx in range(cfg.map_count)
    ]

    extra_lumps: list[tuple[str, bytes]] = []
    umap_text = ""
    mapi_text = ""
    if cfg.campaign.enabled:
        slot_plans: list[MapSlotPlan] = []
        for idx in range(cfg.map_count):
            _sc, sp = resolve_slot_config(cfg, idx)
            slot_plans.append(sp if sp is not None else MapSlotPlan(map_index=idx))
        if cfg.campaign.emit_umapinfo:
            umap_text = generate_umapinfo(cfg, maps, slot_plans)
            extra_lumps.append(("UMAPINFO", umap_text.encode("ascii")))
        if cfg.campaign.emit_mapinfo:
            mapi_text = generate_mapinfo(cfg, maps, slot_plans)
            extra_lumps.append(("MAPINFO", mapi_text.encode("ascii")))

    lump_arg = extra_lumps if extra_lumps else None
    wad_bytes = serialize_pwad([(gm.map_data, gm.bsp) for gm in maps], extra_lumps=lump_arg)
    gen = GeneratedWad(
        config=cfg,
        maps=maps,
        wad_bytes=wad_bytes,
        umapinfo_text=umap_text,
        mapinfo_text=mapi_text,
    )
    if output_path is not None:
        write_pwad(output_path, [(gm.map_data, gm.bsp) for gm in maps], extra_lumps=lump_arg)
    return gen
