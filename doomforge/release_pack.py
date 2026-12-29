"""Release packaging for DoomForge: idgames .txt sheet, dsda-doom screenshots & HTML5 showcase."""

from __future__ import annotations

import base64
import datetime
import html
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .diagnostics import analyze_map
from .fps_view import init_fps_camera, render_fps_png
from .iso_view import render_iso_png
from .generator import GeneratedWad
from .map_sheet import render_map_sheet_png
from .wad_assets import get_cached_wad_assets


def _find_iwad_for_game(game: str) -> Path | None:
    """Locate a compatible IWAD on disk (Freedoom or official Doom I/II)."""
    names = (
        ("doom2.wad", "DOOM2.WAD", "freedoom2.wad", "FREEDOOM2.WAD")
        if game == "doom2"
        else ("doom.wad", "DOOM.WAD", "freedoom1.wad", "FREEDOOM1.WAD")
    )
    roots = (
        Path("/usr/share/games/doom"),
        Path("/usr/share/doom"),
        Path.home() / ".local" / "share" / "doom",
        Path.home() / "doom",
    )
    for root in roots:
        for nm in names:
            cand = root / nm
            if cand.is_file():
                return cand
    return None


def generate_idgames_txt(
    gen_wad: GeneratedWad,
    *,
    author: str = "DoomForge User",
    description: str = "",
    wad_filename: str = "doomforge.wad",
) -> str:
    """Generate a classic idgames-archive-formatted release .txt file."""
    cfg = gen_wad.config
    title = (cfg.wad_title or "DoomForge WAD").strip()
    today = datetime.date.today().isoformat()
    game_label = "DOOM II" if cfg.game == "doom2" else "DOOM / Ultimate DOOM"
    fmt = (cfg.map_format or "vanilla").upper()
    port_note = {
        "VANILLA": "Limit-removing / Vanilla compatible (DSDA-Doom, PrBoom+, Woof, Crispy, GZDoom)",
        "BOOM": "Boom compatible (-complevel 9: DSDA-Doom, PrBoom+, Woof, GZDoom)",
        "MBF21": "MBF21 compatible (-complevel 21: DSDA-Doom, Woof, GZDoom)",
        "UDMF": "ZDoom / GZDoom UDMF (requires GZDoom or UDMF-capable port)",
    }.get(fmt, fmt)
    desc = description.strip() or (
        f"Procedural {len(gen_wad.maps)}-map {game_label} set generated with DoomForge "
        f"({cfg.theme} theme, {cfg.layout} layout, mutator: {cfg.mutator})."
    )
    lines = [
        "===========================================================================",
        "Archive Maintainer      : Generated locally by DoomForge",
        f"Title                   : {title}",
        f"Filename                : {wad_filename}",
        f"Release date            : {today}",
        f"Author                  : {author}",
        f"Game                    : {game_label}",
        f"Map Format              : {fmt}",
        f"Mutator                 : {cfg.mutator}",
        f"Game Mode               : {cfg.game_mode}",
        f"Reproducible Seed       : {cfg.seed}",
        f"Share Code              : {__import__('doomforge.config', fromlist=['encode_share_code']).encode_share_code(cfg)}",
        "",
        "Description             :",
        f"  {desc}",
        "",
        "* What is included *",
        f"New levels              : {len(gen_wad.maps)}",
        f"Title/Interpic/M_DOOM   : {'Yes' if cfg.bundle_title_graphics else 'No'}",
        f"Procedural Skies        : {'Yes' if cfg.bundle_skies else 'No'}",
        f"DeHackEd [STRINGS]      : {'Yes' if cfg.bundle_dehacked else 'No'}",
        f"Adaptive MIDI Music     : {'Yes' if cfg.bundle_music else 'No'}",
        "",
        "* Play Information *",
        f"Port / Compatibility    : {port_note}",
        "Difficulty Settings     : Yes (Easy / Medium / Hard)",
        f"Co-op / Deathmatch      : {'Yes' if cfg.include_coop_starts else 'No'} / {'Yes' if cfg.include_dm_starts else 'No'}",
        "",
        "* Map Roster *",
        "Slot   Title                         Rooms  Sec  Monsters (E/M/H)  Par     Grade",
        "-------------------------------------------------------------------------------",
    ]
    for gm in gen_wad.maps:
        md = gm.map_data
        st = md.stats
        diag = md.diagnostics or analyze_map(md)
        grade = f"{diag.get('grade', '?')} ({diag.get('score', 0)})"
        mtitle = (md.map_title or md.slot)[:28]
        emh = f"{st.monsters_easy}/{st.monsters_medium}/{st.monsters_hard}" if st else "0/0/0"
        par_s = f"{int(round(st.estimated_minutes * 60))}s" if st else "60s"
        lines.append(
            f"{md.slot:<6} {mtitle:<28}  {len(md.rooms):<5}  {(st.secrets if st else 0):<3}  {emh:<16}  {par_s:<6}  {grade}"
        )
    lines.extend([
        "",
        "* Construction *",
        "Base                    : New from scratch (procedural BSP/UDMF compilation)",
        "Editor(s) used          : DoomForge (pure-Python generator + studio)",
        f"CLI Reproduce           : doomforge --cli --game {cfg.game} --size {cfg.size} "
        f"--theme {cfg.theme} --layout {cfg.layout} --format {cfg.map_format} "
        f"--mutator {cfg.mutator} --seed {cfg.seed} -o {wad_filename}",
        "",
        "* Copyright / Permissions *",
        "Authors may use this generated WAD as a base for modification or distribution.",
        "===========================================================================",
        "",
    ])
    return "\n".join(lines)


