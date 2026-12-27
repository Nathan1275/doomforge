"""Standalone binary WAD validator inspecting parsed lumps directly."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from .bsp import SUBSECTOR_FLAG
from .map_data import (
    MAX_LINEDEFS,
    MAX_SECTORS,
    MAX_SIDEDEFS,
    MAX_VERTICES,
    ML_TWO_SIDED,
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
from .things_catalog import DOOM2_ONLY_IDS
from .wad import MAP_LUMP_ORDER, read_wad_directory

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
    )
    tp_dests = [(x, y) for (x, y, _ang, tid, _fl) in things if tid == 14]

    for li, (v1, v2, flags, special, tag, fside, bside) in enumerate(linedefs):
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

    # Validate tagged mechanics (lifts, teleporters, switch bars, bridges, crushers, trap closets)
    for li, (_v1, _v2, _flags, special, tag, _fside, _bside) in enumerate(linedefs):
        if special not in tagged_specials:
            continue
        if tag == 0 or tag not in tag_to_sectors:
            report.error(p + f"Linedef {li} special {special} has unmatched tag {tag}.")
            continue
        targets = tag_to_sectors[tag]
        if special == SPECIAL_WR_TELEPORT:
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

    known_tex = allowed_textures if allowed_textures is not None else get_all_theme_textures(include_external=True)
    known_flats = allowed_flats if allowed_flats is not None else get_all_theme_flats(include_external=True)
    map_slots: set[str] = set()
    info_lumps: list[tuple[str, bytes]] = []

    i = 0
    while i < len(lumps):
        name, payload = lumps[i]
        if MAP_HEADER_RE.match(name):
            map_slots.add(name.upper())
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
                _validate_map(name, lump_map, game, report, known_tex, known_flats)
            i += len(MAP_LUMP_ORDER) + 1
        else:
            if name in ("UMAPINFO", "MAPINFO"):
                info_lumps.append((name, payload))
            i += 1

    for lname, payload in info_lumps:
        _validate_info_lump(lname, payload, map_slots, game, known_flats, report)

    if report.maps_checked == 0 and report.ok:
        report.error("No valid maps found in PWAD.")
    return report
