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


def generate_map(
    config: MapConfig,
    map_index: int = 0,
    *,
    slot_override: str | None = None,
    slot_plan_override: MapSlotPlan | None = None,
    force_secret_exit: bool = False,
) -> GeneratedMap:
    """Generate and BSP-compile a single complete Doom map deterministically."""
    cfg = config.copy().validate()
    # Register any custom themes & prefabs embedded in config/preset JSON before resolving rooms
    for name, td in cfg.custom_themes.items():
        if name.lower() not in BUILTIN_THEME_NAMES:
            register_custom_theme(theme_from_dict({**td, "name": name}))
    for name, pd in cfg.custom_prefabs.items():
        if name.lower() not in BUILTIN_PREFAB_NAMES:
            register_custom_prefab(prefab_from_dict({**pd, "name": name}))

    if slot_plan_override is not None:
        slot_cfg = cfg.copy()
        sp = slot_plan_override.copy().normalize(cfg.game)
        if sp.size:
            slot_cfg.size = sp.size
        if sp.theme:
            slot_cfg.theme = sp.theme
        if sp.layout:
            slot_cfg.layout = sp.layout
        if sp.monster_density:
            slot_cfg.monster_density = sp.monster_density
        if sp.monster_tier:
            slot_cfg.monster_tier = sp.monster_tier
        if sp.key_count is not None:
            slot_cfg.key_count = sp.key_count
        if sp.allow_boss is not None:
            slot_cfg.allow_cyber_spider = sp.allow_boss
        slot_cfg.validate()
        slot_plan = sp
    else:
        slot_cfg, slot_plan = resolve_slot_config(cfg, map_index)

    room_ov = cfg.get_room_overrides(map_index) if slot_override is None else {}
    edge_ov = cfg.get_edge_overrides(map_index) if slot_override is None else {}
    bp_edits = cfg.get_blueprint_edits(map_index) if slot_override is None else {}

    layout_rng = _derive_map_rng(slot_cfg.seed, map_index)
    detail_rng = (
        layout_rng
        if slot_cfg.variation_seed == 0
        else _derive_map_rng(slot_cfg.seed ^ (slot_cfg.variation_seed * 2654435761), map_index + 997)
    )
    slot = slot_override.upper() if slot_override else slot_cfg.map_slot_name(map_index)

    # 1. Macro layout (rooms, MST, progression zones, loops, secrets, prefabs, edge overrides, blueprint edits)
    plan = generate_layout(
        slot_cfg, layout_rng, detail_rng=detail_rng,
        room_overrides=room_ov, edge_overrides=edge_ov,
        map_index=map_index,
        blueprint_edits=bp_edits,
    )

    # 2. Elevations, corridor routing, flat doors, <=16-step stairs, lifts, lookout windows
    assign_room_elevations(plan, slot_cfg, detail_rng, room_overrides=room_ov, edge_overrides=edge_ov)
    corridors, windows = route_corridors(plan, slot_cfg, detail_rng, edge_overrides=edge_ov)

    # 3. Micro-cell geometry (squares, 45° triangles, pillars, skylights, pedestals, pits, prefabs, exits, vaults)
    geom = build_geometry(
        plan, corridors, windows, slot_cfg, detail_rng,
        room_overrides=room_ov,
        force_secret_exit=force_secret_exit,
    )

    # 4. Half-edge compilation, collinear merging, textures & HOM prevention
    vertices, sidedefs, linedefs = compile_linedefs(geom)

    # 5. Entities (starts, keys, weapons, monsters, ammo, health, barrels, decor, DM/Co-op gear, blueprint edits)
    things, start_pos, m_easy, m_med, m_hard, mp_extra_monsters = populate_entities(
        plan, geom, slot_cfg, map_index, detail_rng,
        room_overrides=room_ov,
        blueprint_edits=bp_edits,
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
        remote_switch_links=geom.remote_switch_links,
        dropoff_markers=list(getattr(geom, "dropoff_markers", ())),
        multi_switch_puzzles=list(getattr(geom, "multi_switch_puzzles", ())),
        cage_monster_positions=list(getattr(geom, "cage_monster_positions", ())),
        teleport_wave_links=list(getattr(geom, "teleport_wave_links", ())),
        key_door_beacons=list(getattr(geom, "key_door_beacons", ())),
        satellite_room_ids=list(plan.satellite_room_ids),
        game_mode=slot_cfg.game_mode,
        progression_flow=compute_progression_flow(plan),
        corridor_meta=_build_corridor_meta(corridors, rooms_by_id, plan.edge_warnings),
        iso_polys=extract_iso_polys(geom, corridors=corridors),
        map_title=map_title,
        edges=edge_tuples,
        exit_pos=geom.exit_info.alcove_pos if geom.exit_info else None,
        secret_exit_pos=geom.secret_exit_info.alcove_pos if geom.secret_exit_info else None,
        start_pos=start_pos,
        map_format=slot_cfg.map_format,
        udmf_3d_floors=list(getattr(geom, "udmf_3d_floors", ())),
        udmf_slope_lines=dict(getattr(geom, "udmf_slope_lines", {})),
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
    udmf_dlt = sum(1 for th in map_data.things if th.type_id in (9800, 9801, 9802))
    vig_cnt = sum(1 for th in map_data.things if th.type_id == 24)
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
        secret_exits=1 if geom.secret_exit_info is not None else 0,
        walkover_traps=geom.walkover_trap_count,
        remote_switches=len(geom.remote_switches),
        mp_extra_monsters=mp_extra_monsters,
        map_format=slot_cfg.map_format,
        boom_conveyors=geom.boom_conveyor_count,
        boom_deep_water=geom.boom_deep_water_count,
        boom_translucent=geom.boom_translucent_count,
        boom_voodoo_scripts=geom.boom_voodoo_count,
        boom_voodoo_waves=getattr(geom, "boom_voodoo_waves", 0),
        udmf_3d_floors=len(getattr(geom, "udmf_3d_floors", ())),
        udmf_slopes=len(getattr(geom, "udmf_slope_lines", {})),
        udmf_colored_sectors=getattr(geom, "udmf_colored_count", 0),
        udmf_dynamic_lights=udmf_dlt,
        udmf_overpasses=getattr(geom, "udmf_overpass_count", 0),
        udmf_water_pools=getattr(geom, "udmf_water_pool_count", 0),
        oneway_dropoffs=len(getattr(geom, "dropoff_markers", ())),
        multi_switch_puzzles=len(getattr(geom, "multi_switch_puzzles", ())),
        key_door_frames=getattr(geom, "key_door_frame_count", 0),
        monster_cages=getattr(geom, "monster_cage_count", 0),
        wall_details=getattr(geom, "wall_detail_count", 0),
        vignettes=vig_cnt,
        teleport_waves=len(getattr(geom, "teleport_wave_links", ())),
        mutator=slot_cfg.mutator,
        estimated_minutes=est_minutes,
        warnings=list(plan.edge_warnings.values()),
    )
    map_data.diagnostics = analyze_map(map_data)

    return GeneratedMap(map_data=map_data, bsp=bsp)


