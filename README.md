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

## Key Features (Organic Layout & Progression)

- **Organic Interlocking Wing Architecture**: Rooms cluster into cohesive human-authored wings joined by wide direct shared-wall **archways**, framed **thresholds**, and compact **foyers** (`Arch` vs `Hall` counts tracked live), with intentional longer wing connectors for lifts, crushers, and dramatic transitions.
- **Varied Silhouettes & Wall Articulation**: 5 portal-safe room cutouts (`bevel_diag`, `l_shape`, `t_shape`, `z_shape`, `cross`) plus deeper 45° octagons, inward wall pilasters, overhead ceiling cross-beams (`beam` sectors), contrasting floor runners, 45° chamfered corridor bends, and 1-cell lookout windows.
- **Exact 2D & Iso 3D Rendering**: Top-down blueprint canvas, PNG export, and 1920×1080 Map Sheet poster all render exact sector polygons directly from compiled map geometry (`md.iso_polys`).
- **Intentional Enemy & Item Progression**: Continuous `[0.0–1.0]` room progression drives a structured weapon ladder with immediate nearby matching ammo (Romero rule), strictly progress-gated Rocket & Cell ammo, progress-scaled secret rewards, authored `encounter_style` monster squads with role-based spatial staging, BFS incoming-portal facing, and clustered explosive barrels.

---

## GUI Overview

- **Clean Header Bar**: Divided controls for **Preset** (`Classic E1`, `Hell on Earth`, `Fast Skirmish`, `Sprawling Citadel`, `Slaughter Arena`, `Architecture Tour`), **Seed** / **Rand** / **Re-roll**, **Studio ▾** (`Theme Editor…`, `Prefab Library…`, `Campaign Builder…`, `Batch Seed Browser…`, `Playability Diagnostics…`), **File ▾** (`Save/Load Preset…`, `Export WAD…`, `Export 2D/3D PNG…`, `Export Map Sheet…`), **?** shortcuts dialog, and primary CTAs (**Generate**, **Export WAD**, **Play**). Every control across the studio and dialogs includes a dark **hover tooltip** explaining what it does.
- **5 Card-Based Tabs (`World`, `Arch`, `Mech`, `Combat`, `Play`)**:
  - **World**: Game (`doom2` / `doom1`), episode, map count, WAD title, **Campaign Builder…**, map size (`tiny`–`huge`), theme (`Edit…` shortcut), layout style, passage width, loop factor, **Batch Seed Browser…**, and Save/Load presets.
  - **Arch**: Room detail, verticality, door frequency, lighting mood, decorations, shaped rooms (`bevel`/`L`/`T`/`Z`/`cross`), octagons, pillars, sky courtyards, battlements/parapets, lookout windows, dynamic lighting, and **Prefab Library…**.
  - **Mech**: Interactive Doom specials (lifts, teleporters, security bars, hazard bridges `S1 20`, hazard pits, ambush trap closets, crushing ceilings `WR 73`, setpieces, boss arena finale) plus one-click **Enable All** / **Classic Vanilla** toggles.
  - **Combat**: Key locks (`0–3`), secret rooms (`0–5`), sound-blocking & ambush AI, progressive difficulty, monster density/tier, huge boss toggle, ammo/health balance, clustered barrels, Co-op/DM starts.
  - **Play**: Auto-detected source port & IWAD paths, skill (`1–5`), warp map selector, saved preferences, and **Launch Now**.
- **Streamlined 2-Row Viewport Toolbar**: Map slot switcher, **2D** / **Iso 3D** (`⟲` / `⟳`, `Cut`), `Fit`, **Undo / Redo** (`↶` / `↷`, `Ctrl+Z` / `Ctrl+Y`), clickable **Grade `A`–`D`** badge (opens Diagnostics), **Layers ▾** dropdown (all 11 layers + `Show All` / `Clean View`), `Insp` toggle, quick checkboxes (`Mon`, `Itm`, `Mech`, `Flow`), **Heat** (`Off`, `Combat`, `Resources`), `Sight`, `Choke`, `Seeds…`, `Diag…`, `PNG`, and **Sheet** (1920×1080 poster PNG).
- **Contextual Inspector (Right Dock)**:
  - **Empty State**: Live **Map Overview** card showing slot, theme, rooms/secrets, direct vs. hall connection counts, enemy E/M/H totals, weapons count, shaped rooms, boss arenas, and playability grade.
  - **Room Inspector**: Click any room (2D or Iso 3D) to edit its label, archetype/setpiece, theme, prefab stamp, floor/ceiling heights, lighting, monster scale (`0.0x–2.5x`), features, and **Pin Room** lock.
  - **Passage Inspector**: Dynamically titled **Archway**, **Threshold**, **Foyer**, or **Corridor** Inspector (16u click tolerance for thin 1-cell shared walls) for **Door Mode**, **Key Lock**, **Elevation Mech**, and **Security Bar** with BFS solvability protection.
- **Studio Tools**: Includes the **Campaign / Megawad Builder** (`UMAPINFO` + `MAPINFO`), **Prefab / Setpiece Library** (5 built-in + custom reusable rooms), **Custom Theme Editor** (universal Doom I & II assets), **Playability Diagnostics & Auto-Fix Balance**, and **Batch Seed Browser**.

CLI flags also include `--no-lifts`, `--no-teleporters`, `--no-traps`, `--no-switch-bars`, `--no-setpieces`, `--no-dynamic-lights`, `--no-bridges`, `--no-crushers`, `--no-parapets`, `--no-sound-blocking`, `--no-shaped-rooms`, `--no-boss-arena`, `--campaign`, `--campaign-arc`, `--campaign-name`, `--prefab` (repeatable), and `--sheet PNG_PATH`.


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

```bash
python3 -m unittest discover -s tests -v
```
