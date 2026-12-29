"""Campaign / Megawad progression builder dialog with live UMAPINFO / MAPINFO preview."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from .campaign import (
    CAMPAIGN_ARCS,
    CampaignSettings,
    DOOM1_MUSIC,
    DOOM2_MUSIC,
    MapSlotPlan,
    UNIVERSAL_SKIES,
    build_campaign_slots,
    generate_mapinfo,
    generate_umapinfo,
    plan_secret_bonus_maps,
)
from .config import LAYOUT_STYLES, MAP_SIZES, MONSTER_DENSITIES, MONSTER_TIERS, MapConfig
from .themes import UNIVERSAL_FLOOR_FLATS, list_all_theme_names
from .tooltips import attach_tooltip

BG_ROOT = "#111318"
BG_HEADER = "#171a22"
BG_PANEL = "#1a1e27"
BG_CARD = "#212632"
FG_PRIMARY = "#edf1f7"
FG_MUTED = "#8e99ad"
ACCENT = "#d94832"
GOLD = "#f2b84b"
BORDER = "#2c3342"


class _DummyMap:
    """Lightweight placeholder for previewing UMAPINFO/MAPINFO before generating maps."""

    def __init__(self, slot: str, title: str) -> None:
        class _MD:
            pass
        md = _MD()
        md.slot = slot
        md.map_title = title
        md.stats = None
        self.map_data = md


class CampaignEditorDialog(tk.Toplevel):
    """Dark studio dialog for configuring multi-map campaigns, progression arcs, and info lumps."""

    def __init__(
        self,
        parent: tk.Misc,
        config: MapConfig,
        on_apply: Callable[[CampaignSettings, int], None] | None = None,
        ui_font: str = "DejaVu Sans",
        mono_font: str = "DejaVu Sans Mono",
    ) -> None:
        super().__init__(parent)
        self.title("DoomForge — Campaign / Megawad Builder")
        self.geometry("980x720")
        self.minsize(840, 580)
        self.configure(bg=BG_ROOT)
        self.transient(parent)  # type: ignore[arg-type]

        self._base_cfg = config.copy()
        self._on_apply = on_apply
        self._ui_font = ui_font
        self._mono_font = mono_font
        self._campaign: CampaignSettings = config.campaign.copy()
        self._map_count: int = config.map_count
        self._loading_slot = False
        self._selected_idx: int = 0

        if not self._campaign.slots or len(self._campaign.slots) != self._map_count:
            self._campaign.slots = build_campaign_slots(self._base_cfg, arc=self._campaign.arc)

        self._enabled_var = tk.BooleanVar(value=self._campaign.enabled)
        self._name_var = tk.StringVar(value=self._campaign.campaign_name)
        self._author_var = tk.StringVar(value=self._campaign.author)
        self._count_var = tk.IntVar(value=self._map_count)
        self._arc_var = tk.StringVar(value=self._campaign.arc)
        self._flat_var = tk.StringVar(value=self._campaign.intermission_flat)
        self._emit_umap_var = tk.BooleanVar(value=self._campaign.emit_umapinfo)
        self._emit_mapi_var = tk.BooleanVar(value=self._campaign.emit_mapinfo)
        self._include_secret_maps_var = tk.BooleanVar(value=self._campaign.include_secret_maps)
        self._bundle_gfx_var = tk.BooleanVar(value=self._base_cfg.bundle_title_graphics)
        self._bundle_skies_var = tk.BooleanVar(value=self._base_cfg.bundle_skies)
        self._bundle_deh_var = tk.BooleanVar(value=self._base_cfg.bundle_dehacked)
        self._bundle_mus_var = tk.BooleanVar(value=self._base_cfg.bundle_music)

        # Selected slot vars
        self._sl_title_var = tk.StringVar()
        self._sl_size_var = tk.StringVar()
        self._sl_theme_var = tk.StringVar()
        self._sl_layout_var = tk.StringVar()
        self._sl_density_var = tk.StringVar()
        self._sl_tier_var = tk.StringVar()
        self._sl_keys_var = tk.StringVar()
        self._sl_boss_var = tk.BooleanVar(value=False)
        self._sl_sky_var = tk.StringVar()
        self._sl_music_var = tk.StringVar()
        self._sl_par_var = tk.IntVar(value=150)
        self._sl_endgame_var = tk.BooleanVar(value=False)
        self._status_var = tk.StringVar(value="Edit per-map progression, skies, music, and intermission text.")

        self._configure_tree_styles()
        self._build_ui()
        self._refresh_tree(select_idx=0)

    def _configure_tree_styles(self) -> None:
        style = ttk.Style(self)
        style.configure(
            "Campaign.Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            rowheight=23,
            font=(self._mono_font, 8),
        )
        style.map("Campaign.Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#ffffff")])
        style.configure(
            "Campaign.Treeview.Heading",
            background=BG_HEADER,
            foreground=GOLD,
            bordercolor=BORDER,
            font=(self._ui_font, 8, "bold"),
        )

    def _build_ui(self) -> None:
        # Header
        header = ttk.Frame(self, style="Header.TFrame", padding=(14, 9))
        header.pack(side="top", fill="x")
        tk.Frame(self, height=2, bg=ACCENT).pack(side="top", fill="x")
        ttk.Label(header, text="CAMPAIGN BUILDER", style="Title.TLabel", font=(self._ui_font, 13, "bold")).pack(side="left")
        ttk.Label(
            header,
            text=f"{self._base_cfg.game.upper()}  •  Universal UMAPINFO + MAPINFO",
            style="SubTitle.TLabel",
        ).pack(side="left", padx=(14, 0))

        # Footer packed BEFORE body so buttons never clip
        footer = ttk.Frame(self, style="Header.TFrame", padding=(12, 8))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, height=1, bg=BORDER).pack(side="bottom", fill="x")
        ttk.Label(footer, textvariable=self._status_var, style="Status.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(footer, text="Close", style="Dark.TButton", command=self.destroy).pack(side="right", padx=(6, 0))
        b_prv = ttk.Button(footer, text="Preview Info Lumps", style="Dark.TButton", command=self._on_preview_lumps)
        b_prv.pack(side="right", padx=(6, 0))
        attach_tooltip(b_prv, "Inspect the generated UMAPINFO and MAPINFO text before exporting.", title="Preview Info Lumps")
        b_app = ttk.Button(footer, text="Apply & Generate", style="Accent.TButton", command=self._on_apply_clicked)
        b_app.pack(side="right")
        attach_tooltip(b_app, "Save campaign settings and immediately generate the full multi-map WAD.", title="Apply & Generate")

        # Top settings bar
        top_bar = ttk.Frame(self, style="Panel.TFrame", padding=(12, 8))
        top_bar.pack(side="top", fill="x")
        tk.Frame(self, height=1, bg=BORDER).pack(side="top", fill="x")

        r0 = ttk.Frame(top_bar, style="Panel.TFrame")
        r0.pack(fill="x", pady=(0, 5))
        c_en = ttk.Checkbutton(r0, text="Enable Campaign Mode", variable=self._enabled_var, style="Dark.TCheckbutton")
        c_en.pack(side="left", padx=(0, 12))
        attach_tooltip(c_en, "Use custom per-map titles, themes, progression arcs, skies, music, and finale text.", title="Enable Campaign Mode")
        ttk.Label(r0, text="Name:", style="Field.TLabel").pack(side="left", padx=(0, 4))
        ttk.Entry(r0, textvariable=self._name_var, width=22).pack(side="left", padx=(0, 12))
        ttk.Label(r0, text="Author:", style="Field.TLabel").pack(side="left", padx=(0, 4))
        ttk.Entry(r0, textvariable=self._author_var, width=16).pack(side="left", padx=(0, 12))
        max_m = 32 if self._base_cfg.game == "doom2" else 9
        ttk.Label(r0, text="Maps:", style="Field.TLabel").pack(side="left", padx=(0, 4))
        ttk.Spinbox(r0, from_=1, to=max_m, textvariable=self._count_var, width=5, command=self._on_map_count_changed).pack(side="left")

        r1 = ttk.Frame(top_bar, style="Panel.TFrame")
        r1.pack(fill="x")
        arc_l = ttk.Label(r1, text="Arc:", style="Field.TLabel")
        arc_l.pack(side="left", padx=(0, 4))
        arc_cb = ttk.Combobox(r1, textvariable=self._arc_var, values=list(CAMPAIGN_ARCS), state="readonly", width=18)
        arc_cb.pack(side="left", padx=(0, 6))
        attach_tooltip(arc_l, "Choose a themed multi-map escalation template (Tech -> Hell, etc.).", title="Campaign Arc")
        attach_tooltip(arc_cb, "Choose a themed multi-map escalation template (Tech -> Hell, etc.).", title="Campaign Arc")
        af_btn = ttk.Button(r1, text="Auto-Fill Arc", style="Dark.TButton", command=self._on_autofill_arc)
        af_btn.pack(side="left", padx=(0, 14))
        attach_tooltip(af_btn, "Automatically populate themes, difficulty, skies, and music across all map slots.", title="Auto-Fill Arc")
        ttk.Label(r1, text="Backdrop Flat:", style="Field.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(r1, textvariable=self._flat_var, values=list(UNIVERSAL_FLOOR_FLATS), state="readonly", width=12).pack(side="left", padx=(0, 12))
        u_chk = ttk.Checkbutton(r1, text="UMAPINFO", variable=self._emit_umap_var, style="Dark.TCheckbutton")
        u_chk.pack(side="left", padx=4)
        attach_tooltip(u_chk, "Embed a universal UMAPINFO lump supported by DSDA-Doom, Woof, PrBoom+, and GZDoom.", title="UMAPINFO")
        m_chk = ttk.Checkbutton(r1, text="MAPINFO", variable=self._emit_mapi_var, style="Dark.TCheckbutton")
        m_chk.pack(side="left", padx=4)
        attach_tooltip(m_chk, "Embed a ZDoom/GZDoom MAPINFO lump for custom map titles, skies, and par times.", title="MAPINFO")
        s_chk = ttk.Checkbutton(r1, text="Secret Maps", variable=self._include_secret_maps_var, style="Dark.TCheckbutton")
        s_chk.pack(side="left", padx=4)
        attach_tooltip(s_chk, "Append playable secret maps (MAP31/MAP32 in Doom II, E*M9 in Doom I) wired via nextsecret/secretnext.", title="Include Secret Maps (MAP31/32 / E*M9)")

        r2 = ttk.Frame(top_bar, style="Panel.TFrame")
        r2.pack(fill="x", pady=(6, 0))
        bg_chk = ttk.Checkbutton(r2, text="Bundle Title/Level Graphics", variable=self._bundle_gfx_var, style="Dark.TCheckbutton")
        bg_chk.pack(side="left", padx=(0, 10))
        attach_tooltip(bg_chk, "Embed procedural TITLEPIC, INTERPIC, M_DOOM, CREDIT, and CWILVxx/WILVxy level-name patches.", title="Bundle Title/Level Graphics")
        bsk_chk = ttk.Checkbutton(r2, text="Bundle Skies", variable=self._bundle_skies_var, style="Dark.TCheckbutton")
        bsk_chk.pack(side="left", padx=(0, 10))
        attach_tooltip(bsk_chk, "Embed seamlessly tiling 256x128 procedural sky patches (RSKY1..3 / SKY1..3).", title="Bundle Procedural Skies")
        bde_chk = ttk.Checkbutton(r2, text="Bundle DeHackEd", variable=self._bundle_deh_var, style="Dark.TCheckbutton")
        bde_chk.pack(side="left", padx=(0, 10))
        attach_tooltip(bde_chk, "Embed universal DeHackEd/BEX [STRINGS] lump for Vanilla/Crispy/DSDA automap names.", title="Bundle DeHackEd")
        bm_chk = ttk.Checkbutton(r2, text="Bundle Adaptive MIDI", variable=self._bundle_mus_var, style="Dark.TCheckbutton")
        bm_chk.pack(side="left", padx=(0, 6))
        attach_tooltip(bm_chk, "Embed looping 16-bar procedural MIDI music adapted to theme and intensity.", title="Bundle Adaptive MIDI")
        pm_btn = ttk.Button(r2, text="Preview MIDI", style="Header.TButton", command=self._on_preview_midi)
        pm_btn.pack(side="left", padx=(0, 6))
        attach_tooltip(pm_btn, "Synthesize a short WAV preview of the selected slot's adaptive MIDI soundtrack (gothic/industrial/ambient/orchestral/thrash).", title="Preview MIDI")

        # Body split: left Treeview, right slot editor
        body = ttk.Frame(self, style="Root.TFrame")
        body.pack(side="top", fill="both", expand=True)

        left = ttk.Frame(body, style="Panel.TFrame", padding=(8, 8))
        left.pack(side="left", fill="both", expand=True)
        tk.Frame(body, width=1, bg=BORDER).pack(side="left", fill="y")

        cols = ("slot", "title", "theme", "size", "density", "sky", "music")
        self._tree = ttk.Treeview(left, columns=cols, show="headings", style="Campaign.Treeview", selectmode="browse")
        widths = {"slot": 58, "title": 160, "theme": 82, "size": 66, "density": 70, "sky": 52, "music": 78}
        for c in cols:
            self._tree.heading(c, text=c.upper())
            self._tree.column(c, width=widths[c], minwidth=44, anchor="w")
        sb = ttk.Scrollbar(left, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.pack(side="top", fill="both", expand=True)
        sb.place(in_=self._tree, relx=1.0, rely=0.0, relheight=1.0, anchor="ne")
        self._tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        lbtns = ttk.Frame(left, style="Panel.TFrame", padding=(0, 6, 0, 0))
        lbtns.pack(side="bottom", fill="x")
        ttk.Button(lbtns, text="Add Map", style="Dark.TButton", command=self._on_add_map).pack(side="left", padx=(0, 4))
        ttk.Button(lbtns, text="Remove Last", style="Dark.TButton", command=self._on_remove_last).pack(side="left", padx=4)
        ttk.Button(lbtns, text="Move Up", style="Dark.TButton", command=lambda: self._on_move_slot(-1)).pack(side="left", padx=4)
        ttk.Button(lbtns, text="Move Down", style="Dark.TButton", command=lambda: self._on_move_slot(1)).pack(side="left", padx=4)

        # Right slot editor
        right = ttk.Frame(body, style="Panel.TFrame", width=360, padding=(12, 8))
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        right.columnconfigure(1, weight=1)

        r = 0
        self._slot_heading_var = tk.StringVar(value="SLOT EDITOR")
        ttk.Label(right, textvariable=self._slot_heading_var, style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", pady=(0, 6))
        r += 1

        def _row_entry(label: str, var: tk.Variable) -> None:
            nonlocal r
            ttk.Label(right, text=label, style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=2, padx=(0, 6))
            e = ttk.Entry(right, textvariable=var)
            e.grid(row=r, column=1, sticky="ew", pady=2)
            e.bind("<KeyRelease>", lambda _e: self._save_selected_slot_from_form())
            r += 1

        def _row_combo(label: str, var: tk.Variable, vals: list[str]) -> None:
            nonlocal r
            ttk.Label(right, text=label, style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=2, padx=(0, 6))
            cb = ttk.Combobox(right, textvariable=var, values=vals, state="readonly", width=16)
            cb.grid(row=r, column=1, sticky="ew", pady=2)
            cb.bind("<<ComboboxSelected>>", lambda _e: self._save_selected_slot_from_form())
            r += 1

        music_list = list(DOOM1_MUSIC if self._base_cfg.game == "doom1" else DOOM2_MUSIC)
        _row_entry("Title", self._sl_title_var)
        _row_combo("Size", self._sl_size_var, list(MAP_SIZES))
        _row_combo("Theme", self._sl_theme_var, list_all_theme_names(include_mixed=True))
        _row_combo("Layout", self._sl_layout_var, list(LAYOUT_STYLES))
        _row_combo("Density", self._sl_density_var, list(MONSTER_DENSITIES))
        _row_combo("Tier", self._sl_tier_var, list(MONSTER_TIERS))
        _row_combo("Keys", self._sl_keys_var, ["0", "1", "2", "3"])
        _row_combo("Sky", self._sl_sky_var, list(UNIVERSAL_SKIES))
        _row_combo("Music", self._sl_music_var, music_list)

        ttk.Label(right, text="Par Time (s)", style="Field.TLabel").grid(row=r, column=0, sticky="w", pady=2, padx=(0, 6))
        par_sp = ttk.Spinbox(right, from_=0, to=3600, increment=15, textvariable=self._sl_par_var, width=8, command=self._save_selected_slot_from_form)
        par_sp.grid(row=r, column=1, sticky="w", pady=2)
        par_sp.bind("<Return>", lambda _e: self._save_selected_slot_from_form())
        r += 1

        chk_row = ttk.Frame(right, style="Panel.TFrame")
        chk_row.grid(row=r, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(chk_row, text="Allow Bosses", variable=self._sl_boss_var, style="Dark.TCheckbutton", command=self._save_selected_slot_from_form).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(chk_row, text="End Campaign Here", variable=self._sl_endgame_var, style="Dark.TCheckbutton", command=self._save_selected_slot_from_form).pack(side="left")
        r += 1

        ttk.Label(right, text="Map Intermission Text (optional)", style="Muted.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 2))
        r += 1
        self._sl_intertext = tk.Text(right, height=3, bg=BG_CARD, fg=FG_PRIMARY, insertbackground=FG_PRIMARY, relief="flat", wrap="word", font=(self._ui_font, 8))
        self._sl_intertext.grid(row=r, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self._sl_intertext.bind("<KeyRelease>", lambda _e: self._save_selected_slot_from_form())
        r += 1

        ttk.Label(right, text="CAMPAIGN FINALE TEXT", style="Section.TLabel").grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 2))
        r += 1
        self._finale_text = tk.Text(right, height=4, bg=BG_CARD, fg=FG_PRIMARY, insertbackground=FG_PRIMARY, relief="flat", wrap="word", font=(self._ui_font, 8))
        self._finale_text.grid(row=r, column=0, columnspan=2, sticky="ew")
        self._finale_text.insert("1.0", self._campaign.finale_text)

    # ------------------------------------------------------------------ Data Sync
    def _refresh_tree(self, select_idx: int = 0) -> None:
        for iid in self._tree.get_children():
            self._tree.delete(iid)
        for idx, sp in enumerate(self._campaign.slots):
            slot_lbl = self._base_cfg.map_slot_name(idx)
            self._tree.insert(
                "",
                tk.END,
                iid=str(idx),
                values=(
                    slot_lbl,
                    sp.title or slot_lbl,
                    sp.theme or self._base_cfg.theme,
                    sp.size or self._base_cfg.size,
                    sp.monster_density or self._base_cfg.monster_density,
                    sp.sky or "SKY1",
                    sp.music or "-",
                ),
            )
        if self._campaign.slots:
            clamped = max(0, min(len(self._campaign.slots) - 1, select_idx))
            self._tree.selection_set(str(clamped))
            self._tree.see(str(clamped))
            self._load_slot_into_form(clamped)

    def _on_tree_select(self, _evt: Any = None) -> None:
        sel = self._tree.selection()
        if not sel:
            return
        self._load_slot_into_form(int(sel[0]))

    def _load_slot_into_form(self, idx: int) -> None:
        if not (0 <= idx < len(self._campaign.slots)):
            return
        self._selected_idx = idx
        sp = self._campaign.slots[idx]
        self._loading_slot = True
        try:
            self._slot_heading_var.set(f"SLOT EDITOR — {self._base_cfg.map_slot_name(idx)}")
            self._sl_title_var.set(sp.title)
            self._sl_size_var.set(sp.size or self._base_cfg.size)
            self._sl_theme_var.set(sp.theme or self._base_cfg.theme)
            self._sl_layout_var.set(sp.layout or self._base_cfg.layout)
            self._sl_density_var.set(sp.monster_density or self._base_cfg.monster_density)
            self._sl_tier_var.set(sp.monster_tier or self._base_cfg.monster_tier)
            self._sl_keys_var.set(str(sp.key_count if sp.key_count is not None else self._base_cfg.key_count))
            self._sl_boss_var.set(bool(sp.allow_boss if sp.allow_boss is not None else self._base_cfg.allow_cyber_spider))
            self._sl_sky_var.set(sp.sky or "SKY1")
            default_mus = DOOM1_MUSIC[0] if self._base_cfg.game == "doom1" else DOOM2_MUSIC[0]
            self._sl_music_var.set(sp.music or default_mus)
            self._sl_par_var.set(sp.par_time or 150)
            self._sl_endgame_var.set(sp.end_game)
            self._sl_intertext.delete("1.0", tk.END)
            if sp.intertext:
                self._sl_intertext.insert("1.0", sp.intertext)
        finally:
            self._loading_slot = False

    def _save_selected_slot_from_form(self) -> None:
        if self._loading_slot or not (0 <= self._selected_idx < len(self._campaign.slots)):
            return
        sp = self._campaign.slots[self._selected_idx]
        sp.title = self._sl_title_var.get().strip()
        sp.size = self._sl_size_var.get()
        sp.theme = self._sl_theme_var.get()
        sp.layout = self._sl_layout_var.get()
        sp.monster_density = self._sl_density_var.get()
        sp.monster_tier = self._sl_tier_var.get()
        try:
            sp.key_count = int(self._sl_keys_var.get())
        except ValueError:
            pass
        sp.allow_boss = bool(self._sl_boss_var.get())
        sp.sky = self._sl_sky_var.get()
        sp.music = self._sl_music_var.get()
        try:
            sp.par_time = int(self._sl_par_var.get())
        except (ValueError, tk.TclError):
            pass
        sp.end_game = bool(self._sl_endgame_var.get())
        sp.intertext = self._sl_intertext.get("1.0", tk.END).strip()
        sp.normalize(self._base_cfg.game)

        slot_lbl = self._base_cfg.map_slot_name(self._selected_idx)
        self._tree.item(
            str(self._selected_idx),
            values=(slot_lbl, sp.title or slot_lbl, sp.theme, sp.size, sp.monster_density, sp.sky, sp.music),
        )

    def _sync_campaign_header(self) -> None:
        self._campaign.enabled = bool(self._enabled_var.get())
        self._campaign.campaign_name = self._name_var.get().strip() or "DoomForge Campaign"
        self._campaign.author = self._author_var.get().strip() or "DoomForge"
        self._campaign.arc = self._arc_var.get()
        self._campaign.intermission_flat = self._flat_var.get()
        self._campaign.emit_umapinfo = bool(self._emit_umap_var.get())
        self._campaign.emit_mapinfo = bool(self._emit_mapi_var.get())
        self._campaign.include_secret_maps = bool(self._include_secret_maps_var.get())
        self._campaign.finale_text = self._finale_text.get("1.0", tk.END).strip()

    # ------------------------------------------------------------------ Actions
    def _on_map_count_changed(self) -> None:
        max_m = 32 if self._base_cfg.game == "doom2" else 9
        try:
            new_n = max(1, min(max_m, int(self._count_var.get())))
        except (ValueError, tk.TclError):
            return
        self._count_var.set(new_n)
        self._map_count = new_n
        self._base_cfg.map_count = new_n
        if new_n > len(self._campaign.slots):
            extra = build_campaign_slots(self._base_cfg, arc=self._arc_var.get())
            for i in range(len(self._campaign.slots), new_n):
                sp = extra[i]
                sp.map_index = i
                self._campaign.slots.append(sp)
        elif new_n < len(self._campaign.slots):
            self._campaign.slots = self._campaign.slots[:new_n]
        for idx, s in enumerate(self._campaign.slots):
            s.map_index = idx
        self._refresh_tree(select_idx=min(self._selected_idx, new_n - 1))

    def _on_autofill_arc(self) -> None:
        self._on_map_count_changed()
        self._base_cfg.map_count = self._map_count
        self._campaign.arc = self._arc_var.get()
        self._campaign.slots = build_campaign_slots(self._base_cfg, arc=self._campaign.arc)
        self._refresh_tree(select_idx=0)
        self._status_var.set(f"Filled {self._map_count} map slots using '{self._campaign.arc}' arc.")

    def _on_add_map(self) -> None:
        max_m = 32 if self._base_cfg.game == "doom2" else 9
        if self._map_count >= max_m:
            return
        self._count_var.set(self._map_count + 1)
        self._on_map_count_changed()
        self._refresh_tree(select_idx=self._map_count - 1)

    def _on_remove_last(self) -> None:
        if self._map_count <= 1:
            return
        self._count_var.set(self._map_count - 1)
        self._on_map_count_changed()

    def _on_move_slot(self, delta: int) -> None:
        i = self._selected_idx
        j = i + delta
        if not (0 <= j < len(self._campaign.slots)):
            return
        self._campaign.slots[i], self._campaign.slots[j] = self._campaign.slots[j], self._campaign.slots[i]
        for idx, sp in enumerate(self._campaign.slots):
            sp.map_index = idx
        self._refresh_tree(select_idx=j)

    def _on_preview_lumps(self) -> None:
        self._save_selected_slot_from_form()
        self._sync_campaign_header()
        preview_cfg = self._base_cfg.copy()
        preview_cfg.map_count = self._map_count
        preview_cfg.campaign = self._campaign.copy()
        slot_plans = [sp.copy() for sp in preview_cfg.campaign.slots]
        _host_idx, bonus_plans = plan_secret_bonus_maps(preview_cfg, slot_plans)
        all_plans = list(slot_plans)
        dummies = [
            _DummyMap(preview_cfg.map_slot_name(i), sp.title)
            for i, sp in enumerate(slot_plans)
        ]
        for b_slot, b_plan in bonus_plans:
            all_plans.append(b_plan)
            dummies.append(_DummyMap(b_slot, b_plan.title))
        umap = generate_umapinfo(preview_cfg, dummies, all_plans)
        mapi = generate_mapinfo(preview_cfg, dummies, all_plans)

        win = tk.Toplevel(self)
        win.title("UMAPINFO / MAPINFO Preview")
        win.geometry("680x520")
        win.configure(bg=BG_ROOT)
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        for tab_name, content in (("UMAPINFO", umap), ("MAPINFO", mapi)):
            frm = ttk.Frame(nb, style="Panel.TFrame")
            nb.add(frm, text=tab_name)
            txt = tk.Text(frm, bg=BG_CARD, fg=FG_PRIMARY, relief="flat", font=(self._mono_font, 9))
            txt.pack(fill="both", expand=True, padx=6, pady=6)
            txt.insert("1.0", content)
            txt.configure(state="disabled")
        ttk.Button(win, text="Close", style="Dark.TButton", command=win.destroy).pack(pady=(0, 8))

    def _on_preview_midi(self) -> bytes:
        import os
        import shutil
        import subprocess
        import tempfile
        import threading
        from .packaging import generate_doom_midi, render_midi_preview_wav

        theme = (self._sl_theme_var.get() or self._base_cfg.theme or "techbase").lower()
        if any(k in theme for k in ("gothic", "castle", "fortress", "cathedral")):
            style = "gothic"
        elif any(k in theme for k in ("hell", "lava", "blood")):
            style = "thrash"
        elif any(k in theme for k in ("cave", "cavern", "crypt")):
            style = "ambient"
        else:
            style = "industrial"
        seed = int(self._base_cfg.seed) + max(0, int(self._selected_idx)) * 37
        midi_bytes = generate_doom_midi(seed=seed, style=style)
        wav_bytes = render_midi_preview_wav(midi_bytes, duration_sec=4.0)
        self._last_midi_preview_bytes = len(wav_bytes)

        player = shutil.which("aplay") or shutil.which("paplay") or shutil.which("afplay")
        if player:
            self._status_var.set(f"Playing {style} MIDI preview ({len(wav_bytes):,} bytes WAV) via {os.path.basename(player)}…")

            def _play_worker() -> None:
                tmp_path = ""
                try:
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        tf.write(wav_bytes)
                        tmp_path = tf.name
                    subprocess.run([player, tmp_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
                except Exception:
                    pass
                finally:
                    if tmp_path and os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass

            threading.Thread(target=_play_worker, daemon=True).start()
        else:
            self._status_var.set(f"Synthesized {style} MIDI preview ({len(wav_bytes):,} bytes WAV; no audio player found).")
        return wav_bytes

    def _on_apply_clicked(self) -> None:
        self._save_selected_slot_from_form()
        self._sync_campaign_header()
        self._campaign.enabled = True
        self._enabled_var.set(True)
        self._campaign.normalize(self._base_cfg.game, self._map_count)
        self.bundle_title_graphics = bool(self._bundle_gfx_var.get())
        self.bundle_skies = bool(self._bundle_skies_var.get())
        self.bundle_dehacked = bool(self._bundle_deh_var.get())
        self.bundle_music = bool(self._bundle_mus_var.get())
        if self._on_apply:
            self._on_apply(self._campaign.copy(), self._map_count)
        self._status_var.set(f"Applied campaign '{self._campaign.campaign_name}' ({self._map_count} maps).")
