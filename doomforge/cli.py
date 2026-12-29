"""Command-line interface for batch/scripted DoomForge map generation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import (
    AMMO_BALANCES,
    CORRIDOR_WIDTHS,
    DECORATION_DENSITIES,
    DOOR_FREQUENCIES,
    GAMES,
    GAME_MODES,
    HEALTH_BALANCES,
    LAYOUT_STYLES,
    LIGHTING_MOODS,
    MAP_FORMATS,
    MAP_SIZES,
    MONSTER_DENSITIES,
    MONSTER_TIERS,
    MapConfig,
    PRESETS,
    ROOM_DETAILS,
    THEMES,
    VERTICALITIES,
    parse_seed,
)
from .generator import generate_wad
from .validator import validate_wad, verify_walkability


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="doomforge",
        description="DoomForge — Procedural Doom I & Doom II WAD map generator.",
    )
    p.add_argument("--cli", action="store_true", help="Run in headless CLI mode.")
    p.add_argument("--preset", choices=sorted(PRESETS.keys()), help="Start from a built-in preset.")
    p.add_argument("--load-preset", metavar="JSON", help="Load configuration from a JSON preset file.")
    p.add_argument("--game", choices=GAMES, help="Target game (doom2 or doom1).")
    p.add_argument("--mode", dest="game_mode", choices=GAME_MODES, help="Gameplay mode (singleplayer, coop, or deathmatch).")
    p.add_argument("--format", dest="map_format", choices=MAP_FORMATS, help="Map compatibility format (vanilla, boom, or mbf21).")
    p.add_argument("--maps", type=int, dest="map_count", help="Number of maps (1-32 Doom II, 1-9 Doom I).")
    p.add_argument("--episode", type=int, choices=(1, 2, 3, 4), help="Episode number for Doom I.")
    p.add_argument("--seed", help="Integer or string seed for deterministic generation.")
    p.add_argument("--title", dest="wad_title", help="Display title for the generated WAD.")
    p.add_argument("--size", choices=MAP_SIZES, help="Map size / room count preset.")
    p.add_argument("--theme", choices=THEMES, help="Visual texture theme.")
    p.add_argument("--layout", choices=LAYOUT_STYLES, help="Room layout algorithm.")
    p.add_argument("--loop-factor", type=float, help="Extra same-zone loop ratio (0.0-1.0).")
    p.add_argument("--corridor-width", type=int, choices=CORRIDOR_WIDTHS, help="Corridor width in units.")
    p.add_argument("--detail", dest="room_detail", choices=ROOM_DETAILS, help="Architectural detail level.")
    p.add_argument("--verticality", choices=VERTICALITIES, help="Height variation across rooms.")
    p.add_argument("--doors", dest="door_frequency", choices=DOOR_FREQUENCIES, help="Door frequency.")
    p.add_argument("--lighting", choices=LIGHTING_MOODS, help="Base lighting mood.")
    p.add_argument("--decor", dest="decoration_density", choices=DECORATION_DENSITIES, help="Decoration density.")
    p.add_argument("--keys", dest="key_count", type=int, choices=(0, 1, 2, 3), help="Key-locked progression count.")
    p.add_argument("--secrets", dest="secret_count", type=int, choices=(0, 1, 2, 3, 4, 5), help="Secret room count.")
    p.add_argument("--density", dest="monster_density", choices=MONSTER_DENSITIES, help="Monster density.")
    p.add_argument("--tier", dest="monster_tier", choices=MONSTER_TIERS, help="Monster roster tier.")
    p.add_argument("--ammo", dest="ammo_balance", choices=AMMO_BALANCES, help="Ammo abundance.")
    p.add_argument("--health", dest="health_balance", choices=HEALTH_BALANCES, help="Health/armor abundance.")
    p.add_argument("--no-outdoor", action="store_true", help="Disable outdoor sky courtyards.")
    p.add_argument("--no-hazards", action="store_true", help="Disable damaging hazard pits.")
    p.add_argument("--no-windows", action="store_true", help="Disable lookout windows.")
    p.add_argument("--no-pillars", action="store_true", help="Disable interior pillars.")
    p.add_argument("--no-octagons", action="store_true", help="Disable octagonal chamfered rooms.")
    p.add_argument("--no-lifts", action="store_true", help="Disable corridor lifts/elevators.")
    p.add_argument("--no-teleporters", action="store_true", help="Disable teleporter pairs.")
    p.add_argument("--no-traps", action="store_true", help="Disable key-pickup ambush trap closets.")
    p.add_argument("--no-switch-bars", action="store_true", help="Disable switch-operated security bars.")
    p.add_argument("--no-setpieces", action="store_true", help="Disable handcrafted setpiece room archetypes.")
    p.add_argument("--no-dynamic-lights", action="store_true", help="Disable flickering/strobing/glowing sector lights.")
    p.add_argument("--no-bridges", action="store_true", help="Disable switch-raised hazard bridges.")
    p.add_argument("--no-crushers", action="store_true", help="Disable corridor crushing ceiling traps.")
    p.add_argument("--no-parapets", action="store_true", help="Disable sky courtyard battlements/parapets.")
    p.add_argument("--no-sound-blocking", action="store_true", help="Disable smart ML_SOUNDBLOCK and ambush staging.")
    p.add_argument("--no-shaped-rooms", action="store_true", help="Disable L-shaped and T-shaped room cutouts.")
    p.add_argument("--no-boss-arena", action="store_true", help="Disable dedicated boss arena finale setpieces.")
    p.add_argument("--no-secret-exits", action="store_true", help="Disable secret exit alcoves and bonus secret campaign maps.")
    p.add_argument("--no-walkover-traps", action="store_true", help="Disable lowering-wall walkover monster closets.")
    p.add_argument("--no-remote-switches", action="store_true", help="Disable remote switch-unlocked bonus rooms.")
    p.add_argument("--no-caverns", action="store_true", help="Disable natural cavern room archetypes.")
    p.add_argument("--no-rotundas", action="store_true", help="Disable circular rotunda room archetypes.")
    p.add_argument("--no-balconies", action="store_true", help="Disable wrap-around balcony court archetypes.")
    p.add_argument("--no-boom-conveyors", action="store_true", help="Disable Boom 253 scrolling conveyor floors.")
    p.add_argument("--no-boom-translucent", action="store_true", help="Disable Boom 260 translucent windows and 242 deep water.")
    p.add_argument("--no-boom-silent-tp", action="store_true", help="Disable Boom 208 silent teleporters.")
    p.add_argument("--no-boom-voodoo", action="store_true", help="Disable Boom/MBF21 voodoo-doll scripted encounters.")
    p.add_argument("--no-udmf-3d-floors", action="store_true", help="Disable UDMF room-over-room 3D floors.")
    p.add_argument("--no-udmf-overpasses", action="store_true", help="Disable UDMF multi-story overpass bridges.")
    p.add_argument("--no-udmf-slopes", action="store_true", help="Disable UDMF sloped ramps (Plane_Align).")
    p.add_argument("--no-udmf-colors", action="store_true", help="Disable UDMF colored lighting and fog.")
    p.add_argument("--no-udmf-lights", action="store_true", help="Disable UDMF dynamic point light Things (9800-9802).")
    p.add_argument("--oneway-shortcuts", action="store_true", help="Enable one-way dropoff loop shortcuts.")
    p.add_argument("--multi-switches", action="store_true", help="Enable multi-switch sequence lock reward vaults.")
    p.add_argument("--key-door-framing", action="store_true", help="Enable Romero-style key door framing & beacon torches.")
    p.add_argument("--monster-cages", action="store_true", help="Enable windowed MIDBARS3 monster cages & recessed consoles.")
    p.add_argument("--vignettes", action="store_true", help="Enable environmental storytelling vignettes.")
    p.add_argument("--teleport-waves", action="store_true", help="Enable vanilla-compatible sound-tunnel teleport ambush waves.")
    p.add_argument("--no-udmf-water-pools", action="store_true", help="Disable UDMF swimmable translucent 3D liquid pools.")
    p.add_argument("--share-code", metavar="CODE", help="Load configuration from a compact DF1-... share code.")
    p.add_argument("--print-share-code", action="store_true", help="Print the compact DF1-... share code for the generated WAD.")
    p.add_argument("--combine", nargs="+", metavar="WAD", help="Combine multiple PWAD files into a single multi-map megawad.")
    from .config import MUTATORS
    p.add_argument("--mutator", choices=MUTATORS, help="Gameplay challenge mutator (standard, pistol_start, tyson, speedrun, survival, slaughter).")
    p.add_argument("--bundle-graphics", action="store_true", help="Embed custom TITLEPIC, INTERPIC, M_DOOM, CREDIT, and CWILV/WILV level name graphics.")
    p.add_argument("--bundle-skies", action="store_true", help="Embed procedural seamless 256x128 sky patches (RSKY1..3 / SKY1..3).")
    p.add_argument("--bundle-dehacked", action="store_true", help="Embed universal DeHackEd/BEX [STRINGS] lump for Vanilla/Crispy/DSDA automap names.")
    p.add_argument("--bundle-music", action="store_true", help="Embed adaptive procedural Doom-style looping MIDI music lumps.")
    p.add_argument("--inspect", metavar="WAD_PATH", help="Inspect an existing external Doom I/II or UDMF WAD file.")
    p.add_argument("--map-slot", metavar="SLOT", help="Optional map slot filter when using --inspect (e.g. MAP01 or E1M1).")
    p.add_argument("--remix-out", metavar="WAD_PATH", help="Remix an inspected external WAD with mutator & packaging flags and save to WAD_PATH.")
    p.add_argument("--export-txt", metavar="TXT_PATH", help="Export an idgames-formatted .txt release sheet.")
    p.add_argument("--export-showcase", metavar="HTML_PATH", help="Export a self-contained HTML5 showcase gallery.")
    p.add_argument("--capture-engine-shots", action="store_true", help="Capture live dsda-doom screenshots for --export-showcase (when available).")
    p.add_argument("--no-barrels", action="store_true", help="Disable explosive barrels.")
    p.add_argument("--allow-boss", action="store_true", help="Allow Cyberdemons & Spider Masterminds.")
    p.add_argument("--campaign", action="store_true", help="Enable campaign progression with UMAPINFO & MAPINFO lumps.")
    from .campaign import CAMPAIGN_ARCS
    p.add_argument("--campaign-arc", choices=CAMPAIGN_ARCS, help="Campaign progression curve.")
    p.add_argument("--campaign-name", help="Campaign title for UMAPINFO / MAPINFO metadata.")
    p.add_argument("--prefab", action="append", metavar="SLUG", help="Stamp a reusable room prefab into each map (repeatable).")
    p.add_argument("-o", "--output", default="doomforge_out.wad", help="Output PWAD file path.")
    p.add_argument("--sheet", metavar="PNG_PATH", help="Export a combined 2D + Iso 3D + Diagnostics PNG map sheet for the first map.")
    p.add_argument("--validate", action="store_true", help="Run full binary/UDMF WAD validation after generation.")
    p.add_argument("--verify-walkability", action="store_true", help="Run strict 16u-radius reachability/walkability check.")
    p.add_argument("--verify-uv-max", action="store_true", help="Require UV-Max 100%% kills & 100%% secrets reachability.")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.inspect:
        from .wad_loader import load_external_wad, remix_external_wad
        if args.remix_out:
            gen = remix_external_wad(
                args.inspect,
                mutator=args.mutator or "standard",
                bundle_skies=bool(args.bundle_skies),
                bundle_dehacked=bool(args.bundle_dehacked),
                bundle_music=bool(args.bundle_music),
                bundle_title_graphics=bool(args.bundle_graphics),
                wad_title=args.wad_title or "",
                only_slot=args.map_slot,
                seed=parse_seed(args.seed) if args.seed is not None else 1337,
            )
            r_out = Path(args.remix_out)
            r_out.write_bytes(gen.wad_bytes)
            print(f"Remixed {args.inspect} -> {r_out} ({len(gen.wad_bytes):,} bytes) — {gen.config.game.upper()} [{gen.config.map_format.upper()}] Mut:{gen.config.mutator}")
        else:
            gen = load_external_wad(args.inspect, only_slot=args.map_slot)
            print(f"Inspected {args.inspect} ({len(gen.wad_bytes):,} bytes) — {gen.config.game.upper()} [{gen.config.map_format.upper()}], {len(gen.maps)} map(s)")
        for gm in gen.maps:
            st = gm.map_data.stats
            summ = (gm.map_data.diagnostics or {}).get("summary") or {}
            grade = summ.get("grade", "-")
            score = summ.get("score", 0)
            if st:
                print(f"  {st.summary_text()} | Grade {grade} ({score})")
        if args.sheet and gen.maps:
            from .map_sheet import render_map_sheet_png
            sheet_path = render_map_sheet_png(gen.maps[0].map_data, args.sheet)
            print(f"Exported map sheet PNG: {sheet_path}")
        if args.export_txt:
            from .release_pack import generate_idgames_txt
            t_path = Path(args.export_txt)
            t_path.parent.mkdir(parents=True, exist_ok=True)
            t_path.write_text(generate_idgames_txt(gen, wad_filename=Path(args.remix_out or args.inspect).name), encoding="utf-8")
            print(f"Exported idgames release txt: {t_path}")
        if args.export_showcase:
            from .release_pack import export_html_showcase
            s_path = export_html_showcase(gen, args.export_showcase, include_engine_shots=bool(args.capture_engine_shots))
            print(f"Exported HTML showcase: {s_path}")
        if args.validate:
            from .themes import get_all_theme_flats, get_all_theme_textures
            from .wad import parse_wad_texture_pack
            a_tex = set(get_all_theme_textures(include_external=True))
            a_flats = set(get_all_theme_flats(include_external=True))
            try:
                src_pack = parse_wad_texture_pack(args.inspect)
                a_tex.update(src_pack.get("all_textures", ()))
                a_flats.update(src_pack.get("all_flats", ()))
            except Exception:
                pass
            report = validate_wad(
                gen.wad_bytes,
                game=gen.config.game,
                map_format=gen.config.map_format,
                allowed_textures=a_tex,
                allowed_flats=a_flats,
            )
            print(f"Validation: {report.summary()}")
            if not report.ok:
                return 1
        if args.verify_walkability:
            wrep = verify_walkability(gen.wad_bytes, game=gen.config.game)
            print(f"Walkability: {wrep.summary()}")
            if not wrep.ok:
                return 1
        return 0

    if args.combine:
        from .wad_loader import combine_wads
        out_path = Path(args.output)
        cgen = combine_wads(
            list(args.combine),
            game=args.game or "auto",
            wad_title=args.wad_title or "DoomForge Megawad",
            mutator=args.mutator or "standard",
            bundle_skies=bool(args.bundle_skies),
            bundle_dehacked=bool(args.bundle_dehacked),
            bundle_music=bool(args.bundle_music),
            bundle_title_graphics=bool(args.bundle_graphics),
            seed=parse_seed(args.seed) if args.seed is not None else 1337,
        )
        out_path.write_bytes(cgen.wad_bytes)
        print(f"Combined {len(args.combine)} WAD(s) -> {out_path} ({len(cgen.wad_bytes):,} bytes, {len(cgen.maps)} map(s)) — {cgen.config.game.upper()} [{cgen.config.map_format.upper()}]")
        for gm in cgen.maps:
            if gm.map_data.stats:
                print("  " + gm.map_data.stats.summary_text())
        if args.sheet and cgen.maps:
            from .map_sheet import render_map_sheet_png
            print(f"Exported map sheet PNG: {render_map_sheet_png(cgen.maps[0].map_data, args.sheet)}")
        if args.export_txt:
            from .release_pack import generate_idgames_txt
            t_path = Path(args.export_txt)
            t_path.parent.mkdir(parents=True, exist_ok=True)
            t_path.write_text(generate_idgames_txt(cgen, wad_filename=out_path.name), encoding="utf-8")
            print(f"Exported idgames release txt: {t_path}")
        if args.export_showcase:
            from .release_pack import export_html_showcase
            print(f"Exported HTML showcase: {export_html_showcase(cgen, args.export_showcase, include_engine_shots=bool(args.capture_engine_shots))}")
        if args.validate:
            report = validate_wad(cgen.wad_bytes, game=cgen.config.game, map_format=cgen.config.map_format)
            print(f"Validation: {report.summary()}")
            if not report.ok:
                return 1
        if args.verify_walkability or args.verify_uv_max:
            wrep = verify_walkability(cgen.wad_bytes, game=cgen.config.game)
            print(f"Walkability: {wrep.summary()}")
            if not wrep.ok or (args.verify_uv_max and not wrep.uv_max_ok):
                return 1
        return 0

    if args.share_code:
        from .config import decode_share_code
        cfg = decode_share_code(args.share_code)
    elif args.load_preset:
        cfg = MapConfig.load_json(args.load_preset)
    elif args.preset:
        cfg = PRESETS[args.preset].copy()
    else:
        cfg = MapConfig()

    overrides = (
        "game", "game_mode", "map_format", "mutator", "map_count", "episode", "wad_title", "size", "theme", "layout",
        "loop_factor", "corridor_width", "room_detail", "verticality", "door_frequency",
        "lighting", "decoration_density", "key_count", "secret_count", "monster_density",
        "monster_tier", "ammo_balance", "health_balance",
    )
    for field_name in overrides:
        val = getattr(args, field_name)
        if val is not None:
            setattr(cfg, field_name, val)

    if args.seed is not None:
        cfg.seed = parse_seed(args.seed)
    if args.no_outdoor:
        cfg.include_outdoor = False
    if args.no_hazards:
        cfg.include_hazards = False
    if args.no_windows:
        cfg.include_windows = False
    if args.no_pillars:
        cfg.include_pillars = False
    if args.no_octagons:
        cfg.include_octagons = False
    if args.no_lifts:
        cfg.include_lifts = False
    if args.no_teleporters:
        cfg.include_teleporters = False
    if args.no_traps:
        cfg.include_traps = False
    if args.no_switch_bars:
        cfg.include_switch_bars = False
    if args.no_setpieces:
        cfg.include_setpieces = False
    if args.no_dynamic_lights:
        cfg.include_dynamic_lights = False
    if args.no_bridges:
        cfg.include_bridges = False
    if args.no_crushers:
        cfg.include_crushers = False
    if args.no_parapets:
        cfg.include_parapets = False
    if args.no_sound_blocking:
        cfg.include_sound_blocking = False
    if args.no_shaped_rooms:
        cfg.include_shaped_rooms = False
    if args.no_boss_arena:
        cfg.include_boss_arena = False
    if args.no_secret_exits:
        cfg.include_secret_exits = False
    if args.no_walkover_traps:
        cfg.include_walkover_traps = False
    if args.no_remote_switches:
        cfg.include_remote_switches = False
    if args.no_caverns:
        cfg.include_caverns = False
    if args.no_rotundas:
        cfg.include_rotundas = False
    if args.no_balconies:
        cfg.include_balconies = False
    if args.no_boom_conveyors:
        cfg.include_boom_conveyors = False
    if args.no_boom_translucent:
        cfg.include_boom_translucent = False
    if args.no_boom_silent_tp:
        cfg.include_boom_silent_tp = False
    if args.no_boom_voodoo:
        cfg.include_boom_voodoo = False
    if args.no_udmf_3d_floors:
        cfg.include_udmf_3d_floors = False
    if args.no_udmf_overpasses:
        cfg.include_udmf_overpasses = False
    if args.no_udmf_slopes:
        cfg.include_udmf_slopes = False
    if args.no_udmf_colors:
        cfg.include_udmf_colored_lights = False
    if args.no_udmf_lights:
        cfg.include_udmf_dynamic_lights = False
    if args.oneway_shortcuts:
        cfg.include_oneway_shortcuts = True
    if args.multi_switches:
        cfg.include_multi_switches = True
    if args.key_door_framing:
        cfg.include_key_door_framing = True
    if args.monster_cages:
        cfg.include_monster_cages = True
    if args.vignettes:
        cfg.include_vignettes = True
    if args.teleport_waves:
        cfg.include_teleport_waves = True
    if args.no_udmf_water_pools:
        cfg.include_udmf_water_pools = False
    if args.bundle_graphics:
        cfg.bundle_title_graphics = True
    if args.bundle_skies:
        cfg.bundle_skies = True
    if args.bundle_dehacked:
        cfg.bundle_dehacked = True
    if args.bundle_music:
        cfg.bundle_music = True
    if args.no_barrels:
        cfg.include_barrels = False
    if args.allow_boss:
        cfg.allow_cyber_spider = True
    if args.prefab:
        cfg.enabled_prefabs = list(dict.fromkeys([*cfg.enabled_prefabs, *[p.strip().lower() for p in args.prefab if p.strip()]]))
    if args.campaign:
        from .campaign import build_campaign_slots
        cfg.campaign.enabled = True
        if args.campaign_name:
            cfg.campaign.campaign_name = args.campaign_name
        if args.campaign_arc:
            cfg.campaign.arc = args.campaign_arc
        cfg.campaign.slots = build_campaign_slots(cfg, arc=cfg.campaign.arc)

    cfg.validate()
    out_path = Path(args.output)
    gen = generate_wad(cfg, output_path=out_path)

    print(f"Generated {out_path} ({len(gen.wad_bytes):,} bytes) — {cfg.game.upper()} [{cfg.map_format.upper()}]")
    if args.print_share_code:
        from .config import encode_share_code
        print(f"Share Code: {encode_share_code(cfg)}")
    for gm in gen.maps:
        if gm.map_data.stats:
            print("  " + gm.map_data.stats.summary_text())

    if args.sheet and gen.maps:
        from .map_sheet import render_map_sheet_png
        sheet_path = render_map_sheet_png(gen.maps[0].map_data, args.sheet)
        print(f"Exported map sheet PNG: {sheet_path}")

    if args.export_txt:
        from .release_pack import generate_idgames_txt
        t_path = Path(args.export_txt)
        t_path.parent.mkdir(parents=True, exist_ok=True)
        t_path.write_text(generate_idgames_txt(gen, wad_filename=out_path.name), encoding="utf-8")
        print(f"Exported idgames release txt: {t_path}")

    if args.export_showcase:
        from .release_pack import export_html_showcase
        s_path = export_html_showcase(gen, args.export_showcase, include_engine_shots=bool(args.capture_engine_shots))
        print(f"Exported HTML showcase: {s_path}")

    if args.validate:
        report = validate_wad(gen.wad_bytes, game=cfg.game, map_format=cfg.map_format)
        print(f"Validation: {report.summary()}")
        for w in report.warnings:
            print(f"  WARN: {w}", file=sys.stderr)
        for e in report.errors:
            print(f"  ERROR: {e}", file=sys.stderr)
        if not report.ok:
            return 1

    if args.verify_walkability or args.verify_uv_max:
        wrep = verify_walkability(gen.wad_bytes, game=cfg.game)
        print(f"Walkability: {wrep.summary()}")
        for detail in wrep.details:
            print(f"  UNREACHABLE: {detail}", file=sys.stderr)
        if not wrep.ok or (args.verify_uv_max and not wrep.uv_max_ok):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
