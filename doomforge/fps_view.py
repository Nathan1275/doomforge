"""Pure-Python 2.5D multi-tier portal raycaster for interactive First-Person 3D preview."""

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .map_data import ML_IMPASSABLE, ML_TWO_SIDED, MapData, SPECIAL_BOOM_TRANSLUCENT
from .themes import SKY_FLAT, get_theme
from .things_catalog import get_thing_def


@dataclass
class FpsCamera:
    x: float
    y: float
    z: float
    angle_deg: float = 0.0
    pitch: float = 0.0  # pixel offset fraction [-0.45 .. 0.45]
    fov_deg: float = 70.0


def _hex_rgb(hx: str) -> tuple[int, int, int]:
    s = (hx or "").strip().lstrip("#")
    if len(s) != 6:
        return (110, 120, 136)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (110, 120, 136)


def _sector_palette_color(role: str, theme_name: str, is_floor: bool, special: int = 0) -> tuple[int, int, int]:
    th = get_theme(theme_name or "techbase")
    if role == "hazard":
        if is_floor:
            if "lava" in th.hazard_flat.lower():
                return (205, 74, 24)
            if "blood" in th.hazard_flat.lower():
                return (148, 28, 30)
            if "water" in th.hazard_flat.lower():
                return (38, 92, 168)
            return (64, 152, 52)
    if role == "door":
        return (145, 118, 72) if not is_floor else (92, 92, 100)
    if role == "lift":
        return (72, 138, 136) if is_floor else (80, 96, 108)
    if role == "teleporter":
        return (36, 168, 196) if is_floor else (64, 90, 112)
    if role == "exit":
        return (190, 56, 48) if is_floor else (105, 58, 56)
    if role == "secret_exit":
        return (156, 54, 181) if is_floor else (92, 48, 104)
    if role == "pedestal":
        return (168, 148, 92) if is_floor else (100, 96, 92)
    if role == "bridge":
        return (56, 146, 134) if is_floor else (78, 86, 96)
    if role == "bar":
        return (158, 54, 112) if is_floor else (88, 72, 82)
    if role == "stair":
        return (124, 118, 108) if is_floor else (86, 88, 98)
    base_hex = th.preview_floor if role not in ("corridor", "archway", "foyer") else th.preview_corridor
    r, g, b = _hex_rgb(base_hex)
    if is_floor:
        return (max(24, int(r * 0.78)), max(24, int(g * 0.78)), max(28, int(b * 0.78)))
    if special in (1, 2, 3, 8, 17):
        return (min(255, int(r * 1.15)), min(255, int(g * 1.15)), min(255, int(b * 1.15)))
    return (max(20, int(r * 0.56)), max(20, int(g * 0.56)), max(26, int(b * 0.60)))


def _wall_color(ld_kind: str, theme_name: str, key_color: str | None = None, is_upper: bool = False) -> tuple[int, int, int]:
    if ld_kind == "door":
        if key_color == "blue":
            return (64, 152, 240)
        if key_color == "yellow":
            return (242, 198, 56)
        if key_color == "red":
            return (226, 68, 62)
        return (156, 128, 84)
    if ld_kind == "exit_switch":
        return (235, 62, 52)
    if ld_kind == "secret_exit_switch":
        return (180, 74, 224)
    if ld_kind in ("bar", "bar_switch"):
        return (214, 62, 126)
    if ld_kind in ("remote_switch", "remote_door"):
        return (236, 198, 68)
    if ld_kind in ("bridge", "bridge_switch"):
        return (54, 168, 152)
    if ld_kind in ("crusher", "crusher_trigger"):
        return (214, 68, 74)
    if ld_kind == "lift":
        return (66, 178, 170)
    if ld_kind == "teleporter":
        return (44, 198, 228)
    if ld_kind in ("window_translucent",):
        return (62, 138, 232)
    if ld_kind in ("trap_door", "lowering_wall"):
        return (176, 114, 72)
    th = get_theme(theme_name or "techbase")
    r, g, b = _hex_rgb(th.preview_wall)
    if is_upper:
        return (max(24, int(r * 0.85)), max(24, int(g * 0.85)), max(30, int(b * 0.85)))
    return (max(36, int(r)), max(36, int(g)), max(42, int(b)))


