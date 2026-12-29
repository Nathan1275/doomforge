"""Pure-Python 2.5D multi-tier portal raycaster for interactive First-Person 3D preview.

Phase 19 upgrade: Supports real Doom IWAD/PWAD textures, 64x64 perspective-mapped flats,
sky columns, billboard sprites, and 32-level COLORMAP shading (plus colored UDMF lighting),
while preserving a fast flat-shaded theme fallback when no IWAD is present or disabled.
"""

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass, field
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
    noclip: bool = False
    open_doors: set[int] = field(default_factory=set)


def _hex_rgb(hx: str) -> tuple[int, int, int]:
    s = (hx or "").strip().lstrip("#")
    if len(s) != 6:
        return (110, 120, 136)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (110, 120, 136)


def _is_control_role(role: str) -> bool:
    return role in ("boom_control", "udmf_control")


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
    """Return (floor_h, ceil_h, role, sector_id) at (x, y) via nearest linedef half-edge side check."""
    best_room = None
    best_area = 1 << 30
    for rm in map_data.rooms:
        if rm.x0 <= x <= rm.x1 and rm.y0 <= y <= rm.y1:
            area = (rm.x1 - rm.x0) * (rm.y1 - rm.y0)
            if area < best_area:
                best_area = area
                best_room = rm

    best_d2 = float("inf")
    best_sid = -1
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors
    for ld in map_data.linedefs:
        if not sdefs or not secs:
            break
        fs_sid = sdefs[ld.front_side].sector_id
        if _is_control_role(secs[fs_sid].role) and (
            ld.back_side < 0 or _is_control_role(secs[sdefs[ld.back_side].sector_id].role)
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


def toggle_fps_door_in_front(
    map_data: MapData,
    cam: FpsCamera,
    max_dist: float = 160.0,
) -> int | None:
    """Toggle the nearest door/bar/lowering wall sector in front of the FPS camera."""
    rad = math.radians(cam.angle_deg)
    fx, fy = math.cos(rad), math.sin(rad)
    rx, ry = fy, -fx
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors
    door_roles = ("door", "remote_door", "trap_door", "bar", "lowering_wall")
    best_dist = float(max_dist) + 1.0
    best_sid: int | None = None
    for ld in map_data.linedefs:
        if not sdefs or not secs:
            break
        v1, v2 = verts[ld.v1], verts[ld.v2]
        mx = (v1.x + v2.x) * 0.5 - cam.x
        my = (v1.y + v2.y) * 0.5 - cam.y
        fwd_d = mx * fx + my * fy
        if fwd_d <= 0.25 or fwd_d > max_dist:
            continue
        lat_d = abs(mx * rx + my * ry)
        if lat_d > 72.0:
            continue
        cand_sids: list[int] = [sdefs[ld.front_side].sector_id]
        if ld.back_side >= 0:
            cand_sids.append(sdefs[ld.back_side].sector_id)
        for sid in cand_sids:
            if 0 <= sid < len(secs) and secs[sid].role in door_roles:
                dist = math.hypot(mx, my)
                if dist < best_dist:
                    best_dist = dist
                    best_sid = sid
    if best_sid is not None:
        if best_sid in cam.open_doors:
            cam.open_doors.remove(best_sid)
        else:
            cam.open_doors.add(best_sid)
    return best_sid


def step_fps_camera(
    map_data: MapData,
    cam: FpsCamera,
    forward: float = 0.0,
    strafe: float = 0.0,
    yaw_deg: float = 0.0,
    pitch_delta: float = 0.0,
    z_delta: float = 0.0,
) -> FpsCamera:
    """Move camera with collision clearance against solid/impassable walls and <=24u step / >=56u headroom."""
    cam.angle_deg = (cam.angle_deg + yaw_deg) % 360.0
    cam.pitch = max(-0.45, min(0.45, cam.pitch + pitch_delta))
    if cam.noclip:
        if abs(forward) >= 1e-6 or abs(strafe) >= 1e-6:
            rad = math.radians(cam.angle_deg)
            fx, fy = math.cos(rad), math.sin(rad)
            rx, ry = fy, -fx
            cam.x += fx * forward + rx * strafe
            cam.y += fy * forward + ry * strafe
        if abs(z_delta) >= 1e-6:
            cam.z += z_delta
        return cam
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
            f_sid = sdefs[ld.front_side].sector_id
            fs_sec = secs[f_sid]
            if ld.back_side < 0:
                if _is_control_role(fs_sec.role):
                    continue
            else:
                b_sid = sdefs[ld.back_side].sector_id
                bs_sec = secs[b_sid]
                if _is_control_role(fs_sec.role) and _is_control_role(bs_sec.role):
                    continue
                if f_sid in cam.open_doors or b_sid in cam.open_doors:
                    continue
                if not (ld.flags & ML_IMPASSABLE):
                    continue
            v1 = verts[ld.v1]
            v2 = verts[ld.v2]
            if _dist2_pt_seg(tx, ty, v1.x, v1.y, v2.x, v2.y) < 14.0 * 14.0:
                return True
        t_fl, t_cl, t_role, t_sid = _find_sector_floor_ceil(map_data, tx, ty)
        if t_sid in cam.open_doors:
            return False
        if t_role != "door" and (t_fl - cur_fl > 24 or t_cl - t_fl < 56):
            if t_role not in ("trap_door", "remote_door", "boom_control", "udmf_control"):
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


def _build_line_cache(map_data: MapData) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    verts = map_data.vertices
    sdefs = map_data.sidedefs
    secs = map_data.sectors

    for ld in map_data.linedefs:
        fs = sdefs[ld.front_side]
        f_sid = fs.sector_id
        f_sec = secs[f_sid]
        two_sided = (ld.back_side >= 0) and bool(ld.flags & ML_TWO_SIDED)
        if two_sided:
            bs = sdefs[ld.back_side]
            b_sid = bs.sector_id
            b_sec = secs[b_sid]
            if _is_control_role(f_sec.role) and _is_control_role(b_sec.role):
                continue
            b_mid, b_up, b_lo, b_xoff, b_yoff = bs.middle_tex, bs.upper_tex, bs.lower_tex, bs.x_offset, bs.y_offset
        else:
            b_sid = -1
            if _is_control_role(f_sec.role):
                continue
            b_mid, b_up, b_lo, b_xoff, b_yoff = "-", "-", "-", 0, 0

        v1 = verts[ld.v1]
        v2 = verts[ld.v2]
        x1, y1, x2, y2 = float(v1.x), float(v1.y), float(v2.x), float(v2.y)
        dx, dy = x2 - x1, y2 - y1
        wlen = math.hypot(dx, dy)
        if wlen < 1e-4:
            continue
        is_ns = abs(dx) < abs(dy)
        lines.append({
            "x1": x1, "y1": y1, "dx": dx, "dy": dy, "len": wlen,
            "two_sided": two_sided,
            "f_sid": f_sid, "b_sid": b_sid,
            "kind": ld.kind,
            "special": ld.special,
            "key_color": ld.key_color,
            "is_ns": is_ns,
            "f_mid": fs.middle_tex, "f_up": fs.upper_tex, "f_lo": fs.lower_tex,
            "f_xoff": fs.x_offset, "f_yoff": fs.y_offset,
            "b_mid": b_mid, "b_up": b_up, "b_lo": b_lo,
            "b_xoff": b_xoff, "b_yoff": b_yoff,
        })
    return lines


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


def _cmap_index(light: int, dist: float, is_ns: bool = False) -> int:
    idx = int((255 - light) / 8.0 + dist / 145.0 + (2 if is_ns else 0))
    return 0 if idx < 0 else (31 if idx > 31 else idx)


def _tint_rgb(rgb: tuple[int, int, int], tint_hex: str) -> tuple[int, int, int]:
    if not tint_hex:
        return rgb
    tr, tg, tb = _hex_rgb(tint_hex)
    return (
        (rgb[0] * (160 + tr)) // 415,
        (rgb[1] * (160 + tg)) // 415,
        (rgb[2] * (160 + tb)) // 415,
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
    *,
    assets: Any = None,
    textured: bool = True,
) -> bytearray:
    """Render a 2.5D multi-tier portal raycast frame to packed RGB24 bytearray."""
    w = max(64, int(width))
    h = max(48, int(height))
    stride = w * 3
    buf = bytearray(w * h * 3)
    secs = map_data.sectors
    cache_key = (len(map_data.linedefs), len(secs), len(map_data.vertices))
    cached = getattr(map_data, "_fps_line_cache", None)
    if cached is not None and cached[0] == cache_key:
        lines = cached[1]
    else:
        lines = _build_line_cache(map_data)
        try:
            map_data._fps_line_cache = (cache_key, lines)  # type: ignore[attr-defined]
        except AttributeError:
            pass
    use_tex = bool(textured and assets is not None and getattr(assets, "has_assets", False))
    cmap_rgb = assets.colormap_rgb if use_tex else None
    sky_tex = assets.get_sky(map_data.game) if use_tex else None

    rad = math.radians(cam.angle_deg)
    fwd_x, fwd_y = math.cos(rad), math.sin(rad)
    right_x, right_y = fwd_y, -fwd_x
    half_fov_tan = math.tan(math.radians(max(30.0, min(110.0, cam.fov_deg)) * 0.5))
    focal = (w * 0.5) / half_fov_tan
    horizon = h * 0.5 + cam.pitch * h

    cur_fl, cur_cl, cur_role, cur_sid = _find_sector_floor_ceil(map_data, cam.x, cam.y)
    cur_sec = secs[cur_sid] if 0 <= cur_sid < len(secs) else None
    cur_theme = cur_sec.theme_name if cur_sec else map_data.theme
    cur_light = cur_sec.light if cur_sec else 160
    cur_tint = getattr(cur_sec, "light_color", "") if cur_sec else ""
    ceil_is_sky = bool(cur_sec and cur_sec.ceil_tex == SKY_FLAT)

    # Pre-fill sky/ceiling and floor backdrop per row
    ceil_base = _sector_palette_color(cur_role, cur_theme, is_floor=False)
    floor_base = _sector_palette_color(cur_role, cur_theme, is_floor=True)
    cur_fl_flat = assets.get_flat(cur_sec.floor_tex) if (use_tex and cur_sec) else None
    cur_cl_flat = assets.get_flat(cur_sec.ceil_tex) if (use_tex and cur_sec and not ceil_is_sky) else None

    def _draw_sky_col(col: int, y0: int, y1: int) -> None:
        if y1 < y0 or col < 0 or col >= w:
            return
        cy0 = 0 if y0 < 0 else y0
        cy1 = h - 1 if y1 >= h else y1
        if sky_tex is not None:
            sw, sh, scols = sky_tex
            col_ang = (cam.angle_deg - math.degrees(math.atan2(col - w * 0.5, focal))) % 360.0
            sx = int((col_ang / 90.0) * sw) % sw
            scol = scols[sx]
            pal = assets.palette
            idx = cy0 * stride + col * 3
            h_den = max(1.0, h * 0.65)
            for y in range(cy0, cy1 + 1):
                sy = int((y / h_den) * sh) % sh
                pi = scol[sy]
                r, g, b = pal[pi] if pi >= 0 else (28, 36, 54)
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                idx += stride
        else:
            idx = cy0 * stride + col * 3
            h_den = max(1.0, horizon)
            for y in range(cy0, cy1 + 1):
                r, g, b = _sky_color(cur_theme, y / h_den)
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                idx += stride

    # Fast initial backdrop (flat gradient or textured rows of player's current sector)
    if use_tex and (cur_fl_flat is not None or cur_cl_flat is not None or sky_tex is not None):
        ray_lx = fwd_x - right_x * half_fov_tan
        ray_ly = fwd_y - right_y * half_fov_tan
        ray_rx = fwd_x + right_x * half_fov_tan
        ray_ry = fwd_y + right_y * half_fov_tan
        step_dx = (ray_rx - ray_lx) / w
        step_dy = (ray_ry - ray_ly) / w
        pal = assets.palette
        for y in range(h):
            row_start = y * stride
            if y < horizon:
                if ceil_is_sky:
                    if sky_tex is not None:
                        continue  # Filled per-column right after
                    r, g, b = _sky_color(cur_theme, y / max(1.0, horizon))
                    buf[row_start : row_start + stride] = bytes((r, g, b)) * w
                elif cur_cl_flat is not None:
                    row_dist = (max(8.0, cur_cl - cam.z) * focal) / max(0.5, horizon - y)
                    row_lut = cmap_rgb[_cmap_index(cur_light, row_dist)]
                    fx = cam.x + row_dist * ray_lx
                    fy = cam.y + row_dist * ray_ly
                    fx_s = row_dist * step_dx
                    fy_s = row_dist * step_dy
                    idx = row_start
                    for _x in range(w):
                        ci = cur_cl_flat[((int(fy) & 63) << 6) | (int(fx) & 63)]
                        r, g, b = row_lut[ci]
                        buf[idx] = r
                        buf[idx + 1] = g
                        buf[idx + 2] = b
                        idx += 3
                        fx += fx_s
                        fy += fy_s
                else:
                    dist = (max(16.0, cur_cl - cam.z) * focal) / max(1.0, horizon - y)
                    r, g, b = _shade_rgb(ceil_base, cur_light, dist)
                    buf[row_start : row_start + stride] = bytes((r, g, b)) * w
            else:
                if cur_fl_flat is not None:
                    row_dist = (max(8.0, cam.z - cur_fl) * focal) / max(0.5, y - horizon)
                    row_lut = cmap_rgb[_cmap_index(cur_light, row_dist)]
                    fx = cam.x + row_dist * ray_lx
                    fy = cam.y + row_dist * ray_ly
                    fx_s = row_dist * step_dx
                    fy_s = row_dist * step_dy
                    idx = row_start
                    for _x in range(w):
                        ci = cur_fl_flat[((int(fy) & 63) << 6) | (int(fx) & 63)]
                        r, g, b = row_lut[ci]
                        buf[idx] = r
                        buf[idx + 1] = g
                        buf[idx + 2] = b
                        idx += 3
                        fx += fx_s
                        fy += fy_s
                else:
                    dist = (max(16.0, cam.z - cur_fl) * focal) / max(1.0, y - horizon)
                    r, g, b = _shade_rgb(floor_base, cur_light, dist)
                    buf[row_start : row_start + stride] = bytes((r, g, b)) * w
        if ceil_is_sky and sky_tex is not None:
            hy_max = max(0, min(h - 1, int(horizon)))
            for col in range(w):
                _draw_sky_col(col, 0, hy_max)
    else:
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
            row_start = y * stride
            buf[row_start : row_start + stride] = bytes((r, g, b)) * w

    z_buffer = [1e9] * w
    y_top_clip = [0] * w
    y_bot_clip = [h - 1] * w
    col_occluders: list[list[tuple[float, int, int]]] = [[] for _ in range(w)]
    translucent_spans: list[tuple[float, int, int, int, tuple[int, int, int]]] = []

    # Project line endpoints to camera space with perspective-correct U coordinates
    proj_lines: list[tuple[float, float, float, float, float, float, float, float, dict[str, Any]]] = []
    near_z = 4.0
    for ln in lines:
        x1, y1, dx, dy, wlen = ln["x1"], ln["y1"], ln["dx"], ln["dy"], ln["len"]
        x2, y2 = x1 + dx, y1 + dy
        rx1, ry1 = x1 - cam.x, y1 - cam.y
        rx2, ry2 = x2 - cam.x, y2 - cam.y
        cz1 = rx1 * fwd_x + ry1 * fwd_y
        cz2 = rx2 * fwd_x + ry2 * fwd_y
        if cz1 < near_z and cz2 < near_z:
            continue
        cx1 = rx1 * right_x + ry1 * right_y
        cx2 = rx2 * right_x + ry2 * right_y
        u1, u2 = 0.0, wlen
        if cz1 < near_z:
            t = (near_z - cz1) / (cz2 - cz1)
            cx1 = cx1 + (cx2 - cx1) * t
            u1 = u1 + (u2 - u1) * t
            cz1 = near_z
        elif cz2 < near_z:
            t = (near_z - cz2) / (cz1 - cz2)
            cx2 = cx2 + (cx1 - cx2) * t
            u2 = u2 + (u1 - u2) * t
            cz2 = near_z

        sx1 = w * 0.5 + (cx1 / cz1) * focal
        sx2 = w * 0.5 + (cx2 / cz2) * focal
        if sx1 > sx2:
            sx1, sx2 = sx2, sx1
            cz1, cz2 = cz2, cz1
            u1, u2 = u2, u1
        if sx2 < 0 or sx1 >= w:
            continue
        proj_lines.append((min(cz1, cz2), (cz1 + cz2) * 0.5, sx1, sx2, cz1, cz2, u1, u2, ln))

    proj_lines.sort(key=lambda it: (it[0], it[1]))

    def _fill_col(col: int, y0: int, y1: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
        if y1 < y0 or col < 0 or col >= w:
            return
        cy0 = 0 if y0 < 0 else y0
        cy1 = h - 1 if y1 >= h else y1
        r, g, b = rgb
        if alpha >= 0.999:
            idx = cy0 * stride + col * 3
            for _y in range(cy0, cy1 + 1):
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                idx += stride
        else:
            inv = 1.0 - alpha
            idx = cy0 * stride + col * 3
            for _y in range(cy0, cy1 + 1):
                buf[idx] = int(buf[idx] * inv + r * alpha)
                buf[idx + 1] = int(buf[idx + 1] * inv + g * alpha)
                buf[idx + 2] = int(buf[idx + 2] * inv + b * alpha)
                idx += stride

    def _fill_tex_wall(
        col: int,
        wy0: int,
        wy1: int,
        yt_full: int,
        yb_full: int,
        tex: tuple[int, int, list[list[int]]],
        u_world: float,
        xoff: int,
        yoff: int,
        z: float,
        light: int,
        is_ns: bool,
        tint_hex: str,
        world_top_z: float,
        world_bot_z: float,
    ) -> None:
        cy0 = 0 if wy0 < 0 else wy0
        cy1 = h - 1 if wy1 >= h else wy1
        if cy1 < cy0:
            return
        tw, th, tcols = tex
        tx = int(u_world + xoff) % tw
        tcol = tcols[tx]
        lut = cmap_rgb[_cmap_index(light, z, is_ns)]
        span_px = max(1.0, float(yb_full - yt_full))
        span_z = max(1.0, float(world_top_z - world_bot_z))
        z_per_px = span_z / span_px
        idx = cy0 * stride + col * 3
        if tint_hex:
            tr, tg, tb = _hex_rgb(tint_hex)
            rm = 160 + tr
            gm = 160 + tg
            bm = 160 + tb
            for y in range(cy0, cy1 + 1):
                v_world = (y - yt_full) * z_per_px + yoff
                pi = tcol[int(v_world) % th]
                if pi >= 0:
                    r, g, b = lut[pi]
                    buf[idx] = (r * rm) // 415
                    buf[idx + 1] = (g * gm) // 415
                    buf[idx + 2] = (b * bm) // 415
                idx += stride
        else:
            for y in range(cy0, cy1 + 1):
                v_world = (y - yt_full) * z_per_px + yoff
                pi = tcol[int(v_world) % th]
                if pi >= 0:
                    r, g, b = lut[pi]
                    buf[idx] = r
                    buf[idx + 1] = g
                    buf[idx + 2] = b
                idx += stride

    inv_row_denom: list[float] = [
        1.0 / (abs(y - horizon) if abs(y - horizon) > 0.5 else 0.5)
        for y in range(h)
    ]

    def _fill_flat_span(
        col: int,
        y0: int,
        y1: int,
        plane_z: float,
        flat_bytes: bytes | None,
        fallback_rgb: tuple[int, int, int],
        light: int,
        col_dir_x: float,
        col_dir_y: float,
        tint_hex: str,
    ) -> None:
        if y1 < y0:
            return
        cy0 = 0 if y0 < 0 else y0
        cy1 = h - 1 if y1 >= h else y1
        if cy1 < cy0:
            return
        if flat_bytes is None or cmap_rgb is None:
            _fill_col(col, cy0, cy1, fallback_rgb)
            return
        dz = plane_z - cam.z
        abs_dz = abs(dz)
        if abs_dz < 0.5:
            _fill_col(col, cy0, cy1, fallback_rgb)
            return
        idx = cy0 * stride + col * 3
        cam_x = cam.x
        cam_y = cam.y
        dz_f = abs_dz * focal
        base_lt = (255 - light) * 0.125
        if tint_hex:
            tr, tg, tb = _hex_rgb(tint_hex)
            rm, gm, bm = 160 + tr, 160 + tg, 160 + tb
            for y in range(cy0, cy1 + 1):
                dist = dz_f * inv_row_denom[y]
                wx = cam_x + col_dir_x * dist
                wy = cam_y + col_dir_y * dist
                pi = flat_bytes[((int(wy) & 63) << 6) | (int(wx) & 63)]
                ci = int(base_lt + dist * 0.00689655)
                r, g, b = cmap_rgb[0 if ci < 0 else (31 if ci > 31 else ci)][pi]
                buf[idx] = (r * rm) // 415
                buf[idx + 1] = (g * gm) // 415
                buf[idx + 2] = (b * bm) // 415
                idx += stride
        else:
            for y in range(cy0, cy1 + 1):
                dist = dz_f * inv_row_denom[y]
                wx = cam_x + col_dir_x * dist
                wy = cam_y + col_dir_y * dist
                pi = flat_bytes[((int(wy) & 63) << 6) | (int(wx) & 63)]
                ci = int(base_lt + dist * 0.00689655)
                r, g, b = cmap_rgb[0 if ci < 0 else (31 if ci > 31 else ci)][pi]
                buf[idx] = r
                buf[idx + 1] = g
                buf[idx + 2] = b
                idx += stride

    # Pre-cache per-column ray direction vectors for perspective flat mapping
    col_dirs: list[tuple[float, float]] = [
        (
            fwd_x + right_x * ((col - w * 0.5) / focal),
            fwd_y + right_y * ((col - w * 0.5) / focal),
        )
        for col in range(w)
    ]

    for _minz, _midz, sx1, sx2, cz1, cz2, u1, u2, ln in proj_lines:
        two_sided = ln["two_sided"]
        f_sec = secs[ln["f_sid"]]
        b_sec = secs[ln["b_sid"]] if two_sided and 0 <= ln["b_sid"] < len(secs) else None
        kind = ln["kind"]
        special = ln["special"]
        key_col = ln["key_color"]
        is_ns = ln["is_ns"]

        span_x = sx2 - sx1
        if span_x < 0.25:
            continue
        col0 = max(0, int(math.floor(sx1)))
        col1 = min(w - 1, int(math.ceil(sx2)))
        inv_z1 = 1.0 / cz1
        inv_z2 = 1.0 / cz2
        u1_z = u1 * inv_z1
        u2_z = u2 * inv_z2

        if not two_sided or b_sec is None:
            base_w = _wall_color(kind, f_sec.theme_name, key_col, is_upper=False)
            w_tex = assets.get_wall_texture(ln["f_mid"]) if use_tex else None
            fl_flat = assets.get_flat(f_sec.floor_tex) if use_tex else None
            cl_flat = assets.get_flat(f_sec.ceil_tex) if (use_tex and f_sec.ceil_tex != SKY_FLAT) else None
            fl = f_sec.floor_h
            cl = f_sec.ceil_h
            lt_lvl = f_sec.light
            tint = getattr(f_sec, "light_color", "")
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
                cdx, cdy = col_dirs[col]
                if yt > tc:
                    if sky_top:
                        _draw_sky_col(col, tc, min(bc, yt - 1))
                    else:
                        _fill_flat_span(col, tc, min(bc, yt - 1), cl, cl_flat, _shade_rgb(cl_col, lt_lvl, z * 1.15), lt_lvl, cdx, cdy, tint)
                if yb < bc:
                    _fill_flat_span(col, max(tc, yb + 1), bc, fl, fl_flat, _shade_rgb(fl_col, lt_lvl, z * 1.15), lt_lvl, cdx, cdy, tint)
                wy0 = max(tc, yt)
                wy1 = min(bc, yb)
                if wy1 >= wy0:
                    if w_tex is not None:
                        uw = (u1_z + (u2_z - u1_z) * t) * z
                        _fill_tex_wall(col, wy0, wy1, yt, yb, w_tex, uw, ln["f_xoff"], ln["f_yoff"], z, lt_lvl, is_ns, tint, cl, fl)
                    else:
                        wcol = _tint_rgb(_shade_rgb(base_w, lt_lvl, z, is_ns=is_ns), tint)
                        _fill_col(col, wy0, wy1, wcol)
                        if wy1 - wy0 >= 4:
                            trim = (max(8, wcol[0] // 2), max(8, wcol[1] // 2), max(10, wcol[2] // 2))
                            _fill_col(col, wy0, wy0, trim)
                            _fill_col(col, wy1, wy1, trim)
                y_top_clip[col] = bc + 1
                y_bot_clip[col] = tc - 1
                z_buffer[col] = z
        else:
            vx_c = cam.x - ln["x1"]
            vy_c = cam.y - ln["y1"]
            cross = ln["dx"] * vy_c - ln["dy"] * vx_c
            if cross <= 0:
                near_sid, far_sid = ln["f_sid"], ln["b_sid"]
                near_s, far_s = f_sec, b_sec
                n_up, n_lo, n_mid, n_xoff, n_yoff = ln["f_up"], ln["f_lo"], ln["f_mid"], ln["f_xoff"], ln["f_yoff"]
                far_up = ln["b_up"]
            else:
                near_sid, far_sid = ln["b_sid"], ln["f_sid"]
                near_s, far_s = b_sec, f_sec
                n_up, n_lo, n_mid, n_xoff, n_yoff = ln["b_up"], ln["b_lo"], ln["b_mid"], ln["b_xoff"], ln["b_yoff"]
                far_up = ln["f_up"]

            near_cl_eff = max(near_s.ceil_h, near_s.floor_h + 112) if near_sid in cam.open_doors else near_s.ceil_h
            far_cl_eff = max(far_s.ceil_h, far_s.floor_h + 112) if far_sid in cam.open_doors else far_s.ceil_h
            up_col = _wall_color(kind, near_s.theme_name, key_col, is_upper=True)
            lo_col = _wall_color(kind, near_s.theme_name, key_col, is_upper=False)
            up_tex = assets.get_wall_texture(n_up) if use_tex else None
            lo_tex = assets.get_wall_texture(n_lo) if use_tex else None
            mid_tex = assets.get_wall_texture(n_mid) if use_tex else None
            door_tex = up_tex or mid_tex or (assets.get_wall_texture(far_up) if use_tex else None)
            fl_flat = assets.get_flat(near_s.floor_tex) if use_tex else None
            cl_flat = assets.get_flat(near_s.ceil_tex) if (use_tex and near_s.ceil_tex != SKY_FLAT) else None
            both_sky = (near_s.ceil_tex == SKY_FLAT and far_s.ceil_tex == SKY_FLAT)
            is_trans = (special == SPECIAL_BOOM_TRANSLUCENT or kind == "window_translucent")
            open_fl = max(near_s.floor_h, far_s.floor_h)
            open_cl = min(near_cl_eff, far_cl_eff)
            door_opened = (near_sid in cam.open_doors) or (far_sid in cam.open_doors)
            is_closed_door = (not door_opened) and (far_s.role == "door" or near_s.role == "door") and (far_cl_eff <= far_s.floor_h or near_cl_eff <= near_s.floor_h)
            lt_lvl = max(near_s.light, far_s.light)
            tint = getattr(near_s, "light_color", "")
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

                yt_near = int(horizon - (near_cl_eff - cam.z) * focal * inv_z)
                yb_near = int(horizon - (near_s.floor_h - cam.z) * focal * inv_z)
                yt_open = int(horizon - (open_cl - cam.z) * focal * inv_z)
                yb_open = int(horizon - (open_fl - cam.z) * focal * inv_z)
                cdx, cdy = col_dirs[col]

                if yt_near > tc:
                    if near_s.ceil_tex == SKY_FLAT:
                        _draw_sky_col(col, tc, min(bc, yt_near - 1))
                    else:
                        _fill_flat_span(col, tc, min(bc, yt_near - 1), near_cl_eff, cl_flat, _shade_rgb(cl_col, near_s.light, z * 1.15), near_s.light, cdx, cdy, tint)
                    tc = max(tc, yt_near)
                if yb_near < bc:
                    _fill_flat_span(col, max(tc, yb_near + 1), bc, near_s.floor_h, fl_flat, _shade_rgb(fl_col, near_s.light, z * 1.15), near_s.light, cdx, cdy, tint)
                    bc = min(bc, yb_near)

                uw = (u1_z + (u2_z - u1_z) * t) * z
                if is_closed_door:
                    if door_tex is not None:
                        _fill_tex_wall(col, tc, bc, yt_near, yb_near, door_tex, uw, n_xoff, n_yoff, z, lt_lvl, is_ns, tint, near_cl_eff, near_s.floor_h)
                    else:
                        _fill_col(col, tc, bc, _tint_rgb(_shade_rgb(up_col, lt_lvl, z, is_ns=is_ns), tint))
                    y_top_clip[col] = bc + 1
                    y_bot_clip[col] = tc - 1
                    z_buffer[col] = z
                    continue

                if not both_sky and yt_open > tc:
                    uy1 = min(bc, yt_open)
                    if up_tex is not None:
                        _fill_tex_wall(col, tc, uy1, yt_near, yt_open, up_tex, uw, n_xoff, n_yoff, z, lt_lvl, is_ns, tint, near_cl_eff, open_cl)
                    else:
                        _fill_col(col, tc, uy1, _tint_rgb(_shade_rgb(up_col, lt_lvl, z, is_ns=is_ns), tint))
                    col_occluders[col].append((z, tc, uy1))
                    tc = max(tc, uy1 + 1)

                if yb_open < bc:
                    ly0 = max(tc, yb_open)
                    if lo_tex is not None:
                        _fill_tex_wall(col, ly0, bc, yb_open, yb_near, lo_tex, uw, n_xoff, n_yoff, z, lt_lvl, is_ns, tint, open_fl, near_s.floor_h)
                    else:
                        _fill_col(col, ly0, bc, _tint_rgb(_shade_rgb(lo_col, lt_lvl, z, is_ns=is_ns), tint))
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

    # Draw z-buffered billboarded Things (real Doom sprites when assets available!)
    bx0, by0, bx1, by1 = map_data.bounds
    sprites: list[tuple[float, float, float, float, tuple[int, int, int], str, float, float, int]] = []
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
        sprites.append((cz, sx, float(tdef.radius), float(tdef.height), _hex_rgb(tdef.color), tdef.category, float(th.x), float(th.y), int(th.type_id)))

    sprites.sort(key=lambda s: -s[0])
    for cz, sx, rad_w, h_w, rgb, cat, tx_w, ty_w, type_id in sprites:
        inv_z = 1.0 / cz
        s_fl, _s_cl, _sr, s_sid = _find_sector_floor_ceil(map_data, tx_w, ty_w)
        s_light = secs[s_sid].light if 0 <= s_sid < len(secs) else 192
        spr_patch = assets.get_sprite(type_id) if use_tex else None

        y_bot = int(horizon - (s_fl - cam.z) * focal * inv_z)
        if spr_patch is not None:
            pw, ph, pcols = spr_patch
            spr_h = max(4.0, float(ph) * focal * inv_z)
            spr_w = max(3.0, float(pw) * focal * inv_z)
            y_top = int(y_bot - spr_h)
            x0 = max(0, int(sx - spr_w * 0.5))
            x1 = min(w - 1, int(sx + spr_w * 0.5))
            lut = cmap_rgb[_cmap_index(max(128, s_light), cz)]
            s_left = sx - spr_w * 0.5
            for col in range(x0, x1 + 1):
                if cz >= z_buffer[col]:
                    continue
                cy0 = max(0, y_top)
                cy1 = min(h - 1, y_bot)
                for oz, oy0, oy1 in col_occluders[col]:
                    if oz >= cz:
                        continue
                    if oy0 <= cy0 and oy1 >= cy0:
                        cy0 = oy1 + 1
                    elif oy0 <= cy1 and oy1 >= cy1:
                        cy1 = oy0 - 1
                    if cy0 > cy1:
                        break
                if cy0 > cy1:
                    continue
                p_u = int(((col - s_left) / max(1.0, spr_w)) * pw)
                if p_u < 0 or p_u >= pw:
                    continue
                pcol = pcols[p_u]
                idx = cy0 * stride + col * 3
                for y in range(cy0, cy1 + 1):
                    p_v = int(((y - y_top) / max(1.0, spr_h)) * ph)
                    if 0 <= p_v < ph:
                        pi = pcol[p_v]
                        if pi >= 0:
                            r, g, b = lut[pi]
                            buf[idx] = r
                            buf[idx + 1] = g
                            buf[idx + 2] = b
                    idx += stride
        else:
            spr_h = max(3.0, h_w * focal * inv_z)
            spr_w = max(2.0, rad_w * 1.45 * focal * inv_z)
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
                for oz, oy0, oy1 in col_occluders[col]:
                    if oz >= cz:
                        continue
                    if oy0 <= cy0 and oy1 >= cy0:
                        cy0 = oy1 + 1
                    elif oy0 <= cy1 and oy1 >= cy1:
                        cy1 = oy0 - 1
                    if cy0 > cy1:
                        break
                if cy0 > cy1:
                    continue
                if col == x0 or col == x1:
                    _fill_col(col, cy0, cy1, outline)
                else:
                    _fill_col(col, cy0, cy1, shaded)
                    if cy1 - cy0 >= 4:
                        _fill_col(col, cy0, cy0, outline)
                        _fill_col(col, cy1, cy1, outline)

    # Phase 25 / Phase 30: Project elevated UDMF 3D floor / overpass slabs & translucent water pools
    for f3d in getattr(map_data, "udmf_3d_floors", ()):
        fz_lo = float(f3d.get("floor_z", 72))
        fz_hi = float(f3d.get("ceil_z", fz_lo + 16))
        is_ov = bool(f3d.get("is_overpass"))
        is_water = bool(f3d.get("is_water") or int(f3d.get("floor_type", 1)) == 2)
        if is_water:
            slab_rgb, trim_rgb = (34, 139, 230), (116, 192, 252)
            slab_alpha, trim_alpha = 0.48, 0.72
        else:
            slab_rgb = (78, 205, 196) if is_ov else (100, 223, 223)
            trim_rgb = (24, 62, 74)
            slab_alpha, trim_alpha = 0.84, 0.92
        for rx0, ry0, rx1, ry1 in f3d.get("rects", ()):
            faces = (
                (rx0, ry0, rx1, ry0),
                (rx1, ry0, rx1, ry1),
                (rx1, ry1, rx0, ry1),
                (rx0, ry1, rx0, ry0),
            )
            for ax, ay, bx, by in faces:
                arx, ary = ax - cam.x, ay - cam.y
                brx, bry = bx - cam.x, by - cam.y
                cz1 = arx * fwd_x + ary * fwd_y
                cz2 = brx * fwd_x + bry * fwd_y
                if cz1 < near_z and cz2 < near_z:
                    continue
                cx1 = arx * right_x + ary * right_y
                cx2 = brx * right_x + bry * right_y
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
                span = sx2 - sx1
                if span < 0.5 or sx2 < 0 or sx1 >= w:
                    continue
                c0 = max(0, int(math.floor(sx1)))
                c1 = min(w - 1, int(math.ceil(sx2)))
                iz1, iz2 = 1.0 / cz1, 1.0 / cz2
                for col in range(c0, c1 + 1):
                    tt = max(0.0, min(1.0, (col - sx1) / span))
                    iz = iz1 + (iz2 - iz1) * tt
                    z = 1.0 / iz
                    if z >= z_buffer[col]:
                        continue
                    yt = int(horizon - (fz_hi - cam.z) * focal * iz)
                    yb = int(horizon - (fz_lo - cam.z) * focal * iz)
                    cy0 = 0 if yt < 0 else yt
                    cy1 = h - 1 if yb >= h else yb
                    if cy1 < cy0:
                        continue
                    _fill_col(col, cy0, cy1, slab_rgb, alpha=slab_alpha)
                    if cy1 - cy0 >= 2:
                        _fill_col(col, cy0, cy0, trim_rgb, alpha=trim_alpha)
                        _fill_col(col, cy1, cy1, trim_rgb, alpha=trim_alpha)

    # Phase 25: Additive colored glow orbs for UDMF dynamic point lights (9800-9802)
    for th in map_data.things:
        if th.type_id not in (9800, 9801, 9802):
            continue
        rx, ry = th.x - cam.x, th.y - cam.y
        cz = rx * fwd_x + ry * fwd_y
        if cz < 8.0 or cz > 1600.0:
            continue
        cx_s = rx * right_x + ry * right_y
        sx = w * 0.5 + (cx_s / cz) * focal
        if sx < -40 or sx >= w + 40:
            continue
        fl_t, _cl_t, _rt, _st = _find_sector_floor_ceil(map_data, th.x, th.y)
        lz = fl_t + float(getattr(th, "z_height", 28) or 28)
        sy = horizon - (lz - cam.z) * focal / cz
        u_args = getattr(th, "udmf_args", ()) or ()
        lr, lg, lb = (int(u_args[0]), int(u_args[1]), int(u_args[2])) if len(u_args) >= 3 else (255, 224, 128)
        rad_px = max(3, min(28, int(22.0 * focal / cz)))
        x0, x1 = max(0, int(sx - rad_px)), min(w - 1, int(sx + rad_px))
        y0, y1 = max(0, int(sy - rad_px)), min(h - 1, int(sy + rad_px))
        r2_max = float(rad_px * rad_px)
        for col in range(x0, x1 + 1):
            if cz >= z_buffer[col]:
                continue
            dxp = col - sx
            for yy in range(y0, y1 + 1):
                d2 = dxp * dxp + (yy - sy) * (yy - sy)
                if d2 < r2_max:
                    att = (1.0 - d2 / r2_max) * 0.42
                    idx = yy * stride + col * 3
                    nv_r = buf[idx] + int(lr * att)
                    nv_g = buf[idx + 1] + int(lg * att)
                    nv_b = buf[idx + 2] + int(lb * att)
                    buf[idx] = 255 if nv_r > 255 else nv_r
                    buf[idx + 1] = 255 if nv_g > 255 else nv_g
                    buf[idx + 2] = 255 if nv_b > 255 else nv_b

    # Blend translucent Boom 260 glass windows back-to-front
    translucent_spans.sort(key=lambda sp: -sp[0])
    for tz, col, ty0, ty1, rgb in translucent_spans:
        if tz < z_buffer[col]:
            _fill_col(col, ty0, ty1, rgb, alpha=0.38)

    return buf


def render_fps_ppm(
    map_data: MapData,
    cam: FpsCamera,
    width: int = 320,
    height: int = 200,
    *,
    assets: Any = None,
    textured: bool = True,
) -> bytes:
    """Render FPS frame as binary P6 PPM bytes suitable for native tk.PhotoImage(data=...)."""
    rgb = render_fps_rgb(map_data, cam, width=width, height=height, assets=assets, textured=textured)
    header = f"P6\n{int(width)} {int(height)}\n255\n".encode("ascii")
    return header + bytes(rgb)


def draw_fps_canvas(
    canvas: tk.Canvas,
    map_data: MapData,
    cam: FpsCamera,
    *,
    render_w: int = 320,
    render_h: int = 190,
    assets: Any = None,
    textured: bool = True,
    show_hud: bool = True,
) -> None:
    """Render interactive FPS frame onto a Tkinter Canvas with crosshair, Doom HUD strip, and radar minimap."""
    import time

    cw = max(200, int(canvas.winfo_width() or 640))
    ch = max(160, int(canvas.winfo_height() or 420))
    canvas.delete("all")

    t0 = time.perf_counter()
    ppm = render_fps_ppm(map_data, cam, width=render_w, height=render_h, assets=assets, textured=textured)
    ms = (time.perf_counter() - t0) * 1000.0
    img = tk.PhotoImage(data=ppm)
    zoom_x = max(1, cw // render_w)
    zoom_y = max(1, ch // render_h)
    z = max(1, min(zoom_x, zoom_y, 3))
    if z > 1:
        img = img.zoom(z, z)
    canvas._fps_photo = img  # type: ignore[attr-defined]
    canvas.create_image(cw // 2, ch // 2, image=img, anchor="center")

    cx, cy = cw // 2, ch // 2
    canvas.create_line(cx - 8, cy, cx + 8, cy, fill="#f2b84b", width=1)
    canvas.create_line(cx, cy - 8, cx, cy + 8, fill="#f2b84b", width=1)

    if show_hud:
        fl_h, cl_h, role, sid = _find_sector_floor_ceil(map_data, cam.x, cam.y)
        sec = map_data.sectors[sid] if 0 <= sid < len(map_data.sectors) else None
        lt_val = sec.light if sec else 160
        l_col = getattr(sec, "light_color", "") if sec else ""
        has_3df = bool(sec and sec.tag and any(int(f.get("target_tag", -1)) == sec.tag for f in getattr(map_data, "udmf_3d_floors", ())))
        rm_name = role.upper()
        for rm in map_data.rooms:
            if rm.x0 <= cam.x <= rm.x1 and rm.y0 <= cam.y <= rm.y1:
                rm_name = rm.name
                break
        is_tex = bool(textured and assets is not None and getattr(assets, "has_assets", False))
        mode_tag = "TEX" if is_tex else "FLAT"
        badge_3df = "  [3DF]" if has_3df else ""
        badge_nc = "  [NOCLIP]" if cam.noclip else ""
        badge_op = f"  [OPEN:{len(cam.open_doors)}]" if cam.open_doors else ""
        canvas.create_rectangle(0, ch - 42, cw, ch, fill="#0e1118", outline="#384152")
        canvas.create_line(0, ch - 21, cw, ch - 21, fill="#222836")
        row1 = (
            f"[{mode_tag}] {rm_name} ({role})  |  FL {fl_h}  CL {cl_h}  LT {lt_val}{badge_3df}{badge_nc}{badge_op}  |  {ms:.0f} ms"
        )
        canvas.create_text(10, ch - 31, text=row1, anchor="w", fill="#f2b84b", font=("DejaVu Sans Mono", 8, "bold"))
        if l_col:
            canvas.create_rectangle(cw - 24, ch - 37, cw - 10, ch - 25, fill=l_col, outline="#ffffff")
        row2 = (
            f"Pos ({int(cam.x)}, {int(cam.y)}, z={int(cam.z)})  Yaw {int(cam.angle_deg) % 360}°   "
            "•  WASD Move  •  Q/E Turn  •  Space Door  •  N Fly  •  T Tex  •  H HUD"
        )
        canvas.create_text(10, ch - 10, text=row2, anchor="w", fill="#d5dce8", font=("DejaVu Sans Mono", 8))

    # Top-right corner minimap radar
    rw = 112
    rh = 112
    rx0, ry0 = cw - rw - 10, 10
    canvas.create_rectangle(rx0, ry0, rx0 + rw, ry0 + rh, fill="#0b0d12", outline="#3c465a", width=1)
    rad_scale = 0.09
    rcx, rcy = rx0 + rw * 0.5, ry0 + rh * 0.5
    verts = map_data.vertices
    secs = map_data.sectors
    sdefs = map_data.sidedefs
    for ld in map_data.linedefs:
        if ld.back_side >= 0:
            continue
        if _is_control_role(secs[sdefs[ld.front_side].sector_id].role):
            continue
        v1, v2 = verts[ld.v1], verts[ld.v2]
        x1 = rcx + (v1.x - cam.x) * rad_scale
        y1 = rcy - (v1.y - cam.y) * rad_scale
        x2 = rcx + (v2.x - cam.x) * rad_scale
        y2 = rcy - (v2.y - cam.y) * rad_scale
        if (rx0 <= x1 <= rx0 + rw or rx0 <= x2 <= rx0 + rw) and (ry0 <= y1 <= ry0 + rh or ry0 <= y2 <= ry0 + rh):
            canvas.create_line(
                max(rx0 + 1, min(rx0 + rw - 1, x1)),
                max(ry0 + 1, min(ry0 + rh - 1, y1)),
                max(rx0 + 1, min(rx0 + rw - 1, x2)),
                max(ry0 + 1, min(ry0 + rh - 1, y2)),
                fill="#7f8ea8",
            )
    ang = math.radians(cam.angle_deg)
    hf = math.radians(cam.fov_deg * 0.5)
    for da in (-hf, hf):
        lx = rcx + math.cos(ang + da) * 24
        ly = rcy - math.sin(ang + da) * 24
        canvas.create_line(rcx, rcy, lx, ly, fill="#f2b84b")
    canvas.create_oval(rcx - 3, rcy - 3, rcx + 3, rcy + 3, fill="#39ff14", outline="#000000")


def render_fps_png(
    map_data: MapData,
    cam: FpsCamera,
    out_path: str | Path,
    width: int = 960,
    height: int = 600,
    *,
    assets: Any = None,
    textured: bool = True,
) -> Path:
    """Render a high-resolution FPS 3D preview PNG (uses Pillow if available, else PPM fallback)."""
    rgb = render_fps_rgb(map_data, cam, width=width, height=height, assets=assets, textured=textured)
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image

        im = Image.frombytes("RGB", (int(width), int(height)), bytes(rgb))
        im.save(dest, format="PNG")
    except ImportError:
        header = f"P6\n{int(width)} {int(height)}\n255\n".encode("ascii")
        dest.write_bytes(header + bytes(rgb))
    return dest
