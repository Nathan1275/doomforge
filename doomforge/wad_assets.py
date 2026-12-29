"""Pure-Python IWAD/PWAD texture, flat, sprite, sky, PLAYPAL, and COLORMAP decoder & cache."""

from __future__ import annotations

import hashlib
import struct
from collections import OrderedDict
from pathlib import Path
from typing import Any

from .packaging import _FALLBACK_IWADS, _fallback_palette, _parse_pnames_list, _parse_texture_lump_entries
from .wad import read_wad_directory

# Canonical 4-character Doom sprite lump prefix per DoomEd Thing ID
THING_SPRITE_PREFIXES: dict[int, str] = {
    # Monsters
    3004: "POSS",
    9: "SPOS",
    3001: "TROO",
    3002: "SARG",
    58: "SARG",
    3006: "SKUL",
    3005: "HEAD",
    3003: "BOSS",
    16: "CYBR",
    7: "SPID",
    65: "CPOS",
    69: "BOS2",
    66: "SKEL",
    67: "FATT",
    68: "BSPI",
    71: "PAIN",
    64: "VILE",
    # Keys
    5: "BKEY",
    6: "YKEY",
    13: "RKEY",
    40: "BSKU",
    39: "YSKU",
    38: "RSKU",
    # Weapons
    2005: "CSAW",
    2001: "SHOT",
    82: "SGN2",
    2002: "MGUN",
    2003: "LAUN",
    2004: "PLAS",
    2006: "BFUG",
    # Ammo
    2007: "CLIP",
    2048: "AMMO",
    2008: "SHEL",
    2049: "SBOX",
    2010: "ROCK",
    2046: "BROK",
    2047: "CELL",
    17: "CELP",
    8: "BPAK",
    # Health, armor & powerups
    2014: "BON1",
    2011: "STIM",
    2012: "MEDI",
    2015: "BON2",
    2018: "ARM1",
    2019: "ARM2",
    2013: "SOUL",
    2023: "PSTR",
    2025: "SUIT",
    2026: "PMAP",
    83: "MEGA",
    # Hazards & props
    2035: "BAR1",
    48: "ELEC",
    2028: "COLU",
    34: "CAND",
    35: "CBRA",
    44: "TBLU",
    45: "TGRN",
    46: "TRED",
    55: "SMBT",
    56: "SMGT",
    57: "SMRT",
    41: "CEYE",
    42: "FSKU",
    43: "TRE1",
    47: "SMIT",
    54: "TRE2",
    85: "TLMP",
    86: "TLP2",
}


def decode_patch_columns(patch_bytes: bytes) -> tuple[int, int, list[list[int]]] | None:
    """Decode a Doom picture patch into column-major palette indices (cols[x][y], -1 = transparent)."""
    if len(patch_bytes) < 8:
        return None
    w, h, _lo, _to = struct.unpack_from("<HHhh", patch_bytes, 0)
    if w <= 0 or h <= 0 or w > 2048 or h > 2048:
        return None
    if 8 + w * 4 > len(patch_bytes):
        return None
    offsets = struct.unpack_from(f"<{w}I", patch_bytes, 8)
    cols: list[list[int]] = []
    plen = len(patch_bytes)
    for x in range(w):
        col = [-1] * h
        pos = offsets[x]
        if pos < 0 or pos >= plen:
            cols.append(col)
            continue
        prev_delta = -1
        while pos < plen:
            topdelta = patch_bytes[pos]
            if topdelta == 0xFF:
                break
            if pos + 3 > plen:
                break
            # Tall-patch support (topdelta <= prev_delta adds offset)
            if topdelta <= prev_delta and prev_delta >= 0:
                y_start = prev_delta + topdelta
            else:
                y_start = topdelta
            prev_delta = y_start
            length = patch_bytes[pos + 1]
            pos += 3
            for k in range(length):
                if pos + k >= plen:
                    break
                py = y_start + k
                if 0 <= py < h:
                    col[py] = patch_bytes[pos + k] & 0xFF
            pos += length + 1
        cols.append(col)
    return w, h, cols