def _level_name_lump_for_slot(slot: str) -> str | None:
    su = slot.upper()
    if su.startswith("MAP") and len(su) == 5 and su[3:].isdigit():
        num = int(su[3:]) - 1
        if 0 <= num <= 31:
            return f"CWILV{num:02d}"
    if len(su) == 4 and su[0] == "E" and su[2] == "M" and su[1].isdigit() and su[3].isdigit():
        ep = int(su[1]) - 1
        mp = int(su[3]) - 1
        if 0 <= ep <= 3 and 0 <= mp <= 8:
            return f"WILV{ep}{mp}"
    return None


def _music_lump_for_slot(slot: str, map_index: int, slot_plan: MapSlotPlan | None, game: str) -> str:
    from .campaign import DOOM1_MUSIC, DOOM2_MUSIC

    if slot_plan is not None and slot_plan.music:
        return slot_plan.music.upper()
    su = slot.upper()
    if game == "doom1":
        cand = f"D_{su}"
        if cand in DOOM1_MUSIC:
            return cand
        return DOOM1_MUSIC[map_index % len(DOOM1_MUSIC)]
    if su.startswith("MAP") and len(su) == 5 and su[3:].isdigit():
        num = int(su[3:]) - 1
        if 0 <= num < len(DOOM2_MUSIC):
            return DOOM2_MUSIC[num]
    return DOOM2_MUSIC[map_index % len(DOOM2_MUSIC)]