def _find_sector_floor_ceil(map_data: MapData, x: float, y: float) -> tuple[int, int, str, int]:
    """Return (floor_h, ceil_h, role, sector_id) at (x, y) via room/sector linedef parity fallback."""
    # Fast ray-even-odd fallback using sectors from rooms first? No: exact point-in-room bbox or closest 1-sided/2-sided edge
    best_room = None
    best_area = 1 << 30
    for rm in map_data.rooms:
        if rm.x0 <= x <= rm.x1 and rm.y0 <= y <= rm.y1:
            area = (rm.x1 - rm.x0) * (rm.y1 - rm.y0)
            if area < best_area:
                best_area = area
                best_room = rm

    # Nearest linedef side check (fast & exact for convex/micro-cell Doom geometry!)
    best_d2 = float("inf")
    best_sid = -1
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors
    for ld in map_data.linedefs:
        if not sdefs or not secs:
            break
        fs_sid = sdefs[ld.front_side].sector_id
        if secs[fs_sid].role == "boom_control" and (
            ld.back_side < 0 or secs[sdefs[ld.back_side].sector_id].role == "boom_control"
        ):
            continue
        v1 = verts[ld.v1]
        v2 = verts[ld.v2]
        dx = v2.x - v1.x
        dy = v2.y - v1.y
        den = dx * dx + dy * dy
        if den <= 1e-9:
            continue
        t = ((x - v1.x) * dx + (y - v1.y) * dy) / den
        if t < 0.0:
            t = 0.0
        elif t > 1.0:
            t = 1.0
        cx = v1.x + t * dx
        cy = v1.y + t * dy
        d2 = (x - cx) ** 2 + (y - cy) ** 2
        if d2 < best_d2:
            best_d2 = d2
            # Clockwise half-edge convention: right side (cross < 0) is front side
            cross = dx * (y - v1.y) - dy * (x - v1.x)
            if cross <= 0 or ld.back_side < 0:
                best_sid = fs_sid
            else:
                best_sid = sdefs[ld.back_side].sector_id

    if 0 <= best_sid < len(secs):
        s = secs[best_sid]
        return (int(s.floor_h), int(s.ceil_h), s.role, best_sid)
    if best_room is not None:
        return (int(best_room.floor_h), int(best_room.ceil_h), best_room.role, -1)
    return (0, 128, "room", -1)


def init_fps_camera(
    map_data: MapData,
    pos: tuple[float, float] | None = None,
    angle_deg: float | None = None,
) -> FpsCamera:
    """Initialize camera at given position or map's real Player 1 Start (LAST Thing 1)."""
    p1_ang = 0.0
    p1_pos: tuple[float, float] | None = None
    for th in map_data.things:
        if th.type_id == 1:
            p1_pos = (float(th.x), float(th.y))
            p1_ang = float(th.angle)
    if pos is not None:
        cx, cy = float(pos[0]), float(pos[1])
    elif map_data.start_pos is not None:
        cx, cy = float(map_data.start_pos[0]), float(map_data.start_pos[1])
    elif p1_pos is not None:
        cx, cy = p1_pos
    elif map_data.rooms:
        cx, cy = float(map_data.rooms[0].cx), float(map_data.rooms[0].cy)
    else:
        cx, cy = 0.0, 0.0

    ang = float(angle_deg) if angle_deg is not None else p1_ang
    fl_h, _cl_h, _role, _sid = _find_sector_floor_ceil(map_data, cx, cy)
    return FpsCamera(x=cx, y=cy, z=fl_h + 41.0, angle_deg=ang % 360.0)


def _dist2_pt_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx = x2 - x1
    dy = y2 - y1
    den = dx * dx + dy * dy
    if den <= 1e-9:
        return (px - x1) ** 2 + (py - y1) ** 2
    t = ((px - x1) * dx + (py - y1) * dy) / den
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    ex = px - (x1 + t * dx)
    ey = py - (y1 + t * dy)
    return ex * ex + ey * ey


