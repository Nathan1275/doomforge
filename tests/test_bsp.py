"""Unit tests for the built-in 2D Doom BSP compiler, BLOCKMAP, and REJECT."""

from __future__ import annotations

import struct
import unittest

from doomforge.bsp import SUBSECTOR_FLAG, compile_bsp, compute_bam_angle
from doomforge.compiler import compile_linedefs
from doomforge.geometry import BuiltGeometry
from doomforge.map_data import (
    Linedef,
    MapData,
    Sector,
    Sidedef,
    Thing,
    Vertex,
)


def _make_single_room() -> MapData:
    verts = [Vertex(0, 0), Vertex(0, 256), Vertex(256, 256), Vertex(256, 0)]
    sectors = [Sector(0, 128, "FLOOR0_1", "CEIL3_5", 160)]
    sidedefs = [Sidedef(0, 0, "-", "-", "STARTAN2", 0) for _ in range(4)]
    linedefs = [
        Linedef(0, 1, 1, 0, 0, 0, -1),
        Linedef(1, 2, 1, 0, 0, 1, -1),
        Linedef(2, 3, 1, 0, 0, 2, -1),
        Linedef(3, 0, 1, 0, 0, 3, -1),
    ]
    return MapData("MAP01", 1, "doom2", "techbase", "dungeon", verts, sectors, sidedefs, linedefs, [Thing(128, 128, 0, 1)])


def _make_from_cells(cells: dict, sectors: list[Sector]) -> MapData:
    geom = BuiltGeometry(sectors=sectors, cells=cells)
    verts, sidedefs, linedefs = compile_linedefs(geom)
    return MapData("MAP01", 1, "doom2", "techbase", "dungeon", verts, sectors, sidedefs, linedefs, [Thing(64, 64, 0, 1)])


