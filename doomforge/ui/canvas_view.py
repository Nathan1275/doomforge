"""2D Blueprint / Iso 3D / Textured FPS 3D canvas rendering & input mixin (Phase 23)."""

from __future__ import annotations
"""DoomForge Desktop GUI — Dark Doom-inspired Tkinter studio with live interactive map preview."""


import copy
import gc
import math
import queue
import random
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from .. import __app_name__, __version__
from ..config import (
    AMMO_BALANCES,
    CORRIDOR_WIDTHS,
    DECORATION_DENSITIES,
    DOOR_FREQUENCIES,
    EDGE_BAR_MODES,
    EDGE_DOOR_MODES,
    EDGE_KEY_LOCKS,
    EDGE_LIFT_MODES,
    EdgeOverride,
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
    PROTECTED_ROOM_ROLES,
    ROOM_DETAILS,
    RoomOverride,
    VERTICALITIES,
    canonical_edge_key,
    compatible_roles_for_room,
    parse_seed,
    random_seed,
)
from ..campaign import CampaignSettings
from ..campaign_editor import CampaignEditorDialog
from ..diagnostics import compute_balance_autofix
from ..diagnostics_dialog import GRADE_COLORS, PlayabilityDiagnosticsDialog
from ..fps_view import FpsCamera, draw_fps_canvas, init_fps_camera, render_fps_png, step_fps_camera, toggle_fps_door_in_front
from ..generator import GeneratedMap, GeneratedWad, generate_wad
from ..iso_view import _shade_hex, draw_iso_canvas, hit_test_iso, render_iso_png, sample_quad_bezier
from ..launcher import (
    detect_iwads,
    detect_source_ports,
    launch_wad,
    load_launcher_settings,
    pick_best_iwad,
    save_launcher_settings,
)
from ..map_data import ML_TWO_SIDED, MTF_EASY, MTF_HARD, MTF_MEDIUM, MapData, RoomMeta, Thing
from ..map_sheet import render_map_sheet_png
from ..prefab_library import PrefabLibraryDialog
from ..seed_browser import SeedBrowserDialog
from ..prefabs import (
    BUILTIN_PREFAB_NAMES,
    CUSTOM_PREFABS,
    compatible_prefabs_for_room,
    get_prefab,
    load_custom_prefabs,
    prefab_from_dict,
    prefab_to_dict,
    register_custom_prefab,
)
from ..theme_editor import ThemeEditorDialog
from ..themes import (
    BUILTIN_THEME_NAMES,
    CUSTOM_THEMES,
    get_theme,
    list_all_theme_names,
    load_custom_themes,
    register_custom_theme,
    theme_from_dict,
    theme_to_dict,
)
from ..things_catalog import THING_DEFS, get_thing_def
from ..tooltips import attach_notebook_tooltips, attach_tooltip
from ..validator import ValidationReport, validate_wad, verify_walkability

# Dark Doom-inspired studio palette
BG_ROOT = "#111318"
BG_HEADER = "#171a22"
BG_PANEL = "#1a1e27"
BG_CARD = "#212632"
BG_CANVAS = "#0b0d12"
FG_PRIMARY = "#edf1f7"
FG_MUTED = "#8e99ad"
ACCENT = "#d94832"
ACCENT_HOVER = "#ef5a42"
GOLD = "#f2b84b"
OK_GREEN = "#2ecc71"
BORDER = "#2c3342"
BTN_DARK = "#262c3a"
BTN_DARK_ACTIVE = "#323a4c"


from ..wad_assets import get_cached_wad_assets


