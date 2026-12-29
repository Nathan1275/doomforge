"""Binary Doom PWAD serializer and reader supporting single maps, episodes, and megawads."""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from .bsp import CompiledBsp
from .map_data import Linedef, MapData, Sector, Sidedef, Thing, Vertex

MAP_LUMP_ORDER: tuple[str, ...] = (
    "THINGS",
    "LINEDEFS",
    "SIDEDEFS",
    "VERTEXES",
    "SEGS",
    "SSECTORS",
    "NODES",
    "SECTORS",
    "REJECT",
    "BLOCKMAP",
)


def _pack_name(name: str) -> bytes:
    raw = name.upper().encode("ascii", errors="ignore")[:8]
    return raw.ljust(8, b"\x00")


def pack_things(things: list[Thing]) -> bytes:
    chunks = [
        struct.pack("<hhhHH", t.x, t.y, t.angle % 360, t.type_id, t.flags)
        for t in things
    ]
    return b"".join(chunks)


def pack_linedefs(linedefs: list[Linedef]) -> bytes:
    chunks = [
        struct.pack(
            "<HHHHHHH",
            ld.v1 & 0xFFFF,
            ld.v2 & 0xFFFF,
            ld.flags & 0xFFFF,
            ld.special & 0xFFFF,
            ld.tag & 0xFFFF,
            ld.front_side & 0xFFFF,
            ld.back_side & 0xFFFF if ld.back_side >= 0 else 0xFFFF,
        )
        for ld in linedefs
    ]
    return b"".join(chunks)


def pack_sidedefs(sidedefs: list[Sidedef]) -> bytes:
    chunks = [
        struct.pack(
            "<hh8s8s8sh",
            sd.x_offset,
            sd.y_offset,
            _pack_name(sd.upper_tex or "-"),
            _pack_name(sd.lower_tex or "-"),
            _pack_name(sd.middle_tex or "-"),
            sd.sector_id,
        )
        for sd in sidedefs
    ]
    return b"".join(chunks)


def pack_vertexes(vertices: list[Vertex]) -> bytes:
    return b"".join(struct.pack("<hh", v.x, v.y) for v in vertices)


def pack_segs(bsp: CompiledBsp) -> bytes:
    return b"".join(
        struct.pack("<hhhhhh", s.v1, s.v2, s.angle, s.linedef, s.side, s.offset)
        for s in bsp.segs
    )


def pack_ssectors(bsp: CompiledBsp) -> bytes:
    return b"".join(
        struct.pack("<HH", ss.num_segs & 0xFFFF, ss.first_seg & 0xFFFF)
        for ss in bsp.subsectors
    )


def pack_nodes(bsp: CompiledBsp) -> bytes:
    return b"".join(
        struct.pack(
            "<hhhhhhhhhhhhHH",
            n.x,
            n.y,
            n.dx,
            n.dy,
            n.bbox_right[0],
            n.bbox_right[1],
            n.bbox_right[2],
            n.bbox_right[3],
            n.bbox_left[0],
            n.bbox_left[1],
            n.bbox_left[2],
            n.bbox_left[3],
            n.child_right & 0xFFFF,
            n.child_left & 0xFFFF,
        )
        for n in bsp.nodes
    )


def pack_sectors(sectors: list[Sector]) -> bytes:
    return b"".join(
        struct.pack(
            "<hh8s8shhH",
            s.floor_h,
            s.ceil_h,
            _pack_name(s.floor_tex),
            _pack_name(s.ceil_tex),
            s.light,
            s.special,
            s.tag & 0xFFFF,
        )
        for s in sectors
    )


def serialize_pwad(
    maps: list[tuple[MapData, CompiledBsp]],
    extra_lumps: list[tuple[str, bytes]] | None = None,
) -> bytes:
    """Serialize one or more compiled Doom maps (and optional extra lumps) into a binary PWAD."""
    lumps: list[tuple[str, bytes]] = []
    for map_data, bsp in maps:
        if getattr(map_data, "map_format", "vanilla") == "udmf":
            from .udmf import serialize_udmf_textmap
            lumps.append((map_data.slot.upper(), b""))
            lumps.append(("TEXTMAP", serialize_udmf_textmap(map_data).encode("utf-8")))
            lumps.append(("ENDMAP", b""))
        else:
            lumps.append((map_data.slot.upper(), b""))
            lumps.append(("THINGS", pack_things(map_data.things)))
            lumps.append(("LINEDEFS", pack_linedefs(map_data.linedefs)))
            lumps.append(("SIDEDEFS", pack_sidedefs(map_data.sidedefs)))
            lumps.append(("VERTEXES", pack_vertexes(bsp.vertices)))
            lumps.append(("SEGS", pack_segs(bsp)))
            lumps.append(("SSECTORS", pack_ssectors(bsp)))
            lumps.append(("NODES", pack_nodes(bsp)))
            lumps.append(("SECTORS", pack_sectors(map_data.sectors)))
            lumps.append(("REJECT", bsp.reject_bytes))
            lumps.append(("BLOCKMAP", bsp.blockmap_bytes))

    if extra_lumps:
        for lname, payload in extra_lumps:
            lumps.append((lname.upper(), payload))

    header_size = 12
    data_chunks: list[bytes] = []
    directory_entries: list[bytes] = []
    cursor = header_size
    for name, payload in lumps:
        data_chunks.append(payload)
        directory_entries.append(struct.pack("<ii8s", cursor, len(payload), _pack_name(name)))
        cursor += len(payload)

    header = struct.pack("<4sii", b"PWAD", len(lumps), cursor)
    return header + b"".join(data_chunks) + b"".join(directory_entries)