def capture_dsda_screenshots(
    wad_path: str | Path,
    game: str,
    slots: list[str],
    out_dir: str | Path,
    *,
    map_format: str = "vanilla",
    max_maps: int = 4,
    wait_seconds: float = 1.6,
) -> dict[str, Path]:
    """Capture real in-engine dsda-doom screenshots under Xvfb + scrot if available.

    Returns `{slot: png_path}` and gracefully returns `{}` for UDMF or missing tools.
    """
    if map_format == "udmf":
        return {}
    dsda = shutil.which("dsda-doom") or ("/usr/games/dsda-doom" if Path("/usr/games/dsda-doom").is_file() else None)
    xvfb = shutil.which("xvfb-run")
    scrot = shutil.which("scrot")
    iwad = _find_iwad_for_game(game)
    if not (dsda and xvfb and scrot and iwad):
        return {}

    dest_dir = Path(out_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    captured: dict[str, Path] = {}
    wpath = str(Path(wad_path).resolve())

    for slot in slots[:max_maps]:
        su = slot.upper()
        if su.startswith("MAP") and su[3:].isdigit():
            warp = [str(int(su[3:]))]
        elif len(su) == 4 and su[0] == "E" and su[2] == "M":
            warp = [su[1], su[3]]
        else:
            continue
        shot_path = dest_dir / f"dsda_{su.lower()}.png"
        complevel = ["-complevel", "9"] if map_format == "boom" else (["-complevel", "21"] if map_format == "mbf21" else [])
        cl_str = " ".join(complevel)
        warp_str = " ".join(warp)
        script = (
            f'"{dsda}" -iwad "{iwad}" -file "{wpath}" {cl_str} -warp {warp_str} '
            f'-skill 3 -nosound -geom 640x400w -vidmode sw >/dev/null 2>&1 & '
            f'DPID=$!; sleep {wait_seconds:.2f}; '
            f'"{scrot}" -z "{shot_path}" >/dev/null 2>&1 || true; '
            f'kill $DPID >/dev/null 2>&1 || true; wait $DPID 2>/dev/null || true'
        )
        try:
            subprocess.run(
                [xvfb, "-a", "-s", "-screen 0 800x600x24", "bash", "-c", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
            if shot_path.is_file() and shot_path.stat().st_size > 2000:
                captured[su] = shot_path
        except Exception:
            continue
    return captured


def _b64_img(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def export_html_showcase(
    gen_wad: GeneratedWad,
    out_html_path: str | Path,
    *,
    author: str = "DoomForge User",
    description: str = "",
    include_engine_shots: bool = False,
    assets: Any = None,
) -> Path:
    """Export a self-contained dark Doom-themed HTML5 showcase gallery with base64 PNGs."""
    dest = Path(out_html_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cfg = gen_wad.config
    if assets is None:
        iwad = _find_iwad_for_game(cfg.game)
        if iwad is not None:
            try:
                assets = get_cached_wad_assets(str(iwad), cfg.game)
            except Exception:
                assets = None

    txt_release = generate_idgames_txt(
        gen_wad, author=author, description=description, wad_filename=dest.with_suffix(".wad").name
    )
    cards_html: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        engine_shots: dict[str, Path] = {}
        if include_engine_shots and gen_wad.wad_bytes:
            tmp_wad = tdir / "showcase.wad"
            tmp_wad.write_bytes(gen_wad.wad_bytes)
            engine_shots = capture_dsda_screenshots(
                tmp_wad,
                cfg.game,
                [gm.map_data.slot for gm in gen_wad.maps],
                tdir,
                map_format=cfg.map_format,
                max_maps=min(4, len(gen_wad.maps)),
            )

        for gm in gen_wad.maps:
            md = gm.map_data
            st = md.stats
            diag = md.diagnostics or analyze_map(md)
            sheet_p = tdir / f"{md.slot}_sheet.png"
            iso_p = tdir / f"{md.slot}_iso.png"
            fps_p = tdir / f"{md.slot}_fps.png"
            render_map_sheet_png(md, sheet_p)
            render_iso_png(md, iso_p, width=640, height=400, cutaway=True)
            cam = init_fps_camera(md)
            render_fps_png(md, cam, fps_p, width=480, height=300, assets=assets, textured=(assets is not None))

            shot_html = ""
            if md.slot.upper() in engine_shots:
                shot_html = (
                    f'<figure><img src="{_b64_img(engine_shots[md.slot.upper()])}" alt="{html.escape(md.slot)} dsda-doom"/>'
                    f'<figcaption>In-Engine (dsda-doom)</figcaption></figure>'
                )

            grade = diag.get("grade", "?")
            score = diag.get("score", 0)
            g_col = {"A": "#2f9e44", "B": "#1971c2", "C": "#e8590c", "D": "#c92a2a"}.get(grade, "#495057")
            summary = html.escape(st.summary_text() if st else md.slot)
            cards_html.append(
                f"""<section class="map-card">
  <div class="card-head">
    <div><h2>{html.escape(md.slot)} &mdash; {html.escape(md.map_title or md.slot)}</h2><p class="meta">{summary}</p></div>
    <span class="badge" style="background:{g_col}">Grade {html.escape(str(grade))} ({score})</span>
  </div>
  <div class="grid">
    <figure class="wide"><img src="{_b64_img(sheet_p)}" alt="{html.escape(md.slot)} sheet"/><figcaption>Blueprint + 3D Isometric Sheet</figcaption></figure>
    <figure><img src="{_b64_img(iso_p)}" alt="{html.escape(md.slot)} iso"/><figcaption>Isometric 3D Cutaway</figcaption></figure>
    <figure><img src="{_b64_img(fps_p)}" alt="{html.escape(md.slot)} fps"/><figcaption>First-Person 3D Preview</figcaption></figure>
    {shot_html}
  </div>
</section>"""
            )

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{html.escape(cfg.wad_title or 'DoomForge Showcase')}</title>
<style>
  body {{ background:#0d0f14; color:#e6ebf2; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; margin:0; padding:24px; }}
  header {{ border-bottom:2px solid #d94832; padding-bottom:14px; margin-bottom:24px; display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:12px; }}
  h1 {{ margin:0; color:#f2b84b; letter-spacing:1px; font-size:28px; }}
  .sub {{ color:#94a3b8; font-size:13px; margin-top:4px; }}
  .map-card {{ background:#161a23; border:1px solid #2c3342; border-radius:8px; padding:16px; margin-bottom:20px; }}
  .card-head {{ display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:12px; flex-wrap:wrap; }}
  .card-head h2 {{ margin:0; font-size:18px; color:#f8fafc; }}
  .meta {{ margin:4px 0 0; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:11px; color:#94a3b8; }}
  .badge {{ padding:4px 10px; border-radius:4px; font-weight:700; font-size:12px; color:#fff; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:12px; }}
  figure {{ margin:0; background:#0b0d12; border:1px solid #262c3a; border-radius:6px; overflow:hidden; }}
  figure.wide {{ grid-column:1 / -1; }}
  img {{ display:block; width:100%; height:auto; }}
  figcaption {{ padding:6px 10px; font-size:11px; color:#94a3b8; border-top:1px solid #1e2430; }}
  details {{ background:#12151d; border:1px solid #2c3342; border-radius:6px; padding:10px 14px; margin-top:20px; }}
  summary {{ cursor:pointer; color:#f2b84b; font-weight:600; }}
  pre {{ font-size:11px; line-height:1.45; overflow-x:auto; color:#cbd5e1; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>{html.escape(cfg.wad_title or 'DoomForge Showcase')}</h1>
    <div class="sub">{len(gen_wad.maps)} map(s) &bull; {html.escape(cfg.game.upper())} &bull; Format {html.escape(cfg.map_format.upper())} &bull; Mutator {html.escape(cfg.mutator)} &bull; Seed {cfg.seed}</div>
  </div>
  <div class="sub">Generated {time.strftime('%Y-%m-%d %H:%M')} by DoomForge</div>
</header>
{''.join(cards_html)}
<details>
  <summary>idgames Release Sheet (.txt)</summary>
  <pre>{html.escape(txt_release)}</pre>
</details>
</body>
</html>
"""
    dest.write_text(page, encoding="utf-8")
    return dest