def step_fps_camera(
    map_data: MapData,
    cam: FpsCamera,
    forward: float = 0.0,
    strafe: float = 0.0,
    yaw_deg: float = 0.0,
    pitch_delta: float = 0.0,
) -> FpsCamera:
    """Move camera with collision clearance against solid/impassable walls and <=24u step / >=56u headroom."""
    cam.angle_deg = (cam.angle_deg + yaw_deg) % 360.0
    cam.pitch = max(-0.45, min(0.45, cam.pitch + pitch_delta))
    if abs(forward) < 1e-6 and abs(strafe) < 1e-6:
        return cam

    rad = math.radians(cam.angle_deg)
    fx, fy = math.cos(rad), math.sin(rad)
    rx, ry = fy, -fx
    nx = cam.x + fx * forward + rx * strafe
    ny = cam.y + fy * forward + ry * strafe

    cur_fl, _cur_cl, _cr, _cs = _find_sector_floor_ceil(map_data, cam.x, cam.y)
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors

    def _blocked(tx: float, ty: float) -> bool:
        for ld in map_data.linedefs:
            fs_sec = secs[sdefs[ld.front_side].sector_id]
            if ld.back_side < 0:
                if fs_sec.role == "boom_control":
                    continue
            else:
                bs_sec = secs[sdefs[ld.back_side].sector_id]
                if fs_sec.role == "boom_control" and bs_sec.role == "boom_control":
                    continue
                if not (ld.flags & ML_IMPASSABLE):
                    continue
            v1 = verts[ld.v1]
            v2 = verts[ld.v2]
            if _dist2_pt_seg(tx, ty, v1.x, v1.y, v2.x, v2.y) < 14.0 * 14.0:
                return True
        t_fl, t_cl, t_role, _ts = _find_sector_floor_ceil(map_data, tx, ty)
        # Allow passing through preview doors smoothly so users can explore the whole map
        if t_role != "door" and (t_fl - cur_fl > 24 or t_cl - t_fl < 56):
            if t_role not in ("trap_door", "remote_door", "boom_control"):
                return True
        return False

    if not _blocked(nx, ny):
        cam.x, cam.y = nx, ny
    elif not _blocked(nx, cam.y):
        cam.x = nx
    elif not _blocked(cam.x, ny):
        cam.y = ny

    new_fl, _new_cl, _nr, _ns = _find_sector_floor_ceil(map_data, cam.x, cam.y)
    target_z = new_fl + 41.0
    cam.z = cam.z + (target_z - cam.z) * 0.65
    return cam


def _build_line_cache(map_data: MapData) -> tuple[list[dict[str, Any]], dict[tuple[int, int], list[int]]]:
    """Filter playable linedefs and bucket them into 256u grid cells for fast ray intersection."""
    lines: list[dict[str, Any]] = []
    buckets: dict[tuple[int, int], list[int]] = {}
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors
    shift = 8  # 256u buckets

    for ld in map_data.linedefs:
        f_sid = sdefs[ld.front_side].sector_id
        f_sec = secs[f_sid]
        two_sided = (ld.back_side >= 0) and bool(ld.flags & ML_TWO_SIDED)
        if two_sided:
            b_sid = sdefs[ld.back_side].sector_id
            b_sec = secs[b_sid]
            if f_sec.role == "boom_control" and b_sec.role == "boom_control":
                continue
        else:
            b_sid = -1
            b_sec = None
            if f_sec.role == "boom_control":
                continue

        v1 = verts[ld.v1]
        v2 = verts[ld.v2]
        x1, y1, x2, y2 = float(v1.x), float(v1.y), float(v2.x), float(v2.y)
        if abs(x2 - x1) < 1e-6 and abs(y2 - y1) < 1e-6:
            continue
        is_ns = abs(x2 - x1) < abs(y2 - y1)
        idx = len(lines)
        lines.append({
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "dx": x2 - x1, "dy": y2 - y1,
            "two_sided": two_sided,
            "f_sid": f_sid, "b_sid": b_sid,
            "kind": ld.kind,
            "special": ld.special,
            "key_color": ld.key_color,
            "is_ns": is_ns,
        })
        bx0 = int(min(x1, x2)) >> shift
        bx1 = int(max(x1, x2)) >> shift
        by0 = int(min(y1, y2)) >> shift
        by1 = int(max(y1, y2)) >> shift
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                buckets.setdefault((bx, by), []).append(idx)
    return lines, buckets


def _shade_rgb(rgb: tuple[int, int, int], light: int, dist: float, is_ns: bool = False) -> tuple[int, int, int]:
    lf = max(0.24, min(1.0, light / 235.0))
    fog = 1.0 / (1.0 + dist * 0.00095)
    orient = 0.84 if is_ns else 1.0
    m = max(0.08, min(1.05, lf * fog * orient))
    fog_r, fog_g, fog_b = 14, 16, 22
    t = max(0.0, min(1.0, m))
    return (
        int(fog_r + (rgb[0] - fog_r) * t),
        int(fog_g + (rgb[1] - fog_g) * t),
        int(fog_b + (rgb[2] - fog_b) * t),
    )


