"""Standalone binary WAD validator inspecting parsed lumps directly."""

from __future__ import annotations

import re
import struct
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .bsp import SUBSECTOR_FLAG
from .map_data import (
    MAX_LINEDEFS,
    MAX_SECTORS,
    MAX_SIDEDEFS,
    MAX_VERTICES,
    ML_IMPASSABLE,
    ML_TWO_SIDED,
    SPECIAL_BOOM_DEEP_WATER,
    SPECIAL_BOOM_SCROLL_CARRY,
    SPECIAL_BOOM_SILENT_TELEPORT,
    SPECIAL_BOOM_TRANSLUCENT,
    SPECIAL_S1_BRIDGE_RAISE,
    SPECIAL_S1_DOOR_OPEN_STAY,
    SPECIAL_S1_EXIT,
    SPECIAL_S1_FLOOR_LOWER_LOWEST,
    SPECIAL_S1_SECRET_EXIT,
    SPECIAL_SR_LIFT,
    SPECIAL_W1_DOOR_OPEN_STAY,
    SPECIAL_W1_EXIT,
    SPECIAL_W1_FLOOR_LOWER_LOWEST,
    SPECIAL_WR_CRUSHER_SLOW,
    SPECIAL_WR_LIFT,
    SPECIAL_WR_TELEPORT,
)
from .themes import SKY_FLAT, get_all_theme_flats, get_all_theme_textures
from .things_catalog import DOOM2_ONLY_IDS, THINGS_BY_ID
from .wad import MAP_LUMP_ORDER, parse_wad_texture_pack, read_wad_directory

BOOM_ONLY_SPECIALS: frozenset[int] = frozenset({
    SPECIAL_BOOM_SILENT_TELEPORT,
    SPECIAL_BOOM_DEEP_WATER,
    SPECIAL_BOOM_SCROLL_CARRY,
    SPECIAL_BOOM_TRANSLUCENT,
})

MAP_HEADER_RE = re.compile(r"^(MAP\d\d|E[1-4]M[1-9])$")
UNIVERSAL_SECTOR_SPECIALS: frozenset[int] = frozenset({0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 16, 17})


@dataclass
class ValidationReport:
    ok: bool = True
    maps_checked: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def error(self, msg: str) -> None:
        self.ok = False
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def summary(self) -> str:
        if self.ok:
            w = f" ({len(self.warnings)} warnings)" if self.warnings else ""
            return f"VALID ({self.maps_checked} map(s){w})"
        return f"INVALID ({len(self.errors)} error(s)): {'; '.join(self.errors[:3])}"


