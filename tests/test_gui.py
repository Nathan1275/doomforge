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

            # Exercise all 4 tabs and layer toggles
            for i in range(4):
                app.notebook.select(i)
                root.update()
            app.notebook.select(0)
            app._layer_vars["bsp"].set(True)
            app._layer_vars["grid"].set(True)
            app._redraw_map()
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
                os.system(f"scrot -u '{shot_2d}' 2>/dev/null || scrot '{shot_2d}'")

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
                os.system(f"scrot -u '{shot_iso}' 2>/dev/null || scrot '{shot_iso}'")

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
                os.system(f"scrot -u '{shot_heat}' 2>/dev/null || scrot '{shot_heat}'")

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
                os.system(f"scrot -u '{shot_diag}' 2>/dev/null || scrot '{shot_diag}'")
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
                os.system(f"scrot -u '{shot_iso_heat}' 2>/dev/null || scrot '{shot_iso_heat}'")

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
                os.system(f"scrot -u '{shot_seeds}' 2>/dev/null || scrot '{shot_seeds}'")
            seed_dlg._on_load_selected()
            self._pump_until_ready(root, app)
            self.assertEqual(app.seed_str_var.get(), str(ranked[0]["seed"]))

            shot_p6_toolbar = os.environ.get("DOOMFORGE_GUI_SHOT_P6")
            if shot_p6_toolbar:
                app._heatmap_var.set("Combat")
                app._layer_vars["flow"].set(True)
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"scrot -u '{shot_p6_toolbar}' 2>/dev/null || scrot '{shot_p6_toolbar}'")

            # Optional legacy screenshot capture
            shot_path = os.environ.get("DOOMFORGE_GUI_SCREENSHOT")
            if shot_path:
                app._layer_vars["bsp"].set(False)
                app._layer_vars["grid"].set(True)
                app._layer_vars["mechanics"].set(True)
                app._layer_vars["flow"].set(True)
                app.notebook.select(1)  # Architecture tab
                app.select_room(target.room_id)
                app.fit_view()
                root.update_idletasks()
                root.update()
                time.sleep(0.3)
                os.system(f"scrot -u '{shot_path}' 2>/dev/null || scrot '{shot_path}'")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
