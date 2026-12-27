"""Interactive Custom Theme Editor dialog using verified universal Doom I & II assets."""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from typing import Any, Callable

from .map_data import SECTOR_DAMAGE_HIGH, SECTOR_DAMAGE_LOW, SECTOR_DAMAGE_MED
from .wad import parse_wad_texture_pack
from .themes import (
    BUILTIN_THEME_NAMES,
    CUSTOM_THEMES,
    THEME_DEFS,
    ThemeDef,
    UNIVERSAL_CEIL_FLATS,
    UNIVERSAL_DOOR_TEXTURES,
    UNIVERSAL_FLOOR_FLATS,
    UNIVERSAL_HAZARD_FLATS,
    UNIVERSAL_STEP_TEXTURES,
    UNIVERSAL_SWITCH_TEXTURES,
    UNIVERSAL_WALL_TEXTURES,
    delete_custom_theme,
    get_theme,
    register_custom_theme,
    save_custom_themes,
    theme_from_dict,
    theme_to_dict,
)
from .tooltips import attach_tooltip

# Dark DoomForge studio palette
BG_ROOT = "#111318"
BG_HEADER = "#171a22"
BG_PANEL = "#1a1e27"
BG_CARD = "#212632"
BG_CANVAS = "#0b0d12"
FG_PRIMARY = "#edf1f7"
FG_MUTED = "#8e99ad"
ACCENT = "#d94832"
GOLD = "#f2b84b"
BORDER = "#2c3342"
BTN_DARK = "#262c3a"

HAZARD_DAMAGE_LABELS: dict[str, int] = {
    "Low (5%)": SECTOR_DAMAGE_LOW,
    "Med (10%)": SECTOR_DAMAGE_MED,
    "High (20%)": SECTOR_DAMAGE_HIGH,
}
HAZARD_DAMAGE_REV: dict[int, str] = {v: k for k, v in HAZARD_DAMAGE_LABELS.items()}


def _slugify(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower().replace("-", "_").replace(" ", "_"))
    return cleaned.strip("_")