def _sky_color(theme_name: str, frac_y: float) -> tuple[int, int, int]:
    tn = (theme_name or "techbase").lower()
    t = max(0.0, min(1.0, frac_y))
    if "hell" in tn or "lava" in tn:
        return (int(48 + 135 * t), int(14 + 34 * t), int(18 + 12 * t))
    if "fortress" in tn or "castle" in tn:
        return (int(32 + 64 * t), int(28 + 48 * t), int(48 + 40 * t))
    return (int(28 + 56 * t), int(42 + 68 * t), int(68 + 64 * t))


def render_fps_rgb(
    map_data: MapData,
    cam: FpsCamera,
    width: int = 320,
    height: int = 200,
) -> bytearray:
    """Render a 2.5D multi-tier portal raycast frame to packed RGB24 bytearray."""
    w = max(64, int(width))
    h = max(48, int(height))
    buf = bytearray(w * h * 3)
    secs = map_data.sectors
    lines, _buckets = _build_line_cache(map_data)

    rad = math.radians(cam.angle_deg)
    fwd_x, fwd_y = math.cos(rad), math.sin(rad)
    right_x, right_y = fwd_y, -fwd_x
    half_fov_tan = math.tan(math.radians(max(30.0, min(110.0, cam.fov_deg)) * 0.5))
    focal = (w * 0.5) / half_fov_tan
    horizon = h * 0.5 + cam.pitch * h

    cur_fl, cur_cl, cur_role, cur_sid = _find_sector_floor_ceil(map_data, cam.x, cam.y)
    cur_theme = secs[cur_sid].theme_name if 0 <= cur_sid < len(secs) else map_data.theme
    cur_light = secs[cur_sid].light if 0 <= cur_sid < len(secs) else 160

    # Pre-fill sky/ceiling and floor backdrop per row
    ceil_is_sky = (0 <= cur_sid < len(secs) and secs[cur_sid].ceil_tex == SKY_FLAT)
    ceil_base = _sector_palette_color(cur_role, cur_theme, is_floor=False)
    floor_base = _sector_palette_color(cur_role, cur_theme, is_floor=True)
    for y in range(h):
        if y < horizon:
            if ceil_is_sky:
                rgb = _sky_color(cur_theme, y / max(1.0, horizon))
            else:
                dist = (max(16.0, cur_cl - cam.z) * focal) / max(1.0, horizon - y)
                rgb = _shade_rgb(ceil_base, cur_light, dist)
        else:
            dist = (max(16.0, cam.z - cur_fl) * focal) / max(1.0, y - horizon)
            rgb = _shade_rgb(floor_base, cur_light, dist)
        r, g, b = rgb
        row_start = y * w * 3
        row = bytes((r, g, b)) * w
        buf[row_start : row_start + w * 3] = row

    z_buffer = [1e9] * w
    # Pre-cache static wall colors per line
    line_tuples = [
        (
            ln["x1"], ln["y1"], ln["dx"], ln["dy"],
            ln["two_sided"], ln["f_sid"], ln["b_sid"],
            ln["kind"], ln["special"], ln["key_color"], ln["is_ns"],
        )
        for ln in lines
    ]

    # Collect per-column intersections across all playable lines (fast for <= ~2500 lines at 320px!)
    # Project line endpoints to camera space for vectorized span rasterization (10-30x faster than per-ray loops!)
    y_top_clip = [0] * w
    y_bot_clip = [h - 1] * w
    col_occluders: list[list[tuple[float, int, int]]] = [[] for _ in range(w)]
    translucent_spans: list[tuple[float, int, int, int, tuple[int, int, int]]] = []  # (dist, sx, y0, y1, rgb)

    # Sort portals front-to-back by nearest camera-space Z
    proj_lines: list[tuple[float, float, float, float, float, tuple]] = []
    near_z = 4.0
    for lt in line_tuples:
        x1, y1, dx, dy = lt[0], lt[1], lt[2], lt[3]
        x2, y2 = x1 + dx, y1 + dy
        rx1, ry1 = x1 - cam.x, y1 - cam.y
        rx2, ry2 = x2 - cam.x, y2 - cam.y
        cz1 = rx1 * fwd_x + ry1 * fwd_y
        cz2 = rx2 * fwd_x + ry2 * fwd_y
        if cz1 < near_z and cz2 < near_z:
            continue
        cx1 = rx1 * right_x + ry1 * right_y
        cx2 = rx2 * right_x + ry2 * right_y
        # Clip against near plane
        if cz1 < near_z:
            t = (near_z - cz1) / (cz2 - cz1)
            cx1 = cx1 + (cx2 - cx1) * t
            cz1 = near_z
        elif cz2 < near_z:
            t = (near_z - cz2) / (cz1 - cz2)
            cx2 = cx2 + (cx1 - cx2) * t
            cz2 = near_z

        sx1 = w * 0.5 + (cx1 / cz1) * focal
        sx2 = w * 0.5 + (cx2 / cz2) * focal
        if sx1 > sx2:
            sx1, sx2 = sx2, sx1
            cz1, cz2 = cz2, cz1
            # Flip side indicator so front sector always faces viewer
            flipped = True
        else:
            flipped = False
        if sx2 < 0 or sx1 >= w:
            continue
        mid_z = (cz1 + cz2) * 0.5
        proj_lines.append((min(cz1, cz2), mid_z, sx1, sx2, cz1, (cz2, flipped, lt)))

    proj_lines.sort(key=lambda it: (it[0], it[1]))

    def _fill_col(col: int, y0: int, y1: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
        if y1 < y0 or col < 0 or col >= w:
            return
        cy0 = max(0, y0)
        cy1 = min(h - 1, y1)
        r, g, b = rgb
        if alpha >= 0.999:
            stride = w * 3
            idx = cy0 * stride + col * 3
            for _y in range(cy0, cy1 + 1):
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                idx += stride
        else:
            inv = 1.0 - alpha
            stride = w * 3
            idx = cy0 * stride + col * 3
            for _y in range(cy0, cy1 + 1):
                buf[idx] = int(buf[idx] * inv + r * alpha)
                buf[idx + 1] = int(buf[idx + 1] * inv + g * alpha)
                buf[idx + 2] = int(buf[idx + 2] * inv + b * alpha)
                idx += stride

    for _minz, _midz, sx1, sx2, cz1, extra in proj_lines:
        cz2, _flipped, lt = extra
        _x1, _y1, _dx, _dy, two_sided, f_sid, b_sid, kind, special, key_col, is_ns = lt
        f_sec = secs[f_sid]
        b_sec = secs[b_sid] if two_sided and 0 <= b_sid < len(secs) else None

        span_x = sx2 - sx1
        if span_x < 0.25:
            continue
        col0 = max(0, int(math.floor(sx1)))
        col1 = min(w - 1, int(math.ceil(sx2)))
        inv_z1 = 1.0 / cz1
        inv_z2 = 1.0 / cz2

        if not two_sided or b_sec is None:
            base_w = _wall_color(kind, f_sec.theme_name, key_col, is_upper=False)
            fl = f_sec.floor_h
            cl = f_sec.ceil_h
            lt_lvl = f_sec.light
            sky_top = f_sec.ceil_tex == SKY_FLAT
            fl_col = _sector_palette_color(f_sec.role, f_sec.theme_name, True, f_sec.special)
            cl_col = _sector_palette_color(f_sec.role, f_sec.theme_name, False, f_sec.special)
            for col in range(col0, col1 + 1):
                if y_top_clip[col] > y_bot_clip[col]:
                    continue
                t = max(0.0, min(1.0, (col - sx1) / span_x))
                inv_z = inv_z1 + (inv_z2 - inv_z1) * t
                z = 1.0 / inv_z
                if z >= z_buffer[col]:
                    continue
                yt = int(horizon - (cl - cam.z) * focal * inv_z)
                yb = int(horizon - (fl - cam.z) * focal * inv_z)
                tc = y_top_clip[col]
                bc = y_bot_clip[col]
                # Draw floor & ceiling behind clipped wall region
                if yt > tc:
                    cc = _sky_color(f_sec.theme_name, 0.35) if sky_top else _shade_rgb(cl_col, lt_lvl, z * 1.15)
                    _fill_col(col, tc, min(bc, yt - 1), cc)
                if yb < bc:
                    fc = _shade_rgb(fl_col, lt_lvl, z * 1.15)
                    _fill_col(col, max(tc, yb + 1), bc, fc)
                wy0 = max(tc, yt)
                wy1 = min(bc, yb)
                if wy1 >= wy0:
                    wcol = _shade_rgb(base_w, lt_lvl, z, is_ns=is_ns)
                    _fill_col(col, wy0, wy1, wcol)
                    if wy1 - wy0 >= 4:
                        trim = (max(8, wcol[0] // 2), max(8, wcol[1] // 2), max(10, wcol[2] // 2))
                        _fill_col(col, wy0, wy0, trim)
                        _fill_col(col, wy1, wy1, trim)
                y_top_clip[col] = bc + 1
                y_bot_clip[col] = tc - 1
                z_buffer[col] = z
        else:
            # Determine viewer-facing vs far sector from which sector has higher/lower openings
            # Check dot product of normal against camera vector for exact front/back orientation
            vx_c = cam.x - _x1
            vy_c = cam.y - _y1
            cross = _dx * vy_c - _dy * vx_c
            if cross <= 0:
                near_s, far_s = f_sec, b_sec
            else:
                near_s, far_s = b_sec, f_sec

            up_col = _wall_color(kind, near_s.theme_name, key_col, is_upper=True)
            lo_col = _wall_color(kind, near_s.theme_name, key_col, is_upper=False)
            both_sky = (near_s.ceil_tex == SKY_FLAT and far_s.ceil_tex == SKY_FLAT)
            is_trans = (special == SPECIAL_BOOM_TRANSLUCENT or kind == "window_translucent")
            open_fl = max(near_s.floor_h, far_s.floor_h)
            open_cl = min(near_s.ceil_h, far_s.ceil_h)
            is_closed_door = (far_s.role == "door" or near_s.role == "door") and (far_s.ceil_h <= far_s.floor_h or near_s.ceil_h <= near_s.floor_h)
            lt_lvl = max(near_s.light, far_s.light)
            fl_col = _sector_palette_color(near_s.role, near_s.theme_name, True, near_s.special)
            cl_col = _sector_palette_color(near_s.role, near_s.theme_name, False, near_s.special)

            for col in range(col0, col1 + 1):
                if y_top_clip[col] > y_bot_clip[col]:
                    continue
                t = max(0.0, min(1.0, (col - sx1) / span_x))
                inv_z = inv_z1 + (inv_z2 - inv_z1) * t
                z = 1.0 / inv_z
                tc = y_top_clip[col]
                bc = y_bot_clip[col]
                if z >= z_buffer[col]:
                    continue

                yt_near = int(horizon - (near_s.ceil_h - cam.z) * focal * inv_z)
                yb_near = int(horizon - (near_s.floor_h - cam.z) * focal * inv_z)
                yt_open = int(horizon - (open_cl - cam.z) * focal * inv_z)
                yb_open = int(horizon - (open_fl - cam.z) * focal * inv_z)

                # Fill near-sector ceiling/floor outside portal
                if yt_near > tc:
                    cc = _sky_color(near_s.theme_name, 0.35) if near_s.ceil_tex == SKY_FLAT else _shade_rgb(cl_col, near_s.light, z * 1.15)
                    _fill_col(col, tc, min(bc, yt_near - 1), cc)
                    tc = max(tc, yt_near)
                if yb_near < bc:
                    fc = _shade_rgb(fl_col, near_s.light, z * 1.15)
                    _fill_col(col, max(tc, yb_near + 1), bc, fc)
                    bc = min(bc, yb_near)

                if is_closed_door:
                    _fill_col(col, tc, bc, _shade_rgb(up_col, lt_lvl, z, is_ns=is_ns))
                    y_top_clip[col] = bc + 1
                    y_bot_clip[col] = tc - 1
                    z_buffer[col] = z
                    continue

                # Upper step riser
                if not both_sky and yt_open > tc:
                    uy1 = min(bc, yt_open)
                    _fill_col(col, tc, uy1, _shade_rgb(up_col, lt_lvl, z, is_ns=is_ns))
                    col_occluders[col].append((z, tc, uy1))
                    tc = max(tc, uy1 + 1)
                # Lower step riser
                if yb_open < bc:
                    ly0 = max(tc, yb_open)
                    _fill_col(col, ly0, bc, _shade_rgb(lo_col, lt_lvl, z, is_ns=is_ns))
                    col_occluders[col].append((z, ly0, bc))
                    bc = min(bc, ly0 - 1)

                if is_trans and tc <= bc:
                    translucent_spans.append((z, col, tc, bc, _shade_rgb((64, 158, 252), 210, z)))

                if open_cl <= open_fl:
                    y_top_clip[col] = bc + 1
                    y_bot_clip[col] = tc - 1
                    z_buffer[col] = z
                else:
                    y_top_clip[col] = tc
                    y_bot_clip[col] = bc

    # Draw z-buffered billboarded Things (skipping Player 1 Start & off-map voodoo dolls)
    bx0, by0, bx1, by1 = map_data.bounds
    sprites: list[tuple[float, float, float, float, tuple[int, int, int], str, float, float]] = []
    for th in map_data.things:
        if th.type_id in (1, 2, 3, 4, 11, 14):
            continue
        if not (bx0 <= th.x <= bx1 and by0 <= th.y <= by1):
            continue
        rx = th.x - cam.x
        ry = th.y - cam.y
        cz = rx * fwd_x + ry * fwd_y
        if cz < 12.0 or cz > 3200.0:
            continue
        cx = rx * right_x + ry * right_y
        sx = w * 0.5 + (cx / cz) * focal
        if sx < -40 or sx >= w + 40:
            continue
        tdef = get_thing_def(th.type_id)
        if tdef is None:
            continue
        sprites.append((cz, sx, float(tdef.radius), float(tdef.height), _hex_rgb(tdef.color), tdef.category, float(th.x), float(th.y)))

    sprites.sort(key=lambda s: -s[0])
    for cz, sx, rad_w, h_w, rgb, cat, tx_w, ty_w in sprites:
        inv_z = 1.0 / cz
        s_fl, _s_cl, _sr, _ss = _find_sector_floor_ceil(map_data, tx_w, ty_w)
        spr_h = max(3.0, h_w * focal * inv_z)
        spr_w = max(2.0, rad_w * 1.45 * focal * inv_z)
        y_bot = int(horizon - (s_fl - cam.z) * focal * inv_z)
        y_top = int(y_bot - spr_h)
        x0 = max(0, int(sx - spr_w * 0.5))
        x1 = min(w - 1, int(sx + spr_w * 0.5))
        shaded = _shade_rgb(rgb, 200, cz * 0.8)
        outline = (max(10, shaded[0] // 2), max(10, shaded[1] // 2), max(12, shaded[2] // 2))
        for col in range(x0, x1 + 1):
            if cz >= z_buffer[col]:
                continue
            cy0 = max(0, y_top)
            cy1 = min(h - 1, y_bot)
            if cat == "key":
                mid_y = (cy0 + cy1) // 2
                half = max(1, (cy1 - cy0) // 2)
                cy0, cy1 = max(0, mid_y - half // 2), min(h - 1, mid_y + half // 2)
            # Clip against closer opaque portal risers in this column
            for oz, oy0, oy1 in col_occluders[col]:
                if oz >= cz:
                    continue
                if oy0 <= cy0 <= oy1:
                    cy0 = oy1 + 1
                elif oy0 <= cy1 <= oy1:
                    cy1 = oy0 - 1
                if cy1 < cy0:
                    break
            if cy1 < cy0:
                continue
            edge = (col == x0 or col == x1) and cat != "key"
            _fill_col(col, cy0, cy1, outline if edge else shaded)

    # Composite Boom 260 translucent tinted window spans last (back-to-front)
    translucent_spans.sort(key=lambda sp: -sp[0])
    for z, col, y0, y1, rgb in translucent_spans:
        if z < z_buffer[col]:
            _fill_col(col, y0, y1, rgb, alpha=0.45)

    # Subtle center crosshair
    cx_p = w // 2
    cy_p = h // 2
    for d in (-4, -3, -2, 2, 3, 4):
        if 0 <= cx_p + d < w:
            idx = (cy_p * w + cx_p + d) * 3
            buf[idx] = 240; buf[idx + 1] = 232; buf[idx + 2] = 180
        if 0 <= cy_p + d < h:
            idx = ((cy_p + d) * w + cx_p) * 3
            buf[idx] = 240; buf[idx + 1] = 232; buf[idx + 2] = 180

    return buf


def render_fps_ppm(
    map_data: MapData,
    cam: FpsCamera,
    width: int = 320,
    height: int = 200,
) -> bytes:
    """Render FPS frame as binary P6 PPM bytes for zero-dependency tk.PhotoImage(data=...)."""
    rgb = render_fps_rgb(map_data, cam, width=width, height=height)
    header = f"P6\n{int(width)} {int(height)}\n255\n".encode("ascii")
    return header + bytes(rgb)


def draw_fps_canvas(
    canvas: tk.Canvas,
    map_data: MapData,
    cam: FpsCamera,
    *,
    show_minimap: bool = True,
) -> None:
    """Draw the FPS raycast preview, HUD bar, and corner minimap radar onto a Tkinter Canvas."""
    cw = max(120, canvas.winfo_width())
    ch = max(100, canvas.winfo_height())
    canvas.delete("all")

    # Render crisp 320x200 frame and zoom up cleanly with PhotoImage (zero third-party deps)
    rw, rh = 320, 200
    ppm = render_fps_ppm(map_data, cam, width=rw, height=rh)
    base_img = tk.PhotoImage(data=ppm)
    zoom = max(1, min(cw // rw, ch // rh))
    if zoom > 1:
        img = base_img.zoom(zoom, zoom)
        # Keep ref to avoid GC
        canvas._fps_photo_base = base_img  # type: ignore[attr-defined]
    else:
        img = base_img
    canvas._fps_photo = img  # type: ignore[attr-defined]
    canvas.create_image(cw // 2, ch // 2, anchor="center", image=img)

    # Bottom HUD bar
    canvas.create_rectangle(8, ch - 26, cw - 8, ch - 6, fill="#0e1118", outline="#2d3442")
    hud = (
        f"FPS 3D  ({int(cam.x)}, {int(cam.y)}, z={int(cam.z)})  "
        f"Yaw {int(cam.angle_deg)}°  |  WASD/Arrows move · Q/E turn · Drag look · Wheel step"
    )
    canvas.create_text(16, ch - 16, anchor="w", text=hud, fill="#d4dae6", font=("DejaVu Sans Mono", 8))

    if show_minimap:
        msz = 112
        mx0, my0 = cw - msz - 12, 12
        mx1, my1 = cw - 12, 12 + msz
        canvas.create_rectangle(mx0, my0, mx1, my1, fill="#0b0e14", outline="#3a4559", width=1)
        span = 1280.0
        sc = (msz - 12) / (span * 2.0)
        mcx = (mx0 + mx1) * 0.5
        mcy = (my0 + my1) * 0.5
        verts = map_data.vertices
        sdefs = map_data.sidedefs
        secs = map_data.sectors
        for ld in map_data.linedefs:
            f_role = secs[sdefs[ld.front_side].sector_id].role
            if ld.back_side < 0:
                if f_role == "boom_control":
                    continue
                col = "#cbd5e1"
            else:
                if f_role == "boom_control" and secs[sdefs[ld.back_side].sector_id].role == "boom_control":
                    continue
                col = "#364152"
            a = verts[ld.v1]
            b = verts[ld.v2]
            if abs(a.x - cam.x) > span and abs(b.x - cam.x) > span:
                continue
            if abs(a.y - cam.y) > span and abs(b.y - cam.y) > span:
                continue
            ax = max(mx0 + 2, min(mx1 - 2, mcx + (a.x - cam.x) * sc))
            ay = max(my0 + 2, min(my1 - 2, mcy - (a.y - cam.y) * sc))
            bx = max(mx0 + 2, min(mx1 - 2, mcx + (b.x - cam.x) * sc))
            by = max(my0 + 2, min(my1 - 2, mcy - (b.y - cam.y) * sc))
            canvas.create_line(ax, ay, bx, by, fill=col)

        # FOV cone
        ang = math.radians(cam.angle_deg)
        hf = math.radians(cam.fov_deg * 0.5)
        for sign in (-1.0, 1.0):
            ex = mcx + math.cos(ang + sign * hf) * 26.0
            ey = mcy - math.sin(ang + sign * hf) * 26.0
            canvas.create_line(mcx, mcy, ex, ey, fill="#ff5e3a", width=1)
        canvas.create_oval(mcx - 3, mcy - 3, mcx + 3, mcy + 3, fill="#39ff14", outline="#0b0e14")


def render_fps_png(
    map_data: MapData,
    cam: FpsCamera,
    path: str | Path,
    width: int = 960,
    height: int = 600,
) -> Path:
    """Render FPS preview image to PNG using Pillow (renders at 320x200 and nearest/bilinear upscales)."""
    from PIL import Image, ImageDraw

    rw, rh = min(480, max(160, width // 2)), min(300, max(100, height // 2))
    rgb = render_fps_rgb(map_data, cam, width=rw, height=rh)
    img = Image.frombytes("RGB", (rw, rh), bytes(rgb))
    if (rw, rh) != (width, height):
        img = img.resize((width, height), resample=Image.NEAREST)
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, height - 30, width - 10, height - 8], fill=(14, 17, 24), outline=(58, 69, 89))
    draw.text(
        (20, height - 24),
        f"DoomForge FPS Preview  |  {map_data.slot}  ({int(cam.x)}, {int(cam.y)}, z={int(cam.z)})  Yaw {int(cam.angle_deg)} deg  Format: {map_data.map_format.upper()}",
        fill=(220, 226, 236),
    )
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return dest
