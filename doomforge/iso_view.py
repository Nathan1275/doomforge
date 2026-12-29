"""Pure-Python 3D Isometric Sector Elevation extractor, Canvas renderer, and PNG exporter."""

from __future__ import annotations

import math
import tkinter as tk
from pathlib import Path
from typing import Any

from .map_data import MICRO_CELL, MTF_EASY, MTF_HARD, MTF_MEDIUM, MapData
from .themes import SKY_FLAT, get_theme
from .things_catalog import get_thing_def


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    s = hx.strip().lstrip("#")
    if len(s) != 6:
        return (64, 76, 96)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (64, 76, 96)


def _shade_hex(hx: str, factor: float) -> str:
    r, g, b = _hex_to_rgb(hx)
    r = max(8, min(255, int(r * factor)))
    g = max(8, min(255, int(g * factor)))
    b = max(8, min(255, int(b * factor)))
    return f"#{r:02x}{g:02x}{b:02x}"


def sample_quad_bezier(
    p0: tuple[float, float],
    p1: tuple[float, float],
    steps: int = 14,
    lift: float = 0.22,
) -> list[tuple[float, float]]:
    """Sample a graceful quadratic Bézier arc between two 2D points (screen or world space)."""
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-3 or steps < 2:
        return [(x0, y0), (x1, y1)]
    # Perpendicular lift consistently curving upward/leftward for visual clarity
    nx, ny = -dy / dist, dx / dist
    if ny > 0:
        nx, ny = -nx, -ny
    offset = min(max(dist * lift, 18.0), max(dist * 0.45, 220.0))
    cx, cy = (x0 + x1) * 0.5 + nx * offset, (y0 + y1) * 0.5 + ny * offset
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        pts.append((mt * mt * x0 + 2.0 * mt * t * cx + t * t * x1, mt * mt * y0 + 2.0 * mt * t * cy + t * t * y1))
    return pts


