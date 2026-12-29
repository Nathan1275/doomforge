"""DoomForge studio dark palette, scrollable container, and ttk ThemeStyleMixin (Phase 23)."""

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




def _choose_font(root: tk.Tk) -> tuple[str, str]:
    available = set()
    try:
        import tkinter.font as tkfont
        available = set(tkfont.families(root))
    except Exception:
        pass
    for fam in ("Segoe UI", "DejaVu Sans", "Liberation Sans", "Helvetica", "Arial"):
        if fam in available:
            ui = fam
            break
    else:
        ui = "TkDefaultFont"
    for fam in ("Consolas", "DejaVu Sans Mono", "Liberation Mono", "Menlo", "Courier"):
        if fam in available:
            mono = fam
            break
    else:
        mono = "TkFixedFont"
    return ui, mono


class _ScrollableFrame(ttk.Frame):
    """Vertical scrollable container compatible with Tk 8.6 on Linux/macOS/Windows."""

    def __init__(self, master: tk.Widget, bg: str = BG_PANEL) -> None:
        super().__init__(master, style="Panel.TFrame")
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, borderwidth=0)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, style="Panel.TFrame")
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))

    def _on_inner_configure(self, _evt: Any) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, evt: Any) -> None:
        self.canvas.itemconfigure(self._win_id, width=evt.width)

    def _bind_wheel(self, enable: bool) -> None:
        if enable:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
            self.canvas.bind_all("<Button-4>", self._on_linux_wheel_up)
            self.canvas.bind_all("<Button-5>", self._on_linux_wheel_down)
        else:
            self.canvas.unbind_all("<MouseWheel>")
            self.canvas.unbind_all("<Button-4>")
            self.canvas.unbind_all("<Button-5>")

    def _on_wheel(self, evt: Any) -> None:
        self.canvas.yview_scroll(int(-1 * (evt.delta / 120)), "units")

    def _on_linux_wheel_up(self, _evt: Any) -> None:
        self.canvas.yview_scroll(-2, "units")

    def _on_linux_wheel_down(self, _evt: Any) -> None:
        self.canvas.yview_scroll(2, "units")




