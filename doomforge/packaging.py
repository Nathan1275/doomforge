"""Self-contained megawad packaging: Doom graphics patches, procedural MIDI, and PWAD texture/flat bundling."""

from __future__ import annotations

import math
import random
import struct
from pathlib import Path
from typing import Any

from .themes import (
    SKY_FLAT,
    UNIVERSAL_CEIL_FLATS,
    UNIVERSAL_DOOR_TEXTURES,
    UNIVERSAL_FLOOR_FLATS,
    UNIVERSAL_HAZARD_FLATS,
    UNIVERSAL_STEP_TEXTURES,
    UNIVERSAL_SWITCH_TEXTURES,
    UNIVERSAL_WALL_TEXTURES,
)
from .wad import read_wad_directory

# Crisp 5x7 uppercase bitmap font (5 columns wide, 7 rows tall)
FONT_5X7: dict[str, tuple[str, ...]] = {
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": (".####", "#....", "#....", "#....", "#....", "#....", ".####"),
    "D": ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": (".####", "#....", "#....", "#.###", "#...#", "#...#", ".###."),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": (".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "J": ("..###", "...#.", "...#.", "...#.", "#..#.", "#..#.", ".##.."),
    "K": ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "Q": (".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": ("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"),
    "X": ("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    "Y": ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    "0": (".###.", "#..##", "#.#.#", "#.#.#", "##..#", "#...#", ".###."),
    "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": (".###.", "#...#", "....#", "..##.", ".#...", "#....", "#####"),
    "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
    "4": ("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": (".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."),
    "7": ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    "8": (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": (".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."),
    "-": (".....", ".....", ".....", "#####", ".....", ".....", "....."),
    "_": (".....", ".....", ".....", ".....", ".....", ".....", "#####"),
    ":": (".....", "..#..", "..#..", ".....", "..#..", "..#..", "....."),
    ".": (".....", ".....", ".....", ".....", ".....", "..#..", "..#.."),
    "/": ("....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."),
    "!": ("..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."),
    "+": (".....", "..#..", "..#..", "#####", "..#..", "..#..", "....."),
    "(": ("...#.", "..#..", ".#...", ".#...", ".#...", "..#..", "...#."),
    ")": (".#...", "..#..", "...#.", "...#.", "...#.", "..#..", ".#..."),
    "'": ("..#..", "..#..", ".#...", ".....", ".....", ".....", "....."),
    " ": (".....", ".....", ".....", ".....", ".....", ".....", "....."),
}

_FALLBACK_IWADS: dict[str, tuple[str, ...]] = {
    "doom1": (
        "/usr/share/games/doom/doom.wad",
        "/usr/share/games/doom/DOOM.WAD",
        "/usr/share/games/doom/freedoom1.wad",
        "/usr/share/doom/freedoom1.wad",
    ),
    "doom2": (
        "/usr/share/games/doom/doom2.wad",
        "/usr/share/games/doom/DOOM2.WAD",
        "/usr/share/games/doom/freedoom2.wad",
        "/usr/share/doom/freedoom2.wad",
    ),
}

_UNIVERSAL_TEXTURES_SET: frozenset[str] = frozenset({
    *UNIVERSAL_WALL_TEXTURES,
    *UNIVERSAL_DOOR_TEXTURES,
    *UNIVERSAL_SWITCH_TEXTURES,
    *UNIVERSAL_STEP_TEXTURES,
    "EXITSIGN", "DOORBLU", "DOORRED", "DOORYEL", "DOORBLU2", "DOORRED2", "DOORYEL2",
    "DOORTRAK", "SKY1", "SKY2", "SKY3",
})
_UNIVERSAL_FLATS_SET: frozenset[str] = frozenset({
    *UNIVERSAL_FLOOR_FLATS,
    *UNIVERSAL_CEIL_FLATS,
    *UNIVERSAL_HAZARD_FLATS,
    SKY_FLAT,
})


def _pack_name(name: str) -> bytes:
    return name.upper().encode("ascii", errors="ignore")[:8].ljust(8, b"\x00")


def _fallback_palette() -> list[tuple[int, int, int]]:
    """Deterministic 256-color Doom-inspired palette used when no IWAD PLAYPAL is available."""
    pal: list[tuple[int, int, int]] = [(0, 0, 0)]
    # Grays (1..31)
    for i in range(1, 32):
        v = int(round(i * 255 / 31))
        pal.append((v, v, v))
    # Reds / Crimsons (32..63)
    for i in range(32):
        t = i / 31.0
        pal.append((int(40 + 215 * t), int(8 + 60 * (t * t)), int(8 + 40 * (t * t))))
    # Oranges / Ambers / Golds (64..95)
    for i in range(32):
        t = i / 31.0
        pal.append((int(60 + 195 * t), int(28 + 192 * t), int(8 + 70 * (t * t))))
    # Tans / Rust browns (96..127)
    for i in range(32):
        t = i / 31.0
        pal.append((int(48 + 165 * t), int(34 + 122 * t), int(20 + 78 * t)))
    # Steel / Slate blues (128..159)
    for i in range(32):
        t = i / 31.0
        pal.append((int(14 + 90 * t), int(22 + 122 * t), int(40 + 195 * t)))
    # Greens / Slimes (160..191)
    for i in range(32):
        t = i / 31.0
        pal.append((int(10 + 70 * t), int(32 + 210 * t), int(10 + 50 * t)))
    # Deep purples / magentas (192..223)
    for i in range(32):
        t = i / 31.0
        pal.append((int(32 + 175 * t), int(12 + 48 * t), int(42 + 185 * t)))
    # High-intensity accents (224..255)
    for i in range(32):
        t = i / 31.0
        pal.append((int(150 + 105 * t), int(60 + 195 * t), int(30 + 225 * t)))
    return pal[:256]


def load_doom_palette(iwad_path: str | Path | None = None, game: str = "doom2") -> list[tuple[int, int, int]]:
    """Read PLAYPAL from an IWAD if present, falling back to a built-in Doom-style palette."""
    candidates: list[Path] = []
    if iwad_path:
        candidates.append(Path(iwad_path))
    for p in _FALLBACK_IWADS.get(game, _FALLBACK_IWADS["doom2"]):
        candidates.append(Path(p))
    for p in _FALLBACK_IWADS["doom1"] + _FALLBACK_IWADS["doom2"]:
        cp = Path(p)
        if cp not in candidates:
            candidates.append(cp)

    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            _ident, lumps = read_wad_directory(cand.read_bytes())
        except Exception:
            continue
        for name, payload in lumps:
            if name == "PLAYPAL" and len(payload) >= 768:
                return [
                    (payload[i * 3], payload[i * 3 + 1], payload[i * 3 + 2])
                    for i in range(256)
                ]
    return _fallback_palette()


def _nearest_pal_index(
    rgb: tuple[int, int, int],
    palette: list[tuple[int, int, int]],
    cache: dict[tuple[int, int, int], int],
) -> int:
    # Quantize slightly to maximize cache hit rate on gradients
    key = (rgb[0] >> 2, rgb[1] >> 2, rgb[2] >> 2)
    hit = cache.get(key)
    if hit is not None:
        return hit
    r, g, b = rgb
    best_i = 0
    best_d = 1 << 30
    for i, (pr, pg, pb) in enumerate(palette):
        dr = r - pr
        dg = g - pg
        db = b - pb
        d = dr * dr * 3 + dg * dg * 4 + db * db * 2
        if d < best_d:
            best_d = d
            best_i = i
    cache[key] = best_i
    return best_i


def encode_doom_patch(
    width: int,
    height: int,
    indexed_pixels: list[list[int]],
    left_offset: int = 0,
    top_offset: int = 0,
) -> bytes:
    """Encode a 2D array (height x width) of palette indices (-1 = transparent) into a Doom picture patch."""
    w = max(1, int(width))
    h = max(1, int(height))
    header = struct.pack("<HHhh", w, h, int(left_offset), int(top_offset))
    col_ofs_table_size = w * 4
    cursor = 8 + col_ofs_table_size
    offsets: list[int] = []
    col_blobs: list[bytes] = []

    for x in range(w):
        offsets.append(cursor)
        buf = bytearray()
        y = 0
        while y < h:
            val = indexed_pixels[y][x]
            if val < 0:
                y += 1
                continue
            start_y = y
            # Clamp post length at 254 and topdelta at 254
            if start_y > 254:
                break
            run: list[int] = []
            while y < h and len(run) < 254:
                px = indexed_pixels[y][x]
                if px < 0:
                    break
                run.append(px & 0xFF)
                y += 1
            buf.append(start_y & 0xFF)
            buf.append(len(run) & 0xFF)
            buf.append(0)
            buf.extend(run)
            buf.append(0)
        buf.append(0xFF)
        blob = bytes(buf)
        col_blobs.append(blob)
        cursor += len(blob)

    return header + struct.pack(f"<{w}I", *offsets) + b"".join(col_blobs)


def render_patch_to_rgb(
    patch_bytes: bytes,
    palette: list[tuple[int, int, int]] | None = None,
    bg_rgb: tuple[int, int, int] = (18, 20, 26),
) -> tuple[int, int, list[tuple[int, int, int]]]:
    """Decode a Doom picture patch into (width, height, flat_rgb_pixels)."""
    pal = palette if palette is not None else load_doom_palette()
    w, h, _lo, _to = struct.unpack_from("<HHhh", patch_bytes, 0)
    col_offsets = struct.unpack_from(f"<{w}I", patch_bytes, 8)
    out = [bg_rgb] * (w * h)
    for x in range(w):
        pos = col_offsets[x]
        while pos < len(patch_bytes):
            topdelta = patch_bytes[pos]
            if topdelta == 0xFF:
                break
            if pos + 3 > len(patch_bytes):
                break
            length = patch_bytes[pos + 1]
            pos += 3  # topdelta, length, unused
            for k in range(length):
                if pos + k >= len(patch_bytes):
                    break
                py = topdelta + k
                if 0 <= py < h:
                    out[py * w + x] = pal[patch_bytes[pos + k] & 0xFF]
            pos += length + 1  # pixel bytes + trailing unused byte
    return w, h, out


def draw_pixel_text(
    canvas: list[list[int]],
    text: str,
    x: int,
    y: int,
    color_idx: int,
    scale: int = 1,
    shadow_idx: int | None = None,
) -> None:
    """Draw crisp 5x7 bitmap text onto a height x width indexed canvas."""
    h = len(canvas)
    w = len(canvas[0]) if h else 0
    s = max(1, int(scale))
    adv = 6 * s
    cx = int(x)
    cy = int(y)
    for ch in text.upper():
        glyph = FONT_5X7.get(ch, FONT_5X7[" "])
        for row_i, row in enumerate(glyph):
            for col_i, bit in enumerate(row):
                if bit != "#":
                    continue
                px0 = cx + col_i * s
                py0 = cy + row_i * s
                if shadow_idx is not None:
                    for sy in range(py0 + s, min(h, py0 + s + max(1, s))):
                        if sy < 0:
                            continue
                        for sx in range(px0 + max(1, s // 2), min(w, px0 + s + max(1, s // 2))):
                            if sx >= 0:
                                canvas[sy][sx] = shadow_idx
                for sy in range(py0, min(h, py0 + s)):
                    if sy < 0:
                        continue
                    for sx in range(px0, min(w, px0 + s)):
                        if sx >= 0:
                            canvas[sy][sx] = color_idx
        cx += adv


def _text_pixel_width(text: str, scale: int = 1) -> int:
    if not text:
        return 0
    s = max(1, int(scale))
    return len(text) * 6 * s - s


def generate_titlepic_lump(
    title: str,
    subtitle: str = "DOOMFORGE PROCEDURAL WAD",
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a 320x200 Doom TITLEPIC graphic patch."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    w, h = 320, 200
    canvas = [[0] * w for _ in range(h)]

    # Dramatic obsidian-to-crimson horizon gradient with subtle architectural skyline
    for y in range(h):
        t = y / (h - 1)
        # Ember horizon glow around y = 132
        glow = max(0.0, 1.0 - abs(t - 0.66) * 3.4)
        for x in range(w):
            # Subtle radial vignette
            dx = (x - w * 0.5) / (w * 0.5)
            vig = max(0.45, 1.0 - dx * dx * 0.38)
            r = int(min(255, (14 + 54 * t + 145 * glow * glow) * vig))
            g = int(min(255, (10 + 18 * t + 48 * glow * glow) * vig))
            b = int(min(255, (18 + 20 * (1.0 - t) + 18 * glow) * vig))
            # Subtle horizontal scanline modulation
            if y % 3 == 0:
                r = int(r * 0.88)
                g = int(g * 0.88)
                b = int(b * 0.88)
            canvas[y][x] = _nearest_pal_index((r, g, b), pal, cache)

    # Silhouetted fortress towers along the horizon
    skyline = [
        (0, 118, 28), (28, 96, 18), (46, 126, 22), (68, 108, 24),
        (92, 134, 34), (126, 112, 16), (142, 128, 36), (178, 102, 20),
        (198, 130, 28), (226, 106, 26), (252, 122, 22), (274, 92, 24),
        (298, 114, 22),
    ]
    dark_idx = _nearest_pal_index((10, 9, 12), pal, cache)
    win_idx = _nearest_pal_index((255, 165, 42), pal, cache)
    for sx, sy, sw in skyline:
        for y in range(sy, h):
            for x in range(sx, min(w, sx + sw)):
                canvas[y][x] = dark_idx
        for wy in range(sy + 8, min(h - 20, sy + 46), 9):
            for wx in range(sx + 4, min(w - 3, sx + sw - 4), 7):
                canvas[wy][wx] = win_idx
                if wy + 1 < h:
                    canvas[wy + 1][wx] = win_idx

    # Beveled metallic outer border
    b_hi = _nearest_pal_index((165, 170, 182), pal, cache)
    b_mid = _nearest_pal_index((92, 96, 106), pal, cache)
    b_lo = _nearest_pal_index((36, 38, 44), pal, cache)
    for i in range(w):
        canvas[0][i] = canvas[1][i] = b_hi
        canvas[2][i] = canvas[3][i] = b_mid
        canvas[h - 1][i] = canvas[h - 2][i] = b_lo
        canvas[h - 3][i] = canvas[h - 4][i] = b_mid
    for y in range(h):
        canvas[y][0] = canvas[y][1] = b_hi
        canvas[y][2] = canvas[y][3] = b_mid
        canvas[y][w - 1] = canvas[y][w - 2] = b_lo
        canvas[y][w - 3] = canvas[y][w - 4] = b_mid

    # Emblem diamond crest behind title
    accent_idx = _nearest_pal_index((220, 48, 32), pal, cache)
    gold_idx = _nearest_pal_index((255, 208, 92), pal, cache)
    white_idx = _nearest_pal_index((242, 238, 224), pal, cache)
    shadow_idx = _nearest_pal_index((18, 6, 6), pal, cache)

    # Divider bars
    for x in range(28, w - 28):
        canvas[112][x] = accent_idx
        canvas[113][x] = gold_idx

    clean_title = (title.strip() or "DOOMFORGE").upper()
    # Fit 1 or 2 lines comfortably inside 320px width
    scale = 3 if _text_pixel_width(clean_title, 3) <= 284 else (2 if _text_pixel_width(clean_title, 2) <= 290 else 1)
    lines: list[str]
    if _text_pixel_width(clean_title, scale) <= 292:
        lines = [clean_title]
    else:
        words = clean_title.split()
        mid = max(1, len(words) // 2)
        lines = [" ".join(words[:mid])[:20], " ".join(words[mid:])[:20]]
        scale = 2 if max(_text_pixel_width(ln, 2) for ln in lines) <= 290 else 1

    total_h = len(lines) * (7 * scale) + max(0, len(lines) - 1) * (4 * scale)
    ty = max(24, 68 - total_h // 2)
    for ln in lines:
        tw = _text_pixel_width(ln, scale)
        tx = (w - tw) // 2
        draw_pixel_text(canvas, ln, tx, ty, gold_idx, scale=scale, shadow_idx=shadow_idx)
        ty += 7 * scale + 4 * scale

    sub = subtitle.strip().upper()[:44]
    sw = _text_pixel_width(sub, 1)
    draw_pixel_text(canvas, sub, (w - sw) // 2, 126, white_idx, scale=1, shadow_idx=shadow_idx)

    tag = "PRESS ANY KEY TO ENTER"
    tag_w = _text_pixel_width(tag, 1)
    draw_pixel_text(canvas, tag, (w - tag_w) // 2, 174, accent_idx, scale=1, shadow_idx=dark_idx)

    return encode_doom_patch(w, h, canvas)


def generate_interpic_lump(
    title: str = "AREA CLEARED",
    subtitle: str = "PROCEEDING TO NEXT SECTOR",
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a 320x200 moody slate/amber INTERPIC graphic patch."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    w, h = 320, 200
    canvas = [[0] * w for _ in range(h)]

    for y in range(h):
        t = y / (h - 1)
        for x in range(w):
            grid = ((x % 32 == 0) or (y % 32 == 0))
            r = int(20 + 26 * (1.0 - t) + (12 if grid else 0))
            g = int(24 + 28 * (1.0 - t) + (14 if grid else 0))
            b = int(32 + 38 * t + (20 if grid else 0))
            canvas[y][x] = _nearest_pal_index((r, g, b), pal, cache)

    b_edge = _nearest_pal_index((120, 130, 148), pal, cache)
    amber = _nearest_pal_index((242, 176, 62), pal, cache)
    shadow = _nearest_pal_index((10, 12, 16), pal, cache)
    for i in range(w):
        canvas[0][i] = canvas[1][i] = canvas[h - 1][i] = canvas[h - 2][i] = b_edge
    for y in range(h):
        canvas[y][0] = canvas[y][1] = canvas[y][w - 1] = canvas[y][w - 2] = b_edge

    # Corner rivets
    for rx, ry in ((10, 10), (w - 12, 10), (10, h - 12), (w - 12, h - 12)):
        for dy in range(3):
            for dx in range(3):
                canvas[ry + dy][rx + dx] = amber

    clean_sub = subtitle.strip().upper()[:42]
    sw = _text_pixel_width(clean_sub, 1)
    draw_pixel_text(canvas, clean_sub, (w - sw) // 2, 182, amber, scale=1, shadow_idx=shadow)
    clean_title = title.strip().upper()[:24]
    tw = _text_pixel_width(clean_title, 1)
    draw_pixel_text(canvas, clean_title, (w - tw) // 2, 10, b_edge, scale=1, shadow_idx=shadow)
    return encode_doom_patch(w, h, canvas)


def generate_level_name_lump(
    text: str,
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a transparent-background intermission level-name patch (CWILVxx / WILVxy)."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    clean = (text.strip() or "UNTITLED").upper()[:28]
    scale = 2 if _text_pixel_width(clean, 2) <= 296 else 1
    w = min(316, max(16, _text_pixel_width(clean, scale) + 6))
    h = 7 * scale + 4
    canvas = [[-1] * w for _ in range(h)]
    fg = _nearest_pal_index((242, 198, 72), pal, cache)
    sh = _nearest_pal_index((24, 10, 8), pal, cache)
    draw_pixel_text(canvas, clean, 2, 1, fg, scale=scale, shadow_idx=sh)
    return encode_doom_patch(w, h, canvas)


def _vlq(value: int) -> bytes:
    """Encode a non-negative integer as a MIDI variable-length quantity."""
    v = max(0, int(value))
    out = [v & 0x7F]
    v >>= 7
    while v:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    return bytes(reversed(out))


def sky_lump_names_for_game(game: str) -> tuple[str, str, str]:
    """Return universal sky patch lump names overridden in Doom II (RSKY*) or Doom I (SKY*)."""
    return ("RSKY1", "RSKY2", "RSKY3") if game == "doom2" else ("SKY1", "SKY2", "SKY3")


def generate_sky_lump(
    theme_name: str = "techbase",
    seed: int = 0,
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a seamlessly tiling 256x128 Doom sky patch with periodic horizon silhouette."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    rng = random.Random((int(seed) * 2654435761 + sum(ord(c) for c in theme_name)) & 0xFFFFFFFF)
    w, h = 256, 128
    canvas = [[0] * w for _ in range(h)]
    tname = (theme_name or "techbase").lower()

    phase1 = rng.uniform(0.0, math.tau)
    phase2 = rng.uniform(0.0, math.tau)
    phase3 = rng.uniform(0.0, math.tau)

    if any(k in tname for k in ("hell", "lava", "slaughter")):
        top_rgb = (24, 6, 10)
        mid_rgb = (118, 22, 16)
        bot_rgb = (228, 86, 22)
        cloud_rgb = (182, 48, 20)
        sil_rgb = (18, 6, 6)
        kind = "hell"
    elif any(k in tname for k in ("fortress", "castle", "gothic")):
        top_rgb = (18, 18, 34)
        mid_rgb = (56, 48, 82)
        bot_rgb = (118, 88, 102)
        cloud_rgb = (92, 82, 118)
        sil_rgb = (14, 12, 22)
        kind = "fortress"
    elif any(k in tname for k in ("industrial", "nukage", "sewer", "slime")):
        top_rgb = (36, 30, 26)
        mid_rgb = (92, 66, 42)
        bot_rgb = (176, 114, 52)
        cloud_rgb = (128, 92, 58)
        sil_rgb = (20, 16, 14)
        kind = "industrial"
    else:
        top_rgb = (8, 12, 28)
        mid_rgb = (22, 42, 74)
        bot_rgb = (68, 112, 148)
        cloud_rgb = (52, 78, 116)
        sil_rgb = (10, 14, 22)
        kind = "techbase"

    tau_w = math.tau / w
    for y in range(h):
        ty = y / (h - 1)
        br = top_rgb[0] * (1.0 - ty) + bot_rgb[0] * (ty * ty) + mid_rgb[0] * (1.0 - abs(ty - 0.55) * 1.8) * 0.35
        bg = top_rgb[1] * (1.0 - ty) + bot_rgb[1] * (ty * ty) + mid_rgb[1] * (1.0 - abs(ty - 0.55) * 1.8) * 0.35
        bb = top_rgb[2] * (1.0 - ty) + bot_rgb[2] * (ty * ty) + mid_rgb[2] * (1.0 - abs(ty - 0.55) * 1.8) * 0.35
        for x in range(w):
            a = x * tau_w
            wave = (
                math.sin(a * 2.0 + phase1 + ty * 3.1) * 0.45
                + math.cos(a * 5.0 + phase2 - ty * 5.4) * 0.32
                + math.sin(a * 9.0 + phase3 + ty * 8.2) * 0.23
            )
            cmix = max(0.0, min(0.58, (wave + 0.35) * 0.42 * (1.0 - abs(ty - 0.5) * 0.7)))
            r = max(0, min(255, int(br * (1.0 - cmix) + cloud_rgb[0] * cmix)))
            g = max(0, min(255, int(bg * (1.0 - cmix) + cloud_rgb[1] * cmix)))
            b = max(0, min(255, int(bb * (1.0 - cmix) + cloud_rgb[2] * cmix)))
            canvas[y][x] = _nearest_pal_index((r, g, b), pal, cache)

    # Stars for techbase/fortress night skies
    if kind in ("techbase", "fortress"):
        n_stars = 75 if kind == "techbase" else 35
        for _ in range(n_stars):
            sx = rng.randint(0, w - 1)
            sy = rng.randint(2, int(h * 0.58))
            bright = rng.randint(185, 252)
            col_s = (bright, bright, min(255, bright + 12)) if kind == "techbase" else (bright, bright - 16, bright)
            canvas[sy][sx] = _nearest_pal_index(col_s, pal, cache)

    # Seamless periodic horizon silhouette
    sil_idx = _nearest_pal_index(sil_rgb, pal, cache)
    win_idx = _nearest_pal_index((255, 192, 74) if kind != "techbase" else (96, 212, 248), pal, cache)
    for x in range(w):
        a = x * tau_w
        if kind == "techbase":
            hy = 92 + int(math.sin(a * 3.0 + phase1) * 7 + math.cos(a * 7.0 + phase2) * 5)
            # Crisp tower blocks periodically placed
            blk = (x // 16) % 4
            if blk == 1:
                hy = min(hy, 78 + (x // 16) % 3 * 5)
        elif kind == "industrial":
            hy = 90 + int(math.sin(a * 2.0 + phase1) * 6)
            if (x % 64) in range(18, 26):
                hy = 62
        elif kind == "fortress":
            hy = 86 + int(abs(math.sin(a * 4.0 + phase1)) * -22 + math.cos(a * 11.0 + phase3) * 6)
        else:
            hy = 88 + int(abs(math.sin(a * 3.0 + phase2)) * -20 + math.sin(a * 8.0 + phase1) * 7)
        hy = max(44, min(h - 6, hy))
        for y in range(hy, h):
            canvas[y][x] = sil_idx
        if kind in ("techbase", "industrial") and hy < 86 and x % 8 == 3:
            for wy in range(hy + 6, h - 10, 9):
                if rng.random() < 0.45:
                    canvas[wy][x] = win_idx
                    if x + 1 < w:
                        canvas[wy][x + 1] = win_idx

    return encode_doom_patch(w, h, canvas)


def generate_m_doom_lump(
    title: str = "DOOMFORGE",
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a transparent-background beveled Doom menu logo patch (M_DOOM)."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    clean = (title.strip() or "DOOMFORGE").upper()[:16]
    scale = 4 if _text_pixel_width(clean, 4) <= 224 else (3 if _text_pixel_width(clean, 3) <= 228 else 2)
    tw = _text_pixel_width(clean, scale)
    th = 7 * scale
    w = min(240, tw + 16)
    h = min(44, th + 12)
    canvas = [[-1] * w for _ in range(h)]

    border_idx = _nearest_pal_index((48, 12, 12), pal, cache)
    fill_top = _nearest_pal_index((248, 206, 86), pal, cache)
    fill_bot = _nearest_pal_index((208, 48, 24), pal, cache)

    ox = (w - tw) // 2
    oy = max(2, (h - th) // 2 - 1)
    # Dark outline
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 2)):
        draw_pixel_text(canvas, clean, ox + dx, oy + dy, border_idx, scale=scale)
    # Base crimson text
    draw_pixel_text(canvas, clean, ox, oy, fill_bot, scale=scale)
    # Gold highlight on upper rows for beveled metallic Doom look
    upper = [[-1] * w for _ in range(h)]
    draw_pixel_text(upper, clean, ox, oy, fill_top, scale=scale)
    mid_y = oy + th // 2
    for y in range(0, min(h, mid_y + 1)):
        for x in range(w):
            if upper[y][x] >= 0:
                canvas[y][x] = upper[y][x]
    return encode_doom_patch(w, h, canvas)


def generate_credit_lump(
    title: str,
    subtitle: str = "GENERATED BY DOOMFORGE",
    author: str = "DOOMFORGE STUDIO",
    palette: list[tuple[int, int, int]] | None = None,
    game: str = "doom2",
) -> bytes:
    """Generate a 320x200 CREDIT screen patch."""
    pal = palette if palette is not None else load_doom_palette(game=game)
    cache: dict[tuple[int, int, int], int] = {}
    w, h = 320, 200
    canvas = [[0] * w for _ in range(h)]
    for y in range(h):
        t = y / (h - 1)
        for x in range(w):
            r = int(14 + 28 * (1.0 - t))
            g = int(16 + 22 * (1.0 - t))
            b = int(24 + 34 * t)
            canvas[y][x] = _nearest_pal_index((r, g, b), pal, cache)
    gold = _nearest_pal_index((248, 202, 78), pal, cache)
    white = _nearest_pal_index((238, 240, 246), pal, cache)
    red = _nearest_pal_index((220, 56, 38), pal, cache)
    sh = _nearest_pal_index((8, 8, 12), pal, cache)
    for x in range(36, w - 36):
        canvas[66][x] = red
        canvas[132][x] = red
    for idx_ln, (txt, yy, col, sc) in enumerate((
        (title.strip().upper()[:24] or "DOOMFORGE", 34, gold, 2),
        (subtitle.strip().upper()[:42], 82, white, 1),
        (f"BY {author.strip().upper()[:32]}", 104, gold, 1),
        ("PURE-PYTHON BSP & UDMF COMPILER", 150, white, 1),
        ("UNIVERSAL DOOM I / II COMPATIBLE", 168, red, 1),
    )):
        del idx_ln
        lw = _text_pixel_width(txt, sc)
        draw_pixel_text(canvas, txt, (w - lw) // 2, yy, col, scale=sc, shadow_idx=sh)
    return encode_doom_patch(w, h, canvas)


def generate_dehacked_lump(
    config: Any,
    maps: list[Any],
    slot_plans: list[Any] | None = None,
) -> bytes:
    """Generate a universal DeHackEd v3.0 / BEX [STRINGS] lump for automap names and story text."""
    lines = [
        "Patch File for DeHackEd v3.0",
        "# Generated by DoomForge",
        "Doom version = 19",
        "Patch format = 6",
        "",
        "[STRINGS]",
    ]
    for idx, gm in enumerate(maps):
        slot = gm.map_data.slot.upper()
        sp = slot_plans[idx] if (slot_plans and idx < len(slot_plans)) else None
        raw_title = (sp.title if (sp and getattr(sp, "title", "")) else (gm.map_data.map_title or slot)).strip()
        if slot.startswith("MAP") and len(slot) == 5 and slot[3:].isdigit():
            mnum = int(slot[3:])
            lines.append(f"HUSTR_{mnum} = {slot}: {raw_title}")
        elif len(slot) == 4 and slot[0] == "E" and slot[2] == "M":
            lines.append(f"HUSTR_{slot} = {slot}: {raw_title}")

    wad_title = (getattr(config, "wad_title", "") or "DoomForge Campaign").strip()
    camp = getattr(config, "campaign", None)
    finale = (getattr(camp, "finale_text", "") if camp else "") or f"You conquered {wad_title}. The dimensional gate collapses behind you."
    esc_finale = " ".join(ln.strip() for ln in finale.splitlines() if ln.strip())[:240]
    if getattr(config, "game", "doom2") == "doom2":
        lines.append(f"C1TEXT = {esc_finale}")
    else:
        ep = max(1, min(4, int(getattr(config, "episode", 1))))
        lines.append(f"E{ep}TEXT = {esc_finale}")
    lines.append("")
    return "\n".join(lines).encode("ascii", errors="ignore")


def generate_doom_midi(
    seed: int = 0,
    map_index: int = 0,
    theme_name: str = "techbase",
    *,
    style: str | None = None,
    intensity: str = "normal",
) -> bytes:
    """Generate a looping 16-bar procedural SMF Type 0 Doom-style MIDI track.

    Supports 4 distinct styles: `industrial`, `ambient`, `orchestral`, `thrash`.
    Auto-selects style from `(theme_name, intensity)` when `style` is None.
    """
    rng = random.Random((int(seed) * 2654435761 + int(map_index) * 40503) & 0xFFFFFFFF)
    tpb = 480
    tname = (theme_name or "techbase").lower()
    int_l = (intensity or "normal").lower()

    if style is None:
        if any(k in tname for k in ("hell", "lava", "slaughter")) or int_l in ("high", "boss", "slaughter"):
            style = "thrash"
        elif any(k in tname for k in ("dungeon", "cathedral", "crypt", "gothic")):
            style = "gothic"
        elif any(k in tname for k in ("cavern", "slime", "nukage", "sewer")) or int_l in ("low", "survival"):
            style = "ambient"
        elif any(k in tname for k in ("fortress", "castle")):
            style = "orchestral"
        else:
            style = "industrial"

    if style == "thrash":
        bpm = 154
        scale = (38, 39, 41, 43, 45, 46, 48, 50)  # D Phrygian
        lead_prog, bass_prog, pad_prog = 30, 34, 49
    elif style == "gothic":
        bpm = 104
        scale = (38, 40, 41, 43, 45, 46, 49, 50)  # D Harmonic Minor baroque
        lead_prog, bass_prog, pad_prog = 6, 43, 19  # Harpsichord, Contrabass, Church Organ
    elif style == "orchestral":
        bpm = 112
        scale = (38, 40, 41, 43, 45, 46, 49, 50)  # D Harmonic Minor
        lead_prog, bass_prog, pad_prog = 60, 43, 48  # French Horn, Contrabass, Strings
    elif style == "ambient":
        bpm = 92
        scale = (38, 39, 41, 43, 44, 46, 48, 50)  # D Locrian brooding
        lead_prog, bass_prog, pad_prog = 46, 38, 95  # Harp, Synth Bass, Sweep Pad
    else:  # industrial
        bpm = 124
        scale = (38, 41, 43, 44, 45, 46, 48, 50)  # D minor industrial
        lead_prog, bass_prog, pad_prog = 81, 39, 62  # Saw Lead, Synth Bass 2, Synth Brass

    transpose = rng.choice((0, 0, 2, -2, 3, -3))
    sc = [n + transpose for n in scale]
    events: list[tuple[int, int, bytes]] = []
    mpq = int(60_000_000 / bpm)
    events.append((0, 0, b"\xFF\x51\x03" + mpq.to_bytes(3, "big")))
    events.append((0, 1, bytes([0xC0, lead_prog])))
    events.append((0, 1, bytes([0xC1, bass_prog])))
    events.append((0, 1, bytes([0xC2, pad_prog])))

    bar_ticks = tpb * 4
    total_end = 16 * bar_ticks

    def add_note(tick: int, dur: int, ch: int, note: int, vel: int) -> None:
        nn = max(24, min(108, int(note)))
        vv = max(1, min(127, int(vel)))
        t_on = min(int(tick), total_end - 1)
        t_off = min(int(tick + max(10, dur)), total_end)
        events.append((t_on, 3, bytes([0x90 | ch, nn, vv])))
        events.append((t_off, 2, bytes([0x80 | ch, nn, 0])))

    prog_offsets = [0, 0, 1, 0, 0, 3, 2, 1, 0, 0, 5, 4, 3, 1, 0, 2]
    riff_motif = [rng.choice((0, 0, 1, 2, 3, 4, 5)) for _ in range(8)]
    eighth = tpb // 2
    sixteenth = tpb // 4

    for bar in range(16):
        b_start = bar * bar_ticks
        chord_deg = prog_offsets[bar] % len(sc)
        bass_note = sc[chord_deg]

        if style == "ambient":
            # Long drone pad + sparse echoing crystal arpeggios + deep tom pulse
            if bar % 2 == 0:
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 12, 54)
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 19, 46)
                add_note(b_start, bar_ticks, 1, bass_note, 72)
            for step in range(4):
                if rng.random() < 0.72:
                    deg = (riff_motif[step] + chord_deg) % len(sc)
                    add_note(b_start + step * tpb + (eighth if step % 2 else 0), tpb + eighth, 0, sc[deg] + 24, 68)
            add_note(b_start, 240, 9, 41, 88)  # Low floor tom
            if bar % 2 == 1:
                add_note(b_start + tpb * 2, 240, 9, 43, 74)
        elif style == "gothic":
            # Baroque pipe organ chords + harpsichord arpeggio + timpani
            if bar % 2 == 0:
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 12, 70)
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 15, 62)
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 19, 64)
            for step in range(8):
                deg = (riff_motif[step] + chord_deg) % len(sc)
                add_note(b_start + step * eighth, eighth - 18, 0, sc[deg] + 24, 92 if step % 2 == 0 else 72)
                if step % 2 == 0:
                    add_note(b_start + step * eighth, tpb - 24, 1, bass_note + (12 if step == 4 else 0), 86)
            add_note(b_start, 220, 9, 41, 96)
            if bar % 2 == 1:
                add_note(b_start + tpb * 2, 220, 9, 43, 86)
        elif style == "orchestral":
            # Harmonic minor string ostinato + brass fanfare + timpani
            if bar % 2 == 0:
                add_note(b_start, bar_ticks * 2 - 60, 2, bass_note + 12, 74)
                add_note(b_start, bar_ticks * 2 - 60, 2, bass_note + 15, 62)
                add_note(b_start, bar_ticks * 2 - 60, 2, bass_note + 19, 68)
            for step in range(8):
                n = bass_note + (12 if step in (3, 7) else 0)
                add_note(b_start + step * eighth, eighth - 24, 1, n, 92 if step % 2 == 0 else 72)
            if bar >= 2 and bar % 2 == 0:
                deg = riff_motif[bar % len(riff_motif)]
                add_note(b_start, tpb * 2 - 40, 0, sc[deg] + 12, 104)
                add_note(b_start + tpb * 2, tpb * 2 - 40, 0, sc[(deg + 2) % len(sc)] + 12, 96)
            for bt_i in (0, 2):
                add_note(b_start + bt_i * tpb, 200, 9, 41 if bt_i == 0 else 43, 102)
            if bar in (0, 4, 8, 12):
                add_note(b_start, tpb, 9, 49, 92)
        elif style == "industrial":
            # Driving 16th-note synth-bass arpeggio + brass stabs + metallic percussion
            for step in range(16):
                if step % 2 == 0 or step in (7, 15):
                    n = bass_note + (12 if step in (6, 14) else 0)
                    add_note(b_start + step * sixteenth, sixteenth - 15, 1, n, 104 if step % 4 == 0 else 82)
            if bar % 2 == 0:
                add_note(b_start, tpb, 2, bass_note + 12, 84)
                add_note(b_start + tpb * 2 + eighth, tpb // 2, 2, bass_note + 19, 76)
            if bar >= 2:
                for step in range(8):
                    if rng.random() < 0.22 and step % 2 == 1:
                        continue
                    deg = (riff_motif[step] + (chord_deg if step in (0, 4) else 0)) % len(sc)
                    add_note(b_start + step * eighth, eighth - 20, 0, sc[deg] + 24, 90)
            for beat in range(4):
                bt = b_start + beat * tpb
                add_note(bt, 110, 9, 36 if beat in (0, 2) else 38, 118 if beat in (0, 2) else 106)
                add_note(bt + eighth, 90, 9, 44 if beat == 3 else 42, 74)
                if beat == 1 and bar % 2 == 1:
                    add_note(bt + eighth, 100, 9, 53, 82)  # Ride bell metallic ping
        else:  # thrash
            for step in range(8):
                vel = 114 if step % 2 == 0 else 92
                n = bass_note + (12 if step == 7 and bar % 4 == 3 else 0)
                add_note(b_start + step * eighth, eighth - 22, 1, n, vel)
            if bar % 2 == 0:
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 12, 62)
                add_note(b_start, bar_ticks * 2 - 40, 2, bass_note + 19, 58)
            if bar >= 2:
                for step in range(8):
                    if rng.random() < 0.14 and step % 2 == 1:
                        continue
                    deg = (riff_motif[step] + (chord_deg if step in (0, 4) else 0)) % len(sc)
                    note = sc[deg] + (24 if bar >= 8 else 12)
                    st = b_start + step * eighth
                    dur = eighth - 20 if step != 7 else eighth * 2 - 30
                    add_note(st, dur, 0, note, 106 if step % 2 == 0 else 90)
                    if bar >= 8 and step in (0, 4):
                        add_note(st, dur, 0, note + 7, 82)
            if bar in (0, 4, 8, 12):
                add_note(b_start, tpb, 9, 49, 108)
            for beat in range(4):
                bt = b_start + beat * tpb
                add_note(bt, 110, 9, 36 if beat in (0, 2) else 38, 122 if beat in (0, 2) else 112)
                if beat in (0, 2):
                    add_note(bt + sixteenth * 2, 100, 9, 36, 102)
                add_note(bt, 80, 9, 42, 76)
                add_note(bt + eighth, 80, 9, 46 if beat == 3 else 42, 72)

    total_end = 16 * bar_ticks
    events.append((total_end, 9, b"\xFF\x2F\x00"))
    events.sort(key=lambda e: (e[0], e[1]))

    track = bytearray()
    prev_tick = 0
    for tick, _ord, data in events:
        track.extend(_vlq(tick - prev_tick))
        track.extend(data)
        prev_tick = tick

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, tpb)
    mtrk = b"MTrk" + struct.pack(">I", len(track)) + bytes(track)
    return header + mtrk


def render_midi_preview_wav(
    midi_bytes: bytes,
    *,
    duration_sec: float = 6.0,
    sample_rate: int = 11025,
) -> bytes:
    """Render a short pure-Python 16-bit mono PCM WAV preview of an SMF Type 0 MIDI."""
    import io
    import math
    import wave

    if len(midi_bytes) < 22 or midi_bytes[:4] != b"MThd":
        raise ValueError("Input is not a valid SMF MIDI file.")
    _fmt, _ntrks, tpb = struct.unpack_from(">HHH", midi_bytes, 8)
    tpb = max(24, tpb)
    pos = 14
    if midi_bytes[pos : pos + 4] != b"MTrk":
        raise ValueError("Missing MTrk chunk.")
    tr_len = struct.unpack_from(">I", midi_bytes, pos + 4)[0]
    tr_end = min(len(midi_bytes), pos + 8 + tr_len)
    pos += 8

    def _read_vlq() -> int:
        nonlocal pos
        val = 0
        while pos < tr_end:
            b = midi_bytes[pos]
            pos += 1
            val = (val << 7) | (b & 0x7F)
            if not (b & 0x80):
                break
        return val

    tempo_us = 500_000
    tick = 0
    running_status = 0
    active: dict[tuple[int, int], tuple[float, float]] = {}
    notes: list[tuple[float, float, int, int, float]] = []
    cur_sec = 0.0

    while pos < tr_end:
        dt = _read_vlq()
        cur_sec += (dt * tempo_us) / (tpb * 1_000_000.0)
        tick += dt
        if pos >= tr_end:
            break
        sb = midi_bytes[pos]
        if sb == 0xFF:
            pos += 1
            if pos >= tr_end:
                break
            mtype = midi_bytes[pos]
            pos += 1
            mlen = _read_vlq()
            mdata = midi_bytes[pos : pos + mlen]
            pos += mlen
            if mtype == 0x51 and len(mdata) == 3:
                tempo_us = int.from_bytes(mdata, "big")
            elif mtype == 0x2F:
                break
            continue
        if sb & 0x80:
            running_status = sb
            pos += 1
        cmd = running_status & 0xF0
        ch = running_status & 0x0F
        if cmd in (0xC0, 0xD0):
            pos += 1
            continue
        if pos + 2 > tr_end:
            break
        d1, d2 = midi_bytes[pos], midi_bytes[pos + 1]
        pos += 2
        if cur_sec > duration_sec + 1.0:
            continue
        if cmd == 0x90 and d2 > 0:
            if ch != 9:
                active[(ch, d1)] = (cur_sec, d2 / 127.0)
            else:
                notes.append((cur_sec, cur_sec + 0.08, ch, d1, (d2 / 127.0) * 0.45))
        elif cmd == 0x80 or (cmd == 0x90 and d2 == 0):
            st = active.pop((ch, d1), None)
            if st is not None:
                notes.append((st[0], min(cur_sec, st[0] + 1.5), ch, d1, st[1]))

    for (ch, nn), (t0, amp) in active.items():
        if t0 < duration_sec:
            notes.append((t0, min(duration_sec, t0 + 1.0), ch, nn, amp))

    n_samples = max(1, int(duration_sec * sample_rate))
    buf = [0.0] * n_samples
    for t0, t1, ch, nn, amp in notes:
        if t0 >= duration_sec:
            continue
        i0 = max(0, int(t0 * sample_rate))
        i1 = min(n_samples, int(t1 * sample_rate))
        if i1 <= i0:
            continue
        if ch == 9:
            freq = 65.0 if nn <= 37 else 140.0
            for i in range(i0, i1):
                tt = (i - i0) / sample_rate
                env = math.exp(-tt * 28.0)
                buf[i] += math.sin(2.0 * math.pi * freq * tt * (1.0 - tt * 3.0)) * amp * env
        else:
            freq = 440.0 * (2.0 ** ((nn - 69) / 12.0))
            gain = 0.22 if ch == 0 else (0.28 if ch == 1 else 0.14)
            for i in range(i0, i1):
                tt = (i - i0) / sample_rate
                dur = max(0.01, t1 - t0)
                env = min(1.0, tt * 60.0) * math.exp(-tt * (2.0 / max(0.15, dur)))
                ph = (tt * freq) % 1.0
                wave_s = (2.0 * ph - 1.0) if ch == 0 else (0.7 * math.sin(2.0 * math.pi * ph) + 0.3 * (1.0 if ph < 0.5 else -1.0))
                buf[i] += wave_s * amp * gain * env

    out_pcm = bytearray()
    for s in buf:
        clamped = max(-1.0, min(1.0, s * 0.65))
        out_pcm.extend(struct.pack("<h", int(clamped * 32767.0)))
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(out_pcm))
    return bio.getvalue()


def _parse_pnames_list(payload: bytes) -> list[str]:
    if len(payload) < 4:
        return []
    cnt = struct.unpack_from("<I", payload, 0)[0]
    max_fit = max(0, (len(payload) - 4) // 8)
    names: list[str] = []
    for i in range(min(cnt, max_fit)):
        raw = payload[4 + i * 8 : 4 + (i + 1) * 8]
        nm = raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()
        names.append(nm)
    return names


def _parse_texture_lump_entries(payload: bytes) -> list[tuple[str, bytes, list[int]]]:
    """Return list of (name, raw_entry_bytes, list_of_patch_indices) for TEXTURE1/TEXTURE2."""
    if len(payload) < 4:
        return []
    cnt = struct.unpack_from("<I", payload, 0)[0]
    if 4 + cnt * 4 > len(payload):
        return []
    offsets = struct.unpack_from(f"<{cnt}i", payload, 4)
    entries: list[tuple[str, bytes, list[int]]] = []
    for ofs in offsets:
        if ofs < 0 or ofs + 22 > len(payload):
            continue
        tname_raw, _masked, _w, _h, _coldir, pcnt = struct.unpack_from("<8sIhhIH", payload, ofs)
        tname = tname_raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()
        end_ofs = ofs + 22 + int(pcnt) * 10
        if end_ofs > len(payload):
            continue
        patch_indices: list[int] = []
        for pi in range(pcnt):
            p_ofs = ofs + 22 + pi * 10
            patch_idx = struct.unpack_from("<h", payload, p_ofs + 4)[0]
            patch_indices.append(int(patch_idx))
        entries.append((tname, payload[ofs:end_ofs], patch_indices))
    return entries


def _build_pnames_lump(names: list[str]) -> bytes:
    return struct.pack("<I", len(names)) + b"".join(_pack_name(n) for n in names)


def _build_texture1_lump(entries: list[tuple[str, bytes]]) -> bytes:
    cnt = len(entries)
    cursor = 4 + cnt * 4
    offsets: list[int] = []
    blobs: list[bytes] = []
    for _name, raw in entries:
        offsets.append(cursor)
        blobs.append(raw)
        cursor += len(raw)
    return struct.pack("<I", cnt) + struct.pack(f"<{cnt}i", *offsets) + b"".join(blobs)


def bundle_external_texture_pack_lumps(
    maps: list[Any],
    custom_themes: dict[str, dict[str, Any]] | None = None,
    *,
    game: str = "doom2",
    base_iwad_path: str | Path | None = None,
) -> list[tuple[str, bytes]]:
    """Bundle only non-universal external PWAD textures, patches, and flats used by `maps`.

    Merges new textures and patches cleanly with the base IWAD's PNAMES + TEXTURE1 so
    generated PWADs remain self-contained across source ports.
    """
    used_tex: set[str] = set()
    used_flats: set[str] = set()
    for gm in maps:
        md = gm.map_data
        for sd in md.sidedefs:
            for t in (sd.upper_tex, sd.lower_tex, sd.middle_tex):
                tu = (t or "").strip().upper()
                if tu and tu != "-" and tu not in _UNIVERSAL_TEXTURES_SET:
                    used_tex.add(tu)
        for sec in md.sectors:
            for fl in (sec.floor_tex, sec.ceil_tex):
                fu = (fl or "").strip().upper()
                if fu and fu not in _UNIVERSAL_FLATS_SET:
                    used_flats.add(fu)

    if not used_tex and not used_flats:
        return []

    pack_paths: list[Path] = []
    seen_paths: set[str] = set()
    for td in (custom_themes or {}).values():
        if not isinstance(td, dict):
            continue
        pstr = str(td.get("texture_pack_path", "") or "").strip()
        if not pstr or pstr in seen_paths:
            continue
        p = Path(pstr)
        if p.is_file():
            seen_paths.add(pstr)
            pack_paths.append(p)

    if not pack_paths:
        return []

    ext_textures: dict[str, tuple[bytes, list[str]]] = {}  # tex_name -> (raw_entry, [patch_names])
    ext_patches: dict[str, bytes] = {}
    ext_flats: dict[str, bytes] = {}
    flat_starts = {"F_START", "FF_START", "F1_START", "F2_START"}
    flat_ends = {"F_END", "FF_END", "F1_END", "F2_END"}

    for pp in pack_paths:
        try:
            _ident, lumps = read_wad_directory(pp.read_bytes())
        except Exception:
            continue
        pnames: list[str] = []
        lump_map: dict[str, bytes] = {}
        in_flats = False
        for lname, payload in lumps:
            if lname in flat_starts:
                in_flats = True
                continue
            if lname in flat_ends:
                in_flats = False
                continue
            if in_flats and len(payload) == 4096:
                if lname in used_flats and lname not in ext_flats:
                    ext_flats[lname] = payload
            elif lname == "PNAMES" and not pnames:
                pnames = _parse_pnames_list(payload)
            elif lname not in ("TEXTURE1", "TEXTURE2", "PP_START", "PP_END", "P_START", "P_END"):
                if payload and lname not in lump_map:
                    lump_map[lname] = payload

        for lname, payload in lumps:
            if lname not in ("TEXTURE1", "TEXTURE2"):
                continue
            for tname, raw_entry, p_indices in _parse_texture_lump_entries(payload):
                if tname not in used_tex or tname in ext_textures:
                    continue
                resolved_patches: list[str] = []
                valid = True
                for pidx in p_indices:
                    if 0 <= pidx < len(pnames):
                        pname = pnames[pidx]
                        resolved_patches.append(pname)
                        if pname in lump_map and pname not in ext_patches:
                            ext_patches[pname] = lump_map[pname]
                    else:
                        valid = False
                        break
                if valid:
                    ext_textures[tname] = (raw_entry, resolved_patches)

    out_lumps: list[tuple[str, bytes]] = []

    if ext_textures:
        base_pnames: list[str] = []
        base_tex_entries: list[tuple[str, bytes]] = []
        base_tex_names: set[str] = set()

        # Merge onto base IWAD PNAMES/TEXTURE1 when available
        base_candidates: list[Path] = []
        if base_iwad_path:
            base_candidates.append(Path(base_iwad_path))
        for bp in _FALLBACK_IWADS.get(game, _FALLBACK_IWADS["doom2"]):
            cp = Path(bp)
            if cp not in base_candidates:
                base_candidates.append(cp)
        for bp in base_candidates:
            if not bp.is_file():
                continue
            try:
                _ident, blumps = read_wad_directory(bp.read_bytes())
            except Exception:
                continue
            for lname, payload in blumps:
                if lname == "PNAMES" and not base_pnames:
                    base_pnames = _parse_pnames_list(payload)
                elif lname == "TEXTURE1" and not base_tex_entries:
                    for tname, raw_e, _pi in _parse_texture_lump_entries(payload):
                        base_tex_entries.append((tname, raw_e))
                        base_tex_names.add(tname)
            if base_pnames and base_tex_entries:
                break

        pname_to_idx: dict[str, int] = {nm: i for i, nm in enumerate(base_pnames)}
        merged_pnames = list(base_pnames)
        merged_textures = list(base_tex_entries)
        added_patches: list[tuple[str, bytes]] = []
        seen_added_patches: set[str] = set()

        for tname in sorted(ext_textures.keys()):
            if tname in base_tex_names:
                continue
            raw_entry, p_list = ext_textures[tname]
            buf = bytearray(raw_entry)
            for pi, pname in enumerate(p_list):
                new_idx = pname_to_idx.get(pname)
                if new_idx is None:
                    new_idx = len(merged_pnames)
                    merged_pnames.append(pname)
                    pname_to_idx[pname] = new_idx
                struct.pack_into("<h", buf, 22 + pi * 10 + 4, new_idx)
                if pname in ext_patches and pname not in seen_added_patches:
                    seen_added_patches.add(pname)
                    added_patches.append((pname, ext_patches[pname]))
            merged_textures.append((tname, bytes(buf)))
            base_tex_names.add(tname)

        if added_patches or len(merged_textures) > len(base_tex_entries):
            out_lumps.append(("PNAMES", _build_pnames_lump(merged_pnames)))
            out_lumps.append(("TEXTURE1", _build_texture1_lump(merged_textures)))
            if added_patches:
                out_lumps.append(("PP_START", b""))
                out_lumps.extend(added_patches)
                out_lumps.append(("PP_END", b""))

    if ext_flats:
        out_lumps.append(("FF_START", b""))
        for fname in sorted(ext_flats.keys()):
            out_lumps.append((fname, ext_flats[fname]))
        out_lumps.append(("F_END", b""))

    return out_lumps
