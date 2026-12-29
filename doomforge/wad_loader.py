"""External Doom I/II PWAD/IWAD and UDMF inspector loader (Phase 23).

Loads any binary Doom or UDMF WAD into DoomForge's `GeneratedWad` / `MapData` model so it
can be previewed in 2D, Iso 3D, and Textured FPS 3D, analyzed by Playability Diagnostics,
checked by `verify_walkability()`, and exported as a 1920x1080 Map Sheet PNG.
"""

from __future__ import annotations

import re
import struct
from collections import defaultdict
from pathlib import Path
from typing import Any

from .bsp import CompiledBsp
from .config import MapConfig
from .diagnostics import analyze_map
from .generator import GeneratedMap, GeneratedWad
from .map_data import (
    GenerationStats,
    Linedef,
    MTF_AMBUSH,
    MTF_EASY,
    MTF_HARD,
    MTF_MEDIUM,
    MTF_MULTIPLAYER,
    MapData,
    RoomMeta,
    Sector,
    Sidedef,
    Thing,
    Vertex,
)
from .themes import SKY_FLAT
from .things_catalog import get_thing_def
from .udmf import parse_udmf_textmap
from .wad import MAP_LUMP_ORDER, read_wad_directory

_MAP_HEADER_RE = re.compile(r"^(MAP\d\d|E[1-4]M[1-9])$", re.IGNORECASE)