def generate_wad(config: MapConfig, output_path: str | Path | None = None) -> GeneratedWad:
    """Generate a single-map or multi-map PWAD (plus optional campaign UMAPINFO/MAPINFO, graphics, MIDI & bundled packs)."""
    from .campaign import plan_secret_bonus_maps
    from .packaging import (
        bundle_external_texture_pack_lumps,
        generate_credit_lump,
        generate_dehacked_lump,
        generate_doom_midi,
        generate_interpic_lump,
        generate_level_name_lump,
        generate_m_doom_lump,
        generate_sky_lump,
        generate_titlepic_lump,
        load_doom_palette,
        sky_lump_names_for_game,
    )

    cfg = config.copy().validate()
    maps: list[GeneratedMap] = []
    extra_lumps: list[tuple[str, bytes]] = []
    umap_text = ""
    mapi_text = ""
    all_slot_plans: list[MapSlotPlan | None] = []

    if cfg.campaign.enabled:
        slot_plans: list[MapSlotPlan] = []
        for idx in range(cfg.map_count):
            _sc, sp = resolve_slot_config(cfg, idx)
            slot_plans.append(sp if sp is not None else MapSlotPlan(map_index=idx))
        host_idx, bonuses = plan_secret_bonus_maps(cfg, slot_plans)
        for idx in range(cfg.map_count):
            maps.append(
                generate_map(
                    cfg,
                    idx,
                    slot_plan_override=slot_plans[idx],
                    force_secret_exit=(idx == host_idx),
                )
            )
        all_slot_plans = list(slot_plans)
        for b_slot, b_sp in bonuses:
            maps.append(
                generate_map(
                    cfg,
                    b_sp.map_index,
                    slot_override=b_slot,
                    slot_plan_override=b_sp,
                    force_secret_exit=bool(b_sp.secret_next),
                )
            )
            all_slot_plans.append(b_sp)
        if cfg.campaign.emit_umapinfo:
            umap_text = generate_umapinfo(cfg, maps, all_slot_plans)
            extra_lumps.append(("UMAPINFO", umap_text.encode("ascii")))
        if cfg.campaign.emit_mapinfo:
            mapi_text = generate_mapinfo(cfg, maps, all_slot_plans)
            extra_lumps.append(("MAPINFO", mapi_text.encode("ascii")))
    else:
        for idx in range(cfg.map_count):
            _sc, sp = resolve_slot_config(cfg, idx)
            maps.append(generate_map(cfg, idx))
            all_slot_plans.append(sp)

    # Self-contained megawad packaging (Phases 15 & 20)
    if cfg.bundle_external_textures and cfg.custom_themes:
        ext_lumps = bundle_external_texture_pack_lumps(maps, cfg.custom_themes, game=cfg.game)
        if ext_lumps:
            extra_lumps.extend(ext_lumps)

    pal: list[tuple[int, int, int]] | None = None
    if cfg.bundle_title_graphics or cfg.bundle_skies:
        pal = load_doom_palette(game=cfg.game)

    if cfg.bundle_title_graphics:
        wad_title = cfg.wad_title or "DOOMFORGE"
        sub = f"{len(maps)} MAP(S) - {cfg.map_format.upper()}"
        author = (cfg.campaign.author if cfg.campaign and cfg.campaign.author else "DOOMFORGE STUDIO")
        extra_lumps.append(("TITLEPIC", generate_titlepic_lump(wad_title, subtitle=sub, palette=pal, game=cfg.game)))
        extra_lumps.append(("INTERPIC", generate_interpic_lump(wad_title, palette=pal, game=cfg.game)))
        extra_lumps.append(("M_DOOM", generate_m_doom_lump(wad_title, palette=pal, game=cfg.game)))
        extra_lumps.append(("CREDIT", generate_credit_lump(wad_title, subtitle=sub, author=author, palette=pal, game=cfg.game)))
        seen_lv: set[str] = set()
        for gm in maps:
            lv_name = _level_name_lump_for_slot(gm.map_data.slot)
            if lv_name and lv_name not in seen_lv:
                seen_lv.add(lv_name)
                label = gm.map_data.map_title or gm.map_data.slot
                extra_lumps.append((lv_name, generate_level_name_lump(label, palette=pal, game=cfg.game)))

    if cfg.bundle_skies:
        sky_names = sky_lump_names_for_game(cfg.game)
        sky_themes = (
            ("techbase", "fortress", "hell")
            if cfg.theme == "mixed"
            else (cfg.theme, "industrial" if cfg.theme == "techbase" else cfg.theme, "hell" if cfg.theme != "hell" else "fortress")
        )
        for s_idx, (sname, stheme) in enumerate(zip(sky_names, sky_themes)):
            extra_lumps.append((sname, generate_sky_lump(theme_name=stheme, seed=cfg.seed + s_idx * 97, palette=pal, game=cfg.game)))

    if cfg.bundle_dehacked:
        extra_lumps.append(("DEHACKED", generate_dehacked_lump(cfg, maps, all_slot_plans)))

    if cfg.map_format == "udmf":
        from .campaign import build_zmapinfo
        extra_lumps.append(("ZMAPINFO", build_zmapinfo(cfg, maps, all_slot_plans)))

    if cfg.bundle_music:
        seen_mus: set[str] = set()
        for idx, gm in enumerate(maps):
            sp = all_slot_plans[idx] if idx < len(all_slot_plans) else None
            mus_name = _music_lump_for_slot(gm.map_data.slot, idx, sp, cfg.game)
            if mus_name not in seen_mus:
                seen_mus.add(mus_name)
                intensity = "normal"
                if cfg.mutator == "slaughter" or cfg.monster_density == "slaughter" or (gm.map_data.stats and gm.map_data.stats.boss_arenas > 0):
                    intensity = "high"
                elif cfg.mutator == "survival" or cfg.monster_density in ("none", "low"):
                    intensity = "low"
                extra_lumps.append((
                    mus_name,
                    generate_doom_midi(
                        seed=gm.map_data.seed,
                        map_index=idx,
                        theme_name=gm.map_data.theme,
                        intensity=intensity,
                    ),
                ))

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
