"""DoomForge Desktop GUI — Dark Doom-inspired Tkinter studio with live interactive map preview."""

from __future__ import annotations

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

from . import __app_name__, __version__
from .config import (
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
from .campaign import CampaignSettings
from .campaign_editor import CampaignEditorDialog
from .diagnostics import compute_balance_autofix
from .diagnostics_dialog import GRADE_COLORS, PlayabilityDiagnosticsDialog
from .fps_view import FpsCamera, draw_fps_canvas, init_fps_camera, render_fps_png, step_fps_camera
from .generator import GeneratedMap, GeneratedWad, generate_wad
from .iso_view import _shade_hex, draw_iso_canvas, hit_test_iso, render_iso_png, sample_quad_bezier
from .launcher import (
    detect_iwads,
    detect_source_ports,
    launch_wad,
    load_launcher_settings,
    pick_best_iwad,
    save_launcher_settings,
)
from .map_data import ML_TWO_SIDED, MapData, RoomMeta, Thing
from .map_sheet import render_map_sheet_png
from .prefab_library import PrefabLibraryDialog
from .seed_browser import SeedBrowserDialog
from .prefabs import (
    BUILTIN_PREFAB_NAMES,
    CUSTOM_PREFABS,
    compatible_prefabs_for_room,
    get_prefab,
    load_custom_prefabs,
    prefab_from_dict,
    prefab_to_dict,
    register_custom_prefab,
)
from .theme_editor import ThemeEditorDialog
from .themes import (
    BUILTIN_THEME_NAMES,
    CUSTOM_THEMES,
    get_theme,
    list_all_theme_names,
    load_custom_themes,
    register_custom_theme,
    theme_from_dict,
    theme_to_dict,
)
from .things_catalog import THING_DEFS, get_thing_def
from .tooltips import attach_notebook_tooltips, attach_tooltip
from .validator import ValidationReport, validate_wad, verify_walkability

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


class DoomForgeApp:
    """Main Tkinter desktop application."""

    def __init__(self, root: tk.Tk, auto_generate: bool = True) -> None:
        self.root = root
        self.root.title(f"{__app_name__} v{__version__} — Procedural Doom Map Studio")
        self.root.geometry("1440x860")
        self.root.minsize(1200, 720)
        self.root.configure(bg=BG_ROOT)

        load_custom_themes()
        load_custom_prefabs()

        self.ui_font, self.mono_font = _choose_font(root)
        self._configure_styles()

        self.config = MapConfig()
        self.current_wad: GeneratedWad | None = None
        self.current_report: ValidationReport | None = None
        self.active_map_index: int = 0
        self._generating: bool = False
        self._gen_job_id: int = 0
        self._debounce_id: str | None = None
        self._result_queue: queue.Queue[tuple[int, GeneratedWad | None, ValidationReport | None, str | None]] = queue.Queue()

        # Interactive designer state
        self.selected_room_id: int | None = None
        self.selected_edge_key: str | None = None
        self._preserve_camera: bool = False
        self._inspector_visible: bool = True
        self._inspector_loading: bool = False
        self._theme_editor_win: ThemeEditorDialog | None = None
        self._campaign_editor_win: CampaignEditorDialog | None = None
        self._prefab_lib_win: PrefabLibraryDialog | None = None
        self._room_reroll_counter: int = 0

        # Viewport pan/zoom, Iso 3D & FPS state
        self._view_mode: str = "2d"
        self._iso_angle: float = 35.0
        self._iso_cutaway_var = tk.BooleanVar(value=True)
        self._iso_zoom: float = 0.22
        self._iso_pan_x: float = 0.0
        self._iso_pan_y: float = 0.0
        self._iso_hit_polys: list[tuple[str, Any, list[tuple[float, float]]]] = []
        self._fps_cam: FpsCamera | None = None
        self._fps_drag_last: tuple[int, int] | None = None
        self._zoom: float = 0.25
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._drag_start: tuple[int, int, float, float] | None = None
        self._drag_origin_px: tuple[int, int] | None = None
        self._edit_mode_var = tk.StringVar(value="select")
        self._edit_mode_btns: dict[str, ttk.Button] = {}
        self._link_src_room_id: int | None = None
        self._move_drag: dict[str, Any] | None = None
        self._resize_drag: dict[str, Any] | None = None
        self._thing_drag: dict[str, Any] | None = None
        self._room_clipboard: dict[str, Any] | None = None
        self._thing_brush_choices: list[tuple[int, str]] = [
            (td.type_id, f"{td.type_id} — {td.name}")
            for td in THING_DEFS
            if td.category in ("monster", "weapon", "ammo", "health", "armor", "powerup", "hazard", "decor")
        ]
        default_brush = next((lbl for tid, lbl in self._thing_brush_choices if tid == 3001), self._thing_brush_choices[0][1])
        self._thing_brush_var = tk.StringVar(value=default_brush)
        self._walkability_var = tk.StringVar(value="")
        self._edit_hint_var = tk.StringVar(value="Click inspect")

        # Tk Variables bound to MapConfig
        self._vars: dict[str, tk.Variable] = {}
        self._layer_vars: dict[str, tk.BooleanVar] = {
            "sectors": tk.BooleanVar(value=True),
            "doors": tk.BooleanVar(value=True),
            "monsters": tk.BooleanVar(value=True),
            "items": tk.BooleanVar(value=True),
            "secrets": tk.BooleanVar(value=True),
            "mechanics": tk.BooleanVar(value=True),
            "flow": tk.BooleanVar(value=False),
            "grid": tk.BooleanVar(value=False),
            "bsp": tk.BooleanVar(value=False),
            "sightlines": tk.BooleanVar(value=False),
            "chokepoints": tk.BooleanVar(value=False),
        }
        self._heatmap_var = tk.StringVar(value="Off")
        self._grade_var = tk.StringVar(value="Grade -")

        # Room Inspector Tk variables
        self._insp_pin_var = tk.BooleanVar(value=False)
        self._insp_name_var = tk.StringVar(value="")
        self._insp_role_var = tk.StringVar(value="standard")
        self._insp_theme_var = tk.StringVar(value="(Auto)")
        self._insp_prefab_var = tk.StringVar(value="(None)")
        self._insp_floor_var = tk.IntVar(value=0)
        self._insp_ceil_delta_var = tk.IntVar(value=128)
        self._insp_light_var = tk.IntVar(value=152)
        self._insp_light_readout = tk.StringVar(value="152")
        self._insp_monster_var = tk.DoubleVar(value=1.0)
        self._insp_monster_readout = tk.StringVar(value="1.00x")
        self._insp_outdoor_var = tk.BooleanVar(value=False)
        self._insp_pillars_var = tk.BooleanVar(value=False)
        self._insp_octagon_var = tk.BooleanVar(value=False)
        self._insp_title_var = tk.StringVar(value="No room selected")
        self._insp_meta_var = tk.StringVar(value="")
        self._insp_role_hint_var = tk.StringVar(value="")
        self._insp_counts_var = tk.StringVar(value="0 pinned • 0 edited")

        # Corridor Inspector Tk variables
        self._corr_title_var = tk.StringVar(value="Corridor")
        self._corr_meta_var = tk.StringVar(value="")
        self._corr_door_var = tk.StringVar(value="auto")
        self._corr_lock_var = tk.StringVar(value="auto")
        self._corr_lift_var = tk.StringVar(value="auto")
        self._corr_bar_var = tk.StringVar(value="auto")
        self._corr_warn_var = tk.StringVar(value="")
        self._campaign_status_var = tk.StringVar(value="Single / standard multi-map mode")

        # Launcher state
        self._detected_ports = detect_source_ports()
        self._detected_iwads = detect_iwads()
        saved = load_launcher_settings()
        self.port_var = tk.StringVar(value=saved.get("port") or (self._detected_ports[0] if self._detected_ports else ""))
        self.iwad_var = tk.StringVar(value=saved.get("iwad") or pick_best_iwad(self.config.game, self._detected_iwads))
        self.skill_var = tk.IntVar(value=3)
        self.warp_var = tk.IntVar(value=1)
        self.preset_var = tk.StringVar(value="Custom")
        self.seed_str_var = tk.StringVar(value=str(self.config.seed))
        self.status_var = tk.StringVar(value="Ready.")
        self._insp_header_var = tk.StringVar(value="INSPECTOR")
        self.hover_var = tk.StringVar(value="Hover map to inspect  •  Click room or corridor")
        self.sel_summary_var = tk.StringVar(value="")
        self._overview_var = tk.StringVar(value="Generate a map to see live stats.")
        self.badge_var = tk.StringVar(value="PENDING")
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []
        self._in_history_restore: bool = False
        self._seed_browser_win: SeedBrowserDialog | None = None

        self._init_config_vars()
        self._build_layout()
        self._load_config_into_vars(self.config)
        self._update_history_buttons()
        self.root.bind("<Control-z>", self._on_undo_key)
        self.root.bind("<Control-Z>", self._on_undo_key)
        self.root.bind("<Control-y>", self._on_redo_key)
        self.root.bind("<Control-Y>", self._on_redo_key)
        self.root.bind("<Control-Shift-Z>", self._on_redo_key)
        self.root.bind("<Control-c>", self._on_copy_room_key)
        self.root.bind("<Control-C>", self._on_copy_room_key)
        self.root.bind("<Control-v>", self._on_paste_room_key)
        self.root.bind("<Control-V>", self._on_paste_room_key)
        self._poll_results()

        if auto_generate:
            self.trigger_generate(immediate=True)

    # ------------------------------------------------------------------ Styling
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

    # ------------------------------------------------------------------ Variables
    def _init_config_vars(self) -> None:
        self._vars = {
            "game": tk.StringVar(value=self.config.game),
            "map_count": tk.IntVar(value=self.config.map_count),
            "episode": tk.IntVar(value=self.config.episode),
            "wad_title": tk.StringVar(value=self.config.wad_title),
            "size": tk.StringVar(value=self.config.size),
            "theme": tk.StringVar(value=self.config.theme),
            "layout": tk.StringVar(value=self.config.layout),
            "loop_factor": tk.DoubleVar(value=self.config.loop_factor),
            "corridor_width": tk.IntVar(value=self.config.corridor_width),
            "room_detail": tk.StringVar(value=self.config.room_detail),
            "verticality": tk.StringVar(value=self.config.verticality),
            "door_frequency": tk.StringVar(value=self.config.door_frequency),
            "lighting": tk.StringVar(value=self.config.lighting),
            "decoration_density": tk.StringVar(value=self.config.decoration_density),
            "include_outdoor": tk.BooleanVar(value=self.config.include_outdoor),
            "include_hazards": tk.BooleanVar(value=self.config.include_hazards),
            "include_windows": tk.BooleanVar(value=self.config.include_windows),
            "include_pillars": tk.BooleanVar(value=self.config.include_pillars),
            "include_octagons": tk.BooleanVar(value=self.config.include_octagons),
            "include_lifts": tk.BooleanVar(value=self.config.include_lifts),
            "include_teleporters": tk.BooleanVar(value=self.config.include_teleporters),
            "include_traps": tk.BooleanVar(value=self.config.include_traps),
            "include_switch_bars": tk.BooleanVar(value=self.config.include_switch_bars),
            "include_setpieces": tk.BooleanVar(value=self.config.include_setpieces),
            "include_dynamic_lights": tk.BooleanVar(value=self.config.include_dynamic_lights),
            "include_bridges": tk.BooleanVar(value=self.config.include_bridges),
            "include_crushers": tk.BooleanVar(value=self.config.include_crushers),
            "include_parapets": tk.BooleanVar(value=self.config.include_parapets),
            "include_sound_blocking": tk.BooleanVar(value=self.config.include_sound_blocking),
            "include_shaped_rooms": tk.BooleanVar(value=self.config.include_shaped_rooms),
            "include_boss_arena": tk.BooleanVar(value=self.config.include_boss_arena),
            "include_secret_exits": tk.BooleanVar(value=self.config.include_secret_exits),
            "include_walkover_traps": tk.BooleanVar(value=self.config.include_walkover_traps),
            "include_remote_switches": tk.BooleanVar(value=self.config.include_remote_switches),
            "include_caverns": tk.BooleanVar(value=self.config.include_caverns),
            "include_rotundas": tk.BooleanVar(value=self.config.include_rotundas),
            "include_balconies": tk.BooleanVar(value=self.config.include_balconies),
            "game_mode": tk.StringVar(value=self.config.game_mode),
            "key_count": tk.IntVar(value=self.config.key_count),
            "secret_count": tk.IntVar(value=self.config.secret_count),
            "monster_density": tk.StringVar(value=self.config.monster_density),
            "monster_tier": tk.StringVar(value=self.config.monster_tier),
            "ammo_balance": tk.StringVar(value=self.config.ammo_balance),
            "health_balance": tk.StringVar(value=self.config.health_balance),
            "include_barrels": tk.BooleanVar(value=self.config.include_barrels),
            "include_coop_starts": tk.BooleanVar(value=self.config.include_coop_starts),
            "include_dm_starts": tk.BooleanVar(value=self.config.include_dm_starts),
            "progressive_difficulty": tk.BooleanVar(value=self.config.progressive_difficulty),
            "allow_cyber_spider": tk.BooleanVar(value=self.config.allow_cyber_spider),
            "map_format": tk.StringVar(value=self.config.map_format),
            "include_boom_conveyors": tk.BooleanVar(value=self.config.include_boom_conveyors),
            "include_boom_translucent": tk.BooleanVar(value=self.config.include_boom_translucent),
            "include_boom_silent_tp": tk.BooleanVar(value=self.config.include_boom_silent_tp),
            "include_boom_voodoo": tk.BooleanVar(value=self.config.include_boom_voodoo),
            "bundle_title_graphics": tk.BooleanVar(value=self.config.bundle_title_graphics),
            "bundle_music": tk.BooleanVar(value=self.config.bundle_music),
        }

    def _sync_embedded_assets(self, cfg: MapConfig) -> None:
        """Embed custom themes & prefabs referenced by cfg or overrides for portable presets."""
        ref_themes: set[str] = set()
        if cfg.theme and cfg.theme not in BUILTIN_THEME_NAMES:
            ref_themes.add(cfg.theme)
        for ov in cfg.room_overrides.values():
            if ov.theme_name and ov.theme_name not in BUILTIN_THEME_NAMES:
                ref_themes.add(ov.theme_name)
        for mv in cfg.extra_map_overrides.values():
            for ov in mv.get("rooms", {}).values():
                if ov.theme_name and ov.theme_name not in BUILTIN_THEME_NAMES:
                    ref_themes.add(ov.theme_name)
        for tname in ref_themes:
            if tname in CUSTOM_THEMES:
                cfg.custom_themes[tname] = theme_to_dict(CUSTOM_THEMES[tname])

        ref_prefabs: set[str] = {p for p in cfg.enabled_prefabs if p not in BUILTIN_PREFAB_NAMES}
        for ov in cfg.room_overrides.values():
            if ov.prefab_name and ov.prefab_name not in BUILTIN_PREFAB_NAMES:
                ref_prefabs.add(ov.prefab_name)
        for mv in cfg.extra_map_overrides.values():
            for ov in mv.get("rooms", {}).values():
                if ov.prefab_name and ov.prefab_name not in BUILTIN_PREFAB_NAMES:
                    ref_prefabs.add(ov.prefab_name)
        for pname in ref_prefabs:
            if pname in CUSTOM_PREFABS:
                cfg.custom_prefabs[pname] = prefab_to_dict(CUSTOM_PREFABS[pname])

    def _load_config_into_vars(self, cfg: MapConfig) -> None:
        # Register any custom themes & prefabs carried inside a loaded preset JSON
        for name, td in (cfg.custom_themes or {}).items():
            key = str(name).strip().lower()
            if key and key not in BUILTIN_THEME_NAMES and isinstance(td, dict):
                register_custom_theme(theme_from_dict({**td, "name": key}))
        for name, pd in (cfg.custom_prefabs or {}).items():
            key = str(name).strip().lower()
            if key and key not in BUILTIN_PREFAB_NAMES and isinstance(pd, dict):
                register_custom_prefab(prefab_from_dict({**pd, "name": key}))
        self.config = cfg.copy().validate()
        self._refresh_theme_combos()
        self.seed_str_var.set(str(self.config.seed))
        for k, var in self._vars.items():
            var.set(getattr(self.config, k))
        self._update_map_count_limit()
        self._update_counts_label()
        self._update_campaign_status()

    def _read_config_from_vars(self) -> MapConfig:
        d = {k: var.get() for k, var in self._vars.items()}
        d["seed"] = parse_seed(self.seed_str_var.get())
        d["variation_seed"] = self.config.variation_seed
        d["room_overrides"] = {str(k): v.to_dict() for k, v in self.config.room_overrides.items()}
        d["edge_overrides"] = {k: v.to_dict() for k, v in self.config.edge_overrides.items()}
        d["custom_rooms"] = copy.deepcopy(self.config.custom_rooms)
        d["deleted_room_ids"] = list(self.config.deleted_room_ids)
        d["custom_edges"] = list(self.config.custom_edges)
        d["deleted_edges"] = list(self.config.deleted_edges)
        d["custom_things"] = copy.deepcopy(self.config.custom_things)
        d["deleted_things"] = copy.deepcopy(self.config.deleted_things)
        d["bundle_external_textures"] = self.config.bundle_external_textures
        d["extra_map_overrides"] = {
            str(mk): {
                "rooms": {str(rk): rv.to_dict() for rk, rv in mv.get("rooms", {}).items()},
                "edges": {ek: ev.to_dict() for ek, ev in mv.get("edges", {}).items()},
                "custom_rooms": copy.deepcopy(mv.get("custom_rooms", [])),
                "deleted_room_ids": list(mv.get("deleted_room_ids", [])),
                "custom_edges": list(mv.get("custom_edges", [])),
                "deleted_edges": list(mv.get("deleted_edges", [])),
                "custom_things": copy.deepcopy(mv.get("custom_things", [])),
                "deleted_things": copy.deepcopy(mv.get("deleted_things", [])),
            }
            for mk, mv in self.config.extra_map_overrides.items()
        }
        d["custom_themes"] = dict(self.config.custom_themes)
        d["enabled_prefabs"] = list(self.config.enabled_prefabs)
        d["custom_prefabs"] = dict(self.config.custom_prefabs)
        d["campaign"] = self.config.campaign.to_dict() if hasattr(self.config.campaign, "to_dict") else {}
        cfg = MapConfig.from_dict(d)
        self._sync_embedded_assets(cfg)
        self.config.custom_themes = dict(cfg.custom_themes)
        self.config.custom_prefabs = dict(cfg.custom_prefabs)
        return cfg

    def _refresh_theme_combos(self) -> None:
        if hasattr(self, "theme_combo"):
            self.theme_combo.configure(values=list_all_theme_names(include_mixed=True))
        if hasattr(self, "_insp_theme_combo"):
            self._insp_theme_combo.configure(values=["(Auto)", *list_all_theme_names(include_mixed=False)])

    def _update_campaign_status(self) -> None:
        camp = self.config.campaign
        if camp and camp.enabled:
            self._campaign_status_var.set(f"{camp.campaign_name} ({self.config.map_count}m • {camp.arc})")
        else:
            self._campaign_status_var.set("Single / standard multi-map mode")

    def _update_counts_label(self) -> None:
        r_ov = self.config.get_room_overrides(self.active_map_index)
        e_ov = self.config.get_edge_overrides(self.active_map_index)
        bp = self.config.get_blueprint_edits(self.active_map_index)
        bp_cnt = (
            len(bp["custom_rooms"])
            + len(bp["deleted_room_ids"])
            + len(bp["custom_edges"])
            + len(bp["deleted_edges"])
            + len(bp.get("custom_things", ()))
            + len(bp.get("deleted_things", ()))
        )
        pinned = sum(1 for ov in r_ov.values() if ov.pinned)
        edited = len(r_ov) + len(e_ov) + bp_cnt
        nr, ne = len(r_ov), len(e_ov)
        self._insp_counts_var.set(f"{pinned} pin • {edited} edit{'s' if edited != 1 else ''}")
        bp_part = f" • {bp_cnt} bp" if bp_cnt else ""
        self.sel_summary_var.set(
            f"{pinned} pinned • {nr} room{'s' if nr != 1 else ''} • {ne} corridor{'s' if ne != 1 else ''}{bp_part}" if edited else ""
        )

    def _update_map_count_limit(self) -> None:
        game = self._vars["game"].get()
        max_m = 32 if game == "doom2" else 9
        if hasattr(self, "map_count_spin"):
            self.map_count_spin.configure(to=max_m)
        if int(self._vars["map_count"].get()) > max_m:
            self._vars["map_count"].set(max_m)
        if hasattr(self, "episode_combo"):
            self.episode_combo.configure(state="readonly" if game == "doom1" else "disabled")
        # Update default IWAD suggestion if user hasn't picked custom file
        if self._detected_iwads and (not self.iwad_var.get() or self.iwad_var.get() in self._detected_iwads):
            self.iwad_var.set(pick_best_iwad(game, self._detected_iwads))

    # ------------------------------------------------------------------ Layout
    def _build_layout(self) -> None:
        # 1. Header bar — clean divided groups
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(10, 6))
        header.pack(side="top", fill="x")
        tk.Frame(self.root, height=2, bg=ACCENT).pack(side="top", fill="x")

        brand = ttk.Frame(header, style="Header.TFrame")
        brand.pack(side="left", padx=(0, 10))
        ttk.Label(brand, text="DOOMFORGE", style="Title.TLabel").pack(anchor="w")
        ttk.Label(brand, text=f"Procedural WAD Studio v{__version__}", style="SubTitle.TLabel").pack(anchor="w")

        # Primary action buttons packed BEFORE expanding mid cluster so they never clip at 1200px
        actions = ttk.Frame(header, style="Header.TFrame")
        actions.pack(side="right")
        self.gen_btn = ttk.Button(
            actions, text="Generate", style="Dark.TButton",
            command=lambda: self.trigger_generate(immediate=True),
        )
        self.gen_btn.pack(side="left", padx=2)
        attach_tooltip(self.gen_btn, "generate")

        self.export_btn = ttk.Button(actions, text="Export WAD", style="Accent.TButton", command=self._on_export_wad)
        self.export_btn.pack(side="left", padx=2)
        attach_tooltip(self.export_btn, "export_wad")

        self.play_btn = ttk.Button(actions, text="Play", style="Dark.TButton", command=self._on_play)
        self.play_btn.pack(side="left", padx=(2, 0))
        attach_tooltip(self.play_btn, "play")

        # Presets | Seed | Studio / File / ? menus
        mid = ttk.Frame(header, style="Header.TFrame")
        mid.pack(side="left", fill="x", expand=True)

        p_lbl = ttk.Label(mid, text="Preset:", style="Header.TLabel")
        p_lbl.pack(side="left", padx=(0, 3))
        attach_tooltip(p_lbl, "preset")
        self.preset_combo = ttk.Combobox(
            mid,
            textvariable=self.preset_var,
            values=["Custom", *PRESETS.keys()],
            state="readonly",
            width=13,
        )
        self.preset_combo.pack(side="left", padx=(0, 6))
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)
        attach_tooltip(self.preset_combo, "preset")

        tk.Frame(mid, width=1, height=22, bg=BORDER).pack(side="left", padx=(0, 7))

        s_lbl = ttk.Label(mid, text="Seed:", style="Header.TLabel")
        s_lbl.pack(side="left", padx=(0, 3))
        attach_tooltip(s_lbl, "seed")
        seed_entry = ttk.Entry(mid, textvariable=self.seed_str_var, width=8, font=(self.mono_font, 9))
        seed_entry.pack(side="left", padx=(0, 2))
        seed_entry.bind("<Return>", lambda _e: self.trigger_generate(immediate=True))
        attach_tooltip(seed_entry, "seed")

        rand_btn = ttk.Button(mid, text="Rand", style="Header.TButton", command=self._on_random_seed)
        rand_btn.pack(side="left", padx=1)
        attach_tooltip(rand_btn, "rand_seed")

        reroll_btn = ttk.Button(mid, text="Re-roll", style="Header.TButton", command=self._on_reroll_unpinned)
        reroll_btn.pack(side="left", padx=(1, 6))
        attach_tooltip(reroll_btn, "reroll")

        tk.Frame(mid, width=1, height=22, bg=BORDER).pack(side="left", padx=(0, 7))

        # Studio ▾ dropdown menu
        self._studio_btn = ttk.Menubutton(mid, text="Studio ▾", style="Menu.TMenubutton")
        self._studio_menu = tk.Menu(
            self._studio_btn, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY,
            activebackground=ACCENT, activeforeground="#ffffff",
        )
        self._studio_menu.add_command(label="Theme Editor…", command=self._on_open_theme_editor)
        self._studio_menu.add_command(label="Prefab Library…", command=self._on_open_prefab_library)
        self._studio_menu.add_command(label="Campaign Builder…", command=self._on_open_campaign_editor)
        self._studio_menu.add_separator()
        self._studio_menu.add_command(label="Batch Seed Browser…", command=self._open_seed_browser)
        self._studio_menu.add_command(label="Playability Diagnostics…", command=self._open_diagnostics)
        self._studio_btn.configure(menu=self._studio_menu)
        self._studio_btn.pack(side="left", padx=2)
        attach_tooltip(self._studio_btn, "studio_menu")

        # File ▾ dropdown menu
        self._file_btn = ttk.Menubutton(mid, text="File ▾", style="Menu.TMenubutton")
        self._file_menu = tk.Menu(
            self._file_btn, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY,
            activebackground=ACCENT, activeforeground="#ffffff",
        )
        self._file_menu.add_command(label="Save Preset…", command=self._on_save_preset)
        self._file_menu.add_command(label="Load Preset…", command=self._on_load_preset)
        self._file_menu.add_separator()
        self._file_menu.add_command(label="Export WAD…", command=self._on_export_wad)
        self._file_menu.add_command(label="Export 2D/3D PNG…", command=self._on_export_png)
        self._file_menu.add_command(label="Export Map Sheet…", command=self._on_export_sheet)
        self._file_btn.configure(menu=self._file_menu)
        self._file_btn.pack(side="left", padx=2)
        attach_tooltip(self._file_btn, "file_menu")

        help_btn = ttk.Button(mid, text="?", style="Header.TButton", width=3, command=self._show_shortcuts_dialog)
        help_btn.pack(side="left", padx=(2, 0))
        attach_tooltip(help_btn, "help_btn")

        # 2. Main 3-Pane Split Container
        body = ttk.Frame(self.root, style="Root.TFrame")
        body.pack(side="top", fill="both", expand=True)
        self._body_frame = body

        # Left 5-tab card-based control panel (335px)
        left = ttk.Frame(body, style="Panel.TFrame", width=335)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(body, width=1, bg=BORDER).pack(side="left", fill="y")

        self.notebook = ttk.Notebook(left)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)

        self._build_tab_world()
        self._build_tab_architecture()
        self._build_tab_mechanics()
        self._build_tab_combat()
        self._build_tab_launch()
        attach_notebook_tooltips(
            self.notebook,
            ["tab_world", "tab_arch", "tab_mech", "tab_combat", "tab_play"],
        )

        # Docked Right Room/Corridor Inspector Panel (275px)
        self._inspector_panel = ttk.Frame(body, style="Panel.TFrame", width=275)
        self._inspector_panel.pack(side="right", fill="y")
        self._inspector_panel.pack_propagate(False)
        self._inspector_divider = tk.Frame(body, width=1, bg=BORDER)
        self._inspector_divider.pack(side="right", fill="y")
        self._build_inspector_panel(self._inspector_panel)

        # Center Interactive Map Viewport
        center = ttk.Frame(body, style="Root.TFrame")
        center.pack(side="left", fill="both", expand=True)
        self._center_frame = center

        # Streamlined 2-row Viewport Toolbar (fits comfortably inside <=588px at 1200x720)
        vbar = ttk.Frame(center, style="Header.TFrame", padding=(4, 3))
        vbar.pack(side="top", fill="x")
        tk.Frame(center, height=1, bg=BORDER).pack(side="top", fill="x")

        vbar_top = ttk.Frame(vbar, style="Header.TFrame")
        vbar_top.pack(side="top", fill="x", pady=(0, 2))
        self._vbar_top = vbar_top

        self.switcher_frame = ttk.Frame(vbar_top, style="Header.TFrame")
        self.switcher_frame.pack(side="left", padx=(0, 2))

        self._insp_toggle_btn = ttk.Button(
            vbar_top, text="Insp", style="Header.TButton", command=self._toggle_inspector
        )
        self._insp_toggle_btn.pack(side="right", padx=(1, 0))
        attach_tooltip(self._insp_toggle_btn, "inspector_btn")

        # Overlays ▾ dropdown containing all 11 layers + Show All / Clean View
        self._overlays_btn = ttk.Menubutton(vbar_top, text="Layers ▾", style="Menu.TMenubutton")
        self._overlays_menu = tk.Menu(
            self._overlays_btn, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY,
            activebackground=ACCENT, activeforeground="#ffffff",
        )
        for key, label in (
            ("sectors", "Sectors"),
            ("doors", "Doors"),
            ("monsters", "Monsters"),
            ("items", "Items"),
            ("secrets", "Secrets"),
            ("mechanics", "Mechanics"),
            ("flow", "Progression Flow"),
            ("grid", "World Grid"),
            ("bsp", "BSP Splits"),
            ("sightlines", "Sightlines"),
            ("chokepoints", "Chokepoints"),
        ):
            self._overlays_menu.add_checkbutton(
                label=label,
                variable=self._layer_vars[key],
                command=self._redraw_map,
                selectcolor=ACCENT,
            )
        self._overlays_menu.add_separator()
        self._overlays_menu.add_command(
            label="Show All",
            command=lambda: (
                [v.set(True) for v in self._layer_vars.values()],
                self._redraw_map(),
            ),
        )
        self._overlays_menu.add_command(
            label="Clean View",
            command=lambda: (
                [v.set(k in ("sectors", "doors")) for k, v in self._layer_vars.items()],
                self._heatmap_var.set("Off"),
                self._redraw_map(),
            ),
        )
        self._overlays_btn.configure(menu=self._overlays_menu)
        self._overlays_btn.pack(side="right", padx=1)
        attach_tooltip(self._overlays_btn, "overlays_menu")

        self._grade_label = tk.Label(
            vbar_top,
            textvariable=self._grade_var,
            bg="#334155",
            fg="#ffffff",
            font=(self.mono_font, 7, "bold"),
            padx=5,
            pady=2,
            cursor="hand2",
        )
        self._grade_label.bind("<Button-1>", lambda _e: self._open_diagnostics())
        self._grade_label.pack(side="right", padx=2)
        attach_tooltip(self._grade_label, "grade_badge")

        self._redo_btn = ttk.Button(vbar_top, text="↷", style="Header.TButton", width=2, command=self.redo)
        self._redo_btn.pack(side="right", padx=1)
        attach_tooltip(self._redo_btn, "redo")
        self._undo_btn = ttk.Button(vbar_top, text="↶", style="Header.TButton", width=2, command=self.undo)
        self._undo_btn.pack(side="right", padx=1)
        attach_tooltip(self._undo_btn, "undo")

        fit_btn = ttk.Button(vbar_top, text="Fit", style="Header.TButton", command=self.fit_view)
        fit_btn.pack(side="right", padx=1)
        attach_tooltip(fit_btn, "fit")

        self._cutaway_chk = ttk.Checkbutton(
            vbar_top, text="Cut", variable=self._iso_cutaway_var,
            style="Bar.TCheckbutton", command=self._redraw_map,
        )
        self._cutaway_chk.pack(side="right", padx=(1, 1))
        attach_tooltip(self._cutaway_chk, "cutaway")

        self._rot_right_btn = ttk.Button(
            vbar_top, text="⟳", style="Header.TButton", width=2,
            command=lambda: self._rotate_iso(45.0),
        )
        self._rot_right_btn.pack(side="right", padx=1)
        attach_tooltip(self._rot_right_btn, "rot_right")

        self._rot_left_btn = ttk.Button(
            vbar_top, text="⟲", style="Header.TButton", width=2,
            command=lambda: self._rotate_iso(-45.0),
        )
        self._rot_left_btn.pack(side="right", padx=1)
        attach_tooltip(self._rot_left_btn, "rot_left")

        self._fps_btn = ttk.Button(
            vbar_top, text="FPS", style="Header.TButton",
            command=lambda: self.set_view_mode("fps"),
        )
        self._fps_btn.pack(side="right", padx=1)
        attach_tooltip(self._fps_btn, "view_fps")

        self._iso_btn = ttk.Button(
            vbar_top, text="Iso", style="Header.TButton",
            command=lambda: self.set_view_mode("iso"),
        )
        self._iso_btn.pack(side="right", padx=1)
        attach_tooltip(self._iso_btn, "view_iso")

        self._2d_btn = ttk.Button(
            vbar_top, text="2D", style="HeaderActive.TButton",
            command=lambda: self.set_view_mode("2d"),
        )
        self._2d_btn.pack(side="right", padx=(2, 1))
        attach_tooltip(self._2d_btn, "view_2d")
        self._update_view_buttons()

        # Row 2: Quick layer toggles + Heatmap + Sight/Choke + quick export/tools
        self._vbar_diag = ttk.Frame(vbar, style="Header.TFrame")
        self._vbar_diag.pack(side="top", fill="x")

        for key, label, tkey in (
            ("monsters", "Mon", "layer_monsters"),
            ("items", "Itm", "layer_items"),
            ("mechanics", "Mech", "layer_mechanics"),
            ("flow", "Flow", "layer_flow"),
        ):
            chk = ttk.Checkbutton(
                self._vbar_diag,
                text=label,
                variable=self._layer_vars[key],
                style="Bar.TCheckbutton",
                command=self._redraw_map,
            )
            chk.pack(side="left", padx=(0, 3))
            attach_tooltip(chk, tkey)

        hm_lbl = ttk.Label(self._vbar_diag, text="Heat:", style="Bar.TLabel")
        hm_lbl.pack(side="left", padx=(2, 2))
        attach_tooltip(hm_lbl, "heatmap")
        self._heatmap_combo = ttk.Combobox(
            self._vbar_diag,
            textvariable=self._heatmap_var,
            values=("Off", "Combat", "Resources"),
            state="readonly",
            width=8,
        )
        self._heatmap_combo.bind("<<ComboboxSelected>>", lambda _e: self._redraw_map())
        self._heatmap_combo.pack(side="left", padx=(0, 3))
        attach_tooltip(self._heatmap_combo, "heatmap")

        sl_chk = ttk.Checkbutton(
            self._vbar_diag, text="Sight", variable=self._layer_vars["sightlines"],
            style="Bar.TCheckbutton", command=self._redraw_map,
        )
        sl_chk.pack(side="left", padx=(0, 3))
        attach_tooltip(sl_chk, "layer_sightlines")

        cp_chk = ttk.Checkbutton(
            self._vbar_diag, text="Choke", variable=self._layer_vars["chokepoints"],
            style="Bar.TCheckbutton", command=self._redraw_map,
        )
        cp_chk.pack(side="left", padx=(0, 2))
        attach_tooltip(cp_chk, "layer_chokepoints")

        sheet_btn = ttk.Button(self._vbar_diag, text="Sheet", style="Header.TButton", command=self._on_export_sheet)
        sheet_btn.pack(side="right", padx=(1, 0))
        attach_tooltip(sheet_btn, "sheet_btn")

        png_btn = ttk.Button(self._vbar_diag, text="PNG", style="Header.TButton", command=self._on_export_png)
        png_btn.pack(side="right", padx=1)
        attach_tooltip(png_btn, "png_btn")

        diag_btn = ttk.Button(self._vbar_diag, text="Diag…", style="Header.TButton", command=self._open_diagnostics)
        diag_btn.pack(side="right", padx=1)
        attach_tooltip(diag_btn, "diag_btn")

        seeds_btn = ttk.Button(self._vbar_diag, text="Seeds…", style="Header.TButton", command=self._open_seed_browser)
        seeds_btn.pack(side="right", padx=1)
        attach_tooltip(seeds_btn, "seed_browser_btn")

        # Row 3: Interactive Blueprint Edit Mode bar (compact labels keep all 3 rows unclipped at 1200x720)
        self._vbar_edit = ttk.Frame(vbar, style="Header.TFrame")
        self._vbar_edit.pack(side="top", fill="x", pady=(2, 0))
        ttk.Label(self._vbar_edit, text="Edit:", style="Bar.TLabel").pack(side="left", padx=(0, 2))
        for mk, lbl, tkey in (
            ("select", "Select", "edit_select"),
            ("move", "Move", "edit_move"),
            ("resize", "Resize", "edit_resize"),
            ("add_room", "+Room", "edit_add_room"),
            ("link", "Link", "edit_link"),
            ("thing", "Thing", "edit_thing"),
        ):
            eb = ttk.Button(
                self._vbar_edit,
                text=lbl,
                style="HeaderActive.TButton" if mk == "select" else "Header.TButton",
                command=lambda m=mk: self.set_edit_mode(m),
            )
            eb.pack(side="left", padx=1)
            attach_tooltip(eb, tkey)
            self._edit_mode_btns[mk] = eb
        rst_btn = ttk.Button(self._vbar_edit, text="Reset", style="Header.TButton", command=self.reset_blueprint_edits)
        rst_btn.pack(side="left", padx=(3, 2))
        attach_tooltip(rst_btn, "edit_reset")
        ttk.Label(self._vbar_edit, textvariable=self._edit_hint_var, style="Bar.TLabel").pack(side="right", padx=(2, 2))

        # Dedicated Hover / Selection Strip (packed before expanding canvas so it never clips!)
        hover_strip = ttk.Frame(center, style="HoverStrip.TFrame", padding=(10, 3))
        hover_strip.pack(side="bottom", fill="x")
        tk.Frame(center, height=1, bg=BORDER).pack(side="bottom", fill="x")
        ttk.Label(hover_strip, textvariable=self.hover_var, style="Hover.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Label(hover_strip, textvariable=self.sel_summary_var, style="Hover.TLabel", foreground=GOLD).pack(side="right")

        # Interactive Canvas
        self.canvas = tk.Canvas(center, bg=BG_CANVAS, highlightthickness=0, borderwidth=0, cursor="crosshair", takefocus=1)
        self.canvas.pack(side="top", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._redraw_map())
        self.canvas.bind("<ButtonPress-1>", self._on_pan_start)
        self.canvas.bind("<B1-Motion>", self._on_pan_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.canvas.bind("<Button-3>", self._on_canvas_right_click)
        self.canvas.bind("<Motion>", self._on_canvas_hover)
        self.canvas.bind("<MouseWheel>", self._on_canvas_zoom)
        self.canvas.bind("<Button-4>", lambda e: self._on_wheel_linux(e, 1))
        self.canvas.bind("<Button-5>", lambda e: self._on_wheel_linux(e, -1))
        self.canvas.bind("<Key-q>", lambda _e: self._on_viewport_key("q"))
        self.canvas.bind("<Key-e>", lambda _e: self._on_viewport_key("e"))
        self.canvas.bind("<Key-w>", lambda _e: self._on_viewport_key("w"))
        self.canvas.bind("<Key-s>", lambda _e: self._on_viewport_key("s"))
        self.canvas.bind("<Key-a>", lambda _e: self._on_viewport_key("a"))
        self.canvas.bind("<Key-d>", lambda _e: self._on_viewport_key("d"))
        self.canvas.bind("<Up>", lambda _e: self._on_viewport_key("w"))
        self.canvas.bind("<Down>", lambda _e: self._on_viewport_key("s"))
        self.canvas.bind("<Left>", lambda _e: self._on_viewport_key("q"))
        self.canvas.bind("<Right>", lambda _e: self._on_viewport_key("e"))

        # Bottom Status + Validation Badge Bar
        tk.Frame(self.root, height=1, bg=BORDER).pack(side="bottom", fill="x")
        footer = ttk.Frame(self.root, style="Header.TFrame", padding=(12, 5))
        footer.pack(side="bottom", fill="x")

        self.badge_label = tk.Label(
            footer,
            textvariable=self.badge_var,
            bg="#3a4252",
            fg="#ffffff",
            font=(self.mono_font, 8, "bold"),
            padx=8,
            pady=2,
        )
        self.badge_label.pack(side="left", padx=(0, 10))
        attach_tooltip(self.badge_label, "Shows live WAD validation status (VALIDATED = zero structural or asset errors).", title="Validation Status")
        ttk.Label(footer, textvariable=self.status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------------ Shortcuts Help
    def _show_shortcuts_dialog(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("DoomForge — Shortcuts & Tips")
        win.geometry("430x320")
        win.resizable(False, False)
        win.configure(bg=BG_ROOT)
        win.transient(self.root)
        hdr = tk.Frame(win, bg=BG_HEADER, padx=14, pady=10)
        hdr.pack(fill="x")
        tk.Frame(win, height=2, bg=ACCENT).pack(fill="x")
        tk.Label(hdr, text="SHORTCUTS & TIPS", bg=BG_HEADER, fg=GOLD, font=(self.ui_font, 11, "bold")).pack(anchor="w")

        body = tk.Frame(win, bg=BG_PANEL, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        rows = [
            ("Left-click", "Select a room, archway, foyer, or corridor"),
            ("Left-drag", "Pan the 2D Blueprint or Iso 3D viewport"),
            ("Mouse wheel", "Zoom in / out around the cursor"),
            ("Right-click", "Context menu (Pin, Re-roll, Door, Lift, Lock)"),
            ("Q / E", "Rotate Iso 3D cutaway view left / right"),
            ("Ctrl + Z / Y", "Undo / Redo configuration & edits"),
            ("Enter (Seed)", "Regenerate immediately with typed seed"),
            ("Hover any control", "Show explanatory tooltip after 0.4s"),
        ]
        for idx, (k, desc) in enumerate(rows):
            tk.Label(body, text=k, bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold"), width=18, anchor="w").grid(
                row=idx, column=0, sticky="w", pady=3
            )
            tk.Label(body, text=desc, bg=BG_PANEL, fg=FG_PRIMARY, font=(self.ui_font, 8), anchor="w").grid(
                row=idx, column=1, sticky="w", pady=3
            )
        ttk.Button(body, text="Close", style="Accent.TButton", command=win.destroy).grid(
            row=len(rows), column=0, columnspan=2, pady=(14, 0)
        )

    # ------------------------------------------------------------------ Tab & Card Helpers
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

    # ------------------------------------------------------------------ 5 Card-Based Tabs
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
        cr = self._add_check(c1, "Bundle Procedural MIDI Music", "bundle_music", cr)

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
        pf_btn = ttk.Button(c2, text="Prefab Library…", style="Dark.TButton", command=self._on_open_prefab_library)
        pf_btn.grid(row=cr, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        attach_tooltip(pf_btn, "prefabs_btn")

    def _build_tab_mechanics(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Mech")
        f = sf.inner
        f.columnconfigure(0, weight=1)
        r = 0

        c0, r = self._make_card(f, "Format & Boom/MBF21", r)
        cr = 1
        _, cr = self._add_combo(c0, "Map Format", "map_format", MAP_FORMATS, cr)
        cr = self._add_check(c0, "Conveyor Belts (253)", "include_boom_conveyors", cr)
        cr = self._add_check(c0, "Translucent Glass Windows (260)", "include_boom_translucent", cr)
        cr = self._add_check(c0, "Silent Teleporters (208)", "include_boom_silent_tp", cr)
        cr = self._add_check(c0, "Voodoo-Doll Scripted Ambushes", "include_boom_voodoo", cr)

        c1, r = self._make_card(f, "Traversal & Locks", r)
        cr = 1
        cr = self._add_check(c1, "Corridor Lifts / Elevators", "include_lifts", cr)
        cr = self._add_check(c1, "Teleporter Pairs (Same Sub-Zone)", "include_teleporters", cr)
        cr = self._add_check(c1, "Switch-Operated Security Bars", "include_switch_bars", cr)
        cr = self._add_check(c1, "Hazard Bridges (S1 20)", "include_bridges", cr)
        cr = self._add_check(c1, "Remote Switch Vaults (S1 103)", "include_remote_switches", cr)
        cr = self._add_check(c1, "Secret Exit Switch (S1 51)", "include_secret_exits", cr)

        c2, r = self._make_card(f, "Hazards, Traps & Setpieces", r)
        cr = 1
        cr = self._add_check(c2, "Damaging Hazard Pits (Nukage/Lava)", "include_hazards", cr)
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

        detected_text = (
            f"Detected ports: {len(self._detected_ports)}\n"
            f"Detected IWADs: {len(self._detected_iwads)}\n\n"
            "Works with GZDoom, DSDA-Doom, PrBoom+,\nWoof, Crispy Doom, Chocolate Doom,\n"
            "and Freedoom 1 / 2."
        )
        ttk.Label(f, text=detected_text, style="Muted.TLabel", justify="left").grid(
            row=r, column=0, sticky="w", padx=10, pady=(10, 12)
        )

    # ------------------------------------------------------------------ Room / Corridor Inspector Panel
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
        b_fps = ttk.Button(btn_wrap, text="FPS Here", style="Dark.TButton", command=lambda: self._fps_jump_to_room(self.selected_room_id))
        b_fps.pack(fill="x", pady=2)
        attach_tooltip(b_fps, "view_fps")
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

    # ------------------------------------------------------------------ Undo / Redo History
    def _capture_history_snapshot(self) -> dict[str, Any]:
        return {
            "config": self._read_config_from_vars().to_dict(),
            "preset": self.preset_var.get(),
            "active_map_index": self.active_map_index,
            "selected_room_id": self.selected_room_id,
            "selected_edge_key": self.selected_edge_key,
        }

    def _update_history_buttons(self) -> None:
        if hasattr(self, "_undo_btn"):
            self._undo_btn.configure(state="normal" if self._undo_stack else "disabled")
        if hasattr(self, "_redo_btn"):
            self._redo_btn.configure(state="normal" if self._redo_stack else "disabled")

    def _push_undo_snapshot(self) -> None:
        if self._in_history_restore:
            return
        try:
            snap = self._capture_history_snapshot()
        except Exception:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 40:
            self._undo_stack = self._undo_stack[-40:]
        self._redo_stack.clear()
        self._update_history_buttons()

    def _restore_history_snapshot(self, snap: dict[str, Any]) -> None:
        self._in_history_restore = True
        try:
            cfg = MapConfig.from_dict(snap["config"])
            self._load_config_into_vars(cfg)
            self.preset_var.set(str(snap.get("preset", "Custom")))
            self.active_map_index = min(int(snap.get("active_map_index", 0)), max(0, cfg.map_count - 1))
            self.selected_room_id = snap.get("selected_room_id")
            self.selected_edge_key = snap.get("selected_edge_key")
            self._preserve_camera = True
            self._update_counts_label()
            self._update_history_buttons()
            self.trigger_generate(immediate=True)
        finally:
            self._in_history_restore = False

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        cur = self._capture_history_snapshot()
        snap = self._undo_stack.pop()
        self._redo_stack.append(cur)
        self._restore_history_snapshot(snap)
        self.status_var.set(f"Undid last edit ({len(self._undo_stack)} undo step(s) left)")
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        cur = self._capture_history_snapshot()
        snap = self._redo_stack.pop()
        self._undo_stack.append(cur)
        self._restore_history_snapshot(snap)
        self.status_var.set(f"Redid edit ({len(self._redo_stack)} redo step(s) left)")
        return True

    def _on_undo_key(self, _evt: Any = None) -> str | None:
        if isinstance(self.root.focus_get(), tk.Text):
            return None
        self.undo()
        return "break"

    def _on_redo_key(self, _evt: Any = None) -> str | None:
        if isinstance(self.root.focus_get(), tk.Text):
            return None
        self.redo()
        return "break"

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

    # ------------------------------------------------------------------ Interactive Blueprint Editing
    def set_edit_mode(self, mode: str) -> None:
        if mode not in ("select", "move", "resize", "add_room", "link", "thing"):
            return
        self._edit_mode_var.set(mode)
        self._link_src_room_id = None
        self._move_drag = None
        self._resize_drag = None
        self._thing_drag = None
        if hasattr(self, "canvas"):
            self.canvas.delete("move_ghost")
            cursor_map = {
                "select": "crosshair",
                "move": "fleur",
                "resize": "sizing",
                "add_room": "plus",
                "link": "hand2",
                "thing": "dotbox",
            }
            self.canvas.configure(cursor=cursor_map[mode])
        for mk, btn in self._edit_mode_btns.items():
            btn.configure(style="HeaderActive.TButton" if mk == mode else "Header.TButton")
        hints = {
            "select": "Click inspect",
            "move": "Drag room",
            "resize": "Drag SE corner",
            "add_room": "Click empty",
            "link": "Click 2 rooms",
            "thing": "Click place Thing",
        }
        self._edit_hint_var.set(hints[mode])
        self._redraw_map()

    def resize_room_to(self, room_id: int, new_w_cells: int, new_h_cells: int) -> bool:
        rm = self._room_by_id(room_id)
        if rm is None or rm.role == "secret":
            return False
        nw = (max(8, min(30, int(new_w_cells))) // 2) * 2
        nh = (max(8, min(30, int(new_h_cells))) // 2) * 2
        if nw == rm.width_cells and nh == rm.height_cells:
            return False
        self._push_undo_snapshot()
        ov = self._ensure_override(room_id)
        ov.width_cells = nw
        ov.height_cells = nh
        ov.normalize()
        # Keep custom_rooms record in sync if this is a user-created room
        bp_rooms = (
            self.config.custom_rooms
            if self.active_map_index == 0
            else self.config.extra_map_overrides.get(self.active_map_index, {}).get("custom_rooms", [])
        )
        for cr in bp_rooms:
            if int(cr.get("room_id", -1)) == int(room_id):
                cr["width_cells"] = nw
                cr["height_cells"] = nh
                break
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Resized room #{room_id} to {nw * 32}x{nh * 32}u ({nw}x{nh} cells).")
        self.trigger_generate(immediate=True)
        return True

    def copy_room_by_id(self, room_id: int | None) -> bool:
        rm = self._room_by_id(room_id)
        if rm is None or rm.role == "secret":
            self.status_var.set("Select a non-secret room to copy.")
            return False
        safe_role = rm.role if rm.role not in PROTECTED_ROOM_ROLES else "standard"
        self._room_clipboard = {
            "width_cells": int(rm.width_cells),
            "height_cells": int(rm.height_cells),
            "role": safe_role,
            "theme_name": rm.theme_name,
            "floor_h": int(rm.floor_h),
            "ceil_delta": max(128, int(rm.ceil_h - rm.floor_h)),
            "light": int(rm.light),
            "is_outdoor": bool(rm.is_outdoor),
            "has_pillars": bool(rm.has_pillars),
            "is_octagon": bool(rm.is_octagon),
            "name": f"{rm.name} Copy",
            "src_gx0": int(rm.gx0),
            "src_gy0": int(rm.gy0),
        }
        self.status_var.set(f"Copied room #{rm.room_id} ({rm.name}) to Blueprint clipboard.")
        return True

    def paste_room_at(self, gx0: int | None = None, gy0: int | None = None) -> int | None:
        clip = self._room_clipboard
        if not clip:
            self.status_var.set("Blueprint clipboard is empty — copy a room first (Ctrl+C).")
            return None
        if gx0 is None or gy0 is None:
            ref_rm = self._room_by_id(self.selected_room_id)
            if ref_rm is not None:
                gx0 = ref_rm.gx1 + 4
                gy0 = ref_rm.gy0
            else:
                gm = self._active_map()
                if gm and gm.map_data.rooms:
                    gx0 = max(r.gx1 for r in gm.map_data.rooms) + 4
                    gy0 = min(r.gy0 for r in gm.map_data.rooms)
                else:
                    gx0 = clip["src_gx0"] + clip["width_cells"] + 4
                    gy0 = clip["src_gy0"]
        self._push_undo_snapshot()
        entry = self.config.add_custom_room(
            self.active_map_index,
            gx0=int(gx0),
            gy0=int(gy0),
            width_cells=int(clip["width_cells"]),
            height_cells=int(clip["height_cells"]),
            name=str(clip["name"]),
            role=str(clip["role"]),
        )
        new_id = int(entry["room_id"])
        ov = self._ensure_override(new_id)
        ov.theme_name = str(clip["theme_name"])
        ov.floor_h = int(clip["floor_h"])
        ov.ceil_delta = int(clip["ceil_delta"])
        ov.light = int(clip["light"])
        ov.is_outdoor = bool(clip["is_outdoor"])
        ov.has_pillars = bool(clip["has_pillars"])
        ov.is_octagon = bool(clip["is_octagon"])
        ov.normalize()
        self.selected_room_id = new_id
        self.selected_edge_key = None
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Pasted room #{new_id} at ({entry['gx0'] * 32}, {entry['gy0'] * 32}).")
        self.trigger_generate(immediate=True)
        return new_id

    def _focus_in_text_widget(self) -> bool:
        w = self.root.focus_get()
        if w is None:
            return False
        cls = w.winfo_class()
        return cls in ("Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox")

    def _on_copy_room_key(self, _evt: Any = None) -> None:
        if self._focus_in_text_widget():
            return
        self.copy_room_by_id(self.selected_room_id)

    def _on_paste_room_key(self, _evt: Any = None) -> None:
        if self._focus_in_text_widget():
            return
        self.paste_room_at()

    def _selected_brush_type_id(self) -> int:
        raw = self._thing_brush_var.get().strip()
        head = raw.split(" ", 1)[0].split("—", 1)[0].strip()
        try:
            return int(head)
        except ValueError:
            return 3001

    def place_custom_thing_at(self, wx: float, wy: float, type_id: int | None = None) -> dict[str, Any] | None:
        tid = int(type_id) if type_id is not None else self._selected_brush_type_id()
        ix, iy = int(round(wx)), int(round(wy))
        self._push_undo_snapshot()
        entry = self.config.add_custom_thing(self.active_map_index, ix, iy, tid)
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        tdef = get_thing_def(tid)
        tname = tdef.name if tdef else f"Thing {tid}"
        self.status_var.set(f"Placed {tname} (#{entry['id']}) at ({ix}, {iy}).")
        self.trigger_generate(immediate=True)
        return entry

    def move_custom_thing_to(self, thing_id: int, wx: float, wy: float) -> bool:
        ix, iy = int(round(wx)), int(round(wy))
        self._push_undo_snapshot()
        ok = self.config.move_custom_thing(self.active_map_index, thing_id, ix, iy)
        if not ok:
            return False
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Moved custom Thing #{thing_id} to ({ix}, {iy}).")
        self.trigger_generate(immediate=True)
        return True

    def delete_thing_at(self, wx: float, wy: float, type_id: int) -> bool:
        self._push_undo_snapshot()
        ok = self.config.delete_thing_at(self.active_map_index, int(round(wx)), int(round(wy)), int(type_id))
        if not ok:
            return False
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        tdef = get_thing_def(int(type_id))
        self.status_var.set(f"Deleted {tdef.name if tdef else f'Thing {type_id}'}.")
        self.trigger_generate(immediate=True)
        return True

    def _on_verify_walkability(self) -> Any:
        if not self.current_wad or not self.current_wad.wad_bytes:
            self._walkability_var.set("Generate a map first.")
            return None
        rep = verify_walkability(self.current_wad.wad_bytes, game=self.config.game)
        self._walkability_var.set(rep.summary())
        self.status_var.set(rep.summary())
        return rep

    def move_room_to(self, room_id: int, gx0: int, gy0: int) -> bool:
        rm = self._room_by_id(room_id)
        if rm is None or rm.role == "secret":
            return False
        nx0 = (int(gx0) // 2) * 2
        ny0 = (int(gy0) // 2) * 2
        self._push_undo_snapshot()
        ov = self._ensure_override(room_id)
        ov.gx0 = nx0
        ov.gy0 = ny0
        ov.normalize()
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Moved room #{room_id} to ({nx0 * 32}, {ny0 * 32}).")
        self.trigger_generate(immediate=True)
        return True

    def add_custom_room_at(self, gx0: int, gy0: int, width_cells: int = 12, height_cells: int = 12) -> int:
        self._push_undo_snapshot()
        entry = self.config.add_custom_room(
            self.active_map_index,
            gx0=gx0,
            gy0=gy0,
            width_cells=width_cells,
            height_cells=height_cells,
        )
        new_id = int(entry["room_id"])
        self.selected_room_id = new_id
        self.selected_edge_key = None
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Added custom room #{new_id} at ({entry['gx0'] * 32}, {entry['gy0'] * 32}).")
        self.trigger_generate(immediate=True)
        return new_id

    def _can_delete_room(self, rm: RoomMeta | None) -> bool:
        if rm is None or rm.role in ("start", "exit", "secret"):
            return False
        gm = self._active_map()
        if not gm:
            return False
        non_secret = sum(1 for r in gm.map_data.rooms if r.role != "secret")
        return non_secret > 3

    def delete_room_by_id(self, room_id: int | None) -> bool:
        rm = self._room_by_id(room_id)
        if not self._can_delete_room(rm):
            self.status_var.set("Cannot delete Start/Exit/Secret room or drop below 3 rooms.")
            return False
        assert rm is not None
        self._push_undo_snapshot()
        self.config.delete_room(self.active_map_index, rm.room_id)
        if self.selected_room_id == rm.room_id:
            self.selected_room_id = None
        if self._link_src_room_id == rm.room_id:
            self._link_src_room_id = None
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Deleted room #{rm.room_id} ({rm.name}).")
        self.trigger_generate(immediate=True)
        return True

    def toggle_room_link(self, room_a: int, room_b: int) -> str:
        if int(room_a) == int(room_b):
            self._link_src_room_id = None
            return "noop"
        gm = self._active_map()
        ek = canonical_edge_key(room_a, room_b)
        connected = False
        if gm:
            connected = any(cm.get("edge_key") == ek for cm in gm.map_data.corridor_meta)
        self._push_undo_snapshot()
        action = self.config.toggle_custom_edge(
            self.active_map_index,
            room_a,
            room_b,
            currently_connected=connected,
        )
        self._link_src_room_id = None
        self._preserve_camera = True
        self.preset_var.set("Custom")
        self._update_counts_label()
        self.status_var.set(f"Corridor link #{room_a} ↔ #{room_b}: {action}.")
        self.trigger_generate(immediate=True)
        return action

    def reset_blueprint_edits(self) -> None:
        self._push_undo_snapshot()
        self.config.clear_blueprint_edits(self.active_map_index)
        self._link_src_room_id = None
        self._move_drag = None
        self._resize_drag = None
        self._thing_drag = None
        self._preserve_camera = True
        self._update_counts_label()
        self._populate_inspector()
        self.status_var.set("Cleared blueprint moves, custom rooms, deletions, Things, and custom links.")
        self.trigger_generate(immediate=True)

    # ------------------------------------------------------------------ View Mode & Studio Dialogs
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
            self._redraw_map()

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

    # ------------------------------------------------------------------ Actions
    def _on_preset_selected(self, _e: Any = None) -> None:
        name = self.preset_var.get()
        if name in PRESETS:
            self._push_undo_snapshot()
            preset_cfg = PRESETS[name].copy()
            preset_cfg.seed = parse_seed(self.seed_str_var.get())
            self._reset_designer_overrides()
            self._preserve_camera = False
            self._load_config_into_vars(preset_cfg)
            self.trigger_generate(immediate=True)

    def _on_save_preset(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save DoomForge Preset",
            defaultextension=".json",
            filetypes=[("JSON Preset", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return
        try:
            cfg = self._read_config_from_vars()
            cfg.save_json(path)
            self.status_var.set(f"Saved preset to {Path(path).name}")
        except Exception as exc:
            messagebox.showerror("Save Preset Failed", str(exc))

    def _on_load_preset(self) -> None:
        path = filedialog.askopenfilename(
            title="Load DoomForge Preset",
            filetypes=[("JSON Preset", "*.json"), ("All Files", "*.*")],
        )
        if not path:
            return
        try:
            self._push_undo_snapshot()
            cfg = MapConfig.load_json(path)
            self.selected_room_id = None
            self.selected_edge_key = None
            self._preserve_camera = False
            self._load_config_into_vars(cfg)
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=True)
        except Exception as exc:
            messagebox.showerror("Load Preset Failed", str(exc))

    def _on_random_seed(self) -> None:
        self._push_undo_snapshot()
        self._reset_designer_overrides()
        self._preserve_camera = False
        self.seed_str_var.set(str(random_seed()))
        self.trigger_generate(immediate=True)

    def _on_reroll_unpinned(self) -> None:
        self._push_undo_snapshot()
        gm = self._active_map()
        idx = self.active_map_index
        r_ov = self.config.get_room_overrides(idx)
        pinned_ov: dict[int, RoomOverride] = {}
        if gm:
            for rm in gm.map_data.rooms:
                existing = r_ov.get(rm.room_id)
                if rm.pinned or (existing is not None and existing.pinned):
                    pinned_ov[rm.room_id] = self._snapshot_room_into_override(rm, pinned=True).copy()
        else:
            pinned_ov = {k: v.copy() for k, v in r_ov.items() if v.pinned}

        if idx == 0:
            self.config.room_overrides = pinned_ov
        else:
            self.config._ensure_extra_bucket(idx)["rooms"] = pinned_ov
        self.config.variation_seed += 1
        self._preserve_camera = True
        self._update_counts_label()
        self.status_var.set(f"Re-rolling unpinned rooms (variation {self.config.variation_seed}, {len(pinned_ov)} pinned)...")
        self.trigger_generate(immediate=True)

    def _on_open_theme_editor(self) -> None:
        if self._theme_editor_win is not None and self._theme_editor_win.winfo_exists():
            self._theme_editor_win.lift()
            self._theme_editor_win.focus_force()
            return
        init_theme = self._vars["theme"].get()
        if self.selected_room_id is not None:
            rm = self._room_by_id(self.selected_room_id)
            if rm is not None:
                init_theme = rm.theme_name
        self._theme_editor_win = ThemeEditorDialog(
            self.root,
            initial_theme=init_theme,
            on_themes_changed=self._on_themes_changed,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
        )

    def _on_open_campaign_editor(self) -> None:
        if self._campaign_editor_win is not None and self._campaign_editor_win.winfo_exists():
            self._campaign_editor_win.lift()
            self._campaign_editor_win.focus_force()
            return
        cur_cfg = self._read_config_from_vars()

        def _apply_camp(camp: CampaignSettings, map_count: int) -> None:
            self.config.campaign = camp.copy()
            self._vars["map_count"].set(map_count)
            win = self._campaign_editor_win
            if win is not None:
                if hasattr(win, "bundle_title_graphics"):
                    self._vars["bundle_title_graphics"].set(bool(win.bundle_title_graphics))
                if hasattr(win, "bundle_music"):
                    self._vars["bundle_music"].set(bool(win.bundle_music))
            self._update_campaign_status()
            self._preserve_camera = False
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=True)

        self._campaign_editor_win = CampaignEditorDialog(
            self.root,
            config=cur_cfg,
            on_apply=_apply_camp,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
        )

    def _on_open_prefab_library(self, capture: bool = False) -> None:
        if self._prefab_lib_win is not None and self._prefab_lib_win.winfo_exists():
            self._prefab_lib_win.lift()
            self._prefab_lib_win.focus_force()
            return
        rm = self._room_by_id(self.selected_room_id)
        ov = self.config.get_room_overrides(self.active_map_index).get(rm.room_id) if rm else None

        def _apply_enabled(names: list[str]) -> None:
            self.config.enabled_prefabs = list(names)
            for pname in names:
                if pname in CUSTOM_PREFABS:
                    self.config.custom_prefabs[pname] = prefab_to_dict(CUSTOM_PREFABS[pname])
            self._preserve_camera = True
            self.trigger_generate(immediate=True)

        def _stamp(pname: str) -> None:
            if rm is not None and rm.role not in PROTECTED_ROOM_ROLES:
                self._stamp_prefab_on_room(rm.room_id, pname)

        self._prefab_lib_win = PrefabLibraryDialog(
            self.root,
            enabled_prefabs=self.config.enabled_prefabs,
            selected_room=rm,
            selected_override=ov,
            initial_prefab=rm.prefab_name if (rm and rm.prefab_name) else None,
            capture_from_room=capture,
            on_apply_enabled=_apply_enabled,
            on_stamp_room=_stamp,
            on_prefabs_changed=self._populate_inspector,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
        )

    def _on_themes_changed(self, apply_theme_name: str | None = None) -> None:
        valid_global = set(list_all_theme_names(include_mixed=True))
        valid_room = set(list_all_theme_names(include_mixed=False))
        self._refresh_theme_combos()

        # Scrub any deleted custom theme references cleanly
        if self._vars["theme"].get() not in valid_global:
            self._vars["theme"].set("techbase")
        for ov in self.config.room_overrides.values():
            if ov.theme_name and ov.theme_name not in valid_room:
                ov.theme_name = None
        for bucket in self.config.extra_map_overrides.values():
            for ov in bucket.get("rooms", {}).values():
                if ov.theme_name and ov.theme_name not in valid_room:
                    ov.theme_name = None

        if apply_theme_name and apply_theme_name in valid_global:
            self._vars["theme"].set(apply_theme_name)
            if apply_theme_name in CUSTOM_THEMES:
                self.config.custom_themes[apply_theme_name] = theme_to_dict(CUSTOM_THEMES[apply_theme_name])
            self._preserve_camera = True
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=True)
        else:
            # Refresh embedded dicts if active theme was edited in place
            cur = self._vars["theme"].get()
            if cur in CUSTOM_THEMES:
                self.config.custom_themes[cur] = theme_to_dict(CUSTOM_THEMES[cur])
                self._preserve_camera = True
                self.trigger_generate(immediate=True)
            else:
                self._redraw_map()

    def _browse_port(self) -> None:
        path = filedialog.askopenfilename(title="Select Doom Source Port Executable")
        if path:
            self.port_var.set(path)

    def _browse_iwad(self) -> None:
        path = filedialog.askopenfilename(
            title="Select Doom IWAD File",
            filetypes=[("WAD files", "*.wad *.WAD"), ("All files", "*.*")],
        )
        if path:
            self.iwad_var.set(path)

    def _save_paths(self) -> None:
        save_launcher_settings({"port": self.port_var.get().strip(), "iwad": self.iwad_var.get().strip()})
        self.status_var.set("Saved launcher paths.")

    def _on_export_wad(self) -> None:
        if self.current_wad is None:
            self.trigger_generate(immediate=True)
            messagebox.showinfo("Generating", "Map generation is in progress — click Export WAD again in a moment.")
            return
        default_name = f"doomforge_{self.current_wad.config.game}_seed{self.current_wad.config.seed}.wad"
        path = filedialog.asksaveasfilename(
            title="Export Doom PWAD",
            initialfile=default_name,
            defaultextension=".wad",
            filetypes=[("Doom PWAD", "*.wad"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.current_wad.save(path)
            self.status_var.set(f"Exported {Path(path).name} ({len(self.current_wad.wad_bytes):,} bytes)")
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc))

    def _on_play(self) -> None:
        if self.current_wad is None:
            messagebox.showwarning("No Map", "Generate a map before launching.")
            return
        port = self.port_var.get().strip()
        iwad = self.iwad_var.get().strip()
        if not port or not iwad:
            messagebox.showwarning(
                "Launcher Setup Needed",
                "Select both a Doom source port executable and an IWAD (doom2.wad, doom.wad, freedoom2.wad, or freedoom1.wad) in the Play tab.",
            )
            self.notebook.select(4)
            return
        try:
            tmp_dir = Path(tempfile.gettempdir()) / "doomforge_play"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_wad = tmp_dir / f"play_{self.current_wad.config.game}_{self.current_wad.config.seed}.wad"
            self.current_wad.save(tmp_wad)
            map_idx = max(0, min(len(self.current_wad.maps) - 1, int(self.warp_var.get()) - 1))
            launch_wad(tmp_wad, self.current_wad.config, port, iwad, skill=int(self.skill_var.get()), map_index=map_idx)
            save_launcher_settings({"port": port, "iwad": iwad})
            self.status_var.set(f"Launched {Path(port).name} with {tmp_wad.name}")
        except Exception as exc:
            messagebox.showerror("Launch Failed", str(exc))

    # ------------------------------------------------------------------ Generation Threading
    def trigger_generate(self, immediate: bool = False) -> None:
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
            self._debounce_id = None
        if immediate:
            self._start_generate_job()
        else:
            self._debounce_id = self.root.after(180, self._start_generate_job)

    def _start_generate_job(self) -> None:
        try:
            cfg = self._read_config_from_vars()
        except Exception as exc:
            self.badge_var.set("CONFIG ERR")
            self.badge_label.configure(bg=ACCENT)
            self.status_var.set(str(exc))
            return

        self._gen_job_id += 1
        job_id = self._gen_job_id
        self._generating = True
        self.badge_var.set("BUILDING")
        self.badge_label.configure(bg="#b57a1c")
        self.status_var.set(f"Generating {cfg.map_count} map(s) for {cfg.game.upper()} (seed {cfg.seed})...")

        def worker() -> None:
            try:
                gen = generate_wad(cfg)
                rep = validate_wad(gen.wad_bytes, game=cfg.game, map_format=cfg.map_format)
                self._result_queue.put((job_id, gen, rep, None))
            except Exception as exc:
                self._result_queue.put((job_id, None, None, str(exc)))

        gc.collect()
        threading.Thread(target=worker, daemon=True).start()

    def _poll_results(self) -> None:
        try:
            while True:
                job_id, gen, rep, err = self._result_queue.get_nowait()
                if job_id != self._gen_job_id:
                    continue  # Discard stale job
                self._generating = False
                if err is not None:
                    self.badge_var.set("ERROR")
                    self.badge_label.configure(bg=ACCENT)
                    self.status_var.set(f"Generation failed: {err}")
                    continue
                self.current_wad = gen
                self.current_report = rep
                if gen is not None:
                    self.active_map_index = min(self.active_map_index, len(gen.maps) - 1)
                    self.warp_var.set(self.active_map_index + 1)
                    if self._room_by_id(self.selected_room_id) is None:
                        self.selected_room_id = None
                    if self._corridor_by_key(self.selected_edge_key) is None:
                        self.selected_edge_key = None
                    self._rebuild_map_switcher()
                    self._update_status_badge()
                    self._populate_inspector()
                    if self._preserve_camera:
                        self._preserve_camera = False
                        self._redraw_map()
                    else:
                        self._fps_cam = None
                        self._walkability_var.set("")
                        self.fit_view()
        except queue.Empty:
            pass
        self.root.after(40, self._poll_results)

    def _rebuild_map_switcher(self) -> None:
        for child in self.switcher_frame.winfo_children():
            child.destroy()
        if not self.current_wad:
            return
        maps = self.current_wad.maps
        if len(maps) == 1:
            ttk.Label(
                self.switcher_frame,
                text=maps[0].map_data.slot,
                style="Header.TLabel",
                font=(self.mono_font, 9, "bold"),
            ).pack(side="left", padx=(0, 4))
            return
        shown = maps[:8]
        for idx, gm in enumerate(shown):
            btn = ttk.Button(
                self.switcher_frame,
                text=gm.map_data.slot,
                style="PillActive.TButton" if idx == self.active_map_index else "Pill.TButton",
                command=lambda i=idx: self._select_map(i),
            )
            btn.pack(side="left", padx=1)
        if len(maps) > 8:
            cb = ttk.Combobox(
                self.switcher_frame,
                values=[gm.map_data.slot for gm in maps],
                state="readonly",
                width=7,
            )
            cb.current(self.active_map_index)
            cb.bind("<<ComboboxSelected>>", lambda e: self._select_map(cb.current()))
            cb.pack(side="left", padx=(4, 0))

    def _select_map(self, idx: int) -> None:
        self.active_map_index = idx
        self.warp_var.set(idx + 1)
        self.selected_room_id = None
        self.selected_edge_key = None
        self._fps_cam = None
        self._walkability_var.set("")
        self._rebuild_map_switcher()
        self._update_status_badge()
        self._populate_inspector()
        self.fit_view()

    def _update_status_badge(self) -> None:
        gm = self._active_map()
        rep = self.current_report
        if not gm or not rep:
            return
        if rep.ok:
            self.badge_var.set("VALIDATED")
            self.badge_label.configure(bg="#1f8c4d")
        else:
            self.badge_var.set("INVALID")
            self.badge_label.configure(bg=ACCENT)
        st = gm.map_data.stats
        if st:
            self.status_var.set(st.summary_text())
        diag_sum = (gm.map_data.diagnostics or {}).get("summary", {})
        grade = str(diag_sum.get("grade", "-"))
        self._grade_var.set(f"Grade {grade}")
        if hasattr(self, "_grade_label"):
            self._grade_label.configure(bg=GRADE_COLORS.get(grade, "#334155"))
        if st:
            md = gm.map_data
            weap_cnt = sum(
                1 for th in md.things
                if (td := get_thing_def(th.type_id)) is not None and td.category == "weapon"
            )
            extra_parts: list[str] = [
                f"Diag: {st.diagonal_corridors}",
                f"SatTP: {st.teleport_wings}",
            ]
            if st.secret_exits:
                extra_parts.append(f"SecEx: {st.secret_exits}")
            if st.remote_switches:
                extra_parts.append(f"RemSw: {st.remote_switches}")
            mode_tag = "" if md.game_mode == "singleplayer" else f" [{md.game_mode.upper()}]"
            self._overview_var.set(
                f"Slot:    {md.slot}  ({md.theme}){mode_tag}\n"
                f"Rooms:   {len(md.rooms)}  (Secrets: {st.secrets})\n"
                f"Links:   {st.direct_connections} direct / {st.corridor_connections} hall\n"
                f"Phase9+: {'  •  '.join(extra_parts)}\n"
                f"Enemies: {st.monsters_easy}E / {st.monsters_medium}M / {st.monsters_hard}H\n"
                f"Weapons: {weap_cnt}  •  Grade: {grade}\n"
                f"Shapes:  {st.shaped_rooms}  •  Boss: {st.boss_arenas}"
            )

    def _open_diagnostics(self) -> None:
        gm = self._active_map()
        if not gm:
            messagebox.showwarning("No Map", "Generate a map before opening diagnostics.")
            return
        PlayabilityDiagnosticsDialog(
            self.root,
            gm.map_data,
            on_jump=self._on_diagnostics_jump,
            on_autofix=self._on_autofix_balance,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
        )

    def _on_autofix_balance(self) -> list[str]:
        gm = self._active_map()
        if not gm:
            return []
        cur_cfg = self._read_config_from_vars()
        fixed_cfg, changes = compute_balance_autofix(cur_cfg, gm.map_data, map_index=self.active_map_index)
        if not changes:
            self.status_var.set("Map is already well-balanced — no auto-fix needed.")
            return []
        self._push_undo_snapshot()
        self._load_config_into_vars(fixed_cfg)
        self.preset_var.set("Custom")
        self._preserve_camera = True
        summary = "; ".join(changes[:3])
        if len(changes) > 3:
            summary += f" (+{len(changes) - 3} more)"
        self.status_var.set(f"Auto-Fix applied: {summary}")
        self.trigger_generate(immediate=True)
        return changes

    def _open_seed_browser(self) -> None:
        if self._seed_browser_win is not None and self._seed_browser_win.winfo_exists():
            self._seed_browser_win.lift()
            self._seed_browser_win.focus_force()
            return
        self._seed_browser_win = SeedBrowserDialog(
            self.root,
            self._read_config_from_vars(),
            on_select_seed=self._on_seed_browser_pick,
            ui_font=self.ui_font,
            mono_font=self.mono_font,
        )

    def _on_seed_browser_pick(
        self,
        seed: int,
        gen_wad: GeneratedWad | None = None,
        report: Any = None,
    ) -> None:
        self._push_undo_snapshot()
        self._reset_designer_overrides()
        self.seed_str_var.set(str(int(seed)))
        self.config.seed = int(seed)
        self.selected_room_id = None
        self.selected_edge_key = None
        self._preserve_camera = False
        if self.config.map_count == 1 and gen_wad is not None and report is not None:
            # Cancel any pending stale generation and display the pre-built candidate immediately
            self._gen_job_id += 1
            self._generating = False
            self.current_wad = gen_wad
            self.current_report = report
            self.active_map_index = 0
            self.warp_var.set(1)
            self._rebuild_map_switcher()
            self._update_status_badge()
            self._populate_inspector()
            self.fit_view()
            self.status_var.set(f"Loaded seed {seed} from Seed Browser")
        else:
            self.trigger_generate(immediate=True)

    def _on_diagnostics_jump(self, kind: str, ident: Any) -> None:
        gm = self._active_map()
        if not gm:
            return
        md = gm.map_data
        if kind == "room":
            rm = self._room_by_id(int(ident))
            if rm is None:
                return
            self.select_room(rm.room_id)
            if self._view_mode == "2d":
                self._pan_x = float(rm.cx)
                self._pan_y = float(rm.cy)
                self._zoom = max(self._zoom, 0.22)
                self._redraw_map()
        elif kind == "corridor":
            ek = str(ident)
            cm = self._corridor_by_key(ek)
            if cm is None:
                return
            self.select_corridor(ek)
            if self._view_mode == "2d":
                boxes = cm.get("slice_boxes") or ()
                if boxes:
                    mid = boxes[len(boxes) // 2]
                    self._pan_x = (mid[0] + mid[2]) * 0.5
                    self._pan_y = (mid[1] + mid[3]) * 0.5
                self._zoom = max(self._zoom, 0.22)
                self._redraw_map()

    def _active_map(self) -> GeneratedMap | None:
        if not self.current_wad or not self.current_wad.maps:
            return None
        return self.current_wad.maps[max(0, min(len(self.current_wad.maps) - 1, self.active_map_index))]

    # ------------------------------------------------------------------ Canvas Rendering & Input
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
            draw_fps_canvas(c, md, self._fps_cam)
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
                if f_role == "boom_control":
                    continue
            else:
                b_role = md.sectors[md.sidedefs[ld.back_side].sector_id].role
                if f_role == "boom_control" and b_role == "boom_control":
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

            for rsw in getattr(md, "remote_switch_links", ()) or ():
                sx, sy = self._w2s(*rsw["switch_pos"])
                vx, vy = self._w2s(*rsw["vault_pos"])
                curve = sample_quad_bezier((sx, sy), (vx, vy), steps=12, lift=0.18)
                flat = [coord for pt in curve for coord in pt]
                c.create_line(*flat, fill="#ffd43b", dash=(4, 3), width=1.6, arrow=tk.LAST)
                r = max(3.5, min(6.5, 14 * self._zoom))
                c.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#ffd43b", outline="#0b0d12", width=1)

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
            if cat == "teleport":
                if show_mechanics:
                    sx, sy = self._w2s(th.x, th.y)
                    c.create_oval(sx - 3, sy - 3, sx + 3, sy + 3, fill="#00e5ff", outline="#0b0d12")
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

    # ------------------------------------------------------------------ PNG Export
    def render_map_png(self, path: str | Path, width: int = 1280, height: int = 960) -> Path:
        """Render the currently selected map to a clean high-resolution PNG using Pillow."""
        gm = self._active_map()
        if not gm:
            raise RuntimeError("No generated map to export.")
        hm_mode = self._heatmap_var.get().lower()
        if self._view_mode == "fps":
            cam = self._fps_cam if self._fps_cam is not None else init_fps_camera(gm.map_data)
            return render_fps_png(gm.map_data, cam, path, width=width, height=height)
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
                if f_role == "boom_control":
                    continue
            else:
                b_role = md.sectors[md.sidedefs[ld.back_side].sector_id].role
                if f_role == "boom_control" and b_role == "boom_control":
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
        for rsw in getattr(md, "remote_switch_links", ()) or ():
            _dashed_poly(sample_quad_bezier(pt(*rsw["switch_pos"]), pt(*rsw["vault_pos"]), steps=12, lift=0.18), "#ffd43b", w_px=2)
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


def launch_gui() -> int:
    root = tk.Tk()
    DoomForgeApp(root, auto_generate=True)
    root.mainloop()
    return 0