def _clean_lump_str(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()


def _guess_sector_role(sec: Sector, sid: int, exit_sids: set[int], door_sids: set[int]) -> str:
    if sid in exit_sids:
        return "exit"
    if sid in door_sids or (sec.ceil_h == sec.floor_h and sec.floor_h >= 0):
        return "door"
    if sec.special == 9:
        return "secret"
    if sec.special in (5, 7, 16) or any(k in sec.floor_tex.upper() for k in ("NUKAGE", "LAVA", "BLOOD", "SLIME")):
        return "hazard"
    if sec.ceil_tex.upper() == SKY_FLAT:
        return "outdoor"
    return "room"


def _trace_sector_iso_polys(
    verts: list[Vertex],
    sdefs: list[Sidedef],
    lds: list[Linedef],
    sectors: list[Sector],
) -> list[dict[str, Any]]:
    """Build approximate 2D/Iso floor polygons per sector via directed boundary edge chaining."""
    sec_edges: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for ld in lds:
        if not (0 <= ld.front_side < len(sdefs)):
            continue
        f_sid = sdefs[ld.front_side].sector_id
        sec_edges[f_sid].append((ld.v1, ld.v2))
        if 0 <= ld.back_side < len(sdefs):
            b_sid = sdefs[ld.back_side].sector_id
            if b_sid != f_sid:
                sec_edges[b_sid].append((ld.v2, ld.v1))

    polys: list[dict[str, Any]] = []
    for sid, edges in sec_edges.items():
        if not edges or not (0 <= sid < len(sectors)):
            continue
        sec = sectors[sid]
        adj: dict[int, list[int]] = defaultdict(list)
        for u, v in edges:
            adj[u].append(v)

        used: set[tuple[int, int]] = set()
        loops: list[list[tuple[int, int]]] = []
        for u0, v0 in edges:
            if (u0, v0) in used:
                continue
            loop = [(verts[u0].x, verts[u0].y)]
            used.add((u0, v0))
            cur = v0
            for _ in range(min(512, len(edges) + 2)):
                if cur == u0:
                    break
                loop.append((verts[cur].x, verts[cur].y))
                nxts = [n for n in adj.get(cur, ()) if (cur, n) not in used]
                if not nxts:
                    break
                nxt = nxts[0]
                used.add((cur, nxt))
                cur = nxt
            if len(loop) >= 3 and cur == u0:
                loops.append(loop)

        if loops:
            # Keep largest outer loop per sector for crisp Iso rendering
            loops.sort(key=lambda lp: abs(sum(lp[i][0] * lp[(i + 1) % len(lp)][1] - lp[(i + 1) % len(lp)][0] * lp[i][1] for i in range(len(lp)))), reverse=True)
            best_lp = loops[0]
            # Cap extreme vertex loops cleanly while preserving shape
            if len(best_lp) > 96:
                step = max(1, len(best_lp) // 64)
                best_lp = best_lp[::step]
            cx = sum(pt[0] for pt in best_lp) / len(best_lp)
            cy = sum(pt[1] for pt in best_lp) / len(best_lp)
            polys.append({
                "pts": best_lp,
                "floor_h": int(sec.floor_h),
                "ceil_h": int(sec.ceil_h),
                "role": sec.role,
                "room_id": int(sec.room_id),
                "edge_key": "",
                "theme_name": sec.theme_name,
                "special": int(sec.special),
                "is_sky": sec.ceil_tex.upper() == SKY_FLAT,
                "light": int(sec.light),
                "cx": cx,
                "cy": cy,
                "floor_color": "#4f5b6d",
                "wall_color": "#6c798e",
                "corridor_color": "#3d4654",
            })
    return polys


def _synthesize_rooms_from_sectors(
    sectors: list[Sector],
    sdefs: list[Sidedef],
    lds: list[Linedef],
    verts: list[Vertex],
    things: list[Thing],
) -> list[RoomMeta]:
    """Synthesize lightweight RoomMeta entries from sector bounds so Playability Diagnostics works."""
    sec_xs: dict[int, list[int]] = defaultdict(list)
    sec_ys: dict[int, list[int]] = defaultdict(list)
    for ld in lds:
        v1, v2 = verts[ld.v1], verts[ld.v2]
        for sd_i in (ld.front_side, ld.back_side):
            if 0 <= sd_i < len(sdefs):
                sid = sdefs[sd_i].sector_id
                sec_xs[sid].extend((v1.x, v2.x))
                sec_ys[sid].extend((v1.y, v2.y))

    start_pos: tuple[int, int] | None = None
    for t in things:
        if t.type_id == 1:
            start_pos = (t.x, t.y)

    rooms: list[RoomMeta] = []
    # Keep top 48 largest playable sectors as pseudo-rooms for crisp diagnostics & clicking
    cands: list[tuple[int, int, int, int, int, int]] = []
    for sid, sec in enumerate(sectors):
        xs = sec_xs.get(sid)
        ys = sec_ys.get(sid)
        if not xs or not ys:
            continue
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        area = (x1 - x0) * (y1 - y0)
        if area < 64 * 64:
            continue
        cands.append((area, sid, x0, y0, x1, y1))

    cands.sort(key=lambda it: -it[0])
    for idx, (_area, sid, x0, y0, x1, y1) in enumerate(cands[:48]):
        sec = sectors[sid]
        role = sec.role
        if start_pos and x0 <= start_pos[0] <= x1 and y0 <= start_pos[1] <= y1:
            role = "start"
        elif role == "room":
            role = "standard"
        sec.room_id = idx
        rooms.append(
            RoomMeta(
                room_id=idx,
                name=f"Sector {sid}",
                role=role,
                zone=0,
                gx0=x0 // 32,
                gy0=y0 // 32,
                gx1=max(x0 // 32 + 2, x1 // 32),
                gy1=max(y0 // 32 + 2, y1 // 32),
                floor_h=sec.floor_h,
                ceil_h=sec.ceil_h,
                light=sec.light,
                is_outdoor=(sec.ceil_tex.upper() == SKY_FLAT),
                has_hazard=(sec.role == "hazard"),
                theme_name="techbase",
            )
        )
    return rooms


def _build_map_from_binary(slot: str, lump_map: dict[str, bytes], game: str) -> GeneratedMap:
    verts = [Vertex(x, y) for x, y in (struct.unpack_from("<hh", lump_map["VERTEXES"], i) for i in range(0, len(lump_map["VERTEXES"]), 4))]
    sectors = [
        Sector(
            floor_h=fl, ceil_h=cl,
            floor_tex=_clean_lump_str(ft), ceil_tex=_clean_lump_str(ct),
            light=lt, special=sp, tag=tg,
            role="room", theme_name="techbase",
        )
        for fl, cl, ft, ct, lt, sp, tg in (
            struct.unpack_from("<hh8s8shhH", lump_map["SECTORS"], i)
            for i in range(0, len(lump_map["SECTORS"]), 26)
        )
    ]
    sdefs = [
        Sidedef(
            x_offset=xo, y_offset=yo,
            upper_tex=_clean_lump_str(up) or "-",
            lower_tex=_clean_lump_str(lo) or "-",
            middle_tex=_clean_lump_str(mid) or "-",
            sector_id=sid,
        )
        for xo, yo, up, lo, mid, sid in (
            struct.unpack_from("<hh8s8s8sh", lump_map["SIDEDEFS"], i)
            for i in range(0, len(lump_map["SIDEDEFS"]), 30)
        )
    ]
    lds: list[Linedef] = []
    exit_sids: set[int] = set()
    door_sids: set[int] = set()
    is_boom = False
    for v1, v2, flags, special, tag, fs, bs in (
        struct.unpack_from("<HHHHHHH", lump_map["LINEDEFS"], i)
        for i in range(0, len(lump_map["LINEDEFS"]), 14)
    ):
        bs_i = bs if bs != 0xFFFF else -1
        kind = "wall" if bs_i < 0 else "portal"
        key_col = None
        if special in (11, 52):
            kind = "exit_switch"
            if 0 <= fs < len(sdefs):
                exit_sids.add(sdefs[fs].sector_id)
        elif special == 51:
            kind = "secret_exit_switch"
        elif special in (1, 26, 27, 28, 31, 32, 33, 34):
            kind = "door"
            key_col = {26: "blue", 32: "blue", 27: "yellow", 33: "yellow", 28: "red", 34: "red"}.get(special)
            if 0 <= bs_i < len(sdefs):
                door_sids.add(sdefs[bs_i].sector_id)
        elif special in (62, 88, 123, 120):
            kind = "lift"
        elif special in (97, 39, 125, 126, 208):
            kind = "teleporter"
        if special >= 200:
            is_boom = True
        lds.append(Linedef(v1=v1, v2=v2, flags=flags, special=special, tag=tag, front_side=fs, back_side=bs_i, kind=kind, key_color=key_col))

    things = [
        Thing(x=x, y=y, angle=ang % 360, type_id=tid, flags=fl)
        for x, y, ang, tid, fl in (
            struct.unpack_from("<hhhHH", lump_map["THINGS"], i)
            for i in range(0, len(lump_map["THINGS"]), 10)
        )
    ]

    for si, sec in enumerate(sectors):
        sec.role = _guess_sector_role(sec, si, exit_sids, door_sids)

    start_pos = None
    m_e = m_m = m_h = 0
    for t in things:
        if t.type_id == 1:
            start_pos = (t.x, t.y)
        td = get_thing_def(t.type_id)
        if td and td.category == "monster":
            if t.flags & MTF_EASY:
                m_e += 1
            if t.flags & MTF_MEDIUM:
                m_m += 1
            if t.flags & MTF_HARD:
                m_h += 1

    rooms = _synthesize_rooms_from_sectors(sectors, sdefs, lds, verts, things)
    md = MapData(
        slot=slot.upper(),
        seed=0,
        game=game,
        theme="techbase",
        layout="external",
        vertices=verts,
        sectors=sectors,
        sidedefs=sdefs,
        linedefs=lds,
        things=things,
        rooms=rooms,
        iso_polys=_trace_sector_iso_polys(verts, sdefs, lds, sectors),
        map_title=slot.upper(),
        start_pos=start_pos,
        map_format="boom" if is_boom else "vanilla",
    )
    md.recompute_bounds()
    md.stats = GenerationStats(
        slot=slot.upper(),
        seed=0,
        game=game,
        theme="external",
        layout="external",
        rooms=len(rooms),
        sectors=len(sectors),
        linedefs=len(lds),
        sidedefs=len(sdefs),
        vertices=len(verts),
        monsters_easy=m_e,
        monsters_medium=m_m,
        monsters_hard=m_h,
        total_things=len(things),
        secrets=sum(1 for s in sectors if s.special == 9),
        map_format=md.map_format,
    )
    md.diagnostics = analyze_map(md)
    bsp = CompiledBsp(vertices=verts, segs=[], subsectors=[], nodes=[], reject_bytes=lump_map.get("REJECT", b""), blockmap_bytes=lump_map.get("BLOCKMAP", b""))
    return GeneratedMap(map_data=md, bsp=bsp)


def _build_map_from_udmf(slot: str, textmap_bytes: bytes, game: str) -> GeneratedMap:
    data = parse_udmf_textmap(textmap_bytes.decode("utf-8", errors="ignore"))
    verts = [Vertex(int(round(float(v.get("x", 0)))), int(round(float(v.get("y", 0))))) for v in data["vertices"]]
    sectors: list[Sector] = []
    for s in data["sectors"]:
        lc = s.get("lightcolor")
        fc = s.get("fadecolor")
        sectors.append(
            Sector(
                floor_h=int(round(float(s.get("heightfloor", 0)))),
                ceil_h=int(round(float(s.get("heightceiling", 128)))),
                floor_tex=str(s.get("texturefloor", "FLOOR4_8")).upper(),
                ceil_tex=str(s.get("textureceiling", "CEIL3_5")).upper(),
                light=int(s.get("lightlevel", 160)),
                special=int(s.get("special", 0) or 0),
                tag=int(s.get("id", 0) or 0),
                role="room",
                theme_name="techbase",
                light_color=f"#{int(lc):06x}" if isinstance(lc, int) else "",
                fade_color=f"#{int(fc):06x}" if isinstance(fc, int) else "",
            )
        )
    sdefs = [
        Sidedef(
            x_offset=int(sd.get("offsetx", 0) or 0),
            y_offset=int(sd.get("offsety", 0) or 0),
            upper_tex=str(sd.get("texturetop", "-")).upper() or "-",
            lower_tex=str(sd.get("texturebottom", "-")).upper() or "-",
            middle_tex=str(sd.get("texturemiddle", "-")).upper() or "-",
            sector_id=int(sd.get("sector", 0)),
        )
        for sd in data["sidedefs"]
    ]
    lds: list[Linedef] = []
    exit_sids: set[int] = set()
    door_sids: set[int] = set()
    for ld in data["linedefs"]:
        sf = int(ld.get("sidefront", 0))
        sb = int(ld.get("sideback", -1))
        spec = int(ld.get("special", 0) or 0)
        flags = (1 if ld.get("blocking") else 0) | (4 if ld.get("twosided") or sb >= 0 else 0)
        kind = "wall" if sb < 0 else "portal"
        key_col = None
        if spec == 243:
            kind = "exit_switch"
            if 0 <= sf < len(sdefs):
                exit_sids.add(sdefs[sf].sector_id)
        elif spec == 244:
            kind = "secret_exit_switch"
        elif spec in (11, 12, 13):
            kind = "door"
            key_col = {130: "blue", 131: "yellow", 129: "red"}.get(int(ld.get("arg3", 0) or 0))
            if 0 <= sb < len(sdefs):
                door_sids.add(sdefs[sb].sector_id)
        elif spec in (70, 71):
            kind = "teleporter"
        elif spec == 62:
            kind = "lift"
        lds.append(Linedef(v1=int(ld.get("v1", 0)), v2=int(ld.get("v2", 0)), flags=flags, special=spec, tag=int(ld.get("arg0", 0) or 0), front_side=sf, back_side=sb, kind=kind, key_color=key_col))

    things: list[Thing] = []
    m_e = m_m = m_h = 0
    start_pos = None
    for t in data["things"]:
        tid = int(t.get("type", 0))
        fl = 0
        if t.get("skill1") or t.get("skill2"):
            fl |= MTF_EASY
        if t.get("skill3"):
            fl |= MTF_MEDIUM
        if t.get("skill4") or t.get("skill5"):
            fl |= MTF_HARD
        if t.get("ambush"):
            fl |= MTF_AMBUSH
        if not t.get("single", True) and (t.get("coop") or t.get("dm")):
            fl |= MTF_MULTIPLAYER
        tx, ty = int(round(float(t.get("x", 0)))), int(round(float(t.get("y", 0))))
        if tid == 1:
            start_pos = (tx, ty)
        td = get_thing_def(tid)
        if td and td.category == "monster":
            if fl & MTF_EASY:
                m_e += 1
            if fl & MTF_MEDIUM:
                m_m += 1
            if fl & MTF_HARD:
                m_h += 1
        zh = int(round(float(t.get("height", 0) or 0)))
        u_args = tuple(int(t.get(f"arg{ai}", 0) or 0) for ai in range(5))
        if not any(u_args):
            u_args = ()
        things.append(Thing(x=tx, y=ty, angle=int(t.get("angle", 0)) % 360, type_id=tid, flags=fl or 7, z_height=zh, udmf_args=u_args))

    for si, sec in enumerate(sectors):
        sec.role = _guess_sector_role(sec, si, exit_sids, door_sids)
    rooms = _synthesize_rooms_from_sectors(sectors, sdefs, lds, verts, things)

    # Reconstruct 3D floors (160) and slopes (181) so external UDMF WADs render them in Iso & FPS
    sec_by_tag: dict[int, list[int]] = defaultdict(list)
    for si, sec in enumerate(sectors):
        if sec.tag:
            sec_by_tag[sec.tag].append(si)
    sec_bbox: dict[int, tuple[int, int, int, int]] = {}
    for ld in lds:
        v1, v2 = verts[ld.v1], verts[ld.v2]
        for sdi in (ld.front_side, ld.back_side):
            if 0 <= sdi < len(sdefs):
                sid = sdefs[sdi].sector_id
                bx = sec_bbox.get(sid)
                if bx is None:
                    sec_bbox[sid] = (min(v1.x, v2.x), min(v1.y, v2.y), max(v1.x, v2.x), max(v1.y, v2.y))
                else:
                    sec_bbox[sid] = (min(bx[0], v1.x, v2.x), min(bx[1], v1.y, v2.y), max(bx[2], v1.x, v2.x), max(bx[3], v1.y, v2.y))
    rebuilt_3df: list[dict[str, Any]] = []
    seen_3df_tags: set[int] = set()
    rebuilt_slopes: dict[tuple[tuple[int, int], tuple[int, int]], tuple[int, int]] = {}
    for raw_ld, ld in zip(data["linedefs"], lds):
        spec = int(raw_ld.get("special", 0) or 0)
        if spec == 160 and 0 <= ld.front_side < len(sdefs):
            ttag = int(raw_ld.get("arg0", 0) or 0)
            if ttag and ttag not in seen_3df_tags and ttag in sec_by_tag:
                seen_3df_tags.add(ttag)
                ctrl_s = sectors[sdefs[ld.front_side].sector_id]
                rects = [sec_bbox[si] for si in sec_by_tag[ttag] if si in sec_bbox]
                if rects:
                    base_fl = min(sectors[si].floor_h for si in sec_by_tag[ttag])
                    f_type = int(raw_ld.get("arg1", 1) or 1)
                    alpha = int(raw_ld.get("arg3", 255) or 255)
                    is_w = (f_type == 2) or (alpha < 255)
                    rebuilt_3df.append({
                        "target_tag": ttag,
                        "floor_z": int(ctrl_s.floor_h),
                        "ceil_z": int(ctrl_s.ceil_h),
                        "base_floor_z": int(base_fl),
                        "rects": rects,
                        "floor_tex": ctrl_s.floor_tex,
                        "ceil_tex": ctrl_s.ceil_tex,
                        "floor_type": f_type,
                        "alpha": alpha,
                        "is_overpass": not is_w,
                        "is_water": is_w,
                    })
        elif spec == 181:
            p1 = (verts[ld.v1].x, verts[ld.v1].y)
            p2 = (verts[ld.v2].x, verts[ld.v2].y)
            rebuilt_slopes[(p1, p2)] = (int(raw_ld.get("arg0", 1) or 0), int(raw_ld.get("arg1", 0) or 0))

    md = MapData(
        slot=slot.upper(),
        seed=0,
        game=game,
        theme="techbase",
        layout="external",
        vertices=verts,
        sectors=sectors,
        sidedefs=sdefs,
        linedefs=lds,
        things=things,
        rooms=rooms,
        iso_polys=_trace_sector_iso_polys(verts, sdefs, lds, sectors),
        map_title=slot.upper(),
        start_pos=start_pos,
        map_format="udmf",
        udmf_3d_floors=rebuilt_3df,
        udmf_slope_lines=rebuilt_slopes,
    )
    md.recompute_bounds()
    md.stats = GenerationStats(
        slot=slot.upper(),
        seed=0,
        game=game,
        theme="external",
        layout="external",
        rooms=len(rooms),
        sectors=len(sectors),
        linedefs=len(lds),
        sidedefs=len(sdefs),
        vertices=len(verts),
        monsters_easy=m_e,
        monsters_medium=m_m,
        monsters_hard=m_h,
        total_things=len(things),
        map_format="udmf",
    )
    md.diagnostics = analyze_map(md)
    bsp = CompiledBsp(vertices=verts, segs=[], subsectors=[], nodes=[], reject_bytes=b"", blockmap_bytes=b"")
    return GeneratedMap(map_data=md, bsp=bsp)


def load_external_wad(
    source: bytes | str | Path,
    *,
    source_name: str = "",
    max_maps: int = 32,
    only_slot: str | None = None,
) -> GeneratedWad:
    """Load any binary Doom I/II PWAD/IWAD or UDMF WAD into DoomForge for inspection & export."""
    if isinstance(source, (str, Path)):
        p = Path(source)
        raw = p.read_bytes()
        label = source_name or p.name
    else:
        raw = bytes(source)
        label = source_name or "external.wad"

    _ident, lumps = read_wad_directory(raw)
    want_slot = only_slot.strip().upper() if only_slot else None
    has_d1 = any(_MAP_HEADER_RE.match(n) and n.startswith("E") for n, _ in lumps)
    game = "doom1" if has_d1 else "doom2"

    maps: list[GeneratedMap] = []
    i = 0
    while i < len(lumps) and len(maps) < max_maps:
        name, _payload = lumps[i]
        if _MAP_HEADER_RE.match(name):
            if i + 1 < len(lumps) and lumps[i + 1][0] == "TEXTMAP":
                tm = lumps[i + 1][1]
                j = i + 2
                while j < len(lumps) and lumps[j][0] != "ENDMAP":
                    j += 1
                if want_slot is None or name.upper() == want_slot:
                    maps.append(_build_map_from_udmf(name, tm, game))
                i = j + 1
                continue
            if i + len(MAP_LUMP_ORDER) < len(lumps):
                lmap: dict[str, bytes] = {}
                ok = True
                for k, exp in enumerate(MAP_LUMP_ORDER, start=1):
                    gn, gd = lumps[i + k]
                    if gn != exp:
                        ok = False
                    lmap[gn] = gd
                if ok and (want_slot is None or name.upper() == want_slot):
                    maps.append(_build_map_from_binary(name, lmap, game))
                i += len(MAP_LUMP_ORDER) + 1
                continue
        i += 1

    if not maps:
        raise ValueError(f"No readable Doom/UDMF maps found in '{label}'.")

    fmt = maps[0].map_data.map_format
    cfg = MapConfig(
        game=game,
        map_format=fmt if fmt in ("vanilla", "boom", "mbf21", "udmf") else "vanilla",
        map_count=min(len(maps), 32 if game == "doom2" else 9),
        wad_title=Path(label).stem,
    )
    return GeneratedWad(config=cfg, maps=maps, wad_bytes=raw)


def _apply_mutator_to_things_list(
    things: list[Thing],
    mutator: str,
    game: str,
    rng_seed: int,
) -> list[Thing]:
    """Rewrite a map's Things list for an external WAD mutator (radius-safe, preserves voodoo dolls)."""
    import random
    from .things_catalog import DOOM2_ONLY_IDS

    mut = (mutator or "standard").strip().lower()
    if mut == "standard":
        return list(things)
    rng = random.Random(rng_seed)
    base_fl = MTF_EASY | MTF_MEDIUM | MTF_HARD

    # Find real Player 1 start (LAST Thing 1)
    p1 = next((t for t in reversed(things) if t.type_id == 1), None)
    px, py = (p1.x, p1.y) if p1 else (0, 0)
    out = list(things)

    def _add(tid: int, ox: int, oy: int) -> None:
        if game == "doom1" and tid in DOOM2_ONLY_IDS:
            return
        out.append(Thing(px + ox, py + oy, 0, tid, base_fl))

    if mut == "tyson":
        out = [t for t in out if t.type_id not in (2003, 2004, 2006, 2010, 2046, 2047, 17)]
        for idx, t in enumerate(out):
            if t.type_id in (65, 67, 68, 64, 71):
                td = get_thing_def(t.type_id)
                orig_r = td.radius if td else 20
                rep = 3002 if (orig_r >= 30 and idx % 2 == 0) else 3001
                out[idx] = Thing(t.x, t.y, t.angle, rep, t.flags, t.z_height, t.udmf_args)
        _add(2023, 24, 0)   # Berserk
        _add(2005, -24, 0)  # Chainsaw
        _add(2018, 0, 24)   # Green Armor
    elif mut == "pistol_start":
        _add(2001, 24, 0)
        _add(2008, -24, 0)
        _add(2018, 0, 24)
    elif mut == "speedrun":
        _add(82 if game == "doom2" else 2001, 24, 0)
        _add(2049, -24, 0)
        _add(2019, 0, 24)
    elif mut == "survival":
        kept: list[Thing] = []
        a_i = h_i = 0
        for t in out:
            td = get_thing_def(t.type_id)
            if t.type_id == 83:
                kept.append(Thing(t.x, t.y, t.angle, 2012, t.flags, t.z_height, t.udmf_args))
                continue
            if td and td.category == "ammo":
                a_i += 1
                if a_i % 3 == 0:
                    continue
            elif td and td.category == "health":
                h_i += 1
                if h_i % 4 == 0:
                    continue
            kept.append(t)
        out = kept
    elif mut == "slaughter":
        for tid, (ox, oy) in ((2003, (28, 0)), (2004, (-28, 0)), (2046, (0, 28)), (17, (0, -28)), (2019, (28, 28))):
            _add(tid, ox, oy)
        if game == "doom2":
            _add(82, -28, 28)
            _add(83, 28, -28)
        else:
            _add(2013, 28, -28)
        # Add safe close-offset monster reinforcements near existing mid/low monsters (same radius)
        mon_cands = [t for t in list(out) if (td := get_thing_def(t.type_id)) and td.category == "monster" and td.radius <= 24]
        for mt in mon_cands[: min(16, max(4, len(mon_cands) // 2))]:
            ang_o = rng.choice(((44, 0), (-44, 0), (0, 44), (0, -44)))
            out.append(Thing(mt.x + ang_o[0], mt.y + ang_o[1], mt.angle, mt.type_id, base_fl))
    return out


def _serialize_things_binary(things: list[Thing]) -> bytes:
    buf = bytearray()
    for t in things:
        buf.extend(struct.pack("<hhhHH", int(t.x), int(t.y), int(t.angle) % 360, int(t.type_id), int(t.flags)))
    return bytes(buf)


def _rewrite_udmf_things(textmap_bytes: bytes, mutator: str, game: str, seed: int) -> bytes:
    import re
    from .udmf import parse_udmf_textmap

    text = textmap_bytes.decode("utf-8", errors="ignore")
    data = parse_udmf_textmap(text)
    raw_things = data["things"]
    parsed: list[Thing] = []
    for t in raw_things:
        tid = int(t.get("type", 0))
        fl = 0
        if t.get("skill1") or t.get("skill2"):
            fl |= MTF_EASY
        if t.get("skill3"):
            fl |= MTF_MEDIUM
        if t.get("skill4") or t.get("skill5"):
            fl |= MTF_HARD
        if t.get("ambush"):
            fl |= MTF_AMBUSH
        parsed.append(Thing(
            x=int(round(float(t.get("x", 0)))),
            y=int(round(float(t.get("y", 0)))),
            angle=int(t.get("angle", 0)) % 360,
            type_id=tid,
            flags=fl or 7,
            z_height=int(round(float(t.get("height", 0) or 0))),
            udmf_args=tuple(int(t.get(f"arg{ai}", 0) or 0) for ai in range(5)),
        ))
    rewritten = _apply_mutator_to_things_list(parsed, mutator, game, seed)
    # Strip existing thing { ... } blocks and append rewritten ones
    stripped = re.sub(r"thing\s*\{[^}]*\}\s*", "", text, flags=re.IGNORECASE).rstrip()
    add_lines = ["", ""]
    for th in rewritten:
        parts = [f"x = {float(th.x):.1f};", f"y = {float(th.y):.1f};", f"angle = {int(th.angle) % 360};", f"type = {int(th.type_id)};"]
        if th.z_height:
            parts.append(f"height = {float(th.z_height):.1f};")
        for ai, av in enumerate(th.udmf_args[:5]):
            if av:
                parts.append(f"arg{ai} = {int(av)};")
        if th.flags & MTF_EASY:
            parts.append("skill1 = true; skill2 = true;")
        if th.flags & MTF_MEDIUM:
            parts.append("skill3 = true;")
        if th.flags & MTF_HARD:
            parts.append("skill4 = true; skill5 = true;")
        if th.flags & MTF_AMBUSH:
            parts.append("ambush = true;")
        add_lines.append("thing { " + " ".join(parts) + " }")
    return (stripped + "\n".join(add_lines) + "\n").encode("utf-8")


def remix_external_wad(
    source: bytes | str | Path,
    *,
    mutator: str = "standard",
    bundle_skies: bool = False,
    bundle_dehacked: bool = False,
    bundle_music: bool = False,
    bundle_title_graphics: bool = False,
    wad_title: str = "",
    only_slot: str | None = None,
    seed: int = 1337,
) -> GeneratedWad:
    """Remix an external Doom I/II PWAD/IWAD or UDMF WAD into a clean PWAD with mutators & packaging."""
    from .generator import _music_lump_for_slot
    from .packaging import (
        generate_credit_lump,
        generate_dehacked_lump,
        generate_doom_midi,
        generate_interpic_lump,
        generate_m_doom_lump,
        generate_sky_lump,
        generate_titlepic_lump,
        sky_lump_names_for_game,
    )
    from .wad import serialize_pwad

    if isinstance(source, (str, Path)):
        p = Path(source)
        raw = p.read_bytes()
        label = wad_title or f"{p.stem} Remix"
    else:
        raw = bytes(source)
        label = wad_title or "External WAD Remix"

    _ident, lumps = read_wad_directory(raw)
    want_slot = only_slot.strip().upper() if only_slot else None
    has_d1 = any(_MAP_HEADER_RE.match(n) and n.startswith("E") for n, _ in lumps)
    game = "doom1" if has_d1 else "doom2"

    extracted_lumps: list[tuple[str, bytes]] = []
    slot_names: list[str] = []
    i = 0
    while i < len(lumps):
        name, payload = lumps[i]
        if _MAP_HEADER_RE.match(name):
            if i + 1 < len(lumps) and lumps[i + 1][0] == "TEXTMAP":
                j = i + 2
                while j < len(lumps) and lumps[j][0] != "ENDMAP":
                    j += 1
                if want_slot is None or name.upper() == want_slot:
                    slot_names.append(name.upper())
                    extracted_lumps.append((name.upper(), b""))
                    tm_data = lumps[i + 1][1]
                    if mutator != "standard":
                        tm_data = _rewrite_udmf_things(tm_data, mutator, game, seed + len(slot_names))
                    extracted_lumps.append(("TEXTMAP", tm_data))
                    for k in range(i + 2, min(j + 1, len(lumps))):
                        extracted_lumps.append(lumps[k])
                i = j + 1
                continue
            if i + len(MAP_LUMP_ORDER) < len(lumps):
                seq = lumps[i + 1 : i + 1 + len(MAP_LUMP_ORDER)]
                if all(seq[k][0] == MAP_LUMP_ORDER[k] for k in range(len(MAP_LUMP_ORDER))):
                    if want_slot is None or name.upper() == want_slot:
                        slot_names.append(name.upper())
                        extracted_lumps.append((name.upper(), b""))
                        for ln, ld in seq:
                            if ln == "THINGS" and mutator != "standard":
                                parsed_t = [
                                    Thing(x=x, y=y, angle=ang % 360, type_id=tid, flags=fl)
                                    for x, y, ang, tid, fl in (
                                        struct.unpack_from("<hhhHH", ld, off)
                                        for off in range(0, len(ld), 10)
                                    )
                                ]
                                ld = _serialize_things_binary(
                                    _apply_mutator_to_things_list(parsed_t, mutator, game, seed + len(slot_names))
                                )
                            extracted_lumps.append((ln, ld))
                    i += len(MAP_LUMP_ORDER) + 1
                    continue
        i += 1

    if not slot_names:
        raise ValueError("No readable maps found to remix.")

    extras: list[tuple[str, bytes]] = []
    if bundle_title_graphics:
        extras.append(("TITLEPIC", generate_titlepic_lump(label, subtitle=f"REMIX ({mutator.upper()})")))
        extras.append(("INTERPIC", generate_interpic_lump(label)))
        extras.append(("M_DOOM", generate_m_doom_lump()))
        extras.append(("CREDIT", generate_credit_lump(label, subtitle="DOOMFORGE REMIX")))
    if bundle_skies:
        sky_themes = ("techbase", "fortress", "hell")
        for si, sname in enumerate(sky_lump_names_for_game(game)):
            extras.append((sname, generate_sky_lump(sky_themes[si % len(sky_themes)], seed=seed + si * 31)))
    if bundle_music:
        for si, s_name in enumerate(slot_names):
            mlump = _music_lump_for_slot(s_name, si, None, game)
            if mlump:
                m_int = "slaughter" if mutator == "slaughter" else ("survival" if mutator == "survival" else "normal")
                extras.append((mlump, generate_doom_midi(seed=seed, map_index=si, theme_name="techbase", intensity=m_int)))

    # Build base PWAD then re-load so MapData reflects remixed things & stats
    pwad_bytes = serialize_pwad([], extra_lumps=extracted_lumps + extras)
    gw = load_external_wad(pwad_bytes, source_name=f"{label}.wad")
    gw.config.wad_title = label
    gw.config.mutator = mutator
    gw.config.bundle_skies = bundle_skies
    gw.config.bundle_dehacked = bundle_dehacked
    gw.config.bundle_music = bundle_music
    gw.config.bundle_title_graphics = bundle_title_graphics
    if bundle_dehacked:
        deh = generate_dehacked_lump(gw.config, gw.maps)
        extras.append(("DEHACKED", deh))
        gw.wad_bytes = serialize_pwad([], extra_lumps=extracted_lumps + extras)
    for gm in gw.maps:
        if gm.map_data.stats:
            gm.map_data.stats.mutator = mutator
    return gw


def combine_wads(
    sources: list[bytes | str | Path],
    *,
    game: str = "auto",
    wad_title: str = "DoomForge Megawad",
    mutator: str = "standard",
    bundle_skies: bool = False,
    bundle_dehacked: bool = False,
    bundle_music: bool = False,
    bundle_title_graphics: bool = False,
    seed: int = 1337,
) -> GeneratedWad:
    """Combine multiple binary/UDMF PWADs into a single sequential megawad with unified info lumps."""
    from .campaign import build_zmapinfo, generate_mapinfo, generate_umapinfo
    from .generator import _music_lump_for_slot
    from .packaging import (
        generate_credit_lump,
        generate_dehacked_lump,
        generate_doom_midi,
        generate_interpic_lump,
        generate_m_doom_lump,
        generate_sky_lump,
        generate_titlepic_lump,
        sky_lump_names_for_game,
    )
    from .wad import serialize_pwad

    if not sources:
        raise ValueError("combine_wads requires at least one source WAD.")

    raw_blobs: list[bytes] = []
    for src in sources:
        raw_blobs.append(Path(src).read_bytes() if isinstance(src, (str, Path)) else bytes(src))

    if game == "auto":
        has_d1 = False
        for raw in raw_blobs:
            _id, ls = read_wad_directory(raw)
            if any(_MAP_HEADER_RE.match(n) and n.startswith("E") for n, _ in ls):
                has_d1 = True
                break
        target_game = "doom1" if has_d1 else "doom2"
    else:
        target_game = "doom1" if game == "doom1" else "doom2"

    extracted_lumps: list[tuple[str, bytes]] = []
    slot_names: list[str] = []
    has_udmf = False

    def _next_slot(idx: int) -> str:
        if target_game == "doom1":
            ep = 1 + (idx // 9)
            mp = 1 + (idx % 9)
            return f"E{min(4, ep)}M{mp}"
        return f"MAP{min(32, idx + 1):02d}"

    for raw in raw_blobs:
        _ident, lumps = read_wad_directory(raw)
        i = 0
        while i < len(lumps):
            name, _payload = lumps[i]
            if _MAP_HEADER_RE.match(name):
                if i + 1 < len(lumps) and lumps[i + 1][0] == "TEXTMAP":
                    j = i + 2
                    while j < len(lumps) and lumps[j][0] != "ENDMAP":
                        j += 1
                    new_slot = _next_slot(len(slot_names))
                    slot_names.append(new_slot)
                    has_udmf = True
                    extracted_lumps.append((new_slot, b""))
                    tm_data = lumps[i + 1][1]
                    if mutator != "standard":
                        tm_data = _rewrite_udmf_things(tm_data, mutator, target_game, seed + len(slot_names))
                    extracted_lumps.append(("TEXTMAP", tm_data))
                    for k in range(i + 2, min(j + 1, len(lumps))):
                        extracted_lumps.append(lumps[k])
                    i = j + 1
                    continue
                if i + len(MAP_LUMP_ORDER) < len(lumps):
                    seq = lumps[i + 1 : i + 1 + len(MAP_LUMP_ORDER)]
                    if all(seq[k][0] == MAP_LUMP_ORDER[k] for k in range(len(MAP_LUMP_ORDER))):
                        new_slot = _next_slot(len(slot_names))
                        slot_names.append(new_slot)
                        extracted_lumps.append((new_slot, b""))
                        for ln, ld in seq:
                            if ln == "THINGS" and mutator != "standard":
                                parsed_t = [
                                    Thing(x=x, y=y, angle=ang % 360, type_id=tid, flags=fl)
                                    for x, y, ang, tid, fl in (
                                        struct.unpack_from("<hhhHH", ld, off)
                                        for off in range(0, len(ld), 10)
                                    )
                                ]
                                ld = _serialize_things_binary(
                                    _apply_mutator_to_things_list(parsed_t, mutator, target_game, seed + len(slot_names))
                                )
                            extracted_lumps.append((ln, ld))
                        i += len(MAP_LUMP_ORDER) + 1
                        continue
            i += 1

    if not slot_names:
        raise ValueError("No readable maps found across input WADs.")

    extras: list[tuple[str, bytes]] = []
    if bundle_title_graphics:
        extras.append(("TITLEPIC", generate_titlepic_lump(wad_title, subtitle=f"{len(slot_names)} MAPS")))
        extras.append(("INTERPIC", generate_interpic_lump(wad_title)))
        extras.append(("M_DOOM", generate_m_doom_lump(wad_title)))
        extras.append(("CREDIT", generate_credit_lump(wad_title, subtitle="COMBINED MEGAWAD")))
    if bundle_skies:
        sky_themes = ("techbase", "fortress", "hell")
        for si, sname in enumerate(sky_lump_names_for_game(target_game)):
            extras.append((sname, generate_sky_lump(sky_themes[si % len(sky_themes)], seed=seed + si * 41)))
    if bundle_music:
        for si, s_name in enumerate(slot_names):
            mlump = _music_lump_for_slot(s_name, si, None, target_game)
            if mlump:
                extras.append((mlump, generate_doom_midi(seed=seed, map_index=si, theme_name="techbase")))

    base_pwad = serialize_pwad([], extra_lumps=extracted_lumps + extras)
    gw = load_external_wad(base_pwad, source_name=f"{wad_title}.wad")
    gw.config.game = target_game
    gw.config.map_count = len(gw.maps)
    gw.config.wad_title = wad_title
    gw.config.mutator = mutator
    gw.config.map_format = "udmf" if has_udmf else "vanilla"
    gw.config.bundle_skies = bundle_skies
    gw.config.bundle_dehacked = bundle_dehacked
    gw.config.bundle_music = bundle_music
    gw.config.bundle_title_graphics = bundle_title_graphics

    # Always emit unified UMAPINFO & MAPINFO (+ ZMAPINFO if UDMF)
    extras.append(("UMAPINFO", generate_umapinfo(gw.config, gw.maps, []).encode("utf-8")))
    extras.append(("MAPINFO", generate_mapinfo(gw.config, gw.maps, []).encode("utf-8")))
    if has_udmf:
        extras.append(("ZMAPINFO", build_zmapinfo(gw.config, gw.maps, [])))
    if bundle_dehacked:
        extras.append(("DEHACKED", generate_dehacked_lump(gw.config, gw.maps)))
    gw.wad_bytes = serialize_pwad([], extra_lumps=extracted_lumps + extras)
    return gw

