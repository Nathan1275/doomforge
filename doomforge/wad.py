"""Binary Doom PWAD serializer and reader supporting single maps, episodes, and megawads."""

from __future__ import annotations

import struct
from pathlib import Path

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
