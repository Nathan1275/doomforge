"""Batch Seed Browser dialog with background generation, Playability ranking, and 2D mini-preview."""

from __future__ import annotations

import gc
import queue
import random
import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable

from .config import MapConfig
from .diagnostics_dialog import GRADE_COLORS
from .generator import GeneratedWad, generate_wad
from .themes import get_theme
from .things_catalog import get_thing_def
from .tooltips import attach_tooltip
from .validator import ValidationReport, validate_wad

BG_ROOT = "#0f1116"
BG_PANEL = "#151821"
BG_CARD = "#1b202b"
BG_CANVAS = "#0b0d12"
BORDER = "#2a3140"
FG_PRIMARY = "#edf1f7"
FG_MUTED = "#909ab0"
GOLD = "#f2b84b"


def _eval_single_seed_worker(cfg_dict: dict[str, Any], seed: int) -> dict[str, Any]:
    """Top-level picklable worker evaluating a single seed against base_config dict."""
    cfg = MapConfig.from_dict(cfg_dict)
    cfg.seed = int(seed)
    cfg.map_count = 1
    cfg.variation_seed = 0
    cfg.room_overrides = {}
    cfg.edge_overrides = {}
    cfg.extra_map_overrides = {}
    cfg.campaign.enabled = False
    cfg.validate()

    gw = generate_wad(cfg)
    rep = validate_wad(gw.wad_bytes, game=cfg.game, map_format=cfg.map_format)
    md = gw.maps[0].map_data
    st = md.stats
    summ = (md.diagnostics or {}).get("summary") or {}
    mech_total = (
        (st.lifts + st.teleporters + st.traps + st.switch_bars + st.bridges + st.crushers)
        if st is not None
        else 0
    )
    return {
        "seed": int(seed),
        "ok": bool(rep.ok),
        "grade": str(summ.get("grade", "-")),
        "score": int(summ.get("score", 0)),
        "rooms": int(st.rooms) if st else len(md.rooms),
        "mon_med": int(st.monsters_medium) if st else 0,
        "mon_hard": int(st.monsters_hard) if st else 0,
        "ammo_ratio": float(summ.get("ammo_ratio_hard", 0.0)),
        "heal_1k": float(summ.get("heal_per_1k_hp", 0.0)),
        "mech_total": mech_total,
        "wad": gw,
        "report": rep,
    }