def _parse_texture_defs(payload: bytes, pnames: list[str]) -> dict[str, tuple[int, int, list[tuple[int, int, str]]]]:
    """Return mapping tex_name -> (width, height, [(ox, oy, patch_name), ...])."""
    out: dict[str, tuple[int, int, list[tuple[int, int, str]]]] = {}
    if len(payload) < 4:
        return out
    cnt = struct.unpack_from("<I", payload, 0)[0]
    if 4 + cnt * 4 > len(payload):
        return out
    offsets = struct.unpack_from(f"<{cnt}i", payload, 4)
    for ofs in offsets:
        if ofs < 0 or ofs + 22 > len(payload):
            continue
        tname_raw, _masked, w, h, _coldir, pcnt = struct.unpack_from("<8sIhhIH", payload, ofs)
        tname = tname_raw.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip().upper()
        if not tname or w <= 0 or h <= 0 or w > 2048 or h > 1024:
            continue
        if ofs + 22 + int(pcnt) * 10 > len(payload):
            continue
        patches: list[tuple[int, int, str]] = []
        for pi in range(pcnt):
            p_ofs = ofs + 22 + pi * 10
            ox, oy, pidx = struct.unpack_from("<hhh", payload, p_ofs)
            if 0 <= pidx < len(pnames):
                patches.append((int(ox), int(oy), pnames[pidx]))
        out[tname] = (int(w), int(h), patches)
    return out


