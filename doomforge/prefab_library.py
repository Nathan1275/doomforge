"""Reusable Room Prefab / Setpiece Library studio dialog."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from .config import EDITABLE_ROOM_ROLES, PROTECTED_ROOM_ROLES, RoomOverride
from .map_data import RoomMeta
from .prefabs import (
    BUILTIN_PREFABS,
    BUILTIN_PREFAB_NAMES,
    CUSTOM_PREFABS,
    PREFAB_FEATURE_TYPES,
    PREFAB_GRID_BRUSHES,
    PREFAB_GRID_SIZE,
    RoomPrefab,
    _slugify,
    delete_custom_prefab,
    get_prefab,
    prefab_from_room,
    register_custom_prefab,
    save_custom_prefabs,
)
from .themes import get_theme, list_all_theme_names
from .tooltips import attach_tooltip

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

_FEATURE_LABELS: dict[str, str] = {
    "raised_platform": "Raised Platform (+16 dais)",
    "sunken_pit": "Sunken Hazard Pit (-16)",
    "pillar_ring": "Corner Pillar Ring (4× 2×2)",
    "light_strip": "Overhead Light Strip",
    "console_cluster": "Central Console Cluster",
    "sky_atrium": "Open Sky Atrium (F_SKY1)",
}


class PrefabLibraryDialog(tk.Toplevel):
    """Browse, create, clone, edit, preview, and stamp reusable room prefabs."""

    def __init__(
        self,
        parent: tk.Misc,
        enabled_prefabs: list[str] | None = None,
        selected_room: RoomMeta | None = None,
        selected_override: RoomOverride | None = None,
        initial_prefab: str | None = None,
        capture_from_room: bool = False,
        on_apply_enabled: Callable[[list[str]], None] | None = None,
        on_stamp_room: Callable[[str], None] | None = None,
        on_prefabs_changed: Callable[[], None] | None = None,
        prefabs_path: Path | None = None,
        ui_font: str = "DejaVu Sans",
        mono_font: str = "DejaVu Sans Mono",
    ) -> None:
        super().__init__(parent)
        self.title("DoomForge — Prefab & Setpiece Library")
        self.geometry("920x690")
        self.minsize(780, 560)
        self.configure(bg=BG_ROOT)
        self.transient(parent)  # type: ignore[arg-type]

        self._enabled: set[str] = set(enabled_prefabs or ())
        self._selected_room = selected_room
        self._selected_override = selected_override
        self._on_apply_enabled = on_apply_enabled
        self._on_stamp_room = on_stamp_room
        self._on_prefabs_changed = on_prefabs_changed
        self._prefabs_path = prefabs_path
        self._ui_font = ui_font
        self._mono_font = mono_font

        self._selected_key: str = initial_prefab if (initial_prefab and get_prefab(initial_prefab)) else "uac_command_center"

        self._name_var = tk.StringVar()
        self._disp_var = tk.StringVar()
        self._desc_var = tk.StringVar()
        self._role_var = tk.StringVar(value="standard")
        self._theme_var = tk.StringVar(value="(Adapt)")
        self._min_w_var = tk.IntVar(value=12)
        self._min_h_var = tk.IntVar(value=12)
        self._ceil_var = tk.IntVar(value=160)
        self._light_var = tk.IntVar(value=160)
        self._light_lbl_var = tk.StringVar(value="160")
        self._monster_var = tk.DoubleVar(value=1.0)
        self._monster_lbl_var = tk.StringVar(value="1.00x")
        self._outdoor_var = tk.BooleanVar(value=False)
        self._pillars_var = tk.BooleanVar(value=False)
        self._octagon_var = tk.BooleanVar(value=False)
        self._hazard_var = tk.BooleanVar(value=False)
        self._auto_var = tk.BooleanVar(value=False)
        self._feat_vars: dict[str, tk.BooleanVar] = {f: tk.BooleanVar(value=False) for f in PREFAB_FEATURE_TYPES}
        self._grid_cells: dict[str, str] = {}
        self._grid_things: list[dict[str, Any]] = []
        self._grid_brush_var = tk.StringVar(value="pillar")
        self._grid_thing_var = tk.StringVar(value="None (Tile Brush)")
        self._grid_sym_var = tk.BooleanVar(value=True)
        self._hint_var = tk.StringVar(value="")
        self._status_var = tk.StringVar(value="Browse built-in prefabs or save your own custom room recipes.")

        self._build_ui()
        self._refresh_lists(select_key=self._selected_key)
        if capture_from_room and selected_room is not None:
            self._capture_selected_room()
        else:
            self._load_prefab_into_form(self._selected_key)

    def _build_ui(self) -> None:
        header = ttk.Frame(self, style="Header.TFrame", padding=(14, 9))
        header.pack(side="top", fill="x")
        tk.Frame(self, height=2, bg=ACCENT).pack(side="top", fill="x")
        ttk.Label(header, text="PREFAB LIBRARY", style="Title.TLabel", font=(self._ui_font, 13, "bold")).pack(side="left")
        ttk.Label(
            header,
            text="Save pinned rooms as reusable setpieces & auto-stamp them into future seeds.",
            style="SubTitle.TLabel",
        ).pack(side="left", padx=(14, 0))

        # Footer packed BEFORE body so buttons never clip
        footer = ttk.Frame(self, style="Header.TFrame", padding=(12, 8))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, height=1, bg=BORDER).pack(side="bottom", fill="x")
        ttk.Label(footer, textvariable=self._status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(footer, text="Close", style="Dark.TButton", command=self.destroy).pack(side="right", padx=(6, 0))
        b_auto = ttk.Button(footer, text="Apply Auto-Stamp List", style="Dark.TButton", command=self._on_apply_enabled_clicked)
        b_auto.pack(side="right", padx=(6, 0))
        attach_tooltip(b_auto, "Save which prefabs automatically stamp into newly generated maps.", title="Apply Auto-Stamp List")
        b_svp = ttk.Button(footer, text="Save Prefab", style="Accent.TButton", command=self._on_save_prefab)
        b_svp.pack(side="right")
        attach_tooltip(b_svp, "Save changes to the selected custom room prefab.", title="Save Prefab")

        body = ttk.Frame(self, style="Root.TFrame")
        body.pack(side="top", fill="both", expand=True)

        # Left sidebar
        sidebar = ttk.Frame(body, style="Panel.TFrame", width=230, padding=(8, 8))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(body, width=1, bg=BORDER).pack(side="left", fill="y")

        ttk.Label(sidebar, text="BUILT-IN PREFABS", style="Section.TLabel").pack(anchor="w", pady=(2, 4))
        self._builtin_list = tk.Listbox(
            sidebar, height=6, bg=BG_CARD, fg=FG_PRIMARY, selectbackground=ACCENT,
            selectforeground="#ffffff", highlightthickness=1, highlightbackground=BORDER,
            relief="flat", exportselection=False, font=(self._ui_font, 8),
        )
        self._builtin_list.pack(fill="x", pady=(0, 8))
        self._builtin_list.bind("<<ListboxSelect>>", self._on_builtin_select)

        ttk.Label(sidebar, text="CUSTOM PREFABS", style="Section.TLabel").pack(anchor="w", pady=(2, 4))
        self._custom_list = tk.Listbox(
            sidebar, bg=BG_CARD, fg=FG_PRIMARY, selectbackground=ACCENT,
            selectforeground="#ffffff", highlightthickness=1, highlightbackground=BORDER,
            relief="flat", exportselection=False, font=(self._ui_font, 8),
        )
        self._custom_list.pack(fill="both", expand=True, pady=(0, 8))
        self._custom_list.bind("<<ListboxSelect>>", self._on_custom_select)

        auto_chk = ttk.Checkbutton(
            sidebar, text="Include in Future Seeds", variable=self._auto_var,
            style="Dark.TCheckbutton", command=self._on_toggle_auto,
        )
        auto_chk.pack(anchor="w", pady=(0, 6))
        attach_tooltip(auto_chk, "Allow this prefab to be randomly stamped into compatible rooms on new seeds.", title="Include in Future Seeds")

        b_cln = ttk.Button(sidebar, text="New / Clone Selected", style="Dark.TButton", command=self._on_clone)
        b_cln.pack(fill="x", pady=2)
        attach_tooltip(b_cln, "Create an editable custom copy of the selected prefab.", title="New / Clone Selected")
        if self._selected_room is not None:
            b_cap = ttk.Button(sidebar, text="Capture Selected Room", style="Dark.TButton", command=self._capture_selected_room)
            b_cap.pack(fill="x", pady=2)
            attach_tooltip(b_cap, "Import the currently selected room's layout style and features as a reusable prefab.", title="Capture Selected Room")
        self._del_btn = ttk.Button(sidebar, text="Delete Custom", style="Dark.TButton", command=self._on_delete)
        self._del_btn.pack(fill="x", pady=2)

        can_stamp = self._selected_room is not None and self._selected_room.role not in PROTECTED_ROOM_ROLES
        self._stamp_btn = ttk.Button(
            sidebar,
            text="Stamp into Selected Room",
            style="Accent.TButton",
            command=self._on_stamp_clicked,
            state="normal" if can_stamp else "disabled",
        )
        self._stamp_btn.pack(fill="x", pady=(8, 2))
        attach_tooltip(self._stamp_btn, "Apply this prefab immediately onto the selected editable room.", title="Stamp into Selected Room")

        # Right preview + scrollable editor
        right = ttk.Frame(body, style="Panel.TFrame")
        right.pack(side="left", fill="both", expand=True)

        pwrap = ttk.Frame(right, style="Header.TFrame", padding=(12, 8))
        pwrap.pack(side="top", fill="x")
        self._preview = tk.Canvas(pwrap, height=122, bg=BG_CANVAS, highlightthickness=1, highlightbackground=BORDER)
        self._preview.pack(fill="x")
        self._preview.bind("<Configure>", lambda _e: self._draw_preview())
        tk.Frame(right, height=1, bg=BORDER).pack(side="top", fill="x")

        sw = ttk.Frame(right, style="Panel.TFrame")
        sw.pack(side="top", fill="both", expand=True)
        cv = tk.Canvas(sw, bg=BG_PANEL, highlightthickness=0, borderwidth=0)
        vbar = ttk.Scrollbar(sw, orient="vertical", command=cv.yview)
        form = ttk.Frame(cv, style="Panel.TFrame", padding=(14, 8))
        win_id = cv.create_window((0, 0), window=form, anchor="nw")
        cv.configure(yscrollcommand=vbar.set)
        cv.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")
        form.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win_id, width=e.width))

        self._build_form(form)

    def _build_form(self, f: ttk.Frame) -> None:
        f.columnconfigure(1, weight=1)
        f.columnconfigure(3, weight=1)
        r = 0

        ttk.Label(f, text="IDENTITY", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(2, 4))
        r += 1
        ttk.Label(f, text="Slug ID", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        ttk.Entry(f, textvariable=self._name_var, font=(self._mono_font, 9)).grid(row=r, column=1, sticky="ew", padx=(0, 12), pady=3)
        ttk.Label(f, text="Display Name", style="Field.TLabel").grid(row=r, column=2, sticky="w", pady=3, padx=(0, 6))
        dn = ttk.Entry(f, textvariable=self._disp_var)
        dn.grid(row=r, column=3, sticky="ew", pady=3)
        dn.bind("<KeyRelease>", lambda _e: self._draw_preview())
        r += 1

        ttk.Label(f, text="Description", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        ttk.Entry(f, textvariable=self._desc_var).grid(row=r, column=1, columnspan=3, sticky="ew", pady=3)
        r += 1
        ttk.Label(f, textvariable=self._hint_var, style="Muted.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(0, 6))
        r += 1

        ttk.Label(f, text="ROOM BLUEPRINT", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(6, 4))
        r += 1
        ttk.Label(f, text="Archetype", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        rcb = ttk.Combobox(f, textvariable=self._role_var, values=list(EDITABLE_ROOM_ROLES), state="readonly", width=15)
        rcb.grid(row=r, column=1, sticky="ew", padx=(0, 12), pady=3)
        rcb.bind("<<ComboboxSelected>>", lambda _e: self._draw_preview())

        ttk.Label(f, text="Theme", style="Field.TLabel").grid(row=r, column=2, sticky="w", pady=3, padx=(0, 6))
        tcb = ttk.Combobox(f, textvariable=self._theme_var, values=["(Adapt)", *list_all_theme_names(include_mixed=False)], state="readonly", width=15)
        tcb.grid(row=r, column=3, sticky="ew", pady=3)
        tcb.bind("<<ComboboxSelected>>", lambda _e: self._draw_preview())
        r += 1

        ttk.Label(f, text="Min Width (cells)", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        ttk.Spinbox(f, from_=10, to=24, increment=2, textvariable=self._min_w_var, width=6).grid(row=r, column=1, sticky="w", pady=3)
        ttk.Label(f, text="Min Height (cells)", style="Field.TLabel").grid(row=r, column=2, sticky="w", pady=3, padx=(0, 6))
        ttk.Spinbox(f, from_=10, to=24, increment=2, textvariable=self._min_h_var, width=6).grid(row=r, column=3, sticky="w", pady=3)
        r += 1

        ttk.Label(f, text="Ceil Delta", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 6))
        ttk.Spinbox(f, from_=128, to=256, increment=16, textvariable=self._ceil_var, width=6).grid(row=r, column=1, sticky="w", pady=3)
        r += 1

        ttk.Label(f, text="Light Level", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=(5, 1))
        ttk.Label(f, textvariable=self._light_lbl_var, style="Muted.TLabel").grid(row=r, column=1, sticky="e", padx=(0, 12))
        ttk.Label(f, text="Monsters", style="Field.TLabel").grid(row=r, column=2, sticky="w", pady=(5, 1))
        ttk.Label(f, textvariable=self._monster_lbl_var, style="Muted.TLabel").grid(row=r, column=3, sticky="e")
        r += 1
        ttk.Scale(f, from_=80, to=248, variable=self._light_var, command=lambda v: self._light_lbl_var.set(str(int(round(float(v)))))).grid(
            row=r, column=0, columnspan=2, sticky="ew", padx=(0, 12), pady=(0, 6)
        )
        ttk.Scale(
            f, from_=0.0, to=2.5, variable=self._monster_var,
            command=lambda v: self._monster_lbl_var.set(f"{round(float(v)*4)/4:.2f}x"),
        ).grid(row=r, column=2, columnspan=2, sticky="ew", pady=(0, 6))
        r += 1

        ttk.Label(f, text="BASE ROOM FLAGS", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(6, 3))
        r += 1
        flag_row = ttk.Frame(f, style="Panel.TFrame")
        flag_row.grid(row=r, column=0, columnspan=4, sticky="w", pady=(0, 6))
        for txt, var in (
            ("Outdoor Sky", self._outdoor_var),
            ("Pillars", self._pillars_var),
            ("Octagon", self._octagon_var),
            ("Hazard Pit", self._hazard_var),
        ):
            ttk.Checkbutton(flag_row, text=txt, variable=var, style="Dark.TCheckbutton", command=self._draw_preview).pack(side="left", padx=(0, 12))
        r += 1

        ttk.Label(f, text="CUSTOM INTERIOR FEATURES", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(6, 3))
        r += 1
        for idx, feat in enumerate(PREFAB_FEATURE_TYPES):
            col = (idx % 2) * 2
            row_i = r + (idx // 2)
            ttk.Checkbutton(
                f, text=_FEATURE_LABELS.get(feat, feat), variable=self._feat_vars[feat],
                style="Dark.TCheckbutton", command=self._draw_preview,
            ).grid(row=row_i, column=col, columnspan=2, sticky="w", pady=2)
        r += (len(PREFAB_FEATURE_TYPES) + 1) // 2

        # Phase 27: Visual 8x8 Prefab Grid Painter
        ttk.Label(f, text="VISUAL GRID PAINTER (8×8)", style="Section.TLabel").grid(row=r, column=0, columnspan=4, sticky="w", pady=(10, 3))
        r += 1
        painter_row = ttk.Frame(f, style="Panel.TFrame")
        painter_row.grid(row=r, column=0, columnspan=4, sticky="w", pady=(0, 8))
        self._grid_canvas = tk.Canvas(
            painter_row, width=224, height=224, bg=BG_CANVAS,
            highlightthickness=1, highlightbackground=BORDER, cursor="crosshair",
        )
        self._grid_canvas.pack(side="left", padx=(0, 12))
        self._grid_canvas.bind("<Button-1>", self._paint_grid_event)
        self._grid_canvas.bind("<B1-Motion>", self._paint_grid_event)

        brush_col = ttk.Frame(painter_row, style="Panel.TFrame")
        brush_col.pack(side="left", anchor="n")
        ttk.Label(brush_col, text="BRUSH", style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        brush_labels = {
            "floor": "Floor (Erase)",
            "pillar": "Solid Pillar",
            "raised": "Raised (+16u)",
            "sunken": "Sunken Hazard",
            "light": "Overhead Light",
            "console": "Console Block",
        }
        for bname in PREFAB_GRID_BRUSHES:
            tk.Radiobutton(
                brush_col, text=brush_labels.get(bname, bname.title()),
                variable=self._grid_brush_var, value=bname,
                bg=BG_PANEL, fg=FG_PRIMARY, selectcolor=BG_CARD,
                activebackground=BG_PANEL, activeforeground=GOLD,
                highlightthickness=0, anchor="w", font=(self._ui_font, 8),
            ).pack(anchor="w", pady=1)
        ttk.Checkbutton(
            brush_col, text="4-Way Symmetry", variable=self._grid_sym_var, style="Dark.TCheckbutton",
        ).pack(anchor="w", pady=(8, 4))

        ttk.Label(brush_col, text="THING BRUSH", style="Section.TLabel").pack(anchor="w", pady=(6, 2))
        self._thing_brush_choices = {
            "None (Tile Brush)": 0,
            "Shotgun (2001)": 2001,
            "Medikit (2012)": 2012,
            "Imp (3001)": 3001,
            "Cacodemon (3005)": 3005,
            "Barrel (2035)": 2035,
            "UDMF Light (9800)": 9800,
            "Erase Thing": -1,
        }
        tb_cb = ttk.Combobox(
            brush_col,
            textvariable=self._grid_thing_var,
            values=list(self._thing_brush_choices.keys()),
            state="readonly",
            width=18,
        )
        tb_cb.pack(fill="x", pady=(0, 4))
        attach_tooltip(
            tb_cb,
            "When set to a Thing (or Erase Thing), clicking the 8×8 grid places or removes entity markers with optional 4-way symmetry. Player Start (Thing 1) is blocked.",
            title="Thing Brush",
        )

        b_clr = ttk.Button(brush_col, text="Clear Grid", style="Dark.TButton", command=self._clear_grid)
        b_clr.pack(fill="x", pady=(2, 0))
        attach_tooltip(b_clr, "Clear all painted cells and things from the 8×8 prefab layout grid.", title="Clear Grid")
        self._draw_grid_canvas()

    def _brush_color(self, brush: str) -> str:
        return {
            "pillar": "#5c677d",
            "raised": "#b59d65",
            "sunken": "#3a8f49",
            "light": "#f2d679",
            "console": "#38bdf8",
        }.get(brush, "#252b38")

    _THING_BADGES: dict[int, tuple[str, str]] = {
        2001: ("SG", "#f59e0b"),
        2012: ("MK", "#22c55e"),
        3001: ("IM", "#ef4444"),
        3005: ("CA", "#dc2626"),
        2035: ("BR", "#84cc16"),
        9800: ("LT", "#fde047"),
    }

    def _draw_grid_canvas(self) -> None:
        if not hasattr(self, "_grid_canvas"):
            return
        gc = self._grid_canvas
        gc.delete("all")
        cell_px = 224 // PREFAB_GRID_SIZE
        for gy in range(PREFAB_GRID_SIZE):
            for gx in range(PREFAB_GRID_SIZE):
                b = self._grid_cells.get(f"{gx},{gy}", "floor")
                x0, y0 = gx * cell_px, gy * cell_px
                gc.create_rectangle(
                    x0, y0, x0 + cell_px, y0 + cell_px,
                    fill=self._brush_color(b), outline="#1a1f2a", width=1,
                )
        # Overlay circular thing badges
        for gt in self._grid_things:
            gx, gy, tid = int(gt.get("gx", -1)), int(gt.get("gy", -1)), int(gt.get("type_id", 0))
            if not (0 <= gx < PREFAB_GRID_SIZE and 0 <= gy < PREFAB_GRID_SIZE):
                continue
            tag, col = self._THING_BADGES.get(tid, (str(tid)[:2], "#cbd5e1"))
            cx = gx * cell_px + cell_px * 0.5
            cy = gy * cell_px + cell_px * 0.5
            r = cell_px * 0.36
            gc.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="#0b0d12", width=1.2)
            gc.create_text(cx, cy, text=tag, fill="#0b0d12", font=(self._mono_font, 6, "bold"))
        # Subtle center crosshair guides
        mid = (PREFAB_GRID_SIZE * cell_px) // 2
        gc.create_line(mid, 0, mid, 224, fill="#495468", dash=(2, 2))
        gc.create_line(0, mid, 224, mid, fill="#495468", dash=(2, 2))

    def paint_grid_cell(self, gx: int, gy: int, brush: str | None = None) -> None:
        """Paint a cell (with optional 4-way symmetry) on the 8x8 visual prefab grid."""
        if not (0 <= gx < PREFAB_GRID_SIZE and 0 <= gy < PREFAB_GRID_SIZE):
            return
        b = (brush or self._grid_brush_var.get() or "pillar").strip().lower()
        coords = [(gx, gy)]
        if self._grid_sym_var.get():
            mx, my = PREFAB_GRID_SIZE - 1 - gx, PREFAB_GRID_SIZE - 1 - gy
            coords.extend([(mx, gy), (gx, my), (mx, my)])
        for cx, cy in dict.fromkeys(coords):
            key = f"{cx},{cy}"
            if b == "floor":
                self._grid_cells.pop(key, None)
            else:
                self._grid_cells[key] = b
        self._draw_grid_canvas()
        self._draw_preview()

    def paint_grid_thing(self, gx: int, gy: int, type_id: int | None = None) -> None:
        """Paint or erase a Thing marker on the 8x8 visual prefab grid (blocks Player Start Thing 1)."""
        if not (0 <= gx < PREFAB_GRID_SIZE and 0 <= gy < PREFAB_GRID_SIZE):
            return
        if type_id is None:
            choices = getattr(self, "_thing_brush_choices", {})
            tid = int(choices.get(self._grid_thing_var.get(), 0))
        else:
            tid = int(type_id)
        if tid == 1:
            return
        coords = [(gx, gy)]
        if self._grid_sym_var.get():
            mx, my = PREFAB_GRID_SIZE - 1 - gx, PREFAB_GRID_SIZE - 1 - gy
            coords.extend([(mx, gy), (gx, my), (mx, my)])
        uniq = list(dict.fromkeys(coords))
        coord_set = set(uniq)
        # Dedupe per cell before applying update
        self._grid_things = [
            gt for gt in self._grid_things
            if (int(gt.get("gx", -1)), int(gt.get("gy", -1))) not in coord_set
        ]
        if tid > 0:
            for cx, cy in uniq:
                self._grid_things.append({"gx": cx, "gy": cy, "type_id": tid})
        self._draw_grid_canvas()
        self._draw_preview()

    def _paint_grid_event(self, event: Any) -> None:
        cell_px = 224 // PREFAB_GRID_SIZE
        gx = int(event.x // cell_px)
        gy = int(event.y // cell_px)
        if _slugify(self._name_var.get()) in BUILTIN_PREFAB_NAMES:
            self._status_var.set("Built-in template is read-only — click 'New / Clone Selected' to paint & save.")
        tid = int(getattr(self, "_thing_brush_choices", {}).get(self._grid_thing_var.get(), 0))
        if tid != 0:
            self.paint_grid_thing(gx, gy, tid)
        else:
            self.paint_grid_cell(gx, gy)

    def _clear_grid(self) -> None:
        self._grid_cells.clear()
        self._grid_things.clear()
        self._draw_grid_canvas()
        self._draw_preview()

    # ------------------------------------------------------------------ Data Binding
    def _refresh_lists(self, select_key: str | None = None) -> None:
        self._builtin_list.delete(0, tk.END)
        b_keys = list(BUILTIN_PREFABS.keys())
        for k in b_keys:
            tag = " [AUTO]" if k in self._enabled else ""
            self._builtin_list.insert(tk.END, f"  {k}{tag}")

        self._custom_list.delete(0, tk.END)
        c_keys = sorted(CUSTOM_PREFABS.keys())
        for k in c_keys:
            tag = " [AUTO]" if k in self._enabled else ""
            self._custom_list.insert(tk.END, f"  {k}{tag}")

        self._builtin_list.selection_clear(0, tk.END)
        self._custom_list.selection_clear(0, tk.END)
        if select_key in b_keys:
            idx = b_keys.index(select_key)
            self._builtin_list.selection_set(idx)
            self._builtin_list.see(idx)
        elif select_key in c_keys:
            idx = c_keys.index(select_key)
            self._custom_list.selection_set(idx)
            self._custom_list.see(idx)

    def _on_builtin_select(self, _e: Any = None) -> None:
        sel = self._builtin_list.curselection()
        if not sel:
            return
        self._custom_list.selection_clear(0, tk.END)
        self._load_prefab_into_form(list(BUILTIN_PREFABS.keys())[sel[0]])

    def _on_custom_select(self, _e: Any = None) -> None:
        sel = self._custom_list.curselection()
        if not sel:
            return
        self._builtin_list.selection_clear(0, tk.END)
        self._load_prefab_into_form(sorted(CUSTOM_PREFABS.keys())[sel[0]])

    def _load_prefab_into_form(self, key: str) -> None:
        pf = get_prefab(key)
        if pf is None:
            return
        self._selected_key = pf.name
        self._name_var.set(pf.name)
        self._disp_var.set(pf.display_name)
        self._desc_var.set(pf.description)
        self._role_var.set(pf.role)
        self._theme_var.set(pf.theme_name or "(Adapt)")
        self._min_w_var.set(pf.min_width_cells)
        self._min_h_var.set(pf.min_height_cells)
        self._ceil_var.set(pf.ceil_delta)
        self._light_var.set(pf.light if pf.light is not None else 160)
        self._light_lbl_var.set(str(pf.light if pf.light is not None else 160))
        self._monster_var.set(pf.monster_scale)
        self._monster_lbl_var.set(f"{pf.monster_scale:.2f}x")
        self._outdoor_var.set(pf.is_outdoor)
        self._pillars_var.set(pf.has_pillars)
        self._octagon_var.set(pf.is_octagon)
        self._hazard_var.set(pf.has_hazard)
        self._auto_var.set(pf.name in self._enabled)
        for fk, fvar in self._feat_vars.items():
            fvar.set(fk in pf.features)
        self._grid_cells = dict(getattr(pf, "grid_cells", {}) or {})
        self._grid_things = [dict(gt) for gt in (getattr(pf, "grid_things", []) or [])]
        self._draw_grid_canvas()

        if pf.name in BUILTIN_PREFAB_NAMES:
            self._hint_var.set("Built-in prefab (read-only template). Clone or change Slug ID to save custom copy.")
            self._del_btn.configure(state="disabled")
        else:
            self._hint_var.set("Custom prefab — persists to disk and embeds inside exported JSON presets.")
            self._del_btn.configure(state="normal")
        self._draw_preview()

    def _collect_prefab(self) -> RoomPrefab:
        slug = _slugify(self._name_var.get())
        if slug in BUILTIN_PREFAB_NAMES:
            raise ValueError(f"Cannot overwrite built-in prefab '{slug}'. Change Slug ID or clone it first.")
        t_sel = self._theme_var.get().strip()
        feats = tuple(fk for fk, fvar in self._feat_vars.items() if fvar.get())
        return RoomPrefab(
            name=slug,
            display_name=self._disp_var.get().strip() or slug.replace("_", " ").title(),
            description=self._desc_var.get().strip(),
            role=self._role_var.get(),
            min_width_cells=int(self._min_w_var.get()),
            min_height_cells=int(self._min_h_var.get()),
            theme_name=None if t_sel in ("", "(Adapt)") else t_sel.lower(),
            ceil_delta=int(self._ceil_var.get()),
            light=int(round(float(self._light_var.get()))),
            monster_scale=round(float(self._monster_var.get()) * 4.0) / 4.0,
            is_outdoor=bool(self._outdoor_var.get()),
            has_pillars=bool(self._pillars_var.get()),
            is_octagon=bool(self._octagon_var.get()),
            has_hazard=bool(self._hazard_var.get()),
            features=feats,
            grid_cells=dict(self._grid_cells),
            grid_things=list(self._grid_things),
            builtin=False,
        ).normalize()

    def _draw_preview(self) -> None:
        c = self._preview
        c.delete("all")
        t_name = self._theme_var.get()
        t = get_theme("techbase" if t_name in ("", "(Adapt)") else t_name)
        fl_col = t.preview_outdoor if self._outdoor_var.get() else t.preview_floor
        wall_col = t.preview_wall

        x0, y0, x1, y1 = 24, 16, 174, 106
        if self._octagon_var.get():
            ch = 18
            c.create_polygon(
                x0 + ch, y0, x1 - ch, y0, x1, y0 + ch, x1, y1 - ch,
                x1 - ch, y1, x0 + ch, y1, x0, y1 - ch, x0, y0 + ch,
                fill=fl_col, outline=wall_col, width=3,
            )
        else:
            c.create_rectangle(x0, y0, x1, y1, fill=fl_col, outline=wall_col, width=3)

        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        if self._hazard_var.get() or self._feat_vars["sunken_pit"].get():
            c.create_rectangle(cx - 26, cy - 18, cx + 26, cy + 18, fill=t.preview_hazard, outline=wall_col, width=1)
        if self._feat_vars["raised_platform"].get():
            c.create_rectangle(cx - 22, cy - 14, cx + 22, cy + 14, fill="#b59d65", outline="#ffffff", width=1)
        if self._feat_vars["sky_atrium"].get():
            c.create_rectangle(cx - 20, cy - 12, cx + 20, cy + 12, fill="#355a7a", outline="#9fd3ff", width=1)
        if self._feat_vars["light_strip"].get():
            c.create_rectangle(x0 + 26, cy - 5, x1 - 26, cy + 5, fill="#f2d679", outline="")
        if self._feat_vars["console_cluster"].get():
            c.create_rectangle(cx - 10, cy - 10, cx + 10, cy + 10, fill="#38bdf8", outline="#0b0d12", width=1)
        if self._pillars_var.get() or self._feat_vars["pillar_ring"].get():
            for px in (x0 + 20, x1 - 30):
                for py in (y0 + 16, y1 - 26):
                    c.create_rectangle(px, py, px + 10, py + 10, fill=wall_col, outline="#0b0d12")

        title = self._disp_var.get().strip() or self._name_var.get().strip() or "Prefab"
        c.create_text(200, 26, anchor="w", text=title, fill=GOLD, font=(self._ui_font, 11, "bold"))
        c.create_text(200, 50, anchor="w", text=f"Role: {self._role_var.get()}   Theme: {self._theme_var.get()}", fill=FG_PRIMARY, font=(self._mono_font, 8))
        active_feats = [f for f, v in self._feat_vars.items() if v.get()]
        feat_str = ", ".join(active_feats) if active_feats else "(none)"
        c.create_text(200, 72, anchor="w", text=f"Features: {feat_str}", fill=FG_MUTED, font=(self._mono_font, 8))
        c.create_text(200, 94, anchor="w", text=f"Min: {self._min_w_var.get()}x{self._min_h_var.get()} cells   Light: {self._light_lbl_var.get()}   Monsters: {self._monster_lbl_var.get()}", fill=FG_MUTED, font=(self._mono_font, 8))

    # ------------------------------------------------------------------ Actions
    def _on_toggle_auto(self) -> None:
        if self._auto_var.get():
            self._enabled.add(self._selected_key)
        else:
            self._enabled.discard(self._selected_key)
        self._refresh_lists(select_key=self._selected_key)

    def _on_clone(self) -> None:
        base = get_prefab(self._selected_key)
        if base is None:
            return
        idx = 1
        while True:
            cand = f"{base.name}_v{idx}"
            if cand not in CUSTOM_PREFABS and cand not in BUILTIN_PREFAB_NAMES:
                break
            idx += 1
        self._selected_key = cand
        self._name_var.set(cand)
        self._disp_var.set(f"{base.display_name} {idx}")
        self._hint_var.set("Cloned — customize and click 'Save Prefab'.")
        self._del_btn.configure(state="disabled")
        self._draw_preview()

    def _capture_selected_room(self) -> None:
        if self._selected_room is None:
            return
        rm = self._selected_room
        base_slug = _slugify(f"{rm.name}_{rm.room_id}")
        slug = base_slug
        idx = 1
        while slug in BUILTIN_PREFAB_NAMES or slug in CUSTOM_PREFABS:
            slug = f"{base_slug}_{idx}"
            idx += 1
        pf = prefab_from_room(rm, self._selected_override, slug, f"{rm.name} Blueprint", keep_theme=True)
        self._selected_key = pf.name
        self._name_var.set(pf.name)
        self._disp_var.set(pf.display_name)
        self._desc_var.set(pf.description)
        self._role_var.set(pf.role)
        self._theme_var.set(pf.theme_name or "(Adapt)")
        self._min_w_var.set(pf.min_width_cells)
        self._min_h_var.set(pf.min_height_cells)
        self._ceil_var.set(pf.ceil_delta)
        self._light_var.set(pf.light if pf.light is not None else 160)
        self._light_lbl_var.set(str(pf.light if pf.light is not None else 160))
        self._monster_var.set(pf.monster_scale)
        self._monster_lbl_var.set(f"{pf.monster_scale:.2f}x")
        self._outdoor_var.set(pf.is_outdoor)
        self._pillars_var.set(pf.has_pillars)
        self._octagon_var.set(pf.is_octagon)
        self._hazard_var.set(pf.has_hazard)
        for fk, fv in self._feat_vars.items():
            fv.set(fk in pf.features)
        self._hint_var.set("Captured from selected room — pick features and click 'Save Prefab'.")
        self._draw_preview()
        self._status_var.set(f"Captured room #{rm.room_id} ({rm.name}). Click Save Prefab to store.")

    def _on_save_prefab(self) -> bool:
        try:
            pf = self._collect_prefab()
            register_custom_prefab(pf)
            save_custom_prefabs(self._prefabs_path)
        except Exception as exc:
            messagebox.showerror("Save Prefab Failed", str(exc), parent=self)
            return False
        if self._auto_var.get():
            self._enabled.add(pf.name)
        self._refresh_lists(select_key=pf.name)
        self._load_prefab_into_form(pf.name)
        self._status_var.set(f"Saved custom prefab '{pf.name}'.")
        if self._on_prefabs_changed:
            self._on_prefabs_changed()
        return True

    def _on_delete(self) -> None:
        key = self._selected_key
        if key in BUILTIN_PREFAB_NAMES or key not in CUSTOM_PREFABS:
            return
        if not messagebox.askyesno("Delete Prefab", f"Delete custom prefab '{key}'?", parent=self):
            return
        delete_custom_prefab(key)
        self._enabled.discard(key)
        save_custom_prefabs(self._prefabs_path)
        self._refresh_lists(select_key="uac_command_center")
        self._load_prefab_into_form("uac_command_center")
        if self._on_prefabs_changed:
            self._on_prefabs_changed()

    def _on_apply_enabled_clicked(self) -> None:
        if self._on_apply_enabled:
            self._on_apply_enabled(sorted(self._enabled))
        self._status_var.set(f"Auto-stamp list updated ({len(self._enabled)} prefab(s)).")

    def _on_stamp_clicked(self) -> None:
        target = _slugify(self._name_var.get())
        if target not in BUILTIN_PREFAB_NAMES and target not in CUSTOM_PREFABS:
            if not self._on_save_prefab():
                return
        if self._on_stamp_room:
            self._on_stamp_room(target)
        self._status_var.set(f"Stamped '{target}' into selected room.")
