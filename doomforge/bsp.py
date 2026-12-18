"""Built-in pure-Python 2D Doom BSP node builder, BLOCKMAP, and REJECT compiler."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from .map_data import Linedef, MapData, Sidedef, Vertex

SUBSECTOR_FLAG = 0x8000
BLOCKMAP_CELL = 128


@dataclass
class BuildSeg:
    v1: int
    v2: int
    linedef: int
    side: int      # 0=front, 1=back
    offset: int    # distance from linedef start vertex
    sector_id: int
    angle: int = 0


@dataclass
class Subsector:
    num_segs: int
    first_seg: int


@dataclass
class BspNode:
    x: int
    y: int
    dx: int
    dy: int
    bbox_right: tuple[int, int, int, int]  # (ymax, ymin, xmin, xmax) = (top, bottom, left, right)
    bbox_left: tuple[int, int, int, int]
    child_right: int  # uint16 (with 0x8000 if leaf subsector)
    child_left: int


@dataclass
class CompiledBsp:
    vertices: list[Vertex]
    segs: list[BuildSeg]
    subsectors: list[Subsector]
    nodes: list[BspNode]
    blockmap_bytes: bytes
    reject_bytes: bytes
    split_segments: list[tuple[int, int, int, int]] = field(default_factory=list)


def compute_bam_angle(dx: int, dy: int) -> int:
    """Compute exact signed 16-bit Doom Binary Angular Measurement (BAM)."""
    if dx == 0 and dy == 0:
        return 0
    return ((int(round(math.atan2(dy, dx) * 32768.0 / math.pi)) + 32768) % 65536) - 32768


def _point_side_cross(ox: int, oy: int, dx: int, dy: int, px: int, py: int) -> int:
    """cross(d, p - origin) = dx*(py - oy) - dy*(px - ox).

    < 0 => RIGHT / front (Doom child 0)
    > 0 => LEFT  / back  (Doom child 1)
    = 0 => ON partition line
    """
    return dx * (py - oy) - dy * (px - ox)


def _seg_bbox(segs: list[BuildSeg], verts: list[Vertex]) -> tuple[int, int, int, int]:
    """Return Doom bbox tuple (ymax, ymin, xmin, xmax)."""
    xs: list[int] = []
    ys: list[int] = []
    for s in segs:
        a = verts[s.v1]
        b = verts[s.v2]
        xs.append(a.x)
        xs.append(b.x)
        ys.append(a.y)
        ys.append(b.y)
    return (max(ys), min(ys), min(xs), max(xs))


def _is_convex_single_sector(segs: list[BuildSeg], verts: list[Vertex]) -> bool:
    """Return True iff all segs share one sector_id and form a convex leaf set."""
    if not segs:
        return True
    first_sec = segs[0].sector_id
    for s in segs[1:]:
        if s.sector_id != first_sec:
            return False
    if len(segs) <= 1:
        return True

    # For every seg acting as a half-plane boundary, no other seg may have an endpoint
    # strictly on its LEFT/back side (cross > 0), nor be collinear in opposite direction.
    for i, p in enumerate(segs):
        a = verts[p.v1]
        b = verts[p.v2]
        dx = b.x - a.x
        dy = b.y - a.y
        if dx == 0 and dy == 0:
            continue
        for j, q in enumerate(segs):
            if i == j:
                continue
            qa = verts[q.v1]
            qb = verts[q.v2]
            c1 = _point_side_cross(a.x, a.y, dx, dy, qa.x, qa.y)
            c2 = _point_side_cross(a.x, a.y, dx, dy, qb.x, qb.y)
            if c1 > 0 or c2 > 0:
                return False
            if c1 == 0 and c2 == 0:
                qdx = qb.x - qa.x
                qdy = qb.y - qa.y
                if dx * qdx + dy * qdy < 0:
                    return False
    return True


def _classify_seg(
    s: BuildSeg,
    ox: int,
    oy: int,
    dx: int,
    dy: int,
    verts: list[Vertex],
) -> int:
    """Classify seg vs partition line.

    Returns:
        0 = strictly front (right) or on-line same direction
        1 = strictly back (left) or on-line opposite direction
        2 = straddles (must split)
    """
    a = verts[s.v1]
    b = verts[s.v2]
    c1 = _point_side_cross(ox, oy, dx, dy, a.x, a.y)
    c2 = _point_side_cross(ox, oy, dx, dy, b.x, b.y)
    if (c1 < 0 and c2 > 0) or (c1 > 0 and c2 < 0):
        return 2
    if c1 == 0 and c2 == 0:
        sdx = b.x - a.x
        sdy = b.y - a.y
        return 0 if (dx * sdx + dy * sdy) >= 0 else 1
    if c1 <= 0 and c2 <= 0:
        return 0
    return 1


def _score_partition(
    segs: list[BuildSeg],
    ox: int,
    oy: int,
    dx: int,
    dy: int,
    verts: list[Vertex],
) -> tuple[int, int, int, int]:
    """Return (score, splits, front_count, back_count). Lower score is better."""
    front = 0
    back = 0
    splits = 0
    for s in segs:
        cls = _classify_seg(s, ox, oy, dx, dy, verts)
        if cls == 0:
            front += 1
        elif cls == 1:
            back += 1
        else:
            splits += 1
            front += 1
            back += 1
    if front == 0 or back == 0:
        return (10**9, splits, front, back)
    # Also ensure we actually make strict progress (neither side contains all original segs without splitting)
    raw_front = sum(1 for s in segs if _classify_seg(s, ox, oy, dx, dy, verts) == 0)
    raw_back = sum(1 for s in segs if _classify_seg(s, ox, oy, dx, dy, verts) == 1)
    if raw_front == len(segs) or raw_back == len(segs):
        return (10**9, splits, front, back)
    axis_bonus = 0 if (dx == 0 or dy == 0) else 6
    score = splits * 11 + abs(front - back) * 2 + axis_bonus
    return (score, splits, front, back)


def _get_or_add_vertex(
    x: int,
    y: int,
    verts: list[Vertex],
    vert_lookup: dict[tuple[int, int], int],
) -> int:
    key = (x, y)
    vid = vert_lookup.get(key)
    if vid is None:
        vid = len(verts)
        verts.append(Vertex(x=x, y=y))
        vert_lookup[key] = vid
    return vid


def _split_seg(
    s: BuildSeg,
    ox: int,
    oy: int,
    dx: int,
    dy: int,
    verts: list[Vertex],
    vert_lookup: dict[tuple[int, int], int],
    linedefs: list[Linedef],
) -> tuple[BuildSeg, BuildSeg] | None:
    """Split seg at exact intersection with partition line (ox, oy) + t*(dx, dy)."""
    a = verts[s.v1]
    b = verts[s.v2]
    sdx = b.x - a.x
    sdy = b.y - a.y
    denom = dx * sdy - dy * sdx
    if denom == 0:
        return None
    # Solve a + u*(sd) = o + t*(d)
    # u = (dx*(oy - a.y) - dy*(ox - a.x)) / (-denom) -> simplified via cross
    num = dx * (a.y - oy) - dy * (a.x - ox)
    u = -num / denom
    # Clamp strictly inside (0, 1)
    ix = int(round(a.x + u * sdx))
    iy = int(round(a.y + u * sdy))
    if (ix == a.x and iy == a.y) or (ix == b.x and iy == b.y):
        # Snap side based on whichever endpoint is farther from line
        c1 = abs(_point_side_cross(ox, oy, dx, dy, a.x, a.y))
        c2 = abs(_point_side_cross(ox, oy, dx, dy, b.x, b.y))
        return None
    mid_v = _get_or_add_vertex(ix, iy, verts, vert_lookup)

    # Recompute exact offsets along original linedef start vertex
    ld = linedefs[s.linedef]
    orig_start = verts[ld.v1] if s.side == 0 else verts[ld.v2]
    off1 = int(round(math.hypot(a.x - orig_start.x, a.y - orig_start.y)))
    off2 = int(round(math.hypot(ix - orig_start.x, iy - orig_start.y)))

    ang = compute_bam_angle(sdx, sdy)
    s1 = BuildSeg(s.v1, mid_v, s.linedef, s.side, off1, s.sector_id, ang)
    s2 = BuildSeg(mid_v, s.v2, s.linedef, s.side, off2, s.sector_id, ang)

    # Return (front_seg, back_seg)
    c_start = _point_side_cross(ox, oy, dx, dy, a.x, a.y)
    if c_start < 0:
        return (s1, s2)
    return (s2, s1)


def _choose_partition(
    segs: list[BuildSeg],
    verts: list[Vertex],
    force_split: bool = False,
) -> tuple[int, int, int, int]:
    """Choose best partition line (ox, oy, dx, dy) from sampled candidates + bbox fallback."""
    n = len(segs)
    # Sample up to 48 candidate segs, preferring axis-aligned first
    if n <= 48:
        candidates = segs
    else:
        step = max(1, n // 48)
        candidates = segs[::step][:48]

    # Prefer candidates that separate different sectors or axis-aligned splits
    best: tuple[int, tuple[int, int, int, int]] | None = None
    seen_lines: set[tuple[int, int, int]] = set()
    for c in candidates:
        a = verts[c.v1]
        b = verts[c.v2]
        dx = b.x - a.x
        dy = b.y - a.y
        if dx == 0 and dy == 0:
            continue
        # Canonicalize normal line key so we don't re-score identical collinear walls
        g = math.gcd(abs(dx), abs(dy))
        nx, ny = dx // g, dy // g
        if nx < 0 or (nx == 0 and ny < 0):
            nx, ny = -nx, -ny
        line_k = (nx, ny, nx * a.y - ny * a.x)
        if line_k in seen_lines:
            continue
        seen_lines.add(line_k)

        score, _splits, _f, _b = _score_partition(segs, a.x, a.y, dx, dy, verts)
        if score >= 10**9:
            continue
        if best is None or score < best[0]:
            best = (score, (a.x, a.y, dx, dy))
            if score == 0:
                break

    if best is not None:
        return best[1]

    # Fallback: bbox midpoint axis split (along longer axis first, then shorter)
    ymax, ymin, xmin, xmax = _seg_bbox(segs, verts)
    mid_x = (xmin + xmax) // 2
    mid_y = (ymin + ymax) // 2
    options = (
        [(mid_x, mid_y, 0, 128), (mid_x, mid_y, 128, 0)]
        if (xmax - xmin) >= (ymax - ymin)
        else [(mid_x, mid_y, 128, 0), (mid_x, mid_y, 0, 128)]
    )
    for ox, oy, dx, dy in options:
        score, _s, f, b = _score_partition(segs, ox, oy, dx, dy, verts)
        if score < 10**9 and f > 0 and b > 0:
            return (ox, oy, dx, dy)
    if force_split:
        return options[0]
    return options[0]


def _build_recursive(
    segs: list[BuildSeg],
    verts: list[Vertex],
    vert_lookup: dict[tuple[int, int], int],
    linedefs: list[Linedef],
    out_segs: list[BuildSeg],
    out_ssectors: list[Subsector],
    out_nodes: list[BspNode],
    split_segments: list[tuple[int, int, int, int]],
    *,
    is_root: bool = False,
    depth: int = 0,
) -> int:
    """Recursively build BSP tree in post-order, returning uint16 child reference."""
    # Never emit 0 nodes: force at least 1 split at root if len(segs) >= 2
    can_be_leaf = (not is_root) or len(segs) < 2
    if can_be_leaf and (_is_convex_single_sector(segs, verts) or depth > 64):
        first = len(out_segs)
        out_segs.extend(segs)
        ssec_idx = len(out_ssectors)
        out_ssectors.append(Subsector(num_segs=len(segs), first_seg=first))
        return ssec_idx | SUBSECTOR_FLAG

    ox, oy, dx, dy = _choose_partition(segs, verts, force_split=is_root)

    front_segs: list[BuildSeg] = []
    back_segs: list[BuildSeg] = []
    for s in segs:
        cls = _classify_seg(s, ox, oy, dx, dy, verts)
        if cls == 0:
            front_segs.append(s)
        elif cls == 1:
            back_segs.append(s)
        else:
            split = _split_seg(s, ox, oy, dx, dy, verts, vert_lookup, linedefs)
            if split is None:
                a = verts[s.v1]
                b = verts[s.v2]
                c_sum = _point_side_cross(ox, oy, dx, dy, a.x, a.y) + _point_side_cross(ox, oy, dx, dy, b.x, b.y)
                if c_sum < 0:
                    front_segs.append(s)
                else:
                    back_segs.append(s)
            else:
                fs, bs = split
                front_segs.append(fs)
                back_segs.append(bs)

    # Guard against degenerate empty partition side
    if not front_segs or not back_segs:
        # Try orthogonal midpoint fallback once
        ymax, ymin, xmin, xmax = _seg_bbox(segs, verts)
        alt_dx, alt_dy = (128, 0) if dx == 0 else (0, 128)
        aox, aoy = (xmin + xmax) // 2, (ymin + ymax) // 2
        f2: list[BuildSeg] = []
        b2: list[BuildSeg] = []
        for s in segs:
            cls = _classify_seg(s, aox, aoy, alt_dx, alt_dy, verts)
            if cls == 0:
                f2.append(s)
            elif cls == 1:
                b2.append(s)
            else:
                split = _split_seg(s, aox, aoy, alt_dx, alt_dy, verts, vert_lookup, linedefs)
                if split is None:
                    f2.append(s)
                else:
                    f2.append(split[0])
                    b2.append(split[1])
        if f2 and b2:
            ox, oy, dx, dy = aox, aoy, alt_dx, alt_dy
            front_segs, back_segs = f2, b2
        elif is_root and len(segs) >= 2:
            # Split seg list in half cleanly only if strictly degenerate root
            mid = len(segs) // 2
            front_segs, back_segs = segs[:mid], segs[mid:]
        else:
            first = len(out_segs)
            out_segs.extend(segs)
            ssec_idx = len(out_ssectors)
            out_ssectors.append(Subsector(num_segs=len(segs), first_seg=first))
            return ssec_idx | SUBSECTOR_FLAG

    # Record visual split segment clamped to node bbox for GUI preview
    ymax, ymin, xmin, xmax = _seg_bbox(segs, verts)
    split_segments.append(_clip_line_to_bbox(ox, oy, dx, dy, xmin, ymin, xmax, ymax))

    bbox_r = _seg_bbox(front_segs, verts)
    bbox_l = _seg_bbox(back_segs, verts)

    child_r = _build_recursive(
        front_segs, verts, vert_lookup, linedefs,
        out_segs, out_ssectors, out_nodes, split_segments, depth=depth + 1,
    )
    child_l = _build_recursive(
        back_segs, verts, vert_lookup, linedefs,
        out_segs, out_ssectors, out_nodes, split_segments, depth=depth + 1,
    )

    # Clamp partition vector dx, dy comfortably into int16
    while abs(dx) > 16384 or abs(dy) > 16384:
        dx //= 2
        dy //= 2

    node_idx = len(out_nodes)
    out_nodes.append(
        BspNode(
            x=ox, y=oy, dx=dx, dy=dy,
            bbox_right=bbox_r, bbox_left=bbox_l,
            child_right=child_r, child_left=child_l,
        )
    )
    return node_idx


def _clip_line_to_bbox(
    ox: int, oy: int, dx: int, dy: int, xmin: int, ymin: int, xmax: int, ymax: int
) -> tuple[int, int, int, int]:
    if dx == 0:
        cx = max(xmin, min(xmax, ox))
        return (cx, ymin, cx, ymax)
    if dy == 0:
        cy = max(ymin, min(ymax, oy))
        return (xmin, cy, xmax, cy)
    # Liang-Barsky clip along t in large interval
    t0, t1 = -1e6, 1e6
    for p, q in ((-dx, ox - xmin), (dx, xmax - ox), (-dy, oy - ymin), (dy, ymax - oy)):
        if p == 0:
            if q < 0:
                return (ox, oy, ox, oy)
        else:
            r = q / p
            if p < 0:
                if r > t1:
                    return (ox, oy, ox, oy)
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return (ox, oy, ox, oy)
                if r < t1:
                    t1 = r
    return (
        int(round(ox + t0 * dx)),
        int(round(oy + t0 * dy)),
        int(round(ox + t1 * dx)),
        int(round(oy + t1 * dy)),
    )


def _segment_intersects_aabb(
    x0: float, y0: float, x1: float, y1: float,
    bx0: float, by0: float, bx1: float, by1: float,
) -> bool:
    """Exact Liang-Barsky segment-vs-AABB intersection test."""
    dx = x1 - x0
    dy = y1 - y0
    t0, t1 = 0.0, 1.0
    for p, q in (
        (-dx, x0 - bx0),
        (dx, bx1 - x0),
        (-dy, y0 - by0),
        (dy, by1 - y0),
    ):
        if p == 0.0:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return True


def build_blockmap(vertices: list[Vertex], linedefs: list[Linedef]) -> bytes:
    """Build valid 128x128 Doom BLOCKMAP with exact segment-AABB checks and blocklist deduplication."""
    if not vertices:
        return struct.pack("<hhhhHHH", 0, 0, 1, 1, 5, 0x0000, 0xFFFF)

    min_x = min(v.x for v in vertices) - 8
    min_y = min(v.y for v in vertices) - 8
    max_x = max(v.x for v in vertices) + 8
    max_y = max(v.y for v in vertices) + 8

    cols = max(1, (max_x - min_x + BLOCKMAP_CELL - 1) // BLOCKMAP_CELL)
    rows = max(1, (max_y - min_y + BLOCKMAP_CELL - 1) // BLOCKMAP_CELL)

    grid: list[list[int]] = [[] for _ in range(cols * rows)]
    for ld_idx, ld in enumerate(linedefs):
        a = vertices[ld.v1]
        b = vertices[ld.v2]
        lx0, lx1 = min(a.x, b.x), max(a.x, b.x)
        ly0, ly1 = min(a.y, b.y), max(a.y, b.y)
        c0 = max(0, (lx0 - min_x) // BLOCKMAP_CELL)
        c1 = min(cols - 1, (lx1 - min_x) // BLOCKMAP_CELL)
        r0 = max(0, (ly0 - min_y) // BLOCKMAP_CELL)
        r1 = min(rows - 1, (ly1 - min_y) // BLOCKMAP_CELL)
        for r in range(r0, r1 + 1):
            by0 = min_y + r * BLOCKMAP_CELL
            by1 = by0 + BLOCKMAP_CELL
            for c in range(c0, c1 + 1):
                bx0 = min_x + c * BLOCKMAP_CELL
                bx1 = bx0 + BLOCKMAP_CELL
                if _segment_intersects_aabb(a.x, a.y, b.x, b.y, bx0, by0, bx1, by1):
                    grid[r * cols + c].append(ld_idx)

    # Deduplicate identical blocklists (huge savings for empty void cells!)
    header_words = 4 + cols * rows
    words: list[int] = [0] * header_words
    list_offset_cache: dict[tuple[int, ...], int] = {}
    offsets: list[int] = []

    for cell_list in grid:
        key = tuple(cell_list)
        ofs = list_offset_cache.get(key)
        if ofs is None:
            ofs = len(words)
            if ofs > 0xFFFF:
                raise RuntimeError("BLOCKMAP exceeded 64K short offset limit.")
            list_offset_cache[key] = ofs
            words.append(0x0000)
            words.extend(key)
            words.append(0xFFFF)
        offsets.append(ofs)

    words[0] = min_x & 0xFFFF
    words[1] = min_y & 0xFFFF
    words[2] = cols & 0xFFFF
    words[3] = rows & 0xFFFF
    for i, ofs in enumerate(offsets):
        words[4 + i] = ofs & 0xFFFF

    return struct.pack(f"<{len(words)}H", *words)


def build_reject(num_sectors: int) -> bytes:
    """Build zero-filled Doom REJECT matrix lump."""
    size = (num_sectors * num_sectors + 7) // 8
    return b"\x00" * size


def compile_bsp(map_data: MapData) -> CompiledBsp:
    """Compile segs, subsectors, BSP nodes, blockmap, and reject table for a MapData."""
    verts = [Vertex(v.x, v.y) for v in map_data.vertices]
    vert_lookup: dict[tuple[int, int], int] = {(v.x, v.y): i for i, v in enumerate(verts)}
    linedefs = map_data.linedefs
    sidedefs = map_data.sidedefs

    initial_segs: list[BuildSeg] = []
    for ld_idx, ld in enumerate(linedefs):
        a = verts[ld.v1]
        b = verts[ld.v2]
        dx = b.x - a.x
        dy = b.y - a.y
        if dx == 0 and dy == 0:
            continue
        ang_f = compute_bam_angle(dx, dy)
        f_sec = sidedefs[ld.front_side].sector_id
        initial_segs.append(BuildSeg(ld.v1, ld.v2, ld_idx, 0, 0, f_sec, ang_f))
        if ld.back_side >= 0:
            b_sec = sidedefs[ld.back_side].sector_id
            ang_b = compute_bam_angle(-dx, -dy)
            initial_segs.append(BuildSeg(ld.v2, ld.v1, ld_idx, 1, 0, b_sec, ang_b))

    out_segs: list[BuildSeg] = []
    out_ssectors: list[Subsector] = []
    out_nodes: list[BspNode] = []
    split_segments: list[tuple[int, int, int, int]] = []

    if initial_segs:
        _build_recursive(
            initial_segs, verts, vert_lookup, linedefs,
            out_segs, out_ssectors, out_nodes, split_segments,
            is_root=True, depth=0,
        )

    blockmap_bytes = build_blockmap(verts, linedefs)
    reject_bytes = build_reject(len(map_data.sectors))

    return CompiledBsp(
        vertices=verts,
        segs=out_segs,
        subsectors=out_ssectors,
        nodes=out_nodes,
        blockmap_bytes=blockmap_bytes,
        reject_bytes=reject_bytes,
        split_segments=split_segments,
    )
