"""DoomForge Desktop GUI — Dark Doom-inspired Tkinter studio with live interactive map preview."""

from __future__ import annotations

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
    HEALTH_BALANCES,
    LAYOUT_STYLES,
    LIGHTING_MOODS,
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
from .generator import GeneratedMap, GeneratedWad, generate_wad
from .iso_view import draw_iso_canvas, hit_test_iso, render_iso_png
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
from .things_catalog import get_thing_def
from .validator import ValidationReport, validate_wad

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

        # Viewport pan/zoom & Iso 3D state
        self._view_mode: str = "2d"
        self._iso_angle: float = 35.0
        self._iso_cutaway_var = tk.BooleanVar(value=True)
        self._iso_zoom: float = 0.22
        self._iso_pan_x: float = 0.0
        self._iso_pan_y: float = 0.0
        self._iso_hit_polys: list[tuple[str, Any, list[tuple[float, float]]]] = []
        self._zoom: float = 0.25
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0
        self._drag_start: tuple[int, int, float, float] | None = None
        self._drag_origin_px: tuple[int, int] | None = None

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
        style.configure("CardTitle.TLabel", background=BG_CARD, foreground=GOLD, font=(self.ui_font, 9, "bold"))
        style.configure("CardMuted.TLabel", background=BG_CARD, foreground=FG_MUTED, font=(self.ui_font, 8))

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
            padding=(6, 3),
            width=0,
            font=(self.ui_font, 8),
        )
        style.map("Header.TButton", background=[("active", BTN_DARK_ACTIVE), ("disabled", "#1c202a")])

        style.configure(
            "HeaderActive.TButton",
            background=ACCENT,
            foreground="#ffffff",
            borderwidth=0,
            padding=(7, 3),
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
            padding=(9, 6),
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
        d["extra_map_overrides"] = {
            str(mk): {
                "rooms": {str(rk): rv.to_dict() for rk, rv in mv.get("rooms", {}).items()},
                "edges": {ek: ev.to_dict() for ek, ev in mv.get("edges", {}).items()},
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
        pinned = sum(1 for ov in r_ov.values() if ov.pinned)
        edited = len(r_ov) + len(e_ov)
        nr, ne = len(r_ov), len(e_ov)
        self._insp_counts_var.set(f"{pinned} pin • {edited} edit{'s' if edited != 1 else ''}")
        self.sel_summary_var.set(
            f"{pinned} pinned • {nr} room{'s' if nr != 1 else ''} • {ne} corridor{'s' if ne != 1 else ''}" if edited else ""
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
        # 1. Header bar
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(10, 7))
        header.pack(side="top", fill="x")
        tk.Frame(self.root, height=2, bg=ACCENT).pack(side="top", fill="x")

        brand = ttk.Frame(header, style="Header.TFrame")
        brand.pack(side="left", padx=(0, 10))
        ttk.Label(brand, text="DOOMFORGE", style="Title.TLabel").pack(anchor="w")
        ttk.Label(brand, text=f"Procedural WAD Studio v{__version__}", style="SubTitle.TLabel").pack(anchor="w")

        # Primary action buttons packed BEFORE expanding mid cluster so they never clip at 1200px
        actions = ttk.Frame(header, style="Header.TFrame")
        actions.pack(side="right")
        self.gen_btn = ttk.Button(actions, text="Generate", style="Dark.TButton", command=lambda: self.trigger_generate(immediate=True))
        self.gen_btn.pack(side="left", padx=2)
        self.export_btn = ttk.Button(actions, text="Export WAD", style="Accent.TButton", command=self._on_export_wad)
        self.export_btn.pack(side="left", padx=2)
        self.play_btn = ttk.Button(actions, text="Play", style="Dark.TButton", command=self._on_play)
        self.play_btn.pack(side="left", padx=(2, 0))

        # Presets + Seed + Designer cluster
        mid = ttk.Frame(header, style="Header.TFrame")
        mid.pack(side="left", fill="x", expand=True)

        ttk.Label(mid, text="Preset:", style="Header.TLabel").pack(side="left", padx=(0, 2))
        self.preset_combo = ttk.Combobox(
            mid,
            textvariable=self.preset_var,
            values=["Custom", *PRESETS.keys()],
            state="readonly",
            width=12,
        )
        self.preset_combo.pack(side="left", padx=(0, 3))
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)

        ttk.Button(mid, text="Save", style="Header.TButton", command=self._on_save_preset).pack(side="left", padx=1)
        ttk.Button(mid, text="Load", style="Header.TButton", command=self._on_load_preset).pack(side="left", padx=(1, 6))

        ttk.Label(mid, text="Seed:", style="Header.TLabel").pack(side="left", padx=(0, 2))
        seed_entry = ttk.Entry(mid, textvariable=self.seed_str_var, width=8, font=(self.mono_font, 9))
        seed_entry.pack(side="left", padx=(0, 2))
        seed_entry.bind("<Return>", lambda _e: self.trigger_generate(immediate=True))
        ttk.Button(mid, text="Rand", style="Header.TButton", command=self._on_random_seed).pack(side="left", padx=1)
        ttk.Button(mid, text="Re-roll", style="Header.TButton", command=self._on_reroll_unpinned).pack(side="left", padx=1)
        ttk.Button(mid, text="Themes", style="Header.TButton", command=self._on_open_theme_editor).pack(side="left", padx=(5, 1))
        ttk.Button(mid, text="Prefabs", style="Header.TButton", command=self._on_open_prefab_library).pack(side="left", padx=1)
        ttk.Button(mid, text="Campaign", style="Header.TButton", command=self._on_open_campaign_editor).pack(side="left", padx=1)

        # 2. Main 3-Pane Split Container
        body = ttk.Frame(self.root, style="Root.TFrame")
        body.pack(side="top", fill="both", expand=True)
        self._body_frame = body

        # Left 4-tab control panel (330px so 1200px min-width stays spacious)
        left = ttk.Frame(body, style="Panel.TFrame", width=330)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Frame(body, width=1, bg=BORDER).pack(side="left", fill="y")

        self.notebook = ttk.Notebook(left)
        self.notebook.pack(fill="both", expand=True, padx=5, pady=5)

        self._build_tab_general()
        self._build_tab_architecture()
        self._build_tab_combat()
        self._build_tab_launch()

        # Docked Right Room/Corridor Inspector Panel
        self._inspector_panel = ttk.Frame(body, style="Panel.TFrame", width=270)
        self._inspector_panel.pack(side="right", fill="y")
        self._inspector_panel.pack_propagate(False)
        self._inspector_divider = tk.Frame(body, width=1, bg=BORDER)
        self._inspector_divider.pack(side="right", fill="y")
        self._build_inspector_panel(self._inspector_panel)

        # Center Interactive Map Viewport
        center = ttk.Frame(body, style="Root.TFrame")
        center.pack(side="left", fill="both", expand=True)
        self._center_frame = center

        # Viewport Toolbar (2 compact rows so nothing clips even at 1200px min-width)
        vbar = ttk.Frame(center, style="Header.TFrame", padding=(5, 4))
        vbar.pack(side="top", fill="x")
        tk.Frame(center, height=1, bg=BORDER).pack(side="top", fill="x")

        vbar_top = ttk.Frame(vbar, style="Header.TFrame")
        vbar_top.pack(side="top", fill="x", pady=(0, 2))

        self.switcher_frame = ttk.Frame(vbar_top, style="Header.TFrame")
        self.switcher_frame.pack(side="left", padx=(0, 3))

        self._insp_toggle_btn = ttk.Button(vbar_top, text="Inspector", style="Header.TButton", command=self._toggle_inspector)
        self._insp_toggle_btn.pack(side="right", padx=(1, 0))
        ttk.Button(vbar_top, text="Fit", style="Header.TButton", command=self.fit_view).pack(side="right", padx=1)
        ttk.Button(vbar_top, text="Sheet", style="Header.TButton", command=self._on_export_sheet).pack(side="right", padx=1)
        ttk.Button(vbar_top, text="PNG", style="Header.TButton", command=self._on_export_png).pack(side="right", padx=1)
        self._redo_btn = ttk.Button(vbar_top, text="↷", style="Header.TButton", command=self.redo)
        self._redo_btn.pack(side="right", padx=1)
        self._undo_btn = ttk.Button(vbar_top, text="↶", style="Header.TButton", command=self.undo)
        self._undo_btn.pack(side="right", padx=1)

        self._cutaway_chk = ttk.Checkbutton(
            vbar_top, text="Cutaway", variable=self._iso_cutaway_var,
            style="Bar.TCheckbutton", command=self._redraw_map,
        )
        self._cutaway_chk.pack(side="right", padx=(2, 2))
        self._rot_right_btn = ttk.Button(vbar_top, text="⟳", style="Header.TButton", command=lambda: self._rotate_iso(45.0))
        self._rot_right_btn.pack(side="right", padx=1)
        self._rot_left_btn = ttk.Button(vbar_top, text="⟲", style="Header.TButton", command=lambda: self._rotate_iso(-45.0))
        self._rot_left_btn.pack(side="right", padx=1)
        self._iso_btn = ttk.Button(vbar_top, text="Iso 3D", style="Header.TButton", command=lambda: self.set_view_mode("iso"))
        self._iso_btn.pack(side="right", padx=1)
        self._2d_btn = ttk.Button(vbar_top, text="2D", style="HeaderActive.TButton", command=lambda: self.set_view_mode("2d"))
        self._2d_btn.pack(side="right", padx=(2, 1))
        self._update_view_buttons()

        layers_frame = ttk.Frame(vbar, style="Header.TFrame")
        layers_frame.pack(side="top", fill="x")
        for key, label in (
            ("sectors", "Sectors"),
            ("doors", "Doors"),
            ("monsters", "Monsters"),
            ("items", "Items"),
            ("secrets", "Secrets"),
            ("mechanics", "Mechanics"),
            ("flow", "Flow"),
            ("grid", "Grid"),
            ("bsp", "BSP"),
        ):
            ttk.Checkbutton(
                layers_frame,
                text=label,
                variable=self._layer_vars[key],
                style="Bar.TCheckbutton",
                command=self._redraw_map,
            ).pack(side="left", padx=(0, 6))

        # Row 3: Compact heatmap, sightlines, chokepoints & diagnostics strip
        self._vbar_diag = ttk.Frame(vbar, style="Header.TFrame")
        self._vbar_diag.pack(side="top", fill="x", pady=(2, 0))
        ttk.Label(self._vbar_diag, text="Heatmap:", style="Bar.TLabel").pack(side="left", padx=(0, 3))
        self._heatmap_combo = ttk.Combobox(
            self._vbar_diag,
            textvariable=self._heatmap_var,
            values=("Off", "Combat", "Resources"),
            state="readonly",
            width=9,
        )
        self._heatmap_combo.bind("<<ComboboxSelected>>", lambda _e: self._redraw_map())
        self._heatmap_combo.pack(side="left", padx=(0, 8))
        ttk.Checkbutton(
            self._vbar_diag,
            text="Sightlines",
            variable=self._layer_vars["sightlines"],
            style="Bar.TCheckbutton",
            command=self._redraw_map,
        ).pack(side="left", padx=(0, 6))
        ttk.Checkbutton(
            self._vbar_diag,
            text="Chokepoints",
            variable=self._layer_vars["chokepoints"],
            style="Bar.TCheckbutton",
            command=self._redraw_map,
        ).pack(side="left", padx=(0, 6))

        ttk.Button(
            self._vbar_diag,
            text="Diagnostics…",
            style="Header.TButton",
            command=self._open_diagnostics,
        ).pack(side="right", padx=(2, 0))
        ttk.Button(
            self._vbar_diag,
            text="Seeds…",
            style="Header.TButton",
            command=self._open_seed_browser,
        ).pack(side="right", padx=(2, 1))
        self._grade_label = tk.Label(
            self._vbar_diag,
            textvariable=self._grade_var,
            bg="#334155",
            fg="#ffffff",
            font=(self.mono_font, 7, "bold"),
            padx=6,
            pady=1,
        )
        self._grade_label.pack(side="right", padx=(2, 2))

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
        self.canvas.bind("<Button-4>", lambda e: self._zoom_at(e.x, e.y, 1.18))
        self.canvas.bind("<Button-5>", lambda e: self._zoom_at(e.x, e.y, 1.0 / 1.18))
        self.canvas.bind("<Key-q>", lambda _e: self._rotate_iso(-15.0))
        self.canvas.bind("<Key-e>", lambda _e: self._rotate_iso(15.0))

        # Bottom Status + Validation Badge Bar
        tk.Frame(self.root, height=1, bg=BORDER).pack(side="bottom", fill="x")
        footer = ttk.Frame(self.root, style="Header.TFrame", padding=(12, 6))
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
        ttk.Label(footer, textvariable=self.status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------------ Tab Helpers
    def _add_section(self, parent: ttk.Frame, title: str, row: int) -> int:
        ttk.Label(parent, text=title.upper(), style="Section.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="w", padx=10, pady=(12, 4)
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
    ) -> tuple[ttk.Combobox, int]:
        ttk.Label(parent, text=label, style="Field.TLabel").grid(row=row, column=0, sticky="w", padx=10, pady=4)
        cb = ttk.Combobox(parent, textvariable=self._vars[var_key], values=list(values), state="readonly", width=15)
        cb.grid(row=row, column=1, sticky="ew", padx=(4, 10), pady=4)

        def _cb(_e: Any) -> None:
            if on_change:
                on_change()
            if var_key in ("game", "size", "layout"):
                self._reset_designer_overrides()
                self._preserve_camera = False
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        cb.bind("<<ComboboxSelected>>", _cb)
        return cb, row + 1

    def _add_check(self, parent: ttk.Frame, label: str, var_key: str, row: int) -> int:
        def _cmd() -> None:
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        chk = ttk.Checkbutton(parent, text=label, variable=self._vars[var_key], style="Dark.TCheckbutton", command=_cmd)
        chk.grid(row=row, column=0, columnspan=2, sticky="w", padx=10, pady=3)
        return row + 1

    def _add_spin(self, parent: ttk.Frame, label: str, var_key: str, lo: int, hi: int, row: int) -> tuple[ttk.Spinbox, int]:
        ttk.Label(parent, text=label, style="Field.TLabel").grid(row=row, column=0, sticky="w", padx=10, pady=4)

        def _chg() -> None:
            self.preset_var.set("Custom")
            self.trigger_generate(immediate=False)

        sp = ttk.Spinbox(parent, from_=lo, to=hi, textvariable=self._vars[var_key], width=8, command=_chg)
        sp.grid(row=row, column=1, sticky="w", padx=(4, 10), pady=4)
        sp.bind("<Return>", lambda _e: _chg())
        return sp, row + 1

    # ------------------------------------------------------------------ 4 Tabs
    def _build_tab_general(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="General")
        f = sf.inner
        f.columnconfigure(1, weight=1)
        r = 0

        r = self._add_section(f, "Game & WAD Package", r)
        _, r = self._add_combo(f, "Target Game", "game", GAMES, r, on_change=self._update_map_count_limit)
        self.map_count_spin, r = self._add_spin(f, "Map Count", "map_count", 1, 32, r)
        self.episode_combo, r = self._add_combo(f, "Doom I Episode", "episode", (1, 2, 3, 4), r)
        ttk.Label(f, text="WAD Title", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        ttk.Entry(f, textvariable=self._vars["wad_title"]).grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=4)
        r += 1

        ttk.Label(f, textvariable=self._campaign_status_var, style="Muted.TLabel", wraplength=290).grid(
            row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 2)
        )
        r += 1
        ttk.Button(
            f, text="Open Campaign Builder…", style="Dark.TButton", command=self._on_open_campaign_editor
        ).grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 6))
        r += 1

        r = self._add_section(f, "World Layout", r)
        _, r = self._add_combo(f, "Map Size", "size", MAP_SIZES, r)
        self.theme_combo, r = self._add_combo(f, "Theme", "theme", list_all_theme_names(include_mixed=True), r)
        _, r = self._add_combo(f, "Layout Style", "layout", LAYOUT_STYLES, r)
        _, r = self._add_combo(f, "Corridor Width", "corridor_width", CORRIDOR_WIDTHS, r)

        ttk.Label(f, text="Loop Factor", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=(6, 2))
        self.loop_val_label = ttk.Label(f, text="0.25", style="Muted.TLabel")
        self.loop_val_label.grid(row=r, column=1, sticky="e", padx=10, pady=(6, 2))
        r += 1

        def _on_loop(v: str) -> None:
            fv = round(float(v), 2)
            self.loop_val_label.configure(text=f"{fv:.2f}")

        sc = ttk.Scale(f, from_=0.0, to=1.0, variable=self._vars["loop_factor"], command=_on_loop)
        sc.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))
        sc.bind("<ButtonRelease-1>", lambda _e: (self.preset_var.set("Custom"), self.trigger_generate(immediate=False)))
        r += 1

        ttk.Label(
            f,
            text="Tip: Loops stay inside the same key-lock zone\nso progression is always solvable.",
            style="Muted.TLabel",
            justify="left",
        ).grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 12))

    def _build_tab_architecture(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Architecture")
        f = sf.inner
        f.columnconfigure(1, weight=1)
        r = 0

        r = self._add_section(f, "Structure & Atmosphere", r)
        _, r = self._add_combo(f, "Room Detail", "room_detail", ROOM_DETAILS, r)
        _, r = self._add_combo(f, "Verticality", "verticality", VERTICALITIES, r)
        _, r = self._add_combo(f, "Door Frequency", "door_frequency", DOOR_FREQUENCIES, r)
        _, r = self._add_combo(f, "Lighting Mood", "lighting", LIGHTING_MOODS, r)
        _, r = self._add_combo(f, "Decorations", "decoration_density", DECORATION_DENSITIES, r)

        r = self._add_section(f, "Architectural Features", r)
        r = self._add_check(f, "Outdoor Sky Courtyards (F_SKY1)", "include_outdoor", r)
        r = self._add_check(f, "Damaging Hazard Pits (Nukage/Lava)", "include_hazards", r)
        r = self._add_check(f, "Recessed Lookout Windows", "include_windows", r)
        r = self._add_check(f, "Interior Symmetrical Pillars", "include_pillars", r)
        r = self._add_check(f, "45° Octagonal Room Chamfers", "include_octagons", r)
        r = self._add_check(f, "Outdoor Sky Battlements / Parapets", "include_parapets", r)
        r = self._add_check(f, "Shaped Rooms (L/T Cutout Silhouettes)", "include_shaped_rooms", r)
        r = self._add_check(f, "Dynamic Lighting (Flicker / Blink / Glow)", "include_dynamic_lights", r)
        r = self._add_check(f, "Sound Blocking & Ambush Staging", "include_sound_blocking", r)

        r = self._add_section(f, "Interactive Mechanics & Setpieces", r)
        r = self._add_check(f, "Corridor Lifts / Elevators", "include_lifts", r)
        r = self._add_check(f, "Teleporter Pairs (Same Sub-Zone)", "include_teleporters", r)
        r = self._add_check(f, "Key-Pickup Ambush Trap Closets", "include_traps", r)
        r = self._add_check(f, "Switch-Operated Security Bars", "include_switch_bars", r)
        r = self._add_check(f, "Switch-Raised Hazard Bridges (S1 20)", "include_bridges", r)
        r = self._add_check(f, "Corridor Crushing Ceiling Traps (WR 73)", "include_crushers", r)
        r = self._add_check(f, "Boss Arena Finale Setpiece", "include_boss_arena", r)
        r = self._add_check(f, "Setpiece Rooms (Arenas, Towers, Bridges)", "include_setpieces", r)

        ttk.Label(
            f,
            text="All mechanics use universal Doom I & II specials\nand are strictly verified for solvability.",
            style="Muted.TLabel",
            justify="left",
        ).grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 12))

    def _build_tab_combat(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Combat")
        f = sf.inner
        f.columnconfigure(1, weight=1)
        r = 0

        r = self._add_section(f, "Progression & Secrets", r)
        _, r = self._add_spin(f, "Key Locks (0–3)", "key_count", 0, 3, r)
        _, r = self._add_spin(f, "Secret Rooms (0–5)", "secret_count", 0, 5, r)

        r = self._add_section(f, "Monsters & Supplies", r)
        _, r = self._add_combo(f, "Monster Density", "monster_density", MONSTER_DENSITIES, r)
        _, r = self._add_combo(f, "Monster Tier", "monster_tier", MONSTER_TIERS, r)
        _, r = self._add_combo(f, "Ammo Balance", "ammo_balance", AMMO_BALANCES, r)
        _, r = self._add_combo(f, "Health / Armor", "health_balance", HEALTH_BALANCES, r)

        r = self._add_section(f, "Gameplay Options", r)
        r = self._add_check(f, "Explosive Barrels", "include_barrels", r)
        r = self._add_check(f, "Co-op Starts (Players 2–4)", "include_coop_starts", r)
        r = self._add_check(f, "Deathmatch Arena Starts", "include_dm_starts", r)
        r = self._add_check(f, "Progressive Multi-Map Difficulty", "progressive_difficulty", r)
        r = self._add_check(f, "Allow Cyberdemon / Spider Mastermind", "allow_cyber_spider", r)

    def _build_tab_launch(self) -> None:
        sf = _ScrollableFrame(self.notebook)
        self.notebook.add(sf, text="Launch")
        f = sf.inner
        f.columnconfigure(1, weight=1)
        r = 0

        r = self._add_section(f, "Source Port & IWAD", r)
        ttk.Label(f, text="Source Port", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        ttk.Combobox(f, textvariable=self.port_var, values=self._detected_ports, width=18).grid(
            row=r, column=1, sticky="ew", padx=(4, 10), pady=4
        )
        r += 1
        ttk.Button(f, text="Browse Port...", style="Dark.TButton", command=self._browse_port).grid(
            row=r, column=1, sticky="e", padx=10, pady=(0, 6)
        )
        r += 1

        ttk.Label(f, text="IWAD File", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        ttk.Combobox(f, textvariable=self.iwad_var, values=self._detected_iwads, width=18).grid(
            row=r, column=1, sticky="ew", padx=(4, 10), pady=4
        )
        r += 1
        ttk.Button(f, text="Browse IWAD...", style="Dark.TButton", command=self._browse_iwad).grid(
            row=r, column=1, sticky="e", padx=10, pady=(0, 6)
        )
        r += 1

        r = self._add_section(f, "Session Settings", r)
        ttk.Label(f, text="Skill (1–5)", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        ttk.Spinbox(f, from_=1, to=5, textvariable=self.skill_var, width=8).grid(
            row=r, column=1, sticky="w", padx=(4, 10), pady=4
        )
        r += 1
        ttk.Label(f, text="Warp Map #", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=4)
        ttk.Spinbox(f, from_=1, to=32, textvariable=self.warp_var, width=8).grid(
            row=r, column=1, sticky="w", padx=(4, 10), pady=4
        )
        r += 1

        btn_row = ttk.Frame(f, style="Panel.TFrame")
        btn_row.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=12)
        ttk.Button(btn_row, text="Save Paths", style="Dark.TButton", command=self._save_paths).pack(side="left", padx=(0, 6))
        ttk.Button(btn_row, text="Launch Now", style="Accent.TButton", command=self._on_play).pack(side="left")
        r += 1

        detected_text = (
            f"Detected ports: {len(self._detected_ports)}\n"
            f"Detected IWADs: {len(self._detected_iwads)}\n\n"
            "Works with GZDoom, DSDA-Doom, PrBoom+,\nWoof, Crispy Doom, Chocolate Doom,\n"
            "and Freedoom 1 / 2."
        )
        ttk.Label(f, text=detected_text, style="Muted.TLabel", justify="left").grid(
            row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 12)
        )

    # ------------------------------------------------------------------ Room Inspector Panel
    def _build_inspector_panel(self, parent: ttk.Frame) -> None:
        head = ttk.Frame(parent, style="Header.TFrame", padding=(10, 7))
        head.pack(side="top", fill="x")
        ttk.Label(head, textvariable=self._insp_header_var, style="Section.TLabel", background=BG_HEADER).pack(side="left")
        ttk.Label(head, textvariable=self._insp_counts_var, style="SubTitle.TLabel").pack(side="right")
        tk.Frame(parent, height=1, bg=BORDER).pack(side="top", fill="x")

        # Empty state (shown when no room selected)
        self._insp_empty_frame = ttk.Frame(parent, style="Panel.TFrame", padding=(12, 16))
        ttk.Label(
            self._insp_empty_frame,
            text="No Room Selected",
            style="Section.TLabel",
            font=(self.ui_font, 10, "bold"),
        ).pack(anchor="w", pady=(0, 8))
        ttk.Label(
            self._insp_empty_frame,
            text=(
                "Click any room on the map to inspect and customize:\n\n"
                "• Archetype / Setpiece\n"
                "• Theme & Custom Themes\n"
                "• Floor height & ceiling delta\n"
                "• Lighting & monster scale\n"
                "• Outdoor sky, pillars, octagon\n\n"
                "Pin rooms to keep them locked when clicking 'Re-roll Unpinned'.\n"
                "Right-click a room for quick actions."
            ),
            style="Muted.TLabel",
            justify="left",
            wraplength=235,
        ).pack(anchor="w", pady=(0, 14))
        ttk.Button(
            self._insp_empty_frame,
            text="Clear All Edits",
            style="Dark.TButton",
            command=self._on_clear_all_overrides,
        ).pack(fill="x", pady=4)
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
        ttk.Label(card, textvariable=self._insp_meta_var, style="CardMuted.TLabel", wraplength=220, justify="left").pack(anchor="w", pady=(2, 0))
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
        r += 1

        # Custom Label
        ttk.Label(f, text="Label", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=3)
        name_entry = ttk.Entry(f, textvariable=self._insp_name_var)
        name_entry.grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=3)
        name_entry.bind("<Return>", lambda _e: self._apply_inspector_override(field="name"))
        name_entry.bind("<FocusOut>", lambda _e: self._apply_inspector_override(field="name"))
        r += 1

        # Archetype / Setpiece
        ttk.Label(f, text="Archetype", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=3)
        self._insp_role_combo = ttk.Combobox(f, textvariable=self._insp_role_var, values=["standard"], state="readonly", width=13)
        self._insp_role_combo.grid(row=r, column=1, sticky="ew", padx=(4, 10), pady=3)
        self._insp_role_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_inspector_override(field="role"))
        r += 1

        self._insp_role_hint = ttk.Label(f, textvariable=self._insp_role_hint_var, style="Muted.TLabel", wraplength=235)
        self._insp_role_hint.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 2))
        r += 1

        # Theme + Edit shortcut
        ttk.Label(f, text="Theme", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=3)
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
        ttk.Button(theme_row, text="Edit…", style="Header.TButton", width=5, command=self._on_open_theme_editor).pack(side="right", padx=(3, 0))
        r += 1

        # Elevation
        ttk.Label(f, text="GEOMETRY & LIGHT", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 3))
        r += 1

        ttk.Label(f, text="Floor Height", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=3)
        fl_sp = ttk.Spinbox(
            f, from_=-96, to=160, increment=16, textvariable=self._insp_floor_var, width=7,
            command=lambda: self._apply_inspector_override(field="floor"),
        )
        fl_sp.grid(row=r, column=1, sticky="w", padx=(4, 10), pady=3)
        fl_sp.bind("<Return>", lambda _e: self._apply_inspector_override(field="floor"))
        r += 1

        ttk.Label(f, text="Ceil Delta", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=3)
        cl_sp = ttk.Spinbox(
            f, from_=128, to=256, increment=16, textvariable=self._insp_ceil_delta_var, width=7,
            command=lambda: self._apply_inspector_override(field="ceil"),
        )
        cl_sp.grid(row=r, column=1, sticky="w", padx=(4, 10), pady=3)
        cl_sp.bind("<Return>", lambda _e: self._apply_inspector_override(field="ceil"))
        r += 1

        # Light slider
        ttk.Label(f, text="Light Level", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=(5, 1))
        ttk.Label(f, textvariable=self._insp_light_readout, style="Muted.TLabel").grid(row=r, column=1, sticky="e", padx=10, pady=(5, 1))
        r += 1
        light_sc = ttk.Scale(
            f, from_=80, to=248, variable=self._insp_light_var,
            command=lambda v: self._insp_light_readout.set(str(int(round(float(v))))),
        )
        light_sc.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4))
        light_sc.bind("<ButtonRelease-1>", lambda _e: self._apply_inspector_override(field="light"))
        r += 1

        # Monster scale slider
        ttk.Label(f, text="Monsters", style="Field.TLabel").grid(row=r, column=0, sticky="w", padx=10, pady=(4, 1))
        ttk.Label(f, textvariable=self._insp_monster_readout, style="Muted.TLabel").grid(row=r, column=1, sticky="e", padx=10, pady=(4, 1))
        r += 1

        def _on_mon_drag(v: str) -> None:
            snapped = round(float(v) * 4.0) / 4.0
            self._insp_monster_readout.set(f"{snapped:.2f}x (Empty)" if snapped == 0 else f"{snapped:.2f}x")

        mon_sc = ttk.Scale(f, from_=0.0, to=2.5, variable=self._insp_monster_var, command=_on_mon_drag)
        mon_sc.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4))
        mon_sc.bind("<ButtonRelease-1>", lambda _e: self._apply_inspector_override(field="monsters"))
        r += 1

        # Features
        ttk.Label(f, text="FEATURES", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 2))
        r += 1
        self._insp_outdoor_chk = ttk.Checkbutton(
            f, text="Outdoor Sky (F_SKY1)", variable=self._insp_outdoor_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="outdoor"),
        )
        self._insp_outdoor_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        r += 1
        self._insp_pillars_chk = ttk.Checkbutton(
            f, text="Interior Pillars", variable=self._insp_pillars_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="pillars"),
        )
        self._insp_pillars_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        r += 1
        self._insp_octagon_chk = ttk.Checkbutton(
            f, text="Octagon Chamfers", variable=self._insp_octagon_var, style="Dark.TCheckbutton",
            command=lambda: self._apply_inspector_override(field="octagon"),
        )
        self._insp_octagon_chk.grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=2)
        r += 1

        # Prefab section
        ttk.Label(f, text="PREFAB", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 3))
        r += 1
        pf_row = ttk.Frame(f, style="Panel.TFrame")
        pf_row.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=2)
        self._insp_prefab_combo = ttk.Combobox(pf_row, textvariable=self._insp_prefab_var, values=["(None)"], state="readonly", width=11)
        self._insp_prefab_combo.pack(side="left", fill="x", expand=True)
        ttk.Button(pf_row, text="Apply", style="Header.TButton", width=5, command=self._on_apply_room_prefab).pack(side="right", padx=(3, 0))
        r += 1
        ttk.Button(f, text="Save Room as Prefab…", style="Dark.TButton", command=lambda: self._on_open_prefab_library(capture=True)).grid(
            row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(2, 4)
        )
        r += 1

        # Room Action buttons
        ttk.Label(f, text="ACTIONS", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 3))
        r += 1
        btn_wrap = ttk.Frame(f, style="Panel.TFrame")
        btn_wrap.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=(2, 12))
        ttk.Button(btn_wrap, text="Re-roll This Room", style="Accent.TButton", command=lambda: self._reroll_single_room(self.selected_room_id)).pack(fill="x", pady=2)
        ttk.Button(btn_wrap, text="Reset Room", style="Dark.TButton", command=lambda: self._reset_single_room(self.selected_room_id)).pack(fill="x", pady=2)
        ttk.Button(btn_wrap, text="Clear All Edits", style="Dark.TButton", command=self._on_clear_all_overrides).pack(fill="x", pady=2)

        # Corridor Inspector scrollable panel (shown when a corridor is selected)
        self._insp_corridor_scroll = _ScrollableFrame(parent)
        cf = self._insp_corridor_scroll.inner
        cf.columnconfigure(1, weight=1)
        cr = 0
        c_card = ttk.Frame(cf, style="Card.TFrame", padding=(8, 7))
        c_card.grid(row=cr, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 6))
        ttk.Label(c_card, textvariable=self._corr_title_var, style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(c_card, textvariable=self._corr_meta_var, style="CardMuted.TLabel", wraplength=220, justify="left").pack(anchor="w", pady=(2, 0))
        cr += 1

        ttk.Label(cf, text="CORRIDOR OPTIONS", style="Section.TLabel").grid(row=cr, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 3))
        cr += 1
        for label, var, choices, field_key in (
            ("Door Mode", self._corr_door_var, EDGE_DOOR_MODES, "door_mode"),
            ("Key Lock", self._corr_lock_var, EDGE_KEY_LOCKS, "key_lock"),
            ("Elevation Mech", self._corr_lift_var, EDGE_LIFT_MODES, "lift_mode"),
            ("Security Bar", self._corr_bar_var, EDGE_BAR_MODES, "switch_bar"),
        ):
            ttk.Label(cf, text=label, style="Field.TLabel").grid(row=cr, column=0, sticky="w", padx=10, pady=4)
            cb = ttk.Combobox(cf, textvariable=var, values=list(choices), state="readonly", width=13)
            cb.grid(row=cr, column=1, sticky="ew", padx=(4, 10), pady=4)
            cb.bind("<<ComboboxSelected>>", lambda _e, fk=field_key: self._apply_corridor_override(fk))
            cr += 1

        ttk.Label(cf, textvariable=self._corr_warn_var, foreground=GOLD, background=BG_PANEL, font=(self.ui_font, 8), wraplength=235, justify="left").grid(
            row=cr, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 4)
        )
        cr += 1
        c_btns = ttk.Frame(cf, style="Panel.TFrame")
        c_btns.grid(row=cr, column=0, columnspan=2, sticky="ew", padx=10, pady=(8, 12))
        ttk.Button(c_btns, text="Reset Corridor", style="Dark.TButton", command=self._reset_selected_corridor).pack(fill="x", pady=2)
        ttk.Button(c_btns, text="Clear All Edits", style="Dark.TButton", command=self._on_clear_all_overrides).pack(fill="x", pady=2)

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
            self._insp_header_var.set("CORRIDOR INSPECTOR")
            self._insp_scroll.pack_forget()
            self._insp_corridor_scroll.pack(fill="both", expand=True)
            self._inspector_loading = True
            try:
                e_ov = self.config.get_edge_overrides(self.active_map_index).get(cm["edge_key"])
                self._corr_title_var.set(f"Corridor #{cm['room_a']} ↔ #{cm['room_b']}")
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

            self._insp_outdoor_chk.configure(state="disabled" if rm.role in ("secret", "spiral_tower") else "normal")
            self._insp_pillars_chk.configure(
                state="disabled"
                if (rm.is_boss_arena or rm.role in ("secret", "spiral_tower", "nukage_bridge", "overlook_hall", "boss_arena"))
                else "normal"
            )
            self._insp_octagon_chk.configure(
                state="disabled"
                if (rm.is_boss_arena or rm.role in ("secret", "spiral_tower", "nukage_bridge", "computer_lab", "overlook_hall", "boss_arena"))
                else "normal"
            )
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
        self._preserve_camera = True
        self._update_counts_label()
        self._populate_inspector()
        self.trigger_generate(immediate=True)

    # ------------------------------------------------------------------ View Mode & Studio Dialogs
    def _update_view_buttons(self) -> None:
        if not hasattr(self, "_2d_btn"):
            return
        is_iso = self._view_mode == "iso"
        self._2d_btn.configure(style="Header.TButton" if is_iso else "HeaderActive.TButton")
        self._iso_btn.configure(style="HeaderActive.TButton" if is_iso else "Header.TButton")
        st = "normal" if is_iso else "disabled"
        self._rot_left_btn.configure(state=st)
        self._rot_right_btn.configure(state=st)
        self._cutaway_chk.configure(state=st)

    def set_view_mode(self, mode: str) -> None:
        if mode not in ("2d", "iso"):
            return
        self._view_mode = mode
        self._update_view_buttons()
        self.fit_view()

    def _rotate_iso(self, delta_deg: float) -> None:
        if self._view_mode != "iso":
            return
        self._iso_angle = (self._iso_angle + delta_deg) % 360.0
        self._redraw_map()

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
            self.config.extra_map_overrides.setdefault(idx, {"rooms": {}, "edges": {}})["rooms"] = pinned_ov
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
                "Select both a Doom source port executable and an IWAD (doom2.wad, doom.wad, freedoom2.wad, or freedoom1.wad) in the Launch tab.",
            )
            self.notebook.select(3)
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
                rep = validate_wad(gen.wad_bytes, game=cfg.game)
                self._result_queue.put((job_id, gen, rep, None))
            except Exception as exc:
                self._result_queue.put((job_id, None, None, str(exc)))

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

    def _on_pan_start(self, evt: Any) -> None:
        if self._view_mode == "iso":
            self._drag_start = (evt.x, evt.y, self._iso_pan_x, self._iso_pan_y)
        else:
            self._drag_start = (evt.x, evt.y, self._pan_x, self._pan_y)
        self._drag_origin_px = (evt.x, evt.y)

    def _on_pan_move(self, evt: Any) -> None:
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
            rm = self._room_at_world(wx, wy)
            if rm is not None:
                self.select_room(rm.room_id)
                return
            cm = self._corridor_at_world(wx, wy)
            if cm is not None:
                self.select_corridor(cm["edge_key"])
                return
            self.selected_edge_key = None
            self.select_room(None)

    def _on_canvas_right_click(self, evt: Any) -> None:
        rm: RoomMeta | None = None
        cm: dict[str, Any] | None = None
        if self._view_mode == "iso":
            hit = hit_test_iso(self._iso_hit_polys, evt.x, evt.y)
            if hit is not None:
                if hit[0] == "room":
                    rm = self._room_by_id(int(hit[1]))
                else:
                    cm = self._corridor_by_key(str(hit[1]))
        else:
            wx, wy = self._s2w(evt.x, evt.y)
            rm = self._room_at_world(wx, wy)
            if rm is None:
                cm = self._corridor_at_world(wx, wy)

        menu = tk.Menu(self.root, tearoff=0, bg=BG_CARD, fg=FG_PRIMARY, activebackground=ACCENT, activeforeground="#ffffff")
        if rm is not None:
            self.select_room(rm.room_id)
            ov = self.config.get_room_overrides(self.active_map_index).get(rm.room_id)
            is_pinned = bool(ov.pinned) if ov is not None else bool(rm.pinned)
            pin_label = f"Unpin Room (#{rm.room_id})" if is_pinned else f"Pin Room (#{rm.room_id})"

            def _toggle_pin(target_rm: RoomMeta = rm, cur_pin: bool = is_pinned) -> None:
                self._insp_pin_var.set(not cur_pin)
                self._on_inspector_pin_toggle()

            menu.add_command(label=pin_label, command=_toggle_pin)
            menu.add_command(label="Re-roll This Room", command=lambda r=rm.room_id: self._reroll_single_room(r))
            menu.add_command(label="Save Room as Prefab…", command=lambda: self._on_open_prefab_library(capture=True))
            menu.add_command(label="Reset Room Overrides", command=lambda r=rm.room_id: self._reset_single_room(r))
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
        menu.add_command(label="Open Theme Editor…", command=self._on_open_theme_editor)
        menu.add_command(label="Open Prefab Library…", command=self._on_open_prefab_library)
        try:
            menu.tk_popup(evt.x_root, evt.y_root)
        finally:
            menu.grab_release()

    def _on_canvas_zoom(self, evt: Any) -> None:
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
                        parts.append(f"Corridor #{cm['room_a']}↔#{cm['room_b']} ({cm['kind'].upper()} | Δh:{cm['elev_delta']:+d} | Key:{lock_txt})")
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
                parts.append(f"Corridor #{cm['room_a']}↔#{cm['room_b']} ({cm['kind'].upper()} | {cm['width_units']}u | Δh:{cm['elev_delta']:+d} | Key:{lock_txt}){warn_tag}")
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

        # 1. Room fills (sector preview or heatmap overlay)
        if show_sectors or heatmap_mode in ("combat", "resources"):
            room_metrics = (md.diagnostics or {}).get("room_metrics", {})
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
                if self._zoom >= 0.08:
                    cx, cy = self._w2s(rm.cx, rm.cy)
                    _, top_y = self._w2s(rm.cx, rm.y1)
                    is_key_room = rm.is_boss_arena or rm.role in (
                        "start", "exit", "key_shrine", "secret",
                        "tiered_arena", "spiral_tower", "nukage_bridge", "computer_lab",
                        "overlook_hall", "boss_arena",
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
            elif ld.kind == "trap_door":
                col = "#ff6b35" if show_mechanics else "#cbd5e1"
                c.create_line(sx0, sy0, sx1, sy1, fill=col, width=2, dash=(2, 2) if show_mechanics else ())
            elif ld.kind == "exit_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#ff3b30", width=4)
            elif ld.kind == "bar_switch":
                c.create_line(sx0, sy0, sx1, sy1, fill="#f72585", width=4)
            elif ld.kind == "bar":
                c.create_line(sx0, sy0, sx1, sy1, fill="#f72585" if show_mechanics else "#cbd5e1", width=3)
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

        # 3b. Selected & Pinned room highlight borders + PIN badges
        for rm in md.rooms:
            if rm.role == "secret" and not show_secrets:
                continue
            ov = room_ovs.get(rm.room_id)
            is_pinned = bool(ov.pinned) if ov is not None else bool(rm.pinned)
            is_selected = rm.room_id == self.selected_room_id
            if is_pinned or is_selected:
                pts = self._room_outline_points(rm)
                outline_col = "#ffd43b" if is_selected else GOLD
                width = 3 if is_selected else 2.5
                dash = () if is_selected else (6, 3)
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

        # 4b. Mechanics link overlays (teleporters, switch bars, lifts, trap closets)
        if show_mechanics:
            for lm in md.lift_markers:
                sx, sy = self._w2s(lm["x"], lm["y"])
                r = max(4, min(8, 18 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill="#2ec4b6", outline="#0b0d12")
                c.create_text(sx, sy, text="L", fill="#0b0d12", font=(self.mono_font, 6, "bold"))

            for tp in md.teleporter_links:
                sx, sy = self._w2s(*tp["src"])
                dx, dy = self._w2s(*tp["dst"])
                arr = tk.BOTH if tp.get("bidirectional") else tk.LAST
                c.create_line(sx, sy, dx, dy, fill="#00e5ff", dash=(5, 4), width=1.5, arrow=arr)
                r = max(4, min(7, 16 * self._zoom))
                c.create_rectangle(sx - r, sy - r, sx + r, sy + r, fill="#00e5ff", outline="#0b0d12")
                c.create_rectangle(dx - r, dy - r, dx + r, dy + r, fill="#0091ad", outline="#00e5ff", width=1.5)

            for sb in md.switch_bar_links:
                sx, sy = self._w2s(*sb["switch_pos"])
                bx, by = self._w2s(*sb["bar_pos"])
                c.create_line(sx, sy, bx, by, fill="#f72585", dash=(4, 3), width=1.5, arrow=tk.LAST)
                r = max(4, min(7, 16 * self._zoom))
                c.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#f72585", outline="#ffffff", width=1)
                c.create_rectangle(bx - r, by - r, bx + r, by + r, fill="#b5179e", outline="#ffffff", width=1)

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
        for th in md.things:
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

        # Exit badge
        if md.exit_pos:
            ex, ey = self._w2s(md.exit_pos[0], md.exit_pos[1])
            c.create_text(ex, ey - 10, text="EXIT", fill="#ff6b6b", font=(self.mono_font, 8, "bold"))

        # 7. Compact corner legend when Mechanics, Flow, Diagnostics, or Heatmap overlay is enabled
        if show_mechanics or show_flow or show_sightlines or show_chokepoints or heatmap_mode in ("combat", "resources"):
            legend_items: list[tuple[str, str]] = []
            if show_mechanics:
                legend_items.extend([
                    ("#2ec4b6", "Lift (SR/WR)"),
                    ("#00e5ff", "Teleporter"),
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

        for rm in md.rooms:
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
            a, b = md.vertices[ld.v1], md.vertices[ld.v2]
            if ld.kind == "door":
                col = {"blue": "#339af0", "yellow": "#fcc419", "red": "#ff4d4d"}.get(ld.key_color, "#ff9f1c")
                w = 3
            elif ld.kind == "secret_door":
                col, w = "#b197fc", 2
            elif ld.kind == "exit_switch":
                col, w = "#ff3b30", 4
            elif ld.kind in ("bar", "bar_switch"):
                col, w = "#f72585", 3
            elif ld.kind in ("bridge", "bridge_switch"):
                col, w = "#2a9d8f", 3
            elif ld.kind in ("crusher", "crusher_trigger"):
                col, w = "#e63946", 3
            elif ld.kind == "lift":
                col, w = "#2ec4b6", 3
            elif ld.kind == "teleporter":
                col, w = "#00e5ff", 2
            elif ld.kind in ("trap_door", "trap_trigger"):
                col, w = "#ff6b35", 2
            elif ld.flags & ML_TWO_SIDED:
                col, w = "#3a4559", 1
            else:
                col, w = "#cbd5e1", 2
            draw.line([pt(a.x, a.y), pt(b.x, b.y)], fill=col, width=w)

        for tp in md.teleporter_links:
            draw.line([pt(*tp["src"]), pt(*tp["dst"])], fill="#00e5ff", width=2)
        for sb in md.switch_bar_links:
            draw.line([pt(*sb["switch_pos"]), pt(*sb["bar_pos"])], fill="#f72585", width=2)
        for tr in md.trap_markers:
            draw.line([pt(*tr["trigger_pos"]), pt(*tr["closet_pos"])], fill="#ff6b35", width=2)
        for br in md.bridge_links:
            draw.line([pt(*br["switch_pos"]), pt(*br["bridge_pos"])], fill="#2a9d8f", width=2)
        for cr in md.crusher_markers:
            cx_p, cy_p = pt(cr["x"], cr["y"])
            draw.rectangle([cx_p - 5, cy_p - 5, cx_p + 5, cy_p + 5], fill="#e63946", outline="#0b0d12")

        for th in md.things:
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