def write_pwad(
    path: str | Path,
    maps: list[tuple[MapData, CompiledBsp]],
    extra_lumps: list[tuple[str, bytes]] | None = None,
) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(serialize_pwad(maps, extra_lumps=extra_lumps))
    return dest


def read_wad_directory(data: bytes) -> tuple[str, list[tuple[str, bytes]]]:
    """Read PWAD/IWAD header and return (ident, [(name, payload), ...])."""
    if len(data) < 12:
        raise ValueError("WAD file is truncated (< 12 bytes).")
    ident_raw, num_lumps, dir_ofs = struct.unpack_from("<4sii", data, 0)
    ident = ident_raw.decode("ascii", errors="ignore")
    if ident not in ("PWAD", "IWAD"):
        raise ValueError(f"Invalid WAD identification header: {ident!r}")
    if num_lumps < 0 or dir_ofs < 12 or dir_ofs + num_lumps * 16 > len(data):
        raise ValueError("WAD directory offset or lump count is out of bounds.")
    lumps: list[tuple[str, bytes]] = []
    for i in range(num_lumps):
        ofs, size, name_raw = struct.unpack_from("<ii8s", data, dir_ofs + i * 16)
        if ofs < 0 or size < 0 or ofs + size > len(data):
            raise ValueError(f"Lump #{i} has out-of-bounds offset/size.")
        name = name_raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").upper()
        lumps.append((name, data[ofs : ofs + size]))
    return ident, lumps


def parse_wad_texture_pack(source: bytes | str | Path, source_name: str = "") -> dict[str, Any]:
    """Parse TEXTURE1/TEXTURE2, PNAMES, and 4096-byte flat lumps from a PWAD or IWAD."""
    import re

    if isinstance(source, (str, Path)):
        p = Path(source)
        raw = p.read_bytes()
        pack_name = source_name or p.name
    else:
        raw = bytes(source)
        pack_name = source_name or "custom_pack.wad"

    _ident, lumps = read_wad_directory(raw)
    name_re = re.compile(r"^[A-Z0-9_\-]{1,8}$")

    patch_count = 0
    for lname, payload in lumps:
        if lname == "PNAMES" and len(payload) >= 4:
            cnt = struct.unpack_from("<I", payload, 0)[0]
            max_fit = max(0, (len(payload) - 4) // 8)
            patch_count = min(cnt, max_fit)
            break

    texture_dims: dict[str, tuple[int, int]] = {}
    all_textures_set: set[str] = set()
    for lname, payload in lumps:
        if lname not in ("TEXTURE1", "TEXTURE2") or len(payload) < 4:
            continue
        count = struct.unpack_from("<I", payload, 0)[0]
        if 4 + count * 4 > len(payload):
            continue
        offsets = struct.unpack_from(f"<{count}i", payload, 4)
        for ofs in offsets:
            if ofs < 0 or ofs + 22 > len(payload):
                continue
            tname_raw, _masked, w, h, _coldir, _pcnt = struct.unpack_from("<8sIhhIH", payload, ofs)
            tname = tname_raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()
            if not tname or tname in ("AASTINKY", "AASHITTY") or not name_re.match(tname):
                continue
            if w <= 0 or h <= 0:
                continue
            all_textures_set.add(tname)
            texture_dims[tname] = (int(w), int(h))

    flat_starts = {"F_START", "FF_START", "F1_START", "F2_START"}
    flat_ends = {"F_END", "FF_END", "F1_END", "F2_END"}
    in_flats = False
    all_flats_set: set[str] = set()
    for lname, payload in lumps:
        if lname in flat_starts:
            in_flats = True
            continue
        if lname in flat_ends:
            in_flats = False
            continue
        if in_flats and len(payload) == 4096 and lname != "F_SKY1" and name_re.match(lname):
            all_flats_set.add(lname)

    all_textures = sorted(all_textures_set)
    all_flats = sorted(all_flats_set)
    doors = sorted(t for t in all_textures if ("DOOR" in t or "DR_" in t or ("GATE" in t and texture_dims[t][1] >= 64)))
    switches = sorted(t for t in all_textures if t.startswith("SW1"))
    steps = sorted(t for t in all_textures if ("STEP" in t or texture_dims[t][1] <= 32))
    walls = sorted(t for t in all_textures if t not in switches)
    hazards = sorted(f for f in all_flats if any(kw in f for kw in ("NUKAGE", "LAVA", "BLOOD", "SLIME", "FWATER", "WATER")))

    return {
        "source_name": pack_name,
        "patch_count": patch_count,
        "all_textures": all_textures,
        "all_flats": all_flats,
        "texture_dims": texture_dims,
        "walls": walls,
        "doors": doors,
        "switches": switches,
        "steps": steps,
        "flats": all_flats,
        "hazards": hazards,
    }
