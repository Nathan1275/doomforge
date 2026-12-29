"""DoomForge Desktop GUI — Coordinator combining modular `doomforge/ui/` mixins (Phase 23)."""

from __future__ import annotations
"""DoomForge Desktop GUI — Dark Doom-inspired Tkinter studio with live interactive map preview."""


import copy
import gc
import math
import queue
import random
import sys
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
    decode_share_code,
    encode_share_code,
    parse_seed,
    random_seed,
)
from .wad_loader import combine_wads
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


from .ui import (
    ACCENT, ACCENT_HOVER, BG_CANVAS, BG_CARD, BG_HEADER, BG_PANEL, BG_ROOT,
    BORDER, BTN_DARK, FG_MUTED, FG_PRIMARY, GOLD, OK_GREEN, BTN_DARK_ACTIVE,
    CanvasViewMixin, InspectorPanelMixin, TabsBuilderMixin, ThemeStyleMixin,
    _ScrollableFrame, _choose_font,
)


class DoomForgeApp(ThemeStyleMixin, TabsBuilderMixin, InspectorPanelMixin, CanvasViewMixin):
    """Main DoomForge studio application."""

    def __init__(self, root: tk.Tk, auto_generate: bool = True) -> None:
        self.root = root
        self.root.title(f"{__app_name__} v{__version__} — Procedural Doom Map Studio")
        self.root.geometry("1440x860")
        self.root.minsize(1200, 720)
        self.root.configure(bg=BG_ROOT)
        self._app_icon_photo: tk.PhotoImage | None = None
        self._apply_window_icon()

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


    def _apply_window_icon(self) -> None:
        try:
            base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
            ico_path = base / "assets" / "doomforge.ico"
            png_path = base / "assets" / "doomforge.png"
            if sys.platform.startswith("win") and ico_path.is_file():
                self.root.iconbitmap(str(ico_path))
            if png_path.is_file():
                self._app_icon_photo = tk.PhotoImage(file=str(png_path))
                self.root.iconphoto(True, self._app_icon_photo)
        except Exception:
            pass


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
            "bundle_skies": tk.BooleanVar(value=self.config.bundle_skies),
            "bundle_dehacked": tk.BooleanVar(value=self.config.bundle_dehacked),
            "bundle_music": tk.BooleanVar(value=self.config.bundle_music),
            "include_udmf_3d_floors": tk.BooleanVar(value=self.config.include_udmf_3d_floors),
            "include_udmf_overpasses": tk.BooleanVar(value=self.config.include_udmf_overpasses),
            "include_udmf_slopes": tk.BooleanVar(value=self.config.include_udmf_slopes),
            "include_udmf_colored_lights": tk.BooleanVar(value=self.config.include_udmf_colored_lights),
            "include_udmf_dynamic_lights": tk.BooleanVar(value=self.config.include_udmf_dynamic_lights),
            "include_oneway_shortcuts": tk.BooleanVar(value=self.config.include_oneway_shortcuts),
            "include_multi_switches": tk.BooleanVar(value=self.config.include_multi_switches),
            "include_key_door_framing": tk.BooleanVar(value=self.config.include_key_door_framing),
            "include_monster_cages": tk.BooleanVar(value=self.config.include_monster_cages),
            "include_vignettes": tk.BooleanVar(value=self.config.include_vignettes),
            "include_teleport_waves": tk.BooleanVar(value=self.config.include_teleport_waves),
            "include_udmf_water_pools": tk.BooleanVar(value=self.config.include_udmf_water_pools),
            "mutator": tk.StringVar(value=self.config.mutator),
        }
        self._skill_filter_var = tk.StringVar(value="All")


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
        self._file_menu.add_command(label="Open External WAD…", command=self._on_open_external_wad)
        self._file_menu.add_command(label="Remix Loaded WAD…", command=self._on_remix_external_wad)
        self._file_menu.add_command(label="Combine WADs into Megawad…", command=self._on_combine_wads)
        self._file_menu.add_separator()
        self._file_menu.add_command(label="Copy Share Code", command=self._on_copy_share_code)
        self._file_menu.add_command(label="Load Share Code…", command=self._on_load_share_code)
        self._file_menu.add_separator()
        self._file_menu.add_command(label="Save Preset…", command=self._on_save_preset)
        self._file_menu.add_command(label="Load Preset…", command=self._on_load_preset)
        self._file_menu.add_separator()
        self._file_menu.add_command(label="Export WAD…", command=self._on_export_wad)
        self._file_menu.add_command(label="Export 2D/3D PNG…", command=self._on_export_png)
        self._file_menu.add_command(label="Export Map Sheet…", command=self._on_export_sheet)
        self._file_menu.add_command(label="Export idgames .txt…", command=self._on_export_idgames_txt)
        self._file_menu.add_command(label="Export HTML Showcase…", command=self._on_export_html_showcase)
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
        cp_chk.pack(side="left", padx=(0, 3))
        attach_tooltip(cp_chk, "layer_chokepoints")

        sk_lbl = ttk.Label(self._vbar_diag, text="Skill:", style="Bar.TLabel")
        sk_lbl.pack(side="left", padx=(2, 2))
        attach_tooltip(sk_lbl, "skill_filter")
        self._skill_combo = ttk.Combobox(
            self._vbar_diag,
            textvariable=self._skill_filter_var,
            values=("All", "Easy", "Med", "Hard"),
            state="readonly",
            width=5,
        )
        self._skill_combo.bind("<<ComboboxSelected>>", lambda _e: self._redraw_map())
        self._skill_combo.pack(side="left", padx=(0, 2))
        attach_tooltip(self._skill_combo, "skill_filter")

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

        # Phase 27: Multi-Map Campaign Filmstrip (auto-shown when len(maps) > 1)
        self._filmstrip_frame = ttk.Frame(center, style="Header.TFrame", height=64)
        self._filmstrip_canvas = tk.Canvas(
            self._filmstrip_frame, height=62, bg="#0d1017",
            highlightthickness=0, borderwidth=0, cursor="hand2",
        )
        self._filmstrip_canvas.pack(side="left", fill="x", expand=True)
        self._filmstrip_canvas.bind("<Button-1>", self._on_filmstrip_click)
        self._filmstrip_canvas.bind("<Configure>", lambda _e: self._redraw_filmstrip())
        self._filmstrip_boxes: list[tuple[int, int, int]] = []  # (x0, x1, map_idx)
        self._filmstrip_visible = False

        # Interactive Canvas
        self._fps_hud_var = tk.BooleanVar(value=True)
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
        self.canvas.bind("<Key-t>", lambda _e: self._on_viewport_key("t"))
        self.canvas.bind("<Key-h>", lambda _e: self._on_viewport_key("h"))
        self.canvas.bind("<Up>", lambda _e: self._on_viewport_key("w"))
        self.canvas.bind("<Down>", lambda _e: self._on_viewport_key("s"))
        self.canvas.bind("<Left>", lambda _e: self._on_viewport_key("q"))
        self.canvas.bind("<Right>", lambda _e: self._on_viewport_key("e"))
        self.root.bind("<Control-o>", lambda _e: self._on_open_external_wad())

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
                if hasattr(win, "bundle_skies"):
                    self._vars["bundle_skies"].set(bool(win.bundle_skies))
                if hasattr(win, "bundle_dehacked"):
                    self._vars["bundle_dehacked"].set(bool(win.bundle_dehacked))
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


    def play_test_from_here(
        self,
        pos: tuple[float, float],
        angle_deg: float = 0.0,
        progress: float = 0.5,
        *,
        launch: bool = True,
    ) -> bytes:
        """Build a play-test PWAD relocating Player 1 Start to `pos` with starter gear and optionally launch it."""
        from .launcher import build_playtest_wad, pick_best_port

        if self.current_wad is None:
            raise ValueError("No map loaded to play-test.")
        map_idx = max(0, min(len(self.current_wad.maps) - 1, int(self.active_map_index)))
        pt_bytes = build_playtest_wad(
            self.current_wad.wad_bytes,
            map_idx,
            pos,
            angle_deg=angle_deg,
            game=self.current_wad.config.game,
            progress=progress,
            map_format=self.current_wad.config.map_format,
        )
        if launch:
            port = self.port_var.get().strip() or pick_best_port(self.current_wad.config.map_format, self._detected_ports)
            iwad = self.iwad_var.get().strip()
            if not port or not iwad:
                raise FileNotFoundError("Select a source port and IWAD in the Play tab first.")
            tmp_dir = Path(tempfile.gettempdir()) / "doomforge_play"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_wad = tmp_dir / f"playtest_{self.current_wad.config.game}_{int(pos[0])}_{int(pos[1])}.wad"
            tmp_wad.write_bytes(pt_bytes)
            launch_wad(tmp_wad, self.current_wad.config, port, iwad, skill=int(self.skill_var.get()), map_index=map_idx)
            self.status_var.set(f"Play-testing from ({int(pos[0])}, {int(pos[1])}) in {Path(port).name}")
        return pt_bytes


    def _on_play_from_here(self, room_id: int | None = None) -> None:
        gm = self._active_map()
        if gm is None:
            messagebox.showwarning("No Map", "Generate or open a map first.")
            return
        md = gm.map_data
        pos: tuple[float, float] | None = None
        ang = 0.0
        prog = 0.5
        if room_id is not None:
            rm = self._room_by_id(room_id)
            if rm is not None:
                pos = (float(rm.cx), float(rm.cy))
                prog = float(getattr(rm, "progress", 0.5))
        elif self._view_mode == "fps" and self._fps_cam is not None:
            pos = (float(self._fps_cam.x), float(self._fps_cam.y))
            ang = float(self._fps_cam.angle_deg)
        elif self.selected_room_id is not None:
            rm = self._room_by_id(self.selected_room_id)
            if rm is not None:
                pos = (float(rm.cx), float(rm.cy))
                prog = float(getattr(rm, "progress", 0.5))
        elif md.start_pos is not None:
            pos = (float(md.start_pos[0]), float(md.start_pos[1]))
            prog = 0.0
        if pos is None:
            messagebox.showwarning("No Position", "Select a room or enter FPS preview first.")
            return
        try:
            self.play_test_from_here(pos, angle_deg=ang, progress=prog, launch=True)
        except Exception as exc:
            messagebox.showerror("Play-Test Failed", str(exc))


    def inspect_external_wad(self, path: str | Path, *, only_slot: str | None = None) -> Any:
        """Load any external Doom I/II binary or UDMF WAD for studio inspection & Map Sheet export."""
        from .wad_loader import load_external_wad

        gen = load_external_wad(path, only_slot=only_slot)
        self.current_wad = gen
        self.current_report = None
        self.active_map_index = 0
        self.selected_room_id = None
        self.selected_edge_key = None
        self._fps_cam = None
        self._walkability_var.set("")
        self.badge_var.set("INSPECTED")
        self.badge_label.configure(bg="#2d6da3")
        self._rebuild_map_switcher()
        self._populate_inspector()
        self.fit_view()
        st = gen.maps[0].map_data.stats
        label = Path(path).name
        if st is not None:
            self.status_var.set(f"Inspected {label} — {st.summary_text()}")
        else:
            self.status_var.set(f"Inspected {label} ({len(gen.maps)} map(s))")
        return gen


    def get_share_code(self) -> str:
        """Return compact DF1-... share code for the active configuration."""
        cfg = self._read_config_from_vars()
        return encode_share_code(cfg)

    def apply_share_code(self, code: str) -> MapConfig:
        """Decode a DF1-... share code, load it into UI vars, and trigger regeneration."""
        cfg = decode_share_code(code.strip())
        self._push_undo_snapshot()
        self._load_config_into_vars(cfg)
        self.preset_var.set("Custom")
        self.trigger_generate(immediate=True)
        self.status_var.set(f"Loaded share code (seed {cfg.seed}, {cfg.theme}, {cfg.map_format.upper()}).")
        return cfg

    def combine_wad_files(self, paths: list[str | Path], output_path: str | Path | None = None) -> GeneratedWad:
        """Combine multiple PWAD files into a megawad and load it into the studio viewport."""
        combined = combine_wads(paths, wad_title="DoomForge Megawad")
        if output_path is not None:
            Path(output_path).write_bytes(combined.wad_bytes)
        self.current_wad = combined
        self.current_report = validate_wad(combined.wad_bytes, game=combined.config.game, map_format=combined.config.map_format)
        self.active_map_index = 0
        self.warp_var.set(1)
        self._rebuild_map_switcher()
        self._update_status_badge()
        self._populate_inspector()
        self.fit_view()
        self.status_var.set(f"Combined {len(paths)} WAD(s) into {len(combined.maps)}-map megawad.")
        return combined

    def _on_copy_share_code(self) -> None:
        try:
            code = self.get_share_code()
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            self.status_var.set(f"Copied share code ({len(code)} chars) to clipboard.")
        except Exception as exc:
            messagebox.showerror("Share Code Error", str(exc))

    def _on_load_share_code(self) -> None:
        from tkinter import simpledialog
        code = simpledialog.askstring("Load Share Code", "Paste a DoomForge share code (DF1-...):", parent=self.root)
        if not code:
            return
        try:
            self.apply_share_code(code)
        except Exception as exc:
            messagebox.showerror("Invalid Share Code", str(exc))

    def _on_combine_wads(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select PWAD Files to Combine into Megawad",
            filetypes=[("Doom WAD Files", "*.wad *.WAD"), ("All files", "*.*")],
        )
        if not paths or len(paths) < 2:
            return
        save_to = filedialog.asksaveasfilename(
            title="Save Combined Megawad As",
            defaultextension=".wad",
            filetypes=[("Doom WAD File", "*.wad"), ("All files", "*.*")],
        )
        try:
            self.combine_wad_files(list(paths), output_path=save_to or None)
        except Exception as exc:
            messagebox.showerror("Combine WADs Failed", str(exc))

    def _on_open_external_wad(self) -> None:
        path = filedialog.askopenfilename(
            title="Open External Doom I/II or UDMF WAD",
            filetypes=[("Doom WAD", "*.wad *.WAD"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            self.inspect_external_wad(path)
        except Exception as exc:
            messagebox.showerror("Open WAD Failed", str(exc))


    def remix_current_wad(self, *, output_path: str | Path | None = None) -> Any:
        """Remix currently loaded WAD with active mutator & packaging toggles."""
        from .wad_loader import remix_external_wad

        if self.current_wad is None or not self.current_wad.wad_bytes:
            raise RuntimeError("No WAD is currently loaded.")
        cfg = self._read_config_from_vars()
        gen = remix_external_wad(
            self.current_wad.wad_bytes,
            mutator=cfg.mutator,
            bundle_skies=cfg.bundle_skies,
            bundle_dehacked=cfg.bundle_dehacked,
            bundle_music=cfg.bundle_music,
            bundle_title_graphics=cfg.bundle_title_graphics,
            wad_title=cfg.wad_title or self.current_wad.config.wad_title,
            seed=cfg.seed,
        )
        if output_path is not None:
            Path(output_path).write_bytes(gen.wad_bytes)
        from .themes import get_all_theme_flats, get_all_theme_textures
        from .wad import parse_wad_texture_pack
        a_tex = set(get_all_theme_textures(include_external=True))
        a_flats = set(get_all_theme_flats(include_external=True))
        for src_cand in (self.current_wad.wad_bytes, getattr(self, "_loaded_external_path", None)):
            if src_cand:
                try:
                    sp = parse_wad_texture_pack(src_cand)
                    a_tex.update(sp.get("all_textures", ()))
                    a_flats.update(sp.get("all_flats", ()))
                except Exception:
                    pass
        self.current_wad = gen
        self.current_report = validate_wad(
            gen.wad_bytes,
            game=gen.config.game,
            map_format=gen.config.map_format,
            allowed_textures=a_tex,
            allowed_flats=a_flats,
        )
        self.active_map_index = 0
        self._fps_cam = None
        self._rebuild_map_switcher()
        self._update_status_badge()
        self._populate_inspector()
        self.fit_view()
        self.status_var.set(f"Remixed WAD ({cfg.mutator}) — {len(gen.wad_bytes):,} bytes")
        return gen


    def _on_remix_external_wad(self) -> None:
        if self.current_wad is None:
            messagebox.showwarning("Remix WAD", "Open or generate a WAD first.")
            return
        out = filedialog.asksaveasfilename(
            title="Save Remixed PWAD (Cancel to preview in studio only)",
            defaultextension=".wad",
            filetypes=[("Doom PWAD", "*.wad"), ("All files", "*.*")],
        )
        try:
            self.remix_current_wad(output_path=out or None)
        except Exception as exc:
            messagebox.showerror("Remix Failed", str(exc))


    def _on_export_idgames_txt(self) -> None:
        if self.current_wad is None:
            return
        from .release_pack import generate_idgames_txt

        path = filedialog.asksaveasfilename(
            title="Export idgames Release .txt",
            defaultextension=".txt",
            filetypes=[("Text File", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            p = Path(path)
            p.write_text(generate_idgames_txt(self.current_wad, wad_filename=p.with_suffix(".wad").name), encoding="utf-8")
            self.status_var.set(f"Exported idgames release sheet: {p.name}")
        except Exception as exc:
            messagebox.showerror("Export .txt Failed", str(exc))


    def _on_export_html_showcase(self) -> None:
        if self.current_wad is None:
            return
        from .release_pack import export_html_showcase

        path = filedialog.asksaveasfilename(
            title="Export HTML5 Showcase Gallery",
            defaultextension=".html",
            filetypes=[("HTML File", "*.html"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            out = export_html_showcase(self.current_wad, path, include_engine_shots=False)
            self.status_var.set(f"Exported HTML5 showcase: {out.name}")
        except Exception as exc:
            messagebox.showerror("Export Showcase Failed", str(exc))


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


    def _redraw_filmstrip(self) -> None:
        if not hasattr(self, "_filmstrip_frame") or not hasattr(self, "_filmstrip_canvas"):
            return
        maps = self.current_wad.maps if self.current_wad else []
        if len(maps) <= 1:
            if self._filmstrip_visible:
                self._filmstrip_frame.pack_forget()
                self._filmstrip_visible = False
            self._filmstrip_boxes = []
            return
        if not self._filmstrip_visible:
            self._filmstrip_frame.pack(side="bottom", fill="x", before=self.canvas)
            self._filmstrip_visible = True
        fc = self._filmstrip_canvas
        fc.delete("all")
        self._filmstrip_boxes = []
        card_w, card_h, gap = 92, 54, 6
        max_mon = max((gm.map_data.stats.monsters_medium if gm.map_data.stats else 0) for gm in maps) or 1
        x = 6
        for idx, gm in enumerate(maps):
            md = gm.map_data
            is_act = idx == self.active_map_index
            bg = "#1e2636" if is_act else "#141822"
            ol = GOLD if is_act else "#2c3342"
            fc.create_rectangle(x, 4, x + card_w, 4 + card_h, fill=bg, outline=ol, width=2 if is_act else 1)
            bx0, by0, bx1, by1 = md.bounds
            bw = max(1.0, float(bx1 - bx0))
            bh = max(1.0, float(by1 - by0))
            sc = min((card_w - 14) / bw, (card_h - 24) / bh)
            cx_card = x + card_w * 0.5
            cy_card = 4 + 26
            t_col = get_theme(md.theme if md.theme != "mixed" else "techbase").preview_floor
            for rm in md.rooms[:28]:
                rx0 = cx_card + ((rm.x0 + rm.x1) * 0.5 - (bx0 + bx1) * 0.5) * sc - max(1.5, (rm.x1 - rm.x0) * sc * 0.5)
                rx1 = cx_card + ((rm.x0 + rm.x1) * 0.5 - (bx0 + bx1) * 0.5) * sc + max(1.5, (rm.x1 - rm.x0) * sc * 0.5)
                ry0 = cy_card - ((rm.y0 + rm.y1) * 0.5 - (by0 + by1) * 0.5) * sc - max(1.5, (rm.y1 - rm.y0) * sc * 0.5)
                ry1 = cy_card - ((rm.y0 + rm.y1) * 0.5 - (by0 + by1) * 0.5) * sc + max(1.5, (rm.y1 - rm.y0) * sc * 0.5)
                fc.create_rectangle(rx0, ry0, rx1, ry1, fill=t_col, outline="")
            grade = str(((md.diagnostics or {}).get("summary") or {}).get("grade", "-"))
            fc.create_text(x + 5, 11, text=md.slot, anchor="w", fill="#f8fafc", font=(self.mono_font, 6, "bold"))
            fc.create_text(x + card_w - 5, 11, text=grade, anchor="e", fill=GOLD if grade == "A" else "#94a3b8", font=(self.mono_font, 6, "bold"))
            m_cnt = md.stats.monsters_medium if md.stats else 0
            bar_w = int((card_w - 8) * min(1.0, m_cnt / max_mon))
            fc.create_rectangle(x + 4, 4 + card_h - 6, x + card_w - 4, 4 + card_h - 3, fill="#222736", outline="")
            if bar_w > 0:
                fc.create_rectangle(x + 4, 4 + card_h - 6, x + 4 + bar_w, 4 + card_h - 3, fill=ACCENT, outline="")
            self._filmstrip_boxes.append((x, x + card_w, idx))
            x += card_w + gap


    def _on_filmstrip_click(self, event: Any) -> None:
        for x0, x1, idx in self._filmstrip_boxes:
            if x0 <= event.x <= x1:
                self._select_map(idx)
                return


    def _rebuild_map_switcher(self) -> None:
        for child in self.switcher_frame.winfo_children():
            child.destroy()
        if not self.current_wad:
            self._redraw_filmstrip()
            return
        maps = self.current_wad.maps
        if len(maps) == 1:
            ttk.Label(
                self.switcher_frame,
                text=maps[0].map_data.slot,
                style="Header.TLabel",
                font=(self.mono_font, 9, "bold"),
            ).pack(side="left", padx=(0, 4))
            self._redraw_filmstrip()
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
        self._redraw_filmstrip()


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



def launch_gui() -> int:
    root = tk.Tk()
    DoomForgeApp(root, auto_generate=True)
    root.mainloop()
    return 0