class ThemeEditorDialog(tk.Toplevel):
    """Modal/modeless editor for creating, cloning, editing, and saving custom themes."""

    def __init__(
        self,
        parent: tk.Misc,
        initial_theme: str = "techbase",
        on_themes_changed: Callable[[str | None], None] | None = None,
        themes_path: Path | None = None,
        ui_font: str = "DejaVu Sans",
        mono_font: str = "DejaVu Sans Mono",
    ) -> None:
        super().__init__(parent)
        self.title("DoomForge — Custom Theme Editor")
        self.geometry("920x760")
        self.minsize(780, 540)
        self.configure(bg=BG_ROOT)
        self.transient(parent)  # type: ignore[arg-type]

        self._on_themes_changed = on_themes_changed
        self._themes_path = themes_path
        self._ui_font = ui_font
        self._mono_font = mono_font

        self._working_dict: dict[str, Any] = {}
        self._modified_tuple_fields: set[str] = set()
        self._selected_key: str = initial_theme if (initial_theme in THEME_DEFS or initial_theme in CUSTOM_THEMES) else "techbase"
        self._vars: dict[str, tk.StringVar] = {}
        self._asset_combos: dict[str, tuple[ttk.Combobox, tuple[str, ...], str]] = {}
        self._ext_textures: list[str] = []
        self._ext_flats: list[str] = []
        self._pack_name: str = ""
        self._pack_path: str = ""
        self._pack_status_var = tk.StringVar(value="No external texture pack loaded.")
        self._swatch_canvases: dict[str, tk.Canvas] = {}
        self._status_var = tk.StringVar(value="Select a theme to inspect or clone into a custom theme.")
        self._readonly_hint_var = tk.StringVar(value="")

        self._build_ui()
        self._refresh_theme_lists(select_key=self._selected_key)
        self._load_theme_into_editor(self._selected_key)

    # ------------------------------------------------------------------ UI Construction
    def _build_ui(self) -> None:
        header = ttk.Frame(self, style="Header.TFrame", padding=(14, 10))
        header.pack(side="top", fill="x")
        tk.Frame(self, height=2, bg=ACCENT).pack(side="top", fill="x")
        ttk.Label(header, text="THEME STUDIO", style="Title.TLabel", font=(self._ui_font, 13, "bold")).pack(side="left")
        ttk.Label(
            header,
            text="Universal Doom I & II assets plus optional imported PWAD texture packs.",
            style="SubTitle.TLabel",
        ).pack(side="left", padx=(14, 0))

        # Bottom action footer packed before expanding body so buttons never clip
        footer = ttk.Frame(self, style="Header.TFrame", padding=(12, 8))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, height=1, bg=BORDER).pack(side="bottom", fill="x")
        ttk.Label(footer, textvariable=self._status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(footer, text="Close", style="Dark.TButton", command=self.destroy).pack(side="right", padx=(6, 0))
        sv_th = ttk.Button(footer, text="Save Theme", style="Accent.TButton", command=self._on_save_theme)
        sv_th.pack(side="right")
        attach_tooltip(sv_th, "Validate and save this custom theme so it appears in Theme dropdowns and presets.", title="Save Theme")

        body = ttk.Frame(self, style="Root.TFrame")
        body.pack(side="top", fill="both", expand=True)

        # Left sidebar: theme lists & actions
        sidebar = ttk.Frame(body, style="Panel.TFrame", width=220, padding=(8, 8))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(body, width=1, bg=BORDER).pack(side="left", fill="y")

        ttk.Label(sidebar, text="BUILT-IN (TEMPLATE)", style="Section.TLabel").pack(anchor="w", pady=(2, 4))
        self._builtin_list = tk.Listbox(
            sidebar,
            height=5,
            bg=BG_CARD,
            fg=FG_PRIMARY,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            highlightthickness=1,
            highlightbackground=BORDER,
            relief="flat",
            exportselection=False,
            font=(self._ui_font, 9),
        )
        self._builtin_list.pack(fill="x", pady=(0, 10))
        self._builtin_list.bind("<<ListboxSelect>>", self._on_builtin_select)

        ttk.Label(sidebar, text="CUSTOM THEMES", style="Section.TLabel").pack(anchor="w", pady=(2, 4))
        self._custom_list = tk.Listbox(
            sidebar,
            bg=BG_CARD,
            fg=FG_PRIMARY,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            highlightthickness=1,
            highlightbackground=BORDER,
            relief="flat",
            exportselection=False,
            font=(self._ui_font, 9),
        )
        self._custom_list.pack(fill="both", expand=True, pady=(0, 8))
        self._custom_list.bind("<<ListboxSelect>>", self._on_custom_select)

        cl_btn = ttk.Button(sidebar, text="New / Clone Selected", style="Dark.TButton", command=self._on_clone_theme)
        cl_btn.pack(fill="x", pady=2)
        attach_tooltip(cl_btn, "Clone the selected built-in or custom theme into an editable custom theme.", title="New / Clone Selected")
        self._delete_btn = ttk.Button(sidebar, text="Delete Custom Theme", style="Dark.TButton", command=self._on_delete_theme)
        self._delete_btn.pack(fill="x", pady=2)
        attach_tooltip(self._delete_btn, "Remove the selected custom theme from your saved library.", title="Delete Custom Theme")

        tk.Frame(sidebar, height=1, bg=BORDER).pack(fill="x", pady=(8, 6))
        ttk.Label(sidebar, text="PWAD TEXTURE PACK", style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        imp_btn = ttk.Button(sidebar, text="Import Texture Pack (WAD)…", style="Dark.TButton", command=self._on_import_pack_dialog)
        imp_btn.pack(fill="x", pady=2)
        attach_tooltip(imp_btn, "theme_import_pack")
        af_btn = ttk.Button(sidebar, text="Auto-Fill from Pack", style="Dark.TButton", command=self._on_autofill_pack)
        af_btn.pack(fill="x", pady=2)
        attach_tooltip(af_btn, "theme_autofill_pack")
        ttk.Label(sidebar, textvariable=self._pack_status_var, style="Muted.TLabel", wraplength=196, justify="left").pack(
            anchor="w", pady=(2, 4)
        )

        ap_btn = ttk.Button(sidebar, text="Apply to Map", style="Accent.TButton", command=self._on_apply_to_map)
        ap_btn.pack(fill="x", pady=(8, 2))
        attach_tooltip(ap_btn, "Apply this theme directly to the current map (or selected room) and regenerate.", title="Apply to Map")

        # Right area: live preview + scrollable editor fields
        right = ttk.Frame(body, style="Panel.TFrame")
        right.pack(side="left", fill="both", expand=True)

        preview_wrap = ttk.Frame(right, style="Header.TFrame", padding=(12, 8))
        preview_wrap.pack(side="top", fill="x")
        self._preview_canvas = tk.Canvas(
            preview_wrap, height=116, bg=BG_CANVAS, highlightthickness=1, highlightbackground=BORDER
        )
        self._preview_canvas.pack(fill="x")
        self._preview_canvas.bind("<Configure>", lambda _e: self._draw_preview())

        tk.Frame(right, height=1, bg=BORDER).pack(side="top", fill="x")

        # Scrollable form container
        scroll_wrap = ttk.Frame(right, style="Panel.TFrame")
        scroll_wrap.pack(side="top", fill="both", expand=True)
        self._form_canvas = tk.Canvas(scroll_wrap, bg=BG_PANEL, highlightthickness=0, borderwidth=0)
        vbar = ttk.Scrollbar(scroll_wrap, orient="vertical", command=self._form_canvas.yview)
        self._form_inner = ttk.Frame(self._form_canvas, style="Panel.TFrame", padding=(14, 8))
        self._form_win = self._form_canvas.create_window((0, 0), window=self._form_inner, anchor="nw")
        self._form_canvas.configure(yscrollcommand=vbar.set)
        self._form_canvas.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")
        self._form_inner.bind("<Configure>", lambda _e: self._form_canvas.configure(scrollregion=self._form_canvas.bbox("all")))
        self._form_canvas.bind("<Configure>", lambda e: self._form_canvas.itemconfigure(self._form_win, width=e.width))

        self._build_form(self._form_inner)

    def _build_form(self, f: ttk.Frame) -> None:
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)
        r = 0

        # Identity
        ttk.Label(f, text="IDENTITY", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(4, 4))
        r += 1
        self._vars["name"] = tk.StringVar()
        self._vars["display_name"] = tk.StringVar()
        slug_lbl = ttk.Label(f, text="Slug ID", style="Field.TLabel")
        slug_lbl.grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        e_name = ttk.Entry(f, textvariable=self._vars["name"], font=(self._mono_font, 9))
        e_name.grid(row=r, column=1, sticky="ew", padx=(0, 14), pady=3)
        attach_tooltip(slug_lbl, "Internal lowercase identifier used in saved JSON presets (letters, digits, underscores).", title="Slug ID")
        attach_tooltip(e_name, "Internal lowercase identifier used in saved JSON presets (letters, digits, underscores).", title="Slug ID")
        ttk.Label(f, text="Display Name", style="Field.TLabel").grid(row=r, column=2, sticky="w", pady=3, padx=(0, 6))
        e_disp = ttk.Entry(f, textvariable=self._vars["display_name"])
        e_disp.grid(row=r, column=3, sticky="ew", pady=3)
        e_disp.bind("<KeyRelease>", lambda _e: self._draw_preview())
        r += 1

        ttk.Label(f, textvariable=self._readonly_hint_var, style="Muted.TLabel").grid(
            row=r, column=0, columnspan=4, sticky="w", pady=(0, 6)
        )
        r += 1

        # Wall & Structural Textures
        ttk.Label(f, text="WALLS, TRIM & DOORS", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(8, 4))
        r += 1
        tex_specs: list[tuple[str, str, tuple[str, ...], bool]] = [
            ("Wall Primary", "wall_primary", UNIVERSAL_WALL_TEXTURES, True),
            ("Wall Secondary", "wall_secondary", UNIVERSAL_WALL_TEXTURES, True),
            ("Corridor Wall", "corridor_wall", UNIVERSAL_WALL_TEXTURES, True),
            ("Pillar", "pillar_tex", UNIVERSAL_WALL_TEXTURES, False),
            ("Support / Trim", "support_tex", UNIVERSAL_WALL_TEXTURES, False),
            ("Upper Trim", "trim_upper", UNIVERSAL_WALL_TEXTURES, False),
            ("Lower Trim", "trim_lower", UNIVERSAL_WALL_TEXTURES, False),
            ("Outdoor Wall", "outdoor_wall", UNIVERSAL_WALL_TEXTURES, False),
            ("Door", "door_tex", UNIVERSAL_DOOR_TEXTURES, True),
            ("Exit Door", "exit_door_tex", UNIVERSAL_DOOR_TEXTURES, False),
            ("Step Texture", "step_tex", UNIVERSAL_STEP_TEXTURES, False),
            ("Lift Side", "lift_tex", UNIVERSAL_WALL_TEXTURES, False),
            ("Security Bar", "bar_tex", UNIVERSAL_WALL_TEXTURES, False),
            ("Console", "console_tex", UNIVERSAL_WALL_TEXTURES, False),
            ("Decor Switch", "switch_decor", UNIVERSAL_SWITCH_TEXTURES, False),
            ("Exit Switch", "switch_exit", UNIVERSAL_SWITCH_TEXTURES, False),
        ]
        for idx, (label, field_key, choices, is_tuple) in enumerate(tex_specs):
            col_base = (idx % 2) * 2
            row_idx = r + (idx // 2)
            self._add_asset_combo(f, label, field_key, choices, row_idx, col_base, is_tuple, category="tex")
        r += (len(tex_specs) + 1) // 2

        # Flats & Hazards
        ttk.Label(f, text="FLATS & HAZARDS", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(10, 4))
        r += 1
        flat_specs: list[tuple[str, str, tuple[str, ...], bool]] = [
            ("Floor Primary", "floor_primary", UNIVERSAL_FLOOR_FLATS, True),
            ("Floor Secondary", "floor_secondary", UNIVERSAL_FLOOR_FLATS, True),
            ("Corridor Floor", "corridor_floor", UNIVERSAL_FLOOR_FLATS, True),
            ("Ceiling Primary", "ceil_primary", UNIVERSAL_CEIL_FLATS, True),
            ("Light Flat", "light_flat", UNIVERSAL_CEIL_FLATS, False),
            ("Teleporter Flat", "teleporter_flat", UNIVERSAL_FLOOR_FLATS, False),
            ("Lift Floor", "lift_floor", UNIVERSAL_FLOOR_FLATS, False),
            ("Pedestal Floor", "pedestal_floor", UNIVERSAL_FLOOR_FLATS, False),
            ("Outdoor Floor", "outdoor_floor", UNIVERSAL_FLOOR_FLATS, False),
            ("Hazard Flat", "hazard_flat", UNIVERSAL_HAZARD_FLATS, False),
        ]
        for idx, (label, field_key, choices, is_tuple) in enumerate(flat_specs):
            col_base = (idx % 2) * 2
            row_idx = r + (idx // 2)
            self._add_asset_combo(f, label, field_key, choices, row_idx, col_base, is_tuple, category="flat")
        r += (len(flat_specs) + 1) // 2

        self._vars["hazard_damage"] = tk.StringVar(value="Low (5%)")
        ttk.Label(f, text="Hazard Damage", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=4, padx=(0, 6))
        dmg_cb = ttk.Combobox(
            f,
            textvariable=self._vars["hazard_damage"],
            values=list(HAZARD_DAMAGE_LABELS.keys()),
            state="readonly",
            width=16,
        )
        dmg_cb.grid(row=r, column=1, sticky="ew", padx=(0, 14), pady=4)
        r += 1

        # Preview Swatch Colors
        ttk.Label(f, text="PREVIEW MAP COLORS", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(10, 4))
        r += 1
        swatch_row = ttk.Frame(f, style="Panel.TFrame")
        swatch_row.grid(row=r, column=0, columnspan=4, sticky="ew", pady=(2, 10))
        for label, key in (
            ("Floor", "preview_floor"),
            ("Corridor", "preview_corridor"),
            ("Wall", "preview_wall"),
            ("Outdoor", "preview_outdoor"),
            ("Hazard", "preview_hazard"),
        ):
            self._vars[key] = tk.StringVar(value="#36414f")
            box = ttk.Frame(swatch_row, style="Card.TFrame", padding=(6, 5))
            box.pack(side="left", padx=(0, 8))
            sw = tk.Canvas(box, width=28, height=20, bg="#36414f", highlightthickness=1, highlightbackground=BORDER, cursor="hand2")
            sw.pack(side="left", padx=(0, 6))
            sw.bind("<Button-1>", lambda _e, k=key: self._pick_color(k))
            self._swatch_canvases[key] = sw
            meta = ttk.Frame(box, style="Card.TFrame")
            meta.pack(side="left")
            tk.Label(meta, text=label, bg=BG_CARD, fg=FG_PRIMARY, font=(self._ui_font, 8, "bold")).pack(anchor="w")
            tk.Label(meta, textvariable=self._vars[key], bg=BG_CARD, fg=FG_MUTED, font=(self._mono_font, 7)).pack(anchor="w")
            meta.bind("<Button-1>", lambda _e, k=key: self._pick_color(k))

    def _add_asset_combo(
        self,
        parent: ttk.Frame,
        label: str,
        field_key: str,
        choices: tuple[str, ...],
        row: int,
        col: int,
        is_tuple: bool,
        category: str = "tex",
    ) -> None:
        self._vars[field_key] = tk.StringVar()
        ttk.Label(parent, text=label, style="Field.TLabel").grid(row=row, column=col, sticky="w", pady=3, padx=(0, 6))
        cb = ttk.Combobox(parent, textvariable=self._vars[field_key], values=list(choices), state="readonly", width=16)
        pad_r = 14 if col == 0 else 0
        cb.grid(row=row, column=col + 1, sticky="ew", padx=(0, pad_r), pady=3)
        self._asset_combos[field_key] = (cb, choices, category)

        def _on_sel(_e: Any, fk: str = field_key, tup: bool = is_tuple) -> None:
            if tup:
                self._modified_tuple_fields.add(fk)
            self._draw_preview()

        cb.bind("<<ComboboxSelected>>", _on_sel)

    def _refresh_asset_combo_values(self) -> None:
        for _fk, (cb, base_choices, cat) in self._asset_combos.items():
            extra = self._ext_textures if cat == "tex" else self._ext_flats
            merged = list(dict.fromkeys((*base_choices, *extra)))
            cb.configure(values=merged)
        if self._ext_textures or self._ext_flats:
            label = self._pack_name or "PWAD pack"
            self._pack_status_var.set(f"{label}: {len(self._ext_textures)} tex • {len(self._ext_flats)} flats")
        else:
            self._pack_status_var.set("No external texture pack loaded.")

    # ------------------------------------------------------------------ Data Binding
    def _refresh_theme_lists(self, select_key: str | None = None) -> None:
        self._builtin_list.delete(0, tk.END)
        builtins = list(THEME_DEFS.keys())
        for name in builtins:
            self._builtin_list.insert(tk.END, f"  {name}")

        self._custom_list.delete(0, tk.END)
        customs = sorted(CUSTOM_THEMES.keys())
        for name in customs:
            self._custom_list.insert(tk.END, f"  {name}")

        self._builtin_list.selection_clear(0, tk.END)
        self._custom_list.selection_clear(0, tk.END)
        if select_key in builtins:
            idx = builtins.index(select_key)
            self._builtin_list.selection_set(idx)
            self._builtin_list.see(idx)
        elif select_key in customs:
            idx = customs.index(select_key)
            self._custom_list.selection_set(idx)
            self._custom_list.see(idx)

    def _on_builtin_select(self, _evt: Any = None) -> None:
        sel = self._builtin_list.curselection()
        if not sel:
            return
        self._custom_list.selection_clear(0, tk.END)
        name = list(THEME_DEFS.keys())[sel[0]]
        self._load_theme_into_editor(name)

    def _on_custom_select(self, _evt: Any = None) -> None:
        sel = self._custom_list.curselection()
        if not sel:
            return
        self._builtin_list.selection_clear(0, tk.END)
        name = sorted(CUSTOM_THEMES.keys())[sel[0]]
        self._load_theme_into_editor(name)

    def _load_theme_into_editor(self, name: str) -> None:
        self._selected_key = name
        tdef = get_theme(name)
        td = theme_to_dict(tdef)
        self._working_dict = td
        self._modified_tuple_fields.clear()

        self._ext_textures = [str(x).upper() for x in (td.get("external_textures") or ())]
        self._ext_flats = [str(x).upper() for x in (td.get("external_flats") or ())]
        self._pack_name = str(td.get("texture_pack_name") or "")
        self._pack_path = str(td.get("texture_pack_path") or "")
        self._refresh_asset_combo_values()

        self._vars["name"].set(td["name"])
        self._vars["display_name"].set(td["display_name"])

        for k, var in self._vars.items():
            if k in ("name", "display_name", "hazard_damage"):
                continue
            val = td.get(k)
            if isinstance(val, (tuple, list)):
                var.set(str(val[0]) if val else "")
            elif val is not None:
                var.set(str(val))

        dmg_val = int(td.get("hazard_special", SECTOR_DAMAGE_LOW))
        self._vars["hazard_damage"].set(HAZARD_DAMAGE_REV.get(dmg_val, "Low (5%)"))

        for skey, canv in self._swatch_canvases.items():
            canv.configure(bg=self._vars[skey].get())

        is_builtin = name in BUILTIN_THEME_NAMES
        if is_builtin:
            self._readonly_hint_var.set("Built-in template (read-only). Click 'New / Clone Selected' or pick a new Slug ID to save.")
            self._delete_btn.configure(state="disabled")
        else:
            self._readonly_hint_var.set("Custom theme — edits persist to disk and travel inside saved JSON presets.")
            self._delete_btn.configure(state="normal")

        self._draw_preview()

    def _pick_color(self, key: str) -> None:
        current = self._vars[key].get()
        chosen = colorchooser.askcolor(color=current, title=f"Choose {key.replace('preview_', '').title()} Color", parent=self)
        if chosen and chosen[1]:
            hex_col = chosen[1].lower()
            self._vars[key].set(hex_col)
            self._swatch_canvases[key].configure(bg=hex_col)
            self._draw_preview()

    def _collect_theme_def(self) -> ThemeDef:
        slug = _slugify(self._vars["name"].get())
        if not slug:
            raise ValueError("Slug ID must contain letters or numbers (e.g., 'crimson_keep').")
        if slug in BUILTIN_THEME_NAMES:
            raise ValueError(f"Cannot overwrite built-in theme '{slug}'. Choose a unique Slug ID or click 'New / Clone Selected'.")

        raw = dict(self._working_dict)
        raw["name"] = slug
        raw["display_name"] = self._vars["display_name"].get().strip() or slug.replace("_", " ").title()

        tuple_fields = ("wall_primary", "wall_secondary", "corridor_wall", "door_tex", "floor_primary", "floor_secondary", "corridor_floor", "ceil_primary")
        for tf in tuple_fields:
            val = self._vars[tf].get().strip().upper()
            existing = raw.get(tf)
            if tf in self._modified_tuple_fields or not existing:
                raw[tf] = (val,)
            else:
                # Preserve secondary choices while allowing primary edit
                rest = [str(x).upper() for x in existing if str(x).upper() != val]
                raw[tf] = tuple([val, *rest])

        single_fields = (
            "pillar_tex", "support_tex", "trim_upper", "trim_lower", "outdoor_wall",
            "exit_door_tex", "step_tex", "lift_tex", "bar_tex", "console_tex",
            "switch_decor", "switch_exit", "light_flat", "teleporter_flat",
            "lift_floor", "pedestal_floor", "outdoor_floor", "hazard_flat",
        )
        for sf in single_fields:
            raw[sf] = self._vars[sf].get().strip().upper()

        raw["hazard_special"] = HAZARD_DAMAGE_LABELS.get(self._vars["hazard_damage"].get(), SECTOR_DAMAGE_LOW)

        for ck in ("preview_floor", "preview_corridor", "preview_wall", "preview_outdoor", "preview_hazard"):
            raw[ck] = self._vars[ck].get().strip().lower()

        raw["external_textures"] = tuple(self._ext_textures)
        raw["external_flats"] = tuple(self._ext_flats)
        raw["texture_pack_name"] = self._pack_name
        raw["texture_pack_path"] = self._pack_path

        return theme_from_dict(raw)

    # ------------------------------------------------------------------ Live Mini Preview
    def _draw_preview(self) -> None:
        c = self._preview_canvas
        c.delete("all")
        w = max(320, c.winfo_width() if c.winfo_width() > 20 else 640)
        h = max(100, c.winfo_height() if c.winfo_height() > 20 else 116)

        floor_c = self._vars["preview_floor"].get() or "#36414f"
        corr_c = self._vars["preview_corridor"].get() or "#2b3340"
        wall_c = self._vars["preview_wall"].get() or "#9fb3c8"
        out_c = self._vars["preview_outdoor"].get() or "#2f4837"
        haz_c = self._vars["preview_hazard"].get() or "#4a9e33"

        # Mini corridor connecting main room + outdoor courtyard
        c.create_rectangle(24, 24, 210, h - 20, fill=floor_c, outline=wall_c, width=3)
        c.create_rectangle(210, h // 2 - 14, 266, h // 2 + 14, fill=corr_c, outline=wall_c, width=2)
        c.create_rectangle(266, 28, 376, h - 24, fill=out_c, outline=wall_c, width=3)

        # Pillars & hazard pit inside main room
        c.create_rectangle(48, 40, 62, 54, fill=wall_c, outline=BG_CANVAS)
        c.create_rectangle(48, h - 50, 62, h - 36, fill=wall_c, outline=BG_CANVAS)
        c.create_rectangle(108, 44, 178, h - 40, fill=haz_c, outline=wall_c, width=1)
        c.create_text(143, h // 2 + 2, text="HAZ", fill="#0b0d12", font=(self._mono_font, 7, "bold"))
        c.create_text(321, h // 2 + 2, text="SKY", fill=FG_PRIMARY, font=(self._mono_font, 7, "bold"))
        c.create_line(238, h // 2 - 14, 238, h // 2 + 14, fill="#ff9f1c", width=3)

        # Summary caption on right side of preview
        title = self._vars["display_name"].get().strip() or self._vars["name"].get().strip() or "Custom Theme"
        tx = 400
        if w > tx + 40:
            c.create_text(tx, 26, anchor="w", text=title, fill=GOLD, font=(self._ui_font, 11, "bold"))
            wall_t = self._vars["wall_primary"].get()
            floor_t = self._vars["floor_primary"].get()
            ceil_t = self._vars["ceil_primary"].get()
            haz_t = self._vars["hazard_flat"].get()
            door_t = self._vars["door_tex"].get()
            c.create_text(
                tx, 52, anchor="w",
                text=f"Wall: {wall_t}   Door: {door_t}",
                fill=FG_PRIMARY, font=(self._mono_font, 8),
            )
            c.create_text(
                tx, 72, anchor="w",
                text=f"Floor: {floor_t}   Ceil: {ceil_t}",
                fill=FG_PRIMARY, font=(self._mono_font, 8),
            )
            c.create_text(
                tx, 92, anchor="w",
                text=f"Hazard: {haz_t} ({self._vars['hazard_damage'].get()})",
                fill=FG_MUTED, font=(self._mono_font, 8),
            )

    # ------------------------------------------------------------------ Actions
    def _on_clone_theme(self) -> None:
        base_name = self._selected_key or "techbase"
        base = get_theme(base_name)
        idx = 1
        while True:
            cand = f"{base.name}_custom_{idx}"
            if cand not in CUSTOM_THEMES and cand not in BUILTIN_THEME_NAMES:
                break
            idx += 1
        td = theme_to_dict(base)
        td["name"] = cand
        td["display_name"] = f"{base.display_name} Custom {idx}"
        self._working_dict = td
        self._selected_key = cand
        self._vars["name"].set(cand)
        self._vars["display_name"].set(td["display_name"])
        self._readonly_hint_var.set("New unsaved theme cloned — customize assets/colors and click 'Save Theme'.")
        self._delete_btn.configure(state="disabled")
        self._draw_preview()
        self._status_var.set(f"Cloned '{base.name}' as '{cand}'. Click Save Theme to persist.")

    def _on_save_theme(self) -> bool:
        try:
            td = self._collect_theme_def()
            register_custom_theme(td)
            save_custom_themes(self._themes_path)
        except Exception as exc:
            messagebox.showerror("Save Theme Failed", str(exc), parent=self)
            self._status_var.set(f"Save failed: {exc}")
            return False

        self._refresh_theme_lists(select_key=td.name)
        self._load_theme_into_editor(td.name)
        self._status_var.set(f"Saved custom theme '{td.name}' ({td.display_name}).")
        if self._on_themes_changed:
            self._on_themes_changed(None)
        return True

    def _on_delete_theme(self) -> None:
        key = self._selected_key
        if key in BUILTIN_THEME_NAMES or key not in CUSTOM_THEMES:
            return
        if not messagebox.askyesno("Delete Custom Theme", f"Delete custom theme '{key}'?", parent=self):
            return
        delete_custom_theme(key)
        save_custom_themes(self._themes_path)
        self._refresh_theme_lists(select_key="techbase")
        self._load_theme_into_editor("techbase")
        self._status_var.set(f"Deleted custom theme '{key}'.")
        if self._on_themes_changed:
            self._on_themes_changed(None)

    def _on_apply_to_map(self) -> None:
        slug = _slugify(self._vars["name"].get())
        if slug in BUILTIN_THEME_NAMES:
            target = slug
        else:
            if not self._on_save_theme():
                return
            target = _slugify(self._vars["name"].get())
        if self._on_themes_changed:
            self._on_themes_changed(target)
        self._status_var.set(f"Applied theme '{target}' to map.")

    # ------------------------------------------------------------------ PWAD Texture Pack Import
    def import_texture_pack(self, wad_path_or_bytes: str | Path | bytes, source_name: str = "") -> dict[str, Any]:
        """Parse TEXTURE1/TEXTURE2, PNAMES, and 4096-byte flats from an external WAD into dropdowns."""
        res = parse_wad_texture_pack(wad_path_or_bytes, source_name=source_name)
        new_tex = [str(t).upper() for t in res.get("all_textures", ())]
        new_flats = [str(fl).upper() for fl in res.get("all_flats", ())]
        self._ext_textures = sorted(set(self._ext_textures) | set(new_tex))
        self._ext_flats = sorted(set(self._ext_flats) | set(new_flats))
        self._pack_name = str(res.get("source_name") or source_name or "custom_pack.wad")
        if isinstance(wad_path_or_bytes, (str, Path)):
            self._pack_path = str(Path(wad_path_or_bytes).resolve())
        self._refresh_asset_combo_values()
        self._status_var.set(
            f"Imported '{self._pack_name}': {len(new_tex)} texture(s), {len(new_flats)} flat(s)."
        )
        return res

    def _on_import_pack_dialog(self) -> None:
        path = filedialog.askopenfilename(
            title="Import PWAD / IWAD Texture Pack",
            filetypes=[("WAD files", "*.wad *.WAD"), ("All files", "*.*")],
            parent=self,
        )
        if not path:
            return
        try:
            self.import_texture_pack(path)
        except Exception as exc:
            messagebox.showerror("Import Texture Pack Failed", str(exc), parent=self)
            self._status_var.set(f"Import failed: {exc}")

    def _on_autofill_pack(self) -> bool:
        if not self._ext_textures and not self._ext_flats:
            self._status_var.set("Import a PWAD texture pack first before auto-filling.")
            messagebox.showinfo(
                "No Texture Pack",
                "Click 'Import Texture Pack (WAD)…' first to load custom textures and flats.",
                parent=self,
            )
            return False

        if self._selected_key in BUILTIN_THEME_NAMES:
            self._on_clone_theme()

        if self._ext_textures:
            preferred = [
                t for t in self._ext_textures
                if not t.startswith("SW1") and not t.startswith("SW2") and not t.startswith("SKY")
            ]
            pool = preferred or list(self._ext_textures)
            tex_fields = (
                ("wall_primary", True),
                ("wall_secondary", True),
                ("corridor_wall", True),
                ("pillar_tex", False),
                ("support_tex", False),
                ("trim_upper", False),
                ("trim_lower", False),
                ("outdoor_wall", False),
            )
            for idx, (fk, is_tup) in enumerate(tex_fields):
                self._vars[fk].set(pool[idx % len(pool)])
                if is_tup:
                    self._modified_tuple_fields.add(fk)

        if self._ext_flats:
            flat_fields = (
                ("floor_primary", True),
                ("floor_secondary", True),
                ("corridor_floor", True),
                ("ceil_primary", True),
                ("outdoor_floor", False),
            )
            for idx, (fk, is_tup) in enumerate(flat_fields):
                self._vars[fk].set(self._ext_flats[idx % len(self._ext_flats)])
                if is_tup:
                    self._modified_tuple_fields.add(fk)

        self._draw_preview()
        self._status_var.set(f"Auto-filled theme fields from '{self._pack_name or 'texture pack'}'. Click Save Theme to persist.")
        return True

    def destroy(self) -> None:
        self._on_themes_changed = None
        super().destroy()
        self._vars.clear()
        self._asset_combos.clear()
        self._swatch_canvases.clear()
        self._pack_status_var = None  # type: ignore[assignment]
        self._status_var = None  # type: ignore[assignment]
        self._readonly_hint_var = None  # type: ignore[assignment]