def _clean_name(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").upper()


def _validate_map(
    slot: str,
    lump_map: dict[str, bytes],
    game: str,
    report: ValidationReport,
    known_tex: set[str],
    known_flats: set[str],
    map_format: str = "auto",
) -> None:
    report.maps_checked += 1
    p = f"[{slot}] "

    # Check sizes are exact struct multiples
    checks = (
        ("THINGS", 10),
        ("LINEDEFS", 14),
        ("SIDEDEFS", 30),
        ("VERTEXES", 4),
        ("SEGS", 12),
        ("SSECTORS", 4),
        ("NODES", 28),
        ("SECTORS", 26),
    )
    for name, stride in checks:
        if len(lump_map[name]) % stride != 0:
            report.error(p + f"{name} size {len(lump_map[name])} is not a multiple of {stride}.")
            return

    verts = [struct.unpack_from("<hh", lump_map["VERTEXES"], i) for i in range(0, len(lump_map["VERTEXES"]), 4)]
    sectors = [struct.unpack_from("<hh8s8shhH", lump_map["SECTORS"], i) for i in range(0, len(lump_map["SECTORS"]), 26)]
    sidedefs = [struct.unpack_from("<hh8s8s8sh", lump_map["SIDEDEFS"], i) for i in range(0, len(lump_map["SIDEDEFS"]), 30)]
    linedefs = [struct.unpack_from("<HHHHHHH", lump_map["LINEDEFS"], i) for i in range(0, len(lump_map["LINEDEFS"]), 14)]
    things = [struct.unpack_from("<hhhHH", lump_map["THINGS"], i) for i in range(0, len(lump_map["THINGS"]), 10)]
    segs = [struct.unpack_from("<hhhhhh", lump_map["SEGS"], i) for i in range(0, len(lump_map["SEGS"]), 12)]
    ssectors = [struct.unpack_from("<HH", lump_map["SSECTORS"], i) for i in range(0, len(lump_map["SSECTORS"]), 4)]
    nodes = [struct.unpack_from("<hhhhhhhhhhhhHH", lump_map["NODES"], i) for i in range(0, len(lump_map["NODES"]), 28)]

    if not verts or not sectors or not linedefs or not sidedefs:
        report.error(p + "Map contains empty core geometry lump(s).")
        return

    if len(verts) > MAX_VERTICES:
        report.error(p + f"VERTEXES count {len(verts)} exceeds vanilla limit {MAX_VERTICES}.")
    if len(linedefs) > MAX_LINEDEFS:
        report.error(p + f"LINEDEFS count {len(linedefs)} exceeds vanilla limit {MAX_LINEDEFS}.")
    if len(sidedefs) > MAX_SIDEDEFS:
        report.error(p + f"SIDEDEFS count {len(sidedefs)} exceeds vanilla limit {MAX_SIDEDEFS}.")
    if len(sectors) > MAX_SECTORS:
        report.error(p + f"SECTORS count {len(sectors)} exceeds vanilla limit {MAX_SECTORS}.")

    # Validate sectors & flats + build tag lookup
    tag_to_sectors: dict[int, list[int]] = {}
    sector_bboxes: list[list[int]] = [[10**9, 10**9, -10**9, -10**9] for _ in range(len(sectors))]
    sector_adj: list[set[int]] = [set() for _ in range(len(sectors))]
    sector_two_sided_lines: dict[int, list[int]] = {}

    for si, (fl, cl, ftex_b, ctex_b, light, spec, tag) in enumerate(sectors):
        if cl < fl:
            report.error(p + f"Sector {si} ceiling ({cl}) < floor ({fl}).")
        if spec not in UNIVERSAL_SECTOR_SPECIALS:
            report.error(p + f"Sector {si} uses non-universal special {spec}.")
        ftex = _clean_name(ftex_b)
        ctex = _clean_name(ctex_b)
        if ftex not in known_flats:
            report.error(p + f"Sector {si} unknown floor flat '{ftex}'.")
        if ctex not in known_flats:
            report.error(p + f"Sector {si} unknown ceiling flat '{ctex}'.")
        if not (0 <= light <= 255):
            report.error(p + f"Sector {si} invalid light level {light}.")
        if tag:
            tag_to_sectors.setdefault(tag, []).append(si)

    # Validate sidedefs & textures
    for sdi, (_xo, _yo, up_b, lo_b, mid_b, sec_id) in enumerate(sidedefs):
        if not (0 <= sec_id < len(sectors)):
            report.error(p + f"Sidedef {sdi} references out-of-range sector {sec_id}.")
            continue
        for label, raw in (("upper", up_b), ("lower", lo_b), ("middle", mid_b)):
            tname = _clean_name(raw)
            if tname and tname != "-" and tname not in known_tex:
                report.error(p + f"Sidedef {sdi} unknown {label} texture '{tname}'.")

    # Validate linedefs, HOM prevention, and Exit special
    has_exit = False
    tagged_specials = (
        SPECIAL_W1_DOOR_OPEN_STAY,
        SPECIAL_W1_FLOOR_LOWER_LOWEST,
        SPECIAL_S1_BRIDGE_RAISE,
        SPECIAL_S1_DOOR_OPEN_STAY,
        SPECIAL_S1_FLOOR_LOWER_LOWEST,
        SPECIAL_SR_LIFT,
        SPECIAL_WR_CRUSHER_SLOW,
        SPECIAL_WR_LIFT,
        SPECIAL_WR_TELEPORT,
        SPECIAL_BOOM_SILENT_TELEPORT,
        SPECIAL_BOOM_DEEP_WATER,
        SPECIAL_BOOM_SCROLL_CARRY,
    )
    tp_dests = [(x, y) for (x, y, _ang, tid, _fl) in things if tid == 14]

    for li, (v1, v2, flags, special, tag, fside, bside) in enumerate(linedefs):
        if map_format == "vanilla" and special in BOOM_ONLY_SPECIALS:
            report.error(p + f"Linedef {li} uses Boom/MBF21 special {special} in vanilla mode.")
        if v1 >= len(verts) or v2 >= len(verts):
            report.error(p + f"Linedef {li} has invalid vertex index ({v1}, {v2}).")
            continue
        if fside >= len(sidedefs):
            report.error(p + f"Linedef {li} has invalid front sidedef {fside}.")
            continue
        if special in (SPECIAL_S1_EXIT, SPECIAL_W1_EXIT):
            has_exit = True
        fs = sidedefs[fside]
        f_mid = _clean_name(fs[4])
        f_sid = fs[5]
        if special == SPECIAL_BOOM_TRANSLUCENT:
            if bside == 0xFFFF:
                report.error(p + f"Boom translucent linedef {li} (260) must be 2-sided.")
            elif not f_mid or f_mid == "-":
                report.error(p + f"Boom translucent linedef {li} (260) missing middle texture.")
        # Update sector bbox from linedef vertices
        for vid in (v1, v2):
            vx, vy = verts[vid]
            bb = sector_bboxes[f_sid]
            if vx < bb[0]: bb[0] = vx
            if vy < bb[1]: bb[1] = vy
            if vx > bb[2]: bb[2] = vx
            if vy > bb[3]: bb[3] = vy

        if bside == 0xFFFF:
            if not f_mid or f_mid == "-":
                report.error(p + f"1-sided linedef {li} missing middle texture (HOM).")
            if flags & ML_TWO_SIDED:
                report.warn(p + f"1-sided linedef {li} has ML_TWO_SIDED flag.")
        else:
            if bside >= len(sidedefs):
                report.error(p + f"Linedef {li} has invalid back sidedef {bside}.")
                continue
            bs = sidedefs[bside]
            b_sid = bs[5]
            sector_adj[f_sid].add(b_sid)
            sector_adj[b_sid].add(f_sid)
            sector_two_sided_lines.setdefault(f_sid, []).append(li)
            sector_two_sided_lines.setdefault(b_sid, []).append(li)
            for vid in (v1, v2):
                vx, vy = verts[vid]
                bb = sector_bboxes[b_sid]
                if vx < bb[0]: bb[0] = vx
                if vy < bb[1]: bb[1] = vy
                if vx > bb[2]: bb[2] = vx
                if vy > bb[3]: bb[3] = vy
            f_sec = sectors[f_sid]
            b_sec = sectors[b_sid]
            f_up, f_lo = _clean_name(fs[2]), _clean_name(fs[3])
            b_up, b_lo = _clean_name(bs[2]), _clean_name(bs[3])
            both_sky = (_clean_name(f_sec[3]) == SKY_FLAT and _clean_name(b_sec[3]) == SKY_FLAT)
            if not both_sky:
                if f_sec[1] > b_sec[1] and (not f_up or f_up == "-"):
                    report.error(p + f"Linedef {li} missing front upper texture (HOM).")
                if b_sec[1] > f_sec[1] and (not b_up or b_up == "-"):
                    report.error(p + f"Linedef {li} missing back upper texture (HOM).")
            if b_sec[0] > f_sec[0] and (not f_lo or f_lo == "-"):
                report.error(p + f"Linedef {li} missing front lower texture (HOM).")
            if f_sec[0] > b_sec[0] and (not b_lo or b_lo == "-"):
                report.error(p + f"Linedef {li} missing back lower texture (HOM).")

    if not has_exit:
        report.error(p + "Map has no Exit switch/line special (11 or 52).")

    # Validate tagged mechanics (lifts, teleporters, switch bars, bridges, crushers, trap closets, Boom specials)
    for li, (_v1, _v2, _flags, special, tag, _fside, _bside) in enumerate(linedefs):
        if special not in tagged_specials:
            continue
        if tag == 0 or tag not in tag_to_sectors:
            report.error(p + f"Linedef {li} special {special} has unmatched tag {tag}.")
            continue
        targets = tag_to_sectors[tag]
        if special in (SPECIAL_WR_TELEPORT, SPECIAL_BOOM_SILENT_TELEPORT):
            if not tp_dests:
                report.error(p + f"Teleporter linedef {li} (tag {tag}) has no Thing 14 destination in map.")
            else:
                found_dest = False
                for si in targets:
                    x0, y0, x1, y1 = sector_bboxes[si]
                    if any(x0 <= dx <= x1 and y0 <= dy <= y1 for dx, dy in tp_dests):
                        found_dest = True
                        break
                if not found_dest:
                    report.error(p + f"Teleporter linedef {li} (tag {tag}) has no Thing 14 inside tagged sector(s).")
        elif special in (SPECIAL_SR_LIFT, SPECIAL_WR_LIFT, SPECIAL_S1_FLOOR_LOWER_LOWEST, SPECIAL_W1_FLOOR_LOWER_LOWEST):
            for si in targets:
                cur_fl = sectors[si][0]
                if not any(sectors[nb][0] < cur_fl for nb in sector_adj[si]):
                    if special in (SPECIAL_SR_LIFT, SPECIAL_WR_LIFT):
                        label = "Lift"
                    elif special == SPECIAL_W1_FLOOR_LOWER_LOWEST:
                        label = "Lowering trap wall"
                    else:
                        label = "Switch bar"
                    report.error(p + f"{label} sector {si} (tag {tag}) has no adjacent strictly lower floor.")
        elif special == SPECIAL_S1_BRIDGE_RAISE:
            for si in targets:
                cur_fl = sectors[si][0]
                if not any(sectors[nb][0] > cur_fl for nb in sector_adj[si]):
                    report.error(p + f"Bridge sector {si} (tag {tag}) has no adjacent strictly higher floor.")
                for adj_li in sector_two_sided_lines.get(si, ()):
                    _av1, _av2, _af, _as, _at, afs, abs_i = linedefs[adj_li]
                    f_lo = _clean_name(sidedefs[afs][3])
                    b_lo = _clean_name(sidedefs[abs_i][3])
                    if (not f_lo or f_lo == "-") or (not b_lo or b_lo == "-"):
                        report.error(p + f"Bridge sector {si} linedef {adj_li} missing lower texture on rising face.")
        elif special == SPECIAL_WR_CRUSHER_SLOW:
            for si in targets:
                c_fl, c_cl = sectors[si][0], sectors[si][1]
                if c_cl - c_fl < 88:
                    report.error(p + f"Crusher sector {si} (tag {tag}) has insufficient headroom ({c_cl - c_fl} < 88).")
                for adj_li in sector_two_sided_lines.get(si, ()):
                    _av1, _av2, _af, _as, _at, afs, abs_i = linedefs[adj_li]
                    f_up = _clean_name(sidedefs[afs][2])
                    b_up = _clean_name(sidedefs[abs_i][2])
                    if (not f_up or f_up == "-") or (not b_up or b_up == "-"):
                        report.error(p + f"Crusher sector {si} linedef {adj_li} missing upper texture on moving face.")
        elif special in (SPECIAL_W1_DOOR_OPEN_STAY, SPECIAL_S1_DOOR_OPEN_STAY):
            for si in targets:
                d_fl, d_cl = sectors[si][0], sectors[si][1]
                label = "Remote switch door" if special == SPECIAL_S1_DOOR_OPEN_STAY else "Trap door"
                if d_cl != d_fl:
                    report.error(p + f"{label} sector {si} (tag {tag}) is not closed ({d_fl} != {d_cl}).")
                if not any(sectors[nb][1] >= d_fl + 96 for nb in sector_adj[si]):
                    report.error(p + f"{label} sector {si} (tag {tag}) lacks >= 96 adjacent ceiling headroom.")

    # Validate binary door clearance (Doom opens manual doors to lowest adjacent ceiling - 4)
    checked_door_secs: set[int] = set()
    door_specials = (1, 26, 27, 28, 31, 32, 33, 34)
    for li, (_v1, _v2, _flags, special, _tag, fside, bside) in enumerate(linedefs):
        if special not in door_specials or bside == 0xFFFF:
            continue
        f_sid = sidedefs[fside][5]
        b_sid = sidedefs[bside][5]
        d_sid = b_sid if sectors[b_sid][0] == sectors[b_sid][1] else (f_sid if sectors[f_sid][0] == sectors[f_sid][1] else -1)
        if d_sid < 0 or d_sid in checked_door_secs:
            continue
        checked_door_secs.add(d_sid)
        nbs = sector_adj[d_sid]
        d_fl = sectors[d_sid][0]
        if len(nbs) < 2:
            report.error(p + f"Door sector {d_sid} (linedef {li}) has fewer than 2 adjacent sectors ({len(nbs)}).")
            continue
        open_h = min(sectors[nb][1] for nb in nbs) - 4 - d_fl
        if open_h < 56:
            report.error(p + f"Door sector {d_sid} (linedef {li}) is jammed (open headroom {open_h} < 56).")

    # Validate things
    has_p1 = False
    for ti, (_x, _y, _ang, type_id, _flags) in enumerate(things):
        if type_id == 1:
            has_p1 = True
        if game == "doom1" and type_id in DOOM2_ONLY_IDS:
            report.error(p + f"Doom I map contains Doom II-only Thing ID {type_id} (#{ti}).")
    if not has_p1:
        report.error(p + "Map is missing Player 1 Start (Thing ID 1).")

    # Validate BSP tree (non-empty, acyclic, valid bboxes, single-sector convex subsectors)
    if not nodes or not ssectors or not segs:
        report.error(p + "BSP lumps (NODES/SSECTORS/SEGS) are empty.")
        return

    for si, (v1, v2, _ang, ld_i, side, _off) in enumerate(segs):
        if not (0 <= v1 < len(verts) and 0 <= v2 < len(verts)):
            report.error(p + f"Seg {si} invalid vertices.")
            return
        if not (0 <= ld_i < len(linedefs)):
            report.error(p + f"Seg {si} invalid linedef {ld_i}.")
            return
        if side not in (0, 1):
            report.error(p + f"Seg {si} invalid side {side}.")
            return

    visited_nodes: set[int] = set()
    visited_ssec: set[int] = set()

    def walk(ref: int, stack: set[int]) -> None:
        if ref & SUBSECTOR_FLAG:
            ss_idx = ref & (~SUBSECTOR_FLAG)
            if ss_idx >= len(ssectors):
                report.error(p + f"Subsector index {ss_idx} out of range.")
                return
            visited_ssec.add(ss_idx)
            count, first = ssectors[ss_idx]
            if count <= 0 or first + count > len(segs):
                report.error(p + f"Subsector {ss_idx} invalid seg range ({first}, +{count}).")
                return
            # Check single sector
            sec_ids = set()
            for sg in segs[first : first + count]:
                ld = linedefs[sg[3]]
                sd_idx = ld[5] if sg[4] == 0 else ld[6]
                sec_ids.add(sidedefs[sd_idx][5])
            if len(sec_ids) > 1:
                report.error(p + f"Subsector {ss_idx} spans multiple sectors: {sec_ids}.")
            return

        if ref >= len(nodes):
            report.error(p + f"Node index {ref} out of range.")
            return
        if ref in stack:
            report.error(p + f"BSP cycle detected at node {ref}.")
            return
        visited_nodes.add(ref)
        n = nodes[ref]
        # Verify bbox ordering (top>=bottom, right>=left)
        if n[4] < n[5] or n[7] < n[6]:
            report.error(p + f"Node {ref} invalid right bbox {n[4:8]}.")
        if n[8] < n[9] or n[11] < n[10]:
            report.error(p + f"Node {ref} invalid left bbox {n[8:12]}.")
        stack.add(ref)
        walk(n[12], stack)
        walk(n[13], stack)
        stack.remove(ref)

    walk(len(nodes) - 1, set())
    if len(visited_nodes) != len(nodes):
        report.warn(p + f"{len(nodes) - len(visited_nodes)} unreachable BSP node(s).")
    if len(visited_ssec) != len(ssectors):
        report.warn(p + f"{len(ssectors) - len(visited_ssec)} unreachable subsector(s).")

    # Validate REJECT exact byte size
    expected_reject = (len(sectors) * len(sectors) + 7) // 8
    if len(lump_map["REJECT"]) != expected_reject:
        report.error(p + f"REJECT size {len(lump_map['REJECT'])} != expected {expected_reject}.")

    # Validate BLOCKMAP header, offsets, 0x0000 prefix, 0xFFFF terminator
    bm = lump_map["BLOCKMAP"]
    if len(bm) < 10 or len(bm) % 2 != 0:
        report.error(p + "BLOCKMAP lump is malformed.")
        return
    words = struct.unpack(f"<{len(bm) // 2}H", bm)
    cols, rows = words[2], words[3]
    header_end = 4 + cols * rows
    if cols <= 0 or rows <= 0 or header_end > len(words):
        report.error(p + f"BLOCKMAP dimensions {cols}x{rows} exceed lump size.")
        return
    for bi in range(cols * rows):
        ofs = words[4 + bi]
        if ofs < header_end or ofs >= len(words):
            report.error(p + f"BLOCKMAP cell {bi} offset {ofs} out of range.")
            return
        if words[ofs] != 0x0000:
            report.error(p + f"BLOCKMAP cell {bi} missing 0x0000 header.")
            return
        cur = ofs + 1
        while cur < len(words) and words[cur] != 0xFFFF:
            if words[cur] >= len(linedefs):
                report.error(p + f"BLOCKMAP cell {bi} references invalid linedef {words[cur]}.")
                return
            cur += 1
        if cur >= len(words):
            report.error(p + f"BLOCKMAP cell {bi} missing 0xFFFF terminator.")
            return


def _validate_info_lump(
    lump_name: str,
    payload: bytes,
    map_slots: set[str],
    game: str,
    known_flats: set[str],
    report: ValidationReport,
) -> None:
    from .campaign import DOOM1_MUSIC, DOOM2_MUSIC, UNIVERSAL_SKIES

    try:
        text = payload.decode("ascii")
    except UnicodeDecodeError:
        report.error(f"[{lump_name}] Lump contains non-ASCII bytes.")
        return

    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                report.error(f"[{lump_name}] Unbalanced closing brace.")
                return
    if depth != 0:
        report.error(f"[{lump_name}] Unbalanced braces (depth {depth}).")
        return

    allowed_music = set(DOOM1_MUSIC if game == "doom1" else DOOM2_MUSIC)
    found_slots: set[str] = set()
    for m in re.finditer(r"^\s*map\s+(MAP\d\d|E[1-4]M[1-9])\b", text, flags=re.IGNORECASE | re.MULTILINE):
        found_slots.add(m.group(1).upper())
    if map_slots and not map_slots.issubset(found_slots):
        missing = sorted(map_slots - found_slots)
        report.error(f"[{lump_name}] Missing map block(s): {missing}.")

    for m in re.finditer(r'(?:skytexture|sky1)\s*=\s*"([^"]+)"', text, flags=re.IGNORECASE):
        sky = m.group(1).upper()
        if sky not in UNIVERSAL_SKIES:
            report.error(f"[{lump_name}] Sky texture '{sky}' is not universal.")

    for m in re.finditer(r'music\s*=\s*"([^"]+)"', text, flags=re.IGNORECASE):
        mus = m.group(1).upper()
        if mus not in allowed_music:
            report.error(f"[{lump_name}] Music lump '{mus}' is not universal for {game}.")

    for m in re.finditer(r'(?:interbackdrop|flat)\s*=\s*"([^"]+)"', text, flags=re.IGNORECASE):
        fl = m.group(1).upper()
        if fl not in known_flats:
            report.error(f"[{lump_name}] Intermission flat '{fl}' is not in known flats.")

    for m in re.finditer(r'(?:nextsecret|secretnext)\s*=\s*"([^"]+)"', text, flags=re.IGNORECASE):
        target = m.group(1).upper()
        if map_slots and target not in map_slots:
            report.error(f"[{lump_name}] Secret exit target '{target}' is missing from PWAD maps.")


def validate_wad(
    wad_bytes_or_path: bytes | str | Path,
    game: str = "doom2",
    allowed_textures: set[str] | None = None,
    allowed_flats: set[str] | None = None,
    map_format: str = "auto",
    check_walkability: bool = False,
) -> ValidationReport:
    """Parse and strictly validate a PWAD file or bytes."""
    report = ValidationReport()
    if isinstance(wad_bytes_or_path, (str, Path)):
        raw = Path(wad_bytes_or_path).read_bytes()
    else:
        raw = wad_bytes_or_path

    try:
        ident, lumps = read_wad_directory(raw)
    except Exception as exc:
        report.error(str(exc))
        return report

    if ident != "PWAD":
        report.warn(f"Expected PWAD header, got {ident}.")

    known_tex = set(allowed_textures) if allowed_textures is not None else set(get_all_theme_textures(include_external=True))
    known_flats = set(allowed_flats) if allowed_flats is not None else set(get_all_theme_flats(include_external=True))
    known_flats.add("F_SKY1")

    # Auto-merge embedded textures/flats carried inside this PWAD
    lump_names = {nm for nm, _p in lumps}
    if lump_names & {"TEXTURE1", "TEXTURE2", "F_START", "FF_START"}:
        try:
            pack = parse_wad_texture_pack(raw, source_name="embedded.wad")
            known_tex.update(pack.get("all_textures", ()))
            known_flats.update(pack.get("all_flats", ()))
        except Exception:
            pass

    map_slots: set[str] = set()
    info_lumps: list[tuple[str, bytes]] = []

    i = 0
    while i < len(lumps):
        name, payload = lumps[i]
        if MAP_HEADER_RE.match(name):
            map_slots.add(name.upper())
            # Phase 21: UDMF TEXTMAP ... ENDMAP map format
            if i + 1 < len(lumps) and lumps[i + 1][0] == "TEXTMAP":
                textmap_bytes = lumps[i + 1][1]
                j = i + 2
                found_end = False
                while j < len(lumps):
                    if lumps[j][0] == "ENDMAP":
                        found_end = True
                        break
                    j += 1
                if not found_end:
                    report.error(f"[{name}] UDMF map missing ENDMAP marker.")
                    break
                if map_format == "vanilla":
                    report.error(f"[{name}] UDMF map format is not allowed in vanilla mode.")
                _validate_udmf_map(name, textmap_bytes, game, report, known_tex, known_flats)
                i = j + 1
                continue
            # Next 10 lumps must match exact Doom map lump order
            if i + len(MAP_LUMP_ORDER) >= len(lumps):
                report.error(f"[{name}] Missing required map lumps.")
                break
            lump_map: dict[str, bytes] = {}
            order_ok = True
            for k, expected in enumerate(MAP_LUMP_ORDER, start=1):
                got_name, got_data = lumps[i + k]
                if got_name != expected:
                    report.error(f"[{name}] Expected lump {expected} at offset +{k}, got {got_name}.")
                    order_ok = False
                lump_map[got_name] = got_data
            if order_ok:
                _validate_map(name, lump_map, game, report, known_tex, known_flats, map_format=map_format)
            i += len(MAP_LUMP_ORDER) + 1
        else:
            if name in ("UMAPINFO", "MAPINFO", "ZMAPINFO"):
                info_lumps.append((name, payload))
            i += 1

    for lname, payload in info_lumps:
        _validate_info_lump(lname, payload, map_slots, game, known_flats, report)

    if report.maps_checked == 0 and report.ok:
        report.error("No valid maps found in PWAD.")
    elif check_walkability and report.ok:
        wrep = verify_walkability(raw, game=game)
        if not wrep.ok:
            for msg in wrep.details:
                report.error(msg)
    return report


@dataclass
class WalkabilityReport:
    ok: bool = True
    maps_checked: int = 0
    reachable_pct: float = 100.0
    exit_reachable: bool = True
    keys_total: int = 0
    keys_reachable: int = 0
    monsters_total: int = 0
    monsters_reachable: int = 0
    secrets_total: int = 0
    secrets_reachable: int = 0
    uv_max_ok: bool = True
    details: list[str] = field(default_factory=list)
    per_map: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> str:
        uv_part = ""
        if self.monsters_total or self.secrets_total:
            uv_lbl = "OK" if self.uv_max_ok else "FAIL"
            uv_part = f", UV-Max: {uv_lbl} (kills {self.monsters_reachable}/{self.monsters_total}, secrets {self.secrets_reachable}/{self.secrets_total})"
        if self.ok:
            return (
                f"WALKABLE ({self.maps_checked} map(s), "
                f"{self.reachable_pct:.1f}% sectors, "
                f"keys {self.keys_reachable}/{self.keys_total}, exit OK{uv_part})"
            )
        return (
            f"UNREACHABLE ({self.maps_checked} map(s), "
            f"{self.reachable_pct:.1f}% sectors, "
            f"keys {self.keys_reachable}/{self.keys_total}, "
            f"exit {'OK' if self.exit_reachable else 'NO'}{uv_part}): "
            f"{'; '.join(self.details[:3])}"
        )


def _dist2_point_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx = x2 - x1
    dy = y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        ex, ey = px - x1, py - y1
        return ex * ex + ey * ey
    t = ((px - x1) * dx + (py - y1) * dy) / denom
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    ex = px - (x1 + t * dx)
    ey = py - (y1 + t * dy)
    return ex * ex + ey * ey


def _verify_map_walkability(slot: str, lump_map: dict[str, bytes]) -> dict[str, Any]:
    verts = [struct.unpack_from("<hh", lump_map["VERTEXES"], i) for i in range(0, len(lump_map["VERTEXES"]), 4)]
    sectors = [struct.unpack_from("<hh8s8shhH", lump_map["SECTORS"], i) for i in range(0, len(lump_map["SECTORS"]), 26)]
    sidedefs = [struct.unpack_from("<hh8s8s8sh", lump_map["SIDEDEFS"], i) for i in range(0, len(lump_map["SIDEDEFS"]), 30)]
    linedefs = [struct.unpack_from("<HHHHHHH", lump_map["LINEDEFS"], i) for i in range(0, len(lump_map["LINEDEFS"]), 14)]
    things = [struct.unpack_from("<hhhHH", lump_map["THINGS"], i) for i in range(0, len(lump_map["THINGS"]), 10)]
    segs = [struct.unpack_from("<hhhhhh", lump_map["SEGS"], i) for i in range(0, len(lump_map["SEGS"]), 12)]
    ssectors = [struct.unpack_from("<HH", lump_map["SSECTORS"], i) for i in range(0, len(lump_map["SSECTORS"]), 4)]
    nodes = [struct.unpack_from("<hhhhhhhhhhhhHH", lump_map["NODES"], i) for i in range(0, len(lump_map["NODES"]), 28)]

    p1_list = [(x, y) for (x, y, _ang, tid, _fl) in things if tid == 1]
    if not p1_list or not ssectors or not segs:
        return {
            "slot": slot, "ok": False, "exit_reachable": False,
            "keys_total": 0, "keys_reachable": 0, "reachable_pct": 0.0,
            "details": [f"[{slot}] Missing Player 1 Start or BSP tree."],
        }
    # Doom gives control to the LAST Thing 1 (skipping earlier Boom voodoo dolls)
    start_x, start_y = p1_list[-1]

    # Precompute subsector -> sector id
    ssec_sector: list[int] = []
    for count, first in ssectors:
        if count > 0 and first < len(segs):
            _v1, _v2, _ang, ld_i, side, _off = segs[first]
            ld = linedefs[ld_i]
            sd_idx = ld[5] if side == 0 else ld[6]
            ssec_sector.append(sidedefs[sd_idx][5])
        else:
            ssec_sector.append(-1)

    root_node = len(nodes) - 1
    bsp_cache: dict[tuple[int, int], int] = {}

    def point_sector(px: int, py: int) -> int:
        hit = bsp_cache.get((px, py))
        if hit is not None:
            return hit
        if root_node < 0:
            sec = ssec_sector[0] if ssec_sector else -1
            bsp_cache[(px, py)] = sec
            return sec
        ref = root_node
        steps = 0
        while not (ref & SUBSECTOR_FLAG):
            if ref < 0 or ref >= len(nodes) or steps > len(nodes):
                bsp_cache[(px, py)] = -1
                return -1
            nx, ny, ndx, ndy = nodes[ref][0], nodes[ref][1], nodes[ref][2], nodes[ref][3]
            cross = ndx * (py - ny) - ndy * (px - nx)
            ref = nodes[ref][12] if cross <= 0 else nodes[ref][13]
            steps += 1
        ss_idx = ref & (~SUBSECTOR_FLAG)
        sec = ssec_sector[ss_idx] if 0 <= ss_idx < len(ssec_sector) else -1
        bsp_cache[(px, py)] = sec
        return sec

    # Build sector adjacency, tag lookup, manual doors, blocking segments, and triggers
    n_sec = len(sectors)
    sector_adj: list[set[int]] = [set() for _ in range(n_sec)]
    tag_to_sectors: dict[int, list[int]] = {}
    for si, sec in enumerate(sectors):
        if sec[6]:
            tag_to_sectors.setdefault(sec[6], []).append(si)

    bucket_shift = 7  # 128u spatial buckets
    block_buckets: dict[tuple[int, int], list[tuple[int, int, int, int]]] = {}
    trig_buckets: dict[tuple[int, int], list[tuple[int, int, int, int, int, int]]] = {}
    door_req: dict[int, str | None] = {}
    key_door_map = {26: "blue", 27: "yellow", 28: "red", 32: "blue", 33: "red", 34: "yellow"}
    manual_door_specials = (1, 26, 27, 28, 31, 32, 33, 34)
    trig_specials = {
        SPECIAL_S1_EXIT, SPECIAL_S1_SECRET_EXIT, SPECIAL_W1_EXIT,
        SPECIAL_S1_FLOOR_LOWER_LOWEST, SPECIAL_S1_BRIDGE_RAISE, SPECIAL_S1_DOOR_OPEN_STAY,
        SPECIAL_SR_LIFT, SPECIAL_WR_LIFT, SPECIAL_W1_DOOR_OPEN_STAY, SPECIAL_W1_FLOOR_LOWER_LOWEST,
        SPECIAL_WR_TELEPORT, SPECIAL_BOOM_SILENT_TELEPORT,
    }
    sector_bboxes: list[list[int]] = [[10**9, 10**9, -10**9, -10**9] for _ in range(n_sec)]

    def _add_to_buckets(
        buckets: dict[tuple[int, int], list], x1: int, y1: int, x2: int, y2: int, item: Any, pad: int = 0
    ) -> None:
        bx0 = (min(x1, x2) - pad) >> bucket_shift
        bx1 = (max(x1, x2) + pad) >> bucket_shift
        by0 = (min(y1, y2) - pad) >> bucket_shift
        by1 = (max(y1, y2) + pad) >> bucket_shift
        for bx in range(bx0, bx1 + 1):
            for by in range(by0, by1 + 1):
                buckets.setdefault((bx, by), []).append(item)

    for v1, v2, flags, special, tag, fside, bside in linedefs:
        x1, y1 = verts[v1]
        x2, y2 = verts[v2]
        f_sid = sidedefs[fside][5]
        for vx, vy in ((x1, y1), (x2, y2)):
            bb = sector_bboxes[f_sid]
            if vx < bb[0]: bb[0] = vx
            if vy < bb[1]: bb[1] = vy
            if vx > bb[2]: bb[2] = vx
            if vy > bb[3]: bb[3] = vy
        if bside == 0xFFFF or (flags & ML_IMPASSABLE):
            _add_to_buckets(block_buckets, x1, y1, x2, y2, (x1, y1, x2, y2), pad=16)
        if bside != 0xFFFF:
            b_sid = sidedefs[bside][5]
            sector_adj[f_sid].add(b_sid)
            sector_adj[b_sid].add(f_sid)
            for vx, vy in ((x1, y1), (x2, y2)):
                bb = sector_bboxes[b_sid]
                if vx < bb[0]: bb[0] = vx
                if vy < bb[1]: bb[1] = vy
                if vx > bb[2]: bb[2] = vx
                if vy > bb[3]: bb[3] = vy
            if special in manual_door_specials:
                req = key_door_map.get(special)
                if sectors[b_sid][0] == sectors[b_sid][1]:
                    door_req[b_sid] = req
                elif sectors[f_sid][0] == sectors[f_sid][1]:
                    door_req[f_sid] = req
        if special in trig_specials:
            _add_to_buckets(trig_buckets, x1, y1, x2, y2, (x1, y1, x2, y2, special, tag), pad=64)

    # Keys & teleport landings
    key_id_map = {5: "blue", 40: "blue", 6: "yellow", 39: "yellow", 13: "red", 38: "red"}
    keys_info: list[tuple[int, int, str]] = []
    key_buckets: dict[tuple[int, int], list[int]] = {}
    tp_dests: list[tuple[int, int, int]] = []  # (x, y, sector_id)
    for x, y, _ang, tid, _fl in things:
        if tid in key_id_map:
            ki = len(keys_info)
            keys_info.append((x, y, key_id_map[tid]))
            key_buckets.setdefault((x >> bucket_shift, y >> bucket_shift), []).append(ki)
        elif tid == 14:
            tp_dests.append((x, y, point_sector(x, y)))

    STEP = 16
    CLR2 = 12 * 12  # >=12u clearance from impassable / 1-sided walls
    clear_cache: dict[tuple[int, int], bool] = {}

    def is_clear(gx: int, gy: int) -> bool:
        hit = clear_cache.get((gx, gy))
        if hit is not None:
            return hit
        px = gx * STEP + 8
        py = gy * STEP + 8
        sec = point_sector(px, py)
        if sec < 0:
            clear_cache[(gx, gy)] = False
            return False
        for x1, y1, x2, y2 in block_buckets.get((px >> bucket_shift, py >> bucket_shift), ()):
            if _dist2_point_seg(px, py, x1, y1, x2, y2) < CLR2:
                clear_cache[(gx, gy)] = False
                return False
        clear_cache[(gx, gy)] = True
        return True

    have_keys: set[str] = set()
    reached_key_indices: set[int] = set()
    opened_tags: set[int] = set()
    lowered_tags: set[int] = set()
    active_lift_tags: set[int] = set()
    raised_tags: set[int] = set()
    exit_reachable = False

    def eff_state(sid: int) -> tuple[int, int, int]:
        """Return (min_floor, max_floor, ceil) accounting for unlocked doors, bars, bridges, and active lifts."""
        raw_fl, cl = sectors[sid][0], sectors[sid][1]
        min_fl = raw_fl
        max_fl = raw_fl
        tag = sectors[sid][6]
        nbs = sector_adj[sid]
        if tag in lowered_tags and nbs:
            min_fl = min(raw_fl, min(sectors[nb][0] for nb in nbs))
            max_fl = min_fl
        elif tag in active_lift_tags and nbs:
            min_fl = min(raw_fl, min(sectors[nb][0] for nb in nbs))
            max_fl = raw_fl
        if tag in raised_tags and nbs:
            higher = [sectors[nb][0] for nb in nbs if sectors[nb][0] > max_fl]
            if higher:
                min_fl = max_fl = max(max_fl, min(higher))
        if sid in door_req:
            req = door_req[sid]
            if req is None or req in have_keys:
                if nbs:
                    cl = max(cl, min(sectors[nb][1] for nb in nbs) - 4)
        if tag in opened_tags and nbs:
            cl = max(cl, min(sectors[nb][1] for nb in nbs) - 4)
        return min_fl, max_fl, cl

    def eff_heights(sid: int) -> tuple[int, int]:
        min_fl, _max_fl, cl = eff_state(sid)
        return min_fl, cl

    def can_step(src_sid: int, dst_sid: int) -> bool:
        if src_sid == dst_sid:
            s0, _s1, sc = eff_state(src_sid)
            return sc - s0 >= 56
        s0, s1, sc = eff_state(src_sid)
        d0, _d1, dc = eff_state(dst_sid)
        if d0 - s1 > 24:
            return False
        if min(sc, dc) - max(s0, d0) < 56:
            return False
        return True

    start_gx = start_x // STEP
    start_gy = start_y // STEP
    seed_cells: list[tuple[int, int]] = []
    for ox, oy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
        if is_clear(start_gx + ox, start_gy + oy):
            seed_cells.append((start_gx + ox, start_gy + oy))
            break
    if not seed_cells:
        seed_cells.append((start_gx, start_gy))

    visited: set[tuple[int, int]] = set(seed_cells)
    visited_sectors: set[int] = set()
    blocked_frontier: list[tuple[int, int, int, int]] = []  # (src_sid, ngx, ngy, dst_sid)
    queue: deque[tuple[int, int]] = deque(seed_cells)
    used_tp_tags: set[int] = set()
    state_changed = False

    def activate_at(gx: int, gy: int) -> None:
        nonlocal exit_reachable, state_changed
        px = gx * STEP + 8
        py = gy * STEP + 8
        bkey = (px >> bucket_shift, py >> bucket_shift)
        # Pick up nearby keys
        for bx in (bkey[0] - 1, bkey[0], bkey[0] + 1):
            for by in (bkey[1] - 1, bkey[1], bkey[1] + 1):
                for ki in key_buckets.get((bx, by), ()):
                    if ki in reached_key_indices:
                        continue
                    kx, ky, kcol = keys_info[ki]
                    if abs(px - kx) <= 36 and abs(py - ky) <= 36:
                        reached_key_indices.add(ki)
                        if kcol not in have_keys:
                            have_keys.add(kcol)
                            state_changed = True
        # Activate nearby switches / walkovers / teleporters
        for x1, y1, x2, y2, spec, tag in trig_buckets.get(bkey, ()):
            d2 = _dist2_point_seg(px, py, x1, y1, x2, y2)
            if spec in (SPECIAL_S1_EXIT, SPECIAL_S1_SECRET_EXIT) and d2 <= 64 * 64:
                exit_reachable = True
            elif spec == SPECIAL_W1_EXIT and d2 <= 24 * 24:
                exit_reachable = True
            elif spec == SPECIAL_S1_DOOR_OPEN_STAY and d2 <= 64 * 64 and tag and tag not in opened_tags:
                opened_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_W1_DOOR_OPEN_STAY and d2 <= 24 * 24 and tag and tag not in opened_tags:
                opened_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_S1_FLOOR_LOWER_LOWEST and d2 <= 64 * 64 and tag and tag not in lowered_tags:
                lowered_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_SR_LIFT and d2 <= 64 * 64 and tag and tag not in active_lift_tags:
                active_lift_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_W1_FLOOR_LOWER_LOWEST and d2 <= 24 * 24 and tag and tag not in lowered_tags:
                lowered_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_WR_LIFT and d2 <= 24 * 24 and tag and tag not in active_lift_tags:
                active_lift_tags.add(tag)
                state_changed = True
            elif spec == SPECIAL_S1_BRIDGE_RAISE and d2 <= 64 * 64 and tag and tag not in raised_tags:
                raised_tags.add(tag)
                state_changed = True
            elif spec in (SPECIAL_WR_TELEPORT, SPECIAL_BOOM_SILENT_TELEPORT) and d2 <= 24 * 24 and tag and tag not in used_tp_tags:
                used_tp_tags.add(tag)
                target_sids = set(tag_to_sectors.get(tag, ()))
                for tx, ty, tsid in tp_dests:
                    if tsid in target_sids:
                        tgx, tgy = tx // STEP, ty // STEP
                        for ox, oy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                            nc = (tgx + ox, tgy + oy)
                            if nc not in visited and is_clear(nc[0], nc[1]):
                                visited.add(nc)
                                queue.append(nc)
                                state_changed = True
                                break

    # Fixpoint BFS expansion
    while True:
        state_changed = False
        while queue:
            gx, gy = queue.popleft()
            px = gx * STEP + 8
            py = gy * STEP + 8
            src_sid = point_sector(px, py)
            if src_sid < 0:
                continue
            visited_sectors.add(src_sid)
            activate_at(gx, gy)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ngx, ngy = gx + dx, gy + dy
                if (ngx, ngy) in visited:
                    continue
                if not is_clear(ngx, ngy):
                    continue
                dst_sid = point_sector(ngx * STEP + 8, ngy * STEP + 8)
                if dst_sid < 0:
                    continue
                if can_step(src_sid, dst_sid):
                    visited.add((ngx, ngy))
                    queue.append((ngx, ngy))
                else:
                    blocked_frontier.append((src_sid, ngx, ngy, dst_sid))

        if not state_changed:
            break
        still_blocked: list[tuple[int, int, int, int]] = []
        reopened = 0
        for src_sid, ngx, ngy, dst_sid in blocked_frontier:
            if (ngx, ngy) in visited:
                continue
            if can_step(src_sid, dst_sid):
                visited.add((ngx, ngy))
                queue.append((ngx, ngy))
                reopened += 1
            else:
                still_blocked.append((src_sid, ngx, ngy, dst_sid))
        blocked_frontier = still_blocked
        if not queue and not reopened:
            break

    # Compute non-isolated player-component sectors for reachable_pct
    start_sid = point_sector(start_x, start_y)
    comp: set[int] = set()
    if start_sid >= 0:
        cq: deque[int] = deque([start_sid])
        comp.add(start_sid)
        for t in used_tp_tags:
            for si in tag_to_sectors.get(t, ()):
                if si not in comp:
                    comp.add(si)
                    cq.append(si)
        while cq:
            cur = cq.popleft()
            for nb in sector_adj[cur]:
                if nb not in comp:
                    comp.add(nb)
                    cq.append(nb)

    eligible_secs = [si for si in comp if eff_heights(si)[1] - eff_heights(si)[0] >= 56]
    if eligible_secs:
        reach_pct = 100.0 * sum(1 for si in eligible_secs if si in visited_sectors) / len(eligible_secs)
    else:
        reach_pct = 100.0

    # UV-Max reachability: 100% secrets (special == 9) & 100% monsters (direct, sight window >=16u, or TP exit)
    secret_sids = [si for si, sec in enumerate(sectors) if sec[5] == 9]
    secrets_total = len(secret_sids)
    secrets_reachable = sum(1 for si in secret_sids if si in visited_sectors)

    # Sectors linked to a visited sector via sight-open two-sided linedef (cages/lowered alcoves)
    sight_adj: set[int] = set(visited_sectors)
    for _v1, _v2, _fl, _sp, _tg, fs, bs in linedefs:
        if bs == 0xFFFF or fs >= len(sidedefs) or bs >= len(sidedefs):
            continue
        s1, s2 = sidedefs[fs][5], sidedefs[bs][5]
        f1, c1 = eff_heights(s1)
        f2, c2 = eff_heights(s2)
        if min(c1, c2) - max(f1, f2) >= 16:
            if s1 in visited_sectors:
                sight_adj.add(s2)
            if s2 in visited_sectors:
                sight_adj.add(s1)
    # Also include teleport ambush closets whose WR 97 / 208 exit lands in a visited sector
    tp_exit_secs: set[int] = set()
    for _v1, _v2, _fl, sp, tg, fs, bs in linedefs:
        if sp in (SPECIAL_WR_TELEPORT, SPECIAL_BOOM_SILENT_TELEPORT) and tg:
            if any(ts in visited_sectors for ts in tag_to_sectors.get(tg, ())):
                if fs < len(sidedefs):
                    tp_exit_secs.add(sidedefs[fs][5])
                if bs != 0xFFFF and bs < len(sidedefs):
                    tp_exit_secs.add(sidedefs[bs][5])
    # Expand 1-2 hops inside TP closet sectors
    tp_reach: set[int] = set(tp_exit_secs)
    for _hop in range(2):
        add_s: set[int] = set()
        for ts in tp_reach:
            for nb in sector_adj[ts]:
                add_s.add(nb)
        tp_reach |= add_s
    monster_ok_secs = sight_adj | tp_reach

    monsters_total = 0
    monsters_reachable = 0
    for tx, ty, _ang, tid, _mfl in things:
        tdef = THINGS_BY_ID.get(tid)
        if tdef is not None and tdef.category == "monster":
            monsters_total += 1
            msid = point_sector(tx, ty)
            if msid in monster_ok_secs:
                monsters_reachable += 1

    keys_total = len(keys_info)
    keys_reached = len(reached_key_indices)
    details: list[str] = []
    if not exit_reachable:
        details.append(f"[{slot}] Exit switch/line is NOT reachable from Player 1 Start.")
    if keys_reached < keys_total:
        missed = [keys_info[i][2] for i in range(keys_total) if i not in reached_key_indices]
        details.append(f"[{slot}] Unreachable key(s): {', '.join(missed)}.")

    ok = exit_reachable and (keys_reached == keys_total)
    uv_max_ok = (monsters_reachable == monsters_total) and (secrets_reachable == secrets_total)
    return {
        "slot": slot,
        "ok": ok,
        "exit_reachable": exit_reachable,
        "keys_total": keys_total,
        "keys_reachable": keys_reached,
        "monsters_total": monsters_total,
        "monsters_reachable": monsters_reachable,
        "secrets_total": secrets_total,
        "secrets_reachable": secrets_reachable,
        "uv_max_ok": uv_max_ok,
        "reachable_pct": round(reach_pct, 1),
        "details": details,
    }


def verify_walkability(
    wad_bytes_or_path: bytes | str | Path,
    game: str = "doom2",
) -> WalkabilityReport:
    """Run strict 16u-radius BSP reachability verification across every map in a PWAD."""
    del game  # Reserved for future game-specific checks
    rep = WalkabilityReport()
    if isinstance(wad_bytes_or_path, (str, Path)):
        raw = Path(wad_bytes_or_path).read_bytes()
    else:
        raw = wad_bytes_or_path
    try:
        _ident, lumps = read_wad_directory(raw)
    except Exception as exc:
        rep.ok = False
        rep.details.append(str(exc))
        return rep

    i = 0
    pct_sum = 0.0
    while i < len(lumps):
        name, _payload = lumps[i]
        if MAP_HEADER_RE.match(name) and i + 1 < len(lumps) and lumps[i + 1][0] == "TEXTMAP":
            textmap_bytes = lumps[i + 1][1]
            j = i + 2
            while j < len(lumps) and lumps[j][0] != "ENDMAP":
                j += 1
            mr = _verify_udmf_map_walkability(name, textmap_bytes)
            rep.per_map.append(mr)
            rep.maps_checked += 1
            rep.keys_total += mr["keys_total"]
            rep.keys_reachable += mr["keys_reachable"]
            rep.monsters_total += mr.get("monsters_total", 0)
            rep.monsters_reachable += mr.get("monsters_reachable", 0)
            rep.secrets_total += mr.get("secrets_total", 0)
            rep.secrets_reachable += mr.get("secrets_reachable", 0)
            if not mr.get("uv_max_ok", True):
                rep.uv_max_ok = False
            pct_sum += mr["reachable_pct"]
            if not mr["exit_reachable"]:
                rep.exit_reachable = False
            if not mr["ok"]:
                rep.ok = False
            rep.details.extend(mr["details"])
            i = j + 1
        elif MAP_HEADER_RE.match(name) and i + len(MAP_LUMP_ORDER) < len(lumps):
            lump_map: dict[str, bytes] = {}
            ok_ord = True
            for k, expected in enumerate(MAP_LUMP_ORDER, start=1):
                gn, gd = lumps[i + k]
                if gn != expected:
                    ok_ord = False
                lump_map[gn] = gd
            if ok_ord:
                mr = _verify_map_walkability(name, lump_map)
                rep.per_map.append(mr)
                rep.maps_checked += 1
                rep.keys_total += mr["keys_total"]
                rep.keys_reachable += mr["keys_reachable"]
                rep.monsters_total += mr.get("monsters_total", 0)
                rep.monsters_reachable += mr.get("monsters_reachable", 0)
                rep.secrets_total += mr.get("secrets_total", 0)
                rep.secrets_reachable += mr.get("secrets_reachable", 0)
                if not mr.get("uv_max_ok", True):
                    rep.uv_max_ok = False
                pct_sum += mr["reachable_pct"]
                if not mr["exit_reachable"]:
                    rep.exit_reachable = False
                if not mr["ok"]:
                    rep.ok = False
                rep.details.extend(mr["details"])
            i += len(MAP_LUMP_ORDER) + 1
        else:
            i += 1

    if rep.maps_checked == 0:
        rep.ok = False
        rep.details.append("No maps found in PWAD for walkability verification.")
    else:
        rep.reachable_pct = round(pct_sum / rep.maps_checked, 1)
    return rep


def _validate_udmf_map(
    slot: str,
    textmap_bytes: bytes,
    game: str,
    report: ValidationReport,
    known_tex: set[str],
    known_flats: set[str],
) -> None:
    from .udmf import parse_udmf_textmap

    del game
    report.maps_checked += 1
    p = f"[{slot}] "
    try:
        text = textmap_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        report.error(p + f"TEXTMAP is not valid UTF-8: {exc}")
        return
    data = parse_udmf_textmap(text)
    if data["namespace"] not in ("zdoom", "hexen", "doom"):
        report.error(p + f"Unsupported UDMF namespace '{data['namespace']}'.")
    verts = data["vertices"]
    secs = data["sectors"]
    sdefs = data["sidedefs"]
    lds = data["linedefs"]
    things = data["things"]
    if not verts or not secs or not sdefs or not lds:
        report.error(p + "UDMF map has empty core geometry blocks.")
        return

    tag_to_secs: dict[int, list[int]] = {}
    for si, s in enumerate(secs):
        fl = float(s.get("heightfloor", 0))
        cl = float(s.get("heightceiling", 0))
        if cl < fl:
            report.error(p + f"UDMF sector {si} ceiling ({cl}) < floor ({fl}).")
        ft = str(s.get("texturefloor", "")).upper()
        ct = str(s.get("textureceiling", "")).upper()
        if ft and ft not in known_flats:
            report.error(p + f"UDMF sector {si} unknown floor flat '{ft}'.")
        if ct and ct not in known_flats:
            report.error(p + f"UDMF sector {si} unknown ceiling flat '{ct}'.")
        sid = int(s.get("id", 0) or 0)
        if sid:
            tag_to_secs.setdefault(sid, []).append(si)

    for sdi, sd in enumerate(sdefs):
        sec_i = int(sd.get("sector", -1))
        if not (0 <= sec_i < len(secs)):
            report.error(p + f"UDMF sidedef {sdi} invalid sector index {sec_i}.")
            continue
        for k in ("texturetop", "texturebottom", "texturemiddle"):
            tn = str(sd.get(k, "")).upper()
            if tn and tn != "-" and tn not in known_tex:
                report.error(p + f"UDMF sidedef {sdi} unknown {k} '{tn}'.")

    has_exit = False
    for li, ld in enumerate(lds):
        v1 = int(ld.get("v1", -1))
        v2 = int(ld.get("v2", -1))
        sf = int(ld.get("sidefront", -1))
        sb = int(ld.get("sideback", -1))
        if not (0 <= v1 < len(verts)) or not (0 <= v2 < len(verts)):
            report.error(p + f"UDMF linedef {li} invalid vertex index.")
        if not (0 <= sf < len(sdefs)):
            report.error(p + f"UDMF linedef {li} invalid sidefront index.")
        if sb >= len(sdefs):
            report.error(p + f"UDMF linedef {li} invalid sideback index.")
        spec = int(ld.get("special", 0) or 0)
        if spec in (243, 244):
            has_exit = True
        if spec == 160:
            arg0 = int(ld.get("arg0", 0) or 0)
            if arg0 and arg0 not in tag_to_secs:
                report.error(p + f"UDMF 3D floor linedef {li} targets missing sector id {arg0}.")
    if not has_exit:
        report.error(p + "UDMF map missing Exit linedef (special 243/244).")
    if not any(int(t.get("type", 0)) == 1 for t in things):
        report.error(p + "UDMF map missing Player 1 Start (type 1).")


def _verify_udmf_map_walkability(slot: str, textmap_bytes: bytes) -> dict[str, Any]:
    from .udmf import parse_udmf_textmap

    data = parse_udmf_textmap(textmap_bytes.decode("utf-8", errors="ignore"))
    verts = data["vertices"]
    secs = data["sectors"]
    sdefs = data["sidedefs"]
    lds = data["linedefs"]
    things = data["things"]
    if not verts or not secs or not sdefs or not lds:
        return {"slot": slot, "ok": False, "exit_reachable": False, "keys_total": 0, "keys_reachable": 0, "reachable_pct": 0.0, "details": [f"[{slot}] Empty UDMF map."]}

    # Find real Player 1 start (last type=1)
    p1_x, p1_y = None, None
    for t in things:
        if int(t.get("type", 0)) == 1:
            p1_x, p1_y = float(t.get("x", 0)), float(t.get("y", 0))
    if p1_x is None or p1_y is None:
        return {"slot": slot, "ok": False, "exit_reachable": False, "keys_total": 0, "keys_reachable": 0, "reachable_pct": 0.0, "details": [f"[{slot}] Missing Player 1 Start."]}

    def _find_sec(px: float, py: float) -> int:
        best_d2 = float("inf")
        best_sid = -1
        for ld in lds:
            sf = int(ld.get("sidefront", -1))
            if not (0 <= sf < len(sdefs)):
                continue
            v1, v2 = verts[int(ld["v1"])], verts[int(ld["v2"])]
            x1, y1 = float(v1["x"]), float(v1["y"])
            x2, y2 = float(v2["x"]), float(v2["y"])
            d2 = _dist2_point_seg(px, py, x1, y1, x2, y2)
            if d2 < best_d2:
                best_d2 = d2
                sb = int(ld.get("sideback", -1))
                cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
                if cross <= 0 or sb < 0 or sb >= len(sdefs):
                    best_sid = int(sdefs[sf]["sector"])
                else:
                    best_sid = int(sdefs[sb]["sector"])
        return best_sid

    start_sid = _find_sec(p1_x, p1_y)
    if start_sid < 0:
        return {"slot": slot, "ok": False, "exit_reachable": False, "keys_total": 0, "keys_reachable": 0, "reachable_pct": 0.0, "details": [f"[{slot}] Could not locate Player 1 sector."]}

    # Build sector adjacency & special maps
    adj: list[list[tuple[int, dict[str, Any]]]] = [[] for _ in range(len(secs))]
    tag_to_secs: dict[int, list[int]] = {}
    for si, s in enumerate(secs):
        tid = int(s.get("id", 0) or 0)
        if tid:
            tag_to_secs.setdefault(tid, []).append(si)

    sec_exits: set[int] = set()
    sec_sw_tags: dict[int, list[tuple[int, int]]] = {}
    tp_dests: dict[int, list[int]] = {}
    for t in things:
        if int(t.get("type", 0)) == 14:
            ds = _find_sec(float(t.get("x", 0)), float(t.get("y", 0)))
            if ds >= 0:
                tid = int(secs[ds].get("id", 0) or 0)
                if tid:
                    tp_dests.setdefault(tid, []).append(ds)

    for ld in lds:
        sf = int(ld.get("sidefront", -1))
        sb = int(ld.get("sideback", -1))
        if not (0 <= sf < len(sdefs)):
            continue
        f_sid = int(sdefs[sf]["sector"])
        spec = int(ld.get("special", 0) or 0)
        arg0 = int(ld.get("arg0", 0) or 0)
        arg1 = int(ld.get("arg1", 0) or 0)
        if spec in (243, 244):
            sec_exits.add(f_sid)
        if spec in (11, 21, 25, 62) and arg0:
            sec_sw_tags.setdefault(f_sid, []).append((spec, arg0))
        if spec in (70, 71) and arg1:
            for ds in tp_dests.get(arg1, ()):
                adj[f_sid].append((ds, {"special": spec, "arg0": 0, "arg3": 0, "is_tp": True}))
        if 0 <= sb < len(sdefs):
            b_sid = int(sdefs[sb]["sector"])
            if f_sid != b_sid:
                adj[f_sid].append((b_sid, ld))
                adj[b_sid].append((f_sid, ld))
                if spec in (243, 244):
                    sec_exits.add(b_sid)
                if spec in (11, 21, 25, 62) and arg0:
                    sec_sw_tags.setdefault(b_sid, []).append((spec, arg0))

    key_map = {5: "blue", 40: "blue", 6: "yellow", 39: "yellow", 13: "red", 38: "red"}
    key_secs: list[tuple[int, str]] = []
    for t in things:
        tid = int(t.get("type", 0))
        if tid in key_map:
            ks = _find_sec(float(t.get("x", 0)), float(t.get("y", 0)))
            if ks >= 0:
                key_secs.append((ks, key_map[tid]))

    # Fixed-point BFS handling UDMF doors (12/13), switches (11/21/25/62), teleporters (70/71), and keys
    have_keys: set[str] = set()
    open_tags: set[int] = set()
    lift_tags: set[int] = set()
    visited: set[int] = {start_sid}

    for _ in range(12):
        changed = False
        q = list(visited)
        idx = 0
        while idx < len(q):
            u = q[idx]
            idx += 1
            for ks, kc in key_secs:
                if ks == u and kc not in have_keys:
                    have_keys.add(kc)
                    changed = True
            for sp, tg in sec_sw_tags.get(u, ()):
                if sp == 62:
                    if tg not in lift_tags:
                        lift_tags.add(tg)
                        changed = True
                elif tg not in open_tags:
                    open_tags.add(tg)
                    changed = True
            for v, ld in adj[u]:
                if v in visited:
                    continue
                if ld.get("is_tp"):
                    visited.add(v)
                    q.append(v)
                    changed = True
                    continue
                spec = int(ld.get("special", 0) or 0)
                if spec == 13:
                    lk = int(ld.get("arg3", 0) or 0)
                    need = {130: "blue", 131: "yellow", 129: "red"}.get(lk)
                    if need and need not in have_keys:
                        continue
                su, sv = secs[u], secs[v]
                fu, cu = float(su.get("heightfloor", 0)), float(su.get("heightceiling", 0))
                fv, cv = float(sv.get("heightfloor", 0)), float(sv.get("heightceiling", 0))
                tu, tv = int(su.get("id", 0) or 0), int(sv.get("id", 0) or 0)
                # Passable if door/opened tag/active lift or <=24u step & >=56u headroom
                is_door = (spec in (12, 13)) or (tv in open_tags) or (tu in open_tags) or (cv == fv and spec in (12, 13))
                is_lift = (tv in lift_tags) or (tu in lift_tags)
                if is_door or is_lift or (fv - fu <= 24.0 and cv - fv >= 56.0):
                    visited.add(v)
                    q.append(v)
                    changed = True
        if not changed:
            break

    exit_ok = any(es in visited for es in sec_exits)
    keys_reached = sum(1 for ks, _kc in key_secs if ks in visited)
    secret_sids = [si for si, s in enumerate(secs) if int(s.get("special", 0) or 0) == 9]
    secrets_total = len(secret_sids)
    secrets_reachable = sum(1 for si in secret_sids if si in visited)
    sight_ok: set[int] = set(visited)
    for u_s in list(visited):
        fu = float(secs[u_s].get("heightfloor", 0))
        cu = float(secs[u_s].get("heightceiling", 0))
        for v_s, ld in adj[u_s]:
            fv = float(secs[v_s].get("heightfloor", 0))
            cv = float(secs[v_s].get("heightceiling", 0))
            if ld.get("is_tp") or min(cu, cv) - max(fu, fv) >= 16.0:
                sight_ok.add(v_s)
    for ld in lds:
        spec = int(ld.get("special", 0) or 0)
        arg1 = int(ld.get("arg1", 0) or 0)
        if spec in (70, 71) and arg1:
            if any(ds in visited for ds in tp_dests.get(arg1, ())):
                sf = int(ld.get("sidefront", -1))
                sb = int(ld.get("sideback", -1))
                if 0 <= sf < len(sdefs):
                    sight_ok.add(int(sdefs[sf]["sector"]))
                if 0 <= sb < len(sdefs):
                    sight_ok.add(int(sdefs[sb]["sector"]))
    monsters_total = 0
    monsters_reachable = 0
    for t in things:
        tdef = THINGS_BY_ID.get(int(t.get("type", 0)))
        if tdef is not None and tdef.category == "monster":
            monsters_total += 1
            if _find_sec(float(t.get("x", 0)), float(t.get("y", 0))) in sight_ok:
                monsters_reachable += 1

    reach_pct = (len(visited) / max(1, len(secs))) * 100.0
    details: list[str] = []
    if not exit_ok:
        details.append(f"[{slot}] UDMF Exit is unreachable from Player 1 Start.")
    if keys_reached < len(key_secs):
        details.append(f"[{slot}] UDMF Keys unreachable ({keys_reached}/{len(key_secs)}).")
    return {
        "slot": slot,
        "ok": exit_ok and keys_reached == len(key_secs),
        "exit_reachable": exit_ok,
        "keys_total": len(key_secs),
        "keys_reachable": keys_reached,
        "monsters_total": monsters_total,
        "monsters_reachable": monsters_reachable,
        "secrets_total": secrets_total,
        "secrets_reachable": secrets_reachable,
        "uv_max_ok": (monsters_reachable == monsters_total) and (secrets_reachable == secrets_total),
        "reachable_pct": round(reach_pct, 1),
        "details": details,
    }


