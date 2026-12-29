"""Comprehensive matrix, determinism, preset, and IWAD asset verification tests."""

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path

from doomforge.config import (
    LAYOUT_STYLES,
    MAP_SIZES,
    MONSTER_DENSITIES,
    MONSTER_TIERS,
    MapConfig,
    PRESETS,
    THEMES,
)
from doomforge.generator import generate_wad
from doomforge.themes import get_all_theme_flats, get_all_theme_textures
from doomforge.validator import validate_wad
from doomforge.wad import read_wad_directory


def _load_iwad_assets(path: str) -> tuple[set[str], set[str]]:
    raw = Path(path).read_bytes()
    _ident, lumps = read_wad_directory(raw)
    textures: set[str] = set()
    flats: set[str] = set()
    in_flats = False
    for name, payload in lumps:
        if name in ("TEXTURE1", "TEXTURE2") and len(payload) >= 4:
            count = struct.unpack_from("<i", payload, 0)[0]
            offsets = struct.unpack_from(f"<{count}i", payload, 4)
            for ofs in offsets:
                tname = payload[ofs : ofs + 8].split(b"\x00", 1)[0].decode("ascii", "ignore").upper()
                if tname:
                    textures.add(tname)
        elif name in ("F_START", "FF_START"):
            in_flats = True
        elif name in ("F_END", "FF_END"):
            in_flats = False
        elif in_flats and len(payload) == 4096:
            flats.add(name)
    return textures, flats