class ThemeStyleMixin:
    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")

        style.configure(".", background=BG_PANEL, foreground=FG_PRIMARY, font=(self.ui_font, 9))
        style.configure("Root.TFrame", background=BG_ROOT)
        style.configure("Header.TFrame", background=BG_HEADER)
        style.configure("Panel.TFrame", background=BG_PANEL)
        style.configure("Card.TFrame", background=BG_CARD)

        style.configure("Title.TLabel", background=BG_HEADER, foreground=ACCENT, font=(self.ui_font, 15, "bold"))
        style.configure("SubTitle.TLabel", background=BG_HEADER, foreground=FG_MUTED, font=(self.ui_font, 8))
        style.configure("Header.TLabel", background=BG_HEADER, foreground=FG_MUTED, font=(self.ui_font, 9))
        style.configure("Section.TLabel", background=BG_PANEL, foreground=GOLD, font=(self.ui_font, 9, "bold"))
        style.configure("Field.TLabel", background=BG_PANEL, foreground=FG_PRIMARY, font=(self.ui_font, 9))
        style.configure("Muted.TLabel", background=BG_PANEL, foreground=FG_MUTED, font=(self.ui_font, 8))
        style.configure("Status.TLabel", background=BG_HEADER, foreground=FG_PRIMARY, font=(self.mono_font, 8))
        style.configure("Hover.TLabel", background="#141820", foreground=FG_MUTED, font=(self.mono_font, 8))
        style.configure("HoverStrip.TFrame", background="#141820")
        style.configure("CardTitle.TLabel", background=BG_CARD, foreground=GOLD, font=(self.ui_font, 8, "bold"))
        style.configure("CardMuted.TLabel", background=BG_CARD, foreground=FG_MUTED, font=(self.ui_font, 8))
        style.configure("CardField.TLabel", background=BG_CARD, foreground=FG_PRIMARY, font=(self.ui_font, 8))
        style.configure(
            "Card.TCheckbutton",
            background=BG_CARD,
            foreground=FG_PRIMARY,
            indicatorcolor=BG_PANEL,
            focuscolor=BG_CARD,
            font=(self.ui_font, 8),
        )
        style.map(
            "Card.TCheckbutton",
            background=[("active", BG_CARD)],
            indicatorcolor=[("selected", ACCENT)],
        )
        style.configure("Card.Horizontal.TScale", background=BG_CARD, troughcolor=BG_PANEL)

        style.configure(
            "Menu.TMenubutton",
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            borderwidth=1,
            bordercolor=BORDER,
            padding=(6, 3),
            font=(self.ui_font, 8),
            arrowcolor=FG_MUTED,
        )
        style.map("Menu.TMenubutton", background=[("active", BTN_DARK_ACTIVE)])

        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#ffffff",
            borderwidth=0,
            padding=(9, 4),
            width=0,
            font=(self.ui_font, 9, "bold"),
        )
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#55342e")])

        style.configure(
            "Dark.TButton",
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            borderwidth=1,
            bordercolor=BORDER,
            padding=(8, 4),
            width=0,
            font=(self.ui_font, 9),
        )
        style.map("Dark.TButton", background=[("active", BTN_DARK_ACTIVE), ("disabled", "#1c202a")])

        style.configure(
            "Header.TButton",
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            borderwidth=1,
            bordercolor=BORDER,
            padding=(5, 3),
            width=0,
            font=(self.ui_font, 8),
        )
        style.map("Header.TButton", background=[("active", BTN_DARK_ACTIVE), ("disabled", "#1c202a")])

        style.configure(
            "HeaderActive.TButton",
            background=ACCENT,
            foreground="#ffffff",
            borderwidth=0,
            padding=(6, 3),
            width=0,
            font=(self.ui_font, 8, "bold"),
        )
        style.map("HeaderActive.TButton", background=[("active", ACCENT_HOVER), ("disabled", "#55342e")])

        style.configure(
            "Pill.TButton",
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            padding=(4, 2),
            width=0,
            font=(self.mono_font, 8, "bold"),
        )
        style.map("Pill.TButton", background=[("active", ACCENT)])

        style.configure(
            "PillActive.TButton",
            background=ACCENT,
            foreground="#ffffff",
            borderwidth=0,
            padding=(4, 2),
            width=0,
            font=(self.mono_font, 8, "bold"),
        )
        style.map("PillActive.TButton", background=[("active", ACCENT_HOVER)])

        style.configure(
            "TNotebook",
            background=BG_PANEL,
            borderwidth=0,
            tabmargins=(2, 4, 2, 0),
        )
        style.configure(
            "TNotebook.Tab",
            background=BG_CARD,
            foreground=FG_MUTED,
            padding=(9, 5),
            borderwidth=0,
            font=(self.ui_font, 8, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_PANEL), ("active", BTN_DARK_ACTIVE)],
            foreground=[("selected", FG_PRIMARY)],
        )

        style.configure(
            "Dark.TCheckbutton",
            background=BG_PANEL,
            foreground=FG_PRIMARY,
            indicatorcolor=BG_CARD,
            focuscolor=BG_PANEL,
        )
        style.map(
            "Dark.TCheckbutton",
            background=[("active", BG_PANEL)],
            indicatorcolor=[("selected", ACCENT)],
        )
        style.configure(
            "Bar.TCheckbutton",
            background=BG_HEADER,
            foreground=FG_PRIMARY,
            indicatorcolor=BG_CARD,
            font=(self.ui_font, 8),
        )
        style.map(
            "Bar.TCheckbutton",
            background=[("active", BG_HEADER)],
            indicatorcolor=[("selected", ACCENT)],
        )
        style.configure(
            "Bar.TLabel",
            background=BG_HEADER,
            foreground=FG_MUTED,
            font=(self.ui_font, 8),
        )

        style.configure(
            "TCombobox",
            fieldbackground=BG_CARD,
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            arrowcolor=FG_PRIMARY,
            bordercolor=BORDER,
            selectbackground=BG_CARD,
            selectforeground=FG_PRIMARY,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_CARD), ("disabled", "#171a22"), ("active", BG_CARD)],
            foreground=[("readonly", FG_PRIMARY), ("disabled", FG_MUTED)],
            background=[("readonly", BTN_DARK), ("active", BTN_DARK_ACTIVE), ("disabled", BG_CARD)],
            selectbackground=[("readonly", BG_CARD)],
            selectforeground=[("readonly", FG_PRIMARY)],
        )
        self.root.option_add("*TCombobox*Listbox.background", BG_CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", FG_PRIMARY)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        style.configure(
            "TEntry",
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            insertcolor=FG_PRIMARY,
            bordercolor=BORDER,
        )
        style.configure(
            "TSpinbox",
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            arrowcolor=FG_PRIMARY,
            bordercolor=BORDER,
            background=BTN_DARK,
        )
        style.map(
            "TSpinbox",
            fieldbackground=[("readonly", BG_CARD), ("disabled", "#171a22")],
            foreground=[("readonly", FG_PRIMARY), ("disabled", FG_MUTED)],
        )
        style.configure("Horizontal.TScale", background=BG_PANEL, troughcolor=BG_CARD)