def _point_in_poly(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def _merge_sector_rects(coords: list[tuple[int, int]]) -> list[tuple[int, int, int, int]]:
    """Greedy 2D rectangle merging on cell coordinates -> [(gx0, gy0, gx1, gy1), ...]."""
    by_row: dict[int, list[int]] = {}
    for gx, gy in coords:
        by_row.setdefault(gy, []).append(gx)

    active: dict[tuple[int, int], tuple[int, int, int, int]] = {}
    out: list[tuple[int, int, int, int]] = []
    for gy in sorted(by_row.keys()):
        xs = sorted(set(by_row[gy]))
        runs: list[tuple[int, int]] = []
        s = xs[0]
        p = xs[0]
        for x in xs[1:]:
            if x == p + 1:
                p = x
            else:
                runs.append((s, p + 1))
                s = x
                p = x
        runs.append((s, p + 1))

        next_active: dict[tuple[int, int], tuple[int, int, int, int]] = {}
        run_set = set(runs)
        for key, rect in active.items():
            if key in run_set:
                next_active[key] = (rect[0], rect[1], rect[2], gy + 1)
            else:
                out.append(rect)
        for key in runs:
            if key not in next_active:
                next_active[key] = (key[0], gy, key[1], gy + 1)
        active = next_active

    out.extend(active.values())
    return out


def extract_iso_polys(geom: Any, corridors: list[Any] | None = None) -> list[dict[str, Any]]:
    """Extract compact merged sector prisms and 45-degree triangles for 3D isometric preview."""
    cell_to_edge: dict[tuple[int, int], str] = {}
    if corridors:
        from .config import canonical_edge_key
        for st in corridors:
            if getattr(st, "is_secret", False):
                continue
            ek = canonical_edge_key(st.room_a_id, st.room_b_id)
            for sl in getattr(st, "footprints", ()):
                for c in sl:
                    cell_to_edge[c] = ek

    full_groups: dict[tuple[int, str], list[tuple[int, int]]] = {}
    tris: list[tuple[tuple[int, int], str, int, str]] = []

    for c, ent in geom.cells.items():
        if ent[0] == "full":
            sid = int(ent[1])
            ek = cell_to_edge.get(c, "")
            full_groups.setdefault((sid, ek), []).append(c)
        elif ent[0] == "tri":
            tri_kind = str(ent[1])
            sid = int(ent[2])
            ek = cell_to_edge.get(c, "")
            tris.append((c, tri_kind, sid, ek))

    polys: list[dict[str, Any]] = []
    sectors = geom.sectors

    for (sid, ek), coords in full_groups.items():
        s = sectors[sid]
        if s.role in ("boom_control", "udmf_control"):
            continue
        rects = _merge_sector_rects(coords)
        for gx0, gy0, gx1, gy1 in rects:
            x0, y0 = gx0 * MICRO_CELL, gy0 * MICRO_CELL
            x1, y1 = gx1 * MICRO_CELL, gy1 * MICRO_CELL
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            polys.append({
                "pts": pts,
                "floor_h": int(s.floor_h),
                "ceil_h": int(s.ceil_h),
                "light": int(s.light),
                "role": s.role,
                "room_id": int(s.room_id),
                "edge_key": ek,
                "theme_name": s.theme_name,
                "special": int(s.special),
                "is_sky": s.ceil_tex == SKY_FLAT,
                "cx": (x0 + x1) * 0.5,
                "cy": (y0 + y1) * 0.5,
            })

    for (gx, gy), tri_kind, sid, ek in tris:
        s = sectors[sid]
        if s.role in ("boom_control", "udmf_control"):
            continue
        x0, y0 = gx * MICRO_CELL, gy * MICRO_CELL
        x1, y1 = x0 + MICRO_CELL, y0 + MICRO_CELL
        # CCW vertices in Doom Y-up coordinate space
        if tri_kind == "NE":
            pts = [(x1, y0), (x1, y1), (x0, y1)]
        elif tri_kind == "NW":
            pts = [(x0, y0), (x1, y1), (x0, y1)]
        elif tri_kind == "SE":
            pts = [(x0, y0), (x1, y0), (x1, y1)]
        else:  # "SW"
            pts = [(x0, y0), (x1, y0), (x0, y1)]
        cx = sum(p[0] for p in pts) / 3.0
        cy = sum(p[1] for p in pts) / 3.0
        polys.append({
            "pts": pts,
            "floor_h": int(s.floor_h),
            "ceil_h": int(s.ceil_h),
            "light": int(s.light),
            "role": s.role,
            "room_id": int(s.room_id),
            "edge_key": ek,
            "theme_name": s.theme_name,
            "special": int(s.special),
            "is_sky": s.ceil_tex == SKY_FLAT,
            "cx": cx,
            "cy": cy,
        })

    return polys


def iso_project(
    x: float,
    y: float,
    z: float,
    cx: float,
    cy: float,
    angle_rad: float,
    pitch: float,
    z_scale: float,
    zoom: float,
    pan_rx: float,
    pan_ry: float,
    cw: float,
    ch: float,
) -> tuple[float, float, float]:
    """Project Doom world (x, y, z) to screen (sx, sy, depth) with back-to-front depth=-ry."""
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    dx = x - cx
    dy = y - cy
    rx = dx * ca - dy * sa
    ry = dx * sa + dy * ca
    sx = cw * 0.5 + (rx - pan_rx) * zoom
    sy = ch * 0.5 - ((ry - pan_ry) * pitch + z * z_scale) * zoom
    return (sx, sy, -ry)


def _poly_base_color(
    poly: dict[str, Any],
    room_roles: dict[int, str],
    heatmap_mode: str = "off",
    room_metrics: dict[int, dict[str, Any]] | None = None,
) -> str:
    role = poly.get("role", "room")
    if role == "crusher":
        return "#e63946"
    if role == "bridge":
        return "#2a9d8f"
    if role == "parapet":
        return "#6c7a89"
    if role == "tripwire":
        return "#ff6b35"
    if role == "lowering_wall":
        return "#ff6b35"
    if role == "remote_vault":
        return "#4d3b63"
    if role == "secret_exit":
        return "#9c36b5"
    if role == "remote_door":
        return "#ffd43b"
    if heatmap_mode in ("combat", "resources") and room_metrics and role not in ("corridor", "door", "bar", "lift"):
        rid = int(poly.get("room_id", -1))
        rm_m = room_metrics.get(rid)
        if rm_m is not None:
            return str(rm_m["heat_color"] if heatmap_mode == "combat" else rm_m["resource_color"])
    t = get_theme(poly.get("theme_name", "techbase"))
    if role == "hazard":
        return t.preview_hazard
    if role == "lift":
        return "#2ec4b6"
    if role == "bar":
        return "#d63384"
    if role == "door":
        return "#ff9f1c"
    if role == "pedestal":
        return "#b59d65"
    if role == "balcony":
        return "#6b829c"
    if role == "boss_dais":
        return "#9c3b3b"
    if role == "stair":
        return _shade_hex(t.preview_corridor, 1.32)
    if role == "archway":
        return _shade_hex(t.preview_floor, 1.12)
    if role == "foyer":
        return _shade_hex(t.preview_corridor, 1.18)
    if role == "beam":
        return _shade_hex(t.preview_floor, 0.92)
    if role == "corridor":
        return t.preview_corridor
    if role == "secret":
        return "#4a3370"
    if role == "window":
        return "#3e8d80"
    if role == "skylight" or poly.get("is_sky"):
        return t.preview_outdoor
    if role == "light_halo":
        return _shade_hex(t.preview_floor, 1.18)
    if role == "switch_alcove":
        return "#8f2c5b"
    if role == "exit_alcove":
        return "#a12828"
    r_role = room_roles.get(int(poly.get("room_id", -1)), "")
    if r_role == "start":
        return "#2d6142"
    if r_role == "exit":
        return "#6b2828"
    if r_role == "tiered_arena":
        return "#483e63"
    if r_role == "spiral_tower":
        return "#3b526b"
    if r_role == "nukage_bridge":
        return "#32574a"
    if r_role == "computer_lab":
        return "#324969"
    if r_role == "overlook_hall":
        return "#3f536e"
    if r_role == "grand_plaza":
        return "#4c6a58"
    if r_role == "concentric_ring":
        return "#5a4463"
    if r_role == "cross_bridge_hall":
        return "#3b5663"
    if r_role == "watchtower_court":
        return "#4d6352"
    if r_role == "flared_bastion":
        return "#54485c"
    if r_role == "causeway_nave":
        return "#424f6b"
    if r_role == "cavern":
        return "#4b3b36"
    if r_role == "rotunda":
        return "#3f3d5c"
    if r_role == "balcony_court":
        return "#3a524c"
    if r_role == "boss_arena":
        return "#5e262e"
    return t.preview_floor


def _room_elevation_lookup(map_data: MapData) -> dict[int, int]:
    return {rm.room_id: int(rm.floor_h) for rm in map_data.rooms}


def hit_test_iso(hit_polys: list[tuple[str, Any, list[tuple[float, float]]]], sx: float, sy: float) -> tuple[str, Any] | None:
    """Return topmost ('room', room_id) or ('corridor', edge_key) under screen coordinate."""
    for kind, ident, poly in reversed(hit_polys):
        if _point_in_poly(sx, sy, poly):
            return (kind, ident)
    return None


def draw_iso_canvas(
    canvas: tk.Canvas,
    map_data: MapData,
    *,
    angle_deg: float = 35.0,
    cutaway: bool = True,
    zoom: float = 0.22,
    pan_rx: float = 0.0,
    pan_ry: float = 0.0,
    selected_room_id: int | None = None,
    pinned_room_ids: set[int] | None = None,
    selected_edge_key: str | None = None,
    show_flow: bool = False,
    show_monsters: bool = True,
    show_items: bool = True,
    show_secrets: bool = True,
    heatmap_mode: str = "off",
    skill_filter: str = "all",
    ui_font: str = "DejaVu Sans",
    mono_font: str = "DejaVu Sans Mono",
) -> list[tuple[str, Any, list[tuple[float, float]]]]:
    """Render interactive 3D isometric sector elevation view on a Tk Canvas."""
    canvas.delete("all")
    polys = map_data.iso_polys
    if not polys:
        return []

    cw = max(100, canvas.winfo_width())
    ch = max(100, canvas.winfo_height())
    min_x, min_y, max_x, max_y = map_data.bounds
    cx_w = (min_x + max_x) * 0.5
    cy_w = (min_y + max_y) * 0.5
    angle_rad = math.radians(angle_deg)
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    pitch = 0.52
    z_scale = 0.90

    pinned = pinned_room_ids or set()
    room_roles = {rm.room_id: rm.role for rm in map_data.rooms}
    room_metrics = (map_data.diagnostics or {}).get("room_metrics", {})
    base_z = min((int(p["floor_h"]) for p in polys), default=0) - 24

    def proj(x: float, y: float, z: float) -> tuple[float, float, float]:
        dx = x - cx_w
        dy = y - cy_w
        rx = dx * ca - dy * sa
        ry = dx * sa + dy * ca
        sx = cw * 0.5 + (rx - pan_rx) * zoom
        sy = ch * 0.5 - ((ry - pan_ry) * pitch + z * z_scale) * zoom
        return (sx, sy, -ry)

    # Subtle ground grid
    step = 512 if zoom < 0.22 else 256
    gx0 = (int(min_x) // step) * step
    gx1 = (int(max_x) // step + 1) * step
    gy0 = (int(min_y) // step) * step
    gy1 = (int(max_y) // step + 1) * step
    for gx in range(gx0, gx1 + 1, step):
        p0 = proj(gx, gy0, base_z)
        p1 = proj(gx, gy1, base_z)
        canvas.create_line(p0[0], p0[1], p1[0], p1[1], fill="#141924")
    for gy in range(gy0, gy1 + 1, step):
        p0 = proj(gx0, gy, base_z)
        p1 = proj(gx1, gy, base_z)
        canvas.create_line(p0[0], p0[1], p1[0], p1[1], fill="#141924")

    # Sort polygons back-to-front by rotated depth (-ry), then elevation
    items = []
    for p in polys:
        if p.get("role") == "secret" and not show_secrets:
            continue
        _sx, _sy, depth = proj(p["cx"], p["cy"], p["floor_h"])
        items.append((depth, p["floor_h"], p))
    items.sort(key=lambda t: (t[0], t[1]))

    hit_polys: list[tuple[str, Any, list[tuple[float, float]]]] = []

    for _depth, _fh, p in items:
        pts = p["pts"]
        fh = int(p["floor_h"])
        cl = int(p["ceil_h"])
        role = p.get("role", "room")
        ek = p.get("edge_key", "")
        rid = int(p.get("room_id", -1))

        # Light-modulated base color
        base_col = _poly_base_color(p, room_roles, heatmap_mode=heatmap_mode, room_metrics=room_metrics)
        light_f = 0.65 + (max(80, min(255, int(p.get("light", 160)))) / 255.0) * 0.62
        top_col = _shade_hex(base_col, light_f)
        side_col_a = _shade_hex(base_col, light_f * 0.62)
        side_col_b = _shade_hex(base_col, light_f * 0.44)
        wall_col_back = _shade_hex(get_theme(p.get("theme_name", "techbase")).preview_wall, light_f * 0.46)

        is_sel_room = (not ek) and (selected_room_id is not None and rid == selected_room_id)
        is_pin_room = (not ek) and (rid in pinned)
        is_sel_corr = bool(ek) and (selected_edge_key is not None and ek == selected_edge_key)

        outline_col = "#12161f"
        outline_w = 1
        if is_sel_corr:
            outline_col = "#00e5ff"
            outline_w = 2
        elif is_sel_room:
            outline_col = "#ffd43b"
            outline_w = 2
        elif is_pin_room:
            outline_col = "#f2b84b"
            outline_w = 1.5

        n = len(pts)
        top_screen = [proj(x, y, fh) for x, y in pts]
        bot_screen = [proj(x, y, base_z) for x, y in pts]

        # Back wall risers (cutaway diorama walls on edges facing away from camera)
        if not p.get("is_sky") and role not in ("corridor", "door", "stair", "bar", "lift"):
            wall_h = min(56, max(16, cl - fh)) if cutaway else min(128, max(32, cl - fh))
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                edx, edy = x1 - x0, y1 - y0
                # Outward normal for CCW polygon is (edy, -edx)
                nx_out, ny_out = edy, -edx
                nry = nx_out * sa + ny_out * ca
                if nry > 0:
                    w_top0 = proj(x0, y0, fh + wall_h)
                    w_top1 = proj(x1, y1, fh + wall_h)
                    w_bot0 = top_screen[i]
                    w_bot1 = top_screen[(i + 1) % n]
                    canvas.create_polygon(
                        [w_bot0[0], w_bot0[1], w_bot1[0], w_bot1[1], w_top1[0], w_top1[1], w_top0[0], w_top0[1]],
                        fill=wall_col_back,
                        outline="#1b202b",
                        width=1,
                    )

        # Front-facing foundation skirts (gives crisp 3D stepped elevation silhouette!)
        if fh > base_z:
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                edx, edy = x1 - x0, y1 - y0
                nx_out, ny_out = edy, -edx
                nry = nx_out * sa + ny_out * ca
                if nry <= 0:
                    nrx = nx_out * ca - ny_out * sa
                    sc = side_col_a if nrx >= 0 else side_col_b
                    canvas.create_polygon(
                        [
                            top_screen[i][0], top_screen[i][1],
                            top_screen[(i + 1) % n][0], top_screen[(i + 1) % n][1],
                            bot_screen[(i + 1) % n][0], bot_screen[(i + 1) % n][1],
                            bot_screen[i][0], bot_screen[i][1],
                        ],
                        fill=sc,
                        outline="",
                    )

        # Closed door / security bar 3D block
        if role in ("door", "bar"):
            blk_h = 80 if role == "bar" else 92
            b_top = [proj(x, y, fh + blk_h) for x, y in pts]
            blk_col = "#d63384" if role == "bar" else "#ff9f1c"
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                edx, edy = x1 - x0, y1 - y0
                nry = edy * sa + (-edx) * ca
                if nry <= 0:
                    canvas.create_polygon(
                        [
                            top_screen[i][0], top_screen[i][1],
                            top_screen[(i + 1) % n][0], top_screen[(i + 1) % n][1],
                            b_top[(i + 1) % n][0], b_top[(i + 1) % n][1],
                            b_top[i][0], b_top[i][1],
                        ],
                        fill=_shade_hex(blk_col, 0.72),
                        outline="#12161f",
                    )
            flat_b = [coord for sp in b_top for coord in (sp[0], sp[1])]
            canvas.create_polygon(flat_b, fill=blk_col, outline=outline_col, width=outline_w)
            screen_pts = [(sp[0], sp[1]) for sp in b_top]
        else:
            flat_top = [coord for sp in top_screen for coord in (sp[0], sp[1])]
            canvas.create_polygon(flat_top, fill=top_col, outline=outline_col, width=outline_w)
            screen_pts = [(sp[0], sp[1]) for sp in top_screen]

        if ek:
            hit_polys.append(("corridor", ek, screen_pts))
        elif rid >= 0:
            hit_polys.append(("room", rid, screen_pts))

    # Entities projected gently above room elevations
    room_elev = _room_elevation_lookup(map_data)
    room_bounds = [(rm.x0, rm.y0, rm.x1, rm.y1, rm.floor_h) for rm in map_data.rooms]

    def _floor_at(x: float, y: float) -> int:
        for rx0, ry0, rx1, ry1, fl in room_bounds:
            if rx0 <= x <= rx1 and ry0 <= y <= ry1:
                return int(fl)
        return 0

    sf_l = (skill_filter or "all").strip().lower()
    sf_bit = {"easy": MTF_EASY, "med": MTF_MEDIUM, "medium": MTF_MEDIUM, "hard": MTF_HARD}.get(sf_l, 0)
    for th in map_data.things:
        tdef = get_thing_def(th.type_id)
        cat = tdef.category if tdef else "decor"
        if cat == "monster" and not show_monsters:
            continue
        if cat in ("weapon", "ammo", "health", "armor", "powerup", "hazard", "decor") and not show_items:
            continue
        if cat == "start":
            continue
        if sf_bit and cat not in ("start", "key", "teleport", "light") and th.type_id != 1:
            if not (int(th.flags) & sf_bit):
                continue
        z_pt = _floor_at(th.x, th.y) + 18
        sx, sy, _d = proj(th.x, th.y, z_pt)
        col = tdef.color if tdef else "#cccccc"
        if th.type_id == 1:
            r = max(4, min(9, 26 * zoom))
            canvas.create_oval(sx - r, sy - r, sx + r, sy + r, fill="#39ff14", outline="#0b0d12", width=1.5)
        elif cat == "key":
            r = max(4, min(8, 22 * zoom))
            canvas.create_polygon(sx, sy - r, sx + r, sy, sx, sy + r, sx - r, sy, fill=col, outline="#ffffff", width=1)
        elif cat == "monster":
            r = max(2, min(6, (tdef.radius if tdef else 16) * zoom * 0.5))
            canvas.create_oval(sx - r, sy - r, sx + r, sy + r, fill=col, outline="#160909")
        elif cat == "teleport":
            canvas.create_oval(sx - 3, sy - 3, sx + 3, sy + 3, fill="#00e5ff", outline="#0b0d12")

    # Floating Exit beacon
    if map_data.exit_pos:
        ex_w, ey_w = map_data.exit_pos
        ez = _floor_at(ex_w, ey_w)
        e0 = proj(ex_w, ey_w, ez)
        e1 = proj(ex_w, ey_w, ez + 110)
        canvas.create_line(e0[0], e0[1], e1[0], e1[1], fill="#ff4d4d", width=2)
        canvas.create_text(e1[0], e1[1] - 8, text="EXIT", fill="#ff6b6b", font=(mono_font, 8, "bold"))

    # Secret exit beacon
    if map_data.secret_exit_pos:
        sx_w, sy_w = map_data.secret_exit_pos
        sz = _floor_at(sx_w, sy_w)
        s0 = proj(sx_w, sy_w, sz)
        s1 = proj(sx_w, sy_w, sz + 110)
        canvas.create_line(s0[0], s0[1], s1[0], s1[1], fill="#be4bdb", width=2, dash=(4, 2))
        canvas.create_rectangle(s1[0] - 28, s1[1] - 16, s1[0] + 28, s1[1] - 2, fill="#2b1238", outline="#be4bdb", width=1)
        canvas.create_text(s1[0], s1[1] - 9, text="SEC EXIT", fill="#f3d9fa", font=(mono_font, 6, "bold"))

    # Curved dashed teleport arcs & remote switch links
    for tp in map_data.teleporter_links:
        fx, fy = tp["src"]
        tx, ty = tp["dst"]
        fz = _floor_at(fx, fy) + 40
        tz = _floor_at(tx, ty) + 40
        p0 = proj(fx, fy, fz)
        p1 = proj(tx, ty, tz)
        curve = sample_quad_bezier((p0[0], p0[1]), (p1[0], p1[1]), steps=14, lift=0.24)
        flat = [coord for pt in curve for coord in pt]
        is_sat = bool(tp.get("satellite_link"))
        col = "#00f5d4" if is_sat else "#00e5ff"
        arr = tk.BOTH if tp.get("bidirectional") else tk.LAST
        canvas.create_line(*flat, fill=col, dash=(5, 4), width=2.2 if is_sat else 1.6, arrow=arr)
        if is_sat:
            mx, my = curve[len(curve) // 2]
            canvas.create_rectangle(mx - 26, my - 7, mx + 26, my + 7, fill="#0b2326", outline="#00f5d4", width=1)
            canvas.create_text(mx, my, text="TP WING", fill="#00f5d4", font=(mono_font, 6, "bold"))

    msw_tags = {
        sw.get("tag")
        for mpz in (getattr(map_data, "multi_switch_puzzles", ()) or ())
        for sw in mpz.get("switches", ())
        if sw.get("tag") is not None
    }
    for rsw in map_data.remote_switch_links:
        if rsw.get("tag") in msw_tags:
            continue
        sx_w, sy_w = rsw["switch_pos"]
        vx_w, vy_w = rsw["vault_pos"]
        sp0 = proj(sx_w, sy_w, _floor_at(sx_w, sy_w) + 36)
        vp1 = proj(vx_w, vy_w, _floor_at(vx_w, vy_w) + 36)
        curve = sample_quad_bezier((sp0[0], sp0[1]), (vp1[0], vp1[1]), steps=28, lift=0.14)
        flat = [coord for pt in curve for coord in pt]
        canvas.create_line(*flat, fill="#ffd43b", dash=(4, 3), width=1.6, arrow=tk.LAST)

    for tw in getattr(map_data, "teleport_wave_links", ()) or ():
        t_pos = tw.get("trigger_pos")
        d_pos = tw.get("dest_pos")
        if t_pos and d_pos:
            tp0 = proj(t_pos[0], t_pos[1], _floor_at(t_pos[0], t_pos[1]) + 38)
            tp1 = proj(d_pos[0], d_pos[1], _floor_at(d_pos[0], d_pos[1]) + 38)
            curve = sample_quad_bezier((tp0[0], tp0[1]), (tp1[0], tp1[1]), steps=20, lift=0.22)
            flat = [coord for pt in curve for coord in pt]
            canvas.create_line(*flat, fill="#c084fc", dash=(4, 3), width=1.8, arrow=tk.LAST)

    # Phase 25 / Phase 30: Elevated UDMF 3D floors / overpass bridges & swimmable 3D liquid pools
    for f3d in getattr(map_data, "udmf_3d_floors", ()):
        fz_lo = int(f3d.get("floor_z", 72))
        fz_hi = int(f3d.get("ceil_z", fz_lo + 16))
        base_fz = int(f3d.get("base_floor_z", fz_lo - 72))
        is_ov = bool(f3d.get("is_overpass"))
        is_water = bool(f3d.get("is_water") or int(f3d.get("floor_type", 1)) == 2)
        top_fill = "#228be6" if is_water else ("#4ecdc4" if is_ov else "#64dfdf")
        side_fill = "#1864ab" if is_water else "#2a6f7c"
        top_outline = "#74c0fc" if is_water else "#c7f9cc"
        for rx0, ry0, rx1, ry1 in f3d.get("rects", ()):
            corners = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)]
            # Support struts down to base floor (skip for water pools)
            if not is_water:
                for cx_p, cy_p in corners:
                    pb = proj(cx_p, cy_p, base_fz)
                    pt = proj(cx_p, cy_p, fz_lo)
                    canvas.create_line(pb[0], pb[1], pt[0], pt[1], fill="#1b4353", width=2)
            bot_p = [proj(cx_p, cy_p, fz_lo) for cx_p, cy_p in corners]
            top_p = [proj(cx_p, cy_p, fz_hi) for cx_p, cy_p in corners]
            for i in range(4):
                j = (i + 1) % 4
                canvas.create_polygon(
                    top_p[i][0], top_p[i][1], top_p[j][0], top_p[j][1],
                    bot_p[j][0], bot_p[j][1], bot_p[i][0], bot_p[i][1],
                    fill=side_fill, outline="#0b1f27", width=1,
                )
            canvas.create_polygon(
                *[c for p in top_p for c in (p[0], p[1])],
                fill=top_fill, outline=top_outline, width=1.4,
                stipple="gray50" if is_water else "gray75",
            )
            mx = sum(p[0] for p in top_p) * 0.25
            my = sum(p[1] for p in top_p) * 0.25
            if is_water:
                lbl, pw, p_bg, p_out, p_fg = "WATER 3D", 28, "#071626", "#38bdf8", "#bae6fd"
            else:
                lbl = "OVERPASS" if is_ov else "3DF"
                pw = 28 if is_ov else 15
                p_bg, p_out, p_fg = "#081418", "#4ecdc4", "#c7f9cc"
            canvas.create_rectangle(mx - pw, my - 7, mx + pw, my + 7, fill=p_bg, outline=p_out, width=1)
            canvas.create_text(mx, my, text=lbl, fill=p_fg, font=(mono_font, 6, "bold"))

    # Phase 24: One-way dropoff arrows
    for dm in getattr(map_data, "dropoff_markers", ()):
        fp = proj(dm["from_pos"][0], dm["from_pos"][1], _floor_at(*dm["from_pos"]) + 48)
        tp = proj(dm["to_pos"][0], dm["to_pos"][1], _floor_at(*dm["to_pos"]) + 24)
        canvas.create_line(fp[0], fp[1], tp[0], tp[1], fill="#ff922b", width=2.2, arrow=tk.LAST, dash=(3, 2))

    # Room labels for selected / pinned / key rooms
    for rm in map_data.rooms:
        if rm.role == "secret" and not show_secrets:
            continue
        is_sel = rm.room_id == selected_room_id
        is_pin = rm.room_id in pinned
        if is_sel or is_pin or (rm.role in ("start", "exit", "key_shrine") and zoom >= 0.14):
            lx, ly, _d = proj(rm.cx, rm.cy, rm.floor_h + (84 if not is_pin else 104))
            lbl = f"[PIN] {rm.name}" if is_pin else rm.name
            tw = max(36, len(lbl) * 6 + 10)
            outline_lbl = "#ffd43b" if is_sel else ("#f2b84b" if is_pin else "#2c3342")
            canvas.create_rectangle(lx - tw * 0.5, ly - 8, lx + tw * 0.5, ly + 8, fill="#11151d", outline=outline_lbl, width=1)
            canvas.create_text(
                lx, ly, text=lbl,
                fill="#ffd43b" if is_sel else ("#f2b84b" if is_pin else "#e2e8f0"),
                font=(ui_font, 7, "bold"),
            )

    # 3D Flow milestone arcs
    if show_flow and map_data.progression_flow:
        for seg in map_data.progression_flow.get("segments", ()):
            fx, fy = seg["from"]
            tx, ty = seg["to"]
            fz = _floor_at(fx, fy) + 64
            tz = _floor_at(tx, ty) + 64
            mx, my = (fx + tx) * 0.5, (fy + ty) * 0.5
            mz = max(fz, tz) + 70
            p0 = proj(fx, fy, fz)
            pm = proj(mx, my, mz)
            p1 = proj(tx, ty, tz)
            canvas.create_line(
                p0[0], p0[1], pm[0], pm[1], p1[0], p1[1],
                fill="#ffc043", dash=(5, 3), width=2.5, smooth=True, arrow=tk.LAST,
            )
        ms_colors = {
            "start": "#2ecc71",
            "switch": "#f72585",
            "key_blue": "#339af0",
            "key_yellow": "#fcc419",
            "key_red": "#ff4d4d",
            "exit": "#ff4d4d",
        }
        for ms in map_data.progression_flow.get("milestones", ()):
            mz = room_elev.get(ms["room_id"], 0) + 92
            mx, my, _d = proj(ms["x"], ms["y"], mz)
            fill = ms_colors.get(ms["kind"], "#ffc043")
            canvas.create_oval(mx - 10, my - 10, mx + 10, my + 10, fill=fill, outline="#0b0d12", width=2)
            canvas.create_text(
                mx, my, text=str(ms["order"]),
                fill="#0b0d12" if ms["kind"] == "key_yellow" else "#ffffff",
                font=(mono_font, 7, "bold"),
            )

    # Compact HUD badge in top-left corner
    mode_tag = "Cutaway" if cutaway else "Full Walls"
    hm_tag = f"  •  {heatmap_mode.title()} Heat" if heatmap_mode in ("combat", "resources") else ""
    hud_txt = f"ISO 3D  •  {int(round(angle_deg)) % 360}°  •  {mode_tag}{hm_tag}"
    hud_w = max(212, len(hud_txt) * 7 + 26)
    canvas.create_rectangle(10, 10, 10 + hud_w, 34, fill="#131720", outline="#2c3342", width=1)
    canvas.create_text(
        18, 22, anchor="w",
        text=hud_txt,
        fill="#f2b84b",
        font=(mono_font, 8, "bold"),
    )

    return hit_polys


def render_iso_png(
    map_data: MapData,
    path: str | Path,
    *,
    width: int = 1280,
    height: int = 960,
    angle_deg: float = 35.0,
    cutaway: bool = True,
    show_flow: bool = False,
    heatmap_mode: str = "off",
) -> Path:
    """Render a crisp 3D isometric elevation preview PNG using Pillow."""
    from PIL import Image, ImageDraw

    polys = map_data.iso_polys
    img = Image.new("RGB", (width, height), (11, 13, 18))
    draw = ImageDraw.Draw(img)
    if not polys:
        dest = Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "PNG")
        return dest

    min_x, min_y, max_x, max_y = map_data.bounds
    cx_w = (min_x + max_x) * 0.5
    cy_w = (min_y + max_y) * 0.5
    span = max(512, max_x - min_x, max_y - min_y)
    zoom = min((width - 140) / (span * 1.15), (height - 180) / (span * 0.72))
    angle_rad = math.radians(angle_deg)
    ca = math.cos(angle_rad)
    sa = math.sin(angle_rad)
    pitch = 0.52
    z_scale = 0.90
    base_z = min((int(p["floor_h"]) for p in polys), default=0) - 24
    room_roles = {rm.room_id: rm.role for rm in map_data.rooms}
    room_metrics = (map_data.diagnostics or {}).get("room_metrics", {})

    def proj(x: float, y: float, z: float) -> tuple[float, float, float]:
        dx = x - cx_w
        dy = y - cy_w
        rx = dx * ca - dy * sa
        ry = dx * sa + dy * ca
        return (width * 0.5 + rx * zoom, height * 0.52 - (ry * pitch + z * z_scale) * zoom, -ry)

    items = [(proj(p["cx"], p["cy"], p["floor_h"])[2], p["floor_h"], p) for p in polys]
    items.sort(key=lambda t: (t[0], t[1]))

    for _d, _fh, p in items:
        pts = p["pts"]
        fh = int(p["floor_h"])
        cl = int(p["ceil_h"])
        role = p.get("role", "room")
        base_col = _poly_base_color(p, room_roles, heatmap_mode=heatmap_mode, room_metrics=room_metrics)
        light_f = 0.65 + (max(80, min(255, int(p.get("light", 160)))) / 255.0) * 0.62
        top_col = _shade_hex(base_col, light_f)
        side_a = _shade_hex(base_col, light_f * 0.62)
        side_b = _shade_hex(base_col, light_f * 0.44)
        wall_col = _shade_hex(get_theme(p.get("theme_name", "techbase")).preview_wall, light_f * 0.46)
        n = len(pts)
        top_s = [proj(x, y, fh) for x, y in pts]
        bot_s = [proj(x, y, base_z) for x, y in pts]

        if not p.get("is_sky") and role not in ("corridor", "door", "stair", "bar", "lift"):
            wh = min(56, max(16, cl - fh)) if cutaway else min(128, max(32, cl - fh))
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                edx, edy = x1 - x0, y1 - y0
                if edy * sa + (-edx) * ca > 0:
                    wt0 = proj(x0, y0, fh + wh)
                    wt1 = proj(x1, y1, fh + wh)
                    draw.polygon([(top_s[i][0], top_s[i][1]), (top_s[(i + 1) % n][0], top_s[(i + 1) % n][1]), (wt1[0], wt1[1]), (wt0[0], wt0[1])], fill=wall_col, outline="#1b202b")

        if fh > base_z:
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                edx, edy = x1 - x0, y1 - y0
                if edy * sa + (-edx) * ca <= 0:
                    nrx = edy * ca - (-edx) * sa
                    draw.polygon([(top_s[i][0], top_s[i][1]), (top_s[(i + 1) % n][0], top_s[(i + 1) % n][1]), (bot_s[(i + 1) % n][0], bot_s[(i + 1) % n][1]), (bot_s[i][0], bot_s[i][1])], fill=side_a if nrx >= 0 else side_b)

        draw.polygon([(sp[0], sp[1]) for sp in top_s], fill=top_col, outline="#12161f")

    # Curved teleport arcs & secret exit marker in static PNG
    elev = _room_elevation_lookup(map_data)
    room_bounds = [(rm.x0, rm.y0, rm.x1, rm.y1, rm.floor_h) for rm in map_data.rooms]

    def _floor_at_png(x: float, y: float) -> int:
        for rx0, ry0, rx1, ry1, fl in room_bounds:
            if rx0 <= x <= rx1 and ry0 <= y <= ry1:
                return int(fl)
        return 0

    for tp in map_data.teleporter_links:
        p0 = proj(tp["src"][0], tp["src"][1], _floor_at_png(*tp["src"]) + 40)
        p1 = proj(tp["dst"][0], tp["dst"][1], _floor_at_png(*tp["dst"]) + 40)
        curve = sample_quad_bezier((p0[0], p0[1]), (p1[0], p1[1]), steps=14, lift=0.24)
        col = "#00f5d4" if tp.get("satellite_link") else "#00e5ff"
        for i in range(0, len(curve) - 1, 2):
            draw.line([curve[i], curve[i + 1]], fill=col, width=2)
    msw_tags = {
        sw.get("tag")
        for mpz in (getattr(map_data, "multi_switch_puzzles", ()) or ())
        for sw in mpz.get("switches", ())
        if sw.get("tag") is not None
    }
    for rsw in map_data.remote_switch_links:
        if rsw.get("tag") in msw_tags:
            continue
        p0 = proj(rsw["switch_pos"][0], rsw["switch_pos"][1], _floor_at_png(*rsw["switch_pos"]) + 36)
        p1 = proj(rsw["vault_pos"][0], rsw["vault_pos"][1], _floor_at_png(*rsw["vault_pos"]) + 36)
        curve = sample_quad_bezier((p0[0], p0[1]), (p1[0], p1[1]), steps=28, lift=0.14)
        for i in range(0, len(curve) - 1, 2):
            draw.line([curve[i], curve[i + 1]], fill="#ffd43b", width=2)
    for tw in getattr(map_data, "teleport_wave_links", ()) or ():
        t_pos = tw.get("trigger_pos")
        d_pos = tw.get("dest_pos")
        if t_pos and d_pos:
            p0 = proj(t_pos[0], t_pos[1], _floor_at_png(*t_pos) + 38)
            p1 = proj(d_pos[0], d_pos[1], _floor_at_png(*d_pos) + 38)
            curve = sample_quad_bezier((p0[0], p0[1]), (p1[0], p1[1]), steps=20, lift=0.22)
            for i in range(0, len(curve) - 1, 2):
                draw.line([curve[i], curve[i + 1]], fill="#c084fc", width=2)
    for f3d in getattr(map_data, "udmf_3d_floors", ()):
        fz_lo = int(f3d.get("floor_z", 72))
        fz_hi = int(f3d.get("ceil_z", fz_lo + 16))
        base_fz = int(f3d.get("base_floor_z", fz_lo - 72))
        is_ov = bool(f3d.get("is_overpass"))
        is_water = bool(f3d.get("is_water") or int(f3d.get("floor_type", 1)) == 2)
        top_fill = "#228be6" if is_water else ("#4ecdc4" if is_ov else "#64dfdf")
        side_fill = "#1864ab" if is_water else "#2a6f7c"
        top_outline = "#74c0fc" if is_water else "#c7f9cc"
        for rx0, ry0, rx1, ry1 in f3d.get("rects", ()):
            corners = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)]
            if not is_water:
                for cx_p, cy_p in corners:
                    pb = proj(cx_p, cy_p, base_fz)
                    pt = proj(cx_p, cy_p, fz_lo)
                    draw.line([(pb[0], pb[1]), (pt[0], pt[1])], fill="#1b4353", width=2)
            bot_p = [proj(cx_p, cy_p, fz_lo) for cx_p, cy_p in corners]
            top_p = [proj(cx_p, cy_p, fz_hi) for cx_p, cy_p in corners]
            for i in range(4):
                j = (i + 1) % 4
                draw.polygon(
                    [(top_p[i][0], top_p[i][1]), (top_p[j][0], top_p[j][1]),
                     (bot_p[j][0], bot_p[j][1]), (bot_p[i][0], bot_p[i][1])],
                    fill=side_fill, outline="#0b1f27",
                )
            draw.polygon([(p[0], p[1]) for p in top_p], fill=top_fill, outline=top_outline)
            mx = sum(p[0] for p in top_p) * 0.25
            my = sum(p[1] for p in top_p) * 0.25
            if is_water:
                lbl, pw, p_bg, p_out, p_fg = "WATER 3D", 28, "#071626", "#38bdf8", "#bae6fd"
            else:
                lbl = "OVERPASS" if is_ov else "3DF"
                pw = 28 if is_ov else 14
                p_bg, p_out, p_fg = "#081418", "#4ecdc4", "#c7f9cc"
            draw.rectangle([mx - pw, my - 7, mx + pw, my + 7], fill=p_bg, outline=p_out)
            draw.text((mx - pw + 4, my - 5), lbl, fill=p_fg)
    for dm in getattr(map_data, "dropoff_markers", ()):
        fp = proj(dm["from_pos"][0], dm["from_pos"][1], _floor_at_png(*dm["from_pos"]) + 48)
        tp = proj(dm["to_pos"][0], dm["to_pos"][1], _floor_at_png(*dm["to_pos"]) + 24)
        draw.line([(fp[0], fp[1]), (tp[0], tp[1])], fill="#ff922b", width=3)
    if map_data.secret_exit_pos:
        sx_w, sy_w = map_data.secret_exit_pos
        sz = _floor_at_png(sx_w, sy_w)
        s0 = proj(sx_w, sy_w, sz)
        s1 = proj(sx_w, sy_w, sz + 110)
        draw.line([(s0[0], s0[1]), (s1[0], s1[1])], fill="#be4bdb", width=2)
        draw.rectangle([s1[0] - 28, s1[1] - 16, s1[0] + 28, s1[1] - 2], fill="#2b1238", outline="#be4bdb")
        draw.text((s1[0] - 24, s1[1] - 15), "SEC EXIT", fill="#f3d9fa")

    if show_flow and map_data.progression_flow:
        for seg in map_data.progression_flow.get("segments", ()):
            p0 = proj(seg["from"][0], seg["from"][1], 72)
            p1 = proj(seg["to"][0], seg["to"][1], 72)
            draw.line([(p0[0], p0[1]), (p1[0], p1[1])], fill="#ffc043", width=3)
        for ms in map_data.progression_flow.get("milestones", ()):
            mx, my, _ = proj(ms["x"], ms["y"], elev.get(ms["room_id"], 0) + 92)
            draw.ellipse([mx - 9, my - 9, mx + 9, my + 9], fill="#ffc043", outline="#0b0d12")

    title = map_data.map_title or map_data.slot
    draw.text((20, 20), f"{title} - Isometric 3D ({int(round(angle_deg)) % 360} deg)", fill="#f2b84b")
    if map_data.stats:
        s_txt = map_data.stats.summary_text()
        max_chars = max(60, (width - 40) // 6)
        if len(s_txt) > max_chars and " | " in s_txt:
            parts = s_txt.split(" | ")
            line1 = ""
            split_i = 0
            for idx_p, part in enumerate(parts):
                cand = f"{line1} | {part}" if line1 else part
                if len(cand) <= max_chars or not line1:
                    line1 = cand
                    split_i = idx_p + 1
                else:
                    break
            line2 = " | ".join(parts[split_i:])
            draw.text((20, height - 38), line1, fill="#edf1f7")
            if line2:
                draw.text((20, height - 22), line2, fill="#b0bacb")
        else:
            draw.text((20, height - 28), s_txt, fill="#edf1f7")

    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return dest