class WadAssetCache:
    """In-memory decoder & cache for Doom textures, flats, sprites, skies, PLAYPAL & COLORMAP."""

    def __init__(
        self,
        iwad_path: str | Path | None = None,
        game: str = "doom2",
        extra_wad_bytes: bytes | None = None,
    ) -> None:
        self.game = game
        self.iwad_path: str = ""
        self.palette: list[tuple[int, int, int]] = _fallback_palette()
        self.colormap_rgb: list[list[tuple[int, int, int]]] = []
        self._pnames: list[str] = []
        self._tex_defs: dict[str, tuple[int, int, list[tuple[int, int, str]]]] = {}
        self._patches: dict[str, bytes] = {}
        self._flats: dict[str, bytes] = {}
        self._sprite_lumps: dict[str, bytes] = {}
        self._tex_cache: dict[str, tuple[int, int, list[list[int]]] | None] = {}
        self._sprite_cache: dict[int, tuple[int, int, list[list[int]]] | None] = {}
        self._patch_cache: dict[str, tuple[int, int, list[list[int]]] | None] = {}
        self._sky_cache: dict[int, tuple[int, int, list[list[int]]] | None] = {}
        self._raw_cmap: bytes | None = None

        # Load base IWAD first
        cand_list: list[Path] = []
        if iwad_path:
            p = Path(iwad_path)
            if p.is_file():
                cand_list.append(p)
        if not cand_list:
            for sp in _FALLBACK_IWADS.get(game, _FALLBACK_IWADS["doom2"]):
                cp = Path(sp)
                if cp.is_file():
                    cand_list.append(cp)
                    break
        if not cand_list:
            for sp in _FALLBACK_IWADS["doom1"] + _FALLBACK_IWADS["doom2"]:
                cp = Path(sp)
                if cp.is_file():
                    cand_list.append(cp)
                    break

        if cand_list:
            try:
                self._ingest_wad(cand_list[0].read_bytes(), is_base=True)
                self.iwad_path = str(cand_list[0])
            except Exception:
                pass

        # Overlay PWAD assets (custom textures, flats, skies, palettes)
        if extra_wad_bytes:
            try:
                self._ingest_wad(extra_wad_bytes, is_base=False)
            except Exception:
                pass

        self._build_colormap_rgb()

    @property
    def has_assets(self) -> bool:
        return bool(self._tex_defs or self._flats)

    def _ingest_wad(self, raw: bytes, *, is_base: bool) -> None:
        _ident, lumps = read_wad_directory(raw)
        flat_starts = {"F_START", "FF_START", "F1_START", "F2_START"}
        flat_ends = {"F_END", "FF_END", "F1_END", "F2_END"}
        spr_starts = {"S_START", "SS_START"}
        spr_ends = {"S_END", "SS_END"}

        in_flats = False
        in_sprites = False
        wad_pnames: list[str] = []
        tex_lumps: list[bytes] = []

        for lname, payload in lumps:
            if lname in flat_starts:
                in_flats = True
                continue
            if lname in flat_ends:
                in_flats = False
                continue
            if lname in spr_starts:
                in_sprites = True
                continue
            if lname in spr_ends:
                in_sprites = False
                continue
            if not payload:
                continue
            if lname == "PLAYPAL" and len(payload) >= 768:
                self.palette = [
                    (payload[i * 3], payload[i * 3 + 1], payload[i * 3 + 2])
                    for i in range(256)
                ]
                continue
            if lname == "COLORMAP" and len(payload) >= 256 * 32:
                self._raw_cmap = payload
                continue
            if lname == "PNAMES":
                wad_pnames = _parse_pnames_list(payload)
                continue
            if lname in ("TEXTURE1", "TEXTURE2"):
                tex_lumps.append(payload)
                continue
            if in_flats and len(payload) == 4096:
                self._flats[lname] = payload
                continue
            if in_sprites:
                self._sprite_lumps[lname] = payload
                continue
            # Potential wall/sky patch lump
            if len(payload) >= 8:
                if is_base or lname not in self._patches or lname.startswith(("RSKY", "SKY")):
                    self._patches[lname] = payload
                    self._patch_cache.pop(lname, None)

        eff_pnames = wad_pnames if wad_pnames else self._pnames
        if wad_pnames:
            self._pnames = wad_pnames
        if tex_lumps and eff_pnames:
            for tl in tex_lumps:
                parsed = _parse_texture_defs(tl, eff_pnames)
                for tn, tdef in parsed.items():
                    self._tex_defs[tn] = tdef
                    self._tex_cache.pop(tn, None)
        # Invalidate sky cache whenever overlay adds skies/textures
        if not is_base:
            self._sky_cache.clear()

    def _build_colormap_rgb(self) -> None:
        pal = self.palette
        if self._raw_cmap is not None and len(self._raw_cmap) >= 256 * 32:
            self.colormap_rgb = [
                [pal[self._raw_cmap[row * 256 + ci]] for ci in range(256)]
                for row in range(32)
            ]
        else:
            self.colormap_rgb = []
            for row in range(32):
                f = max(0.08, 1.0 - row / 33.0)
                self.colormap_rgb.append([
                    (int(r * f), int(g * f), int(b * f))
                    for r, g, b in pal
                ])

    def _get_patch(self, name: str) -> tuple[int, int, list[list[int]]] | None:
        nu = name.upper()
        if nu in self._patch_cache:
            return self._patch_cache[nu]
        raw = self._patches.get(nu)
        dec = decode_patch_columns(raw) if raw is not None else None
        self._patch_cache[nu] = dec
        return dec

    def get_wall_texture(self, name: str) -> tuple[int, int, list[list[int]]] | None:
        """Composite and cache a Doom wall texture into column-major palette indices."""
        nu = (name or "").strip().upper()
        if not nu or nu == "-":
            return None
        if nu in self._tex_cache:
            return self._tex_cache[nu]
        tdef = self._tex_defs.get(nu)
        if tdef is None:
            self._tex_cache[nu] = None
            return None
        tw, th, patches = tdef
        cols = [[-1] * th for _ in range(tw)]
        for ox, oy, pname in patches:
            pdec = self._get_patch(pname)
            if pdec is None:
                continue
            pw, ph, pcols = pdec
            for px in range(pw):
                dx = ox + px
                if dx < 0 or dx >= tw:
                    continue
                dst_col = cols[dx]
                src_col = pcols[px]
                for py in range(ph):
                    dy = oy + py
                    if 0 <= dy < th:
                        val = src_col[py]
                        if val >= 0:
                            dst_col[dy] = val
        res = (tw, th, cols)
        self._tex_cache[nu] = res
        return res

    def get_flat(self, name: str) -> bytes | None:
        """Return raw 4096-byte 64x64 palette-indexed flat lump."""
        nu = (name or "").strip().upper()
        if not nu or nu == "-":
            return None
        return self._flats.get(nu)

    def get_sprite(self, type_id: int) -> tuple[int, int, list[list[int]]] | None:
        """Return best front-facing column-major sprite patch for a DoomEd Thing ID."""
        if type_id in self._sprite_cache:
            return self._sprite_cache[type_id]
        pref = THING_SPRITE_PREFIXES.get(type_id)
        if not pref or not self._sprite_lumps:
            self._sprite_cache[type_id] = None
            return None
        # Prefer standard front-facing idle frames first
        candidates = (
            f"{pref}A1",
            f"{pref}A0",
            f"{pref}A1D1",
            f"{pref}A2A8",
            f"{pref}B0",
        )
        raw: bytes | None = None
        for cname in candidates:
            if cname in self._sprite_lumps:
                raw = self._sprite_lumps[cname]
                break
        if raw is None:
            for sname, sdata in self._sprite_lumps.items():
                if sname.startswith(pref + "A"):
                    raw = sdata
                    break
        if raw is None:
            for sname, sdata in self._sprite_lumps.items():
                if sname.startswith(pref):
                    raw = sdata
                    break
        dec = decode_patch_columns(raw) if raw is not None else None
        self._sprite_cache[type_id] = dec
        return dec

    def get_sky(self, game: str | None = None, episode: int = 1) -> tuple[int, int, list[list[int]]] | None:
        """Return the active sky column-major patch/texture for the given game/episode."""
        ep = max(1, min(3, int(episode)))
        if ep in self._sky_cache:
            return self._sky_cache[ep]
        g = game or self.game
        # In Doom II, prefer overlaid RSKY patch if present (Phase 20 custom skies!)
        names = (f"RSKY{ep}", f"SKY{ep}", "RSKY1", "SKY1") if g == "doom2" else (f"SKY{ep}", "SKY1", f"RSKY{ep}")
        res: tuple[int, int, list[list[int]]] | None = None
        for nm in names:
            if nm.startswith("RSKY") and nm in self._patches:
                res = self._get_patch(nm)
                if res is not None:
                    break
            if nm in self._tex_defs:
                res = self.get_wall_texture(nm)
                if res is not None:
                    break
            if nm in self._patches:
                res = self._get_patch(nm)
                if res is not None:
                    break
        self._sky_cache[ep] = res
        return res


_ASSET_LRU: OrderedDict[tuple[str, str, str], WadAssetCache] = OrderedDict()


def get_cached_wad_assets(
    iwad_path: str | Path | None = None,
    game: str = "doom2",
    extra_wad_bytes: bytes | None = None,
) -> WadAssetCache:
    """Return a bounded LRU-cached WadAssetCache keyed by IWAD path, game, and PWAD digest."""
    ip_str = str(Path(iwad_path).resolve()) if (iwad_path and Path(iwad_path).is_file()) else ""
    pw_sig = hashlib.sha1(extra_wad_bytes).hexdigest() if extra_wad_bytes else ""
    key = (ip_str, game, pw_sig)
    hit = _ASSET_LRU.get(key)
    if hit is not None:
        _ASSET_LRU.move_to_end(key)
        return hit
    cache = WadAssetCache(iwad_path=ip_str or None, game=game, extra_wad_bytes=extra_wad_bytes)
    _ASSET_LRU[key] = cache
    while len(_ASSET_LRU) > 4:
        _ASSET_LRU.popitem(last=False)
    return cache
