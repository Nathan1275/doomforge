"""Dark-themed Playability Diagnostics dialog with KPI strip, zone balance, hotspots, and jump navigation."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

from .map_data import MapData
from .tooltips import attach_tooltip

# Match main studio dark palette
BG_ROOT = "#0f1116"
BG_PANEL = "#151821"
BG_CARD = "#1b202b"
BORDER = "#2a3140"
FG_PRIMARY = "#edf1f7"
FG_MUTED = "#909ab0"
ACCENT = "#d64545"
GOLD = "#f2b84b"

GRADE_COLORS: dict[str, str] = {
    "A": "#1f8c4d",
    "B": "#2b8a3e",
    "C": "#c77700",
    "D": "#c92a2a",
}


class PlayabilityDiagnosticsDialog(tk.Toplevel):
    """Modal/floating playability diagnostics inspector with click-to-jump hotspot support."""

    def __init__(
        self,
        parent: tk.Misc,
        map_data: MapData,
        *,
        on_jump: Callable[[str, Any], None] | None = None,
        on_autofix: Callable[[], None] | None = None,
        ui_font: str = "DejaVu Sans",
        mono_font: str = "DejaVu Sans Mono",
    ) -> None:
        super().__init__(parent)
        self.map_data = map_data
        self.on_jump = on_jump
        self.on_autofix = on_autofix
        self.ui_font = ui_font
        self.mono_font = mono_font
        self._jump_targets: dict[str, tuple[str, Any]] = {}
        self._autofix_btn: ttk.Button | None = None

        title_slot = map_data.map_title or map_data.slot
        self.title(f"Playability Diagnostics — {title_slot}")
        self.geometry("980x640")
        self.minsize(820, 520)
        self.configure(bg=BG_ROOT)

        self._configure_styles()
        self._build_ui()
        self._populate()

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.configure(
            "Diag.Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            rowheight=24,
            font=(self.mono_font, 8),
        )
        style.map(
            "Diag.Treeview",
            background=[("selected", "#334155")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Diag.Treeview.Heading",
            background=BG_PANEL,
            foreground=GOLD,
            bordercolor=BORDER,
            relief="flat",
            padding=(4, 4),
            font=(self.ui_font, 8, "bold"),
        )
        style.map(
            "Diag.Treeview.Heading",
            background=[("active", BG_CARD)],
        )

    def _build_ui(self) -> None:
        # Footer packed FIRST with side="bottom" so buttons never clip!
        footer = tk.Frame(self, bg=BG_PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
        footer.pack(side="bottom", fill="x")

        ttk.Button(footer, text="Close", command=self.destroy).pack(side="right", padx=(6, 0))
        self._jump_btn = ttk.Button(
            footer,
            text="Jump to Selection",
            style="Accent.TButton",
            command=self._on_jump_clicked,
        )
        self._jump_btn.pack(side="right", padx=(6, 0))
        attach_tooltip(self._jump_btn, "Center the viewport and select the highlighted hotspot room or chokepoint.", title="Jump to Selection")
        if self.on_autofix is not None:
            self._autofix_btn = ttk.Button(
                footer,
                text="Auto-Fix Balance",
                style="Header.TButton",
                command=self._on_autofix_clicked,
            )
            self._autofix_btn.pack(side="right")
            attach_tooltip(self._autofix_btn, "Tune passage width, ammo, or health settings automatically to improve playability grade.", title="Auto-Fix Balance")
        tk.Label(
            footer,
            text="Tip: Double-click any hotspot or chokepoint row to focus it in the viewport.",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self.ui_font, 8),
        ).pack(side="left")

        # Body container
        body = tk.Frame(self, bg=BG_ROOT, padx=12, pady=10)
        body.pack(side="top", fill="both", expand=True)

        # KPI Strip
        kpi_frame = tk.Frame(body, bg=BG_PANEL, padx=10, pady=8, highlightthickness=1, highlightbackground=BORDER)
        kpi_frame.pack(side="top", fill="x", pady=(0, 10))

        self._grade_lbl = tk.Label(
            kpi_frame,
            text="Grade -",
            bg="#334155",
            fg="#ffffff",
            font=(self.mono_font, 11, "bold"),
            padx=12,
            pady=6,
        )
        self._grade_lbl.pack(side="left", padx=(0, 12))
        attach_tooltip(self._grade_lbl, "Overall balance grade (A = ideal, D = needs tuning) across ammo, healing, and chokepoints.", title="Playability Grade")

        self._kpi_vars: dict[str, tk.StringVar] = {}
        kpis = (
            ("ammo", "Ammo Ratio (M/H)", "Total ammo damage divided by Medium/Hard monster HP."),
            ("heal", "Heal / 1k HP", "Total health & healing pickup value per 1,000 Hard monster HP."),
            ("density", "Avg HP Density", "Average monster HP pressure per room area."),
            ("sight", "Max Sightline", "Longest unobstructed visual sightline in Doom units."),
            ("chokes", "Chokepoints", "Narrow, locked, or high-pressure passage bottlenecks detected."),
        )
        for key, label, tip_desc in kpis:
            card = tk.Frame(kpi_frame, bg=BG_CARD, padx=10, pady=4, highlightthickness=1, highlightbackground=BORDER)
            card.pack(side="left", fill="x", expand=True, padx=3)
            tk.Label(card, text=label, bg=BG_CARD, fg=FG_MUTED, font=(self.ui_font, 7)).pack(anchor="w")
            v = tk.StringVar(value="-")
            self._kpi_vars[key] = v
            tk.Label(card, textvariable=v, bg=BG_CARD, fg=FG_PRIMARY, font=(self.mono_font, 10, "bold")).pack(anchor="w")
            attach_tooltip(card, tip_desc, title=label)

        # Middle split (Per-Zone Balance left, Hotspots & Chokepoints right)
        mid = tk.PanedWindow(body, orient="horizontal", bg=BG_ROOT, sashwidth=6, borderwidth=0)
        mid.pack(side="top", fill="both", expand=True, pady=(0, 10))

        left_box = tk.Frame(mid, bg=BG_PANEL, padx=8, pady=8, highlightthickness=1, highlightbackground=BORDER)
        tk.Label(left_box, text="PER-ZONE BALANCE", bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold")).pack(anchor="w", pady=(0, 4))
        zone_cols = ("zone", "rooms", "monsters", "hp", "ammo", "heal")
        self._zone_tree = ttk.Treeview(left_box, columns=zone_cols, show="headings", height=10, style="Diag.Treeview")
        for col, title, w, anc in (
            ("zone", "Zone", 48, "center"),
            ("rooms", "Rooms", 56, "center"),
            ("monsters", "Mon M/H", 78, "center"),
            ("hp", "HP (H)", 68, "e"),
            ("ammo", "Ammo×", 64, "e"),
            ("heal", "Heal/1k", 68, "e"),
        ):
            self._zone_tree.heading(col, text=title)
            self._zone_tree.column(col, width=w, minwidth=w, anchor=anc, stretch=True)
        z_scroll = ttk.Scrollbar(left_box, orient="vertical", command=self._zone_tree.yview)
        self._zone_tree.configure(yscrollcommand=z_scroll.set)
        z_scroll.pack(side="right", fill="y")
        self._zone_tree.pack(side="left", fill="both", expand=True)
        mid.add(left_box, minsize=400)

        right_box = tk.Frame(mid, bg=BG_PANEL, padx=8, pady=8, highlightthickness=1, highlightbackground=BORDER)
        tk.Label(right_box, text="HOTSPOTS & CHOKEPOINTS", bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold")).pack(anchor="w", pady=(0, 4))
        hs_cols = ("type", "target", "metric", "detail")
        self._hs_tree = ttk.Treeview(right_box, columns=hs_cols, show="headings", height=10, style="Diag.Treeview")
        for col, title, w, anc in (
            ("type", "Type", 96, "w"),
            ("target", "Target", 118, "w"),
            ("metric", "Metric", 80, "e"),
            ("detail", "Detail", 180, "w"),
        ):
            self._hs_tree.heading(col, text=title)
            self._hs_tree.column(col, width=w, minwidth=w, anchor=anc, stretch=True)
        h_scroll = ttk.Scrollbar(right_box, orient="vertical", command=self._hs_tree.yview)
        self._hs_tree.configure(yscrollcommand=h_scroll.set)
        h_scroll.pack(side="right", fill="y")
        self._hs_tree.pack(side="left", fill="both", expand=True)
        self._hs_tree.bind("<Double-1>", lambda _e: self._on_jump_clicked())
        mid.add(right_box, minsize=490)

        # Alerts & Recommendations
        alert_box = tk.Frame(body, bg=BG_PANEL, padx=8, pady=8, highlightthickness=1, highlightbackground=BORDER)
        alert_box.pack(side="top", fill="x")
        tk.Label(alert_box, text="ALERTS & RECOMMENDATIONS", bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold")).pack(anchor="w", pady=(0, 4))
        self._alerts_text = tk.Text(
            alert_box,
            height=6,
            wrap="word",
            bg=BG_CARD,
            fg=FG_PRIMARY,
            insertbackground=FG_PRIMARY,
            relief="flat",
            borderwidth=0,
            font=(self.ui_font, 8),
            padx=8,
            pady=6,
        )
        self._alerts_text.pack(fill="x")
        self._alerts_text.tag_configure("warn", foreground="#ff8787")
        self._alerts_text.tag_configure("info", foreground="#ffd43b")
        self._alerts_text.tag_configure("ok", foreground="#69db7c")

    def _populate(self) -> None:
        diag = self.map_data.diagnostics or {}
        summary = diag.get("summary", {})
        grade = str(summary.get("grade", "-"))
        self._grade_lbl.configure(text=f"Grade {grade}", bg=GRADE_COLORS.get(grade, "#334155"))

        self._kpi_vars["ammo"].set(f"{summary.get('ammo_ratio_med', 0.0):.2f} / {summary.get('ammo_ratio_hard', 0.0):.2f}x")
        self._kpi_vars["heal"].set(f"{summary.get('heal_per_1k_hp', 0.0):.0f}")
        self._kpi_vars["density"].set(f"{summary.get('avg_hp_density', 0.0):.0f} HP/k")
        self._kpi_vars["sight"].set(f"{summary.get('max_sightline', 0)}u")
        self._kpi_vars["chokes"].set(str(summary.get("chokepoint_count", 0)))

        for zs in diag.get("zone_summaries", ()):
            self._zone_tree.insert(
                "",
                "end",
                values=(
                    f"Z{zs['zone']}",
                    zs["rooms"],
                    f"{zs['monster_count_med']}/{zs['monster_count_hard']}",
                    zs["monster_hp_hard"],
                    f"{zs['ammo_ratio_hard']:.2f}x",
                    f"{zs['heal_per_1k_hp']:.0f}",
                ),
            )

        self._jump_targets.clear()
        room_metrics = list((diag.get("room_metrics") or {}).values())
        room_metrics.sort(key=lambda m: (-m["hp_density"], -m["monster_hp_hard"]))
        for m in room_metrics[:6]:
            if m["monster_hp_hard"] <= 0:
                continue
            iid = self._hs_tree.insert(
                "",
                "end",
                values=(
                    "Hotspot",
                    m["name"],
                    f"{m['hp_density']:.0f} HP/k",
                    f"{m['monster_count_hard']} Hard ({m['monster_hp_hard']} HP)",
                ),
            )
            self._jump_targets[iid] = ("room", m["room_id"])

        for cp in diag.get("chokepoints", ()):
            iid = self._hs_tree.insert(
                "",
                "end",
                values=(
                    f"Choke ({cp['severity'].upper()})",
                    f"#{cp['room_a']} ↔ #{cp['room_b']}",
                    cp["severity"].title(),
                    cp["reason"],
                ),
            )
            self._jump_targets[iid] = ("corridor", cp["edge_key"])

        alerts = summary.get("alerts") or []
        self._alerts_text.configure(state="normal")
        self._alerts_text.delete("1.0", "end")
        if not alerts:
            self._alerts_text.insert("end", "No playability issues detected — balanced progression and pacing.\n", "ok")
        else:
            for al in alerts:
                sev = al.get("severity", "info")
                prefix = "WARN: " if sev == "warn" else "INFO: "
                self._alerts_text.insert("end", prefix + str(al.get("message", "")) + "\n", sev)
        self._alerts_text.configure(state="disabled")
        if self._autofix_btn is not None:
            needs_fix = (grade != "A") or bool(alerts)
            self._autofix_btn.configure(state="normal" if needs_fix else "disabled")

    def _on_autofix_clicked(self) -> None:
        cb = self.on_autofix
        self.destroy()
        if cb is not None:
            cb()

    def _on_jump_clicked(self) -> None:
        sel = self._hs_tree.selection()
        if not sel or self.on_jump is None:
            return
        target = self._jump_targets.get(sel[0])
        if target is not None:
            self.on_jump(target[0], target[1])
