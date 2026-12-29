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
        things.append(Thing(x=tx, y=ty, angle=int(t.get("angle", 0)) % 360, type_id=tid, flags=fl or 7))

    for si, sec in enumerate(sectors):
        sec.role = _guess_sector_role(sec, si, exit_sids, door_sids)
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
        map_format="udmf",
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