class CanvasViewMixin:
    def _update_view_buttons(self) -> None:
        if not hasattr(self, "_2d_btn"):
            return
        vm = self._view_mode
        self._2d_btn.configure(style="HeaderActive.TButton" if vm == "2d" else "Header.TButton")
        self._iso_btn.configure(style="HeaderActive.TButton" if vm == "iso" else "Header.TButton")
        if hasattr(self, "_fps_btn"):
            self._fps_btn.configure(style="HeaderActive.TButton" if vm == "fps" else "Header.TButton")
        st = "normal" if vm == "iso" else "disabled"
        self._rot_left_btn.configure(state=st)
        self._rot_right_btn.configure(state=st)
        self._cutaway_chk.configure(state=st)


    def set_view_mode(self, mode: str) -> None:
        if mode not in ("2d", "iso", "fps"):
            return
        self._view_mode = mode
        if mode in ("iso", "fps") and self._edit_mode_var.get() != "select":
            self.set_edit_mode("select")
        if mode == "fps":
            gm = self._active_map()
            if gm is not None and self._fps_cam is None:
                self._fps_cam = init_fps_camera(gm.map_data)
            self._update_view_buttons()
            if hasattr(self, "canvas"):
                self.canvas.focus_set()
                self.canvas.configure(cursor="crosshair")
            self._redraw_map()
            return
        self._update_view_buttons()
        self.fit_view()


    def _fps_jump_to_room(self, room_id: int | None) -> None:
        gm = self._active_map()
        rm = self._room_by_id(room_id)
        if gm is None or rm is None:
            return
        self._fps_cam = init_fps_camera(gm.map_data, pos=(rm.cx, rm.cy))
        self.set_view_mode("fps")
        self.status_var.set(f"FPS preview jumped to Room #{rm.room_id} ({rm.name}).")


    def _rotate_iso(self, delta_deg: float) -> None:
        if self._view_mode != "iso":
            return
        self._iso_angle = (self._iso_angle + delta_deg) % 360.0
        self._redraw_map()


    def _on_viewport_key(self, key: str) -> None:
        if self._view_mode == "iso":
            if key == "q":
                self._rotate_iso(-15.0)
            elif key == "e":
                self._rotate_iso(15.0)
            return
        if self._view_mode == "fps":
            gm = self._active_map()
            if gm is None:
                return
            if self._fps_cam is None:
                self._fps_cam = init_fps_camera(gm.map_data)
            if key == "w":
                step_fps_camera(gm.map_data, self._fps_cam, forward=32.0)
            elif key == "s":
                step_fps_camera(gm.map_data, self._fps_cam, forward=-32.0)
            elif key == "a":
                step_fps_camera(gm.map_data, self._fps_cam, strafe=-28.0)
            elif key == "d":
                step_fps_camera(gm.map_data, self._fps_cam, strafe=28.0)
            elif key == "q":
                step_fps_camera(gm.map_data, self._fps_cam, yaw_deg=12.0)
            elif key == "e":
                step_fps_camera(gm.map_data, self._fps_cam, yaw_deg=-12.0)
            elif key == "t":
                self._fps_textured = not bool(getattr(self, "_fps_textured", True))
                self.status_var.set(f"FPS preview rendering: {'Textured (IWAD)' if self._fps_textured else 'Flat theme shaded'}.")
            elif key == "h":
                if hasattr(self, "_fps_hud_var"):
                    self._fps_hud_var.set(not bool(self._fps_hud_var.get()))
                    self.status_var.set(f"FPS HUD bar: {'Shown' if self._fps_hud_var.get() else 'Hidden'}.")
            elif key == "space":
                sid = toggle_fps_door_in_front(gm.map_data, self._fps_cam)
                if sid is not None:
                    state = "opened" if sid in self._fps_cam.open_doors else "closed"
                    self.status_var.set(f"FPS preview: sector #{sid} door {state}.")
                else:
                    self.status_var.set("FPS preview: no door/bar within reach.")
            elif key == "n":
                self._fps_cam.noclip = not bool(self._fps_cam.noclip)
                self.status_var.set(f"FPS preview fly/noclip: {'ON' if self._fps_cam.noclip else 'OFF'}.")
            self._redraw_map()


    def _get_fps_assets(self, map_data: Any) -> Any:
        if not bool(getattr(self, "_fps_textured", True)):
            return None
        try:
            iwad_p = self.iwad_var.get().strip() or None
            extra_b = self.current_wad.wad_bytes if self.current_wad is not None else None
            return get_cached_wad_assets(iwad_p, game=map_data.game, extra_wad_bytes=extra_b)
        except Exception:
            return None


    def _on_wheel_linux(self, evt: Any, direction: int) -> None:
        if self._view_mode == "fps":
            gm = self._active_map()
            if gm is not None:
                if self._fps_cam is None:
                    self._fps_cam = init_fps_camera(gm.map_data)
                step_fps_camera(gm.map_data, self._fps_cam, forward=28.0 * direction)
                self._redraw_map()
            return
        self._zoom_at(evt.x, evt.y, 1.18 if direction > 0 else 1.0 / 1.18)


    def _active_map(self) -> GeneratedMap | None:
        if not self.current_wad or not self.current_wad.maps:
            return None
        return self.current_wad.maps[max(0, min(len(self.current_wad.maps) - 1, self.active_map_index))]


    def _w2s(self, x: float, y: float) -> tuple[float, float]:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        # Doom +Y points UP; Tkinter Canvas +Y points DOWN
        return (cw * 0.5 + (x - self._pan_x) * self._zoom, ch * 0.5 - (y - self._pan_y) * self._zoom)


    def _s2w(self, sx: float, sy: float) -> tuple[float, float]:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        return (self._pan_x + (sx - cw * 0.5) / self._zoom, self._pan_y - (sy - ch * 0.5) / self._zoom)


    def _room_at_world(self, wx: float, wy: float) -> RoomMeta | None:
        gm = self._active_map()
        if not gm:
            return None
        for rm in gm.map_data.rooms:
            if rm.x0 <= wx <= rm.x1 and rm.y0 <= wy <= rm.y1:
                if any(cx0 <= wx <= cx1 and cy0 <= wy <= cy1 for cx0, cy0, cx1, cy1 in rm.cutout_rects):
                    continue
                return rm
        return None


    def _corridor_at_world(self, wx: float, wy: float) -> dict[str, Any] | None:
        gm = self._active_map()
        if not gm:
            return None
        for cm in gm.map_data.corridor_meta:
            for x0, y0, x1, y1 in cm.get("slice_boxes", ()):
                if x0 <= wx <= x1 and y0 <= wy <= y1:
                    return cm
        tol = 16.0
        for cm in gm.map_data.corridor_meta:
            for x0, y0, x1, y1 in cm.get("slice_boxes", ()):
                if (x0 - tol) <= wx <= (x1 + tol) and (y0 - tol) <= wy <= (y1 + tol):
                    return cm
        return None


    def fit_view(self) -> None:
        gm = self._active_map()
        if not gm:
            return
        min_x, min_y, max_x, max_y = gm.map_data.bounds
        cw = max(200, self.canvas.winfo_width() if self.canvas.winfo_width() > 20 else 800)
        ch = max(200, self.canvas.winfo_height() if self.canvas.winfo_height() > 20 else 660)
        if self._view_mode == "iso":
            span = max(512, max_x - min_x, max_y - min_y)
            self._iso_zoom = max(0.04, min((cw - 110) / (span * 1.15), (ch - 140) / (span * 0.72)))
            self._iso_pan_x = 0.0
            self._iso_pan_y = 0.0
            self._redraw_map()
            return
        span_x = max(256, max_x - min_x)
        span_y = max(256, max_y - min_y)
        self._zoom = min((cw - 64) / span_x, (ch - 64) / span_y)
        self._pan_x = (min_x + max_x) * 0.5
        self._pan_y = (min_y + max_y) * 0.5
        self._redraw_map()


    def _hit_custom_thing(self, wx: float, wy: float, tol_px: float = 20.0) -> dict[str, Any] | None:
        bp = self.config.get_blueprint_edits(self.active_map_index)
        tol_w = max(24.0, tol_px / max(0.05, self._zoom))
        best: dict[str, Any] | None = None
        best_d = tol_w * tol_w
        for ct in bp.get("custom_things", ()):
            dx = float(ct["x"]) - wx
            dy = float(ct["y"]) - wy
            d2 = dx * dx + dy * dy
            if d2 <= best_d:
                best_d = d2
                best = ct
        return best


    def _hit_any_thing(self, wx: float, wy: float, tol_px: float = 24.0) -> Thing | None:
        gm = self._active_map()
        if not gm:
            return None
        bx0, by0, bx1, by1 = gm.map_data.bounds
        tol_w = max(20.0, tol_px / max(0.05, self._zoom))
        best: Thing | None = None
        best_d = tol_w * tol_w
        for th in gm.map_data.things:
            if not (bx0 <= th.x <= bx1 and by0 <= th.y <= by1):
                continue
            dx = float(th.x) - wx
            dy = float(th.y) - wy
            d2 = dx * dx + dy * dy
            if d2 <= best_d:
                best_d = d2
                best = th
        return best


    def _on_pan_start(self, evt: Any) -> None:
        if hasattr(self, "canvas"):
            self.canvas.focus_set()
        if self._view_mode == "fps":
            gm = self._active_map()
            if gm is not None and self._fps_cam is None:
                self._fps_cam = init_fps_camera(gm.map_data)
            self._fps_drag_last = (evt.x, evt.y)
            self._drag_origin_px = (evt.x, evt.y)
            return
        if self._view_mode == "iso":
            self._drag_start = (evt.x, evt.y, self._iso_pan_x, self._iso_pan_y)
            self._drag_origin_px = (evt.x, evt.y)
            return
        mode = self._edit_mode_var.get()
        if mode == "move":
            wx, wy = self._s2w(evt.x, evt.y)
            rm = self._room_at_world(wx, wy)
            if rm is not None and rm.role != "secret":
                self._move_drag = {
                    "room_id": rm.room_id,
                    "start_wx": wx,
                    "start_wy": wy,
                    "orig_gx0": rm.gx0,
                    "orig_gy0": rm.gy0,
                    "width_cells": rm.width_cells,
                    "height_cells": rm.height_cells,
                    "new_gx0": rm.gx0,
                    "new_gy0": rm.gy0,
                }
                self._drag_origin_px = (evt.x, evt.y)
                self._drag_start = None
                return
        elif mode == "resize":
            wx, wy = self._s2w(evt.x, evt.y)
            gm = self._active_map()
            target_rm: RoomMeta | None = None
            if gm is not None:
                # Prefer SE corner handle within 20px, else room interior
                for r in gm.map_data.rooms:
                    if r.role == "secret":
                        continue
                    hx, hy = self._w2s(r.x1, r.y0)
                    if math.hypot(evt.x - hx, evt.y - hy) <= 20.0:
                        target_rm = r
                        break
            if target_rm is None:
                cand = self._room_at_world(wx, wy)
                if cand is not None and cand.role != "secret":
                    target_rm = cand
            if target_rm is not None:
                self._resize_drag = {
                    "room_id": target_rm.room_id,
                    "orig_gx0": target_rm.gx0,
                    "orig_gy0": target_rm.gy0,
                    "orig_w": target_rm.width_cells,
                    "orig_h": target_rm.height_cells,
                    "new_w": target_rm.width_cells,
                    "new_h": target_rm.height_cells,
                }
                self._drag_origin_px = (evt.x, evt.y)
                self._drag_start = None
                return
        elif mode == "thing":
            wx, wy = self._s2w(evt.x, evt.y)
            hit_ct = self._hit_custom_thing(wx, wy)
            if hit_ct is not None:
                self._thing_drag = {
                    "id": int(hit_ct["id"]),
                    "orig_x": int(hit_ct["x"]),
                    "orig_y": int(hit_ct["y"]),
                    "new_x": int(hit_ct["x"]),
                    "new_y": int(hit_ct["y"]),
                }
                self._drag_origin_px = (evt.x, evt.y)
                self._drag_start = None
                return
        self._move_drag = None
        self._resize_drag = None
        self._thing_drag = None
        self._drag_start = (evt.x, evt.y, self._pan_x, self._pan_y)
        self._drag_origin_px = (evt.x, evt.y)


    def _on_pan_move(self, evt: Any) -> None:
        if self._view_mode == "fps" and self._fps_drag_last is not None:
            lx, ly = self._fps_drag_last
            dx = evt.x - lx
            dy = evt.y - ly
            self._fps_drag_last = (evt.x, evt.y)
            gm = self._active_map()
            if gm is not None and self._fps_cam is not None:
                step_fps_camera(gm.map_data, self._fps_cam, yaw_deg=-dx * 0.45, pitch_delta=-dy * 0.0025)
                self._redraw_map()
            return
        if self._move_drag is not None and self._view_mode == "2d":
            wx, wy = self._s2w(evt.x, evt.y)
            dx_cells = int(round((wx - self._move_drag["start_wx"]) / 64.0)) * 2
            dy_cells = int(round((wy - self._move_drag["start_wy"]) / 64.0)) * 2
            new_gx0 = self._move_drag["orig_gx0"] + dx_cells
            new_gy0 = self._move_drag["orig_gy0"] + dy_cells
            self._move_drag["new_gx0"] = new_gx0
            self._move_drag["new_gy0"] = new_gy0
            w_cells = self._move_drag["width_cells"]
            h_cells = self._move_drag["height_cells"]
            self.canvas.delete("move_ghost")
            sx0, sy1 = self._w2s(new_gx0 * 32, (new_gy0 + h_cells) * 32)
            sx1, sy0 = self._w2s((new_gx0 + w_cells) * 32, new_gy0 * 32)
            self.canvas.create_rectangle(
                sx0, sy1, sx1, sy0,
                fill="", outline="#ffd43b", width=2.5, dash=(6, 4), tags="move_ghost",
            )
            self.hover_var.set(
                f"Move Room #{self._move_drag['room_id']} → ({new_gx0 * 32}, {new_gy0 * 32})  •  Δ({dx_cells * 32:+d}, {dy_cells * 32:+d})"
            )
            return
        if self._resize_drag is not None and self._view_mode == "2d":
            wx, wy = self._s2w(evt.x, evt.y)
            gx0 = self._resize_drag["orig_gx0"]
            gy0 = self._resize_drag["orig_gy0"]
            orig_h = self._resize_drag["orig_h"]
            top_gy = gy0 + orig_h
            raw_w = int(round((wx / 32.0 - gx0) / 2.0)) * 2
            raw_h = int(round((top_gy - wy / 32.0) / 2.0)) * 2
            nw = max(8, min(30, raw_w))
            nh = max(8, min(30, raw_h))
            self._resize_drag["new_w"] = nw
            self._resize_drag["new_h"] = nh
            self.canvas.delete("move_ghost")
            sx0, sy1 = self._w2s(gx0 * 32, (gy0 + nh) * 32)
            sx1, sy0 = self._w2s((gx0 + nw) * 32, gy0 * 32)
            self.canvas.create_rectangle(
                sx0, sy1, sx1, sy0,
                fill="", outline="#ffd43b", width=2.5, dash=(6, 4), tags="move_ghost",
            )
            self.hover_var.set(
                f"Resize Room #{self._resize_drag['room_id']} → {nw * 32}x{nh * 32}u ({nw}x{nh} cells)"
            )
            return
        if self._thing_drag is not None and self._view_mode == "2d":
            wx, wy = self._s2w(evt.x, evt.y)
            nx = int(round(wx / 16.0)) * 16
            ny = int(round(wy / 16.0)) * 16
            self._thing_drag["new_x"] = nx
            self._thing_drag["new_y"] = ny
            self.canvas.delete("move_ghost")
            sx, sy = self._w2s(nx, ny)
            self.canvas.create_oval(
                sx - 8, sy - 8, sx + 8, sy + 8,
                fill="", outline="#ffd43b", width=2, dash=(4, 2), tags="move_ghost",
            )
            self.hover_var.set(f"Move Custom Thing #{self._thing_drag['id']} → ({nx}, {ny})")
            return
        if not self._drag_start:
            return
        sx, sy, px, py = self._drag_start
        dx = evt.x - sx
        dy = evt.y - sy
        if math.hypot(dx, dy) <= 4.0:
            return
        if self._view_mode == "iso":
            self._iso_pan_x = px - dx / self._iso_zoom
            self._iso_pan_y = py + dy / (self._iso_zoom * 0.52)
        else:
            self._pan_x = px - dx / self._zoom
            self._pan_y = py + dy / self._zoom
        self._redraw_map()


    def _on_canvas_release(self, evt: Any) -> None:
        if self._view_mode == "fps":
            self._fps_drag_last = None
            self._drag_origin_px = None
            return
        if self._move_drag is not None and self._view_mode == "2d":
            mdrag = self._move_drag
            self._move_drag = None
            origin = self._drag_origin_px
            self._drag_origin_px = None
            self.canvas.delete("move_ghost")
            if mdrag["new_gx0"] != mdrag["orig_gx0"] or mdrag["new_gy0"] != mdrag["orig_gy0"]:
                self.move_room_to(mdrag["room_id"], mdrag["new_gx0"], mdrag["new_gy0"])
                return
            if origin is not None and math.hypot(evt.x - origin[0], evt.y - origin[1]) <= 4.0:
                self.select_room(mdrag["room_id"])
            return
        if self._resize_drag is not None and self._view_mode == "2d":
            rdrag = self._resize_drag
            self._resize_drag = None
            origin = self._drag_origin_px
            self._drag_origin_px = None
            self.canvas.delete("move_ghost")
            if rdrag["new_w"] != rdrag["orig_w"] or rdrag["new_h"] != rdrag["orig_h"]:
                self.resize_room_to(rdrag["room_id"], rdrag["new_w"], rdrag["new_h"])
                return
            if origin is not None and math.hypot(evt.x - origin[0], evt.y - origin[1]) <= 4.0:
                self.select_room(rdrag["room_id"])
            return
        if self._thing_drag is not None and self._view_mode == "2d":
            tdrag = self._thing_drag
            self._thing_drag = None
            self._drag_origin_px = None
            self.canvas.delete("move_ghost")
            if tdrag["new_x"] != tdrag["orig_x"] or tdrag["new_y"] != tdrag["orig_y"]:
                self.move_custom_thing_to(tdrag["id"], tdrag["new_x"], tdrag["new_y"])
                return
            return

        origin = self._drag_origin_px
        self._drag_start = None
        self._drag_origin_px = None
        if origin is not None and math.hypot(evt.x - origin[0], evt.y - origin[1]) <= 4.0:
            if self._view_mode == "iso":
                hit = hit_test_iso(self._iso_hit_polys, evt.x, evt.y)
                if hit is None:
                    self.selected_edge_key = None
                    self.select_room(None)
                elif hit[0] == "room":
                    self.select_room(int(hit[1]))
                else:
                    self.select_corridor(str(hit[1]))
                return
            wx, wy = self._s2w(evt.x, evt.y)
            mode = self._edit_mode_var.get()
            rm = self._room_at_world(wx, wy)
            cm = self._corridor_at_world(wx, wy) if rm is None else None
            if mode == "thing":
                if rm is not None:
                    self.place_custom_thing_at(wx, wy)
                else:
                    self.status_var.set("Click inside a room to place the selected Thing.")
                return
            if mode == "add_room":
                if rm is None and cm is None:
                    gx0 = int(round((wx - 12 * 16) / 64.0)) * 2
                    gy0 = int(round((wy - 12 * 16) / 64.0)) * 2
                    self.add_custom_room_at(gx0, gy0, width_cells=12, height_cells=12)
                else:
                    self.status_var.set("Click empty blueprint space to add a custom room.")
                return
            if mode == "link":
                if cm is not None:
                    self.toggle_room_link(int(cm["room_a"]), int(cm["room_b"]))
                    return
                if rm is not None and rm.role != "secret":
                    if self._link_src_room_id is None:
                        self._link_src_room_id = rm.room_id
                        self.status_var.set(f"Link mode: Room #{rm.room_id} selected — click a second room to toggle link.")
                        self._redraw_map()
                    elif self._link_src_room_id == rm.room_id:
                        self._link_src_room_id = None
                        self._redraw_map()
                    else:
                        self.toggle_room_link(self._link_src_room_id, rm.room_id)
                    return
                self._link_src_room_id = None
                self._redraw_map()
                return
            if rm is not None:
                self.select_room(rm.room_id)
                return
            if cm is not None:
                self.select_corridor(cm["edge_key"])
                return
            self.selected_edge_key = None
            self.select_room(None)


    def _on_canvas_right_click(self, evt: Any) -> None:
        rm: RoomMeta | None = None
        cm: dict[str, Any] | None = None
        hit_th: Thing | None = None
        wx, wy = 0.0, 0.0
        if self._view_mode == "iso":
            hit = hit_test_iso(self._iso_hit_polys, evt.x, evt.y)
            if hit is not None:
                if hit[0] == "room":
                    rm = self._room_by_id(int(hit[1]))
                else:
                    cm = self._corridor_by_key(str(hit[1]))
        elif self._view_mode == "2d":
            wx, wy = self._s2w(evt.x, evt.y)
            hit_th = self._hit_any_thing(wx, wy, tol_px=24.0)
            rm = self._room_at_world(wx, wy)
            if rm is None:
                cm = self._corridor_at_world(wx, wy)

        menu = tk.Menu(self.root, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY, activebackground=ACCENT, activeforeground="#ffffff")
        if hit_th is not None and hit_th.type_id not in (1, 14, 5, 6, 13, 38, 39, 40):
            tdef = get_thing_def(hit_th.type_id)
            tlabel = tdef.name if tdef else f"Thing {hit_th.type_id}"
            menu.add_command(
                label=f"Delete Thing ({tlabel})",
                command=lambda tx=hit_th.x, ty=hit_th.y, tid=hit_th.type_id: self.delete_thing_at(tx, ty, tid),
            )
            menu.add_separator()
        if rm is not None:
            self.select_room(rm.room_id)
            ov = self.config.get_room_overrides(self.active_map_index).get(rm.room_id)
            is_pinned = bool(ov.pinned) if ov is not None else bool(rm.pinned)
            pin_label = f"Unpin Room (#{rm.room_id})" if is_pinned else f"Pin Room (#{rm.room_id})"

            def _toggle_pin(target_rm: RoomMeta = rm, cur_pin: bool = is_pinned) -> None:
                self._insp_pin_var.set(not cur_pin)
                self._on_inspector_pin_toggle()

            menu.add_command(label=pin_label, command=_toggle_pin)
            menu.add_command(label="FPS Here", command=lambda r=rm.room_id: self._fps_jump_to_room(r))
            menu.add_command(label="Play-Test From Here", command=lambda r=rm.room_id: self._on_play_from_here(room_id=r))
            menu.add_command(label="Copy Room", command=lambda r=rm.room_id: self.copy_room_by_id(r))
            if self._room_clipboard is not None:
                menu.add_command(label="Paste Room", command=lambda: self.paste_room_at())
            menu.add_command(label="Re-roll This Room", command=lambda r=rm.room_id: self._reroll_single_room(r))
            menu.add_command(label="Save Room as Prefab…", command=lambda: self._on_open_prefab_library(capture=True))
            menu.add_command(label="Reset Room Overrides", command=lambda r=rm.room_id: self._reset_single_room(r))
            menu.add_command(
                label=f"Delete Room (#{rm.room_id})",
                state="normal" if self._can_delete_room(rm) else "disabled",
                command=lambda r=rm.room_id: self.delete_room_by_id(r),
            )
            menu.add_separator()
        elif cm is not None:
            ek = cm["edge_key"]
            self.select_corridor(ek)
            e_ov = self.config.get_edge_overrides(self.active_map_index).get(ek)
            cur_door = e_ov.door_mode if e_ov else "auto"
            cur_lift = e_ov.lift_mode if e_ov else "auto"
            cur_lock = e_ov.key_lock if e_ov else "auto"
            cur_bar = e_ov.switch_bar if e_ov else "auto"

            def _set_corr_field(var: tk.StringVar, val: str) -> None:
                var.set(val)
                self._apply_corridor_override()

            next_door = "open" if cur_door in ("door", "double_door") else "door"
            next_lift = "auto" if cur_lift == "force_lift" else "force_lift"
            locks = list(EDGE_KEY_LOCKS)
            next_lock = locks[(locks.index(cur_lock) + 1) % len(locks)] if cur_lock in locks else "auto"
            next_bar = "no_bar" if cur_bar == "force_bar" else "force_bar"

            menu.add_command(label=f"Toggle Door (→ {next_door})", command=lambda v=next_door: _set_corr_field(self._corr_door_var, v))
            menu.add_command(label=f"Force Lift (→ {next_lift})", command=lambda v=next_lift: _set_corr_field(self._corr_lift_var, v))
            menu.add_command(label=f"Cycle Key Lock (→ {next_lock})", command=lambda v=next_lock: _set_corr_field(self._corr_lock_var, v))
            menu.add_command(label=f"Toggle Security Bar (→ {next_bar})", command=lambda v=next_bar: _set_corr_field(self._corr_bar_var, v))
            menu.add_command(label="Reset Corridor", command=self._reset_selected_corridor)
            menu.add_separator()
        elif self._room_clipboard is not None and self._view_mode == "2d":
            px_g = int(round((wx - self._room_clipboard["width_cells"] * 16) / 64.0)) * 2
            py_g = int(round((wy - self._room_clipboard["height_cells"] * 16) / 64.0)) * 2
            menu.add_command(label="Paste Room Here", command=lambda gx=px_g, gy=py_g: self.paste_room_at(gx, gy))
            menu.add_separator()
        menu.add_command(label="Open Theme Editor…", command=self._on_open_theme_editor)
        menu.add_command(label="Open Prefab Library…", command=self._on_open_prefab_library)
        try:
            menu.tk_popup(evt.x_root, evt.y_root)
        finally:
            menu.grab_release()


    def _on_canvas_zoom(self, evt: Any) -> None:
        if self._view_mode == "fps":
            gm = self._active_map()
            if gm is not None:
                if self._fps_cam is None:
                    self._fps_cam = init_fps_camera(gm.map_data)
                step_fps_camera(gm.map_data, self._fps_cam, forward=28.0 if evt.delta > 0 else -28.0)
                self._redraw_map()
            return
        factor = 1.15 if evt.delta > 0 else 1.0 / 1.15
        self._zoom_at(evt.x, evt.y, factor)


    def _zoom_at(self, sx: float, sy: float, factor: float) -> None:
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        if self._view_mode == "iso":
            old_z = self._iso_zoom
            new_z = max(0.03, min(4.0, old_z * factor))
            rx = self._iso_pan_x + (sx - cw * 0.5) / old_z
            ry = self._iso_pan_y - (sy - ch * 0.5) / (old_z * 0.52)
            self._iso_zoom = new_z
            self._iso_pan_x = rx - (sx - cw * 0.5) / new_z
            self._iso_pan_y = ry + (sy - ch * 0.5) / (new_z * 0.52)
            self._redraw_map()
            return
        wx, wy = self._s2w(sx, sy)
        self._zoom = max(0.03, min(4.0, self._zoom * factor))
        self._pan_x = wx - (sx - cw * 0.5) / self._zoom
        self._pan_y = wy + (sy - ch * 0.5) / self._zoom
        self._redraw_map()


    def _on_canvas_hover(self, evt: Any) -> None:
        gm = self._active_map()
        if not gm:
            return
        room_ovs = self.config.get_room_overrides(self.active_map_index)
        if self._view_mode == "iso":
            parts = [f"ISO 3D ({int(round(self._iso_angle)) % 360}°)"]
            hit = hit_test_iso(self._iso_hit_polys, evt.x, evt.y)
            if hit is not None:
                if hit[0] == "room":
                    found_room = self._room_by_id(int(hit[1]))
                    if found_room:
                        ov = room_ovs.get(found_room.room_id)
                        is_pin = bool(ov.pinned) if ov is not None else bool(found_room.pinned)
                        pin_tag = " [PIN]" if is_pin else ""
                        parts.append(f"{found_room.name}{pin_tag} [Z{found_room.zone} | {found_room.theme_name} | {found_room.floor_h}..{found_room.ceil_h} | L{found_room.light}]")
                else:
                    cm = self._corridor_by_key(str(hit[1]))
                    if cm:
                        lock_txt = cm["key_color"].title() if cm.get("key_color") else "None"
                        parts.append(f"{self._conn_display_name(cm)} #{cm['room_a']}↔#{cm['room_b']} ({cm['kind'].upper()} | Δh:{cm['elev_delta']:+d} | Key:{lock_txt})")
            self.hover_var.set("  •  ".join(parts))
            return

        wx, wy = self._s2w(evt.x, evt.y)
        md = gm.map_data
        found_room = self._room_at_world(wx, wy)
        # Check nearest thing within ~48 units
        near_thing: Thing | None = None
        best_d2 = 48.0 * 48.0
        for th in md.things:
            d2 = (th.x - wx) ** 2 + (th.y - wy) ** 2
            if d2 < best_d2:
                best_d2 = d2
                near_thing = th
        parts = [f"({int(wx)}, {int(wy)})"]
        if found_room:
            ov = room_ovs.get(found_room.room_id)
            is_pin = bool(ov.pinned) if ov is not None else bool(found_room.pinned)
            pin_tag = " [PIN]" if is_pin else ""
            parts.append(f"{found_room.name}{pin_tag} [Z{found_room.zone} | {found_room.theme_name} | {found_room.floor_h}..{found_room.ceil_h} | L{found_room.light}]")
        else:
            cm = self._corridor_at_world(wx, wy)
            if cm:
                lock_txt = cm["key_color"].title() if cm.get("key_color") else "None"
                warn_tag = f" ⚠ {cm['warning']}" if cm.get("warning") else ""
                parts.append(f"{self._conn_display_name(cm)} #{cm['room_a']}↔#{cm['room_b']} ({cm['kind'].upper()} | {cm['width_units']}u | Δh:{cm['elev_delta']:+d} | Key:{lock_txt}){warn_tag}")
        if near_thing:
            tdef = get_thing_def(near_thing.type_id)
            parts.append(tdef.name if tdef else f"Thing {near_thing.type_id}")
        self.hover_var.set("  •  ".join(parts))


    def _room_fill_color(self, rm: RoomMeta, map_data: MapData | None = None) -> str:
        hm = self._heatmap_var.get().lower()
        if hm in ("combat", "resources"):
            md = map_data
            if md is None:
                gm = self._active_map()
                md = gm.map_data if gm else None
            if md is not None:
                rm_m = (md.diagnostics or {}).get("room_metrics", {}).get(rm.room_id)
                if rm_m is not None:
                    return str(rm_m["heat_color"] if hm == "combat" else rm_m["resource_color"])
        t = get_theme(rm.theme_name)
        if rm.role == "secret":
            return "#3e2b5e"
        if rm.role == "tiered_arena":
            return "#3f3852"
        if rm.role == "spiral_tower":
            return "#364659"
        if rm.role == "nukage_bridge":
            return "#2c463d"
        if rm.role == "computer_lab":
            return "#2c3c54"
        if rm.role == "overlook_hall":
            return "#33475e"
        if rm.role == "grand_plaza":
            return "#3e5949"
        if rm.role == "concentric_ring":
            return "#4c3857"
        if rm.role == "cross_bridge_hall":
            return "#324957"
        if rm.role == "watchtower_court":
            return "#405445"
        if rm.role == "flared_bastion":
            return "#473c4f"
        if rm.role == "causeway_nave":
            return "#37435c"
        if rm.role == "cavern":
            return "#4b3b36"
        if rm.role == "rotunda":
            return "#3f3d5c"
        if rm.role == "balcony_court":
            return "#3a524c"
        if rm.role == "boss_arena" or rm.is_boss_arena:
            return "#522129"
        if rm.is_outdoor:
            return t.preview_outdoor
        if rm.has_hazard:
            return t.preview_floor
        if rm.role == "start":
            return "#244732"
        if rm.role == "exit":
            return "#592222"
        return t.preview_floor


    def _poly_2d_color(self, poly: dict[str, Any], rooms_by_id: dict[int, RoomMeta], md: MapData) -> str:
        role = poly.get("role", "room")
        t = get_theme(poly.get("theme_name", "techbase"))
        if role == "hazard":
            return t.preview_hazard
        if role == "lift":
            return "#2ec4b6"
        if role == "bar":
            return "#d63384"
        if role == "bridge":
            return "#2a9d8f"
        if role == "crusher":
            return "#e63946"
        if role == "parapet":
            return "#6c7a89"
        if role in ("tripwire", "lowering_wall"):
            return "#ff6b35"
        if role == "remote_vault":
            return "#4d3b63"
        if role == "remote_door":
            return "#ffd43b"
        if role == "secret_exit":
            return "#9c36b5"
        if role == "door":
            return "#ff9f1c"
        if role == "pedestal":
            return "#b59d65"
        if role == "balcony":
            return "#58708c"
        if role == "boss_dais":
            return "#8f3236"
        if role == "stair":
            return "#5c687a"
        if role == "foyer":
            return "#3e4859"
        if role == "archway":
            return "#465266"
        if role == "beam":
            return "#2c3442"
        if role == "corridor":
            return t.preview_corridor
        if role == "secret":
            return "#3e2b5e"
        if role == "window":
            return "#3e8d80"
        if role == "skylight" or poly.get("is_sky"):
            return t.preview_outdoor
        if role == "light_halo":
            return _shade_hex(t.preview_floor, 1.18)
        rm = rooms_by_id.get(int(poly.get("room_id", -1)))
        if rm is not None:
            return self._room_fill_color(rm, md)
        return t.preview_floor


    def _room_outline_points(self, rm: RoomMeta) -> list[float]:
        if rm.is_octagon:
            ch = (2 if min(rm.width_cells, rm.height_cells) < 18 else 3) * 32
            pts = [
                (rm.x0 + ch, rm.y0), (rm.x1 - ch, rm.y0),
                (rm.x1, rm.y0 + ch), (rm.x1, rm.y1 - ch),
                (rm.x1 - ch, rm.y1), (rm.x0 + ch, rm.y1),
                (rm.x0, rm.y1 - ch), (rm.x0, rm.y0 + ch),
            ]
        else:
            pts = [(rm.x0, rm.y0), (rm.x1, rm.y0), (rm.x1, rm.y1), (rm.x0, rm.y1)]
        flat: list[float] = []
        for px, py in pts:
            sx, sy = self._w2s(px, py)
            flat.extend((sx, sy))
        return flat


    def _redraw_map(self) -> None:
        c = self.canvas
        c.delete("all")
        gm = self._active_map()
        if not gm:
            cw = max(100, c.winfo_width())
            ch = max(100, c.winfo_height())
            c.create_text(cw * 0.5, ch * 0.5, text="Click Generate to forge a Doom map", fill=FG_MUTED, font=(self.ui_font, 12))
            return

        md = gm.map_data
        show_sectors = self._layer_vars["sectors"].get()
        show_doors = self._layer_vars["doors"].get()
        show_monsters = self._layer_vars["monsters"].get()
        show_items = self._layer_vars["items"].get()
        show_secrets = self._layer_vars["secrets"].get()
        show_mechanics = self._layer_vars["mechanics"].get()
        show_flow = self._layer_vars["flow"].get()
        show_grid = self._layer_vars["grid"].get()
        show_bsp = self._layer_vars["bsp"].get()
        show_sightlines = self._layer_vars["sightlines"].get()
        show_chokepoints = self._layer_vars["chokepoints"].get()
        heatmap_mode = self._heatmap_var.get().lower()
        room_ovs = self.config.get_room_overrides(self.active_map_index)

        if self._view_mode == "fps":
            if self._fps_cam is None:
                self._fps_cam = init_fps_camera(md)
            draw_fps_canvas(
                c, md, self._fps_cam,
                assets=self._get_fps_assets(md),
                textured=bool(getattr(self, "_fps_textured", True)),
                show_hud=bool(self._fps_hud_var.get()) if hasattr(self, "_fps_hud_var") else True,
            )
            return

        if self._view_mode == "iso":
            pinned_ids = {
                rm.room_id
                for rm in md.rooms
                if (room_ovs[rm.room_id].pinned if rm.room_id in room_ovs else rm.pinned)
            }
            self._iso_hit_polys = draw_iso_canvas(
                c,
                md,
                angle_deg=self._iso_angle,
                cutaway=self._iso_cutaway_var.get(),
                zoom=self._iso_zoom,
                pan_rx=self._iso_pan_x,
                pan_ry=self._iso_pan_y,
                selected_room_id=self.selected_room_id,
                pinned_room_ids=pinned_ids,
                selected_edge_key=self.selected_edge_key,
                show_flow=show_flow,
                show_monsters=show_monsters,
                show_items=show_items,
                show_secrets=show_secrets,
                heatmap_mode=heatmap_mode,
                skill_filter=self._skill_filter_var.get().lower() if hasattr(self, "_skill_filter_var") else "all",
                ui_font=self.ui_font,
                mono_font=self.mono_font,
            )
            return

        # Optional 64-unit / 256-unit grid
        if show_grid:
            step = 256 if self._zoom < 0.14 else 64
            min_x, min_y, max_x, max_y = md.bounds
            x0 = (int(min_x) // step - 1) * step
            x1 = (int(max_x) // step + 2) * step
            y0 = (int(min_y) // step - 1) * step
            y1 = (int(max_y) // step + 2) * step
            for gx in range(x0, x1, step):
                sx, sy0 = self._w2s(gx, y0)
                _, sy1 = self._w2s(gx, y1)
                c.create_line(sx, sy0, sx, sy1, fill="#191e28")
            for gy in range(y0, y1, step):
                sx0, sy = self._w2s(x0, gy)
                sx1, _ = self._w2s(x1, gy)
                c.create_line(sx0, sy, sx1, sy, fill="#191e28")

        # 1. Exact sector polygon fills from md.iso_polys (fallback to room rects + cutouts)
        if show_sectors or heatmap_mode in ("combat", "resources"):
            room_metrics = (md.diagnostics or {}).get("room_metrics", {})
            rooms_by_id = {rm.room_id: rm for rm in md.rooms}
            if md.iso_polys:
                for poly in md.iso_polys:
                    role = poly.get("role", "room")
                    rm_p = rooms_by_id.get(int(poly.get("room_id", -1)))
                    if (role == "secret" or (rm_p is not None and rm_p.role == "secret")) and not show_secrets:
                        continue
                    pts_w = poly.get("pts")
                    if not pts_w or len(pts_w) < 3:
                        continue
                    flat_pts: list[float] = []
                    for px, py in pts_w:
                        sx, sy = self._w2s(px, py)
                        flat_pts.extend((sx, sy))
                    c.create_polygon(flat_pts, fill=self._poly_2d_color(poly, rooms_by_id, md), outline="")
            else:
                for rm in md.rooms:
                    if rm.role == "secret" and not show_secrets:
                        continue
                    fill_col = self._room_fill_color(rm, md)
                    if rm.is_octagon:
                        c.create_polygon(self._room_outline_points(rm), fill=fill_col, outline="")
                    else:
                        x0, y0 = self._w2s(rm.x0, rm.y0)
                        x1, y1 = self._w2s(rm.x1, rm.y1)
                        c.create_rectangle(x0, y1, x1, y0, fill=fill_col, outline="")
                    for rx0, ry0, rx1, ry1 in rm.cutout_rects:
                        cx0, cy0 = self._w2s(rx0, ry0)
                        cx1, cy1 = self._w2s(rx1, ry1)
                        c.create_rectangle(cx0, cy1, cx1, cy0, fill=BG_CANVAS, outline="")

            for rm in md.rooms:
                if rm.role == "secret" and not show_secrets:
                    continue
                if self._zoom >= 0.08:
                    cx, cy = self._w2s(rm.cx, rm.cy)
                    _, top_y = self._w2s(rm.cx, rm.y1)
                    is_key_room = rm.is_boss_arena or rm.role in (
                        "start", "exit", "key_shrine", "secret",
                        "tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab",
                        "overlook_hall", "boss_arena",
                        "grand_plaza", "concentric_ring", "cross_bridge_hall",
                        "watchtower_court", "flared_bastion", "causeway_nave",
                        "cavern", "rotunda", "balcony_court",
                    )
                    label = rm.name if (is_key_room or rm.room_id == self.selected_room_id or self._zoom >= 0.24) else ""
                    if label:
                        ov_l = room_ovs.get(rm.room_id)
                        pin_l = bool(ov_l.pinned) if ov_l is not None else bool(rm.pinned)
                        label_y = top_y - 22 if pin_l else top_y - 8
                        c.create_text(cx, label_y, text=label, fill="#dde5f0", font=(self.ui_font, 7, "bold"))
                    if heatmap_mode in ("combat", "resources") and self._zoom >= 0.10:
                        rm_m = room_metrics.get(rm.room_id)
                        if rm_m is not None:
                            hm_txt = (
                                f"{rm_m['monster_hp_hard']}HP"
                                if heatmap_mode == "combat"
                                else f"A:{rm_m['ammo_damage']} H:{rm_m['health_value']}"
                            )
                            c.create_text(cx, cy, text=hm_txt, fill="#ffffff", font=(self.mono_font, 6, "bold"))

        # 2. Optional BSP split overlay
        if show_bsp:
            for x0, y0, x1, y1 in md.bsp_splits:
                sx0, sy0 = self._w2s(x0, y0)
                sx1, sy1 = self._w2s(x1, y1)
                c.create_line(sx0, sy0, sx1, sy1, fill="#35517a", dash=(3, 3), width=1)

        # 3. Linedefs (walls, portals, doors, lifts, bars, teleporters, windows, exit switch)
        verts = md.vertices
        for ld in md.linedefs:
            f_role = md.sectors[md.sidedefs[ld.front_side].sector_id].role
            if ld.back_side < 0:
                if f_role in ("boom_control", "udmf_control"):
                    continue
            else:
                b_role = md.sectors[md.sidedefs[ld.back_side].sector_id].role
                if f_role in ("boom_control", "udmf_control") and b_role in ("boom_control", "udmf_control"):
                    continue
            a = verts[ld.v1]
            b = verts[ld.v2]
            sx0, sy0 = self._w2s(a.x, a.y)
            sx1, sy1 = self._w2s(b.x, b.y)
            if ld.kind == "door":
                if ld.key_color == "blue":
                    col, w = "#339af0", 3
                elif ld.key_color == "yellow":
                    col, w = "#fcc419", 3
                elif ld.key_color == "red":
                    col, w = "#ff4d4d", 3
                else:
                    col, w = "#ff9f1c", 2
                if show_doors:
                    c.create_line(sx0, sy0, sx1, sy1, fill=col, width=w)
            elif ld.kind == "secret_door":
                col = "#b197fc" if show_secrets else "#95a3b8"
                c.create_line(sx0, sy0, sx1, sy1, fill=col, width=2, dash=(4, 2) if show_secrets else ())
            elif ld.kind in ("trap_door", "lowering_wall"):
                col = "#ff6b35" if show_mechanics else "#cbd5e1"
                c.create_line(sx0, sy0, sx1, sy1, fill=col, width=2, dash=(2, 2) if show_mechanics else ())
            elif ld.kind == "exit_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#ff3b30", width=4)
            elif ld.kind == "secret_exit_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#be4bdb", width=4)
            elif ld.kind == "bar_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#f72585", width=4)
            elif ld.kind == "bar":
                c.create_line(sx0, sy0, sx1, sy1, fill="#f72585" if show_mechanics else "#cbd5e1", width=3)
            elif ld.kind == "remote_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#ffd43b" if show_mechanics else "#cbd5e1", width=4)
            elif ld.kind == "remote_door":
                c.create_line(sx0, sy0, sx1, sy1, fill="#ffd43b" if show_mechanics else "#cbd5e1", width=3, dash=(3, 2) if show_mechanics else ())
            elif ld.kind == "bridge_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#2a9d8f", width=4)
            elif ld.kind == "bridge":
                c.create_line(sx0, sy0, sx1, sy1, fill="#2a9d8f" if show_mechanics else "#3a4559", width=3)
            elif ld.kind == "crusher":
                c.create_line(sx0, sy0, sx1, sy1, fill="#e63946" if show_mechanics else "#cbd5e1", width=3)
            elif ld.kind == "crusher_trigger":
                if show_mechanics:
                    c.create_line(sx0, sy0, sx1, sy1, fill="#e63946", width=2, dash=(3, 2))
            elif ld.kind == "lift":
                c.create_line(sx0, sy0, sx1, sy1, fill="#2ec4b6" if show_mechanics else "#cbd5e1", width=3)
            elif ld.kind == "teleporter":
                c.create_line(sx0, sy0, sx1, sy1, fill="#00e5ff" if show_mechanics else "#3a4559", width=2)
            elif ld.kind == "trap_trigger":
                if show_mechanics:
                    c.create_line(sx0, sy0, sx1, sy1, fill="#ff6b35", width=2)
            elif ld.kind == "window":
                c.create_line(sx0, sy0, sx1, sy1, fill="#63e6be", width=2)
            elif ld.flags & ML_TWO_SIDED:
                if show_sectors:
                    c.create_line(sx0, sy0, sx1, sy1, fill="#3a4559", width=1)
            else:
                c.create_line(sx0, sy0, sx1, sy1, fill="#cbd5e1", width=2)

        # 3a. Dashed satellite wing hull around teleport-detached rooms
        sat_ids = set(getattr(md, "satellite_room_ids", ()) or ())
        if show_mechanics and sat_ids:
            sat_rms = [rm for rm in md.rooms if rm.room_id in sat_ids]
            if sat_rms:
                sx0, sy1 = self._w2s(min(r.x0 for r in sat_rms) - 28, max(r.y1 for r in sat_rms) + 28)
                sx1, sy0 = self._w2s(max(r.x1 for r in sat_rms) + 28, min(r.y0 for r in sat_rms) - 28)
                c.create_rectangle(sx0, sy1, sx1, sy0, fill="", outline="#00f5d4", width=1.8, dash=(7, 5))
                c.create_rectangle(sx0, sy1 - 15, sx0 + 96, sy1 - 1, fill="#0b2326", outline="#00f5d4", width=1)
                c.create_text(sx0 + 48, sy1 - 8, text="SATELLITE WING", fill="#00f5d4", font=(self.mono_font, 6, "bold"))

        # 3b. Selected, Link-Source & Pinned room highlight borders + PIN badges
        for rm in md.rooms:
            if rm.role == "secret" and not show_secrets:
                continue
            ov = room_ovs.get(rm.room_id)
            is_pinned = bool(ov.pinned) if ov is not None else bool(rm.pinned)
            is_selected = rm.room_id == self.selected_room_id
            is_link_src = self._link_src_room_id is not None and rm.room_id == self._link_src_room_id
            if is_pinned or is_selected or is_link_src:
                pts = self._room_outline_points(rm)
                outline_col = "#00f5d4" if is_link_src else ("#ffd43b" if is_selected else GOLD)
                width = 3 if (is_selected or is_link_src) else 2.5
                dash = (5, 3) if (is_link_src and not is_selected) else (() if is_selected else (6, 3))
                c.create_polygon(pts, fill="", outline=outline_col, width=width, dash=dash)
            if is_pinned:
                bx, by = self._w2s(rm.x1, rm.y1)
                c.create_rectangle(bx - 24, by - 15, bx, by - 2, fill=GOLD, outline="#0b0d12", width=1)
                c.create_text(bx - 12, by - 8, text="PIN", fill="#0b0d12", font=(self.mono_font, 6, "bold"))

        # 3c. Selected corridor highlight
        if self.selected_edge_key:
            sel_cm = self._corridor_by_key(self.selected_edge_key)
            if sel_cm:
                for x0, y0, x1, y1 in sel_cm.get("slice_boxes", ()):
                    sx0, sy0 = self._w2s(x0, y0)
                    sx1, sy1 = self._w2s(x1, y1)
                    c.create_rectangle(sx0, sy1, sx1, sy0, fill="", outline="#00e5ff", width=2.5)

        # 4. Door markers (subtle colored bars)
        if show_doors:
            for dm in md.door_markers:
                if dm["is_secret"] and not show_secrets:
                    continue
                sx, sy = self._w2s(dm["x"], dm["y"])
                kc = dm["key_color"]
                if kc == "blue":
                    col = "#339af0"
                elif kc == "yellow":
                    col = "#fcc419"
                elif kc == "red":
                    col = "#ff4d4d"
                elif dm["is_secret"]:
                    col = "#b197fc"
                else:
                    col = "#ff9f1c"
                r = max(3, min(7, 16 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill=col, outline="#0b0d12")

        # 4b. Mechanics link overlays (teleporters, switch bars, remote switches, lifts, trap closets)
        if show_mechanics:
            for lm in md.lift_markers:
                sx, sy = self._w2s(lm["x"], lm["y"])
                r = max(4, min(8, 18 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill="#2ec4b6", outline="#0b0d12")
                c.create_text(sx, sy, text="L", fill="#0b0d12", font=(self.mono_font, 6, "bold"))

            for tp in md.teleporter_links:
                sx, sy = self._w2s(*tp["src"])
                dx, dy = self._w2s(*tp["dst"])
                is_sat = bool(tp.get("satellite_link"))
                col_tp = "#00f5d4" if is_sat else "#00e5ff"
                curve = sample_quad_bezier((sx, sy), (dx, dy), steps=16, lift=0.22)
                flat = [coord for pt in curve for coord in pt]
                arr = tk.BOTH if tp.get("bidirectional") else tk.LAST
                c.create_line(*flat, fill=col_tp, dash=(6, 4), width=2.4 if is_sat else 1.6, arrow=arr)
                if is_sat:
                    mx, my = curve[len(curve) // 2]
                    c.create_rectangle(mx - 26, my - 7, mx + 26, my + 7, fill="#0b2326", outline="#00f5d4", width=1)
                    c.create_text(mx, my, text="TP WING", fill="#00f5d4", font=(self.mono_font, 6, "bold"))
                r = max(4, min(7, 16 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill=col_tp, outline="#0b0d12")
                c.create_rectangle(dx - r, dy - r, dx + r, dy + r, fill="#0091ad", outline=col_tp, width=1.5)

            for sb in md.switch_bar_links:
                sx, sy = self._w2s(*sb["switch_pos"])
                bx, by = self._w2s(*sb["bar_pos"])
                c.create_line(sx, sy, bx, by, fill="#f72585", dash=(4, 3), width=1.5, arrow=tk.LAST)
                r = max(4, min(7, 16 * self._zoom))
                c.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#f72585", outline="#ffffff", width=1)
                c.create_rectangle(bx - r, by - r, bx + r, by + r, fill="#b5179e", outline="#ffffff", width=1)

            msw_tags = {
                sw.get("tag")
                for mpz in (getattr(md, "multi_switch_puzzles", ()) or ())
                for sw in mpz.get("switches", ())
                if sw.get("tag") is not None
            }
            for rsw in getattr(md, "remote_switch_links", ()) or ():
                if rsw.get("tag") in msw_tags:
                    continue
                sx, sy = self._w2s(*rsw["switch_pos"])
                vx, vy = self._w2s(*rsw["vault_pos"])
                curve = sample_quad_bezier((sx, sy), (vx, vy), steps=28, lift=0.14)
                flat = [coord for pt in curve for coord in pt]
                c.create_line(*flat, fill="#ffd43b", dash=(4, 3), width=1.6, arrow=tk.LAST)
                r = max(3.5, min(6.5, 14 * self._zoom))
                c.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#ffd43b", outline="#0b0d12", width=1)

            for mpz in getattr(md, "multi_switch_puzzles", ()) or ():
                vx, vy = self._w2s(*mpz["vault_pos"])
                c.create_rectangle(vx - 16, vy - 7, vx + 16, vy + 7, fill="#0b2230", outline="#38d9a9", width=1.4)
                c.create_text(vx, vy, text=f"LOCK({mpz.get('total', 2)})", fill="#38d9a9", font=(self.mono_font, 6, "bold"))
                for sw in mpz.get("switches", ()):
                    sx, sy = self._w2s(*sw["pos"])
                    curve = sample_quad_bezier((sx, sy), (vx, vy), steps=12, lift=0.22)
                    c.create_line(*[co for pt in curve for co in pt], fill="#38d9a9", dash=(5, 3), width=1.6, arrow=tk.LAST)
                    c.create_oval(sx - 7, sy - 7, sx + 7, sy + 7, fill="#38d9a9", outline="#0b0d12", width=1)
                    c.create_text(sx, sy, text=f"{sw['step']}/{sw['total']}", fill="#0b0d12", font=(self.mono_font, 5, "bold"))

            for dm in getattr(md, "dropoff_markers", ()) or ():
                fx, fy = self._w2s(*dm["from_pos"])
                tx, ty = self._w2s(*dm["to_pos"])
                c.create_line(fx, fy, tx, ty, fill="#ff922b", width=2.2, arrow=tk.LAST, dash=(3, 2))
                mx, my = (fx + tx) * 0.5, (fy + ty) * 0.5
                c.create_rectangle(mx - 15, my - 6, mx + 15, my + 6, fill="#2b1908", outline="#ff922b", width=1)
                c.create_text(mx, my, text="DROP", fill="#ffd8a8", font=(self.mono_font, 5, "bold"))

            for f3d in getattr(md, "udmf_3d_floors", ()) or ():
                is_water = bool(f3d.get("is_water") or int(f3d.get("floor_type", 1)) == 2)
                ol_col = "#38bdf8" if is_water else "#4ecdc4"
                lbl_f3d = "WATER 3D" if is_water else ("OVERPASS" if f3d.get("is_overpass") else "3DF")
                for rx0, ry0, rx1, ry1 in f3d.get("rects", ()):
                    x0s, y0s = self._w2s(rx0, ry0)
                    x1s, y1s = self._w2s(rx1, ry1)
                    c.create_rectangle(x0s, y0s, x1s, y1s, outline=ol_col, width=1.8, dash=(4, 2))
                    if self._zoom >= 0.14:
                        mx, my = (x0s + x1s) * 0.5, (y0s + y1s) * 0.5
                        pw = 26 if len(lbl_f3d) > 4 else 14
                        c.create_rectangle(mx - pw, my - 6, mx + pw, my + 6, fill="#071626" if is_water else "#081418", outline=ol_col, width=1)
                        c.create_text(mx, my, text=lbl_f3d, fill="#bae6fd" if is_water else "#4ecdc4", font=(self.mono_font, 6, "bold"))

            for tw in getattr(md, "teleport_wave_links", ()) or ():
                t_pos = tw.get("trigger_pos")
                d_pos = tw.get("dest_pos")
                if t_pos and d_pos:
                    tp0 = self._w2s(*t_pos)
                    tp1 = self._w2s(*d_pos)
                    curve = sample_quad_bezier(tp0, tp1, steps=20, lift=0.20)
                    c.create_line(*[co for pt in curve for co in pt], fill="#c084fc", dash=(4, 3), width=1.7, arrow=tk.LAST)

            for tr in md.trap_markers:
                tx, ty = self._w2s(*tr["trigger_pos"])
                cx_t, cy_t = self._w2s(*tr["closet_pos"])
                c.create_line(tx, ty, cx_t, cy_t, fill="#ff6b35", dash=(3, 3), width=1.5, arrow=tk.LAST)

            for br in md.bridge_links:
                sx, sy = self._w2s(*br["switch_pos"])
                bx, by = self._w2s(*br["bridge_pos"])
                c.create_line(sx, sy, bx, by, fill="#2a9d8f", dash=(4, 3), width=1.5, arrow=tk.LAST)
                r = max(4, min(8, 17 * self._zoom))
                c.create_rectangle(bx - r, by - r, bx + r, by + r, fill="#2a9d8f", outline="#0b0d12")
                c.create_text(bx, by, text="B", fill="#0b0d12", font=(self.mono_font, 6, "bold"))

            for cr in md.crusher_markers:
                sx, sy = self._w2s(cr["x"], cr["y"])
                r = max(4, min(8, 17 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill="#e63946", outline="#0b0d12")
                c.create_text(sx, sy, text="C", fill="#ffffff", font=(self.mono_font, 6, "bold"))

        # 5. Entities (things)
        bx0_m, by0_m, bx1_m, by1_m = md.bounds
        sf_l = self._skill_filter_var.get().strip().lower() if hasattr(self, "_skill_filter_var") else "all"
        sf_bit = {"easy": MTF_EASY, "med": MTF_MEDIUM, "medium": MTF_MEDIUM, "hard": MTF_HARD}.get(sf_l, 0)
        if self._edit_mode_var.get() == "resize":
            for rm in md.rooms:
                if rm.role == "secret":
                    continue
                hx, hy = self._w2s(rm.x1, rm.y0)
                c.create_rectangle(hx - 5, hy - 5, hx + 5, hy + 5, fill="#ffd43b", outline="#0b0d12", width=1.5)
        for th in md.things:
            if not (bx0_m <= th.x <= bx1_m and by0_m <= th.y <= by1_m):
                continue
            tdef = get_thing_def(th.type_id)
            cat = tdef.category if tdef else "decor"
            if cat == "monster" and not show_monsters:
                continue
            if cat in ("weapon", "ammo", "health", "armor", "powerup", "hazard", "decor") and not show_items:
                continue
            if sf_bit and cat not in ("start", "key", "teleport", "light") and th.type_id != 1:
                if not (int(th.flags) & sf_bit):
                    continue
            if cat == "teleport":
                if show_mechanics:
                    sx, sy = self._w2s(th.x, th.y)
                    c.create_oval(sx - 3, sy - 3, sx + 3, sy + 3, fill="#00e5ff", outline="#0b0d12")
                continue
            if cat == "light":
                if show_mechanics or show_items:
                    sx, sy = self._w2s(th.x, th.y)
                    ua = getattr(th, "udmf_args", ()) or ()
                    lhex = f"#{ua[0]:02x}{ua[1]:02x}{ua[2]:02x}" if len(ua) >= 3 else "#ffe066"
                    lr = max(6, min(20, 48 * self._zoom))
                    c.create_oval(sx - lr, sy - lr, sx + lr, sy + lr, fill=lhex, outline="", stipple="gray25")
                    c.create_oval(sx - 2.5, sy - 2.5, sx + 2.5, sy + 2.5, fill=lhex, outline="#ffffff", width=0.5)
                continue
            sx, sy = self._w2s(th.x, th.y)
            rad = max(2.5, min(9, (tdef.radius if tdef else 16) * self._zoom * 0.55))
            col = tdef.color if tdef else "#999999"

            if th.type_id == 1:
                rad = max(5, rad + 2)
                c.create_oval(sx - rad, sy - rad, sx + rad, sy + rad, fill="#39ff14", outline="#0b0d12", width=1)
                ang = math.radians(th.angle)
                ax = sx + math.cos(ang) * (rad + 9)
                ay = sy - math.sin(ang) * (rad + 9)
                c.create_line(sx, sy, ax, ay, fill="#39ff14", width=2, arrow=tk.LAST)
            elif cat == "key":
                d = max(5, rad + 3)
                c.create_polygon(sx, sy - d, sx + d, sy, sx, sy + d, sx - d, sy, fill=col, outline="#ffffff", width=1)
            elif cat == "monster":
                c.create_oval(sx - rad, sy - rad, sx + rad, sy + rad, fill=col, outline="#1a0909")
            elif cat == "weapon":
                d = max(3.5, rad + 1.5)
                c.create_rectangle(sx - d, sy - d, sx + d, sy + d, fill=col, outline="#0b0d12")
            elif cat == "start":
                continue
            else:
                if self._zoom >= 0.08:
                    c.create_oval(sx - 2, sy - 2, sx + 2, sy + 2, fill=col, outline="")

        # 6. Progression Flow overlay (drawn above entities for clear readability)
        if show_flow and md.progression_flow:
            for seg in md.progression_flow.get("segments", ()):
                x0, y0 = self._w2s(*seg["from"])
                x1, y1 = self._w2s(*seg["to"])
                c.create_line(
                    x0, y0, x1, y1,
                    fill="#ffc043",
                    dash=(6, 4),
                    width=2.5,
                    arrow=tk.LAST,
                    arrowshape=(10, 12, 5),
                )
            ms_colors = {
                "start": "#2ecc71",
                "switch": "#f72585",
                "key_blue": "#339af0",
                "key_yellow": "#fcc419",
                "key_red": "#ff4d4d",
                "exit": "#ff4d4d",
            }
            for ms in md.progression_flow.get("milestones", ()):
                mx, my = self._w2s(ms["x"], ms["y"])
                fill = ms_colors.get(ms["kind"], "#ffc043")
                rad = 11
                c.create_oval(mx - rad, my - rad, mx + rad, my + rad, fill=fill, outline="#0b0d12", width=2)
                text_col = "#0b0d12" if ms["kind"] == "key_yellow" else "#ffffff"
                c.create_text(mx, my, text=str(ms["order"]), fill=text_col, font=(self.mono_font, 8, "bold"))
                if self._zoom >= 0.08:
                    lbl = ms["label"]
                    c.create_rectangle(mx - 28, my + rad + 2, mx + 28, my + rad + 15, fill="#0f131b", outline=fill, width=1)
                    c.create_text(mx, my + rad + 8, text=lbl, fill="#edf1f7", font=(self.mono_font, 6, "bold"))

        # 6b. Sightlines & Chokepoints diagnostics overlays
        if show_sightlines and md.diagnostics:
            for sl in md.diagnostics.get("sightlines", ()):
                x0, y0 = self._w2s(sl["x0"], sl["y0"])
                x1, y1 = self._w2s(sl["x1"], sl["y1"])
                c.create_line(x0, y0, x1, y1, fill="#38d9a9", dash=(5, 3), width=1.5)
                mx, my = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                lbl = str(sl.get("label", ""))
                if lbl:
                    c.create_rectangle(mx - 19, my - 7, mx + 19, my + 7, fill="#0f131b", outline="#38d9a9", width=1)
                    c.create_text(mx, my, text=lbl, fill="#38d9a9", font=(self.mono_font, 6, "bold"))

        if show_chokepoints and md.diagnostics:
            for cp in md.diagnostics.get("chokepoints", ()):
                px, py = self._w2s(cp["x"], cp["y"])
                fill_cp = "#ff4d4d" if cp.get("severity") == "high" else "#fcc419"
                d = max(5, min(9, 18 * self._zoom))
                c.create_polygon(px, py - d, px + d, py, px, py + d, px - d, py, fill=fill_cp, outline="#0b0d12", width=1.5)

        # Exit & Secret Exit badges
        if md.exit_pos:
            ex, ey = self._w2s(md.exit_pos[0], md.exit_pos[1])
            c.create_text(ex, ey - 10, text="EXIT", fill="#ff6b6b", font=(self.mono_font, 8, "bold"))
        if getattr(md, "secret_exit_pos", None):
            sx, sy = self._w2s(md.secret_exit_pos[0], md.secret_exit_pos[1])
            c.create_rectangle(sx - 28, sy - 16, sx + 28, sy - 2, fill="#2b1238", outline="#be4bdb", width=1)
            c.create_text(sx, sy - 9, text="SEC EXIT", fill="#f3d9fa", font=(self.mono_font, 6, "bold"))

        # 7. Compact corner legend when Mechanics, Flow, Diagnostics, or Heatmap overlay is enabled
        if show_mechanics or show_flow or show_sightlines or show_chokepoints or heatmap_mode in ("combat", "resources"):
            legend_items: list[tuple[str, str]] = []
            if show_mechanics:
                legend_items.extend([
                    ("#2ec4b6", "Lift (SR/WR)"),
                    ("#00f5d4", "TP / Sat Wing"),
                    ("#be4bdb", "Sec Exit"),
                    ("#ffd43b", "Rem Switch"),
                    ("#ff6b35", "Trap Closet"),
                    ("#f72585", "Bar / Switch"),
                    ("#2a9d8f", "Bridge (S1 20)"),
                    ("#e63946", "Crusher (WR 73)"),
                ])
            if show_flow:
                legend_items.append(("#ffc043", "Flow Path (1→N)"))
            if show_sightlines:
                legend_items.append(("#38d9a9", "Sightline"))
            if show_chokepoints:
                legend_items.append(("#fcc419", "Chokepoint"))
            if any(ov.pinned for ov in room_ovs.values()):
                legend_items.append((GOLD, "Pinned Room"))

            has_hm = heatmap_mode in ("combat", "resources")
            extra_hm_h = 26 if has_hm else 0
            ch = max(120, c.winfo_height())
            box_w = 132
            box_h = 12 + len(legend_items) * 16 + extra_hm_h
            lx0, ly0 = 10, ch - box_h - 10
            c.create_rectangle(lx0, ly0, lx0 + box_w, ly0 + box_h, fill="#131720", outline=BORDER, width=1)
            for idx, (col, text) in enumerate(legend_items):
                ry = ly0 + 11 + idx * 16
                c.create_rectangle(lx0 + 8, ry - 4, lx0 + 18, ry + 4, fill=col, outline="#0b0d12")
                c.create_text(lx0 + 24, ry, anchor="w", text=text, fill=FG_PRIMARY, font=(self.ui_font, 7))
            if has_hm:
                ramp_y = ly0 + 8 + len(legend_items) * 16
                ramp_cols = (
                    ["#202a38", "#2d5a7b", "#d98a1e", "#e03131"]
                    if heatmap_mode == "combat"
                    else ["#1c2430", "#1e6073", "#20a87b", "#40d97b"]
                )
                seg_w = (box_w - 16) / len(ramp_cols)
                for ri, rc in enumerate(ramp_cols):
                    rx0 = lx0 + 8 + ri * seg_w
                    c.create_rectangle(rx0, ramp_y, rx0 + seg_w, ramp_y + 7, fill=rc, outline="")
                hm_lbl = "Combat Heat: Low → High" if heatmap_mode == "combat" else "Resources: Low → High"
                c.create_text(lx0 + 8, ramp_y + 15, anchor="w", text=hm_lbl, fill=FG_MUTED, font=(self.ui_font, 6))


    def render_map_png(self, path: str | Path, width: int = 1280, height: int = 960) -> Path:
        """Render the currently selected map to a clean high-resolution PNG using Pillow."""
        gm = self._active_map()
        if not gm:
            raise RuntimeError("No generated map to export.")
        hm_mode = self._heatmap_var.get().lower()
        if self._view_mode == "fps":
            cam = self._fps_cam if self._fps_cam is not None else init_fps_camera(gm.map_data)
            return render_fps_png(
                gm.map_data, cam, path, width=width, height=height,
                assets=self._get_fps_assets(gm.map_data),
                textured=bool(getattr(self, "_fps_textured", True)),
            )
        if self._view_mode == "iso":
            return render_iso_png(
                gm.map_data,
                path,
                width=width,
                height=height,
                angle_deg=self._iso_angle,
                cutaway=self._iso_cutaway_var.get(),
                show_flow=self._layer_vars["flow"].get(),
                heatmap_mode=hm_mode,
            )
        from PIL import Image, ImageDraw

        md = gm.map_data
        img = Image.new("RGB", (width, height), (11, 13, 18))
        draw = ImageDraw.Draw(img)

        min_x, min_y, max_x, max_y = md.bounds
        span_x = max(256, max_x - min_x)
        span_y = max(256, max_y - min_y)
        scale = min((width - 80) / span_x, (height - 80) / span_y)
        cx_w = (min_x + max_x) * 0.5
        cy_w = (min_y + max_y) * 0.5

        def pt(x: float, y: float) -> tuple[float, float]:
            return (width * 0.5 + (x - cx_w) * scale, height * 0.5 - (y - cy_w) * scale)

        show_secrets = self._layer_vars["secrets"].get()
        if md.iso_polys:
            rooms_by_id = {rm.room_id: rm for rm in md.rooms}
            for poly in md.iso_polys:
                role = poly.get("role", "room")
                rm_p = rooms_by_id.get(int(poly.get("room_id", -1)))
                if (role == "secret" or (rm_p is not None and rm_p.role == "secret")) and not show_secrets:
                    continue
                pts_w = poly.get("pts")
                if not pts_w or len(pts_w) < 3:
                    continue
                draw.polygon([pt(px, py) for px, py in pts_w], fill=self._poly_2d_color(poly, rooms_by_id, md))
        else:
            for rm in md.rooms:
                if rm.role == "secret" and not show_secrets:
                    continue
                fill_col = self._room_fill_color(rm, md)
                if rm.is_octagon:
                    ch = (2 if min(rm.width_cells, rm.height_cells) < 18 else 3) * 32
                    poly = [
                        pt(rm.x0 + ch, rm.y0), pt(rm.x1 - ch, rm.y0),
                        pt(rm.x1, rm.y0 + ch), pt(rm.x1, rm.y1 - ch),
                        pt(rm.x1 - ch, rm.y1), pt(rm.x0 + ch, rm.y1),
                        pt(rm.x0, rm.y1 - ch), pt(rm.x0, rm.y0 + ch),
                    ]
                    draw.polygon(poly, fill=fill_col)
                else:
                    x0, y0 = pt(rm.x0, rm.y0)
                    x1, y1 = pt(rm.x1, rm.y1)
                    draw.rectangle([x0, y1, x1, y0], fill=fill_col)
                for rx0, ry0, rx1, ry1 in rm.cutout_rects:
                    cx0, cy0 = pt(rx0, ry0)
                    cx1, cy1 = pt(rx1, ry1)
                    draw.rectangle([cx0, cy1, cx1, cy0], fill=BG_CANVAS)

        for ld in md.linedefs:
            f_role = md.sectors[md.sidedefs[ld.front_side].sector_id].role
            if ld.back_side < 0:
                if f_role in ("boom_control", "udmf_control"):
                    continue
            else:
                b_role = md.sectors[md.sidedefs[ld.back_side].sector_id].role
                if f_role in ("boom_control", "udmf_control") and b_role in ("boom_control", "udmf_control"):
                    continue
            a, b = md.vertices[ld.v1], md.vertices[ld.v2]
            if ld.kind == "door":
                col = {"blue": "#339af0", "yellow": "#fcc419", "red": "#ff4d4d"}.get(ld.key_color, "#ff9f1c")
                w = 3
            elif ld.kind == "secret_door":
                col, w = "#b197fc", 2
            elif ld.kind == "exit_switch":
                col, w = "#ff3b30", 4
            elif ld.kind == "secret_exit_switch":
                col, w = "#be4bdb", 4
            elif ld.kind in ("bar", "bar_switch"):
                col, w = "#f72585", 3
            elif ld.kind in ("remote_door", "remote_switch"):
                col, w = "#ffd43b", 3
            elif ld.kind in ("bridge", "bridge_switch"):
                col, w = "#2a9d8f", 3
            elif ld.kind in ("crusher", "crusher_trigger"):
                col, w = "#e63946", 3
            elif ld.kind == "lift":
                col, w = "#2ec4b6", 3
            elif ld.kind == "teleporter":
                col, w = "#00e5ff", 2
            elif ld.kind in ("trap_door", "trap_trigger", "lowering_wall"):
                col, w = "#ff6b35", 2
            elif ld.flags & ML_TWO_SIDED:
                col, w = "#3a4559", 1
            else:
                col, w = "#cbd5e1", 2
            draw.line([pt(a.x, a.y), pt(b.x, b.y)], fill=col, width=w)

        def _dashed_poly(seq: list[tuple[float, float]], col_str: str, w_px: int = 2) -> None:
            for i in range(len(seq) - 1):
                if i % 2 == 0:
                    draw.line([seq[i], seq[i + 1]], fill=col_str, width=w_px)

        sat_ids = set(getattr(md, "satellite_room_ids", ()) or ())
        if sat_ids:
            sat_rms = [rm for rm in md.rooms if rm.room_id in sat_ids]
            if sat_rms:
                sx0, sy1 = pt(min(r.x0 for r in sat_rms) - 28, max(r.y1 for r in sat_rms) + 28)
                sx1, sy0 = pt(max(r.x1 for r in sat_rms) + 28, min(r.y0 for r in sat_rms) - 28)
                for ax, ay, bx, by in ((sx0, sy1, sx1, sy1), (sx1, sy1, sx1, sy0), (sx1, sy0, sx0, sy0), (sx0, sy0, sx0, sy1)):
                    ln = max(1.0, math.hypot(bx - ax, by - ay))
                    ns = max(2, int(ln / 9))
                    for si in range(0, ns, 2):
                        t0, t1 = si / ns, min(1.0, (si + 1) / ns)
                        draw.line([(ax + (bx - ax) * t0, ay + (by - ay) * t0), (ax + (bx - ax) * t1, ay + (by - ay) * t1)], fill="#00f5d4", width=2)
                draw.rectangle([sx0, max(4, sy1 - 15), sx0 + 98, max(18, sy1 - 1)], fill="#0b2326", outline="#00f5d4")
                draw.text((sx0 + 5, max(5, sy1 - 14)), "SATELLITE WING", fill="#00f5d4")

        for tp in md.teleporter_links:
            is_sat = bool(tp.get("satellite_link"))
            col_tp = "#00f5d4" if is_sat else "#00e5ff"
            curve = sample_quad_bezier(pt(*tp["src"]), pt(*tp["dst"]), steps=16, lift=0.22)
            _dashed_poly(curve, col_tp, w_px=3 if is_sat else 2)
            if is_sat:
                mx, my = curve[len(curve) // 2]
                draw.rectangle([mx - 28, my - 8, mx + 28, my + 8], fill="#0b2326", outline="#00f5d4")
                draw.text((mx - 23, my - 6), "TP WING", fill="#00f5d4")
        for sb in md.switch_bar_links:
            draw.line([pt(*sb["switch_pos"]), pt(*sb["bar_pos"])], fill="#f72585", width=2)
        msw_tags = {
            sw.get("tag")
            for mpz in (getattr(md, "multi_switch_puzzles", ()) or ())
            for sw in mpz.get("switches", ())
            if sw.get("tag") is not None
        }
        for rsw in getattr(md, "remote_switch_links", ()) or ():
            if rsw.get("tag") in msw_tags:
                continue
            _dashed_poly(sample_quad_bezier(pt(*rsw["switch_pos"]), pt(*rsw["vault_pos"]), steps=28, lift=0.14), "#ffd43b", w_px=2)
        for tr in md.trap_markers:
            draw.line([pt(*tr["trigger_pos"]), pt(*tr["closet_pos"])], fill="#ff6b35", width=2)
        for br in md.bridge_links:
            draw.line([pt(*br["switch_pos"]), pt(*br["bridge_pos"])], fill="#2a9d8f", width=2)
        for cr in md.crusher_markers:
            cx_p, cy_p = pt(cr["x"], cr["y"])
            draw.rectangle([cx_p - 5, cy_p - 5, cx_p + 5, cy_p + 5], fill="#e63946", outline="#0b0d12")
        if getattr(md, "secret_exit_pos", None):
            sx, sy = pt(*md.secret_exit_pos)
            draw.rectangle([sx - 28, sy - 16, sx + 28, sy - 1], fill="#2b1238", outline="#be4bdb")
            draw.text((sx - 24, sy - 14), "SEC EXIT", fill="#f3d9fa")

        bx0_p, by0_p, bx1_p, by1_p = md.bounds
        for th in md.things:
            if not (bx0_p <= th.x <= bx1_p and by0_p <= th.y <= by1_p):
                continue
            tdef = get_thing_def(th.type_id)
            px, py = pt(th.x, th.y)
            r = max(2.5, min(7, (tdef.radius if tdef else 16) * scale * 0.55))
            if th.type_id == 1:
                draw.ellipse([px - 6, py - 6, px + 6, py + 6], fill="#39ff14")
            elif tdef and tdef.category in ("monster", "key", "weapon"):
                draw.ellipse([px - r, py - r, px + r, py + r], fill=tdef.color)

        if self._layer_vars["flow"].get() and md.progression_flow:
            for seg in md.progression_flow.get("segments", ()):
                draw.line([pt(*seg["from"]), pt(*seg["to"])], fill="#ffc043", width=3)
            ms_colors = {
                "start": "#2ecc71",
                "switch": "#f72585",
                "key_blue": "#339af0",
                "key_yellow": "#fcc419",
                "key_red": "#ff4d4d",
                "exit": "#ff4d4d",
            }
            for ms in md.progression_flow.get("milestones", ()):
                mx, my = pt(ms["x"], ms["y"])
                fill = ms_colors.get(ms["kind"], "#ffc043")
                draw.ellipse([mx - 10, my - 10, mx + 10, my + 10], fill=fill, outline="#0b0d12", width=2)
                draw.text((mx - 3, my - 6), str(ms["order"]), fill="#0b0d12" if ms["kind"] == "key_yellow" else "#ffffff")

        if md.stats:
            draw.text((20, height - 28), md.stats.summary_text(), fill="#edf1f7")

        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "PNG")
        return dest


    def _on_export_png(self) -> None:
        gm = self._active_map()
        if not gm:
            messagebox.showwarning("No Map", "Generate a map before exporting PNG.")
            return
        default_name = f"doomforge_{gm.map_data.slot.lower()}_seed{gm.map_data.seed}.png"
        path = filedialog.asksaveasfilename(
            title="Export Map Preview PNG",
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG Image", "*.png"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.render_map_png(path)
            self.status_var.set(f"Exported preview PNG: {Path(path).name}")
        except ImportError:
            messagebox.showinfo("Pillow Required", "Install Pillow (`pip install pillow`) to export PNG previews.")
        except Exception as exc:
            messagebox.showerror("PNG Export Failed", str(exc))


    def export_map_sheet(self, path: str | Path, width: int = 1920, height: int = 1080) -> Path:
        """Export a combined 2D Blueprint + Iso 3D Cutaway + Diagnostics poster PNG."""
        gm = self._active_map()
        if not gm:
            raise RuntimeError("No generated map to export.")
        return render_map_sheet_png(
            gm.map_data,
            path,
            heatmap_mode=self._heatmap_var.get().lower(),
            angle_deg=self._iso_angle,
            cutaway=self._iso_cutaway_var.get(),
            show_flow=self._layer_vars["flow"].get(),
            width=width,
            height=height,
        )


    def _on_export_sheet(self) -> None:
        gm = self._active_map()
        if not gm:
            messagebox.showwarning("No Map", "Generate a map before exporting a map sheet.")
            return
        default_name = f"doomforge_{gm.map_data.slot.lower()}_seed{gm.map_data.seed}_sheet.png"
        path = filedialog.asksaveasfilename(
            title="Export Combined Map Sheet PNG",
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG Image", "*.png"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.export_map_sheet(path)
            self.status_var.set(f"Exported map sheet PNG: {Path(path).name}")
        except ImportError:
            messagebox.showinfo("Pillow Required", "Install Pillow (`pip install pillow`) to export map sheets.")
        except Exception as exc:
            messagebox.showerror("Map Sheet Export Failed", str(exc))

