# DoomForge

**DoomForge** is a procedural **Doom I & Doom II** WAD map generator with a dark, Doom-inspired desktop GUI, CLI batch mode, built-in pure-Python **BSP / BLOCKMAP / REJECT** node builder, and strict binary WAD validator.

Zero third-party runtime dependencies are required (Python 3.10+ stdlib + Tkinter; optional Pillow for PNG map preview export).

---

## Quick Start

### Launch the GUI
```bash
python3 main.py
```

### Generate via CLI
```bash
# Single Doom II techbase map with validation
python3 main.py --cli --game doom2 --size medium --theme techbase --keys 3 --secrets 2 --seed 42 --output my_map.wad --validate

# 4-map Doom I episode with progressive mixed themes
python3 main.py --cli --game doom1 --episode 1 --maps 4 --size small --theme mixed --keys 2 --seed 101 --output my_ep1.wad --validate

# Load one of the built-in presets
python3 main.py --cli --preset "Hell on Earth" --seed 666 --output hell.wad --validate
```

---

## Playing Generated WADs

DoomForge compiles complete BSP trees, subsectors, segs, `BLOCKMAP`, and `REJECT` lumps internally, so generated `.wad` files work directly in:
- **GZDoom**
- **DSDA-Doom / PrBoom+**
- **Woof / Crispy Doom / Chocolate Doom**
- **Freedoom 1 & Freedoom 2**

Example launch commands:
```bash
gzdoom -iwad doom2.wad -file my_map.wad -warp 1 -skill 3
dsda-doom -iwad freedoom2.wad -file my_map.wad -warp 1 -skill 3
dsda-doom -iwad freedoom1.wad -file my_ep1.wad -warp 1 1 -skill 3
```
You can also auto-detect installed ports & IWADs and launch straight from the **Play** tab inside the GUI.

---

## Key Features (Macro Blueprints, Organic Layout & Progression)

- **9 Macro Layout Styles & Handcrafted Blueprints**: Beyond `tech_complex`, `dungeon`, `arena_hub`, `labyrinth`, and `open_courtyard`, 4 classic Doom-inspired macro blueprints create dramatic scale contrast and architectural identity:
  - **`grand_courtyard`** (*Grand Courtyard*): Monumental colonnaded sky **Grand Plaza** with a freestanding enterable central pavilion, 3 parallel south entry rooms, a compact 2×2 subdivided block, and a north watchtower/bastion wing.
  - **`concentric_citadel`** (*Concentric Citadel*): Giant octagonal **Concentric Ring** arena with 4 cardinal causeways and central dais, a **bilaterally symmetrical twin-loop shrine wing**, and a flanking colonnaded **Causeway Nave**.
  - **`cross_bridge_fortress`** (*Cross-Bridge Keep*): Massive sunken **Cross-Bridge Hall** spanned by raised intersecting N–S & E–W bridges, twin horseshoe arms converging into a pillared basilica nave, a 4-corner **Watchtower Court**, unobstructed 45° Y-fork galleries, and an optional detached teleport satellite wing.
  - **`dense_compound`**: BSP-subdivided multi-room building blocks with 1-cell shared partition walls, a focal bastion/nave/watchtower, an exterior diagonal bastion wing, and an optional detached teleport-linked satellite wing.
- **6 New Monumental Room Archetypes**: `grand_plaza`, `concentric_ring`, `cross_bridge_hall`, `watchtower_court` (4 climbed `+32u` corner sniper towers), `flared_bastion` (45° trapezoidal prow), and `causeway_nave` — usable both in macro layouts and via explicit **Room Inspector** overrides.
- **45° Diagonal Corridors & Bidirectional Teleport Satellite Wings**: Offset wings connect via crisp stepped-chamfer 45° **Diagonal Passages** with continuous exterior flank triangles and solid 1-cell wall isolation. When `include_teleporters` is enabled on `medium+` `cross_bridge_fortress`/`dense_compound` maps, detached multi-room satellite wings link seamlessly via guaranteed bidirectional WR teleporter pads (never key-locked or soft-locking; falls back to walkable wings when disabled).
- **Organic Interlocking Wing Architecture**: Rooms cluster into cohesive human-authored wings joined by wide direct shared-wall **archways**, framed **thresholds**, and compact **foyers** (`Arch` vs `Hall` counts tracked live), with intentional longer wing connectors for lifts, crushers, and dramatic transitions.
- **Varied Silhouettes & Wall Articulation**: 5 portal-safe room cutouts (`bevel_diag`, `l_shape`, `t_shape`, `z_shape`, `cross`) plus deeper 45° octagons, inward wall pilasters, overhead ceiling cross-beams (`beam` sectors), contrasting floor runners, 45° chamfered corridor bends, and 1-cell lookout windows.
- **Exact 2D & Iso 3D Rendering**: Top-down blueprint canvas, PNG export, and 1920×1080 Map Sheet poster all render exact sector polygons directly from compiled map geometry (`md.iso_polys`).
- **Intentional Enemy & Item Progression**: Continuous `[0.0–1.0]` room progression drives a structured weapon ladder with immediate nearby matching ammo (Romero rule), strictly progress-gated Rocket & Cell ammo, progress-scaled secret rewards, authored `encounter_style` monster squads with role-based spatial staging, BFS incoming-portal facing, and clustered explosive barrels.

