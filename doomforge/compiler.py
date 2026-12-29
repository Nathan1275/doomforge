"""Half-edge linedef compiler, collinear merging, texture assignment, and HOM prevention pass."""

from __future__ import annotations

from collections import defaultdict

from .geometry import BuiltGeometry
from .map_data import (
    KEY_DOOR_SPECIALS,
    Linedef,
    MICRO_CELL,
    ML_IMPASSABLE,
    ML_LOWER_UNPEGGED,
    ML_SECRET,
    ML_SOUNDBLOCK,
    ML_TWO_SIDED,
    SPECIAL_BOOM_SILENT_TELEPORT,
    SPECIAL_BOOM_TRANSLUCENT,
    SPECIAL_DR_DOOR,
    SPECIAL_NONE,
    SPECIAL_S1_BRIDGE_RAISE,
    SPECIAL_S1_DOOR_OPEN_STAY,
    SPECIAL_S1_EXIT,
    SPECIAL_S1_FLOOR_LOWER_LOWEST,
    SPECIAL_S1_SECRET_EXIT,
    SPECIAL_SR_LIFT,
    SPECIAL_W1_DOOR_OPEN_STAY,
    SPECIAL_W1_FLOOR_LOWER_LOWEST,
    SPECIAL_WR_CRUSHER_SLOW,
    SPECIAL_WR_LIFT,
    SPECIAL_WR_TELEPORT,
    Sidedef,
    Vertex,
)
from .themes import EXIT_SIGN_TEX, KEY_DOOR_BEACON_TEX, KEY_DOOR_TRIM, SKY_FLAT, get_theme


