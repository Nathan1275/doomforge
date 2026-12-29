"""Left-dock 5-tab card-based controls builder mixin (Phase 23)."""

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
    MUTATORS,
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


class TabsBuilderMixin:
    def _make_card(self, parent: ttk.Frame, title: str, row: int) -> tuple[ttk.Frame, int]:
        outer = tk.Frame(parent, bg=BORDER)
        outer.grid(row=row, column=0, columnspan=2, sticky="ew", padx=7, pady=(6, 1))
        card = ttk.Frame(outer, style="Card.TFrame", padding=(8, 6))
        card.pack(fill="x", padx=1, pady=1)
        card.columnconfigure(1, weight=1)
        ttk.Label(card, text=title.upper(), style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        return card, row + 1


    def _add_section(self, parent: ttk.Frame, title: str, row: int) -> int:
        ttk.Label(parent, text=title.upper(), style="Section.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 3)
        )
        return row + 1


    def _add_combo(
        self,
        parent: ttk.Frame,
        label: str,
        var_key: str,
        values: tuple[Any, ...] | list[Any],
        row: int,
        on_change: Any = None,
        tip_key: str | None = None,
        in_card: bool = True,
    ) -> tuple[ttk.Combobox, int]:
        lbl_style = "CardField.TLabel" if in_card else "Field.TLabel"
        lbl = ttk.Label(parent, text=label, style=lbl_style)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 6) if in_card else 10, pady=3)
        cb = ttk.Combobox(parent, textvariable=self._vars[var_key], values=list(values), state="readonly", width=13)
        cb.grid(row=row, column=1, sticky="ew", padx=0 if in_card else (4, 10), pady=3)

        def _cb(_e: Any) -> None:
            if on_change:
                on_change()
            if var_key in ("game", "size", "layout"):
                self._reset_designer_overrides()
                self._preserve_camera = False
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        cb.bind("<<ComboboxSelected>>", _cb)
        tk_name = tip_key if tip_key is not None else var_key
        attach_tooltip(lbl, tk_name)
        attach_tooltip(cb, tk_name)
        return cb, row + 1


    def _add_check(
        self,
        parent: ttk.Frame,
        label: str,
        var_key: str,
        row: int,
        tip_key: str | None = None,
        in_card: bool = True,
    ) -> int:
        def _cmd() -> None:
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        chk_style = "Card.TCheckbutton" if in_card else "Dark.TCheckbutton"
        chk = ttk.Checkbutton(parent, text=label, variable=self._vars[var_key], style=chk_style, command=_cmd)
        chk.grid(row=row, column=0, columnspan=2, sticky="w", padx=0 if in_card else 10, pady=2)
        attach_tooltip(chk, tip_key if tip_key is not None else var_key)
        return row + 1


    def _add_spin(
        self,
        parent: ttk.Frame,
        label: str,
        var_key: str,
        lo: int,
        hi: int,
        row: int,
        tip_key: str | None = None,
        in_card: bool = True,
    ) -> tuple[ttk.Spinbox, int]:
        lbl_style = "CardField.TLabel" if in_card else "Field.TLabel"
        lbl = ttk.Label(parent, text=label, style=lbl_style)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 6) if in_card else 10, pady=3)

        def _chg() -> None:
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        sp = ttk.Spinbox(parent, from_=lo, to=hi, textvariable=self._vars[var_key], width=8, command=_chg)
        sp.grid(row=row, column=1, sticky="w", padx=0 if in_card else (4, 10), pady=3)
        sp.bind("<Return>", lambda _e: _chg())
        tk_name = tip_key if tip_key is not None else var_key
        attach_tooltip(lbl, tk_name)
        attach_tooltip(sp, tk_name)
        return sp, row + 1


    def _apply_mechanics_preset(self, enable_all: bool) -> None:
        self._push_undo_snapshot()
        if enable_all:
            vals = {
                "include_lifts": True,
                "include_teleporters": True,
                "include_switch_bars": True,
                "include_bridges": True,
                "include_hazards": True,
                "include_traps": True,
                "include_crushers": True,
                "include_setpieces": True,
                "include_boss_arena": True,
                "include_secret_exits": True,
                "include_walkover_traps": True,
                "include_remote_switches": True,
            }
        else:
            vals = {
                "include_lifts": True,
                "include_teleporters": False,
                "include_switch_bars": False,
                "include_bridges": False,
                "include_hazards": True,
                "include_traps": True,
                "include_crushers": False,
                "include_setpieces": True,
                "include_boss_arena": False,
                "include_secret_exits": False,
                "include_walkover_traps": False,
                "include_remote_switches": False,
            }
        for k, v in vals.items():
            self._vars[k].set(v)
        self.preset_var.set("Custom")
        self.trigger_generate(immediate=False)


    def _build_tab_world(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="World")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        # Card 1: Game & WAD
        c1, r = self._make_card(f, "Game & WAD", r)
        cr = 1
        _, cr = self._add_combo(c1, "Target Game", "game", GAMES, cr, on_change=self._update_map_count_limit)
        self.map_count_spin, cr = self._add_spin(c1, "Map Count", "map_count", 1, 32, cr)
        self.episode_combo, cr = self._add_combo(c1, "Episode (Doom I)", "episode", (1, 2, 3, 4), cr)
        wl = ttk.Label(c1, text="WAD Title", style="CardField.TLabel")
        wl.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        we = ttk.Entry(c1, textvariable=self._vars["wad_title"])
        we.grid(row=cr, column=1, sticky="ew", pady=3)
        attach_tooltip(wl, "wad_title")
        attach_tooltip(we, "wad_title")
        cr += 1
        ttk.Label(c1, textvariable=self._campaign_status_var, style="CardMuted.TLabel", wraplength=280).grid(
            row=cr, column=0, columnspan=2, sticky="w", pady=(4, 2)
        )
        cr += 1
        cb_btn = ttk.Button(c1, text="Campaign Builder…", style="Dark.TButton", command=self._on_open_campaign_editor)
        cb_btn.grid(row=cr, column=0, columnspan=2, sticky="ew", pady=(2, 4))
        attach_tooltip(cb_btn, "campaign_btn")
        cr += 1
        cr = self._add_check(c1, "Bundle Title & Level Graphics", "bundle_title_graphics", cr)
        cr = self._add_check(c1, "Bundle Procedural Skies (RSKY/SKY)", "bundle_skies", cr)
        cr = self._add_check(c1, "Bundle DeHackEd Map Names", "bundle_dehacked", cr)
        cr = self._add_check(c1, "Bundle Adaptive MIDI Music", "bundle_music", cr)

        # Card 2: Layout & Style
        c2, r = self._make_card(f, "Layout & Style", r)
        cr = 1
        _, cr = self._add_combo(c2, "Map Size", "size", MAP_SIZES, cr)

        th_lbl = ttk.Label(c2, text="Theme", style="CardField.TLabel")
        th_lbl.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        th_row = ttk.Frame(c2, style="Card.TFrame")
        th_row.grid(row=cr, column=1, sticky="ew", pady=3)
        self.theme_combo = ttk.Combobox(
            th_row, textvariable=self._vars["theme"],
            values=list_all_theme_names(include_mixed=True), state="readonly", width=10,
        )
        self.theme_combo.pack(side="left", fill="x", expand=True)
        self.theme_combo.bind(
            "<<ComboboxSelected>>",
            lambda _e: (self.preset_var.set("Custom"), self.trigger_generate(immediate=False)),
        )
        th_edit = ttk.Button(th_row, text="Edit…", style="Header.TButton", width=5, command=self._on_open_theme_editor)
        th_edit.pack(side="right", padx=(3, 0))
        attach_tooltip(th_lbl, "theme")
        attach_tooltip(self.theme_combo, "theme")
        attach_tooltip(th_edit, "theme_edit_btn")
        cr += 1

        layout_cb, cr = self._add_combo(c2, "Layout Style", "layout", LAYOUT_STYLES, cr)
        layout_cb.configure(width=21)
        _, cr = self._add_combo(c2, "Passage Width", "corridor_width", CORRIDOR_WIDTHS, cr)

        lf_lbl = ttk.Label(c2, text="Loop Factor", style="CardField.TLabel")
        lf_lbl.grid(row=cr, column=0, sticky="w", pady=(5, 1))
        self.loop_val_label = ttk.Label(c2, text="0.25", style="CardMuted.TLabel")
        self.loop_val_label.grid(row=cr, column=1, sticky="e", pady=(5, 1))
        attach_tooltip(lf_lbl, "loop_factor")
        cr += 1

        def _on_loop(v: str) -> None:
            self.loop_val_label.configure(text=f"{round(float(v), 2):.2f}")

        sc = ttk.Scale(c2, from_=0.0, to=1.0, variable=self._vars["loop_factor"], style="Card.Horizontal.TScale", command=_on_loop)
        sc.grid(row=cr, column=0, columnspan=2, sticky="ew", pady=(0, 3))
        sc.bind("<ButtonRelease-1>", lambda _e: (self.preset_var.set("Custom"), self.trigger_generate(immediate=False)))
        attach_tooltip(sc, "loop_factor")

        # Card 3: Presets & Seeds
        c3, r = self._make_card(f, "Presets & Seeds", r)
        sb_btn = ttk.Button(c3, text="Batch Seed Browser…", style="Dark.TButton", command=self._open_seed_browser)
        sb_btn.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(2, 3))
        attach_tooltip(sb_btn, "seed_browser_btn")
        pr_row = ttk.Frame(c3, style="Card.TFrame")
        pr_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 2))
        pr_row.columnconfigure(0, weight=1)
        pr_row.columnconfigure(1, weight=1)
        sv_btn = ttk.Button(pr_row, text="Save Preset…", style="Header.TButton", command=self._on_save_preset)
        sv_btn.grid(row=0, column=0, sticky="ew", padx=(0, 2))
        attach_tooltip(sv_btn, "save_preset_btn")
        ld_btn = ttk.Button(pr_row, text="Load Preset…", style="Header.TButton", command=self._on_load_preset)
        ld_btn.grid(row=0, column=1, sticky="ew", padx=(2, 0))
        attach_tooltip(ld_btn, "load_preset_btn")

        ttk.Label(
            f,
            text="Hover any control for help.\nDirect shared-wall wings minimize long hallways.",
            style="Muted.TLabel",
            justify="left",
        ).grid(row=r, column=0, sticky="w", padx=10, pady=(8, 12))


    def _build_tab_architecture(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Arch")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        c1, r = self._make_card(f, "Structure & Atmosphere", r)
        cr = 1
        _, cr = self._add_combo(c1, "Room Detail", "room_detail", ROOM_DETAILS, cr)
        _, cr = self._add_combo(c1, "Verticality", "verticality", VERTICALITIES, cr)
        _, cr = self._add_combo(c1, "Door Frequency", "door_frequency", DOOR_FREQUENCIES, cr)
        _, cr = self._add_combo(c1, "Lighting Mood", "lighting", LIGHTING_MOODS, cr)
        _, cr = self._add_combo(c1, "Decorations", "decoration_density", DECORATION_DENSITIES, cr)

        c2, r = self._make_card(f, "Room Shapes & Details", r)
        cr = 1
        cr = self._add_check(c2, "Shaped Rooms (Bevel / L / T / Z / Cross)", "include_shaped_rooms", cr)
        cr = self._add_check(c2, "Octagonal Chambers", "include_octagons", cr)
        cr = self._add_check(c2, "Interior Symmetrical Pillars", "include_pillars", cr)
        cr = self._add_check(c2, "Outdoor Sky Courtyards (F_SKY1)", "include_outdoor", cr)
        cr = self._add_check(c2, "Courtyard Battlements / Parapets", "include_parapets", cr)
        cr = self._add_check(c2, "Recessed Lookout Windows", "include_windows", cr)
        cr = self._add_check(c2, "Dynamic Lighting (Flicker / Blink / Glow)", "include_dynamic_lights", cr)
        cr = self._add_check(c2, "Organic Caverns (Natural Rock Caves)", "include_caverns", cr)
        cr = self._add_check(c2, "Circular Rotundas (Arc Stairs + Oculus)", "include_rotundas", cr)
        cr = self._add_check(c2, "Balcony Courtyards (+48u Sniper Ring)", "include_balconies", cr)
        cr = self._add_check(c2, "Key Door Framing & Beacon Torches", "include_key_door_framing", cr)
        cr = self._add_check(c2, "Windowed Monster Cages & Consoles", "include_monster_cages", cr)
        cr = self._add_check(c2, "Environmental Vignettes (Corpses/Blood)", "include_vignettes", cr)
        pf_btn = ttk.Button(c2, text="Prefab Library…", style="Dark.TButton", command=self._on_open_prefab_library)
        pf_btn.grid(row=cr, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        attach_tooltip(pf_btn, "prefabs_btn")


    def _build_tab_mechanics(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Mech")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        c0, r = self._make_card(f, "Format & Boom/MBF21/UDMF", r)
        cr = 1
        _, cr = self._add_combo(c0, "Map Format", "map_format", MAP_FORMATS, cr)
        cr = self._add_check(c0, "Conveyor Belts (253)", "include_boom_conveyors", cr)
        cr = self._add_check(c0, "Translucent Glass Windows (260)", "include_boom_translucent", cr)
        cr = self._add_check(c0, "Silent Teleporters (208)", "include_boom_silent_tp", cr)
        cr = self._add_check(c0, "Voodoo-Doll Multi-Wave Ambushes", "include_boom_voodoo", cr)
        cr = self._add_check(c0, "UDMF 3D Floors / Bridges (160)", "include_udmf_3d_floors", cr)
        cr = self._add_check(c0, "UDMF Multi-Story Overpasses", "include_udmf_overpasses", cr)
        cr = self._add_check(c0, "UDMF Swimmable 3D Water Pools", "include_udmf_water_pools", cr)
        cr = self._add_check(c0, "UDMF Sloped Ramps (181)", "include_udmf_slopes", cr)
        cr = self._add_check(c0, "UDMF Colored Lighting & Fog", "include_udmf_colored_lights", cr)
        cr = self._add_check(c0, "UDMF Dynamic Point Lights (9800)", "include_udmf_dynamic_lights", cr)

        c1, r = self._make_card(f, "Traversal & Locks", r)
        cr = 1
        cr = self._add_check(c1, "Corridor Lifts / Elevators", "include_lifts", cr)
        cr = self._add_check(c1, "Teleporter Pairs (Same Sub-Zone)", "include_teleporters", cr)
        cr = self._add_check(c1, "Switch-Operated Security Bars", "include_switch_bars", cr)
        cr = self._add_check(c1, "Hazard Bridges (S1 20)", "include_bridges", cr)
        cr = self._add_check(c1, "Remote Switch Vaults (S1 103)", "include_remote_switches", cr)
        cr = self._add_check(c1, "One-Way Dropoff Shortcuts", "include_oneway_shortcuts", cr)
        cr = self._add_check(c1, "Multi-Switch Sequence Locks", "include_multi_switches", cr)
        cr = self._add_check(c1, "Secret Exit Switch (S1 51)", "include_secret_exits", cr)

        c2, r = self._make_card(f, "Hazards, Traps & Setpieces", r)
        cr = 1
        cr = self._add_check(c2, "Damaging Hazard Pits (Nukage/Lava)", "include_hazards", cr)
        cr = self._add_check(c2, "Vanilla Teleport Ambush Waves", "include_teleport_waves", cr)
        cr = self._add_check(c2, "Ambush Trap Closets", "include_traps", cr)
        cr = self._add_check(c2, "Lowering Wall Traps (W1 38)", "include_walkover_traps", cr)
        cr = self._add_check(c2, "Crushing Ceilings (WR 73)", "include_crushers", cr)
        cr = self._add_check(c2, "Setpiece Rooms (Arenas, Towers, Labs)", "include_setpieces", cr)
        cr = self._add_check(c2, "Boss Arena Finale Setpiece", "include_boss_arena", cr)

        qrow = ttk.Frame(f, style="Panel.TFrame")
        qrow.grid(row=r, column=0, sticky="ew", padx=7, pady=(8, 4))
        qrow.columnconfigure(0, weight=1)
        qrow.columnconfigure(1, weight=1)
        b_all = ttk.Button(qrow, text="Enable All", style="Dark.TButton", command=lambda: self._apply_mechanics_preset(True))
        b_all.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        attach_tooltip(b_all, "mech_enable_all")
        b_cls = ttk.Button(qrow, text="Classic Vanilla", style="Dark.TButton", command=lambda: self._apply_mechanics_preset(False))
        b_cls.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        attach_tooltip(b_cls, "mech_classic")
        r += 1

        ttk.Label(
            f,
            text="Vanilla uses universal Doom I & II specials.\nBoom/MBF21 unlock conveyors, 242 water, 260 glass & voodoo scripts.",
            style="Muted.TLabel",
            justify="left",
        ).grid(row=r, column=0, sticky="w", padx=10, pady=(8, 12))


    def _build_tab_combat(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Combat")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        c1, r = self._make_card(f, "Progression & AI", r)
        cr = 1
        _, cr = self._add_combo(c1, "Game Mode", "game_mode", GAME_MODES, cr)
        _, cr = self._add_combo(c1, "Mutator", "mutator", MUTATORS, cr)
        _, cr = self._add_spin(c1, "Key Locks (0–3)", "key_count", 0, 3, cr)
        _, cr = self._add_spin(c1, "Secret Rooms (0–5)", "secret_count", 0, 5, cr)
        cr = self._add_check(c1, "Sound Blocking & Ambush AI", "include_sound_blocking", cr)
        cr = self._add_check(c1, "Progressive Difficulty", "progressive_difficulty", cr)

        c2, r = self._make_card(f, "Enemies", r)
        cr = 1
        _, cr = self._add_combo(c2, "Monster Density", "monster_density", MONSTER_DENSITIES, cr)
        _, cr = self._add_combo(c2, "Monster Tier", "monster_tier", MONSTER_TIERS, cr)
        cr = self._add_check(c2, "Allow Huge Bosses (Cyber/Spider)", "allow_cyber_spider", cr)

        c3, r = self._make_card(f, "Supplies & Multiplayer", r)
        cr = 1
        _, cr = self._add_combo(c3, "Ammo Balance", "ammo_balance", AMMO_BALANCES, cr)
        _, cr = self._add_combo(c3, "Health / Armor", "health_balance", HEALTH_BALANCES, cr)
        cr = self._add_check(c3, "Explosive Barrels (Clustered)", "include_barrels", cr)
        cr = self._add_check(c3, "Co-op Starts (Players 2–4)", "include_coop_starts", cr)
        cr = self._add_check(c3, "Deathmatch Arena Starts", "include_dm_starts", cr)


    def _build_tab_launch(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Play")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        c1, r = self._make_card(f, "Source Port & IWAD", r)
        cr = 1
        pl = ttk.Label(c1, text="Source Port", style="CardField.TLabel")
        pl.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        p_cb = ttk.Combobox(c1, textvariable=self.port_var, values=self._detected_ports, width=15)
        p_cb.grid(row=cr, column=1, sticky="ew", pady=3)
        attach_tooltip(pl, "port_var")
        attach_tooltip(p_cb, "port_var")
        cr += 1
        bp = ttk.Button(c1, text="Browse Port…", style="Header.TButton", command=self._browse_port)
        bp.grid(row=cr, column=1, sticky="e", pady=(0, 5))
        attach_tooltip(bp, "port_var")
        cr += 1

        il = ttk.Label(c1, text="IWAD File", style="CardField.TLabel")
        il.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        i_cb = ttk.Combobox(c1, textvariable=self.iwad_var, values=self._detected_iwads, width=15)
        i_cb.grid(row=cr, column=1, sticky="ew", pady=3)
        attach_tooltip(il, "iwad_var")
        attach_tooltip(i_cb, "iwad_var")
        cr += 1
        bi = ttk.Button(c1, text="Browse IWAD…", style="Header.TButton", command=self._browse_iwad)
        bi.grid(row=cr, column=1, sticky="e", pady=(0, 3))
        attach_tooltip(bi, "iwad_var")

        c2, r = self._make_card(f, "Session", r)
        cr = 1
        sk_l = ttk.Label(c2, text="Skill (1–5)", style="CardField.TLabel")
        sk_l.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        sk_sp = ttk.Spinbox(c2, from_=1, to=5, textvariable=self.skill_var, width=8)
        sk_sp.grid(row=cr, column=1, sticky="w", pady=3)
        attach_tooltip(sk_l, "skill_var")
        attach_tooltip(sk_sp, "skill_var")
        cr += 1

        wp_l = ttk.Label(c2, text="Warp Map #", style="CardField.TLabel")
        wp_l.grid(row=cr, column=0, sticky="w", padx=(0, 6), pady=3)
        wp_sp = ttk.Spinbox(c2, from_=1, to=32, textvariable=self.warp_var, width=8)
        wp_sp.grid(row=cr, column=1, sticky="w", pady=3)
        attach_tooltip(wp_l, "warp_var")
        attach_tooltip(wp_sp, "warp_var")
        cr += 1

        btn_row = ttk.Frame(c2, style="Card.TFrame")
        btn_row.grid(row=cr, column=0, columnspan=2, sticky="ew", pady=(8, 2))
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)
        sp_btn = ttk.Button(btn_row, text="Save Paths", style="Dark.TButton", command=self._save_paths)
        sp_btn.grid(row=0, column=0, sticky="ew", padx=(0, 3))
        attach_tooltip(sp_btn, "save_paths_btn")
        ln_btn = ttk.Button(btn_row, text="Launch Now", style="Accent.TButton", command=self._on_play)
        ln_btn.grid(row=0, column=1, sticky="ew", padx=(3, 0))
        attach_tooltip(ln_btn, "play")
        ph_btn = ttk.Button(c2, text="Play-Test From Camera / Room", style="Dark.TButton", command=self._on_play_from_here)
        ph_btn.grid(row=cr + 1, column=0, columnspan=2, sticky="ew", pady=(4, 2))
        attach_tooltip(ph_btn, "play_here_btn")

        detected_text = (
            f"Detected ports: {len(self._detected_ports)}\n"
            f"Detected IWADs: {len(self._detected_iwads)}\n\n"
            "Works with GZDoom, DSDA-Doom, PrBoom+,\nWoof, Crispy Doom, Chocolate Doom,\n"
            "and Freedoom 1 / 2."
        )
        ttk.Label(f, text=detected_text, style="Muted.TLabel", justify="left").grid(
            row=r, column=0, sticky="w", padx=10, pady=(10, 12)
        )