class TestBspCompiler(unittest.TestCase):
    def test_bam_angles(self) -> None:
        self.assertEqual(compute_bam_angle(64, 0), 0)        # East
        self.assertEqual(compute_bam_angle(0, 64), 16384)    # North
        self.assertEqual(compute_bam_angle(-64, 0), -32768)  # West
        self.assertEqual(compute_bam_angle(0, -64), -16384)  # South
        self.assertEqual(compute_bam_angle(32, 32), 8192)    # NE
        self.assertEqual(compute_bam_angle(32, -32), -8192)  # SE

    def test_single_room_emits_at_least_one_node(self) -> None:
        md = _make_single_room()
        bsp = compile_bsp(md)
        self.assertGreaterEqual(len(bsp.nodes), 1)
        self.assertGreaterEqual(len(bsp.subsectors), 2)
        self.assertEqual(len(bsp.reject_bytes), 1)
        # Validate root bbox bounds the entire room
        root = bsp.nodes[-1]
        all_top = max(root.bbox_right[0], root.bbox_left[0])
        all_bot = min(root.bbox_right[1], root.bbox_left[1])
        all_left = min(root.bbox_right[2], root.bbox_left[2])
        all_right = max(root.bbox_right[3], root.bbox_left[3])
        self.assertEqual((all_top, all_bot, all_left, all_right), (256, 0, 0, 256))

    def test_l_shape_room(self) -> None:
        sectors = [Sector(0, 128, "FLOOR0_1", "CEIL3_5", 160)]
        cells = {}
        for gx in range(8):
            for gy in range(4):
                cells[(gx, gy)] = ("full", 0)
        for gx in range(4):
            for gy in range(4, 8):
                cells[(gx, gy)] = ("full", 0)
        md = _make_from_cells(cells, sectors)
        bsp = compile_bsp(md)
        self.assertGreaterEqual(len(bsp.nodes), 1)
        self.assertGreaterEqual(len(bsp.subsectors), 2)
        self._assert_tree_valid(bsp, md)

    def test_pillar_room(self) -> None:
        sectors = [Sector(0, 128, "FLOOR0_1", "CEIL3_5", 160)]
        cells = {}
        for gx in range(10):
            for gy in range(10):
                if 4 <= gx <= 5 and 4 <= gy <= 5:
                    continue  # central solid pillar
                cells[(gx, gy)] = ("full", 0)
        md = _make_from_cells(cells, sectors)
        bsp = compile_bsp(md)
        self.assertGreaterEqual(len(bsp.nodes), 2)
        self._assert_tree_valid(bsp, md)

    def test_octagon_room(self) -> None:
        sectors = [Sector(0, 128, "FLOOR0_1", "CEIL3_5", 160)]
        cells = {}
        for gx in range(6):
            for gy in range(6):
                cells[(gx, gy)] = ("full", 0)
        # Apply 45° corners
        cells[(0, 0)] = ("tri", "NE", 0)
        cells[(5, 0)] = ("tri", "NW", 0)
        cells[(0, 5)] = ("tri", "SE", 0)
        cells[(5, 5)] = ("tri", "SW", 0)
        md = _make_from_cells(cells, sectors)
        bsp = compile_bsp(md)
        self._assert_tree_valid(bsp, md)

    def test_stairs_multi_sector(self) -> None:
        sectors = [
            Sector(0, 128, "FLOOR0_1", "CEIL3_5", 160),
            Sector(16, 144, "STEP1", "CEIL3_5", 160),
            Sector(32, 160, "STEP1", "CEIL3_5", 160),
            Sector(48, 176, "FLOOR0_1", "CEIL3_5", 160),
        ]
        cells = {}
        for gx in range(8):
            sid = min(3, gx // 2)
            for gy in range(4):
                cells[(gx, gy)] = ("full", sid)
        md = _make_from_cells(cells, sectors)
        bsp = compile_bsp(md)
        self._assert_tree_valid(bsp, md)
        # Exact REJECT bytes for 4 sectors: ceil(16 / 8) = 2
        self.assertEqual(len(bsp.reject_bytes), 2)

    def test_blockmap_structure(self) -> None:
        md = _make_single_room()
        bsp = compile_bsp(md)
        words = struct.unpack(f"<{len(bsp.blockmap_bytes) // 2}H", bsp.blockmap_bytes)
        cols, rows = words[2], words[3]
        self.assertGreaterEqual(cols, 2)
        self.assertGreaterEqual(rows, 2)
        hdr = 4 + cols * rows
        for idx in range(cols * rows):
            ofs = words[4 + idx]
            self.assertGreaterEqual(ofs, hdr)
            self.assertEqual(words[ofs], 0x0000)
            p = ofs + 1
            while words[p] != 0xFFFF:
                self.assertLess(words[p], len(md.linedefs))
                p += 1

    def _assert_tree_valid(self, bsp, md: MapData) -> None:
        seen_ssec = set()

        def walk(ref: int, depth: int) -> None:
            self.assertLess(depth, 100)
            if ref & SUBSECTOR_FLAG:
                si = ref & (~SUBSECTOR_FLAG)
                self.assertLess(si, len(bsp.subsectors))
                seen_ssec.add(si)
                ss = bsp.subsectors[si]
                self.assertGreater(ss.num_segs, 0)
                secs = {sg.sector_id for sg in bsp.segs[ss.first_seg : ss.first_seg + ss.num_segs]}
                self.assertEqual(len(secs), 1, f"Subsector {si} spans multiple sectors: {secs}")
                return
            self.assertLess(ref, len(bsp.nodes))
            n = bsp.nodes[ref]
            self.assertGreaterEqual(n.bbox_right[0], n.bbox_right[1])
            self.assertGreaterEqual(n.bbox_right[3], n.bbox_right[2])
            self.assertGreaterEqual(n.bbox_left[0], n.bbox_left[1])
            self.assertGreaterEqual(n.bbox_left[3], n.bbox_left[2])
            walk(n.child_right, depth + 1)
            walk(n.child_left, depth + 1)

        walk(len(bsp.nodes) - 1, 0)
        self.assertEqual(len(seen_ssec), len(bsp.subsectors))


if __name__ == "__main__":
    unittest.main()