def evaluate_seed_candidates(
    base_config: MapConfig,
    seeds: list[int],
    *,
    workers: int | None = None,
    progress_cb: Callable[[int, int, dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict[str, Any]]:
    """Generate, validate, and rank candidate single-map seeds against base_config."""
    import os
    from concurrent.futures import ProcessPoolExecutor, as_completed

    results: list[dict[str, Any]] = []
    total = len(seeds)
    if total == 0:
        return results
    cfg_dict = base_config.to_dict()
    w_cnt = int(workers) if workers is not None else min(4, max(1, (os.cpu_count() or 1)))
    used_parallel = False

    if w_cnt > 1 and total >= 4:
        try:
            with ProcessPoolExecutor(max_workers=w_cnt) as ex:
                used_parallel = True
                futs = {ex.submit(_eval_single_seed_worker, cfg_dict, int(s)): int(s) for s in seeds}
                done = 0
                for fut in as_completed(futs):
                    if cancel_event is not None and cancel_event.is_set():
                        for rem in futs:
                            rem.cancel()
                        break
                    entry = fut.result()
                    done += 1
                    results.append(entry)
                    if progress_cb is not None:
                        progress_cb(done, total, entry)
        except Exception:
            if not used_parallel:
                results.clear()
            else:
                # If pool failed mid-run, fall back cleanly to sequential evaluation for full determinism
                results.clear()
                used_parallel = False

    if not used_parallel:
        for idx, seed in enumerate(seeds, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            entry = _eval_single_seed_worker(cfg_dict, int(seed))
            results.append(entry)
            if progress_cb is not None:
                progress_cb(idx, total, entry)

    results.sort(key=lambda r: (-int(r["ok"]), -r["score"], -r["mech_total"], r["seed"]))
    return results


class SeedBrowserDialog(tk.Toplevel):
    """Dark studio dialog for batch-rolling, ranking, previewing, and loading candidate seeds."""

    def __init__(
        self,
        parent: tk.Misc,
        base_config: MapConfig,
        *,
        on_select_seed: Callable[[int, GeneratedWad | None, ValidationReport | None], None] | None = None,
        auto_roll: bool = True,
        ui_font: str = "DejaVu Sans",
        mono_font: str = "DejaVu Sans Mono",
    ) -> None:
        super().__init__(parent)
        self.base_config = base_config.copy()
        self.on_select_seed = on_select_seed
        self.ui_font = ui_font
        self.mono_font = mono_font

        self._count_var = tk.StringVar(value="6")
        self._status_var = tk.StringVar(value="Ready")
        self._preview_meta_var = tk.StringVar(value="Select a candidate seed to inspect.")
        self._candidates: dict[str, dict[str, Any]] = {}
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cancel_event = threading.Event()
        self._poll_id: str | None = None
        self._rolling = False

        self.title("Batch Seed Browser")
        self.geometry("980x620")
        self.minsize(820, 520)
        self.configure(bg=BG_ROOT)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._configure_styles()
        self._build_ui()
        if auto_roll:
            self.after(60, self.roll_batch)

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.configure(
            "Seed.Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=FG_PRIMARY,
            bordercolor=BORDER,
            rowheight=24,
            font=(self.mono_font, 8),
        )
        style.map(
            "Seed.Treeview",
            background=[("selected", "#334155")],
            foreground=[("selected", "#ffffff")],
        )
        style.configure(
            "Seed.Treeview.Heading",
            background=BG_PANEL,
            foreground=GOLD,
            bordercolor=BORDER,
            relief="flat",
            padding=(4, 4),
            font=(self.ui_font, 8, "bold"),
        )
        style.map(
            "Seed.Treeview.Heading",
            background=[("active", BG_CARD)],
        )

    def _build_ui(self) -> None:
        # Footer packed FIRST so buttons never clip
        footer = tk.Frame(self, bg=BG_PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER)
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="Close", command=self._on_close).pack(side="right", padx=(6, 0))
        self._load_btn = ttk.Button(
            footer,
            text="Load Selected Seed",
            style="Accent.TButton",
            command=self._on_load_selected,
        )
        self._load_btn.pack(side="right")
        attach_tooltip(self._load_btn, "Open the highlighted candidate seed directly in the main studio viewport.", title="Load Selected Seed")
        tk.Label(
            footer,
            text="Tip: Double-click any seed row to load it straight into the studio.",
            bg=BG_PANEL,
            fg=FG_MUTED,
            font=(self.ui_font, 8),
        ).pack(side="left")

        # Top control bar
        top = tk.Frame(self, bg=BG_PANEL, padx=12, pady=8, highlightthickness=1, highlightbackground=BORDER)
        top.pack(side="top", fill="x")
        c_lbl = tk.Label(top, text="Candidates:", bg=BG_PANEL, fg=FG_MUTED, font=(self.ui_font, 8))
        c_lbl.pack(side="left", padx=(0, 6))
        cb = ttk.Combobox(top, textvariable=self._count_var, values=("6", "8", "12"), state="readonly", width=5)
        cb.pack(side="left", padx=(0, 10))
        attach_tooltip(c_lbl, "How many random seeds to generate and rank in this batch.", title="Candidate Count")
        attach_tooltip(cb, "How many random seeds to generate and rank in this batch.", title="Candidate Count")
        self._roll_btn = ttk.Button(top, text="Roll Batch", style="Accent.TButton", command=self.roll_batch)
        self._roll_btn.pack(side="left", padx=(0, 12))
        attach_tooltip(self._roll_btn, "Generate a fresh batch of candidate seeds and sort them by balance grade and mechanics.", title="Roll Batch")
        tk.Label(top, textvariable=self._status_var, bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8)).pack(side="left")

        # Main horizontal split
        body = tk.Frame(self, bg=BG_ROOT, padx=12, pady=10)
        body.pack(side="top", fill="both", expand=True)

        panes = tk.PanedWindow(body, orient="horizontal", bg=BG_ROOT, sashwidth=6, borderwidth=0)
        panes.pack(fill="both", expand=True)

        left = tk.Frame(panes, bg=BG_PANEL, padx=8, pady=8, highlightthickness=1, highlightbackground=BORDER)
        tk.Label(left, text="RANKED CANDIDATES", bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold")).pack(anchor="w", pady=(0, 4))
        cols = ("seed", "grade", "score", "rooms", "mon", "ammo", "heal", "mechs")
        self._tree = ttk.Treeview(left, columns=cols, show="headings", height=12, style="Seed.Treeview")
        for col, title, w, anc in (
            ("seed", "Seed", 102, "e"),
            ("grade", "Grade", 52, "center"),
            ("score", "Score", 54, "e"),
            ("rooms", "Rooms", 54, "center"),
            ("mon", "Mon M/H", 74, "center"),
            ("ammo", "Ammo×", 62, "e"),
            ("heal", "Heal/1k", 64, "e"),
            ("mechs", "Mechs", 54, "center"),
        ):
            self._tree.heading(col, text=title)
            self._tree.column(col, width=w, minwidth=w, anchor=anc, stretch=True)
        sc = ttk.Scrollbar(left, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=sc.set)
        sc.pack(side="right", fill="y")
        self._tree.pack(side="left", fill="both", expand=True)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._on_row_selected())
        self._tree.bind("<Double-1>", lambda _e: self._on_load_selected())
        panes.add(left, minsize=560)

        right = tk.Frame(panes, bg=BG_PANEL, padx=10, pady=8, width=300, highlightthickness=1, highlightbackground=BORDER)
        tk.Label(right, text="MINI PREVIEW", bg=BG_PANEL, fg=GOLD, font=(self.mono_font, 8, "bold")).pack(anchor="w", pady=(0, 6))
        self._preview_canvas = tk.Canvas(
            right,
            width=276,
            height=276,
            bg=BG_CANVAS,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self._preview_canvas.pack(anchor="center")
        attach_tooltip(self._preview_canvas, "Quick 2D preview of the currently selected candidate seed.", title="Mini Preview")
        self._grade_pill = tk.Label(
            right,
            text="Grade -",
            bg="#334155",
            fg="#ffffff",
            font=(self.mono_font, 9, "bold"),
            padx=10,
            pady=3,
        )
        self._grade_pill.pack(anchor="w", pady=(10, 6))
        tk.Label(
            right,
            textvariable=self._preview_meta_var,
            bg=BG_PANEL,
            fg=FG_PRIMARY,
            justify="left",
            wraplength=272,
            font=(self.mono_font, 8),
        ).pack(anchor="w", fill="x")
        panes.add(right, minsize=296)

    def populate_results(self, results: list[dict[str, Any]]) -> None:
        """Populate ranked candidate rows synchronously (also used by tests)."""
        for iid in self._tree.get_children():
            self._tree.delete(iid)
        self._candidates.clear()
        for entry in results:
            iid = self._tree.insert(
                "",
                "end",
                values=(
                    entry["seed"],
                    entry["grade"],
                    entry["score"],
                    entry["rooms"],
                    f"{entry['mon_med']}/{entry['mon_hard']}",
                    f"{entry['ammo_ratio']:.2f}x",
                    f"{entry['heal_1k']:.0f}",
                    entry["mech_total"],
                ),
            )
            self._candidates[iid] = entry
        children = self._tree.get_children()
        if children:
            self._tree.selection_set(children[0])
            self._tree.focus(children[0])
            self._on_row_selected()

    def roll_batch(self, seeds: list[int] | None = None) -> None:
        if self._rolling:
            return
        if seeds is None:
            try:
                count = max(2, min(16, int(self._count_var.get())))
            except ValueError:
                count = 6
            rng = random.SystemRandom()
            chosen_seeds = [rng.randint(1, 999_999) for _ in range(count)]
        else:
            chosen_seeds = [int(s) for s in seeds]

        self._cancel_event.clear()
        self._rolling = True
        self._roll_btn.configure(state="disabled")
        self._status_var.set(f"Rolling 0 / {len(chosen_seeds)}…")

        def worker() -> None:
            try:
                def on_prog(i: int, tot: int, _ent: dict[str, Any]) -> None:
                    self._queue.put(("progress", (i, tot)))

                ranked = evaluate_seed_candidates(
                    self.base_config,
                    chosen_seeds,
                    progress_cb=on_prog,
                    cancel_event=self._cancel_event,
                )
                self._queue.put(("done", ranked))
            except Exception as exc:
                self._queue.put(("error", str(exc)))

        gc.collect()
        threading.Thread(target=worker, daemon=True).start()
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:
                pass
        if not self.winfo_exists():
            return
        self._poll_id = self.after(50, self._poll_queue)

    def _poll_queue(self) -> None:
        self._poll_id = None
        if not self.winfo_exists():
            return
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "progress":
                    i, tot = payload
                    self._status_var.set(f"Rolling {i} / {tot}…")
                elif kind == "done":
                    self._rolling = False
                    self._roll_btn.configure(state="normal")
                    self.populate_results(payload)
                    self._status_var.set(f"Ranked {len(payload)} candidate seed(s)")
                    return
                elif kind == "error":
                    self._rolling = False
                    self._roll_btn.configure(state="normal")
                    self._status_var.set(f"Error: {payload}")
                    return
        except queue.Empty:
            pass
        if self._rolling:
            self._schedule_poll()

    def _on_row_selected(self) -> None:
        sel = self._tree.selection()
        if not sel:
            return
        entry = self._candidates.get(sel[0])
        if entry is None:
            return
        gw: GeneratedWad = entry["wad"]
        md = gw.maps[0].map_data
        grade = str(entry["grade"])
        self._grade_pill.configure(text=f"Grade {grade} ({entry['score']})", bg=GRADE_COLORS.get(grade, "#334155"))
        st = md.stats
        valid_txt = "VALID" if entry["ok"] else "INVALID"
        self._preview_meta_var.set(
            f"Seed: {entry['seed']}  •  {valid_txt}\n"
            f"Rooms: {entry['rooms']}  •  Sectors: {st.sectors if st else len(md.sectors)}\n"
            f"Monsters (M/H): {entry['mon_med']}/{entry['mon_hard']}\n"
            f"Ammo Ratio (H): {entry['ammo_ratio']:.2f}x\n"
            f"Heal / 1k HP: {entry['heal_1k']:.0f}\n"
            f"Mechanics: {entry['mech_total']}"
        )
        self._draw_mini_preview(md)

    def _draw_mini_preview(self, md: Any) -> None:
        c = self._preview_canvas
        c.delete("all")
        cw, ch = 276, 276
        min_x, min_y, max_x, max_y = md.bounds
        span_x = max(256, max_x - min_x)
        span_y = max(256, max_y - min_y)
        scale = min((cw - 24) / span_x, (ch - 24) / span_y)
        cx_w = (min_x + max_x) * 0.5
        cy_w = (min_y + max_y) * 0.5

        def pt(x: float, y: float) -> tuple[float, float]:
            return (cw * 0.5 + (x - cx_w) * scale, ch * 0.5 - (y - cy_w) * scale)

        room_metrics = (md.diagnostics or {}).get("room_metrics") or {}
        for rm in md.rooms:
            rm_m = room_metrics.get(rm.room_id)
            fill = str(rm_m["heat_color"]) if rm_m is not None else get_theme(rm.theme_name).preview_floor
            x0, y0 = pt(rm.x0, rm.y0)
            x1, y1 = pt(rm.x1, rm.y1)
            c.create_rectangle(x0, y1, x1, y0, fill=fill, outline="#cbd5e1", width=1)

        for ld in md.linedefs:
            if ld.back_side < 0:
                a, b = md.vertices[ld.v1], md.vertices[ld.v2]
                p0, p1 = pt(a.x, a.y), pt(b.x, b.y)
                c.create_line(p0[0], p0[1], p1[0], p1[1], fill="#cbd5e1", width=1)

        for th in md.things:
            td = get_thing_def(th.type_id)
            if th.type_id == 1:
                px, py = pt(th.x, th.y)
                c.create_oval(px - 3, py - 3, px + 3, py + 3, fill="#39ff14", outline="")
            elif td and td.category == "key":
                px, py = pt(th.x, th.y)
                c.create_rectangle(px - 3, py - 3, px + 3, py + 3, fill=td.color, outline="#ffffff")

        if md.exit_pos:
            ex, ey = pt(md.exit_pos[0], md.exit_pos[1])
            c.create_oval(ex - 4, ey - 4, ex + 4, ey + 4, fill="#ff4d4d", outline="#0b0d12")

    def _on_load_selected(self) -> None:
        sel = self._tree.selection()
        if not sel:
            return
        entry = self._candidates.get(sel[0])
        if entry is None:
            return
        cb = self.on_select_seed
        seed = int(entry["seed"])
        wad = entry["wad"]
        rep = entry["report"]
        self._on_close()
        if cb is not None:
            cb(seed, wad, rep)

    def _on_close(self) -> None:
        self._cancel_event.set()
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None
        if self.winfo_exists():
            self.destroy()