class TestWadGeneration(unittest.TestCase):
    def test_freedoom_iwad_assets_verified(self) -> None:
        all_tex = get_all_theme_textures()
        all_flats = get_all_theme_flats()
        for iwad_path in ("/usr/share/games/doom/freedoom1.wad", "/usr/share/games/doom/freedoom2.wad"):
            if not Path(iwad_path).is_file():
                continue
            iwad_tex, iwad_flats = _load_iwad_assets(iwad_path)
            missing_t = sorted(all_tex - iwad_tex)
            missing_f = sorted(all_flats - iwad_flats)
            self.assertEqual(missing_t, [], f"Missing textures in {iwad_path}: {missing_t}")
            self.assertEqual(missing_f, [], f"Missing flats in {iwad_path}: {missing_f}")

    def test_seed_determinism_byte_identical(self) -> None:
        cfg = MapConfig(game="doom2", size="medium", theme="mixed", layout="tech_complex", seed=4242, key_count=3, secret_count=2)
        w1 = generate_wad(cfg).wad_bytes
        w2 = generate_wad(cfg).wad_bytes
        self.assertEqual(w1, w2)

        cfg_other = cfg.copy()
        cfg_other.seed = 4243
        w3 = generate_wad(cfg_other).wad_bytes
        self.assertNotEqual(w1, w3)

    def test_all_presets_valid(self) -> None:
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                cfg = preset.copy()
                cfg.seed = 1234
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game=cfg.game)
                self.assertTrue(rep.ok, f"Preset {name} failed validation: {rep.errors}")

    def test_preset_json_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "custom.json"
            orig = PRESETS["Classic E1"].copy()
            orig.seed = 777
            orig.save_json(p)
            loaded = MapConfig.load_json(p)
            self.assertEqual(orig.to_dict(), loaded.to_dict())

    def test_all_themes_and_layouts_both_games(self) -> None:
        for game in ("doom2", "doom1"):
            for theme in THEMES:
                cfg = MapConfig(game=game, theme=theme, size="small", layout="dungeon", key_count=2, secret_count=2, seed=17)
                with self.subTest(game=game, theme=theme):
                    gen = generate_wad(cfg)
                    rep = validate_wad(gen.wad_bytes, game=game)
                    self.assertTrue(rep.ok, rep.errors)
            for layout in LAYOUT_STYLES:
                cfg = MapConfig(game=game, theme="techbase", size="small", layout=layout, key_count=2, secret_count=1, seed=29)
                with self.subTest(game=game, layout=layout):
                    gen = generate_wad(cfg)
                    rep = validate_wad(gen.wad_bytes, game=game)
                    self.assertTrue(rep.ok, rep.errors)

    def test_all_sizes_keys_and_secrets(self) -> None:
        for size in MAP_SIZES:
            cfg = MapConfig(game="doom2", size=size, theme="industrial", layout="tech_complex", key_count=3, secret_count=3, seed=55)
            with self.subTest(size=size):
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game="doom2")
                self.assertTrue(rep.ok, rep.errors)
        for keys in (0, 1, 2, 3):
            for secrets in (0, 2, 5):
                cfg = MapConfig(game="doom2", size="small", key_count=keys, secret_count=secrets, seed=90 + keys * 7 + secrets)
                with self.subTest(keys=keys, secrets=secrets):
                    gen = generate_wad(cfg)
                    rep = validate_wad(gen.wad_bytes, game="doom2")
                    self.assertTrue(rep.ok, rep.errors)

    def test_monster_densities_and_tiers(self) -> None:
        for density in MONSTER_DENSITIES:
            cfg = MapConfig(game="doom2", size="small", monster_density=density, seed=202)
            with self.subTest(density=density):
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game="doom2")
                self.assertTrue(rep.ok, rep.errors)
        for tier in MONSTER_TIERS:
            cfg = MapConfig(
                game="doom1",
                size="small",
                monster_density="medium",
                monster_tier=tier,
                allow_cyber_spider=(tier == "boss"),
                seed=303,
            )
            with self.subTest(tier=tier):
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game="doom1")
                self.assertTrue(rep.ok, rep.errors)

    def test_multimap_doom2_and_doom1(self) -> None:
        cfg2 = MapConfig(game="doom2", map_count=5, size="tiny", theme="mixed", seed=88)
        gen2 = generate_wad(cfg2)
        self.assertEqual([m.map_data.slot for m in gen2.maps], ["MAP01", "MAP02", "MAP03", "MAP04", "MAP05"])
        rep2 = validate_wad(gen2.wad_bytes, game="doom2")
        self.assertTrue(rep2.ok, rep2.errors)
        self.assertEqual(rep2.maps_checked, 5)

        cfg1 = MapConfig(game="doom1", episode=2, map_count=4, size="tiny", theme="fortress", seed=99)
        gen1 = generate_wad(cfg1)
        self.assertEqual([m.map_data.slot for m in gen1.maps], ["E2M1", "E2M2", "E2M3", "E2M4"])
        rep1 = validate_wad(gen1.wad_bytes, game="doom1")
        self.assertTrue(rep1.ok, rep1.errors)
        self.assertEqual(rep1.maps_checked, 4)

    def test_phase2_mechanics_and_setpieces(self) -> None:
        from doomforge.map_data import (
            SPECIAL_S1_FLOOR_LOWER_LOWEST,
            SPECIAL_SR_LIFT,
            SPECIAL_W1_DOOR_OPEN_STAY,
            SPECIAL_WR_LIFT,
            SPECIAL_WR_TELEPORT,
        )

        seen_setpieces: set[str] = set()
        for game in ("doom2", "doom1"):
            saw_lift = False
            saw_tp = False
            saw_trap = False
            saw_bar = False
            for seed in (42, 77, 108, 256, 512, 999):
                cfg = MapConfig(
                    game=game,
                    size="large",
                    theme="mixed" if seed % 2 == 0 else "techbase",
                    verticality="high",
                    key_count=3,
                    secret_count=2,
                    seed=seed,
                )
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game=game)
                self.assertTrue(rep.ok, f"{game} seed {seed}: {rep.errors}")
                md = gen.maps[0].map_data
                specials = {ld.special for ld in md.linedefs}
                if SPECIAL_SR_LIFT in specials or SPECIAL_WR_LIFT in specials:
                    saw_lift = True
                if SPECIAL_WR_TELEPORT in specials and any(t.type_id == 14 for t in md.things):
                    saw_tp = True
                if SPECIAL_W1_DOOR_OPEN_STAY in specials and md.trap_markers:
                    saw_trap = True
                if SPECIAL_S1_FLOOR_LOWER_LOWEST in specials and md.switch_bar_links:
                    saw_bar = True
                for rm in md.rooms:
                    if rm.role in ("tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab"):
                        seen_setpieces.add(rm.role)
            self.assertTrue(saw_lift, f"Expected lifts in {game}")
            self.assertTrue(saw_tp, f"Expected teleporters + Thing 14 in {game}")
            self.assertTrue(saw_trap, f"Expected ambush trap closets in {game}")
            self.assertTrue(saw_bar, f"Expected switch-operated bars in {game}")
        self.assertEqual(
            seen_setpieces,
            {"tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab"},
            f"Missing setpieces: {seen_setpieces}",
        )

    def test_phase2_disable_flags(self) -> None:
        cfg = MapConfig(
            game="doom2",
            size="medium",
            verticality="high",
            include_lifts=False,
            include_teleporters=False,
            include_traps=False,
            include_switch_bars=False,
            include_setpieces=False,
            seed=42,
        )
        gen = generate_wad(cfg)
        rep = validate_wad(gen.wad_bytes, game="doom2")
        self.assertTrue(rep.ok, rep.errors)
        st = gen.maps[0].map_data.stats
        self.assertEqual((st.lifts, st.teleporters, st.traps, st.switch_bars, st.setpieces), (0, 0, 0, 0, 0))

    def test_phase3_room_overrides_and_protected_roles(self) -> None:
        from doomforge.config import PROTECTED_ROOM_ROLES, RoomOverride, compatible_roles_for_room
        from doomforge.map_data import SPECIAL_SR_LIFT, SPECIAL_WR_LIFT

        base_cfg = MapConfig(game="doom2", size="medium", verticality="medium", key_count=2, seed=42)
        base_gen = generate_wad(base_cfg)
        base_md = base_gen.maps[0].map_data

        # Pick editable rooms of sufficient size and one protected room
        editable = [
            rm for rm in base_md.rooms
            if rm.role not in PROTECTED_ROOM_ROLES
            and "spiral_tower" in compatible_roles_for_room(rm.width_cells, rm.height_cells)
        ]
        self.assertGreaterEqual(len(editable), 3, "Expected >=3 rooms large enough for setpieces")
        r_tower, r_empty, r_heavy = editable[0], editable[1], editable[2]
        r_start = next(rm for rm in base_md.rooms if rm.role == "start")

        overrides = {
            r_tower.room_id: RoomOverride(
                room_id=r_tower.room_id,
                role="spiral_tower",
                theme_name="hell",
                floor_h=128,
                ceil_delta=192,
                light=224,
            ),
            r_empty.room_id: RoomOverride(
                room_id=r_empty.room_id,
                role="computer_lab",
                theme_name="techbase",
                floor_h=-64,
                monster_scale=0.0,
            ),
            r_heavy.room_id: RoomOverride(
                room_id=r_heavy.room_id,
                role="tiered_arena" if "tiered_arena" in compatible_roles_for_room(r_heavy.width_cells, r_heavy.height_cells) else "octagon",
                monster_scale=2.0,
            ),
            r_start.room_id: RoomOverride(
                room_id=r_start.room_id,
                role="spiral_tower",  # Must be ignored because start is protected
                custom_name="Entry Alpha",
            ),
        }
        mod_cfg = base_cfg.copy()
        mod_cfg.room_overrides = overrides
        mod_gen = generate_wad(mod_cfg)
        rep = validate_wad(mod_gen.wad_bytes, game="doom2")
        self.assertTrue(rep.ok, rep.errors)

        md = mod_gen.maps[0].map_data
        rm_map = {rm.room_id: rm for rm in md.rooms}

        self.assertEqual(rm_map[r_tower.room_id].role, "spiral_tower")
        self.assertEqual(rm_map[r_tower.room_id].theme_name, "hell")
        self.assertEqual(rm_map[r_tower.room_id].light, 224)
        self.assertGreaterEqual(rm_map[r_tower.room_id].ceil_h - rm_map[r_tower.room_id].floor_h, 192)

        self.assertEqual(rm_map[r_empty.room_id].role, "computer_lab")
        self.assertEqual(rm_map[r_empty.room_id].theme_name, "techbase")
        self.assertEqual(rm_map[r_start.room_id].role, "start")
        self.assertEqual(rm_map[r_start.room_id].name, "Entry Alpha")

        # Extreme floor delta should keep map valid and promote corridor to lift when applicable
        specials = {ld.special for ld in md.linedefs}
        self.assertTrue(
            SPECIAL_SR_LIFT in specials or SPECIAL_WR_LIFT in specials or md.stats.lifts >= 1,
            "Expected extreme floor delta override to include lift(s)",
        )

        # Verify monster_scale=0.0 yields 0 monsters inside r_empty
        from doomforge.things_catalog import get_thing_def

        rm_e = rm_map[r_empty.room_id]
        monsters_in_empty = [
            th for th in md.things
            if rm_e.x0 < th.x < rm_e.x1 and rm_e.y0 < th.y < rm_e.y1
            and (get_thing_def(th.type_id) and get_thing_def(th.type_id).category == "monster")
        ]
        self.assertEqual(monsters_in_empty, [])

        # Verify progression flow starts at start and ends at exit
        flow = md.progression_flow
        self.assertTrue(flow.get("milestones"))
        self.assertTrue(flow.get("segments"))
        self.assertEqual(flow["milestones"][0]["kind"], "start")
        self.assertEqual(flow["milestones"][-1]["kind"], "exit")

    def test_phase3_pinned_reroll_and_json_roundtrip(self) -> None:
        from doomforge.config import PROTECTED_ROOM_ROLES, RoomOverride

        cfg = MapConfig(game="doom2", size="large", key_count=2, seed=123, variation_seed=0)
        g0 = generate_wad(cfg)
        md0 = g0.maps[0].map_data
        editable = [rm for rm in md0.rooms if rm.role not in PROTECTED_ROOM_ROLES]
        pin_rm = editable[0]

        pinned_ov = RoomOverride(
            room_id=pin_rm.room_id,
            pinned=True,
            role="octagon" if pin_rm.width_cells >= 12 and pin_rm.height_cells >= 12 else "standard",
            theme_name="fortress",
            floor_h=32,
            light=208,
        )
        cfg1 = cfg.copy()
        cfg1.room_overrides = {pin_rm.room_id: pinned_ov}
        cfg1.variation_seed = 1

        cfg2 = cfg1.copy()
        cfg2.variation_seed = 2

        g1 = generate_wad(cfg1)
        g2 = generate_wad(cfg2)
        self.assertTrue(validate_wad(g1.wad_bytes, game="doom2").ok)
        self.assertTrue(validate_wad(g2.wad_bytes, game="doom2").ok)

        m1 = {rm.room_id: rm for rm in g1.maps[0].map_data.rooms}
        m2 = {rm.room_id: rm for rm in g2.maps[0].map_data.rooms}
        self.assertTrue(m1[pin_rm.room_id].pinned)
        self.assertTrue(m2[pin_rm.room_id].pinned)
        self.assertEqual(m1[pin_rm.room_id].role, pinned_ov.role)
        self.assertEqual(m2[pin_rm.room_id].role, pinned_ov.role)
        self.assertEqual(m1[pin_rm.room_id].theme_name, "fortress")
        self.assertEqual(m2[pin_rm.room_id].theme_name, "fortress")
        self.assertEqual(m1[pin_rm.room_id].floor_h, 32)
        self.assertEqual(m2[pin_rm.room_id].floor_h, 32)
        self.assertEqual(m1[pin_rm.room_id].light, 208)
        self.assertEqual(m2[pin_rm.room_id].light, 208)

        # At least one unpinned room should vary across variation seeds
        unpinned_diffs = sum(
            1
            for rm in editable[1:]
            if (m1[rm.room_id].role, m1[rm.room_id].floor_h, m1[rm.room_id].light)
            != (m2[rm.room_id].role, m2[rm.room_id].floor_h, m2[rm.room_id].light)
        )
        self.assertGreater(unpinned_diffs, 0, "Expected unpinned rooms to change on variation_seed bump")

        # JSON preset roundtrip must preserve integer room_overrides keys & fields
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "preset.json"
            cfg2.save_json(p)
            loaded = MapConfig.load_json(p)
            self.assertEqual(loaded.variation_seed, 2)
            self.assertIn(pin_rm.room_id, loaded.room_overrides)
            self.assertIsInstance(next(iter(loaded.room_overrides.keys())), int)
            self.assertTrue(loaded.room_overrides[pin_rm.room_id].pinned)
            self.assertEqual(loaded.room_overrides[pin_rm.room_id].theme_name, "fortress")

    def test_phase3_custom_theme_generation_and_persistence(self) -> None:
        from doomforge.themes import (
            CUSTOM_THEMES,
            delete_custom_theme,
            load_custom_themes,
            register_custom_theme,
            save_custom_themes,
            theme_from_dict,
            theme_to_dict,
        )

        slug = "_test_emerald_forge"
        try:
            with self.assertRaises(ValueError):
                register_custom_theme(theme_from_dict({"name": "techbase"}))

            td = theme_from_dict({
                "name": slug,
                "display_name": "Emerald Forge",
                "wall_primary": ["STONE2"],
                "floor_primary": ["FLOOR4_8"],
                "hazard_flat": "NUKAGE1",
                "preview_floor": "#234a3a",
                "preview_wall": "#7ed9a9",
            })
            register_custom_theme(td)

            with tempfile.TemporaryDirectory() as tmp:
                tp = Path(tmp) / "custom_themes.json"
                save_custom_themes(tp)
                delete_custom_theme(slug)
                self.assertNotIn(slug, CUSTOM_THEMES)
                load_custom_themes(tp)
                self.assertIn(slug, CUSTOM_THEMES)

                # Embedded custom theme preset roundtrip (works even after clearing registry!)
                cfg = MapConfig(
                    game="doom2",
                    size="small",
                    theme=slug,
                    seed=77,
                    custom_themes={slug: theme_to_dict(td)},
                )
                preset_path = Path(tmp) / "custom_theme_preset.json"
                cfg.save_json(preset_path)
                delete_custom_theme(slug)
                reloaded = MapConfig.load_json(preset_path)
                gen = generate_wad(reloaded)
                rep = validate_wad(gen.wad_bytes, game="doom2")
                self.assertTrue(rep.ok, rep.errors)
                self.assertEqual(gen.maps[0].map_data.theme, slug)
        finally:
            delete_custom_theme(slug)

    def test_phase4_corridor_overrides_and_solvability(self) -> None:
        from doomforge.config import EdgeOverride

        base_cfg = MapConfig(game="doom2", size="small", verticality="flat", include_lifts=False, key_count=2, seed=42)
        base_gen = generate_wad(base_cfg)
        md = base_gen.maps[0].map_data
        self.assertTrue(md.corridor_meta)

        # Pick an unlocked MST corridor (>=6 slices for double_door/lift) and the edge touching the start room
        start_id = next(r.room_id for r in md.rooms if r.role == "start")
        unlocked = [cm for cm in md.corridor_meta if cm["kind"] == "mst" and not cm["key_color"]]
        self.assertTrue(unlocked)
        long_unlocked = [cm for cm in unlocked if len(cm["slice_boxes"]) >= 6]
        self.assertTrue(long_unlocked, f"Expected a >=6-slice unlocked corridor: {unlocked}")
        target = long_unlocked[0]
        direct_target = next((cm for cm in unlocked if len(cm["slice_boxes"]) == 1), None)
        start_edge = next((cm for cm in md.corridor_meta if cm["room_a"] == start_id or cm["room_b"] == start_id), target)

        # Open / Door / Double door modes on full corridor
        for dmode, expect_min in (("open", 0), ("door", 1), ("double_door", 2)):
            cfg = base_cfg.copy()
            cfg.set_edge_override(0, EdgeOverride(target["room_a"], target["room_b"], door_mode=dmode))
            g = generate_wad(cfg)
            self.assertTrue(validate_wad(g.wad_bytes, game="doom2").ok)
            cm_after = next(c for c in g.maps[0].map_data.corridor_meta if c["edge_key"] == target["edge_key"])
            if dmode == "open":
                self.assertEqual(cm_after["door_count"], 0)
            else:
                self.assertGreaterEqual(cm_after["door_count"], expect_min)

        # Direct 1-cell archway/threshold overrides (open, door, force_lift warning)
        if direct_target is not None:
            for dmode, expect_dc in (("open", 0), ("door", 1)):
                dc = base_cfg.copy()
                dc.set_edge_override(0, EdgeOverride(direct_target["room_a"], direct_target["room_b"], door_mode=dmode))
                dg = generate_wad(dc)
                self.assertTrue(validate_wad(dg.wad_bytes, game="doom2").ok)
                dcm = next(c for c in dg.maps[0].map_data.corridor_meta if c["edge_key"] == direct_target["edge_key"])
                self.assertEqual(dcm["door_count"], expect_dc)
            dl = base_cfg.copy()
            dl.set_edge_override(0, EdgeOverride(direct_target["room_a"], direct_target["room_b"], lift_mode="force_lift"))
            dlg = generate_wad(dl)
            self.assertTrue(validate_wad(dlg.wad_bytes, game="doom2").ok)
            dlcm = next(c for c in dlg.maps[0].map_data.corridor_meta if c["edge_key"] == direct_target["edge_key"])
            self.assertTrue(bool(dlcm["warning"]), f"Expected warning forcing lift on 1-cell wall: {dlcm}")

        # Force lift on flat map (even with include_lifts=False)
        cfg_lift = base_cfg.copy()
        cfg_lift.set_edge_override(0, EdgeOverride(target["room_a"], target["room_b"], lift_mode="force_lift"))
        g_lift = generate_wad(cfg_lift)
        self.assertTrue(validate_wad(g_lift.wad_bytes, game="doom2").ok)
        cm_lift = next(c for c in g_lift.maps[0].map_data.corridor_meta if c["edge_key"] == target["edge_key"])
        self.assertTrue(cm_lift["has_lift"], cm_lift)

        # Force stairs suppresses lift on a high-verticality map
        vcfg = MapConfig(game="doom2", size="medium", verticality="high", key_count=2, seed=42)
        vg = generate_wad(vcfg)
        lift_cm = next((c for c in vg.maps[0].map_data.corridor_meta if c["has_lift"]), None)
        if lift_cm is not None:
            vcfg_st = vcfg.copy()
            vcfg_st.set_edge_override(0, EdgeOverride(lift_cm["room_a"], lift_cm["room_b"], lift_mode="force_stairs"))
            g_st = generate_wad(vcfg_st)
            self.assertTrue(validate_wad(g_st.wad_bytes, game="doom2").ok)
            cm_st = next(c for c in g_st.maps[0].map_data.corridor_meta if c["edge_key"] == lift_cm["edge_key"])
            self.assertFalse(cm_st["has_lift"])

        # Switch bar force_bar / no_bar
        cfg_bar = base_cfg.copy()
        cfg_bar.set_edge_override(0, EdgeOverride(target["room_a"], target["room_b"], switch_bar="force_bar"))
        g_bar = generate_wad(cfg_bar)
        self.assertTrue(validate_wad(g_bar.wad_bytes, game="doom2").ok)
        cm_bar = next(c for c in g_bar.maps[0].map_data.corridor_meta if c["edge_key"] == target["edge_key"])
        # Note: force_bar may revert with warning if no valid switch host exists; otherwise has_bar is True
        self.assertTrue(cm_bar["has_bar"] or bool(cm_bar["warning"]), cm_bar)

        cfg_nobar = base_cfg.copy()
        cfg_nobar.set_edge_override(0, EdgeOverride(target["room_a"], target["room_b"], switch_bar="no_bar"))
        g_nobar = generate_wad(cfg_nobar)
        self.assertTrue(validate_wad(g_nobar.wad_bytes, game="doom2").ok)
        cm_nobar = next(c for c in g_nobar.maps[0].map_data.corridor_meta if c["edge_key"] == target["edge_key"])
        self.assertFalse(cm_nobar["has_bar"])

        # Soft-lock key lock on start edge must revert safely with warning
        cfg_lock = base_cfg.copy()
        cfg_lock.set_edge_override(0, EdgeOverride(start_edge["room_a"], start_edge["room_b"], key_lock="red"))
        g_lock = generate_wad(cfg_lock)
        self.assertTrue(validate_wad(g_lock.wad_bytes, game="doom2").ok)
        cm_lock = next(c for c in g_lock.maps[0].map_data.corridor_meta if c["edge_key"] == start_edge["edge_key"])
        self.assertNotEqual(cm_lock["key_color"], "red")
        self.assertTrue(bool(cm_lock["warning"]) or bool(g_lock.maps[0].map_data.stats.warnings))

        # JSON roundtrip preserves edge_overrides
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "edge_ov.json"
            cfg_lift.save_json(p)
            reloaded = MapConfig.load_json(p)
            self.assertIn(target["edge_key"], reloaded.edge_overrides)
            self.assertEqual(reloaded.edge_overrides[target["edge_key"]].lift_mode, "force_lift")

    def test_phase4_campaign_umapinfo_mapinfo_both_games(self) -> None:
        from doomforge.campaign import CampaignSettings
        from doomforge.config import EdgeOverride, RoomOverride

        # Inactive campaign matches standard generation byte-identically
        plain = MapConfig(game="doom2", map_count=2, size="tiny", seed=55)
        explicit_off = plain.copy()
        explicit_off.campaign = CampaignSettings(enabled=False)
        self.assertEqual(generate_wad(plain).wad_bytes, generate_wad(explicit_off).wad_bytes)

        # 4-map Doom II campaign + isolated override on map index 1
        d2_cfg = MapConfig(
            game="doom2",
            map_count=4,
            size="tiny",
            seed=108,
            campaign=CampaignSettings(enabled=True, campaign_name="Iron Citadel", arc="Classic Escalation"),
        )
        probe = generate_wad(d2_cfg)
        m1_rooms = [r for r in probe.maps[1].map_data.rooms if r.role not in ("start", "exit", "key_shrine", "secret")]
        self.assertTrue(m1_rooms)
        d2_cfg.set_room_override(1, RoomOverride(room_id=m1_rooms[0].room_id, pinned=True, custom_name="Map Two Override"))
        m1_edges = probe.maps[1].map_data.corridor_meta
        if m1_edges:
            d2_cfg.set_edge_override(1, EdgeOverride(m1_edges[0]["room_a"], m1_edges[0]["room_b"], door_mode="door"))
        self.assertEqual(d2_cfg.room_overrides, {})
        self.assertIn(1, d2_cfg.extra_map_overrides)

        d2_gen = generate_wad(d2_cfg)
        d2_rep = validate_wad(d2_gen.wad_bytes, game="doom2")
        self.assertTrue(d2_rep.ok, d2_rep.errors)
        _ident, lumps = read_wad_directory(d2_gen.wad_bytes)
        lump_names = {n for n, _ in lumps}
        self.assertIn("UMAPINFO", lump_names)
        self.assertIn("MAPINFO", lump_names)
        self.assertIn("MAP01", d2_gen.umapinfo_text)
        self.assertIn("MAP04", d2_gen.mapinfo_text)
        self.assertEqual(
            next(r for r in d2_gen.maps[1].map_data.rooms if r.room_id == m1_rooms[0].room_id).name,
            "Map Two Override",
        )

        # JSON roundtrip preserves campaign + extra_map_overrides
        with tempfile.TemporaryDirectory() as tmp:
            cp = Path(tmp) / "campaign.json"
            d2_cfg.save_json(cp)
            reloaded = MapConfig.load_json(cp)
            self.assertTrue(reloaded.campaign.enabled)
            self.assertEqual(reloaded.campaign.campaign_name, "Iron Citadel")
            self.assertIn(1, reloaded.extra_map_overrides)

        # 3-map Doom I campaign (no D_E4M* tracks allowed)
        d1_cfg = MapConfig(
            game="doom1",
            episode=1,
            map_count=3,
            size="tiny",
            seed=204,
            campaign=CampaignSettings(enabled=True, campaign_name="Phobos Breach", arc="Episodic Techbase"),
        )
        d1_gen = generate_wad(d1_cfg)
        d1_rep = validate_wad(d1_gen.wad_bytes, game="doom1")
        self.assertTrue(d1_rep.ok, d1_rep.errors)
        _ident1, lumps1 = read_wad_directory(d1_gen.wad_bytes)
        lump_names1 = {n for n, _ in lumps1}
        self.assertIn("UMAPINFO", lump_names1)
        self.assertIn("MAPINFO", lump_names1)
        self.assertNotIn("D_E4M", d1_gen.umapinfo_text)
        self.assertNotIn("D_E4M", d1_gen.mapinfo_text)

    def test_phase4_prefabs_stamp_auto_and_persistence(self) -> None:
        from doomforge.config import PROTECTED_ROOM_ROLES, RoomOverride
        from doomforge.prefabs import (
            BUILTIN_PREFAB_NAMES,
            CUSTOM_PREFABS,
            PREFAB_FEATURE_TYPES,
            compatible_prefabs_for_room,
            delete_custom_prefab,
            load_custom_prefabs,
            prefab_from_room,
            prefab_to_dict,
            register_custom_prefab,
            save_custom_prefabs,
        )

        slug = "test_all_features_prefab"
        try:
            # Stamp every built-in prefab on a medium map and validate
            base_cfg = MapConfig(game="doom2", size="large", seed=42)
            base_gen = generate_wad(base_cfg)
            editable = [r for r in base_gen.maps[0].map_data.rooms if r.role not in PROTECTED_ROOM_ROLES]
            self.assertTrue(editable)
            stamp_cfg = base_cfg.copy()
            stamped_any: set[str] = set()
            for pname in sorted(BUILTIN_PREFAB_NAMES):
                for rm in editable:
                    if rm.room_id in stamp_cfg.room_overrides:
                        continue
                    if pname in compatible_prefabs_for_room(rm.width_cells, rm.height_cells):
                        stamp_cfg.set_room_override(0, RoomOverride(room_id=rm.room_id, pinned=True, prefab_name=pname))
                        stamped_any.add(pname)
                        break
            self.assertEqual(stamped_any, set(BUILTIN_PREFAB_NAMES), f"Could not stamp: {BUILTIN_PREFAB_NAMES - stamped_any}")
            stamp_gen = generate_wad(stamp_cfg)
            stamp_rep = validate_wad(stamp_gen.wad_bytes, game="doom2")
            self.assertTrue(stamp_rep.ok, stamp_rep.errors)

            # Capture a custom prefab with all 6 interior feature types
            sample_rm = max(editable, key=lambda r: r.width_cells * r.height_cells)
            pf = prefab_from_room(
                sample_rm,
                None,
                name=slug,
                display_name="All Features Room",
                keep_theme=True,
                features=PREFAB_FEATURE_TYPES,
                description="Test prefab with every feature",
            )
            register_custom_prefab(pf)

            with tempfile.TemporaryDirectory() as tmp:
                pp = Path(tmp) / "custom_prefabs.json"
                save_custom_prefabs(pp)
                delete_custom_prefab(slug)
                self.assertNotIn(slug, CUSTOM_PREFABS)
                load_custom_prefabs(pp)
                self.assertIn(slug, CUSTOM_PREFABS)

                # Auto-stamping via enabled_prefabs + embedded JSON preset roundtrip
                auto_cfg = MapConfig(
                    game="doom2",
                    size="large",
                    seed=77,
                    enabled_prefabs=[slug],
                    custom_prefabs={slug: prefab_to_dict(pf)},
                )
                preset_path = Path(tmp) / "prefab_preset.json"
                auto_cfg.save_json(preset_path)
                delete_custom_prefab(slug)
                reloaded = MapConfig.load_json(preset_path)
                gen = generate_wad(reloaded)
                rep = validate_wad(gen.wad_bytes, game="doom2")
                self.assertTrue(rep.ok, rep.errors)
                self.assertTrue(any(r.prefab_name == slug for r in gen.maps[0].map_data.rooms))
        finally:
            delete_custom_prefab(slug)

    def test_phase4_iso_geometry_and_png(self) -> None:
        from doomforge.iso_view import render_iso_png

        cfg = MapConfig(game="doom2", size="medium", verticality="high", key_count=2, seed=42)
        gen = generate_wad(cfg)
        md = gen.maps[0].map_data
        self.assertTrue(md.iso_polys)
        self.assertLess(len(md.iso_polys), 2500)
        self.assertTrue(any(p.get("edge_key") for p in md.iso_polys))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "iso_test.png"
            render_iso_png(md, out, width=800, height=600, angle_deg=35.0, cutaway=True, show_flow=True)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 1000)

    def test_no_monster_aabb_overlaps_or_wall_clips(self) -> None:
        from doomforge.map_data import ML_TWO_SIDED
        from doomforge.things_catalog import THINGS_BY_ID

        cases = [(f"preset:{n}", c.copy()) for n, c in PRESETS.items()]
        cases.append(("narrow_64", MapConfig(game="doom2", size="medium", corridor_width=64, verticality="high", seed=99)))

        def _seg_pt_dist_sq(px: int, py: int, x1: int, y1: int, x2: int, y2: int) -> float:
            dx, dy = x2 - x1, y2 - y1
            l2 = dx * dx + dy * dy
            if l2 == 0:
                return float((px - x1) ** 2 + (py - y1) ** 2)
            t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
            nx, ny = x1 + t * dx, y1 + t * dy
            return (px - nx) ** 2 + (py - ny) ** 2

        for label, cfg in cases:
            if label.startswith("preset:"):
                cfg.seed = 42
            gen = generate_wad(cfg)
            md = gen.maps[0].map_data
            rep = validate_wad(gen.wad_bytes, game=cfg.game)
            self.assertTrue(rep.ok, f"{label}: {rep.errors}")

            actors = [
                t for t in md.things
                if THINGS_BY_ID.get(t.type_id) and THINGS_BY_ID[t.type_id].category in ("monster", "start")
            ]
            for i in range(len(actors)):
                t1 = actors[i]
                r1 = THINGS_BY_ID[t1.type_id].radius
                for j in range(i + 1, len(actors)):
                    t2 = actors[j]
                    if not (t1.flags & t2.flags & 7):
                        continue
                    r2 = THINGS_BY_ID[t2.type_id].radius
                    overlaps = abs(t1.x - t2.x) < (r1 + r2) and abs(t1.y - t2.y) < (r1 + r2)
                    self.assertFalse(
                        overlaps,
                        f"{label}: AABB overlap {THINGS_BY_ID[t1.type_id].name} vs {THINGS_BY_ID[t2.type_id].name} "
                        f"at ({t1.x},{t1.y}) vs ({t2.x},{t2.y})",
                    )

            one_sided = [
                (md.vertices[ld.v1].x, md.vertices[ld.v1].y, md.vertices[ld.v2].x, md.vertices[ld.v2].y)
                for ld in md.linedefs
                if not (ld.flags & ML_TWO_SIDED)
            ]
            for th in actors:
                r_chk = THINGS_BY_ID[th.type_id].radius - 1
                for x1, y1, x2, y2 in one_sided:
                    if min(x1, x2) - r_chk > th.x or max(x1, x2) + r_chk < th.x:
                        continue
                    if min(y1, y2) - r_chk > th.y or max(y1, y2) + r_chk < th.y:
                        continue
                    d2 = _seg_pt_dist_sq(th.x, th.y, x1, y1, x2, y2)
                    self.assertGreaterEqual(
                        d2, r_chk * r_chk,
                        f"{label}: {THINGS_BY_ID[th.type_id].name} clips wall at ({th.x},{th.y})",
                    )

    def test_no_jammed_doors_or_unwalkable_corridor_steps(self) -> None:
        from doomforge.map_data import ML_TWO_SIDED

        cases = [
            ("Sprawling Citadel", PRESETS["Sprawling Citadel"].copy()),
            ("Architecture Tour", PRESETS["Architecture Tour"].copy()),
        ]
        for l_style in LAYOUT_STYLES:
            for seed in range(1, 6):
                cases.append((
                    f"{l_style}:{seed}",
                    MapConfig(game="doom2", size="medium", layout=l_style, verticality="high", key_count=3, seed=seed),
                ))

        for label, cfg in cases:
            if label in ("Sprawling Citadel", "Architecture Tour"):
                cfg.seed = 42
            gen = generate_wad(cfg)
            rep = validate_wad(gen.wad_bytes, game=cfg.game)
            self.assertTrue(rep.ok, f"{label}: {rep.errors}")
            md = gen.maps[0].map_data
            for ld in md.linedefs:
                if not (ld.flags & ML_TWO_SIDED):
                    continue
                fs = md.sectors[md.sidedefs[ld.front_side].sector_id]
                bs = md.sectors[md.sidedefs[ld.back_side].sector_id]
                roles = {fs.role, bs.role}
                # Cross-room / corridor / archway / foyer / stair seams (excluding lift/door/bar/window/same-room setpiece ledges)
                if roles <= {"room", "corridor", "stair", "archway", "foyer"} and (
                    fs.room_id != bs.room_id or roles & {"corridor", "archway", "foyer"}
                ):
                    diff = abs(fs.floor_h - bs.floor_h)
                    self.assertLessEqual(
                        diff, 24,
                        f"{label}: steep step diff={diff} between {fs.role}(h={fs.floor_h},r={fs.room_id}) "
                        f"and {bs.role}(h={bs.floor_h},r={bs.room_id})",
                    )

    def test_combat_balance_ammo_health_and_boss_caps(self) -> None:
        from doomforge.things_catalog import THINGS_BY_ID

        combat_presets = ("Classic E1", "Hell on Earth", "Fast Skirmish", "Sprawling Citadel", "Slaughter Arena")
        for pname in combat_presets:
            cfg = PRESETS[pname].copy()
            cfg.seed = 42
            gen = generate_wad(cfg)
            md = gen.maps[0].map_data
            rep = validate_wad(gen.wad_bytes, game=cfg.game)
            self.assertTrue(rep.ok, f"{pname}: {rep.errors}")

            z0_rooms = [r for r in md.rooms if r.zone == 0 and r.role != "secret"]
            mon_hp_med = mon_hp_hard = z0_mon_hp = 0
            ammo_dmg = 500 + 560  # starting 50 bullets + shotgun 8 shells
            z0_ammo_dmg = 500 + 560
            green_armors = 0
            huge_bosses = 0

            for th in md.things:
                td = THINGS_BY_ID.get(th.type_id)
                if not td:
                    continue
                in_med = bool(th.flags & 2)
                in_hard = bool(th.flags & 4)
                in_z0 = any(r.x0 <= th.x <= r.x1 and r.y0 <= th.y <= r.y1 for r in z0_rooms)
                if td.category == "monster":
                    if in_med:
                        mon_hp_med += td.hp
                        if in_z0:
                            z0_mon_hp += td.hp
                    if in_hard:
                        mon_hp_hard += td.hp
                        if th.type_id in (16, 7):
                            huge_bosses += 1
                elif td.category == "ammo" and in_med:
                    ammo_dmg += td.damage_value
                    if in_z0 and th.type_id in (2007, 2008, 2048, 2049):
                        z0_ammo_dmg += td.damage_value
                elif th.type_id == 2018 and in_med:
                    green_armors += 1

            total_ratio = ammo_dmg / max(1, mon_hp_hard)
            self.assertGreaterEqual(total_ratio, 1.25, f"{pname}: ammo ratio {total_ratio:.2f} too low")
            self.assertLessEqual(total_ratio, 6.0, f"{pname}: ammo ratio {total_ratio:.2f} too high")
            if z0_mon_hp > 0:
                z0_ratio = z0_ammo_dmg / z0_mon_hp
                self.assertGreaterEqual(z0_ratio, 1.30, f"{pname}: Zone 0 ammo ratio {z0_ratio:.2f} too low")
            self.assertLessEqual(green_armors, 4, f"{pname}: too many green armors ({green_armors})")
            self.assertLessEqual(huge_bosses, 3, f"{pname}: too many huge bosses ({huge_bosses})")

    def test_phase5_mechanics_and_architecture(self) -> None:
        """Verify dynamic lights, raising bridges (S1 20), slow crushers (WR 73), and sky parapets + disable flags."""
        d2_cfg = MapConfig(game="doom2", size="large", verticality="high", room_detail="rich", seed=42)
        d2_wad = generate_wad(d2_cfg)
        d2_rep = validate_wad(d2_wad.wad_bytes, game="doom2")
        self.assertTrue(d2_rep.ok, d2_rep.errors)
        d2_st = d2_wad.maps[0].map_data.stats
        self.assertGreater(d2_st.dynamic_lights, 0)
        self.assertGreater(d2_st.bridges, 0)
        self.assertGreater(d2_st.crushers, 0)
        self.assertGreater(d2_st.parapets, 0)

        d1_cfg = MapConfig(game="doom1", size="medium", room_detail="rich", seed=77)
        d1_wad = generate_wad(d1_cfg)
        d1_rep = validate_wad(d1_wad.wad_bytes, game="doom1")
        self.assertTrue(d1_rep.ok, d1_rep.errors)
        d1_st = d1_wad.maps[0].map_data.stats
        self.assertGreater(d1_st.dynamic_lights, 0)
        self.assertGreater(d1_st.crushers, 0)

        # Verify all 4 Phase 5 disable flags cleanly zero out their respective features
        off_cfg = MapConfig(
            game="doom2",
            size="large",
            verticality="high",
            room_detail="rich",
            seed=42,
            include_dynamic_lights=False,
            include_bridges=False,
            include_crushers=False,
            include_parapets=False,
        )
        off_wad = generate_wad(off_cfg)
        off_rep = validate_wad(off_wad.wad_bytes, game="doom2")
        self.assertTrue(off_rep.ok, off_rep.errors)
        off_st = off_wad.maps[0].map_data.stats
        self.assertEqual(off_st.dynamic_lights, 0)
        self.assertEqual(off_st.bridges, 0)
        self.assertEqual(off_st.crushers, 0)
        self.assertEqual(off_st.parapets, 0)

    def test_phase5_diagnostics_and_heatmap(self) -> None:
        """Verify read-only diagnostics output, zero-monster safety, and Iso heatmap PNG export."""
        import tempfile
        from doomforge.iso_view import render_iso_png

        cfg = MapConfig(game="doom2", size="large", verticality="high", room_detail="rich", seed=42)
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        diag = md.diagnostics
        self.assertIn("room_metrics", diag)
        self.assertIn("zone_summaries", diag)
        self.assertIn("chokepoints", diag)
        self.assertIn("sightlines", diag)
        self.assertIn("summary", diag)
        self.assertIn(diag["summary"]["grade"], ("A", "B", "C", "D"))
        self.assertEqual(len(diag["room_metrics"]), len(md.rooms))
        self.assertTrue(diag["zone_summaries"])
        self.assertGreater(diag["summary"]["max_sightline"], 0)

        # Zero-monster map must not raise ZeroDivisionError
        pacifist = generate_wad(MapConfig(game="doom2", size="small", monster_density="none", seed=12))
        p_diag = pacifist.maps[0].map_data.diagnostics
        self.assertIn(p_diag["summary"]["grade"], ("A", "B", "C", "D"))
        self.assertEqual(p_diag["summary"]["total_hp_hard"], 0)

        # Iso heatmap PNG export
        try:
            import PIL  # noqa: F401
        except ImportError:
            return
        with tempfile.TemporaryDirectory() as tmp:
            out_png = Path(tmp) / "iso_heat.png"
            render_iso_png(md, out_png, width=640, height=480, heatmap_mode="combat")
            self.assertTrue(out_png.is_file())
            self.assertGreater(out_png.stat().st_size, 1000)

    def test_phase6_autofix_seed_batch_and_map_sheet(self) -> None:
        """Verify compute_balance_autofix, evaluate_seed_candidates, and render_map_sheet_png."""
        import tempfile
        from doomforge.diagnostics import compute_balance_autofix
        from doomforge.map_sheet import render_map_sheet_png
        from doomforge.seed_browser import evaluate_seed_candidates

        # 1. Auto-fix balance on an intentionally imbalanced config
        imbal = MapConfig(
            game="doom2",
            size="medium",
            corridor_width=64,
            monster_density="high",
            ammo_balance="scarce",
            health_balance="scarce",
            seed=42,
        )
        gw = generate_wad(imbal)
        fixed_cfg, changes = compute_balance_autofix(imbal, gw.maps[0].map_data)
        self.assertTrue(changes, "Expected auto-fix to suggest at least one tuning change.")
        self.assertNotEqual(fixed_cfg.corridor_width, 64)
        fixed_wad = generate_wad(fixed_cfg)
        self.assertTrue(validate_wad(fixed_wad.wad_bytes, game="doom2").ok)

        # 2. Batch seed browser ranking helper
        small_cfg = MapConfig(game="doom2", size="small", seed=10)
        ranked = evaluate_seed_candidates(small_cfg, [101, 202, 303, 404])
        self.assertEqual(len(ranked), 4)
        self.assertTrue(all(r["ok"] for r in ranked))
        scores = [r["score"] for r in ranked]
        self.assertEqual(scores, sorted(scores, reverse=True))

        # 3. Combined 1920x1080 Map Sheet poster PNG
        try:
            import PIL  # noqa: F401
        except ImportError:
            return
        with tempfile.TemporaryDirectory() as tmp:
            sheet_default = Path(tmp) / "sheet_default.png"
            sheet_heat = Path(tmp) / "sheet_heat.png"
            render_map_sheet_png(gw.maps[0].map_data, sheet_default)
            render_map_sheet_png(gw.maps[0].map_data, sheet_heat, heatmap_mode="combat", show_flow=True)
            self.assertGreater(sheet_default.stat().st_size, 20_000)
            self.assertGreater(sheet_heat.stat().st_size, 20_000)

    def test_phase7_soundblock_ambush_shapes_overlooks_and_boss_arena(self) -> None:
        """Verify Phase 7 sound blocking, ambush staging, L/T cutouts, overlook halls, boss arenas, and disable flags."""
        from doomforge.config import RoomOverride
        from doomforge.map_data import ML_SOUNDBLOCK, MTF_AMBUSH
        from doomforge.things_catalog import get_thing_def

        # 1. Doom II large rich boss map
        boss_cfg = MapConfig(
            game="doom2",
            size="large",
            verticality="high",
            room_detail="rich",
            monster_tier="boss",
            allow_cyber_spider=True,
            seed=42,
        )
        boss_wad = generate_wad(boss_cfg)
        rep = validate_wad(boss_wad.wad_bytes, game="doom2")
        self.assertTrue(rep.ok, rep.errors)
        md = boss_wad.maps[0].map_data
        st = md.stats
        self.assertGreater(st.soundblock_lines, 0)
        self.assertGreater(st.ambush_monsters, 0)
        self.assertGreater(st.boss_arenas, 0)
        self.assertTrue(any(ld.flags & ML_SOUNDBLOCK for ld in md.linedefs))
        self.assertTrue(any(th.flags & MTF_AMBUSH for th in md.things))
        self.assertTrue(any(rm.is_boss_arena or rm.role == "boss_arena" for rm in md.rooms))
        self.assertTrue(any(sec.role == "boss_dais" for sec in md.sectors))
        # Boss arena ceiling height >= 224 above floor
        for rm in md.rooms:
            if rm.is_boss_arena or rm.role == "boss_arena":
                self.assertGreaterEqual(rm.ceil_h - rm.floor_h, 224)
            if rm.cutout_rects:
                self.assertLess(rm.effective_area_units, rm.area_units)

        # Verify shaped rooms appear across a small seed sweep
        shaped_seen = st.shaped_rooms > 0
        if not shaped_seen:
            for sd in (7, 19, 33, 55, 88):
                sw = generate_wad(MapConfig(game="doom2", size="large", room_detail="rich", seed=sd))
                if sw.maps[0].map_data.stats.shaped_rooms > 0:
                    shaped_seen = True
                    break
        self.assertTrue(shaped_seen, "Expected at least one L/T-shaped room across large rich seeds.")

        # 2. 2-map campaign finale auto-promotes boss arena on MAP02
        camp_cfg = MapConfig(game="doom2", map_count=2, size="large", room_detail="rich", seed=21)
        camp_cfg.campaign.enabled = True
        camp_wad = generate_wad(camp_cfg)
        self.assertTrue(validate_wad(camp_wad.wad_bytes, game="doom2").ok)
        m2_rooms = camp_wad.maps[1].map_data.rooms
        self.assertTrue(any(rm.is_boss_arena or rm.role == "boss_arena" for rm in m2_rooms))

        # 3. Explicit RoomOverride to overlook_hall
        ov_base = generate_wad(MapConfig(game="doom2", size="large", verticality="high", room_detail="rich", seed=42))
        ov_target = next(
            r for r in ov_base.maps[0].map_data.rooms
            if r.role not in ("start", "exit", "secret", "key_shrine")
            and r.width_cells >= 14 and r.height_cells >= 14
        )
        ov_cfg = MapConfig(game="doom2", size="large", verticality="high", room_detail="rich", seed=42)
        ov_cfg.set_room_override(0, RoomOverride(room_id=ov_target.room_id, role="overlook_hall"))
        ov_wad = generate_wad(ov_cfg)
        self.assertTrue(validate_wad(ov_wad.wad_bytes, game="doom2").ok)
        ov_md = ov_wad.maps[0].map_data
        ov_rm = next(r for r in ov_md.rooms if r.room_id == ov_target.room_id)
        self.assertEqual(ov_rm.role, "overlook_hall")
        if ov_md.stats.overlooks > 0:
            self.assertTrue(any(sec.role == "balcony" and sec.room_id == ov_target.room_id for sec in ov_md.sectors))
            self.assertGreaterEqual(ov_rm.ceil_h - ov_rm.floor_h, 192)

        # 4. Zero AABB overlaps across boss map things
        placed = []
        for th in md.things:
            td = get_thing_def(th.type_id)
            if td is None or td.category != "monster":
                continue
            for px, py, pr in placed:
                self.assertFalse(
                    abs(th.x - px) < td.radius + pr and abs(th.y - py) < td.radius + pr,
                    f"Overlapping things at ({th.x},{th.y}) and ({px},{py})",
                )
            placed.append((th.x, th.y, td.radius))

        # 5. All 3 Phase 7 disable flags zero out their features
        off_cfg = MapConfig(
            game="doom2",
            size="large",
            verticality="high",
            room_detail="rich",
            monster_tier="boss",
            allow_cyber_spider=True,
            seed=42,
            include_sound_blocking=False,
            include_shaped_rooms=False,
            include_boss_arena=False,
        )
        off_wad = generate_wad(off_cfg)
        self.assertTrue(validate_wad(off_wad.wad_bytes, game="doom2").ok)
        off_st = off_wad.maps[0].map_data.stats
        self.assertEqual(off_st.soundblock_lines, 0)
        self.assertEqual(off_st.ambush_monsters, 0)
        self.assertEqual(off_st.shaped_rooms, 0)
        self.assertEqual(off_st.boss_arenas, 0)

    def test_phase8_organic_layout_and_progression(self) -> None:
        """Verify Phase 8 organic wing clustering, silhouettes, architectural beams, progress-gated ammo, Romero rule, and encounter pacing."""
        import math
        from doomforge.things_catalog import THINGS_BY_ID

        # 1. Direct shared-wall connections outnumber routed corridors on non-labyrinth layouts, and loops stay compact
        for layout_style in ("tech_complex", "dungeon", "arena_hub", "open_courtyard"):
            cfg = MapConfig(game="doom2", size="large", layout=layout_style, room_detail="rich", seed=42)
            gw = generate_wad(cfg)
            rep = validate_wad(gw.wad_bytes, game="doom2")
            self.assertTrue(rep.ok, f"{layout_style}: {rep.errors}")
            md = gw.maps[0].map_data
            st = md.stats
            self.assertGreater(
                st.direct_connections,
                st.corridor_connections,
                f"{layout_style}: expected direct ({st.direct_connections}) > corridor ({st.corridor_connections})",
            )
            for cm in md.corridor_meta:
                if cm["kind"] == "loop":
                    self.assertLessEqual(
                        len(cm["slice_boxes"]),
                        20,
                        f"{layout_style}: overly long loop corridor {cm['edge_key']} len={len(cm['slice_boxes'])}",
                    )

        # 2. Rich large map produces organic silhouettes + beam/archway/foyer sectors + monotonic progress
        cfg = MapConfig(
            game="doom2",
            size="large",
            layout="tech_complex",
            verticality="high",
            room_detail="rich",
            monster_tier="boss",
            allow_cyber_spider=True,
            seed=42,
        )
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        self.assertTrue(validate_wad(gw.wad_bytes, game="doom2").ok)

        shapes = {r.shape_kind for r in md.rooms}
        self.assertTrue(
            shapes & {"bevel_diag", "l_shape", "t_shape", "z_shape", "cross", "octagon"},
            f"Expected organic room silhouettes, got {shapes}",
        )
        sec_roles = {s.role for s in md.sectors}
        self.assertIn("beam", sec_roles)
        self.assertTrue(sec_roles & {"archway", "foyer"})

        # Progress spans [0..1] and rises monotonically with zone average
        progs = [r.progress for r in md.rooms if r.role != "secret"]
        self.assertLessEqual(min(progs), 0.15)
        self.assertGreaterEqual(max(progs), 0.85)
        zones = sorted({r.zone for r in md.rooms if r.role != "secret"})
        zone_avgs = [
            sum(r.progress for r in md.rooms if r.zone == z and r.role != "secret")
            / max(1, sum(1 for r in md.rooms if r.zone == z and r.role != "secret"))
            for z in zones
        ]
        for i in range(len(zone_avgs) - 1):
            self.assertLess(zone_avgs[i], zone_avgs[i + 1], f"Zone progress not rising: {zone_avgs}")

        # 3. Weapon-adjacent matching ammo (Romero rule) + progress-gated Rocket/Cell ammo
        def _room_for_pt(x: int, y: int) -> Any:
            for r in md.rooms:
                if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1:
                    return r
            return None

        rocket_weap_ids = {2003}
        cell_weap_ids = {2004, 2006}
        rocket_ammo_ids = {2010, 2046}
        cell_ammo_ids = {2047, 17}
        weapon_ammo_match = {
            2001: {2008, 2049},
            82: {2008, 2049},
            2002: {2007, 2048},
            2003: rocket_ammo_ids,
            2004: cell_ammo_ids,
            2006: cell_ammo_ids,
        }

        non_secret_weapons = []
        min_rocket_prog = 1.0
        min_cell_prog = 1.0
        for th in md.things:
            rm = _room_for_pt(th.x, th.y)
            if rm is None:
                continue
            if th.type_id in rocket_weap_ids:
                min_rocket_prog = min(min_rocket_prog, rm.progress)
            if th.type_id in cell_weap_ids:
                min_cell_prog = min(min_cell_prog, rm.progress)
            if th.type_id in weapon_ammo_match and rm.role != "secret":
                non_secret_weapons.append((th, rm))

        for th, rm in non_secret_weapons:
            match_ids = weapon_ammo_match[th.type_id]
            has_near = any(
                a.type_id in match_ids
                and (math.hypot(a.x - th.x, a.y - th.y) <= 256.0 or _room_for_pt(a.x, a.y) is rm)
                for a in md.things
            )
            self.assertTrue(
                has_near,
                f"Weapon {th.type_id} in room {rm.room_id} ({rm.name}) missing nearby matching ammo",
            )

        # Rocket/Cell ammo never spawns strictly earlier than first corresponding weapon
        for th in md.things:
            rm = _room_for_pt(th.x, th.y)
            if rm is None or rm.role == "secret":
                continue
            if th.type_id in rocket_ammo_ids:
                self.assertGreaterEqual(rm.progress, min_rocket_prog - 0.05)
            if th.type_id in cell_ammo_ids:
                self.assertGreaterEqual(rm.progress, min_cell_prog - 0.05)

        # 4. Non-empty combat rooms have authored encounter_style & fair healing (>= 50 per 1k Hard HP)
        styled_rooms = [r for r in md.rooms if r.encounter_style]
        self.assertGreater(len(styled_rooms), 0, "Expected authored encounter_style squads on large map")

        total_hp_hard = 0
        total_heal = 0
        for th in md.things:
            td = THINGS_BY_ID.get(th.type_id)
            if td is None:
                continue
            if td.category == "monster" and (th.flags & 4):
                total_hp_hard += td.hp
            elif (td.category == "health" or th.type_id in (2013, 83)) and (th.flags & 2):
                total_heal += td.damage_value
        heal_per_1k = (total_heal * 1000.0) / max(1, total_hp_hard)
        self.assertGreaterEqual(heal_per_1k, 50.0, f"Healing too low: {heal_per_1k:.1f} per 1k HP")

    def test_phase9_macro_blueprints_and_diagonals(self) -> None:
        """Verify Phase 9 macro layouts, monumental room archetypes, diagonal corridors, and teleport satellite wings."""
        from doomforge.config import RoomOverride
        from doomforge.map_data import ML_TWO_SIDED
        from doomforge.things_catalog import THINGS_BY_ID

        new_layouts = (
            "grand_courtyard",
            "concentric_citadel",
            "cross_bridge_fortress",
            "dense_compound",
        )
        expected_anchors = {
            "grand_courtyard": "grand_plaza",
            "concentric_citadel": "concentric_ring",
            "cross_bridge_fortress": "cross_bridge_hall",
        }
        diag_total = 0

        for game in ("doom2", "doom1"):
            for ls in new_layouts:
                cfg = MapConfig(game=game, size="large", layout=ls, verticality="high", room_detail="rich", seed=42)
                gw = generate_wad(cfg)
                rep = validate_wad(gw.wad_bytes, game=game)
                self.assertTrue(rep.ok, f"{game}/{ls}: {rep.errors}")
                md = gw.maps[0].map_data
                st = md.stats
                diag_total += st.diagonal_corridors

                # Keep iso polygon count lean
                self.assertLess(len(md.iso_polys), 2500, f"{game}/{ls}: too many iso_polys ({len(md.iso_polys)})")

                # Monumental anchor presence and scale (>= 22x22)
                if ls in expected_anchors:
                    role_want = expected_anchors[ls]
                    anchors = [r for r in md.rooms if r.role == role_want]
                    self.assertTrue(anchors, f"{game}/{ls}: expected anchor role {role_want}")
                    self.assertGreaterEqual(anchors[0].width_cells, 22)
                    self.assertGreaterEqual(anchors[0].height_cells, 22)

                # Zero >24u corridor / archway / foyer / diagonal seams
                for ld in md.linedefs:
                    if not (ld.flags & ML_TWO_SIDED):
                        continue
                    fs = md.sectors[md.sidedefs[ld.front_side].sector_id]
                    bs = md.sectors[md.sidedefs[ld.back_side].sector_id]
                    roles = {fs.role, bs.role}
                    if roles <= {"room", "corridor", "stair", "archway", "foyer"} and (
                        fs.room_id != bs.room_id or roles & {"corridor", "archway", "foyer"}
                    ):
                        diff = abs(fs.floor_h - bs.floor_h)
                        self.assertLessEqual(
                            diff, 24,
                            f"{game}/{ls}: steep step diff={diff} between {fs.role}(h={fs.floor_h},r={fs.room_id}) "
                            f"and {bs.role}(h={bs.floor_h},r={bs.room_id})",
                        )

                # Zero AABB overlaps for actors
                actors = [
                    t for t in md.things
                    if THINGS_BY_ID.get(t.type_id) and THINGS_BY_ID[t.type_id].category in ("monster", "start")
                ]
                for i in range(len(actors)):
                    t1 = actors[i]
                    r1 = THINGS_BY_ID[t1.type_id].radius
                    for j in range(i + 1, len(actors)):
                        t2 = actors[j]
                        if not (t1.flags & t2.flags & 7):
                            continue
                        r2 = THINGS_BY_ID[t2.type_id].radius
                        self.assertFalse(
                            abs(t1.x - t2.x) < (r1 + r2) and abs(t1.y - t2.y) < (r1 + r2),
                            f"{game}/{ls}: AABB overlap at ({t1.x},{t1.y}) vs ({t2.x},{t2.y})",
                        )

        self.assertGreater(diag_total, 0, "Expected at least one 45-degree diagonal corridor across Phase 9 layouts.")

        # Teleport-linked satellite wing enabled vs disabled
        for ls in ("dense_compound", "cross_bridge_fortress"):
            on_wad = generate_wad(MapConfig(game="doom2", size="large", layout=ls, include_teleporters=True, seed=42))
            self.assertTrue(validate_wad(on_wad.wad_bytes, game="doom2").ok)
            on_md = on_wad.maps[0].map_data
            self.assertGreater(on_md.stats.teleport_wings, 0, f"{ls}: expected satellite teleport wing")
            self.assertTrue(
                any(lk.get("satellite_link") and lk.get("bidirectional") for lk in on_md.teleporter_links),
                f"{ls}: expected bidirectional satellite_link teleporter entry",
            )

            off_wad = generate_wad(MapConfig(game="doom2", size="large", layout=ls, include_teleporters=False, seed=42))
            self.assertTrue(validate_wad(off_wad.wad_bytes, game="doom2").ok)
            off_st = off_wad.maps[0].map_data.stats
            self.assertEqual(off_st.teleport_wings, 0, f"{ls}: teleport_wings should be 0 when disabled")
            self.assertEqual(off_st.teleporters, 0, f"{ls}: teleporters should be 0 when disabled")

        # Explicit RoomOverride stamping for all 6 new monumental archetypes
        base_gc = generate_wad(MapConfig(game="doom2", size="large", layout="grand_courtyard", seed=42))
        anchor_id = next(r.room_id for r in base_gc.maps[0].map_data.rooms if r.role == "grand_plaza")
        for role_name in (
            "grand_plaza",
            "concentric_ring",
            "cross_bridge_hall",
            "watchtower_court",
            "flared_bastion",
            "causeway_nave",
        ):
            ov_cfg = MapConfig(game="doom2", size="large", layout="grand_courtyard", seed=42)
            ov_cfg.set_room_override(0, RoomOverride(room_id=anchor_id, role=role_name))
            ov_wad = generate_wad(ov_cfg)
            self.assertTrue(validate_wad(ov_wad.wad_bytes, game="doom2").ok, f"RoomOverride {role_name} invalid")
            ov_rm = next(r for r in ov_wad.maps[0].map_data.rooms if r.room_id == anchor_id)
            self.assertEqual(ov_rm.role, role_name)

    def test_phase10_secret_exits_walkover_traps_and_remote_switches(self) -> None:
        """Verify Phase 10 satellite start safety, campaign arcs, secret exits/bonus maps, lowering wall traps, and remote switch vaults."""
        from doomforge.campaign import build_campaign_slots
        from doomforge.map_data import (
            SPECIAL_S1_DOOR_OPEN_STAY,
            SPECIAL_S1_SECRET_EXIT,
            SPECIAL_W1_FLOOR_LOWER_LOWEST,
        )
        from doomforge.wad import read_wad_directory

        # 1. Start room must never live inside a detached teleport satellite wing
        dc_wad = generate_wad(MapConfig(game="doom2", size="large", layout="dense_compound", include_teleporters=True, seed=42))
        self.assertTrue(validate_wad(dc_wad.wad_bytes, game="doom2").ok)
        dc_md = dc_wad.maps[0].map_data
        start_rm = next(r for r in dc_md.rooms if r.role == "start")
        self.assertNotIn(start_rm.room_id, set(dc_md.satellite_room_ids))

        # 2. Campaign arcs incorporate Phase 9 macro layouts
        arc_cfg = MapConfig(game="doom2", map_count=8, size="medium", seed=42)
        seen_layouts: set[str] = set()
        for arc in ("escalation", "classic_episode", "tech_to_hell", "citadel_gauntlet"):
            slots = build_campaign_slots(arc_cfg, arc=arc)
            seen_layouts.update(s.layout for s in slots)
        self.assertTrue(
            seen_layouts & {"grand_courtyard", "concentric_citadel", "cross_bridge_fortress", "dense_compound"},
            f"Campaign arcs missing Phase 9 layouts: {seen_layouts}",
        )

        # 3. Doom II 4-map campaign emits MAP31 & MAP32 with nextsecret/secretnext & S1 51 secret exit
        c2 = MapConfig(game="doom2", map_count=4, size="medium", seed=42, include_secret_exits=True)
        c2.campaign.enabled = True
        c2.campaign.include_secret_maps = True
        w2 = generate_wad(c2)
        r2 = validate_wad(w2.wad_bytes, game="doom2")
        self.assertTrue(r2.ok, r2.errors)
        slots2 = [gm.map_data.slot for gm in w2.maps]
        self.assertIn("MAP31", slots2)
        self.assertIn("MAP32", slots2)
        lumps2 = dict(read_wad_directory(w2.wad_bytes)[1])
        umap2 = lumps2["UMAPINFO"].decode("ascii", errors="ignore")
        mapi2 = lumps2["MAPINFO"].decode("ascii", errors="ignore")
        self.assertIn("nextsecret", umap2.lower())
        self.assertIn("secretnext", mapi2.lower())
        self.assertIn("MAP31", umap2)
        self.assertIn("MAP32", umap2)
        self.assertTrue(
            any(ld.special == SPECIAL_S1_SECRET_EXIT for gm in w2.maps for ld in gm.map_data.linedefs),
            "Expected SPECIAL_S1_SECRET_EXIT (51) linedef in Doom II secret-exit campaign",
        )

        # 4. Doom I 3-map campaign emits E1M9 with nextsecret/secretnext
        c1 = MapConfig(game="doom1", episode=1, map_count=3, size="medium", seed=55, include_secret_exits=True)
        c1.campaign.enabled = True
        c1.campaign.include_secret_maps = True
        w1 = generate_wad(c1)
        r1 = validate_wad(w1.wad_bytes, game="doom1")
        self.assertTrue(r1.ok, r1.errors)
        slots1 = [gm.map_data.slot for gm in w1.maps]
        self.assertIn("E1M9", slots1)
        lumps1 = dict(read_wad_directory(w1.wad_bytes)[1])
        self.assertIn("nextsecret", lumps1["UMAPINFO"].decode("ascii", errors="ignore").lower())
        self.assertIn("secretnext", lumps1["MAPINFO"].decode("ascii", errors="ignore").lower())

        # 5. Lowering wall traps (W1 38) and remote switch vaults (S1 103)
        mech_cfg = MapConfig(
            game="doom2",
            size="large",
            room_detail="rich",
            include_traps=True,
            include_walkover_traps=True,
            include_remote_switches=True,
            include_secret_exits=True,
            seed=42,
        )
        mw = generate_wad(mech_cfg)
        mr = validate_wad(mw.wad_bytes, game="doom2")
        self.assertTrue(mr.ok, mr.errors)
        m_md = mw.maps[0].map_data
        self.assertTrue(
            m_md.stats.walkover_traps > 0 or any(ld.special == SPECIAL_W1_FLOOR_LOWER_LOWEST for ld in m_md.linedefs)
            or m_md.stats.traps > 0,
            "Expected trap closets / lowering wall traps on large rich map",
        )
        self.assertTrue(
            m_md.stats.remote_switches > 0 or any(ld.special == SPECIAL_S1_DOOR_OPEN_STAY for ld in m_md.linedefs),
            "Expected remote switch vault (S1 103) on large rich map",
        )

    def test_phase11_caverns_rotundas_balconies_and_skylight_halos(self) -> None:
        """Verify Phase 11 cavern, rotunda, balcony_court archetypes, skylight light_halo rings, and geometric invariants."""
        from doomforge.config import RoomOverride
        from doomforge.map_data import ML_TWO_SIDED
        from doomforge.things_catalog import THINGS_BY_ID

        base = generate_wad(MapConfig(game="doom2", size="large", layout="open_courtyard", verticality="high", room_detail="rich", seed=42))
        base_md = base.maps[0].map_data
        editable = sorted(
            [
                r for r in base_md.rooms
                if r.role not in ("start", "exit", "secret", "key_shrine")
            ],
            key=lambda r: r.width_cells * r.height_cells,
            reverse=True,
        )
        picked: list[tuple[Any, str]] = []
        used_ids: set[int] = set()
        for rname, min_sz in (("balcony_court", 18), ("rotunda", 16), ("cavern", 14)):
            cand = next(
                (r for r in editable if r.room_id not in used_ids and r.width_cells >= min_sz and r.height_cells >= min_sz),
                None,
            )
            self.assertIsNotNone(cand, f"No eligible room >= {min_sz}x{min_sz} for {rname}")
            picked.append((cand, rname))
            used_ids.add(cand.room_id)

        ov_cfg = MapConfig(
            game="doom2",
            size="large",
            layout="open_courtyard",
            verticality="high",
            room_detail="rich",
            include_caverns=True,
            include_rotundas=True,
            include_balconies=True,
            seed=42,
        )
        for rm, rname in picked:
            ov_cfg.set_room_override(0, RoomOverride(room_id=rm.room_id, role=rname))

        gw = generate_wad(ov_cfg)
        rep = validate_wad(gw.wad_bytes, game="doom2")
        self.assertTrue(rep.ok, rep.errors)
        md = gw.maps[0].map_data
        self.assertLess(len(md.iso_polys), 2500, f"Too many iso_polys: {len(md.iso_polys)}")

        rm_by_id = {r.room_id: r for r in md.rooms}
        for rm, rname in picked:
            self.assertEqual(rm_by_id[rm.room_id].role, rname)

        # Verify zero >24u seams across rooms/corridors/stairs/archways/foyers
        for ld in md.linedefs:
            if not (ld.flags & ML_TWO_SIDED):
                continue
            fs = md.sectors[md.sidedefs[ld.front_side].sector_id]
            bs = md.sectors[md.sidedefs[ld.back_side].sector_id]
            rset = {fs.role, bs.role}
            if rset <= {"room", "corridor", "stair", "archway", "foyer"} and (
                fs.room_id != bs.room_id or rset & {"corridor", "archway", "foyer"}
            ):
                self.assertLessEqual(abs(fs.floor_h - bs.floor_h), 24)

        # Verify zero AABB overlaps for actors
        actors = [
            t for t in md.things
            if THINGS_BY_ID.get(t.type_id) and THINGS_BY_ID[t.type_id].category in ("monster", "start")
        ]
        for i in range(len(actors)):
            t1 = actors[i]
            r1 = THINGS_BY_ID[t1.type_id].radius
            for j in range(i + 1, len(actors)):
                t2 = actors[j]
                if not (t1.flags & t2.flags & 7):
                    continue
                r2 = THINGS_BY_ID[t2.type_id].radius
                self.assertFalse(abs(t1.x - t2.x) < (r1 + r2) and abs(t1.y - t2.y) < (r1 + r2))

        # Auto-gen seed sweep confirms natural spawning and skylight light_halo sectors
        halo_seen = any(s.role == "light_halo" for s in md.sectors)
        if not halo_seen:
            for sd in (7, 13, 21, 99):
                sw = generate_wad(MapConfig(game="doom2", size="large", room_detail="rich", include_outdoor=True, seed=sd))
                self.assertTrue(validate_wad(sw.wad_bytes, game="doom2").ok)
                if any(s.role == "light_halo" for s in sw.maps[0].map_data.sectors):
                    halo_seen = True
                    break
        self.assertTrue(halo_seen, "Expected skylight light_halo gradient sector ring")

    def test_phase12_blueprint_edits_and_roundtrip(self) -> None:
        """Verify Phase 12 move/add/delete/toggle-edge blueprint edits, cut-edge fallback, and JSON roundtrip."""
        import json
        from doomforge.config import RoomOverride

        base_cfg = MapConfig(game="doom2", size="medium", layout="tech_complex", key_count=1, seed=42)
        base_wad = generate_wad(base_cfg)
        base_md = base_wad.maps[0].map_data
        editable = [r for r in base_md.rooms if r.role not in ("start", "exit", "secret", "key_shrine")]
        self.assertGreaterEqual(len(editable), 3)
        mv_rm, del_rm, link_a = editable[0], editable[1], editable[2]

        cfg = base_cfg.copy()
        # Move room by +2 cells (+64u)
        cfg.set_room_override(0, RoomOverride(room_id=mv_rm.room_id, gx0=mv_rm.gx0 + 2, gy0=mv_rm.gy0 + 2))
        # Add custom room safely outside bounds
        max_gx = max(r.gx1 for r in base_md.rooms)
        min_gy = min(r.gy0 for r in base_md.rooms)
        added = cfg.add_custom_room(0, gx0=max_gx + 8, gy0=min_gy, width_cells=12, height_cells=12, name="Custom Bay")
        # Delete an editable room
        cfg.delete_room(0, del_rm.room_id)
        # Toggle-add link to custom room and toggle-delete an existing edge
        cfg.toggle_custom_edge(0, link_a.room_id, added["room_id"], currently_connected=False)
        self.assertTrue(base_md.corridor_meta)
        cut_cm = base_md.corridor_meta[0]
        cfg.toggle_custom_edge(0, cut_cm["room_a"], cut_cm["room_b"], currently_connected=True)

        # JSON roundtrip preserves every blueprint edit field
        blob = json.dumps(cfg.to_dict())
        rt_cfg = MapConfig.from_dict(json.loads(blob))
        self.assertEqual(len(rt_cfg.custom_rooms), 1)
        self.assertIn(del_rm.room_id, rt_cfg.deleted_room_ids)
        self.assertTrue(rt_cfg.custom_edges)
        self.assertTrue(rt_cfg.deleted_edges)

        gw = generate_wad(rt_cfg)
        rep = validate_wad(gw.wad_bytes, game="doom2")
        self.assertTrue(rep.ok, rep.errors)
        rt_md = gw.maps[0].map_data
        rt_ids = {r.room_id for r in rt_md.rooms}
        self.assertIn(added["room_id"], rt_ids)
        self.assertNotIn(del_rm.room_id, rt_ids)

    def test_phase13_pwad_texture_pack_and_game_modes(self) -> None:
        """Verify Phase 13 PWAD texture pack parsing, isolation from default IWAD checks, Deathmatch & Co-op modes."""
        import struct
        from doomforge.map_data import MTF_MULTIPLAYER
        from doomforge.themes import (
            delete_custom_theme,
            get_all_theme_flats,
            get_all_theme_textures,
            register_custom_theme,
            theme_from_dict,
            theme_to_dict,
            get_theme,
        )
        from doomforge.wad import parse_wad_texture_pack, serialize_pwad

        # Build a minimal valid synthetic PWAD with PNAMES, TEXTURE1, and 4096-byte flat
        pnames = struct.pack("<I", 1) + b"PATCH1\x00\x00"
        tex_hdr = struct.pack("<8sIhhIH", b"MYWALL1\x00", 0, 128, 128, 0, 1)
        tex_patch = struct.pack("<hhHhh", 0, 0, 0, 1, 0)
        tex1 = struct.pack("<Ii", 1, 8) + tex_hdr + tex_patch
        flat_bytes = bytes([42]) * 4096
        pwad_bytes = serialize_pwad([], extra_lumps=[
            ("PNAMES", pnames),
            ("TEXTURE1", tex1),
            ("FF_START", b""),
            ("MYFLAT1", flat_bytes),
            ("FF_END", b""),
        ])

        parsed = parse_wad_texture_pack(pwad_bytes, source_name="synth_pack.wad")
        self.assertEqual(parsed["source_name"], "synth_pack.wad")
        self.assertIn("MYWALL1", parsed["all_textures"])
        self.assertIn("MYFLAT1", parsed["all_flats"])
        self.assertEqual(parsed["patch_count"], 1)

        # Also test parsing real freedoom2.wad when available
        fd2 = Path("/usr/share/games/doom/freedoom2.wad")
        if fd2.is_file():
            fd_parsed = parse_wad_texture_pack(fd2)
            self.assertGreater(len(fd_parsed["all_textures"]), 100)
            self.assertGreater(len(fd_parsed["all_flats"]), 50)

        # Register custom theme using imported external assets and clean up strictly in finally
        tname = "_test_ext_pack_theme"
        try:
            td = theme_to_dict(get_theme("techbase"))
            td["name"] = tname
            td["display_name"] = "Test Pack Theme"
            td["external_textures"] = ["MYWALL1"]
            td["external_flats"] = ["MYFLAT1"]
            td["texture_pack_name"] = "synth_pack.wad"
            td["wall_primary"] = ["MYWALL1"]
            td["floor_primary"] = ["MYFLAT1"]
            register_custom_theme(theme_from_dict(td))

            # Default IWAD check lists MUST exclude external PWAD assets
            self.assertNotIn("MYWALL1", get_all_theme_textures())
            self.assertNotIn("MYFLAT1", get_all_theme_flats())
            # include_external=True MUST include them for validate_wad
            self.assertIn("MYWALL1", get_all_theme_textures(include_external=True))
            self.assertIn("MYFLAT1", get_all_theme_flats(include_external=True))

            ext_wad = generate_wad(MapConfig(game="doom2", size="small", theme=tname, seed=42))
            ext_rep = validate_wad(ext_wad.wad_bytes, game="doom2")
            self.assertTrue(ext_rep.ok, ext_rep.errors)
        finally:
            delete_custom_theme(tname)

        # Deathmatch Arena preset on Doom II & Doom I
        for game in ("doom2", "doom1"):
            dm_cfg = PRESETS["Deathmatch Arena"].copy()
            dm_cfg.game = game
            dm_cfg.seed = 42
            dm_wad = generate_wad(dm_cfg)
            dm_rep = validate_wad(dm_wad.wad_bytes, game=game)
            self.assertTrue(dm_rep.ok, f"DM {game}: {dm_rep.errors}")
            dm_md = dm_wad.maps[0].map_data
            self.assertEqual(dm_md.game_mode, "deathmatch")
            dm_starts = sum(1 for t in dm_md.things if t.type_id == 11)
            self.assertGreaterEqual(dm_starts, 8)
            self.assertLessEqual(dm_starts, 12)
            self.assertIn(dm_md.diagnostics["summary"]["grade"], ("A", "B", "C", "D"))

        # Co-op Assault preset: >=4 coop starts, mp_extra_monsters > 0, MTF_MULTIPLAYER items
        coop_cfg = PRESETS["Co-op Assault"].copy()
        coop_cfg.seed = 42
        coop_wad = generate_wad(coop_cfg)
        coop_rep = validate_wad(coop_wad.wad_bytes, game=coop_cfg.game)
        self.assertTrue(coop_rep.ok, coop_rep.errors)
        coop_md = coop_wad.maps[0].map_data
        self.assertEqual(coop_md.game_mode, "coop")
        start_ids = {t.type_id for t in coop_md.things}
        self.assertTrue({1, 2, 3, 4}.issubset(start_ids), f"Missing 4P co-op starts: {start_ids}")
        self.assertGreater(coop_md.stats.mp_extra_monsters, 0)
        self.assertTrue(any(t.flags & MTF_MULTIPLAYER for t in coop_md.things))

    def test_phase14_resize_thing_placement_and_copy_paste(self) -> None:
        cfg = MapConfig(game="doom2", size="small", layout="open_courtyard", seed=42)
        base = generate_wad(cfg)
        self.assertTrue(validate_wad(base.wad_bytes, game="doom2").ok)
        base_md = base.maps[0].map_data
        target = next(r for r in base_md.rooms if r.role not in ("start", "exit", "secret"))
        orig_w, orig_h = target.width_cells, target.height_cells

        # 1. Resize room (clamped even 8..30 cells)
        new_w = 18 if orig_w != 18 else 14
        new_h = 16 if orig_h != 16 else 12
        ov = cfg.get_room_overrides(0).get(target.room_id)
        from doomforge.config import RoomOverride
        if ov is None:
            ov = RoomOverride(room_id=target.room_id)
            cfg.room_overrides[target.room_id] = ov
        ov.width_cells = new_w
        ov.height_cells = new_h
        ov.normalize()

        # 2. Place custom Thing (Cyberdemon or Shotgun Guy), move it, and verify deletion skips protected IDs
        ct = cfg.add_custom_thing(0, target.cx, target.cy, 82)  # Super Shotgun (Doom II)
        self.assertTrue(cfg.move_custom_thing(0, ct["id"], target.cx + 16, target.cy))
        self.assertFalse(cfg.delete_thing_at(0, base_md.start_pos[0], base_md.start_pos[1], 1))
        # Also test deleting a non-protected monster from base map
        mon = next((t for t in base_md.things if t.type_id in (3004, 9, 3001)), None)
        if mon is not None:
            self.assertTrue(cfg.delete_thing_at(0, mon.x, mon.y, mon.type_id))

        # 3. Copy/Paste via custom room with copied override attributes
        max_gx = max(r.gx1 for r in base_md.rooms)
        min_gy = min(r.gy0 for r in base_md.rooms)
        pasted = cfg.add_custom_room(
            0, gx0=max_gx + 6, gy0=min_gy,
            width_cells=12, height_cells=12, name=f"{target.name} Copy", role="standard",
        )
        p_id = pasted["room_id"]
        cfg.room_overrides[p_id] = RoomOverride(room_id=p_id, theme_name="hell", light=192)

        # Round-trip JSON serialization must preserve custom_things & deleted_things
        rt = MapConfig.from_dict(cfg.to_dict())
        self.assertEqual(len(rt.custom_things), 1)
        self.assertEqual(rt.custom_things[0]["type_id"], 82)
        if mon is not None:
            self.assertEqual(len(rt.deleted_things), 1)

        edited = generate_wad(rt)
        self.assertTrue(validate_wad(edited.wad_bytes, game="doom2").ok)
        ed_md = edited.maps[0].map_data
        ed_target = next(r for r in ed_md.rooms if r.room_id == target.room_id)
        self.assertEqual(ed_target.width_cells, new_w)
        self.assertEqual(ed_target.height_cells, new_h)
        self.assertTrue(any(r.room_id == p_id for r in ed_md.rooms))
        self.assertTrue(any(t.type_id == 82 for t in ed_md.things))

        # Doom I filters out Doom II-only custom Things cleanly
        d1_cfg = MapConfig(game="doom1", size="small", seed=42)
        d1_cfg.add_custom_thing(0, 0, 0, 82)
        d1_gw = generate_wad(d1_cfg)
        self.assertTrue(validate_wad(d1_gw.wad_bytes, game="doom1").ok)
        self.assertFalse(any(t.type_id == 82 for t in d1_gw.maps[0].map_data.things))

    def test_phase15_self_contained_packaging_graphics_midi_and_bundled_pwad(self) -> None:
        from doomforge.packaging import (
            encode_doom_patch,
            generate_doom_midi,
            generate_interpic_lump,
            generate_level_name_lump,
            generate_titlepic_lump,
            render_patch_to_rgb,
        )
        from doomforge.themes import delete_custom_theme, get_theme, register_custom_theme, theme_from_dict, theme_to_dict
        from doomforge.wad import read_wad_directory, serialize_pwad

        # Direct graphic & MIDI checks
        tp = generate_titlepic_lump("IRON CITADEL", subtitle="DOOMFORGE TEST")
        w, h, px = render_patch_to_rgb(tp)
        self.assertEqual((w, h), (320, 200))
        self.assertEqual(len(px), 320 * 200)
        ip = generate_interpic_lump("IRON CITADEL")
        self.assertEqual(render_patch_to_rgb(ip)[:2], (320, 200))
        lv = generate_level_name_lump("REACTOR ANNEX")
        lw, lh, _lpx = render_patch_to_rgb(lv)
        self.assertGreater(lw, 16)
        self.assertGreaterEqual(lh, 11)

        midi = generate_doom_midi(seed=42, map_index=0, theme_name="hell")
        self.assertTrue(midi.startswith(b"MThd"))
        self.assertIn(b"MTrk", midi)
        self.assertTrue(midi.endswith(b"\xFF\x2F\x00"))

        # Full self-contained PWAD with synthetic bundled external texture & flat
        patch_bytes = encode_doom_patch(8, 8, [[32] * 8 for _ in range(8)])
        pnames = struct.pack("<I", 1) + b"SYNPAT1\x00"
        tex_hdr = struct.pack("<8sIhhIH", b"BNDWALL1", 0, 8, 8, 0, 1)
        tex_patch = struct.pack("<hhHhh", 0, 0, 0, 1, 0)
        tex1 = struct.pack("<Ii", 1, 8) + tex_hdr + tex_patch
        synth_pack = serialize_pwad([], extra_lumps=[
            ("PNAMES", pnames),
            ("TEXTURE1", tex1),
            ("PP_START", b""),
            ("SYNPAT1", patch_bytes),
            ("PP_END", b""),
            ("FF_START", b""),
            ("BNDFLT1", bytes([44]) * 4096),
            ("FF_END", b""),
        ])

        tname = "_test_bundle_theme"
        with tempfile.TemporaryDirectory() as tmp:
            pack_path = Path(tmp) / "synth_bundle.wad"
            pack_path.write_bytes(synth_pack)
            try:
                td = theme_to_dict(get_theme("techbase"))
                td["name"] = tname
                td["display_name"] = "Bundle Test"
                td["external_textures"] = ["BNDWALL1"]
                td["external_flats"] = ["BNDFLT1"]
                td["texture_pack_name"] = "synth_bundle.wad"
                td["texture_pack_path"] = str(pack_path)
                td["wall_primary"] = ["BNDWALL1"]
                td["floor_primary"] = ["BNDFLT1"]
                register_custom_theme(theme_from_dict(td))

                cfg = MapConfig(
                    game="doom2",
                    map_count=2,
                    size="small",
                    theme=tname,
                    seed=77,
                    wad_title="Bundled Pack",
                    bundle_title_graphics=True,
                    bundle_music=True,
                    bundle_external_textures=True,
                )
                cfg.custom_themes[tname] = td
                gw = generate_wad(cfg)
                rep = validate_wad(gw.wad_bytes, game="doom2")
                self.assertTrue(rep.ok, rep.errors)
                _ident, lumps = read_wad_directory(gw.wad_bytes)
                lmap = {nm: data for nm, data in lumps}
                for req in ("TITLEPIC", "INTERPIC", "CWILV00", "CWILV01", "D_RUNNIN", "D_STALKS", "PNAMES", "TEXTURE1", "PP_START", "PP_END", "SYNPAT1", "FF_START", "F_END", "BNDFLT1"):
                    self.assertIn(req, lmap, f"Missing packaged lump {req}")
                self.assertTrue(lmap["D_RUNNIN"].startswith(b"MThd"))
                self.assertTrue(lmap["D_STALKS"].startswith(b"MThd"))
                # Validate passes even with default universal-only sets because validate_wad auto-merges embedded assets!
                rep_strict = validate_wad(
                    gw.wad_bytes,
                    game="doom2",
                    allowed_textures=get_all_theme_textures(include_external=False),
                    allowed_flats=get_all_theme_flats(include_external=False),
                )
                self.assertTrue(rep_strict.ok, rep_strict.errors)
            finally:
                delete_custom_theme(tname)

    def test_phase16_fps_raycaster_render_and_png(self) -> None:
        from doomforge.fps_view import init_fps_camera, render_fps_png, render_fps_ppm, render_fps_rgb, step_fps_camera

        cfg = PRESETS["Boom Sci-Fi Complex"].copy()
        cfg.seed = 42
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        cam = init_fps_camera(md)
        rgb = render_fps_rgb(md, cam, width=320, height=200)
        self.assertEqual(len(rgb), 320 * 200 * 3)
        # Ensure non-uniform scene (sky/ceiling/walls/floor/things rendered)
        sample_colors = {tuple(rgb[i : i + 3]) for i in range(0, len(rgb), 90)}
        self.assertGreater(len(sample_colors), 8, "FPS frame looks flat/uniform")

        ppm = render_fps_ppm(md, cam, width=160, height=100)
        self.assertTrue(ppm.startswith(b"P6\n160 100\n255\n"))

        start_xy = (cam.x, cam.y)
        step_fps_camera(md, cam, forward=64.0, yaw_deg=25.0)
        self.assertNotEqual((cam.x, cam.y), start_xy)
        self.assertAlmostEqual(cam.angle_deg % 360.0, (init_fps_camera(md).angle_deg + 25.0) % 360.0, delta=0.5)

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fps.png"
            render_fps_png(md, cam, out, width=640, height=400)
            self.assertTrue(out.is_file())
            self.assertGreater(out.stat().st_size, 2000)

    def test_phase17_boom_and_mbf21_mechanics_and_vanilla_isolation(self) -> None:
        from doomforge.map_data import (
            SPECIAL_BOOM_DEEP_WATER,
            SPECIAL_BOOM_SCROLL_CARRY,
            SPECIAL_BOOM_SILENT_TELEPORT,
            SPECIAL_BOOM_TRANSLUCENT,
        )

        # Vanilla MUST contain zero Boom specials & zero boom_control sectors
        v_cfg = MapConfig(game="doom2", size="large", layout="cross_bridge_fortress", map_format="vanilla", seed=42)
        v_gw = generate_wad(v_cfg)
        v_md = v_gw.maps[0].map_data
        v_specs = {ld.special for ld in v_md.linedefs}
        for bs in (SPECIAL_BOOM_SILENT_TELEPORT, SPECIAL_BOOM_DEEP_WATER, SPECIAL_BOOM_SCROLL_CARRY, SPECIAL_BOOM_TRANSLUCENT):
            self.assertNotIn(bs, v_specs)
        self.assertFalse(any(s.role == "boom_control" for s in v_md.sectors))
        self.assertTrue(validate_wad(v_gw.wad_bytes, game="doom2", map_format="vanilla").ok)

        # Boom & MBF21 presets emit all Boom features cleanly and put real P1 Start LAST
        for preset_name, expected_fmt in (("Boom Sci-Fi Complex", "boom"), ("MBF21 Citadel", "mbf21")):
            cfg = PRESETS[preset_name].copy()
            cfg.seed = 42
            gw = generate_wad(cfg)
            md = gw.maps[0].map_data
            self.assertEqual(md.map_format, expected_fmt)
            self.assertTrue(validate_wad(gw.wad_bytes, game=cfg.game, map_format=expected_fmt).ok)
            self.assertFalse(validate_wad(gw.wad_bytes, game=cfg.game, map_format="vanilla").ok)

            specs = {ld.special for ld in md.linedefs}
            self.assertIn(SPECIAL_BOOM_SCROLL_CARRY, specs)
            self.assertIn(SPECIAL_BOOM_DEEP_WATER, specs)
            self.assertIn(SPECIAL_BOOM_TRANSLUCENT, specs)
            self.assertIn(SPECIAL_BOOM_SILENT_TELEPORT, specs)
            self.assertGreater(md.stats.boom_conveyors, 0)
            self.assertGreater(md.stats.boom_deep_water, 0)
            self.assertGreater(md.stats.boom_translucent, 0)
            self.assertGreater(md.stats.boom_voodoo_scripts, 0)

            p1s = [t for t in md.things if t.type_id == 1]
            self.assertGreaterEqual(len(p1s), 2, "Expected voodoo doll + real Player 1 Start")
            # Real Player 1 Start MUST be the LAST Thing 1 and inside playable md.bounds
            real_p1 = p1s[-1]
            bx0, by0, bx1, by1 = md.bounds
            self.assertTrue(bx0 <= real_p1.x <= bx1 and by0 <= real_p1.y <= by1)
            self.assertLess(bx1, max(r.x1 for r in md.rooms) + 320)

    def test_phase18_walkability_verifier_and_multiseed_stress_sweep(self) -> None:
        from doomforge.config import LAYOUT_STYLES
        from doomforge.validator import verify_walkability

        cases: list[tuple[str, str, str, str, int]] = []
        # All 9 layout styles x multiple seeds, Doom I & II, vanilla / boom / mbf21
        for idx, layout in enumerate(LAYOUT_STYLES):
            cases.append(("doom2", layout, "small", "vanilla", 101 + idx * 7))
            cases.append(("doom1", layout, "small", "vanilla", 202 + idx * 11))
            cases.append(("doom2", layout, "medium", "boom" if idx % 2 == 0 else "mbf21", 303 + idx * 13))
        # Total = 27 maps in stress sweep!
        failures: list[str] = []
        for game, layout, size, fmt, seed in cases:
            cfg = MapConfig(game=game, layout=layout, size=size, map_format=fmt, seed=seed, key_count=2 if size == "small" else 3)
            gw = generate_wad(cfg)
            vrep = validate_wad(gw.wad_bytes, game=game, map_format=fmt)
            wrep = verify_walkability(gw.wad_bytes, game=game)
            if not vrep.ok:
                failures.append(f"VALID {game}/{layout}/{size}/{fmt}/s{seed}: {vrep.summary()}")
            if not wrep.ok:
                failures.append(f"WALK  {game}/{layout}/{size}/{fmt}/s{seed}: {wrep.summary()}")
        self.assertEqual(failures, [], "Stress sweep failures:\n" + "\n".join(failures))

    def test_phase19_textured_fps_and_playtest_wad(self) -> None:
        from pathlib import Path
        from doomforge.fps_view import init_fps_camera, render_fps_rgb
        from doomforge.launcher import build_playtest_wad
        from doomforge.wad import read_wad_directory
        from doomforge.wad_assets import get_cached_wad_assets

        iwad = Path("/usr/share/games/doom/freedoom2.wad")
        if not iwad.is_file():
            self.skipTest("freedoom2.wad not installed.")
        cfg = PRESETS["Boom Sci-Fi Complex"].copy()
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        assets = get_cached_wad_assets(iwad, game="doom2", extra_wad_bytes=gw.wad_bytes)
        self.assertTrue(assets.has_assets)
        self.assertIsNotNone(assets.get_wall_texture("STARTAN2"))
        self.assertIsNotNone(assets.get_flat("FLOOR4_8"))
        self.assertIsNotNone(assets.get_sprite(3001))  # Imp
        self.assertIsNotNone(assets.get_sky("doom2"))

        cam = init_fps_camera(md)
        rgb_tex = render_fps_rgb(md, cam, width=160, height=100, assets=assets, textured=True)
        rgb_flat = render_fps_rgb(md, cam, width=160, height=100, assets=assets, textured=False)
        diff = sum(1 for a, b in zip(rgb_tex, rgb_flat) if a != b)
        self.assertGreater(diff, 1000)

        # Play-test WAD must relocate ONLY the last Thing 1 (preserving Boom voodoo dolls!)
        rm = next(r for r in md.rooms if r.role not in ("start", "secret"))
        pt_bytes = build_playtest_wad(gw.wad_bytes, 0, (rm.cx, rm.cy), 180.0, game="doom2", progress=0.8)
        self.assertTrue(validate_wad(pt_bytes, game="doom2", map_format="boom").ok)
        import struct
        _id, lumps = read_wad_directory(pt_bytes)
        things_raw = dict(lumps)["THINGS"]
        p1s = [
            struct.unpack_from("<hhhHH", things_raw, i)
            for i in range(0, len(things_raw), 10)
            if struct.unpack_from("<hhhHH", things_raw, i)[3] == 1
        ]
        self.assertGreaterEqual(len(p1s), 2)
        self.assertEqual((p1s[-1][0], p1s[-1][1], p1s[-1][2]), (rm.cx, rm.cy, 180))

    def test_phase20_skies_mdoom_dehacked_and_adaptive_midi(self) -> None:
        from doomforge.packaging import generate_doom_midi, render_patch_to_rgb
        from doomforge.wad import read_wad_directory

        for game, expected_skies in (("doom2", ("RSKY1", "RSKY2", "RSKY3")), ("doom1", ("SKY1", "SKY2", "SKY3"))):
            cfg = MapConfig(
                game=game, size="small", theme="mixed", seed=4242, map_count=2,
                bundle_title_graphics=True, bundle_skies=True, bundle_dehacked=True, bundle_music=True,
                wad_title="Sky Forge",
            )
            gw = generate_wad(cfg)
            self.assertTrue(validate_wad(gw.wad_bytes, game=game).ok)
            _id, lumps = read_wad_directory(gw.wad_bytes)
            lmap = dict(lumps)
            for sn in expected_skies:
                self.assertIn(sn, lmap)
                w, h, _px = render_patch_to_rgb(lmap[sn])
                self.assertEqual((w, h), (256, 128))
            self.assertIn("M_DOOM", lmap)
            self.assertIn("CREDIT", lmap)
            self.assertIn("DEHACKED", lmap)
            deh = lmap["DEHACKED"].decode("ascii")
            self.assertIn("[STRINGS]", deh)
            self.assertIn("HUSTR_1" if game == "doom2" else "HUSTR_E1M1", deh)

        midis = {
            st: generate_doom_midi(seed=77, map_index=0, style=st)
            for st in ("industrial", "ambient", "orchestral", "thrash")
        }
        self.assertEqual(len(set(midis.values())), 4)
        for data in midis.values():
            self.assertTrue(data.startswith(b"MThd"))

    def test_phase21_udmf_3d_floors_slopes_colors_and_walkability(self) -> None:
        from doomforge.validator import verify_walkability
        from doomforge.wad import read_wad_directory

        cfg = PRESETS["GZDoom UDMF Sanctuary"].copy()
        gw = generate_wad(cfg)
        self.assertTrue(validate_wad(gw.wad_bytes, game="doom2", map_format="udmf").ok)
        self.assertFalse(validate_wad(gw.wad_bytes, game="doom2", map_format="vanilla").ok)
        self.assertTrue(verify_walkability(gw.wad_bytes, game="doom2").ok)
        _id, lumps = read_wad_directory(gw.wad_bytes)
        lmap = dict(lumps)
        self.assertIn("TEXTMAP", lmap)
        self.assertIn("ENDMAP", lmap)
        tm = lmap["TEXTMAP"].decode("utf-8")
        self.assertIn('namespace = "zdoom";', tm)
        self.assertIn("special = 160;", tm)
        self.assertIn("special = 181;", tm)
        self.assertIn("lightcolor =", tm)

    def test_phase22_mutators_and_multiwave_voodoo_arenas(self) -> None:
        from doomforge.validator import verify_walkability

        base = generate_wad(MapConfig(game="doom2", size="small", seed=555))
        std = generate_wad(MapConfig(game="doom2", size="small", seed=555, mutator="standard"))
        self.assertEqual(base.wad_bytes, std.wad_bytes)

        tyson = generate_wad(MapConfig(game="doom2", size="medium", seed=556, mutator="tyson"))
        self.assertTrue(validate_wad(tyson.wad_bytes, game="doom2").ok)
        t_ids = {t.type_id for t in tyson.maps[0].map_data.things}
        self.assertIn(2023, t_ids)  # Berserk
        self.assertIn(2005, t_ids)  # Chainsaw
        self.assertNotIn(2006, t_ids)  # No BFG
        self.assertNotIn(2004, t_ids)  # No Plasma
        self.assertNotIn(2003, t_ids)  # No RL

        slaughter = generate_wad(MapConfig(game="doom2", size="medium", seed=556, mutator="slaughter"))
        self.assertTrue(validate_wad(slaughter.wad_bytes, game="doom2").ok)
        self.assertGreater(slaughter.maps[0].map_data.stats.monsters_medium, tyson.maps[0].map_data.stats.monsters_medium)

        for mut in ("pistol_start", "speedrun", "survival"):
            gw = generate_wad(MapConfig(game="doom2", size="small", seed=557, mutator=mut))
            self.assertTrue(validate_wad(gw.wad_bytes, game="doom2").ok)

        # Multi-wave Boom voodoo arena must emit 2 distinct W1 38 triggers
        boom_gw = generate_wad(PRESETS["Boom Sci-Fi Complex"].copy())
        vlines = [ld for ld in boom_gw.maps[0].map_data.linedefs if ld.kind == "voodoo_trigger"]
        self.assertEqual(len({ld.tag for ld in vlines}), 2)
        self.assertEqual(boom_gw.maps[0].map_data.stats.boom_voodoo_waves, 2)
        self.assertTrue(verify_walkability(boom_gw.wad_bytes, game="doom2").ok)

    def test_phase23_external_wad_inspector_and_modular_exports(self) -> None:
        from pathlib import Path
        from doomforge.geometry import BuiltGeometry, build_geometry
        from doomforge.geom import TagAllocator
        from doomforge.gui import BG_ROOT, DoomForgeApp, _ScrollableFrame
        from doomforge.ui import ThemeStyleMixin
        from doomforge.wad_loader import load_external_wad

        self.assertIsNotNone(BuiltGeometry)
        self.assertIsNotNone(build_geometry)
        self.assertIsNotNone(TagAllocator)
        self.assertIsNotNone(BG_ROOT)
        self.assertIsNotNone(DoomForgeApp)
        self.assertIsNotNone(_ScrollableFrame)
        self.assertIsNotNone(ThemeStyleMixin)

        iwad = Path("/usr/share/games/doom/freedoom2.wad")
        if iwad.is_file():
            ext_fd = load_external_wad(iwad, only_slot="MAP01")
            self.assertEqual(len(ext_fd.maps), 1)
            self.assertGreater(len(ext_fd.maps[0].map_data.sectors), 20)
            self.assertTrue(ext_fd.maps[0].map_data.iso_polys)
            self.assertIn("summary", ext_fd.maps[0].map_data.diagnostics)

        udmf_gw = generate_wad(PRESETS["GZDoom UDMF Sanctuary"].copy())
        ext_u = load_external_wad(udmf_gw.wad_bytes, source_name="sanctuary.wad")
        self.assertEqual(ext_u.maps[0].map_data.map_format, "udmf")
        self.assertTrue(ext_u.maps[0].map_data.iso_polys)

    def test_phase24_hub_quest_oneway_dropoffs_and_multi_switches(self) -> None:
        from doomforge.validator import verify_walkability

        cfg = PRESETS["Hub Quest Citadel"].copy()
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        st = md.stats
        self.assertTrue(validate_wad(gw.wad_bytes, game=cfg.game, map_format=cfg.map_format).ok)
        wrep = verify_walkability(gw.wad_bytes, game=cfg.game)
        self.assertTrue(wrep.ok, wrep.details)
        self.assertEqual(wrep.keys_reachable, 3)
        self.assertGreaterEqual(st.oneway_dropoffs, 1)
        self.assertGreaterEqual(st.multi_switch_puzzles, 1)
        self.assertGreaterEqual(len(md.dropoff_markers), 1)
        self.assertGreaterEqual(len(md.multi_switch_puzzles), 1)

        # Non-linear Zone-0 Blue/Yellow keys & deeper Red key
        key_zones: dict[str, int] = {}
        for th in md.things:
            if th.type_id in (5, 40, 6, 39, 13, 38):
                kcol = {5: "blue", 40: "blue", 6: "yellow", 39: "yellow", 13: "red", 38: "red"}[th.type_id]
                for rm in md.rooms:
                    if rm.x0 <= th.x <= rm.x1 and rm.y0 <= th.y <= rm.y1:
                        key_zones[kcol] = rm.zone
                        break
        self.assertEqual(key_zones.get("blue"), 0, key_zones)
        self.assertEqual(key_zones.get("yellow"), 0, key_zones)
        self.assertGreaterEqual(key_zones.get("red", 0), 1, key_zones)

        # Doom I compatibility
        d1_cfg = MapConfig(
            game="doom1", size="small", layout="hub_quest",
            include_oneway_shortcuts=True, include_multi_switches=True, seed=2401,
        )
        d1_gw = generate_wad(d1_cfg)
        self.assertTrue(validate_wad(d1_gw.wad_bytes, game="doom1").ok)
        self.assertTrue(verify_walkability(d1_gw.wad_bytes, game="doom1").ok)

        # Opt-in flags stay False by default
        def_cfg = MapConfig(seed=42)
        self.assertFalse(def_cfg.include_oneway_shortcuts)
        self.assertFalse(def_cfg.include_multi_switches)
        def_gw = generate_wad(def_cfg)
        self.assertEqual(def_gw.maps[0].map_data.stats.oneway_dropoffs, 0)
        self.assertEqual(def_gw.maps[0].map_data.stats.multi_switch_puzzles, 0)

    def test_phase25_udmf_overpasses_dynamic_lights_and_3d_preview(self) -> None:
        from doomforge.fps_view import init_fps_camera, render_fps_png
        from doomforge.iso_view import render_iso_png
        from doomforge.validator import verify_walkability
        from doomforge.wad_loader import load_external_wad

        cfg = PRESETS["GZDoom UDMF Sanctuary"].copy()
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        st = md.stats
        self.assertTrue(validate_wad(gw.wad_bytes, game=cfg.game, map_format="udmf").ok)
        self.assertTrue(verify_walkability(gw.wad_bytes, game=cfg.game).ok)
        self.assertGreaterEqual(st.udmf_overpasses, 1)
        self.assertGreaterEqual(st.udmf_dynamic_lights, 1)
        self.assertTrue(any(th.type_id in (9800, 9801, 9802) and len(th.udmf_args) >= 4 for th in md.things))
        self.assertTrue(any(f.get("is_overpass") and f.get("rects") for f in md.udmf_3d_floors))

        # Reload preserves UDMF 3D floor rects and dynamic light args
        ext = load_external_wad(gw.wad_bytes, source_name="sanctuary.wad")
        ext_md = ext.maps[0].map_data
        self.assertTrue(any(f.get("rects") for f in ext_md.udmf_3d_floors))
        self.assertTrue(any(th.type_id in (9800, 9801, 9802) and len(th.udmf_args) >= 3 for th in ext_md.things))

        # Render Iso 3D and FPS 3D previews cleanly
        with tempfile.TemporaryDirectory() as td:
            iso_out = render_iso_png(md, Path(td) / "iso.png", width=480, height=320)
            cam = init_fps_camera(md)
            fps_out = render_fps_png(md, cam, Path(td) / "fps.png", width=320, height=200, textured=True)
            self.assertTrue(iso_out.is_file() and iso_out.stat().st_size > 1000)
            self.assertTrue(fps_out.is_file() and fps_out.stat().st_size > 1000)

    def test_phase26_external_wad_remix_idgames_txt_and_html_showcase(self) -> None:
        from doomforge.release_pack import (
            capture_dsda_screenshots,
            export_html_showcase,
            generate_idgames_txt,
        )
        from doomforge.themes import get_all_theme_flats, get_all_theme_textures
        from doomforge.wad import parse_wad_texture_pack, read_wad_directory
        from doomforge.wad_loader import remix_external_wad

        # Always remix a generated DoomForge PWAD
        src_gw = generate_wad(MapConfig(game="doom2", size="small", seed=2601))
        rmx = remix_external_wad(
            src_gw.wad_bytes,
            only_slot="MAP01",
            mutator="tyson",
            bundle_skies=True,
            bundle_dehacked=True,
            wad_title="Remix Test",
        )
        self.assertTrue(validate_wad(rmx.wad_bytes, game="doom2").ok)
        _id, lumps = read_wad_directory(rmx.wad_bytes)
        self.assertIn("DEHACKED", dict(lumps))
        self.assertIn(2023, {th.type_id for th in rmx.maps[0].map_data.things})

        # Also remix real freedoom2.wad MAP01 when available
        fd2 = Path("/usr/share/games/doom/freedoom2.wad")
        if fd2.is_file():
            fd_rmx = remix_external_wad(
                fd2,
                only_slot="MAP01",
                mutator="tyson",
                bundle_skies=True,
                bundle_dehacked=True,
            )
            self.assertLess(len(fd_rmx.wad_bytes), 500_000)
            fd_pack = parse_wad_texture_pack(fd2)
            a_tex = set(get_all_theme_textures(include_external=True)) | set(fd_pack["all_textures"])
            a_flats = set(get_all_theme_flats(include_external=True)) | set(fd_pack["all_flats"])
            rep = validate_wad(fd_rmx.wad_bytes, game="doom2", allowed_textures=a_tex, allowed_flats=a_flats)
            self.assertTrue(rep.ok, rep.errors[:5])

        # idgames .txt release sheet & self-contained HTML5 showcase
        hq = generate_wad(PRESETS["Hub Quest Citadel"].copy())
        txt = generate_idgames_txt(hq, wad_filename="citadel.wad")
        for hdr in ("Title", "Filename", "Author", "Map Roster", "Editor(s) used", "Port / Compatibility"):
            self.assertIn(hdr, txt)

        with tempfile.TemporaryDirectory() as td:
            html_path = export_html_showcase(hq, Path(td) / "showcase.html", include_engine_shots=False)
            html = html_path.read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", html)
            self.assertIn("MAP01", html)

            # capture_dsda_screenshots skips UDMF gracefully without raising
            u_gw = generate_wad(PRESETS["GZDoom UDMF Sanctuary"].copy())
            u_wad = Path(td) / "u.wad"
            u_wad.write_bytes(u_gw.wad_bytes)
            shots = capture_dsda_screenshots(u_wad, "doom2", ["MAP01"], Path(td) / "shots", map_format="udmf")
            self.assertEqual(shots, {})

    def test_phase27_prefab_grid_editor_and_fps_cache(self) -> None:
        from doomforge.config import RoomOverride
        from doomforge.fps_view import init_fps_camera, render_fps_rgb
        from doomforge.prefabs import (
            CUSTOM_PREFABS,
            RoomPrefab,
            prefab_from_dict,
            prefab_to_dict,
        )
        from doomforge.validator import verify_walkability

        pname = "_test_grid_prefab_p27"
        pf = RoomPrefab(
            name=pname,
            display_name="Test Grid Arena",
            role="standard",
            min_width_cells=12,
            min_height_cells=12,
            grid_cells={"1,1": "pillar", "6,6": "raised", "3,3": "sunken"},
            grid_things=[{"gx": 2, "gy": 2, "type_id": 2001}, {"gx": 1, "gy": 1, "type_id": 1}],
        ).normalize()
        # Thing 1 (Player Start) must be stripped by normalize()
        self.assertEqual(len(pf.grid_things), 1)
        self.assertEqual(pf.grid_things[0]["type_id"], 2001)

        rt = prefab_from_dict(prefab_to_dict(pf))
        self.assertEqual(rt.grid_cells, pf.grid_cells)
        self.assertEqual(rt.grid_things, pf.grid_things)

        CUSTOM_PREFABS[pname] = rt
        try:
            base = generate_wad(MapConfig(game="doom2", size="small", seed=2701))
            tgt = next(
                (r for r in base.maps[0].map_data.rooms if r.role not in ("start", "exit", "secret", "key_shrine") and r.width_cells >= 12 and r.height_cells >= 12),
                None,
            )
            self.assertIsNotNone(tgt)
            cfg = MapConfig(game="doom2", size="small", seed=2701)
            cfg.set_room_override(0, RoomOverride(room_id=tgt.room_id, prefab_name=pname))
            gw = generate_wad(cfg)
            md = gw.maps[0].map_data
            self.assertTrue(validate_wad(gw.wad_bytes, game="doom2").ok)
            self.assertTrue(verify_walkability(gw.wad_bytes, game="doom2").ok)
            self.assertIn(2001, {th.type_id for th in md.things})

            # Verify _fps_line_cache populates and persists across consecutive renders
            cam = init_fps_camera(md)
            f1 = render_fps_rgb(md, cam, width=160, height=100, textured=True)
            f2 = render_fps_rgb(md, cam, width=160, height=100, textured=True)
            self.assertEqual(len(f1), 160 * 100 * 3)
            self.assertEqual(f1, f2)
            self.assertTrue(hasattr(md, "_fps_line_cache"))
        finally:
            CUSTOM_PREFABS.pop(pname, None)

    def test_phase28_living_architecture_cages_framing_and_vignettes(self) -> None:
        from doomforge.validator import verify_walkability

        # Default config must remain isolated (all Phase 28 counts = 0)
        dres = generate_wad(MapConfig(seed=777))
        ds = dres.maps[0].map_data.stats
        self.assertEqual(ds.key_door_frames, 0)
        self.assertEqual(ds.monster_cages, 0)
        self.assertEqual(ds.wall_details, 0)
        self.assertEqual(ds.vignettes, 0)

        # Romero's Sanctuary enables living architecture on both Doom II and Doom I
        for game in ("doom2", "doom1"):
            cfg = PRESETS["Romero's Sanctuary"].copy()
            cfg.game = game
            gw = generate_wad(cfg)
            md = gw.maps[0].map_data
            st = md.stats
            rep = validate_wad(gw.wad_bytes, game=game)
            wrep = verify_walkability(gw.wad_bytes, game=game)
            self.assertTrue(rep.ok, f"{game}: {rep.errors}")
            self.assertTrue(wrep.ok, f"{game}: {wrep.summary()}")
            self.assertGreaterEqual(st.key_door_frames, 1)
            self.assertGreaterEqual(st.monster_cages, 1)
            self.assertGreaterEqual(st.wall_details, 1)
            self.assertGreaterEqual(st.vignettes, 1)
            self.assertIn("KDF:", st.summary_text())
            self.assertIn("Cage:", st.summary_text())
            self.assertIn("Vig:", st.summary_text())

    def test_phase29_vanilla_teleport_waves_uv_max_and_share_codes(self) -> None:
        from doomforge.config import decode_share_code, encode_share_code
        from doomforge.validator import verify_walkability

        # Default config keeps teleport_waves isolated
        dres = generate_wad(MapConfig(seed=777))
        self.assertEqual(dres.maps[0].map_data.stats.teleport_waves, 0)

        cfg = PRESETS["Romero's Sanctuary"].copy()
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        self.assertGreaterEqual(md.stats.teleport_waves, 1)
        self.assertGreaterEqual(len(md.teleport_wave_links), 1)
        self.assertTrue(validate_wad(gw.wad_bytes, game=cfg.game).ok)
        wrep = verify_walkability(gw.wad_bytes, game=cfg.game)
        self.assertTrue(wrep.ok, wrep.summary())
        self.assertTrue(wrep.uv_max_ok, wrep.summary())
        self.assertEqual(wrep.monsters_reachable, wrep.monsters_total)
        self.assertEqual(wrep.secrets_reachable, wrep.secrets_total)
        self.assertIn("UV-Max: OK", wrep.summary())

        # Share code round-trips byte-identically
        sc = encode_share_code(cfg)
        self.assertTrue(sc.startswith("DF1-"))
        self.assertLess(len(sc), 2048)
        cfg2 = decode_share_code(sc)
        gw2 = generate_wad(cfg2)
        self.assertEqual(gw.wad_bytes, gw2.wad_bytes)
        with self.assertRaises(ValueError):
            decode_share_code("INVALID-CODE")

    def test_phase30_udmf_water_pools_zmapinfo_combine_wads_and_midi_wav(self) -> None:
        from doomforge.packaging import generate_doom_midi, render_midi_preview_wav
        from doomforge.validator import verify_walkability
        from doomforge.wad_loader import combine_wads, load_external_wad

        ucfg = MapConfig(seed=3001, map_format="udmf", include_udmf_water_pools=True, include_udmf_3d_floors=True)
        ures = generate_wad(ucfg)
        self.assertTrue(validate_wad(ures.wad_bytes, game="doom2", map_format="udmf").ok)
        uwalk = verify_walkability(ures.wad_bytes, game="doom2")
        self.assertTrue(uwalk.ok, uwalk.summary())
        self.assertTrue(uwalk.uv_max_ok, uwalk.summary())
        self.assertGreaterEqual(ures.maps[0].map_data.stats.udmf_water_pools, 1)
        self.assertIn(b"ZMAPINFO", ures.wad_bytes)
        self.assertIn(b"arg1 = 2;", ures.wad_bytes)

        with tempfile.TemporaryDirectory() as td:
            up = Path(td) / "u_water.wad"
            up.write_bytes(ures.wad_bytes)
            uload = load_external_wad(up)
            self.assertTrue(
                any(f.get("is_water") or int(f.get("floor_type", 1)) == 2 for f in uload.maps[0].map_data.udmf_3d_floors)
            )

            # Combine two PWADs into one valid multi-map megawad
            p1 = Path(td) / "m1.wad"
            p2 = Path(td) / "m2.wad"
            po = Path(td) / "mega.wad"
            p1.write_bytes(generate_wad(MapConfig(seed=101)).wad_bytes)
            p2.write_bytes(generate_wad(MapConfig(seed=202)).wad_bytes)
            combined = combine_wads([p1, p2], wad_title="Test Megawad")
            po.write_bytes(combined.wad_bytes)
            self.assertEqual([m.map_data.slot for m in combined.maps], ["MAP01", "MAP02"])
            self.assertTrue(validate_wad(combined.wad_bytes, game="doom2").ok)
            self.assertTrue(verify_walkability(combined.wad_bytes, game="doom2").ok)

        # Gothic MIDI + WAV PCM synthesizer
        midi = generate_doom_midi(seed=42, style="gothic")
        self.assertTrue(midi.startswith(b"MThd"))
        wav = render_midi_preview_wav(midi, duration_sec=1.0)
        self.assertEqual(wav[:4], b"RIFF")
        self.assertEqual(wav[8:12], b"WAVE")
        self.assertGreater(len(wav), 10000)

    def test_phase31_prefab_thing_painter_fps_doors_noclip_and_parallel_seeds(self) -> None:
        from doomforge.fps_view import init_fps_camera, render_fps_rgb, step_fps_camera, toggle_fps_door_in_front
        from doomforge.seed_browser import evaluate_seed_candidates

        # FPS door toggle + noclip fly movement
        cfg = PRESETS["Romero's Sanctuary"].copy()
        gw = generate_wad(cfg)
        md = gw.maps[0].map_data
        cam = init_fps_camera(md)
        cam.noclip = True
        x0, y0, z0 = cam.x, cam.y, cam.z
        step_fps_camera(md, cam, forward=256.0, z_delta=48.0)
        self.assertAlmostEqual(cam.z, z0 + 48.0, delta=0.5)
        self.assertGreater(((cam.x - x0) ** 2 + (cam.y - y0) ** 2) ** 0.5, 200.0)

        # Find a door sector and position camera facing its midpoint to toggle it
        door_ld = next(
            (ld for ld in md.linedefs if md.sectors[md.sidedefs[ld.front_side].sector_id].role == "door"),
            None,
        )
        if door_ld is not None:
            v1, v2 = md.vertices[door_ld.v1], md.vertices[door_ld.v2]
            cam2 = init_fps_camera(md, pos=((v1.x + v2.x) * 0.5 - 48.0, (v1.y + v2.y) * 0.5), angle_deg=0.0)
            toggled = toggle_fps_door_in_front(md, cam2, max_dist=180.0)
            self.assertIsNotNone(toggled)
            self.assertIn(toggled, cam2.open_doors)
            rgb = render_fps_rgb(md, cam2, width=160, height=100, textured=False)
            self.assertEqual(len(rgb), 160 * 100 * 3)
            toggle_fps_door_in_front(md, cam2, max_dist=180.0)
            self.assertNotIn(toggled, cam2.open_doors)

        # Parallel ProcessPoolExecutor seed evaluation matches sequential ranking
        base_cfg = MapConfig(size="tiny", game="doom2")
        seeds = [11, 22, 33, 44]
        res_seq = evaluate_seed_candidates(base_cfg, seeds, workers=1)
        res_par = evaluate_seed_candidates(base_cfg, seeds, workers=2)
        self.assertEqual([r["seed"] for r in res_seq], [r["seed"] for r in res_par])
        self.assertEqual([r["score"] for r in res_seq], [r["score"] for r in res_par])


if __name__ == "__main__":
    unittest.main()