- **Classic Doom Campaign Mechanics & Secret Exits**: Supports secret exit switches (`S1 51`) leading to bonus secret maps (**`MAP31` / `MAP32`** in Doom II, **`E*M9`** in Doom I) wired automatically via `nextsecret`/`secretnext` in `UMAPINFO`/`MAPINFO`, lowering monster-closet walls (`W1 38`), and remote switch-unlocked bonus vaults (`S1 103`). Phase 9 macro layouts are woven into all campaign progression arcs, and `Start` rooms are kept out of detached teleport satellite wings.
- **Organic & Vertical Architecture**: Adds **`cavern`** (eroded natural caves with rock outcrops), **`rotunda`** (curved 4-step arc staircase + crescent gallery + sky oculus), and **`balcony_court`** (wrap-around `+48u` sniper balcony + flanking ramps), plus 1-cell `light_halo` skylight gradient rings.
- **Interactive Blueprint Editing & Curved Teleport Arcs**: Viewport **Edit** toolbar (`Select`, `Move`, `+ Room`, `Link`, `Reset Edits`) supports dragging rooms snapped to a 64u grid (with live yellow dashed ghost preview), placing custom rooms, deleting non-protected rooms, toggling corridor links, and rendering curved dashed quadratic Bézier teleporter arcs (`TP WING` / dashed `SATELLITE WING` hull), gold `remote_switch_links`, and violet `SEC EXIT` badges.
- **Custom PWAD Texture Packs & Multiplayer Modes**: Import `TEXTURE1`/`TEXTURE2`, `PNAMES`, and 4096-byte flats straight from any external PWAD/IWAD inside the **Theme Editor** (with one-click **Auto-Fill from Pack**; external assets remain isolated from universal Freedoom IWAD checks). Supports **`singleplayer`**, **`coop`** (guaranteed 4P starts, `MTF_MULTIPLAYER` gear & reinforcements), and **`deathmatch`** (8–12 spaced spawns, fast loops, DM weapon/supply roster, DM-aware grading).
- **Full Blueprint Studio Editing**: Interactive **Resize** mode (SE corner drag handle, `8..30` cells snapped to 64u), **Thing Brush** mode (click to place, drag custom Things, right-click **Delete Thing**), and room **Copy / Paste** (`Ctrl+C` / `Ctrl+V`, Room Inspector buttons, context menu).
- **Self-Contained Megawad Packaging**: Pure-Python procedural `TITLEPIC` (320×200), `INTERPIC` (320×200), transparent `CWILVxx`/`WILVxy` level-name patches, looping 16-bar dark Phrygian/D-minor SMF Type 0 MIDI music tracks, and automatic embedding of used external PWAD textures, patches, and flats (`PNAMES`/`TEXTURE1`/`PP_START`..`PP_END`/`FF_START`..`F_END`) merged cleanly with the base IWAD.
- **First-Person 3D Preview (`FPS`)**: Built-in pure-Python 2.5D multi-tier portal raycaster with `WASD`/Arrow movement, `Q`/`E` turning, left-drag mouselook, mousewheel step, corner minimap radar with FOV cone, **FPS Here** room jump, and PNG export.
- **Opt-In Boom / MBF21 Format Mode**: Choose `vanilla` (default, byte-identical), `boom` (`-complevel 9`), or `mbf21` (`-complevel 21`) to unlock `253` scrolling conveyors, `242` deep water, `260` translucent tinted windows, `208` silent teleporters, and enclosed off-map voodoo-doll scripted arena encounters.
- **Strict `16u`-Radius Walkability Verifier**: Binary BSP point-to-sector BFS reachability checker (`verify_walkability()` / `--verify-walkability` / **Verify Walkability** button) verifying `>=12u` clearance, `<=24u` steps, `>=56u` headroom, and dynamic keys/switches/doors/lifts/bars/bridges/teleporters from the real Player 1 Start (last `Thing 1`).
- **Real Doom-Textured FPS Preview & Play-Test From Here**: Upgrades the `FPS` raycaster to read `PLAYPAL`, `COLORMAP`, `PNAMES`, `TEXTURE1/2`, 64×64 flats, skies, and billboard sprites directly from your selected IWAD (`T` toggles textured vs flat mode, with UDMF `light_color` tinting and automatic flat fallback). **Play-Test From Here** (Play tab, Room Inspector, or right-click canvas) writes a temporary WAD relocating Player 1 to the camera/room with a progression-scaled starter kit while preserving voodoo dolls.
- **Procedural Skies, Branding, DeHackEd & 4-Style Adaptive MIDI**: Opt-in seamless 256×128 procedural skies (`RSKY1..3` for Doom II, `SKY1..3` for Doom I), `M_DOOM` logo, `CREDIT` screen, universal `DEHACKED` `[STRINGS]` map names/story text, and 4-style adaptive SMF Type 0 MIDI (`industrial`, `ambient`, `orchestral`, `thrash`).
- **Opt-In UDMF / GZDoom Format (`--format udmf`)**: Emits ZDoom UDMF 1.1 `TEXTMAP`/`ENDMAP` (`namespace = "zdoom"`) with room-over-room action `160` **3D Floors/Bridges**, action `181` **`Plane_Align` Slopes**, sector `lightcolor`/`fadecolor`, UDMF validation & walkability checking, and the `"GZDoom UDMF Sanctuary"` preset.
- **Gameplay Mutators & Multi-Wave Voodoo Arenas**: 6 gameplay mutators (`standard`, `pistol_start`, `tyson`, `speedrun`, `survival`, `slaughter`; `"Tyson Brawl"` preset) plus **2-wave** Boom/MBF21 timed voodoo-doll ambush tracks emitting distinct `W1 38` trigger tags.
- **External WAD Inspector & Modular Architecture**: Open and inspect any binary PWAD/IWAD or UDMF map (`File ▾ → Open External WAD…` / `Ctrl+O` / `--inspect`) with sector polygon tracing and diagnostic room synthesis, powered by modular [`doomforge/geom/`](file:///home/antigravity/doomforge/doomforge/geom/) and [`doomforge/ui/`](file:///home/antigravity/doomforge/doomforge/ui/) subpackages with 100% backwards-compatible re-exports.
- **Hub Quest Layouts, One-Way Dropoffs & Multi-Switch Vaults**: Adds the **10th** macro layout **`hub_quest`** (*"Hub Quest Citadel"* preset) with an Entry Gatehouse, radiating West/East Zone-0 Blue/Yellow key wings with Return Galleries, and a locked North Sanctum finale; opt-in **One-Way Dropoff Loop Shortcuts** (`include_oneway_shortcuts`, strictly `>=32u`–`48u` drops with `DROP` arrows); and **Multi-Switch Sequence Lock Vaults** (`include_multi_switches`, 2–3 nested `S1 103` shutters numbered `1/2`, `2/2` on the map and sheet).
- **Deep UDMF 3D Rendering, Dynamic Point Lights & Multi-Story Overpasses**: Upgrades Iso 3D and Textured FPS views to draw **3D floor/overpass prisms**, support struts, floating slabs, and additive RGB glow orbs. UDMF maps emit up to 24 **Dynamic Point Lights** (`9800`–`9802`, `include_udmf_dynamic_lights=True`) and **True Multi-Story Overpass Rooms** (`include_udmf_overpasses=True`), preserved cleanly on reload.
- **External WAD Remixing & Release Packager**: Remix any binary or UDMF PWAD/IWAD into a lean target-map PWAD (`File ▾ → Remix Loaded WAD…` / `--remix-out`) with mutators, procedural skies, graphics, DeHackEd, and adaptive MIDI. Export standard `idgames` `.txt` release sheets (`--export-txt`), live `dsda-doom` engine screenshots (`--capture-engine-shots`), and self-contained dark HTML5 showcase pages with embedded base64 PNGs (`--export-showcase`).
- **Visual 8×8 Prefab Grid Painter, Campaign Filmstrip & Doom FPS HUD**: Paint custom room layouts directly in an interactive **8×8 Grid Painter** inside the Prefab Library (`floor`, `pillar`, `raised`, `sunken`, `light`, `console`, 4-Way Symmetry, custom Things via **Thing Brush**). Multi-map campaigns automatically display a bottom **Campaign Filmstrip** card bar (auto-hidden on single-map WADs). Textured FPS now caches projected lines (`_fps_line_cache`) and includes a toggleable 2-row Doom HUD status bar (`H` key), `Space` door/bar toggle, and `N` fly/noclip walkthrough mode.
- **Living Architecture, Cages, Framing & Vignettes**: Optional Romero-style key door framing (`DOORBLU2`/`DOORYEL2`/`DOORRED2` flanking beacon torches `44`/`35`/`46`), windowed `MIDBARS3` monster cages, recessed `COMPSTA2`/`COMPUTE1` wall consoles, animated liquid cascades (`SFALL1`/`BFALL1`/`WFALL1`), flickering corridor lights, and environmental storytelling vignettes (`15` Dead Player, `24` Blood Pool, `10` Bloody Mess + warning pickup). Showcased in the **`"Romero's Sanctuary"`** preset.
- **Classic Replayability, UV-Max Verifier & Share Codes**: Vanilla-compatible sound-tunnel teleport ambush waves (`8u` top sound slit + `W1 38` lowering barrier + `WR 97` teleport line + `Thing 14`), **UV-Max 100% kills & 100% secrets** reachability auditing in `verify_walkability()`, compact deterministic **`DF1-...` Share Codes** (`encode_share_code` / `decode_share_code` — byte-identical round-trip), and a viewport **Skill Tier Filter** (`All` / `Easy` / `Med` / `Hard`).
- **UDMF Swimmable 3D Water Pools, `ZMAPINFO`, Megawad Combiner & Gothic MIDI WAV Preview**: UDMF maps now stamp translucent swimmable 3D liquid basins (action `160`, `floor_type=2`, `alpha=160`) with walkable rim steps and automatically emit `ZMAPINFO`. Merge multiple PWADs into a single multi-map megawad via `combine_wads()` (`File ▾ → Combine WADs into Megawad…` or `--combine`). Adds the `"gothic"` baroque organ/harpsichord MIDI style and a pure-Python PCM synthesizer (`render_midi_preview_wav()`) wired to **Preview MIDI** in the Campaign Editor.
- **Parallel Batch Seed Browser**: Multi-core `ProcessPoolExecutor` seed evaluation in `evaluate_seed_candidates()` with automatic sequential fallback for deterministic ranking across seeds.

---

## GUI Overview

- **Clean Header Bar**: Divided controls for **Preset** (`Classic E1`, `Hell on Earth`, `Fast Skirmish`, `Sprawling Citadel`, `Slaughter Arena`, `Architecture Tour`, `Grand Courtyard`, `Citadel Ring`, `Cross-Bridge Keep`, `Deathmatch Arena`, `Co-op Assault`, `Boom Sci-Fi Complex`, `MBF21 Citadel`, `GZDoom UDMF Sanctuary`, `Tyson Brawl`, `Hub Quest Citadel`, `Romero's Sanctuary`), **Seed** / **Rand** / **Re-roll**, **Studio ▾** (`Theme Editor…`, `Prefab Library…`, `Campaign Builder…`, `Batch Seed Browser…`, `Playability Diagnostics…`), **File ▾** (`Open External WAD…` / `Ctrl+O`, `Remix Loaded WAD…`, `Combine WADs into Megawad…`, `Copy Share Code`, `Load Share Code…`, `Export idgames .txt…`, `Export HTML Showcase…`, `Save/Load Preset…`, `Export WAD…`, `Export 2D/3D PNG…`, `Export Map Sheet…`), **?** shortcuts dialog, and primary CTAs (**Generate**, **Export WAD**, **Play**). Every control across the studio and dialogs includes a dark **hover tooltip** explaining what it does.
- **5 Card-Based Tabs (`World`, `Arch`, `Mech`, `Combat`, `Play`)**:
  - **World**: Game (`doom2` / `doom1`), episode, map count, WAD title, **Campaign Builder…** (with **Include Secret Maps**, **Bundle Title/Level Graphics**, **Bundle Procedural Skies**, **Bundle DeHackEd Map Names**, **Bundle Adaptive MIDI Music**, and **Preview MIDI**), map size (`tiny`–`huge`), theme (`Edit…` shortcut), layout style (all 10 styles including `hub_quest`), passage width, loop factor, **Batch Seed Browser…**, and Save/Load presets.
  - **Arch**: Room detail, verticality, door frequency, lighting mood, decorations, shaped rooms (`bevel`/`L`/`T`/`Z`/`cross`), octagons, pillars, sky courtyards, battlements/parapets, lookout windows, dynamic lighting, **Organic Caverns**, **Circular Rotundas**, **Balcony Courtyards**, **Key Door Framing & Beacon Torches**, **Windowed Monster Cages & Consoles**, **Environmental Vignettes**, and **Prefab Library…** (with 8×8 Visual Grid Painter + Thing Brush).
  - **Mech**: **Format & Boom/MBF21/UDMF** card (`vanilla`/`boom`/`mbf21`/`udmf` + conveyors, translucent windows, silent teleporters, 2-wave voodoo-doll scripts, **UDMF 3D Floors**, **UDMF Overpasses**, **UDMF Swimmable 3D Water Pools**, **UDMF Dynamic Lights**, **UDMF Slopes**, **UDMF Colored Lighting & Fog**), plus interactive Doom specials (lifts, teleporters & satellite wings, security bars, hazard bridges `S1 20`, **One-Way Dropoff Shortcuts**, **Multi-Switch Sequence Vaults**, **Remote Switch Vaults `S1 103`**, **Secret Exit Switch `S1 51`**, hazard pits, **Vanilla Teleport Ambush Waves**, ambush trap closets, **Lowering Wall Traps `W1 38`**, crushing ceilings `WR 73`, setpieces, boss arena finale) and one-click **Enable All** / **Classic Vanilla** toggles.
  - **Combat**: **Game Mode** (`singleplayer` / `coop` / `deathmatch`), **Mutator** (`standard` / `pistol_start` / `tyson` / `speedrun` / `survival` / `slaughter`), key locks (`0–3`), secret rooms (`0–5`), sound-blocking & ambush AI, progressive difficulty, monster density/tier, huge boss toggle, ammo/health balance, clustered barrels, Co-op/DM starts.
  - **Play**: Auto-detected source port & IWAD paths (passes `-complevel 9`/`21` automatically for Boom/MBF21), skill (`1–5`), warp map selector, saved preferences, **Play-Test From Camera / Room**, and **Launch Now**.
- **Streamlined 3-Row Viewport Toolbar**:
  - Row 1 & 2: Map slot switcher, **2D** / **Iso** (`⟲` / `⟳`, `Cut`) / **FPS** (`T` toggles textured/flat, `H` toggles Doom HUD status bar, `Space` toggles doors/bars, `N` toggles fly/noclip), `Fit`, **Undo / Redo** (`↶` / `↷`, `Ctrl+Z` / `Ctrl+Y`), clickable **Grade `A`–`D`** badge (opens Diagnostics), **Layers ▾** dropdown (all 11 layers + `Show All` / `Clean View`), `Insp` toggle, quick checkboxes (`Mon`, `Itm`, `Mech`, `Flow`), **Heat** (`Off`, `Combat`, `Resources`), `Sight`, `Choke`, **Skill** (`All`, `Easy`, `Med`, `Hard`), `Seeds…`, `Diag…`, `PNG`, and **Sheet** (1920×1080 poster PNG). Multi-map campaigns also auto-show a clickable **Campaign Filmstrip** at the bottom of the viewport.
  - Row 3 (**Blueprint Edit Bar**): `Select`, `Move` (64u snap + ghost rect), `Resize` (SE corner handle, `8..30` cells), `+Room`, `Link`, `Thing` (Thing Brush), and `Reset`.
- **Contextual Inspector (Right Dock)**:
  - **Empty State**: Live **Map Overview** card with **Verify Walkability** button (including UV-Max kills & secrets check), **Thing Brush** palette card, and live stats (`Rooms`, `direct / hall`, `Diag`, `SatTP`, `SecEx`, `RemSw`, `MSw`, `Drop`, `Ovp`, `DLt`, `KDF`, `Cage`, `Det`, `Vig`, `TPW`, `W3D`, enemies, weapons, grade).
  - **Room Inspector**: Click any room (2D or Iso) to edit its label, archetype/setpiece, theme, prefab stamp, floor/ceiling heights, lighting, monster scale (`0.0x–2.5x`), features, **Pin Room** lock, **FPS Here**, **Play Here**, **Copy Room** / **Paste Room**, and **Delete Room**.
  - **Passage Inspector**: Dynamically titled **Archway**, **Threshold**, **Foyer**, **Diagonal Passage**, or **Corridor** Inspector (16u click tolerance for thin 1-cell shared walls) for **Door Mode**, **Key Lock**, **Elevation Mech**, and **Security Bar** with BFS solvability protection.
- **Studio Tools**: Includes the **Campaign / Megawad Builder** (`UMAPINFO` + `MAPINFO` + automatic `ZMAPINFO` for UDMF, live bonus secret map preview, and **Preview MIDI** WAV synth), **Prefab / Setpiece Library** (5 built-in + custom reusable rooms with **8×8 Visual Grid Painter** and **Thing Brush**), **Custom Theme Editor** (universal Doom I & II assets + **Import Texture Pack (WAD)…** & **Auto-Fill from Pack**), **Playability Diagnostics & Auto-Fix Balance**, and parallel **Batch Seed Browser**.

CLI flags also include `--format {vanilla,boom,mbf21,udmf}`, `--no-boom-conveyors`, `--no-boom-translucent`, `--no-boom-silent-tp`, `--no-boom-voodoo`, `--no-udmf-3d-floors`, `--no-udmf-overpasses`, `--no-udmf-water-pools`, `--no-udmf-lights`, `--no-udmf-slopes`, `--no-udmf-colors`, `--oneway-shortcuts`, `--multi-switches`, `--key-door-framing`, `--monster-cages`, `--vignettes`, `--teleport-waves`, `--share-code CODE`, `--print-share-code`, `--combine WAD [WAD ...]`, `--mutator {standard,pistol_start,tyson,speedrun,survival,slaughter}`, `--bundle-graphics`, `--bundle-skies`, `--bundle-dehacked`, `--bundle-music`, `--inspect WAD_PATH`, `--remix-out WAD_PATH`, `--export-txt PATH`, `--export-showcase HTML_PATH`, `--capture-engine-shots`, `--map-slot SLOT`, `--verify-walkability`, `--verify-uv-max`, `--mode {singleplayer,coop,deathmatch}`, `--no-lifts`, `--no-teleporters`, `--no-traps`, `--no-switch-bars`, `--no-setpieces`, `--no-dynamic-lights`, `--no-bridges`, `--no-crushers`, `--no-parapets`, `--no-sound-blocking`, `--no-shaped-rooms`, `--no-boss-arena`, `--no-secret-exits`, `--no-walkover-traps`, `--no-remote-switches`, `--no-caverns`, `--no-rotundas`, `--no-balconies`, `--campaign`, `--campaign-arc`, `--campaign-name`, `--prefab` (repeatable), and `--sheet PNG_PATH`.


---

## Building Standalone Executables

- **Linux**: `bash scripts/build_linux.sh` → `dist/DoomForge`
- **Windows**: `scripts\build_windows.bat` → `dist\DoomForge.exe`
- **macOS**: `bash scripts/build_macos.sh` → `dist/DoomForge`
- **CI (all 3 platforms)**: `.github/workflows/build.yml`

---

## Extending DoomForge

- **New Themes**: Add a `ThemeDef` in `doomforge/themes.py` using universal Doom I & II textures/flats (verified automatically by `tests/test_wad_generation.py` when Freedoom IWADs are present).
- **New Room Archetypes / Details**: Extend `_assign_room_roles()` in `doomforge/layout.py` and stamp new geometry in `doomforge/geometry.py`.
- **New Monsters / Props**: Register DoomEd IDs in `doomforge/things_catalog.py` with `doom2_only=True` where appropriate.
- **New Presets**: Add `MapConfig` entries to `PRESETS` in `doomforge/config.py`.

---

## Running Tests

The full suite covers **56** unit and GUI smoke tests across BSP compilation, WAD generation, validation, UV-Max walkability, UDMF/Boom/MBF21 features, living architecture, share codes, megawad merging, MIDI WAV preview, prefab painting, parallel seed search, and Tkinter studio UI:

```bash
xvfb-run -a -s "-screen 0 1440x900x24" python3 -m unittest discover -s tests -v
```