def _cell_directed_edges(gx: int, gy: int, entry: tuple) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Return clockwise directed boundary half-edges (interior strictly on RIGHT side) in grid coords.

    Doom coordinate system: +X is East, +Y is North.
    Clockwise around square: BL -> TL -> TR -> BR -> BL.
    """
    bl = (gx, gy)
    br = (gx + 1, gy)
    tr = (gx + 1, gy + 1)
    tl = (gx, gy + 1)
    if entry[0] == "full":
        return [(bl, tl), (tl, tr), (tr, br), (br, bl)]
    tri = entry[1]
    if tri == "NW":
        return [(bl, tl), (tl, tr), (tr, bl)]
    if tri == "SE":
        return [(tr, br), (br, bl), (bl, tr)]
    if tri == "NE":
        return [(tl, tr), (tr, br), (br, tl)]
    if tri == "SW":
        return [(br, bl), (bl, tl), (tl, br)]
    raise ValueError(f"Unknown triangle kind: {tri}")


def _is_collinear_same_dir(
    p0: tuple[int, int], p1: tuple[int, int], p2: tuple[int, int]
) -> bool:
    dx1, dy1 = p1[0] - p0[0], p1[1] - p0[1]
    dx2, dy2 = p2[0] - p1[0], p2[1] - p1[1]
    if dx1 * dy2 - dy1 * dx2 != 0:
        return False
    return dx1 * dx2 + dy1 * dy2 > 0


def _edge_length(v1: Vertex, v2: Vertex) -> int:
    dx = v2.x - v1.x
    dy = v2.y - v1.y
    if dx == 0:
        return abs(dy)
    if dy == 0:
        return abs(dx)
    return int(round((dx * dx + dy * dy) ** 0.5))


def compile_linedefs(
    geom: BuiltGeometry,
) -> tuple[list[Vertex], list[Sidedef], list[Linedef]]:
    """Compile micro-cell geometry into clean, HOM-free Doom vertices, sidedefs, and linedefs."""
    # Step 1: Collect directed half-edges (a -> b) -> sector_id
    half_edges: dict[tuple[tuple[int, int], tuple[int, int]], int] = {}
    for (gx, gy), entry in geom.cells.items():
        sid = entry[-1]
        for a, b in _cell_directed_edges(gx, gy, entry):
            half_edges[(a, b)] = sid

    # Pre-index bar, bridge & remote switches by switch_sector_id
    bar_switches_by_sec: dict[int, list] = defaultdict(list)
    for sb in geom.bars.values():
        bar_switches_by_sec[sb.switch_sector_id].append(sb)
    bridge_switches_by_sec: dict[int, list] = defaultdict(list)
    for br in geom.bridges.values():
        bridge_switches_by_sec[br.switch_sector_id].append(br)
    remote_switches_by_sec: dict[int, list] = defaultdict(list)
    for rs in geom.remote_switches.values():
        remote_switches_by_sec[rs.switch_sector_id].append(rs)

    # Step 2: Cancel opposite half-edges belonging to the same sector; keep boundaries
    raw_lines: list[dict] = []
    visited: set[tuple[tuple[int, int], tuple[int, int]]] = set()

    exit_sign_set = set()
    if geom.exit_info is not None:
        for a, b in geom.exit_info.sign_edges:
            exit_sign_set.add((a, b))
            exit_sign_set.add((b, a))
    if geom.secret_exit_info is not None:
        for a, b in geom.secret_exit_info.sign_edges:
            exit_sign_set.add((a, b))
            exit_sign_set.add((b, a))

    for (a, b), front_sec_id in list(half_edges.items()):
        if (a, b) in visited:
            continue
        opp = (b, a)
        if opp in half_edges:
            back_sec_id = half_edges[opp]
            visited.add((a, b))
            visited.add(opp)
            if front_sec_id == back_sec_id:
                continue  # Internal shared edge cancels out cleanly!

            f_sid, b_sid = front_sec_id, back_sec_id
            va, vb = a, b
            flags = ML_TWO_SIDED
            special = SPECIAL_NONE
            tag = 0
            kind = "portal"
            key_color: str | None = None

            f_is_door = f_sid in geom.doors
            b_is_door = b_sid in geom.doors
            f_is_lift = f_sid in geom.lifts
            b_is_lift = b_sid in geom.lifts
            f_is_bar = f_sid in geom.bars
            b_is_bar = b_sid in geom.bars
            f_is_bridge = f_sid in geom.bridges
            b_is_bridge = b_sid in geom.bridges
            f_is_crusher = f_sid in geom.crushers
            b_is_crusher = b_sid in geom.crushers
            f_is_ctrig = f_sid in geom.crusher_triggers
            b_is_ctrig = b_sid in geom.crusher_triggers
            f_is_tp = f_sid in geom.teleporters
            b_is_tp = b_sid in geom.teleporters
            f_is_trap_door = f_sid in geom.trap_doors
            b_is_trap_door = b_sid in geom.trap_doors
            f_is_rem_door = f_sid in geom.remote_doors
            b_is_rem_door = b_sid in geom.remote_doors
            f_is_trig = f_sid in geom.trap_triggers
            b_is_trig = b_sid in geom.trap_triggers

            if f_is_door ^ b_is_door:
                # Door activation linedef: ALWAYS orient FRONT = room/corridor, BACK = door sector!
                if f_is_door:
                    va, vb = b, a
                    f_sid, b_sid = back_sec_id, front_sec_id
                d_info = geom.doors[b_sid]
                if d_info.is_secret:
                    special = SPECIAL_DR_DOOR
                    flags |= ML_SECRET
                    kind = "secret_door"
                elif d_info.key_color is not None:
                    special = KEY_DOOR_SPECIALS[d_info.key_color]
                    kind = "door"
                    key_color = d_info.key_color
                else:
                    special = SPECIAL_DR_DOOR
                    kind = "door"
            elif f_is_lift ^ b_is_lift:
                # Lift activation linedef: ALWAYS orient FRONT = corridor, BACK = lift sector!
                if f_is_lift:
                    va, vb = b, a
                    f_sid, b_sid = back_sec_id, front_sec_id
                lift_info = geom.lifts[b_sid]
                corridor_fl = geom.sectors[f_sid].floor_h
                special = SPECIAL_SR_LIFT if corridor_fl < lift_info.high_floor else SPECIAL_WR_LIFT
                tag = lift_info.tag
                kind = "lift"
            elif f_is_bar ^ b_is_bar:
                flags |= ML_LOWER_UNPEGGED
                kind = "bar"
            elif f_is_bridge ^ b_is_bridge:
                kind = "bridge"
            elif f_is_crusher ^ b_is_crusher:
                kind = "crusher"
            elif f_is_ctrig ^ b_is_ctrig:
                # Crusher trigger line: ALWAYS orient FRONT = corridor, BACK = crusher_trig!
                if f_is_ctrig:
                    va, vb = b, a
                    f_sid, b_sid = back_sec_id, front_sec_id
                c_info = geom.crusher_triggers[b_sid]
                special = SPECIAL_WR_CRUSHER_SLOW
                tag = c_info.tag
                kind = "crusher_trigger"
            elif f_is_tp ^ b_is_tp:
                # Teleporter line: ALWAYS orient FRONT = room, BACK = teleporter pad!
                if f_is_tp:
                    va, vb = b, a
                    f_sid, b_sid = back_sec_id, front_sec_id
                tp_info = geom.teleporters[b_sid]
                if tp_info.is_source:
                    special = (
                        SPECIAL_BOOM_SILENT_TELEPORT
                        if b_sid in geom.boom_silent_tp
                        else SPECIAL_WR_TELEPORT
                    )
                    tag = tp_info.target_tag
                    kind = "teleporter"
                else:
                    kind = "portal"
            elif f_is_trap_door ^ b_is_trap_door:
                flags |= ML_SECRET
                t_info = geom.trap_doors.get(b_sid) or geom.trap_doors.get(f_sid)
                kind = "lowering_wall" if (t_info and t_info.trap_style == "lower_wall") else "trap_door"
                if kind == "lowering_wall":
                    flags |= ML_LOWER_UNPEGGED
            elif f_is_rem_door ^ b_is_rem_door:
                flags |= ML_SECRET
                kind = "remote_door"
            elif f_is_trig ^ b_is_trig:
                # Trap trigger pedestal/tripwire: FRONT = room, BACK = trigger!
                if f_is_trig:
                    va, vb = b, a
                    f_sid, b_sid = back_sec_id, front_sec_id
                t_info = geom.trap_triggers[b_sid]
                special = SPECIAL_W1_FLOOR_LOWER_LOWEST if t_info.trap_style == "lower_wall" else SPECIAL_W1_DOOR_OPEN_STAY
                tag = t_info.trap_tag
                kind = "trap_trigger"
            elif (va, vb) in geom.voodoo_trigger_lines or (vb, va) in geom.voodoo_trigger_lines:
                if (vb, va) in geom.voodoo_trigger_lines:
                    va, vb = vb, va
                    f_sid, b_sid = b_sid, f_sid
                special, tag, kind = geom.voodoo_trigger_lines[(va, vb)]
            elif f_sid in geom.window_sectors or b_sid in geom.window_sectors:
                flags |= ML_IMPASSABLE
                if f_sid in geom.boom_translucent or b_sid in geom.boom_translucent:
                    special = SPECIAL_BOOM_TRANSLUCENT
                    flags |= ML_LOWER_UNPEGGED
                    kind = "window_translucent"
                else:
                    kind = "window"
            else:
                f_r = geom.sectors[f_sid].role
                b_r = geom.sectors[b_sid].role
                if (f_r == "monster_cage") ^ (b_r == "monster_cage"):
                    flags |= ML_IMPASSABLE | ML_LOWER_UNPEGGED
                    kind = "monster_cage"
                elif (f_r == "tp_wave_trigger") ^ (b_r == "tp_wave_trigger"):
                    if f_r == "tp_wave_trigger":
                        va, vb = b, a
                        f_sid, b_sid = back_sec_id, front_sec_id
                    special = SPECIAL_W1_FLOOR_LOWER_LOWEST
                    tag = getattr(geom, "tp_wave_line_tags", {}).get(b_sid, geom.sectors[b_sid].tag)
                    kind = "tp_wave_trigger"
                elif (f_r == "tp_wave_closet" and b_r == "tp_wave_line") or (f_r == "tp_wave_line" and b_r == "tp_wave_closet"):
                    if f_r == "tp_wave_line":
                        va, vb = b, a
                        f_sid, b_sid = back_sec_id, front_sec_id
                    dest_tag = getattr(geom, "tp_wave_line_tags", {}).get(b_sid, 0)
                    if dest_tag:
                        special = SPECIAL_WR_TELEPORT
                        tag = dest_tag
                        kind = "teleporter"

            if getattr(geom, "enable_sound_blocking", False):
                f_role = geom.sectors[f_sid].role
                b_role = geom.sectors[b_sid].role
                excluded = (
                    "window", "trap_door", "lowering_wall", "trap_closet", "crusher",
                    "remote_door", "remote_vault", "boom_control", "udmf_control",
                    "monster_cage", "tp_wave_barrier", "tp_wave_closet", "tp_wave_line",
                )
                if f_role not in excluded and b_role not in excluded:
                    conn_roles = ("corridor", "archway", "foyer", "stair", "door", "lift", "bar", "crusher_trig")
                    if (f_role in conn_roles) != (b_role in conn_roles):
                        flags |= ML_SOUNDBLOCK

            raw_lines.append({
                "a": va,
                "b": vb,
                "f_sec": f_sid,
                "b_sec": b_sid,
                "flags": flags,
                "special": special,
                "tag": tag,
                "kind": kind,
                "key_color": key_color,
                "is_exit_sign": ((va, vb) in exit_sign_set) or ((vb, va) in exit_sign_set),
                "is_exit_switch": False,
                "is_bar_switch": False,
                "is_bridge_switch": False,
                "is_remote_switch": False,
            })
        else:
            visited.add((a, b))
            is_exit_sw = False
            is_bar_sw = False
            is_bridge_sw = False
            is_remote_sw = False
            special = SPECIAL_NONE
            tag = 0
            kind = "wall"
            flags = ML_IMPASSABLE

            if geom.exit_info is not None and f_sid_matches_exit(front_sec_id, geom.exit_info.sector_id):
                if _segment_on_edge_list(a, b, geom.exit_info.back_edge_cells):
                    is_exit_sw = True
                    special = SPECIAL_S1_EXIT
                    kind = "exit_switch"
            elif geom.secret_exit_info is not None and f_sid_matches_exit(front_sec_id, geom.secret_exit_info.sector_id):
                if _segment_on_edge_list(a, b, geom.secret_exit_info.back_edge_cells):
                    is_exit_sw = True
                    special = SPECIAL_S1_SECRET_EXIT
                    kind = "secret_exit_switch"
            elif front_sec_id in bar_switches_by_sec:
                for sb in bar_switches_by_sec[front_sec_id]:
                    if _segment_on_edge_list(a, b, sb.switch_back_edges):
                        is_bar_sw = True
                        special = SPECIAL_S1_FLOOR_LOWER_LOWEST
                        tag = sb.tag
                        kind = "bar_switch"
                        break
            if not is_exit_sw and not is_bar_sw and front_sec_id in bridge_switches_by_sec:
                for br in bridge_switches_by_sec[front_sec_id]:
                    if _segment_on_edge_list(a, b, br.switch_back_edges):
                        is_bridge_sw = True
                        special = SPECIAL_S1_BRIDGE_RAISE
                        tag = br.tag
                        kind = "bridge_switch"
                        break
            if not is_exit_sw and not is_bar_sw and not is_bridge_sw and front_sec_id in remote_switches_by_sec:
                for rs in remote_switches_by_sec[front_sec_id]:
                    if _segment_on_edge_list(a, b, rs.switch_back_edges):
                        is_remote_sw = True
                        special = SPECIAL_S1_DOOR_OPEN_STAY
                        tag = rs.tag
                        kind = "remote_switch"
                        break
            if special == SPECIAL_NONE and (a, b) in geom.boom_control_lines:
                special, tag, kind = geom.boom_control_lines[(a, b)]

            raw_lines.append({
                "a": a,
                "b": b,
                "f_sec": front_sec_id,
                "b_sec": -1,
                "flags": flags,
                "special": special,
                "tag": tag,
                "kind": kind,
                "key_color": None,
                "is_exit_sign": False,
                "is_exit_switch": is_exit_sw,
                "is_bar_switch": is_bar_sw,
                "is_bridge_switch": is_bridge_sw,
                "is_remote_switch": is_remote_sw,
            })

    # Step 3: Assign initial textures per line (before collinear merge so textures match cleanly)
    for ln in raw_lines:
        _assign_initial_textures(ln, geom)

    # Step 3b: Phase 28 Romero-style Key Door Framing on flanking 1-sided walls
    if getattr(geom, "include_key_door_framing", False):
        key_verts: dict[tuple[int, int], str] = {}
        for ln in raw_lines:
            kc = ln.get("key_color")
            if ln["kind"] == "door" and kc in KEY_DOOR_BEACON_TEX:
                key_verts[ln["a"]] = kc
                key_verts[ln["b"]] = kc
        if key_verts:
            for ln in raw_lines:
                if ln["b_sec"] >= 0 or ln["is_exit_switch"] or ln["is_bar_switch"] or ln["is_bridge_switch"] or ln["is_remote_switch"]:
                    continue
                if ln["f_sec"] in geom.doors:
                    continue
                kc = key_verts.get(ln["a"]) or key_verts.get(ln["b"])
                if kc and ln["f_mid"] not in KEY_DOOR_TRIM.values():
                    # Limit beacon texture to short flanking frame segments (<=2 cells = 64u)
                    dx_c = abs(ln["b"][0] - ln["a"][0])
                    dy_c = abs(ln["b"][1] - ln["a"][1])
                    if dx_c + dy_c <= 2:
                        ln["f_mid"] = KEY_DOOR_BEACON_TEX[kc]
                        ln["flags"] |= ML_LOWER_UNPEGGED

    # Step 4: Merge consecutive collinear linedefs ONLY at degree-2 vertices with identical attributes!
    raw_lines = _merge_collinear(raw_lines)

    # Step 5: Build indexed Vertex, Sidedef, Linedef tables
    vert_map: dict[tuple[int, int], int] = {}
    vertices: list[Vertex] = []

    def get_vid(pt: tuple[int, int]) -> int:
        vid = vert_map.get(pt)
        if vid is None:
            vid = len(vertices)
            vertices.append(Vertex(x=pt[0] * MICRO_CELL, y=pt[1] * MICRO_CELL))
            vert_map[pt] = vid
        return vid

    sidedefs: list[Sidedef] = []
    linedefs: list[Linedef] = []

    for ln in raw_lines:
        v1 = get_vid(ln["a"])
        v2 = get_vid(ln["b"])
        f_idx = len(sidedefs)
        sidedefs.append(
            Sidedef(
                x_offset=0,
                y_offset=0,
                upper_tex=ln["f_upper"],
                lower_tex=ln["f_lower"],
                middle_tex=ln["f_mid"],
                sector_id=ln["f_sec"],
            )
        )
        b_idx = -1
        if ln["b_sec"] >= 0:
            b_idx = len(sidedefs)
            sidedefs.append(
                Sidedef(
                    x_offset=0,
                    y_offset=0,
                    upper_tex=ln["b_upper"],
                    lower_tex=ln["b_lower"],
                    middle_tex=ln["b_mid"],
                    sector_id=ln["b_sec"],
                )
            )
        linedefs.append(
            Linedef(
                v1=v1,
                v2=v2,
                flags=ln["flags"],
                special=ln["special"],
                tag=ln["tag"],
                front_side=f_idx,
                back_side=b_idx,
                kind=ln["kind"],
                key_color=ln["key_color"],
            )
        )

    # Step 6: Smooth wall X-offsets along contiguous chains & strict HOM prevention pass
    _smooth_wall_offsets(vertices, sidedefs, linedefs)
    _hom_prevention_pass(geom, sidedefs, linedefs)
    geom.boom_translucent_count = sum(1 for ld in linedefs if ld.special == SPECIAL_BOOM_TRANSLUCENT)

    return vertices, sidedefs, linedefs


def f_sid_matches_exit(sid: int, exit_sid: int) -> bool:
    return sid == exit_sid


def _segment_on_edge_list(
    a: tuple[int, int],
    b: tuple[int, int],
    edge_list: list[tuple[tuple[int, int], tuple[int, int]]],
) -> bool:
    ax, ay = a
    bx, by = b
    for (p0, p1) in edge_list:
        x0, y0 = p0
        x1, y1 = p1
        if x0 == x1 and ax == x0 and bx == x0:
            lo, hi = min(y0, y1), max(y0, y1)
            if lo <= ay <= hi and lo <= by <= hi:
                return True
        if y0 == y1 and ay == y0 and by == y0:
            lo, hi = min(x0, x1), max(x0, x1)
            if lo <= ax <= hi and lo <= bx <= hi:
                return True
    return False


def _assign_initial_textures(ln: dict, geom: BuiltGeometry) -> None:
    f_sec = geom.sectors[ln["f_sec"]]
    f_theme = get_theme(geom.cell_theme.get(ln["f_sec"], "techbase"))
    f_wall = geom.sector_wall_tex.get(ln["f_sec"], f_theme.wall_primary[0])

    # Default blank 2-sided / wall slots
    ln["f_upper"] = "-"
    ln["f_lower"] = "-"
    ln["f_mid"] = "-"
    ln["b_upper"] = "-"
    ln["b_lower"] = "-"
    ln["b_mid"] = "-"

    if ln["b_sec"] < 0:
        # 1-sided wall
        if ln["is_exit_switch"]:
            ln["f_mid"] = f_theme.switch_exit
        elif ln["is_bar_switch"] or ln["is_bridge_switch"] or ln["is_remote_switch"]:
            ln["f_mid"] = f_theme.switch_decor
        elif ln["f_sec"] in geom.doors:
            d_info = geom.doors[ln["f_sec"]]
            if d_info.is_secret:
                ln["f_mid"] = d_info.normal_wall_tex
                ln["flags"] |= ML_SECRET
            elif d_info.key_color is not None:
                ln["f_mid"] = KEY_DOOR_TRIM[d_info.key_color]
                ln["flags"] |= ML_LOWER_UNPEGGED
            else:
                ln["f_mid"] = f_theme.door_track_tex
                ln["flags"] |= ML_LOWER_UNPEGGED
        elif ln["f_sec"] in geom.trap_doors:
            t_info = geom.trap_doors[ln["f_sec"]]
            if t_info.trap_style == "lower_wall":
                ln["f_mid"] = t_info.wall_tex
            else:
                ln["f_mid"] = f_theme.door_track_tex
                ln["flags"] |= ML_LOWER_UNPEGGED
        elif ln["f_sec"] in geom.remote_doors:
            ln["f_mid"] = f_theme.door_track_tex
            ln["flags"] |= ML_LOWER_UNPEGGED
        elif ln["f_sec"] in geom.lifts:
            ln["f_mid"] = f_theme.support_tex
            ln["flags"] |= ML_LOWER_UNPEGGED
        elif ln["f_sec"] in geom.bars:
            ln["f_mid"] = f_theme.support_tex
            ln["flags"] |= ML_LOWER_UNPEGGED
        elif ln["f_sec"] in geom.crushers:
            ln["f_mid"] = f_theme.support_tex
            ln["flags"] |= ML_LOWER_UNPEGGED
        else:
            if _is_pillar_wall(ln["a"], ln["b"], geom, f_sec.room_id):
                ln["f_mid"] = f_theme.pillar_tex
            else:
                ln["f_mid"] = f_wall
        return

    # 2-sided linedef
    b_sec = geom.sectors[ln["b_sec"]]
    b_theme = get_theme(geom.cell_theme.get(ln["b_sec"], "techbase"))

    if ln["kind"] in ("door", "secret_door"):
        d_info = geom.doors[ln["b_sec"]]
        ln["f_upper"] = d_info.tex
        ln["b_upper"] = d_info.tex
        if b_sec.floor_h > f_sec.floor_h:
            ln["f_lower"] = f_theme.step_tex
        elif f_sec.floor_h > b_sec.floor_h:
            ln["b_lower"] = b_theme.step_tex
        return

    if ln["kind"] == "trap_door":
        t_info = geom.trap_doors.get(ln["b_sec"]) or geom.trap_doors.get(ln["f_sec"])
        wall_tex = t_info.wall_tex if t_info else f_wall
        ln["f_upper"] = wall_tex
        ln["b_upper"] = wall_tex
        return

    if ln["kind"] == "lowering_wall":
        t_info = geom.trap_doors.get(ln["b_sec"]) or geom.trap_doors.get(ln["f_sec"])
        wall_tex = t_info.wall_tex if t_info else f_wall
        ln["f_lower"] = wall_tex
        ln["b_lower"] = wall_tex
        both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)
        if not both_sky:
            if f_sec.ceil_h > b_sec.ceil_h:
                ln["f_upper"] = wall_tex
            elif b_sec.ceil_h > f_sec.ceil_h:
                ln["b_upper"] = wall_tex
        return

    if ln["kind"] == "remote_door":
        rs_info = geom.remote_doors.get(ln["b_sec"]) or geom.remote_doors.get(ln["f_sec"])
        wall_tex = rs_info.wall_tex if rs_info else f_wall
        ln["f_upper"] = wall_tex
        ln["b_upper"] = wall_tex
        return

    if ln["kind"] == "lift":
        # ALWAYS assign lift texture on BOTH front and back lower faces so moving lift never HOMs!
        ln["f_lower"] = b_theme.lift_tex
        ln["b_lower"] = b_theme.lift_tex
        both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)
        if not both_sky:
            if f_sec.ceil_h > b_sec.ceil_h:
                ln["f_upper"] = f_theme.trim_upper
            elif b_sec.ceil_h > f_sec.ceil_h:
                ln["b_upper"] = b_theme.trim_upper
        return

    if ln["kind"] == "bar":
        bar_t = b_theme.bar_tex if ln["b_sec"] in geom.bars else f_theme.bar_tex
        ln["f_lower"] = bar_t
        ln["b_lower"] = bar_t
        both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)
        if not both_sky:
            if f_sec.ceil_h > b_sec.ceil_h:
                ln["f_upper"] = f_theme.trim_upper
            elif b_sec.ceil_h > f_sec.ceil_h:
                ln["b_upper"] = b_theme.trim_upper
        return

    if ln["kind"] == "bridge":
        br_t = b_theme.step_tex if ln["b_sec"] in geom.bridges else f_theme.step_tex
        ln["f_lower"] = br_t
        ln["b_lower"] = br_t
        both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)
        if not both_sky:
            if f_sec.ceil_h > b_sec.ceil_h:
                ln["f_upper"] = f_theme.trim_upper
            elif b_sec.ceil_h > f_sec.ceil_h:
                ln["b_upper"] = b_theme.trim_upper
        return

    if ln["kind"] == "crusher":
        cr_t = b_theme.support_tex if ln["b_sec"] in geom.crushers else f_theme.support_tex
        ln["f_upper"] = cr_t
        ln["b_upper"] = cr_t
        if b_sec.floor_h > f_sec.floor_h:
            ln["f_lower"] = f_theme.step_tex
        elif f_sec.floor_h > b_sec.floor_h:
            ln["b_lower"] = b_theme.step_tex
        return

    # Exit sign header lintel
    if ln["is_exit_sign"]:
        if f_sec.ceil_h > b_sec.ceil_h:
            ln["f_upper"] = EXIT_SIGN_TEX
        elif b_sec.ceil_h > f_sec.ceil_h:
            ln["b_upper"] = EXIT_SIGN_TEX
        if b_sec.floor_h > f_sec.floor_h:
            ln["f_lower"] = f_theme.step_tex
        elif f_sec.floor_h > b_sec.floor_h:
            ln["b_lower"] = b_theme.step_tex
        return

    # Standard height/ceiling step textures (respecting sky-to-sky rule!)
    if ln["kind"] == "window_translucent":
        ln["f_mid"] = "COMPBLUE"
        ln["b_mid"] = "COMPBLUE"
    elif ln["kind"] == "monster_cage":
        ln["f_mid"] = "MIDBARS3"
        ln["b_mid"] = "MIDBARS3"
    both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)

    if b_sec.floor_h > f_sec.floor_h:
        ln["f_lower"] = _step_texture_for(f_sec.role, b_sec.role, f_theme, b_theme)
    elif f_sec.floor_h > b_sec.floor_h:
        ln["b_lower"] = _step_texture_for(b_sec.role, f_sec.role, b_theme, f_theme)

    if not both_sky:
        if f_sec.ceil_h > b_sec.ceil_h:
            ln["f_upper"] = _upper_texture_for(f_sec, b_sec, f_theme)
        elif b_sec.ceil_h > f_sec.ceil_h:
            ln["b_upper"] = _upper_texture_for(b_sec, f_sec, b_theme)


def _step_texture_for(lower_role: str, higher_role: str, lower_theme, higher_theme=None) -> str:
    if higher_role == "console" and higher_theme is not None:
        return higher_theme.console_tex
    if higher_role in ("stair", "pedestal", "exit", "teleporter"):
        return lower_theme.step_tex
    if lower_role == "hazard":
        return lower_theme.trim_lower
    return lower_theme.trim_lower


def _upper_texture_for(high_sec, low_sec, theme) -> str:
    if low_sec.role == "exit":
        return EXIT_SIGN_TEX
    if low_sec.role == "light":
        return theme.trim_upper
    return theme.trim_upper


def _is_pillar_wall(a: tuple[int, int], b: tuple[int, int], geom: BuiltGeometry, room_id: int) -> bool:
    pset = geom.pillar_cells.get(room_id)
    if not pset:
        return False
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    if dx == 0 and dy > 0:
        left_cell = (a[0] - 1, a[1])
    elif dx == 0 and dy < 0:
        left_cell = (a[0], b[1])
    elif dy == 0 and dx > 0:
        left_cell = (a[0], a[1])
    elif dy == 0 and dx < 0:
        left_cell = (b[0], a[1] - 1)
    else:
        return False
    return left_cell in pset


def _merge_attr_key(ln: dict) -> tuple:
    return (
        ln["f_sec"],
        ln["b_sec"],
        ln["flags"],
        ln["special"],
        ln["tag"],
        ln["kind"],
        ln["f_upper"],
        ln["f_lower"],
        ln["f_mid"],
        ln["b_upper"],
        ln["b_lower"],
        ln["b_mid"],
        ln["is_exit_switch"],
        ln["is_bar_switch"],
        ln["is_bridge_switch"],
        ln["is_remote_switch"],
    )


def _merge_collinear(lines: list[dict]) -> list[dict]:
    """Merge consecutive collinear linedefs ONLY when shared vertex has degree == 2."""
    changed = True
    while changed:
        changed = False
        vertex_incident: dict[tuple[int, int], list[int]] = defaultdict(list)
        for i, ln in enumerate(lines):
            vertex_incident[ln["a"]].append(i)
            vertex_incident[ln["b"]].append(i)

        removed: set[int] = set()
        for v, inc in vertex_incident.items():
            if len(inc) != 2:
                continue
            i1, i2 = inc
            if i1 in removed or i2 in removed or i1 == i2:
                continue
            l1, l2 = lines[i1], lines[i2]
            if l1["b"] == v and l2["a"] == v:
                first, second = l1, l2
                keep_i, drop_i = i1, i2
            elif l2["b"] == v and l1["a"] == v:
                first, second = l2, l1
                keep_i, drop_i = i2, i1
            else:
                continue
            if (
                first["is_exit_switch"]
                or second["is_exit_switch"]
                or first["is_bar_switch"]
                or second["is_bar_switch"]
                or first["is_bridge_switch"]
                or second["is_bridge_switch"]
                or first["is_remote_switch"]
                or second["is_remote_switch"]
            ):
                continue
            if _merge_attr_key(first) != _merge_attr_key(second):
                continue
            if not _is_collinear_same_dir(first["a"], v, second["b"]):
                continue
            lines[keep_i] = {**first, "b": second["b"]}
            removed.add(drop_i)
            changed = True

        if removed:
            lines = [ln for i, ln in enumerate(lines) if i not in removed]
    return lines


def _smooth_wall_offsets(
    vertices: list[Vertex],
    sidedefs: list[Sidedef],
    linedefs: list[Linedef],
) -> None:
    """Propagate x_offset smoothly across consecutive 1-sided walls sharing texture & vertex."""
    outgoing: dict[int, list[int]] = defaultdict(list)
    incoming: dict[int, list[int]] = defaultdict(list)
    for i, ld in enumerate(linedefs):
        if ld.back_side < 0 and ld.kind == "wall":
            outgoing[ld.v1].append(i)
            incoming[ld.v2].append(i)

    visited: set[int] = set()
    for i, ld in enumerate(linedefs):
        if i in visited or ld.back_side >= 0 or ld.kind != "wall":
            continue
        # Walk backward to chain start if simple chain
        cur = i
        seen_back = {cur}
        while len(incoming[linedefs[cur].v1]) == 1 and len(outgoing[linedefs[cur].v1]) == 1:
            prev_i = incoming[linedefs[cur].v1][0]
            if prev_i in seen_back or prev_i in visited:
                break
            if sidedefs[linedefs[prev_i].front_side].middle_tex != sidedefs[linedefs[cur].front_side].middle_tex:
                break
            cur = prev_i
            seen_back.add(cur)

        # Walk forward setting running x_offset
        offset = 0
        while cur not in visited:
            visited.add(cur)
            sd = sidedefs[linedefs[cur].front_side]
            sd.x_offset = offset % 256
            offset += _edge_length(vertices[linedefs[cur].v1], vertices[linedefs[cur].v2])
            v_end = linedefs[cur].v2
            if len(outgoing[v_end]) != 1 or len(incoming[v_end]) != 1:
                break
            nxt = outgoing[v_end][0]
            if nxt in visited:
                break
            if sidedefs[linedefs[nxt].front_side].middle_tex != sd.middle_tex:
                break
            cur = nxt


def _hom_prevention_pass(
    geom: BuiltGeometry,
    sidedefs: list[Sidedef],
    linedefs: list[Linedef],
) -> None:
    """Guarantee zero missing textures (Hall of Mirrors) and valid sky-to-sky transitions."""
    for ld in linedefs:
        fs = sidedefs[ld.front_side]
        f_sec = geom.sectors[fs.sector_id]
        f_theme = get_theme(geom.cell_theme.get(fs.sector_id, "techbase"))

        if ld.back_side < 0:
            if not fs.middle_tex or fs.middle_tex == "-":
                fs.middle_tex = f_theme.wall_primary[0]
            continue

        bs = sidedefs[ld.back_side]
        b_sec = geom.sectors[bs.sector_id]
        b_theme = get_theme(geom.cell_theme.get(bs.sector_id, "techbase"))

        both_sky = (f_sec.ceil_tex == SKY_FLAT and b_sec.ceil_tex == SKY_FLAT)
        if both_sky:
            fs.upper_tex = "-"
            bs.upper_tex = "-"
        else:
            if f_sec.ceil_h > b_sec.ceil_h and (not fs.upper_tex or fs.upper_tex == "-"):
                fs.upper_tex = f_theme.trim_upper
            if b_sec.ceil_h > f_sec.ceil_h and (not bs.upper_tex or bs.upper_tex == "-"):
                bs.upper_tex = b_theme.trim_upper

        if b_sec.floor_h > f_sec.floor_h and (not fs.lower_tex or fs.lower_tex == "-"):
            fs.lower_tex = f_theme.step_tex
        if f_sec.floor_h > b_sec.floor_h and (not bs.lower_tex or bs.lower_tex == "-"):
            bs.lower_tex = b_theme.step_tex
