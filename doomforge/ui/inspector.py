"""Right-dock contextual Room / Passage / Overview / Thing Brush inspector mixin (Phase 23)."""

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
from ..fps_view import FpsCamera, draw_fps_canvas, init_fps_camera, render_fps_png, step_fps_camera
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
from ..map_data import ML_TWO_SIDED, MapData, RoomMeta, Thing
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


from .theme import _ScrollableFrame


class InspectorPanelMixin:
    def _build_inspector_panel(self, parent: ttk.Frame) -> None:
        head = ttk.Frame(parent, style="Header.TFrame", padding=(10, 7))
        head.pack(side="top", fill="x")
        ttk.Label(head, textvariable=self._insp_header_var, style="Section.TLabel", background=BG_HEADER).pack(side="left")
        ttk.Label(head, textvariable=self._insp_counts_var, style="SubTitle.TLabel").pack(side="right")
        tk.Frame(parent, height=1, bg=BORDER).pack(side="top", fill="x")

        # Empty state (live Map Overview card + guidance)
        self._insp_empty_frame = ttk.Frame(parent, style="Panel.TFrame", padding=(10, 10))
        ov_outer = tk.Frame(self._insp_empty_frame, bg=BORDER)
        ov_outer.pack(fill="x", pady=(0, 12))
        ov_card = ttk.Frame(ov_outer, style="Card.TFrame", padding=(9, 8))
        ov_card.pack(fill="x", padx=1, pady=1)
        ttk.Label(ov_card, text="MAP OVERVIEW", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        ttk.Label(
            ov_card, textvariable=self._overview_var, style="CardMuted.TLabel",
            font=(self.mono_font, 8), justify="left", wraplength=225,
        ).pack(anchor="w")
        vw_btn = ttk.Button(
            ov_card, text="Verify Walkability", style="Dark.TButton",
            command=self._on_verify_walkability,
        )
        vw_btn.pack(fill="x", pady=(6, 2))
        attach_tooltip(vw_btn, "verify_walk_btn")
        ttk.Label(
            ov_card, textvariable=self._walkability_var, style="CardMuted.TLabel",
            font=(self.mono_font, 7), justify="left", wraplength=225,
        ).pack(anchor="w")

        tb_outer = tk.Frame(self._insp_empty_frame, bg=BORDER)
        tb_outer.pack(fill="x", pady=(0, 10))
        tb_card = ttk.Frame(tb_outer, style="Card.TFrame", padding=(9, 8))
        tb_card.pack(fill="x", padx=1, pady=1)
        ttk.Label(tb_card, text="THING BRUSH", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        tb_cb = ttk.Combobox(
            tb_card, textvariable=self._thing_brush_var,
            values=[lbl for _tid, lbl in self._thing_brush_choices],
            state="readonly", width=22,
        )
        tb_cb.pack(fill="x", pady=(0, 3))
        attach_tooltip(tb_cb, "thing_palette")
        tb_btn = ttk.Button(
            tb_card, text="Activate Thing Brush", style="Header.TButton",
            command=lambda: self.set_edit_mode("thing"),
        )
        tb_btn.pack(fill="x")
        attach_tooltip(tb_btn, "edit_thing")

        ttk.Label(
            self._insp_empty_frame,
            text="No Selection",
            style="Section.TLabel",
            font=(self.ui_font, 10, "bold"),
        ).pack(anchor="w", pady=(0, 6))
        ttk.Label(
            self._insp_empty_frame,
            text=(
                "Click any room, archway, foyer, or corridor to inspect.\n\n"
                "Edit bar: Move, Resize (SE corner), +Room, Link, or Thing Brush.\n"
                "Ctrl+C / Ctrl+V copies & pastes rooms. Right-click for quick actions."
            ),
            style="Muted.TLabel",
            justify="left",
            wraplength=240,
        ).pack(anchor="w", pady=(0, 10))
        clr_empty = ttk.Button(
            self._insp_empty_frame,
            text="Clear All Edits",
            style="Dark.TButton",
            command=self._on_clear_all_overrides,
        )
        clr_empty.pack(fill="x", pady=4)
        attach_tooltip(clr_empty, "insp_clear_all")
        self._insp_empty_frame.pack(fill="both", expand=True)

        # Active room scrollable editor (shown when a room is selected)
        self._insp_scroll = _ScrollableFrame(parent)
        self._insp_active_frame = self._insp_scroll.inner
        f = self._insp_active_frame
        f.columnconfigure(1, weight=1)
        r = 0

        # Room header card
        card = ttk.Frame(f, style="Card.TFrame", padding=(8, 7))
        card.grid(row=r, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 6))
        ttk.Label(card, textvariable=self._insp_title_var, style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(card, textvariable=self._insp_meta_var, style="CardMuted.TLabel", wraplength=225, justify="left").pack(anchor="w", pady=(2, 0))
        r += 1

        # Pin toggle
        pin_chk = ttk.Checkbutton(
            f,
            text="Pin Room (Lock on Re-roll)",
            variable=self._insp_pin_var,
            style="Dark.TCheckbutton",
            command=self._on_inspector_pin_toggle,
        )
        pin_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(2, 6))
        attach_tooltip(pin_chk, "insp_pin")
        r += 1

        # Custom Label
        lbl_nm = ttk.Label(f, text="Label", style="Field.TLabel")
        lbl_nm.grid(row=r, column=0, sticky="w", padx=10, pady=3)
        name_entry = ttk.Entry(f, textvariable=self._insp_name_var)
        name_entry.grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=3)
        name_entry.bind("<Return>", lambda _e: self._apply_inspector_override(field="name"))
        name_entry.bind("<FocusOut>", lambda _e: self._apply_inspector_override(field="name"))
        attach_tooltip(lbl_nm, "insp_name")
        attach_tooltip(name_entry, "insp_name")
        r += 1

        # Archetype / Setpiece
        lbl_rl = ttk.Label(f, text="Archetype", style="Field.TLabel")
        lbl_rl.grid(row=r, column=0, sticky="w", padx=10, pady=3)
        self._insp_role_combo = ttk.Combobox(f, textvariable=self._insp_role_var, values=["standard"], state="readonly", width=13)
        self._insp_role_combo.grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=3)
        self._insp_role_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_inspector_override(field="role"))
        attach_tooltip(lbl_rl, "insp_role")
        attach_tooltip(self._insp_role_combo, "insp_role")
        r += 1

        self._insp_role_hint = ttk.Label(f, textvariable=self._insp_role_hint_var, style="Muted.TLabel", wraplength=240)
        self._insp_role_hint.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 2))
        r += 1

        # Theme + Edit shortcut
        lbl_th = ttk.Label(f, text="Theme", style="Field.TLabel")
        lbl_th.grid(row=r, column=0, sticky="w", padx=10, pady=3)
        theme_row = ttk.Frame(f, style="Panel.TFrame")
        theme_row.grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=3)
        self._insp_theme_combo = ttk.Combobox(
            theme_row,
            textvariable=self._insp_theme_var,
            values=["(Auto)", *list_all_theme_names(include_mixed=False)],
            state="readonly",
            width=9,
        )
        self._insp_theme_combo.pack(side="left", fill="x", expand=True)
        self._insp_theme_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_inspector_override(field="theme"))
        th_edit_btn = ttk.Button(theme_row, text="Edit…", style="Header.TButton", width=5, command=self._on_open_theme_editor)
        th_edit_btn.pack(side="right", padx=(3, 0))
        attach_tooltip(lbl_th, "insp_theme")
        attach_tooltip(self._insp_theme_combo, "insp_theme")
        attach_tooltip(th_edit_btn, "theme_edit_btn")
        r += 1

        # Elevation
        ttk.Label(f, text="GEOMETRY & LIGHT", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 3))
        r += 1

        lbl_fl = ttk.Label(f, text="Floor Height", style="Field.TLabel")
        lbl_fl.grid(row=r, column=0, sticky="w", padx=10, pady=3)
        fl_sp = ttk.Spinbox(
            f, from_=-96, to=160, increment=16, textvariable=self._insp_floor_var, width=7,
            command=lambda: self._apply_inspector_override(field="floor"),
        )
        fl_sp.grid(row=r, column=1, sticky="w", padx=(4, 10), pady=3)
        fl_sp.bind("<Return>", lambda _e: self._apply_inspector_override(field="floor"))
        attach_tooltip(lbl_fl, "insp_floor")
        attach_tooltip(fl_sp, "insp_floor")
        r += 1

        lbl_cl = ttk.Label(f, text="Ceil Delta", style="Field.TLabel")
        lbl_cl.grid(row=r, column=0, sticky="w", padx=10, pady=3)
        cl_sp = ttk.Spinbox(
            f, from_=128, to=256, increment=16, textvariable=self._insp_ceil_delta_var, width=7,
            command=lambda: self._apply_inspector_override(field="ceil"),
        )
        cl_sp.grid(row=r, column=1, sticky="w", padx=(4, 10), pady=3)
        cl_sp.bind("<Return>", lambda _e: self._apply_inspector_override(field="ceil"))
        attach_tooltip(lbl_cl, "insp_ceil")
        attach_tooltip(cl_sp, "insp_ceil")
        r += 1

        # Light slider
        lbl_li = ttk.Label(f, text="Light Level", style="Field.TLabel")
        lbl_li.grid(row=r, column=0, sticky="w", padx=10, pady=(5, 1))
        ttk.Label(f, textvariable=self._insp_light_readout, style="Muted.TLabel").grid(row=r, column=1, sticky="e", padx=10, pady=(5, 1))
        r += 1
        light_sc = ttk.Scale(
            f, from_=80, to=248, variable=self._insp_light_var,
            command=lambda v: self._insp_light_readout.set(str(int(round(float(v))))),
        )
        light_sc.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4))
        light_sc.bind("<ButtonRelease-1>", lambda _e: self._apply_inspector_override(field="light"))
        attach_tooltip(lbl_li, "insp_light")
        attach_tooltip(light_sc, "insp_light")
        r += 1

        # Monster scale slider
        lbl_ms = ttk.Label(f, text="Monsters", style="Field.TLabel")
        lbl_ms.grid(row=r, column=0, sticky="w", padx=10, pady=(4, 1))
        ttk.Label(f, textvariable=self._insp_monster_readout, style="Muted.TLabel").grid(row=r, column=1, sticky="e", padx=10, pady=(4, 1))
        r += 1

        def _on_mon_drag(v: str) -> None:
            snapped = round(float(v) * 4.0) / 4.0
            self._insp_monster_readout.set(f"{snapped:.2f}x (Empty)" if snapped == 0 else f"{snapped:.2f}x")

        mon_sc = ttk.Scale(f, from_=0.0, to=2.5, variable=self._insp_monster_var, command=_on_mon_drag)
        mon_sc.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4))
        mon_sc.bind("<ButtonRelease-1>", lambda _e: self._apply_inspector_override(field="monsters"))
        attach_tooltip(lbl_ms, "insp_monsters")
        attach_tooltip(mon_sc, "insp_monsters")
        r += 1

        # Features
        ttk.Label(f, text="FEATURES", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 2))
        r += 1
        self._insp_outdoor_chk = ttk.Checkbutton(
            f, text="Outdoor Sky (F_SKY1)", variable=self._insp_outdoor_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="outdoor"),
        )
        self._insp_outdoor_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        attach_tooltip(self._insp_outdoor_chk, "insp_outdoor")
        r += 1
        self._insp_pillars_chk = ttk.Checkbutton(
            f, text="Interior Pillars", variable=self._insp_pillars_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="pillars"),
        )
        self._insp_pillars_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        attach_tooltip(self._insp_pillars_chk, "insp_pillars")
        r += 1
        self._insp_octagon_chk = ttk.Checkbutton(
            f, text="Octagon Chamfers", variable=self._insp_octagon_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="octagon"),
        )
        self._insp_octagon_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        attach_tooltip(self._insp_octagon_chk, "insp_octagon")
        r += 1

        # Prefab section
        ttk.Label(f, text="PREFAB", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 3))
        r += 1
        pf_row = ttk.Frame(f, style="Panel.TFrame")
        pf_row.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=2)
        self._insp_prefab_combo = ttk.Combobox(pf_row, textvariable=self._insp_prefab_var, values=["(None)"], state="readonly", width=11)
        self._insp_prefab_combo.pack(side="left", fill="x", expand=True)
        pf_apply = ttk.Button(pf_row, text="Apply", style="Header.TButton", width=5, command=self._on_apply_room_prefab)
        pf_apply.pack(side="right", padx=(3, 0))
        attach_tooltip(self._insp_prefab_combo, "insp_prefab")
        attach_tooltip(pf_apply, "insp_prefab")
        r += 1
        pf_save = ttk.Button(
            f, text="Save Room as Prefab…", style="Dark.TButton",
            command=lambda: self._on_open_prefab_library(capture=True),
        )
        pf_save.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(2, 4))
        attach_tooltip(pf_save, "insp_save_pf")
        r += 1

        # Room Action buttons
        ttk.Label(f, text="ACTIONS", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 3))
        r += 1
        btn_wrap = ttk.Frame(f, style="Panel.TFrame")
        btn_wrap.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(2, 12))
        b_rr = ttk.Button(btn_wrap, text="Re-roll This Room", style="Accent.TButton", command=lambda: self._reroll_single_room(self.selected_room_id))
        b_rr.pack(fill="x", pady=2)
        attach_tooltip(b_rr, "insp_reroll")
        vp_row = ttk.Frame(btn_wrap, style="Panel.TFrame")
        vp_row.pack(fill="x", pady=2)
        vp_row.columnconfigure(0, weight=1)
        vp_row.columnconfigure(1, weight=1)
        b_fps = ttk.Button(vp_row, text="FPS Here", style="Dark.TButton", command=lambda: self._fps_jump_to_room(self.selected_room_id))
        b_fps.grid(row=0, column=0, sticky="ew", padx=(0, 2))
        attach_tooltip(b_fps, "view_fps")
        b_ph = ttk.Button(vp_row, text="Play Here", style="Dark.TButton", command=lambda: self._on_play_from_here(room_id=self.selected_room_id))
        b_ph.grid(row=0, column=1, sticky="ew", padx=(2, 0))
        attach_tooltip(b_ph, "play_here_btn")
        cp_row = ttk.Frame(btn_wrap, style="Panel.TFrame")
        cp_row.pack(fill="x", pady=2)
        cp_row.columnconfigure(0, weight=1)
        cp_row.columnconfigure(1, weight=1)
        b_cp = ttk.Button(cp_row, text="Copy Room", style="Dark.TButton", command=lambda: self.copy_room_by_id(self.selected_room_id))
        b_cp.grid(row=0, column=0, sticky="ew", padx=(0, 2))
        attach_tooltip(b_cp, "insp_copy_room")
        b_ps = ttk.Button(cp_row, text="Paste Room", style="Dark.TButton", command=lambda: self.paste_room_at())
        b_ps.grid(row=0, column=1, sticky="ew", padx=(2, 0))
        attach_tooltip(b_ps, "insp_paste_room")
        b_rs = ttk.Button(btn_wrap, text="Reset Room", style="Dark.TButton", command=lambda: self._reset_single_room(self.selected_room_id))
        b_rs.pack(fill="x", pady=2)
        attach_tooltip(b_rs, "insp_reset")
        self._insp_delete_btn = ttk.Button(btn_wrap, text="Delete Room", style="Dark.TButton", command=lambda: self.delete_room_by_id(self.selected_room_id))
        self._insp_delete_btn.pack(fill="x", pady=2)
        attach_tooltip(self._insp_delete_btn, "insp_delete_room")
        b_cl = ttk.Button(btn_wrap, text="Clear All Edits", style="Dark.TButton", command=self._on_clear_all_overrides)
        b_cl.pack(fill="x", pady=2)
        attach_tooltip(b_cl, "insp_clear_all")

        # Corridor / Archway / Foyer Inspector scrollable panel
        self._insp_corridor_scroll = _ScrollableFrame(parent)
        cf = self._insp_corridor_scroll.inner
        cf.columnconfigure(1, weight=1)
        cr = 0
        c_card = ttk.Frame(cf, style="Card.TFrame", padding=(8, 7))
        c_card.grid(row=cr, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 6))
        ttk.Label(c_card, textvariable=self._corr_title_var, style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(c_card, textvariable=self._corr_meta_var, style="CardMuted.TLabel", wraplength=225, justify="left").pack(anchor="w", pady=(2, 0))
        cr += 1

        ttk.Label(cf, text="PASSAGE OPTIONS", style="Section.TLabel").grid(row=cr, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 3))
        cr += 1
        for label, var, choices, field_key, tkey in (
            ("Door Mode", self._corr_door_var, EDGE_DOOR_MODES, "door_mode", "corr_door"),
            ("Key Lock", self._corr_lock_var, EDGE_KEY_LOCKS, "key_lock", "corr_lock"),
            ("Elevation Mech", self._corr_lift_var, EDGE_LIFT_MODES, "lift_mode", "corr_lift"),
            ("Security Bar", self._corr_bar_var, EDGE_BAR_MODES, "switch_bar", "corr_bar"),
        ):
            clb = ttk.Label(cf, text=label, style="Field.TLabel")
            clb.grid(row=cr, column=0, sticky="w", padx=10, pady=4)
            cb = ttk.Combobox(cf, textvariable=var, values=list(choices), state="readonly", width=13)
            cb.grid(row=cr, column=1, sticky="ew", padx=(4, 10), pady=4)
            cb.bind("<<ComboboxSelected>>", lambda _e, fk=field_key: self._apply_corridor_override(fk))
            attach_tooltip(clb, tkey)
            attach_tooltip(cb, tkey)
            cr += 1

        ttk.Label(cf, textvariable=self._corr_warn_var, foreground=GOLD, background=BG_PANEL, font=(self.ui_font, 8), wraplength=240, justify="left").grid(
            row=cr, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 4)
        )
        cr += 1
        c_btns = ttk.Frame(cf, style="Panel.TFrame")
        c_btns.grid(row=cr, column=0, columnspan=2, sticky="ew", padx=10, pady=(8, 12))
        c_rs = ttk.Button(c_btns, text="Reset Passage", style="Dark.TButton", command=self._reset_selected_corridor)
        c_rs.pack(fill="x", pady=2)
        attach_tooltip(c_rs, "corr_reset")
        c_cl = ttk.Button(c_btns, text="Clear All Edits", style="Dark.TButton", command=self._on_clear_all_overrides)
        c_cl.pack(fill="x", pady=2)
        attach_tooltip(c_cl, "insp_clear_all")


    def _toggle_inspector(self) -> None:
        self._inspector_visible = not self._inspector_visible
        if self._inspector_visible:
            target = getattr(self, "_center_frame", None)
            if target is not None:
                self._inspector_panel.pack(side="right", fill="y", before=target)
                self._inspector_divider.pack(side="right", fill="y", before=target)
            else:
                self._inspector_panel.pack(side="right", fill="y")
                self._inspector_divider.pack(side="right", fill="y")
        else:
            self._inspector_panel.pack_forget()
            self._inspector_divider.pack_forget()
        self._redraw_map()


    def _reset_designer_overrides(self) -> None:
        self.config.variation_seed = 0
        self.config.clear_map_overrides(None)
        self.selected_room_id = None
        self.selected_edge_key = None
        self._update_counts_label()
        self._populate_inspector()


    def _room_by_id(self, room_id: int | None) -> RoomMeta | None:
        if room_id is None:
            return None
        gm = self._active_map()
        if not gm:
            return None
        for rm in gm.map_data.rooms:
            if rm.room_id == room_id:
                return rm
        return None


    def _corridor_by_key(self, edge_key: str | None) -> dict[str, Any] | None:
        if not edge_key:
            return None
        gm = self._active_map()
        if not gm:
            return None
        for cm in gm.map_data.corridor_meta:
            if cm["edge_key"] == edge_key:
                return cm
        return None


    def _ensure_override(self, room_id: int) -> RoomOverride:
        r_ov = self.config.get_room_overrides(self.active_map_index)
        ov = r_ov.get(room_id)
        if ov is None:
            ov = RoomOverride(room_id=room_id)
            self.config.set_room_override(self.active_map_index, ov)
        return ov


    def _snapshot_room_into_override(self, rm: RoomMeta, pinned: bool = True) -> RoomOverride:
        ov = self._ensure_override(rm.room_id)
        ov.pinned = pinned
        if rm.role not in PROTECTED_ROOM_ROLES and ov.role is None:
            ov.role = rm.role
        if ov.theme_name is None:
            ov.theme_name = rm.theme_name
        if ov.floor_h is None:
            ov.floor_h = int(round(rm.floor_h / 16.0)) * 16
        if ov.ceil_delta is None:
            ov.ceil_delta = max(128, min(256, int(round((rm.ceil_h - rm.floor_h) / 16.0)) * 16))
        if ov.light is None:
            ov.light = rm.light
        if ov.is_outdoor is None and rm.role not in ("secret", "spiral_tower"):
            ov.is_outdoor = rm.is_outdoor
        if ov.has_pillars is None and rm.role not in ("secret", "spiral_tower", "nukage_bridge"):
            ov.has_pillars = rm.has_pillars
        if ov.is_octagon is None and rm.role not in ("secret", "spiral_tower", "nukage_bridge", "computer_lab"):
            ov.is_octagon = rm.is_octagon
        if ov.prefab_name is None and rm.prefab_name:
            ov.prefab_name = rm.prefab_name
        ov.normalize()
        return ov


    def select_room(self, room_id: int | None) -> None:
        self.selected_room_id = room_id
        if room_id is not None:
            self.selected_edge_key = None
        self._populate_inspector()
        self._redraw_map()


    def select_corridor(self, edge_key: str | None) -> None:
        self.selected_edge_key = edge_key
        if edge_key is not None:
            self.selected_room_id = None
        self._populate_inspector()
        self._redraw_map()


    @staticmethod
    def _conn_display_name(cm: dict[str, Any]) -> str:
        ct = str(cm.get("connection_type", "corridor")).lower()
        return {"archway": "Archway", "threshold": "Threshold", "foyer": "Foyer", "diagonal": "Diagonal Passage"}.get(ct, "Corridor")


    def _populate_inspector(self) -> None:
        self._update_counts_label()
        rm = self._room_by_id(self.selected_room_id)
        cm = self._corridor_by_key(self.selected_edge_key) if rm is None else None

        if rm is None and cm is None:
            self._insp_header_var.set("INSPECTOR")
            self._insp_scroll.pack_forget()
            self._insp_corridor_scroll.pack_forget()
            self._insp_empty_frame.pack(fill="both", expand=True)
            return

        self._insp_empty_frame.pack_forget()

        if cm is not None:
            cname = self._conn_display_name(cm)
            self._insp_header_var.set(f"{cname.upper()} INSPECTOR")
            self._insp_scroll.pack_forget()
            self._insp_corridor_scroll.pack(fill="both", expand=True)
            self._inspector_loading = True
            try:
                e_ov = self.config.get_edge_overrides(self.active_map_index).get(cm["edge_key"])
                self._corr_title_var.set(f"{cname} #{cm['room_a']} ↔ #{cm['room_b']}")
                lock_txt = cm["key_color"].title() if cm.get("key_color") else "None"
                mech_bits = []
                if cm.get("has_lift"):
                    mech_bits.append("Lift")
                if cm.get("has_bar"):
                    mech_bits.append("Bar")
                if cm.get("door_count"):
                    mech_bits.append(f"{cm['door_count']} Door(s)")
                mech_txt = ", ".join(mech_bits) or "Open"
                self._corr_meta_var.set(
                    f"{cm['room_a_name']} ↔ {cm['room_b_name']}\n"
                    f"Type: {cm['kind'].upper()} • Width: {cm['width_units']}u • Δh: {cm['elev_delta']:+d}\n"
                    f"Key: {lock_txt} • {mech_txt}"
                )
                self._corr_door_var.set(e_ov.door_mode if e_ov else "auto")
                self._corr_lock_var.set(e_ov.key_lock if e_ov else "auto")
                self._corr_lift_var.set(e_ov.lift_mode if e_ov else "auto")
                self._corr_bar_var.set(e_ov.switch_bar if e_ov else "auto")
                self._corr_warn_var.set(cm.get("warning") or "")
            finally:
                self._inspector_loading = False
            return

        # Room Inspector mode
        assert rm is not None
        self._insp_header_var.set("ROOM INSPECTOR")
        self._insp_corridor_scroll.pack_forget()
        self._insp_scroll.pack(fill="both", expand=True)

        self._inspector_loading = True
        try:
            ov = self.config.get_room_overrides(self.active_map_index).get(rm.room_id)
            pin_state = bool(ov.pinned) if ov is not None else bool(rm.pinned)
            w_u = rm.width_cells * 32
            h_u = rm.height_cells * 32
            pf_note = f"\nPrefab: {rm.prefab_name}" if rm.prefab_name else ""
            self._insp_title_var.set(f"{rm.name}  (#{rm.room_id})")
            self._insp_meta_var.set(f"Zone {rm.zone}  •  {w_u}×{h_u}  •  Role: {rm.role}\nFloor {rm.floor_h} .. Ceil {rm.ceil_h}  •  Light {rm.light}{pf_note}")
            self._insp_pin_var.set(pin_state)
            self._insp_name_var.set(ov.custom_name if (ov and ov.custom_name) else rm.name)

            if rm.role in PROTECTED_ROOM_ROLES:
                self._insp_role_combo.configure(values=[rm.role], state="disabled")
                self._insp_role_var.set(rm.role)
                self._insp_role_hint_var.set("Protected progression role (cannot change).")
            else:
                compat = compatible_roles_for_room(rm.width_cells, rm.height_cells)
                self._insp_role_combo.configure(values=compat, state="readonly")
                self._insp_role_var.set(rm.role if rm.role in compat else "standard")
                self._insp_role_hint_var.set("")

            self._refresh_theme_combos()
            self._insp_theme_var.set(ov.theme_name if (ov and ov.theme_name) else "(Auto)")
            compat_pf = compatible_prefabs_for_room(rm.width_cells, rm.height_cells)
            self._insp_prefab_combo.configure(values=["(None)", *compat_pf])
            self._insp_prefab_var.set(rm.prefab_name if (rm.prefab_name in compat_pf) else "(None)")

            self._insp_floor_var.set(rm.floor_h)
            self._insp_ceil_delta_var.set(max(128, min(256, rm.ceil_h - rm.floor_h)))
            self._insp_light_var.set(rm.light)
            self._insp_light_readout.set(str(rm.light))

            m_scale = ov.monster_scale if ov is not None else 1.0
            self._insp_monster_var.set(m_scale)
            self._insp_monster_readout.set(f"{m_scale:.2f}x (Empty)" if m_scale == 0 else f"{m_scale:.2f}x")

            self._insp_outdoor_var.set(rm.is_outdoor)
            self._insp_pillars_var.set(rm.has_pillars)
            self._insp_octagon_var.set(rm.is_octagon)

            _self_struct_roles = (
                "secret", "spiral_tower", "nukage_bridge", "overlook_hall", "boss_arena",
                "grand_plaza", "concentric_ring", "cross_bridge_hall",
                "watchtower_court", "flared_bastion", "causeway_nave",
                "cavern", "rotunda", "balcony_court",
            )
            self._insp_outdoor_chk.configure(
                state="disabled" if rm.role in ("secret", "spiral_tower", "causeway_nave", "cavern") else "normal"
            )
            self._insp_pillars_chk.configure(
                state="disabled"
                if (rm.is_boss_arena or rm.role in _self_struct_roles)
                else "normal"
            )
            self._insp_octagon_chk.configure(
                state="disabled"
                if (rm.is_boss_arena or rm.role in (_self_struct_roles + ("computer_lab",)))
                else "normal"
            )
            if hasattr(self, "_insp_delete_btn"):
                self._insp_delete_btn.configure(state="normal" if self._can_delete_room(rm) else "disabled")
        finally:
            self._inspector_loading = False


    def _apply_corridor_override(self, _field: str = "") -> None:
        if self._inspector_loading or not self.selected_edge_key:
            return
        cm = self._corridor_by_key(self.selected_edge_key)
        if cm is None:
            return
        self._push_undo_snapshot()
        ov = EdgeOverride(
            room_a=cm["room_a"],
            room_b=cm["room_b"],
            door_mode=self._corr_door_var.get(),
            key_lock=self._corr_lock_var.get(),
            lift_mode=self._corr_lift_var.get(),
            switch_bar=self._corr_bar_var.get(),
        ).normalize()
        self.config.set_edge_override(self.active_map_index, ov)
        self._update_counts_label()
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self.trigger_generate(immediate=True)


    def _reset_selected_corridor(self) -> None:
        if not self.selected_edge_key:
            return
        self._push_undo_snapshot()
        self.config.remove_edge_override(self.active_map_index, self.selected_edge_key)
        self._preserve_camera = True
        self._update_counts_label()
        self.trigger_generate(immediate=True)


    def _on_apply_room_prefab(self) -> None:
        chosen = self._insp_prefab_var.get().strip()
        rm = self._room_by_id(self.selected_room_id)
        if rm is None:
            return
        if rm.role in PROTECTED_ROOM_ROLES and chosen != "(None)":
            messagebox.showinfo("Protected Room", "Cannot stamp a prefab onto Start, Exit, Key Shrine, or Secret rooms.")
            return
        self._stamp_prefab_on_room(rm.room_id, None if chosen == "(None)" else chosen)


    def _stamp_prefab_on_room(self, room_id: int, prefab_name: str | None) -> None:
        self._push_undo_snapshot()
        ov = self._ensure_override(room_id)
        ov.prefab_name = prefab_name
        if prefab_name:
            pf = get_prefab(prefab_name)
            if pf is not None:
                ov.role = pf.role
                ov.theme_name = pf.theme_name
                ov.ceil_delta = pf.ceil_delta
                ov.light = pf.light
                ov.monster_scale = pf.monster_scale
                ov.is_outdoor = pf.is_outdoor
                ov.has_pillars = pf.has_pillars
                ov.is_octagon = pf.is_octagon
                ov.custom_name = pf.display_name
                if prefab_name in CUSTOM_PREFABS:
                    self.config.custom_prefabs[prefab_name] = prefab_to_dict(CUSTOM_PREFABS[prefab_name])
        ov.normalize()
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.trigger_generate(immediate=True)


    def _on_inspector_pin_toggle(self) -> None:
        if self._inspector_loading:
            return
        rm = self._room_by_id(self.selected_room_id)
        if rm is None:
            return
        self._push_undo_snapshot()
        want_pin = bool(self._insp_pin_var.get())
        if want_pin:
            self._snapshot_room_into_override(rm, pinned=True)
            rm.pinned = True
        else:
            ov = self.config.get_room_overrides(self.active_map_index).get(rm.room_id)
            if ov is not None:
                ov.pinned = False
            rm.pinned = False
        self._update_counts_label()
        self._redraw_map()


    def _apply_inspector_override(self, field: str = "all") -> None:
        if self._inspector_loading:
            return
        rm = self._room_by_id(self.selected_room_id)
        if rm is None:
            return
        pre_snap = None
        if not self._in_history_restore:
            try:
                pre_snap = self._capture_history_snapshot()
            except Exception:
                pre_snap = None
        ov = self._ensure_override(rm.room_id)
        changed = False

        if field == "name":
            new_name = self._insp_name_var.get().strip()
            if new_name == rm.name and not ov.custom_name:
                return
            ov.custom_name = new_name if (new_name and new_name != rm.name) else (new_name or None)
            changed = True
        elif field == "role":
            if rm.role not in PROTECTED_ROOM_ROLES:
                ov.role = self._insp_role_var.get()
                ov.is_outdoor = None
                ov.has_pillars = None
                ov.is_octagon = None
                changed = True
        elif field == "theme":
            chosen = self._insp_theme_var.get().strip()
            ov.theme_name = None if chosen in ("", "(Auto)") else chosen.lower()
            if ov.theme_name and ov.theme_name in CUSTOM_THEMES:
                self.config.custom_themes[ov.theme_name] = theme_to_dict(CUSTOM_THEMES[ov.theme_name])
            changed = True
        elif field == "floor":
            try:
                ov.floor_h = int(self._insp_floor_var.get())
                changed = True
            except (ValueError, tk.TclError):
                return
        elif field == "ceil":
            try:
                ov.ceil_delta = int(self._insp_ceil_delta_var.get())
                changed = True
            except (ValueError, tk.TclError):
                return
        elif field == "light":
            val = int(round(float(self._insp_light_var.get())))
            self._insp_light_readout.set(str(val))
            ov.light = val
            changed = True
        elif field == "monsters":
            val = round(float(self._insp_monster_var.get()) * 4.0) / 4.0
            self._insp_monster_var.set(val)
            self._insp_monster_readout.set(f"{val:.2f}x (Empty)" if val == 0 else f"{val:.2f}x")
            ov.monster_scale = val
            changed = True
        elif field == "outdoor":
            ov.is_outdoor = bool(self._insp_outdoor_var.get())
            changed = True
        elif field == "pillars":
            ov.has_pillars = bool(self._insp_pillars_var.get())
            changed = True
        elif field == "octagon":
            ov.is_octagon = bool(self._insp_octagon_var.get())
            changed = True

        if changed:
            if pre_snap is not None:
                self._undo_stack.append(pre_snap)
                if len(self._undo_stack) > 40:
                    self._undo_stack = self._undo_stack[-40:]
                self._redo_stack.clear()
                self._update_history_buttons()
            ov.normalize()
            self._update_counts_label()
            self._preserve_camera = True
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=True)


    def _reroll_single_room(self, room_id: int | None) -> None:
        rm = self._room_by_id(room_id)
        if rm is None:
            return
        self._push_undo_snapshot()
        self._room_reroll_counter += 1
        r_rng = random.Random(self.config.seed ^ (room_id * 7919) ^ (self._room_reroll_counter * 104729))
        ov = self._ensure_override(rm.room_id)
        if rm.role not in PROTECTED_ROOM_ROLES:
            compat = compatible_roles_for_room(rm.width_cells, rm.height_cells)
            alts = [c for c in compat if c != rm.role] or compat
            ov.role = r_rng.choice(alts)
            ov.prefab_name = None
            ov.is_outdoor = None
            ov.has_pillars = None
            ov.is_octagon = None
            ov.custom_name = None
        ov.light = r_rng.randrange(112, 216, 16)
        ov.floor_h = r_rng.randrange(-32, 65, 16)
        ov.ceil_delta = r_rng.choice((128, 144, 160, 192))
        ov.normalize()
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.trigger_generate(immediate=True)


    def _reset_single_room(self, room_id: int | None) -> None:
        if room_id is None:
            return
        self._push_undo_snapshot()
        self.config.remove_room_override(self.active_map_index, room_id)
        self._preserve_camera = True
        self._update_counts_label()
        self.trigger_generate(immediate=True)


    def _on_clear_all_overrides(self) -> None:
        self._push_undo_snapshot()
        self.config.clear_map_overrides(self.active_map_index)
        if self.active_map_index == 0:
            self.config.variation_seed = 0
        self._link_src_room_id = None
        self._move_drag = None
        self._preserve_camera = True
        self._update_counts_label()
        self._populate_inspector()
        self.trigger_generate(immediate=True)


    def _on_verify_walkability(self) -> Any:
        if not self.current_wad or not self.current_wad.wad_bytes:
            self._walkability_var.set("Generate a map first.")
            return None
        rep = verify_walkability(self.current_wad.wad_bytes, game=self.config.game)
        self._walkability_var.set(rep.summary())
        self.status_var.set(rep.summary())
        return rep

