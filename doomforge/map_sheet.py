"""Combined high-resolution Map Sheet PNG poster exporter (2D + Iso 3D + Diagnostics)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .diagnostics_dialog import GRADE_COLORS
from .iso_view import render_iso_png, sample_quad_bezier
from .map_data import ML_TWO_SIDED, MapData, RoomMeta
from .themes import get_theme
from .things_catalog import get_thing_def


def _load_font(path_candidates: tuple[str, ...], size: int) -> Any:
    from PIL import ImageFont

    for fp in path_candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _room_color_for_sheet(rm: RoomMeta, map_data: MapData, heatmap_mode: str) -> str:
    hm = heatmap_mode.lower()
    if hm in ("combat", "resources"):
        rm_m = (map_data.diagnostics or {}).get("room_metrics", {}).get(rm.room_id)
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
    if rm.role == "start":
        return "#244732"
    if rm.role == "exit":
        return "#592222"
    return t.preview_floor


def _poly_color_for_sheet(
    poly: dict[str, Any],
    rooms_by_id: dict[int, RoomMeta],
    map_data: MapData,
    heatmap_mode: str,
) -> str:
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
        from .iso_view import _shade_hex
        return _shade_hex(t.preview_floor, 1.18)
    rm = rooms_by_id.get(int(poly.get("room_id", -1)))
    if rm is not None:
        return _room_color_for_sheet(rm, map_data, heatmap_mode)
    return t.preview_floor


def _draw_2d_panel(
    panel_w: int,
    panel_h: int,
    md: MapData,
    *,
    heatmap_mode: str,
    show_flow: bool,
    font_small: Any,
) -> Any:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (panel_w, panel_h), (11, 13, 18))
    draw = ImageDraw.Draw(img)

    min_x, min_y, max_x, max_y = md.bounds
    span_x = max(256, max_x - min_x)
    span_y = max(256, max_y - min_y)
    scale = min((panel_w - 64) / span_x, (panel_h - 64) / span_y)
    cx_w = (min_x + max_x) * 0.5
    cy_w = (min_y + max_y) * 0.5

    def pt(x: float, y: float) -> tuple[float, float]:
        return (panel_w * 0.5 + (x - cx_w) * scale, panel_h * 0.5 - (y - cy_w) * scale)

    # Subtle background grid
    step = 256 if scale < 0.14 else 128
    gx0 = (int(min_x) // step - 1) * step
    gx1 = (int(max_x) // step + 2) * step
    gy0 = (int(min_y) // step - 1) * step
    gy1 = (int(max_y) // step + 2) * step
    for gx in range(gx0, gx1, step):
        p0, p1 = pt(gx, gy0), pt(gx, gy1)
        draw.line([p0, p1], fill="#141924", width=1)
    for gy in range(gy0, gy1, step):
        p0, p1 = pt(gx0, gy), pt(gx1, gy)
        draw.line([p0, p1], fill="#141924", width=1)

    rooms_by_id = {rm.room_id: rm for rm in md.rooms}
    if md.iso_polys:
        for poly in md.iso_polys:
            fill_col = _poly_color_for_sheet(poly, rooms_by_id, md, heatmap_mode)
            scr = [pt(p[0], p[1]) for p in poly["pts"]]
            if len(scr) >= 3:
                draw.polygon(scr, fill=fill_col)
    else:
        for rm in md.rooms:
            fill_col = _room_color_for_sheet(rm, md, heatmap_mode)
            x0, y0 = pt(rm.x0, rm.y0)
            x1, y1 = pt(rm.x1, rm.y1)
            draw.rectangle([x0, y1, x1, y0], fill=fill_col)
            for rx0, ry0, rx1, ry1 in rm.cutout_rects:
                cx0, cy0 = pt(rx0, ry0)
                cx1, cy1 = pt(rx1, ry1)
                draw.rectangle([cx0, cy1, cx1, cy0], fill="#0b0d12")

    for ld in md.linedefs:
        f_role = md.sectors[md.sidedefs[ld.front_side].sector_id].role
        if ld.back_side < 0:
            if f_role in ("boom_control", "udmf_control"):
                continue
        else:
            b_role = md.sectors[md.sidedefs[ld.back_side].sector_id].role
            if f_role in ("boom_control", "udmf_control") and b_role in ("boom_control", "udmf_control"):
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

    def _draw_dashed_poly(pts_seq: list[tuple[float, float]], fill_col: str, width_px: int = 2) -> None:
        for i in range(len(pts_seq) - 1):
            if i % 2 == 0:
                draw.line([pts_seq[i], pts_seq[i + 1]], fill=fill_col, width=width_px)

    def _draw_dashed_rect(x0: float, y0: float, x1: float, y1: float, fill_col: str, dash_px: int = 8) -> None:
        for sx, sy, ex, ey in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
            length = max(1.0, ((ex - sx) ** 2 + (ey - sy) ** 2) ** 0.5)
            n_seg = max(2, int(length / dash_px))
            for i in range(0, n_seg, 2):
                t0 = i / n_seg
                t1 = min(1.0, (i + 1) / n_seg)
                draw.line(
                    [(sx + (ex - sx) * t0, sy + (ey - sy) * t0), (sx + (ex - sx) * t1, sy + (ey - sy) * t1)],
                    fill=fill_col,
                    width=2,
                )

    sat_ids = set(getattr(md, "satellite_room_ids", ()) or ())
    if sat_ids:
        sat_rooms = [rm for rm in md.rooms if rm.room_id in sat_ids]
        if sat_rooms:
            sx0, sy1 = pt(min(r.x0 for r in sat_rooms) - 28, max(r.y1 for r in sat_rooms) + 28)
            sx1, sy0 = pt(max(r.x1 for r in sat_rooms) + 28, min(r.y0 for r in sat_rooms) - 28)
            _draw_dashed_rect(sx0, sy1, sx1, sy0, "#00f5d4", dash_px=9)
            draw.rectangle([sx0, max(4, sy1 - 15), sx0 + 98, max(18, sy1 - 1)], fill="#0b2326", outline="#00f5d4")
            draw.text((sx0 + 5, max(5, sy1 - 14)), "SATELLITE WING", fill="#00f5d4", font=font_small)

    for tp in md.teleporter_links:
        p0, p1 = pt(*tp["src"]), pt(*tp["dst"])
        is_sat = bool(tp.get("satellite_link"))
        col = "#00f5d4" if is_sat else "#00e5ff"
        curve = sample_quad_bezier(p0, p1, steps=16, lift=0.22)
        _draw_dashed_poly(curve, col, width_px=3 if is_sat else 2)
        if is_sat:
            mx, my = curve[len(curve) // 2]
            draw.rectangle([mx - 28, my - 8, mx + 28, my + 8], fill="#0b2326", outline="#00f5d4")
            draw.text((mx - 23, my - 6), "TP WING", fill="#00f5d4", font=font_small)
    for sb in md.switch_bar_links:
        draw.line([pt(*sb["switch_pos"]), pt(*sb["bar_pos"])], fill="#f72585", width=2)
    msw_tags = {
        sw.get("tag")
        for mpz in (getattr(md, "multi_switch_puzzles", ()) or ())
        for sw in mpz.get("switches", ())
        if sw.get("tag") is not None
    }
    for rsw in getattr(md, "remote_switch_links", ()) or ():
        if rsw.get("tag") in msw_tags:
            continue
        curve = sample_quad_bezier(pt(*rsw["switch_pos"]), pt(*rsw["vault_pos"]), steps=28, lift=0.14)
        _draw_dashed_poly(curve, "#ffd43b", width_px=2)
    for mpz in getattr(md, "multi_switch_puzzles", ()) or ():
        vp = pt(*mpz["vault_pos"])
        draw.rectangle([vp[0] - 14, vp[1] - 7, vp[0] + 14, vp[1] + 7], fill="#0b2230", outline="#38d9a9")
        draw.text((vp[0] - 11, vp[1] - 5), "LOCK", fill="#38d9a9", font=font_small)
        for sw in mpz.get("switches", ()):
            sp = pt(*sw["pos"])
            curve = sample_quad_bezier(sp, vp, steps=28, lift=0.14)
            _draw_dashed_poly(curve, "#38d9a9", width_px=2)
            draw.ellipse([sp[0] - 8, sp[1] - 8, sp[0] + 8, sp[1] + 8], fill="#38d9a9", outline="#0b0d12")
            draw.text((sp[0] - 4, sp[1] - 5), str(sw["step"]), fill="#0b0d12", font=font_small)
    for dm in getattr(md, "dropoff_markers", ()) or ():
        fp, tp = pt(*dm["from_pos"]), pt(*dm["to_pos"])
        draw.line([fp, tp], fill="#ff922b", width=3)
        mx, my = (fp[0] + tp[0]) * 0.5, (fp[1] + tp[1]) * 0.5
        draw.rectangle([mx - 15, my - 7, mx + 15, my + 7], fill="#2b1908", outline="#ff922b")
        draw.text((mx - 12, my - 5), "DROP", fill="#ffd8a8", font=font_small)
    for f3d in getattr(md, "udmf_3d_floors", ()) or ():
        is_water = bool(f3d.get("is_water") or int(f3d.get("floor_type", 1)) == 2)
        for rx0, ry0, rx1, ry1 in f3d.get("rects", ()):
            a, b = pt(rx0, ry0), pt(rx1, ry1)
            x_min, y_min, x_max, y_max = min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])
            if is_water:
                draw.rectangle([x_min, y_min, x_max, y_max], outline="#38bdf8", width=2)
                mx, my = (x_min + x_max) * 0.5, (y_min + y_max) * 0.5
                draw.rectangle([mx - 26, my - 7, mx + 26, my + 7], fill="#071626", outline="#38bdf8")
                draw.text((mx - 22, my - 5), "WATER 3D", fill="#bae6fd", font=font_small)
            else:
                draw.rectangle([x_min, y_min, x_max, y_max], outline="#4ecdc4", width=2)
    for tr in md.trap_markers:
        draw.line([pt(*tr["trigger_pos"]), pt(*tr["closet_pos"])], fill="#ff6b35", width=2)
    for tw in getattr(md, "teleport_wave_links", ()) or ():
        t_pos = tw.get("trigger_pos")
        d_pos = tw.get("dest_pos")
        if t_pos and d_pos:
            curve = sample_quad_bezier(pt(*t_pos), pt(*d_pos), steps=20, lift=0.20)
            _draw_dashed_poly(curve, "#c084fc", width_px=2)
    for br in md.bridge_links:
        draw.line([pt(*br["switch_pos"]), pt(*br["bridge_pos"])], fill="#2a9d8f", width=2)
    for cr in md.crusher_markers:
        cx_p, cy_p = pt(cr["x"], cr["y"])
        draw.rectangle([cx_p - 5, cy_p - 5, cx_p + 5, cy_p + 5], fill="#e63946", outline="#0b0d12")

    bx0, by0, bx1, by1 = md.bounds
    for th in md.things:
        if not (bx0 <= th.x <= bx1 and by0 <= th.y <= by1):
            continue
        tdef = get_thing_def(th.type_id)
        px, py = pt(th.x, th.y)
        r = max(2.2, min(6.0, (tdef.radius if tdef else 16) * scale * 0.55))
        if th.type_id == 1:
            draw.ellipse([px - 6, py - 6, px + 6, py + 6], fill="#39ff14", outline="#0b0d12")
        elif tdef and tdef.category == "key":
            d = 6
            draw.polygon([(px, py - d), (px + d, py), (px, py + d), (px - d, py)], fill=tdef.color, outline="#ffffff")
        elif tdef and tdef.category in ("monster", "weapon"):
            draw.ellipse([px - r, py - r, px + r, py + r], fill=tdef.color)

    if show_flow and md.progression_flow:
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
            draw.text((mx - 4, my - 6), str(ms["order"]), fill="#0b0d12" if ms["kind"] == "key_yellow" else "#ffffff", font=font_small)

    if md.exit_pos:
        ex, ey = pt(md.exit_pos[0], md.exit_pos[1])
        draw.text((ex - 14, ey - 18), "EXIT", fill="#ff6b6b", font=font_small)
    if getattr(md, "secret_exit_pos", None):
        sx, sy = pt(md.secret_exit_pos[0], md.secret_exit_pos[1])
        draw.rectangle([sx - 28, sy - 16, sx + 28, sy - 1], fill="#2b1238", outline="#be4bdb")
        draw.text((sx - 24, sy - 14), "SEC EXIT", fill="#f3d9fa", font=font_small)

    # Compact corner legend
    legend = [
        ("#39ff14", "Start"),
        ("#ff4d4d", "Exit"),
        ("#be4bdb", "Sec Exit"),
        ("#2ec4b6", "Lift"),
        ("#00f5d4", "TP Wing"),
        ("#ff6b35", "Trap"),
        ("#f72585", "Bar"),
        ("#ffd43b", "Rem Switch"),
        ("#2a9d8f", "Bridge"),
        ("#e63946", "Crusher"),
    ]
    if getattr(md, "teleport_wave_links", None):
        legend.append(("#c084fc", "TP Wave"))
    bw = 108
    bh = 12 + len(legend) * 16 + (24 if heatmap_mode in ("combat", "resources") else 0)
    lx0, ly0 = 12, panel_h - bh - 12
    draw.rectangle([lx0, ly0, lx0 + bw, ly0 + bh], fill="#131720", outline="#2a3140", width=1)
    for idx, (col, lbl) in enumerate(legend):
        ry = ly0 + 10 + idx * 16
        draw.rectangle([lx0 + 8, ry - 4, lx0 + 17, ry + 4], fill=col, outline="#0b0d12")
        draw.text((lx0 + 23, ry - 6), lbl, fill="#edf1f7", font=font_small)
    if heatmap_mode in ("combat", "resources"):
        ramp_y = ly0 + 10 + len(legend) * 16
        cols = (
            ["#202a38", "#2d5a7b", "#d98a1e", "#e03131"]
            if heatmap_mode == "combat"
            else ["#1c2430", "#1e6073", "#20a87b", "#40d97b"]
        )
        sw = (bw - 16) / len(cols)
        for i, rc in enumerate(cols):
            draw.rectangle([lx0 + 8 + i * sw, ramp_y, lx0 + 8 + (i + 1) * sw, ramp_y + 7], fill=rc)
        draw.text((lx0 + 8, ramp_y + 9), f"{heatmap_mode.title()} Heat", fill="#909ab0", font=font_small)

    return img


def render_map_sheet_png(
    map_data: MapData,
    path: str | Path,
    *,
    heatmap_mode: str = "off",
    angle_deg: float = 35.0,
    cutaway: bool = True,
    show_flow: bool = False,
    width: int = 1920,
    height: int = 1080,
) -> Path:
    """Export a combined 2D Blueprint + Iso 3D Cutaway + Diagnostics poster PNG."""
    from PIL import Image, ImageDraw

    sans_bold = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
    )
    sans = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    )
    mono_bold = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "DejaVuSansMono-Bold.ttf",
    )
    mono = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "DejaVuSansMono.ttf",
    )

    f_title = _load_font(sans_bold, 28)
    f_sub = _load_font(mono, 15)
    f_hdr = _load_font(mono_bold, 14)
    f_kpi_lbl = _load_font(sans, 12)
    f_kpi_val = _load_font(mono_bold, 16)
    f_badge = _load_font(mono_bold, 18)
    f_small = _load_font(mono, 11)

    canvas = Image.new("RGB", (width, height), (11, 13, 18))
    draw = ImageDraw.Draw(canvas)

    st = map_data.stats
    diag = map_data.diagnostics or {}
    summary = diag.get("summary") or {}
    grade = str(summary.get("grade", "-"))
    grade_col = GRADE_COLORS.get(grade, "#334155")

    # 1. Header Banner
    draw.rectangle([16, 16, width - 16, 96], fill="#151821", outline="#2a3140", width=2)
    title = map_data.map_title or map_data.slot
    draw.text((34, 24), f"DOOMFORGE  •  {title}", fill="#f2b84b", font=f_title)
    mode_suffix = f"  •  {map_data.game_mode.upper()}" if getattr(map_data, "game_mode", "singleplayer") != "singleplayer" else ""
    subtitle = (
        f"{map_data.game.upper()}  •  {map_data.slot}  •  Seed {map_data.seed}  •  "
        f"{map_data.theme}  •  {map_data.layout}{mode_suffix}"
    )
    draw.text((36, 62), subtitle, fill="#909ab0", font=f_sub)

    # Right-aligned VALIDATED & Grade pills
    draw.rectangle([width - 332, 34, width - 178, 78], fill="#1f8c4d", outline="#0b0d12", width=1)
    draw.text((width - 314, 45), "VALIDATED", fill="#ffffff", font=f_badge)
    draw.rectangle([width - 166, 34, width - 34, 78], fill=grade_col, outline="#0b0d12", width=1)
    draw.text((width - 146, 45), f"Grade {grade}", fill="#ffffff", font=f_badge)

    # 2. Left & Right Cards (2D Blueprint + Iso 3D Cutaway)
    mid_y0, mid_y1 = 112, 876
    panel_h = mid_y1 - mid_y0
    left_x0, left_x1 = 16, width // 2 - 8
    right_x0, right_x1 = width // 2 + 8, width - 16
    left_w = left_x1 - left_x0
    right_w = right_x1 - right_x0

    draw.rectangle([left_x0, mid_y0, left_x1, mid_y1], fill="#151821", outline="#2a3140", width=2)
    hm_label = f"  •  {heatmap_mode.upper()} HEATMAP" if heatmap_mode in ("combat", "resources") else ""
    draw.text((left_x0 + 16, mid_y0 + 10), f"2D BLUEPRINT{hm_label}", fill="#f2b84b", font=f_hdr)
    img_2d = _draw_2d_panel(
        left_w - 16,
        panel_h - 44,
        map_data,
        heatmap_mode=heatmap_mode,
        show_flow=show_flow,
        font_small=f_small,
    )
    canvas.paste(img_2d, (left_x0 + 8, mid_y0 + 36))

    draw.rectangle([right_x0, mid_y0, right_x1, mid_y1], fill="#151821", outline="#2a3140", width=2)
    iso_mode = "CUTAWAY" if cutaway else "FULL WALLS"
    draw.text(
        (right_x0 + 16, mid_y0 + 10),
        f"ISOMETRIC 3D {iso_mode}  •  {int(round(angle_deg)) % 360}°",
        fill="#f2b84b",
        font=f_hdr,
    )
    with tempfile.TemporaryDirectory() as tmp:
        tmp_iso = Path(tmp) / "iso.png"
        render_iso_png(
            map_data,
            tmp_iso,
            width=right_w - 16,
            height=panel_h - 44,
            angle_deg=angle_deg,
            cutaway=cutaway,
            show_flow=show_flow,
            heatmap_mode=heatmap_mode,
        )
        img_iso = Image.open(tmp_iso).convert("RGB")
        canvas.paste(img_iso, (right_x0 + 8, mid_y0 + 36))

    # 3. Bottom Diagnostics & Stats Strip
    bot_y0, bot_y1 = 892, height - 16
    draw.rectangle([16, bot_y0, width - 16, bot_y1], fill="#151821", outline="#2a3140", width=2)

    if st is not None:
        geom_val = f"{st.rooms}rm • {st.sectors}sec • Dg:{st.diagonal_corridors}"
        mon_val = f"{st.monsters_easy}/{st.monsters_medium}/{st.monsters_hard}"
        mech_val = f"L{st.lifts} T{st.teleporters} SW{st.teleport_wings} Tr{st.traps} B{st.switch_bars} Br{st.bridges} C{st.crushers}"
    else:
        geom_val = f"{len(map_data.rooms)}rm • {len(map_data.sectors)}sec"
        mon_val = "-"
        mech_val = "-"

    f_kpi_val_sm = _load_font(mono_bold, 13)
    kpis = [
        ("GEOMETRY", geom_val),
        ("MONSTERS (E/M/H)", mon_val),
        ("MECHANICS", mech_val),
        ("AMMO RATIO (M/H)", f"{summary.get('ammo_ratio_med', 0.0):.2f} / {summary.get('ammo_ratio_hard', 0.0):.2f}x"),
        ("HEAL / 1K HP", f"{summary.get('heal_per_1k_hp', 0.0):.0f}"),
        ("DENSITY / SIGHT / CHOKE", f"{summary.get('avg_hp_density', 0.0):.0f} • {summary.get('max_sightline', 0)}u • {summary.get('chokepoint_count', 0)}"),
    ]
    inner_w = width - 64
    gap = 12
    card_w = (inner_w - gap * (len(kpis) - 1)) // len(kpis)
    for i, (lbl, val) in enumerate(kpis):
        kx0 = 32 + i * (card_w + gap)
        kx1 = kx0 + card_w
        draw.rectangle([kx0, bot_y0 + 18, kx1, bot_y0 + 102], fill="#1b202b", outline="#2a3140", width=1)
        draw.text((kx0 + 14, bot_y0 + 28), lbl, fill="#909ab0", font=f_kpi_lbl)
        use_font = f_kpi_val_sm if len(val) > 22 else f_kpi_val
        draw.text((kx0 + 14, bot_y0 + 57), val, fill="#edf1f7", font=use_font)

    alerts = summary.get("alerts") or []
    if alerts:
        alert_str = "  |  ".join(str(a.get("message", "")) for a in alerts[:2])
        alert_col = "#ffd43b" if all(a.get("severity") != "warn" for a in alerts[:2]) else "#ff8787"
    else:
        alert_str = "No playability issues detected — balanced progression, ammo, healing, and pacing."
        alert_col = "#69db7c"
    draw.text((34, bot_y0 + 122), f"DIAGNOSTICS:  {alert_str}", fill=alert_col, font=f_sub)

    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest, "PNG")
    return dest
