"""GUI smoke test exercising presets, tabs, toggles, PNG/WAD export, and optional window screenshot."""

from __future__ import annotations

import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

from doomforge.gui import DoomForgeApp


class TestGuiSmoke(unittest.TestCase):
    def _pump_until_ready(self, root: tk.Tk, app: DoomForgeApp, timeout: float = 15.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            root.update()
            if not app._generating and app.current_wad is not None:
                return
            time.sleep(0.03)
        self.fail("Timed out waiting for background map generation.")

    def test_gui_lifecycle_and_export(self) -> None:
        if not os.environ.get("DISPLAY"):
            self.skipTest("DISPLAY not set (run under xvfb-run).")
        root = tk.Tk()
        try:
            app = DoomForgeApp(root, auto_generate=True)
            self._pump_until_ready(root, app)
            self.assertIsNotNone(app.current_report)
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            # Switch preset and regenerate
            app.preset_var.set("Hell on Earth")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.config.theme, "hell")
            self.assertTrue(app.current_report.ok)

            # Exercise all 5 tabs and layer toggles
            for i in range(5):
                app.notebook.select(i)
                root.update()
            app.notebook.select(0)
            app._layer_vars["bsp"].set(True)
            app._layer_vars["grid"].set(True)
            app._redraw_map()
            root.update()

            # Phase 8: verify Overlays menu, live Map Overview card, HoverTooltip show/hide, and zero binding leak
            self.assertIn("Rooms:", app._overview_var.get())
            self.assertIn("direct /", app._overview_var.get())
            self.assertIn("Diag:", app._overview_var.get())
            self.assertIn("SatTP:", app._overview_var.get())
            self.assertTrue(hasattr(app, "_overlays_menu"))
            self.assertGreaterEqual(app._overlays_menu.index("end"), 11)
            app._overlays_menu.invoke(12)  # Show All
            self.assertTrue(all(v.get() for v in app._layer_vars.values()))
            app._overlays_menu.invoke(13)  # Clean View
            self.assertTrue(app._layer_vars["sectors"].get())
            self.assertFalse(app._layer_vars["bsp"].get())
            app._layer_vars["monsters"].set(True)
            app._layer_vars["items"].set(True)
            app._layer_vars["mechanics"].set(True)
            app._layer_vars["secrets"].set(True)
            app._redraw_map()

            from doomforge.tooltips import HoverTooltip

            tip = HoverTooltip(app.gen_btn, "Sample tooltip body", title="Generate", delay_ms=10)
            def _count_toplevels(parent: tk.Misc = root) -> int:
                total = 0
                for w in parent.winfo_children():
                    if isinstance(w, tk.Toplevel):
                        total += 1
                    total += _count_toplevels(w)
                return total

            base_tops = _count_toplevels()
            tip.show()
            root.update()
            self.assertEqual(_count_toplevels(), base_tops + 1)
            tip.hide()
            root.update()
            self.assertEqual(_count_toplevels(), base_tops)

            # Verify attach_notebook_tooltips reuses bindings (no leak across repeated simulated hovers)
            before_motion = app.notebook.bind("<Motion>")
            for _ in range(10):
                app.notebook.event_generate("<Motion>", x=30, y=10)
                root.update()
            app.notebook.event_generate("<Leave>")
            root.update()
            self.assertEqual(app.notebook.bind("<Motion>"), before_motion)

            # Phase 8/12: verify header and 3-row viewport toolbar fit at 1200x720 min-width
            root.geometry("1200x720")
            root.update_idletasks()
            root.update()
            for bar in (app._vbar_top, app._vbar_diag, app._vbar_edit):
                bw = bar.winfo_width()
                self.assertGreater(bw, 400)
                for child in bar.winfo_children():
                    if not child.winfo_ismapped():
                        continue
                    self.assertLessEqual(
                        child.winfo_x() + child.winfo_width(),
                        bw + 4,
                        f"Toolbar widget clipped at 1200x720: {child} right={child.winfo_x() + child.winfo_width()} > {bw}",
                    )
            root.geometry("1440x860")
            root.update_idletasks()
            root.update()

            # Phase 3: select an editable room, tweak archetype & theme, pin it, re-roll unpinned
            from doomforge.config import PROTECTED_ROOM_ROLES, compatible_roles_for_room
            from doomforge.theme_editor import ThemeEditorDialog

            md = app.current_wad.maps[0].map_data
            editable = [rm for rm in md.rooms if rm.role not in PROTECTED_ROOM_ROLES]
            self.assertTrue(editable)
            target = editable[0]
            app.select_room(target.room_id)
            root.update()

            compat = compatible_roles_for_room(target.width_cells, target.height_cells)
            new_role = compat[-1]
            app._insp_role_var.set(new_role)
            app._apply_inspector_override(field="role")
            self._pump_until_ready(root, app)
            app._insp_pin_var.set(True)
            app._on_inspector_pin_toggle()
            app._on_reroll_unpinned()
            self._pump_until_ready(root, app)

            # Confirm pinned room persisted across re-roll
            pinned_after = app._room_by_id(target.room_id)
            self.assertIsNotNone(pinned_after)
            self.assertTrue(pinned_after.pinned)
            self.assertEqual(pinned_after.role, new_role)

            # Enable Flow + Mechanics overlays and redraw
            app._layer_vars["flow"].set(True)
            app._layer_vars["mechanics"].set(True)
            app._redraw_map()
            root.update()

            # Instantiate and cleanly close ThemeEditorDialog using a temporary themes file
            with tempfile.TemporaryDirectory() as tmp:
                dlg = ThemeEditorDialog(
                    root,
                    initial_theme="techbase",
                    themes_path=Path(tmp) / "custom_themes.json",
                    ui_font=app.ui_font,
                    mono_font=app.mono_font,
                )
                root.update()
                dlg.destroy()

            # Phase 4: select corridor, override door mode & elevation mech, test Iso 3D view & dialogs
            from doomforge.campaign_editor import CampaignEditorDialog
            from doomforge.prefab_library import PrefabLibraryDialog

            md = app.current_wad.maps[0].map_data
            self.assertTrue(md.corridor_meta)
            cm = md.corridor_meta[0]
            app.select_corridor(cm["edge_key"])
            root.update()
            app._corr_door_var.set("door")
            app._apply_corridor_override("door_mode")
            self._pump_until_ready(root, app)
            app._corr_lift_var.set("force_lift")
            app._apply_corridor_override("lift_mode")
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            # Optional 2D screenshot showing Corridor Inspector
            shot_2d = os.environ.get("DOOMFORGE_GUI_SHOT_2D")
            if shot_2d:
                app._layer_vars["bsp"].set(False)
                app._layer_vars["grid"].set(True)
                app._layer_vars["mechanics"].set(True)
                app._layer_vars["flow"].set(True)
                app.notebook.select(1)
                app.select_corridor(cm["edge_key"])
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_2d}' && scrot -o -u '{shot_2d}' 2>/dev/null || scrot -o '{shot_2d}'")

            # Switch to Iso 3D, rotate +45 deg, export Iso PNG
            app.set_view_mode("iso")
            start_angle = app._iso_angle
            app._rotate_iso(45.0)
            self.assertAlmostEqual(app._iso_angle, (start_angle + 45.0) % 360.0)
            root.update()

            with tempfile.TemporaryDirectory() as tmp:
                iso_png = Path(tmp) / "iso_preview.png"
                app.render_map_png(iso_png, width=800, height=600)
                self.assertTrue(iso_png.is_file())
                self.assertGreater(iso_png.stat().st_size, 1000)

                camp_dlg = CampaignEditorDialog(
                    root,
                    app.config,
                    ui_font=app.ui_font,
                    mono_font=app.mono_font,
                )
                root.update()
                camp_dlg.destroy()

                pf_dlg = PrefabLibraryDialog(
                    root,
                    enabled_prefabs=app.config.enabled_prefabs,
                    selected_room=target,
                    prefabs_path=Path(tmp) / "custom_prefabs.json",
                    ui_font=app.ui_font,
                    mono_font=app.mono_font,
                )
                root.update()
                pf_dlg.destroy()

            # Optional Iso 3D screenshot capture
            shot_iso = os.environ.get("DOOMFORGE_GUI_SHOT_ISO")
            if shot_iso:
                app._layer_vars["flow"].set(True)
                app._layer_vars["mechanics"].set(True)
                app.select_room(target.room_id)
                app._iso_angle = 35.0
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_iso}' && scrot -o -u '{shot_iso}' 2>/dev/null || scrot -o '{shot_iso}'")

            # Back to 2D for standard PNG/WAD export assertions
            app.set_view_mode("2d")
            with tempfile.TemporaryDirectory() as tmp:
                png_out = Path(tmp) / "preview.png"
                app.render_map_png(png_out, width=800, height=600)
                self.assertTrue(png_out.is_file())
                self.assertGreater(png_out.stat().st_size, 1000)

                wad_out = Path(tmp) / "gui_out.wad"
                app.current_wad.save(wad_out)
                self.assertTrue(wad_out.is_file())
                self.assertGreater(wad_out.stat().st_size, 1000)

            # Phase 5: exercise Combat/Resources heatmaps, Sightlines, Chokepoints, and Diagnostics dialog
            from doomforge.diagnostics_dialog import PlayabilityDiagnosticsDialog

            app._heatmap_var.set("Combat")
            app._layer_vars["sightlines"].set(True)
            app._layer_vars["chokepoints"].set(True)
            app._redraw_map()
            root.update()
            self.assertTrue(app._grade_var.get().startswith("Grade "))

            shot_heat = os.environ.get("DOOMFORGE_GUI_SHOT_HEAT")
            if shot_heat:
                app._layer_vars["bsp"].set(False)
                app._layer_vars["grid"].set(True)
                app._layer_vars["mechanics"].set(True)
                app._layer_vars["flow"].set(False)
                app.notebook.select(1)
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_heat}' && scrot -o -u '{shot_heat}' 2>/dev/null || scrot -o '{shot_heat}'")

            app._heatmap_var.set("Resources")
            app._redraw_map()
            root.update()

            jumped: list[tuple[str, object]] = []
            diag_dlg = PlayabilityDiagnosticsDialog(
                root,
                app.current_wad.maps[0].map_data,
                on_jump=lambda k, ident: (jumped.append((k, ident)), app._on_diagnostics_jump(k, ident)),
                ui_font=app.ui_font,
                mono_font=app.mono_font,
            )
            root.update()
            hs_items = diag_dlg._hs_tree.get_children()
            if hs_items:
                diag_dlg._hs_tree.selection_set(hs_items[0])
                diag_dlg._on_jump_clicked()
                self.assertTrue(jumped)
            shot_diag = os.environ.get("DOOMFORGE_GUI_SHOT_DIAG")
            if shot_diag:
                diag_dlg.lift()
                diag_dlg.focus_force()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_diag}' && scrot -o -u '{shot_diag}' 2>/dev/null || scrot -o '{shot_diag}'")
            diag_dlg.destroy()

            # Iso 3D Combat heatmap check
            app._heatmap_var.set("Combat")
            app.set_view_mode("iso")
            app.fit_view()
            root.update()
            shot_iso_heat = os.environ.get("DOOMFORGE_GUI_SHOT_ISO_HEAT")
            if shot_iso_heat:
                app._iso_angle = 35.0
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_iso_heat}' && scrot -o -u '{shot_iso_heat}' 2>/dev/null || scrot -o '{shot_iso_heat}'")

            app._heatmap_var.set("Off")
            app._layer_vars["sightlines"].set(False)
            app._layer_vars["chokepoints"].set(False)
            app.set_view_mode("2d")

            # Phase 6: Undo/Redo, Auto-Fix Balance, Batch Seed Browser, and Map Sheet export
            from doomforge.seed_browser import SeedBrowserDialog, evaluate_seed_candidates

            prev_seed = app.seed_str_var.get()
            app._on_random_seed()
            self._pump_until_ready(root, app)
            new_seed = app.seed_str_var.get()
            self.assertTrue(app._undo_stack)
            self.assertTrue(app.undo())
            self._pump_until_ready(root, app)
            self.assertEqual(app.seed_str_var.get(), prev_seed)
            self.assertTrue(app.redo())
            self._pump_until_ready(root, app)
            self.assertEqual(app.seed_str_var.get(), new_seed)

            # Auto-Fix Balance smoke check (never raises)
            app._on_autofix_balance()
            self._pump_until_ready(root, app)

            # Map Sheet export check
            with tempfile.TemporaryDirectory() as tmp:
                sheet_out = Path(tmp) / "map_sheet.png"
                app._heatmap_var.set("Combat")
                app._layer_vars["flow"].set(True)
                app.export_map_sheet(sheet_out)
                self.assertTrue(sheet_out.is_file())
                self.assertGreater(sheet_out.stat().st_size, 20_000)
                shot_sheet = os.environ.get("DOOMFORGE_GUI_SHOT_SHEET")
                if shot_sheet:
                    Path(shot_sheet).write_bytes(sheet_out.read_bytes())
                app._heatmap_var.set("Off")
                app._layer_vars["flow"].set(False)

            # Seed Browser dialog check (deterministic 3-seed batch, no background hang)
            seed_dlg = SeedBrowserDialog(
                root,
                app._read_config_from_vars(),
                on_select_seed=app._on_seed_browser_pick,
                auto_roll=False,
                ui_font=app.ui_font,
                mono_font=app.mono_font,
            )
            ranked = evaluate_seed_candidates(
                app._read_config_from_vars(),
                [101, 202, 303],
            )
            seed_dlg.populate_results(ranked)
            seed_dlg._status_var.set(f"Ranked {len(ranked)} candidate seed(s)")
            root.update_idletasks()
            root.update()
            shot_seeds = os.environ.get("DOOMFORGE_GUI_SHOT_SEEDS")
            if shot_seeds:
                seed_dlg.lift()
                seed_dlg.focus_force()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_seeds}' && scrot -o -u '{shot_seeds}' 2>/dev/null || scrot -o '{shot_seeds}'")
            seed_dlg._on_load_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.seed_str_var.get(), str(ranked[0]["seed"]))

            # Phase 9 smoke check: load new curated preset & switch to cross_bridge_fortress layout
            app.preset_var.set("Grand Courtyard")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app._vars["layout"].get(), "grand_courtyard")
            self.assertTrue(any(r.role == "grand_plaza" for r in app.current_wad.maps[0].map_data.rooms))

            app._vars["layout"].set("cross_bridge_fortress")
            app.trigger_generate(immediate=True)
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.layout, "cross_bridge_fortress")
            self.assertTrue(any(r.role == "cross_bridge_hall" for r in app.current_wad.maps[0].map_data.rooms))

            # Phase 12-13 smoke checks: Blueprint Edit Mode, DM/Co-op presets, PWAD texture pack import
            app.set_edit_mode("move")
            self.assertEqual(app._edit_mode_var.get(), "move")
            md_bp = app.current_wad.maps[0].map_data
            ed_rms = [r for r in md_bp.rooms if r.role not in ("start", "exit", "secret", "key_shrine")]
            self.assertGreaterEqual(len(ed_rms), 2)
            self.assertTrue(app.move_room_to(ed_rms[0].room_id, ed_rms[0].gx0 + 2, ed_rms[0].gy0))
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            max_gx = max(r.gx1 for r in app.current_wad.maps[0].map_data.rooms)
            min_gy = min(r.gy0 for r in app.current_wad.maps[0].map_data.rooms)
            new_rid = app.add_custom_room_at(max_gx + 8, min_gy, width_cells=12, height_cells=12)
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok, app.current_report.errors)
            self.assertIsNotNone(app._room_by_id(new_rid))

            app.set_edit_mode("link")
            ed2 = [r for r in app.current_wad.maps[0].map_data.rooms if r.role not in ("start", "exit", "secret") and r.room_id != new_rid]
            app.toggle_room_link(ed2[0].room_id, new_rid)
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            self.assertTrue(app.delete_room_by_id(new_rid))
            self._pump_until_ready(root, app)
            self.assertIsNone(app._room_by_id(new_rid))

            app.reset_blueprint_edits()
            self._pump_until_ready(root, app)
            app.set_edit_mode("select")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            # Deathmatch Arena & Co-op Assault presets
            app.preset_var.set("Deathmatch Arena")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.game_mode, "deathmatch")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            app.preset_var.set("Co-op Assault")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.game_mode, "coop")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            # ThemeEditorDialog.import_texture_pack + _on_autofill_pack using temp themes path
            import struct
            from doomforge.wad import serialize_pwad
            from doomforge.themes import delete_custom_theme

            pnames = struct.pack("<I", 1) + b"PATCH1\x00\x00"
            tex_hdr = struct.pack("<8sIhhIH", b"GUIPACK1", 0, 128, 128, 0, 1)
            tex_patch = struct.pack("<hhHhh", 0, 0, 0, 1, 0)
            tex1 = struct.pack("<Ii", 1, 8) + tex_hdr + tex_patch
            synth_wad = serialize_pwad([], extra_lumps=[
                ("PNAMES", pnames),
                ("TEXTURE1", tex1),
                ("FF_START", b""),
                ("GUIFLAT1", bytes([7]) * 4096),
                ("FF_END", b""),
            ])
            with tempfile.TemporaryDirectory() as tmp:
                dlg = ThemeEditorDialog(
                    root,
                    initial_theme="techbase",
                    themes_path=Path(tmp) / "custom_themes.json",
                    ui_font=app.ui_font,
                    mono_font=app.mono_font,
                )
                try:
                    res = dlg.import_texture_pack(synth_wad, source_name="guitest.wad")
                    self.assertIn("GUIPACK1", res["all_textures"])
                    self.assertIn("GUIFLAT1", res["all_flats"])
                    self.assertTrue(dlg._on_autofill_pack())
                    self.assertEqual(dlg._vars["wall_primary"].get(), "GUIPACK1")
                    self.assertEqual(dlg._vars["floor_primary"].get(), "GUIFLAT1")
                    td_col = dlg._collect_theme_def()
                    self.assertIn("GUIPACK1", td_col.external_textures)
                    self.assertIn("GUIFLAT1", td_col.external_flats)
                    delete_custom_theme(td_col.name)
                finally:
                    dlg.destroy()

            # Phase 14-18 GUI checks: Boom/MBF21 presets, packaging toggles, Verify Walkability,
            # Blueprint resize/copy/paste/thing place & delete, FPS mode + PNG export, and 1200x720 toolbar fit
            app.preset_var.set("Boom Sci-Fi Complex")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.map_format, "boom")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            wrep = app._on_verify_walkability()
            self.assertIsNotNone(wrep)
            self.assertTrue(wrep.ok, wrep.summary())
            self.assertIn("WALKABLE", app._walkability_var.get())

            app.preset_var.set("MBF21 Citadel")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.map_format, "mbf21")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            # Packaging toggles
            app._vars["bundle_title_graphics"].set(True)
            app._vars["bundle_music"].set(True)
            app.trigger_generate(immediate=True)
            self._pump_until_ready(root, app)
            from doomforge.wad import read_wad_directory
            _id, p_lumps = read_wad_directory(app.current_wad.wad_bytes)
            p_names = {nm for nm, _d in p_lumps}
            self.assertIn("TITLEPIC", p_names)
            self.assertIn("INTERPIC", p_names)
            self.assertIn("CWILV00", p_names)
            self.assertIn("D_RUNNIN", p_names)

            # Phase 14: Resize, Copy/Paste, Thing Brush place/move/delete
            app.set_edit_mode("resize")
            ed_rm = next(r for r in app.current_wad.maps[0].map_data.rooms if r.role not in ("start", "exit", "secret"))
            rw_new = 18 if ed_rm.width_cells != 18 else 14
            self.assertTrue(app.resize_room_to(ed_rm.room_id, rw_new, ed_rm.height_cells))
            self._pump_until_ready(root, app)
            self.assertEqual(app._room_by_id(ed_rm.room_id).width_cells, rw_new)

            self.assertTrue(app.copy_room_by_id(ed_rm.room_id))
            pasted_id = app.paste_room_at()
            self._pump_until_ready(root, app)
            self.assertIsNotNone(pasted_id)
            self.assertIsNotNone(app._room_by_id(pasted_id))

            app.set_edit_mode("thing")
            ct_ent = app.place_custom_thing_at(ed_rm.cx, ed_rm.cy, type_id=82)
            self._pump_until_ready(root, app)
            self.assertIsNotNone(ct_ent)
            self.assertTrue(app.move_custom_thing_to(ct_ent["id"], ed_rm.cx + 16, ed_rm.cy))
            self._pump_until_ready(root, app)
            self.assertTrue(any(t.type_id == 82 for t in app.current_wad.maps[0].map_data.things))
            non_prot = next((t for t in app.current_wad.maps[0].map_data.things if t.type_id in (3004, 9, 3001)), None)
            if non_prot is not None:
                self.assertTrue(app.delete_thing_at(non_prot.x, non_prot.y, non_prot.type_id))
                self._pump_until_ready(root, app)

            # Phase 16: FPS view mode + keyboard step + PNG export
            app.set_view_mode("fps")
            root.update_idletasks()
            root.update()
            self.assertEqual(app._view_mode, "fps")
            self.assertIsNotNone(app._fps_cam)
            app._on_viewport_key("w")
            app._on_viewport_key("e")
            with tempfile.TemporaryDirectory() as tmp_fps:
                fps_out = Path(tmp_fps) / "fps_test.png"
                app.render_map_png(fps_out, width=640, height=400)
                self.assertTrue(fps_out.is_file())
                self.assertGreater(fps_out.stat().st_size, 1500)
            app.set_view_mode("2d")

            # Phase 19-23 GUI checks: UDMF preset, mutator, packaging vars, textured FPS & external WAD inspector
            app.preset_var.set("GZDoom UDMF Sanctuary")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.current_wad.maps[0].map_data.map_format, "udmf")
            self.assertTrue(app.current_report.ok, app.current_report.errors)

            app.preset_var.set("Tyson Brawl")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app._vars["mutator"].get(), "tyson")
            self.assertIn("bundle_skies", app._vars)
            self.assertIn("bundle_dehacked", app._vars)

            # Inspect external IWAD (freedoom2.wad MAP01) if present
            if Path("/usr/share/games/doom/freedoom2.wad").is_file():
                insp_gw = app.inspect_external_wad("/usr/share/games/doom/freedoom2.wad", only_slot="MAP01")
                self.assertEqual(app.badge_var.get(), "INSPECTED")
                self.assertEqual(len(insp_gw.maps), 1)
                app.set_view_mode("fps")
                app._fps_textured = True
                root.update_idletasks()
                root.update()
                with tempfile.TemporaryDirectory() as tmp_tex:
                    tfps_out = Path(tmp_tex) / "fps_tex.png"
                    app.render_map_png(tfps_out, width=320, height=200)
                    self.assertTrue(tfps_out.is_file())
                    self.assertGreater(tfps_out.stat().st_size, 1500)
                app.set_view_mode("2d")

            # Verify all 3 viewport toolbar rows fit without clipping at minsize 1200x720
            root.geometry("1200x720")
            root.update_idletasks()
            root.update()
            for bar_name in ("_vbar_top", "_vbar_edit"):
                bar = getattr(app, bar_name)
                bw = bar.winfo_width()
                req_sum = sum(ch.winfo_reqwidth() for ch in bar.winfo_children() if ch.winfo_ismapped())
                self.assertLessEqual(
                    req_sum, bw + 4,
                    f"{bar_name} overflows at 1200x720: req_sum={req_sum} > width={bw}",
                )

            # Phase 8 screenshot hooks (World tab w/ Overview Card, Architecture tab, Live Hover Tooltip)
            shot_world = os.environ.get("DOOMFORGE_GUI_SHOT_WORLD")
            if shot_world:
                app.select_room(None)
                app.notebook.select(0)
                app._layer_vars["flow"].set(False)
                app._layer_vars["mechanics"].set(True)
                app._heatmap_var.set("Off")
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_world}' && scrot -o '{shot_world}'")

            shot_arch = os.environ.get("DOOMFORGE_GUI_SHOT_ARCH")
            if shot_arch:
                app.notebook.select(1)
                app._layer_vars["flow"].set(True)
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_arch}' && scrot -o '{shot_arch}'")

            shot_tip = os.environ.get("DOOMFORGE_GUI_SHOT_TOOLTIP")
            if shot_tip:
                app.notebook.select(1)
                app._layer_vars["flow"].set(False)
                app.fit_view()
                root.update_idletasks()
                root.update()
                gen_tips = getattr(app.gen_btn, "_df_tooltips", [])
                if gen_tips:
                    gen_tips[0]._last_x = app.gen_btn.winfo_rootx() + 10
                    gen_tips[0]._last_y = app.gen_btn.winfo_rooty() + app.gen_btn.winfo_height()
                    gen_tips[0].show()
                    root.update_idletasks()
                    root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_tip}' && scrot -o '{shot_tip}'")
                if gen_tips:
                    gen_tips[0].hide()

            # Optional legacy screenshot capture
            shot_path = os.environ.get("DOOMFORGE_GUI_SCREENSHOT")
            if shot_path:
                app._layer_vars["bsp"].set(False)
                app._layer_vars["grid"].set(True)
                app._layer_vars["mechanics"].set(True)
                app._layer_vars["flow"].set(True)
                app.notebook.select(1)
                app.select_room(target.room_id)
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"rm -f '{shot_path}' && scrot -o -u '{shot_path}' 2>/dev/null || scrot -o '{shot_path}'")

            # Phase 24-27 GUI smoke checks
            app.preset_var.set("Hub Quest Citadel")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertIsNotNone(app.current_report)
            self.assertTrue(app.current_report.ok, app.current_report.errors)
            hq_st = app.current_wad.maps[0].map_data.stats
            self.assertGreaterEqual(hq_st.oneway_dropoffs, 1)
            self.assertGreaterEqual(hq_st.multi_switch_puzzles, 1)

            # Campaign Filmstrip auto-shows on 3-map campaign and hides on 1-map WAD
            app._vars["map_count"].set("3")
            app._vars["size"].set("tiny")
            app.trigger_generate(immediate=True)
            self._pump_until_ready(root, app)
            self.assertTrue(app._filmstrip_visible)
            self.assertTrue(app._filmstrip_frame.winfo_ismapped())
            if len(app._filmstrip_boxes) >= 2:
                fx0, fx1, _mi = app._filmstrip_boxes[1]
                class _Evt:
                    x = (fx0 + fx1) // 2
                app._on_filmstrip_click(_Evt())
                root.update_idletasks()
                self.assertEqual(app.active_map_index, 1)

            app._vars["map_count"].set("1")
            app.trigger_generate(immediate=True)
            self._pump_until_ready(root, app)
            self.assertFalse(app._filmstrip_visible)
            self.assertFalse(app._filmstrip_frame.winfo_ismapped())

            # PrefabLibraryDialog 8x8 Visual Grid Painter smoke test (isolated temp JSON)
            from doomforge.prefab_library import PrefabLibraryDialog
            from doomforge.prefabs import CUSTOM_PREFABS
            before_cp = set(CUSTOM_PREFABS.keys())
            with tempfile.TemporaryDirectory() as ptd:
                dlg = PrefabLibraryDialog(root, prefabs_path=Path(ptd) / "prefabs.json")
                try:
                    root.update_idletasks()
                    root.update()
                    dlg._on_clone()
                    dlg.paint_grid_cell(1, 1, "pillar")
                    self.assertTrue(dlg._on_save_prefab())
                    self.assertTrue((Path(ptd) / "prefabs.json").is_file())
                finally:
                    dlg.destroy()
                    for k in list(CUSTOM_PREFABS.keys()):
                        if k not in before_cp:
                            CUSTOM_PREFABS.pop(k, None)

            # FPS H key toggles HUD status bar cleanly
            app.set_view_mode("fps")
            root.update_idletasks()
            root.update()
            hud_before = bool(app._fps_hud_var.get())
            app._on_viewport_key("h")
            self.assertEqual(bool(app._fps_hud_var.get()), not hud_before)
            app._on_viewport_key("h")
            self.assertEqual(bool(app._fps_hud_var.get()), hud_before)
            app.set_view_mode("2d")

            # Remix currently loaded WAD
            app.remix_current_wad()
            root.update_idletasks()
            self.assertIsNotNone(app.current_report)
            self.assertTrue(app.current_report.ok, app.current_report.errors)
            self.assertIn("Remixed", app.status_var.get())

            # Phase 28-31 GUI smoke checks
            app.preset_var.set("Romero's Sanctuary")
            app._on_preset_selected()
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok, app.current_report.errors)
            rst = app.current_wad.maps[0].map_data.stats
            self.assertGreaterEqual(rst.key_door_frames, 1)
            self.assertGreaterEqual(rst.monster_cages, 1)
            self.assertGreaterEqual(rst.teleport_waves, 1)
            wrep = app._on_verify_walkability()
            self.assertTrue(wrep.ok and wrep.uv_max_ok, wrep.summary())
            self.assertIn("UV-Max: OK", app._walkability_var.get())

            # Share code round-trip
            sc = app.get_share_code()
            self.assertTrue(sc.startswith("DF1-"))
            app.apply_share_code(sc)
            self._pump_until_ready(root, app)
            self.assertTrue(app.current_report.ok)

            # Skill tier filter redraw in 2D & Iso
            for sk in ("Easy", "Med", "Hard", "All"):
                app._skill_filter_var.set(sk)
                app._redraw_map()
            app.set_view_mode("iso")
            app._skill_filter_var.set("Easy")
            app._redraw_map()
            app._skill_filter_var.set("All")
            app.set_view_mode("2d")

            # FPS Space (door toggle) & N (fly/noclip) keys
            app.set_view_mode("fps")
            root.update_idletasks()
            app._on_viewport_key("n")
            self.assertTrue(app._fps_cam.noclip)
            app._on_viewport_key("n")
            self.assertFalse(app._fps_cam.noclip)
            app._on_viewport_key("space")
            app.set_view_mode("2d")

            # Combine WAD files into megawad
            with tempfile.TemporaryDirectory() as ctd:
                w1 = Path(ctd) / "a.wad"
                w2 = Path(ctd) / "b.wad"
                w1.write_bytes(app.current_wad.wad_bytes)
                w2.write_bytes(app.current_wad.wad_bytes)
                comb = app.combine_wad_files([w1, w2])
                self.assertEqual(len(comb.maps), 2)
                self.assertTrue(app.current_report.ok)

            # PrefabLibraryDialog Thing Brush painting (isolated temp JSON)
            before_cp2 = set(CUSTOM_PREFABS.keys())
            with tempfile.TemporaryDirectory() as ptd2:
                dlg2 = PrefabLibraryDialog(root, prefabs_path=Path(ptd2) / "prefabs.json")
                try:
                    root.update_idletasks()
                    dlg2._on_clone()
                    dlg2.paint_grid_thing(2, 2, 2001)
                    self.assertTrue(any(gt["type_id"] == 2001 for gt in dlg2._grid_things))
                    dlg2.paint_grid_thing(2, 2, 1)  # Thing 1 blocked
                    self.assertFalse(any(gt["type_id"] == 1 for gt in dlg2._grid_things))
                    self.assertTrue(dlg2._on_save_prefab())
                finally:
                    dlg2.destroy()
                    for k in list(CUSTOM_PREFABS.keys()):
                        if k not in before_cp2:
                            CUSTOM_PREFABS.pop(k, None)

            # CampaignEditorDialog MIDI WAV preview
            from doomforge.campaign_editor import CampaignEditorDialog
            cdlg = CampaignEditorDialog(root, app.config)
            try:
                root.update_idletasks()
                wav_b = cdlg._on_preview_midi()
                self.assertEqual(wav_b[:4], b"RIFF")
                self.assertEqual(wav_b[8:12], b"WAVE")
            finally:
                cdlg.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
