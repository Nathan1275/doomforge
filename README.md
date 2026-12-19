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
You can also auto-detect installed ports & IWADs and launch straight from the **Play / Launch** tab inside the GUI.

---

## GUI Overview

- **Header Bar**: Pick from 6 curated presets (`Classic E1`, `Hell on Earth`, `Fast Skirmish`, `Sprawling Citadel`, `Slaughter Arena`, `Architecture Tour`), save/load portable JSON presets (with embedded custom themes, prefabs, campaign plans, and per-map room/corridor overrides), enter or randomize seeds, **Re-roll Unpinned**, open **Themes**, **Prefabs**, and **Campaign**, **Generate**, **Export WAD**, and **Play**.
- **General Tab**: Game (`doom2` / `doom1`), episode, map count (up to 32 / 9), WAD title, **Open Campaign Builder…**, size (`tiny`–`huge`), theme (`techbase`, `industrial`, `fortress`, `hell`, `mixed`, plus custom themes), layout style (`dungeon`, `tech_complex`, `arena_hub`, `labyrinth`, `open_courtyard`), loop factor, corridor width (`64`/`128`/`192`).
- **Architecture Tab**: Room detail, verticality, door frequency, lighting mood, decoration density, architectural toggles (sky courtyards, hazard pits, lookout windows, pillars, 45° octagons, outdoor sky battlements/parapets, L/T-shaped room cutouts, dynamic sector lighting, smart sound-blocking `ML_SOUNDBLOCK` & `MTF_AMBUSH` ambush staging), and **Interactive Mechanics & Setpieces** toggles (corridor lifts/elevators, teleporter pairs, key-pickup & room-entry ambush trap closets, switch-operated security bars, switch-raised hazard bridges `S1 20`, corridor crushing ceiling traps `WR 73`, boss arena finale setpieces, and setpiece rooms: tiered arenas, spiral towers, overlook halls, hazard bridges, and control rooms/sanctums).
- **Combat Tab**: Key locks (`0–3`), secret rooms (`0–5`), monster density (`none`–`slaughter`), roster tier, ammo/health balance, barrels, Co-op/DM starts, progressive multi-map difficulty, Cyberdemon/Spider toggle.
- **Launch Tab**: Auto-detected source port & IWAD paths, skill (`1–5`), warp map selector, saved preferences.
- **Room & Corridor Inspector (Right Dock)**:
  - Click any **room** (2D or Iso 3D) to edit its label, archetype/setpiece (including `overlook_hall` and `boss_arena`), theme, stamped **Prefab**, floor height, ceiling delta, lighting, monster scale (`0.0x–2.5x`), and feature flags (`Outdoor Sky`, `Pillars`, `Octagon`). Toggle **Pin Room** to freeze favorite rooms while clicking **Re-roll Unpinned**.
  - Click any **corridor** (2D or Iso 3D, or right-click for quick actions) to edit **Door Mode** (`auto`, `open`, `door`, `double_door`), **Key Lock** (`auto`, `none`, `blue`, `yellow`, `red`), **Elevation Mech** (`auto`, `force_lift`, `force_stairs`), and **Security Bar** (`auto`, `force_bar`, `no_bar`) with automatic BFS solvability protection.
- **Campaign / Megawad Builder**: Click **Campaign** to configure progression arcs (`Classic Escalation`, `Hellish Descent`, `Episodic Techbase`, `Slaughter Gauntlet`, `Uniform`), per-map titles, skies (`SKY1`–`SKY3`), universal music tracks, par times, intermission text, and finale text. Exports universal `UMAPINFO` (Rev 2.2) + `MAPINFO` lumps verified by the built-in validator.
- **Prefab / Setpiece Library**: Click **Prefabs** to browse 5 built-in prefabs (`uac_command_center`, `crimson_colosseum`, `toxic_reactor`, `obsidian_sanctum`, `sky_watchtower`), build custom reusable rooms with 6 interior feature stamps (`raised_platform`, `sunken_pit`, `pillar_ring`, `light_strip`, `console_cluster`, `sky_atrium`), capture the selected room as a prefab, stamp onto rooms, or toggle auto-stamping into future seeds (`~/.config/doomforge/custom_prefabs.json`, plus portable embedding inside JSON presets).
- **Custom Theme Editor**: Click **Themes** to clone/edit themes using verified universal Doom I & II textures and flats, pick map preview swatch colors, preview live, and persist to `~/.config/doomforge/custom_themes.json` (plus portable embedding inside JSON presets).
- **Playability Diagnostics & Auto-Fix**: Click **Diagnostics…** in the viewport toolbar (or check the live **Grade `A`–`D`** badge) to inspect overall ammo ratio, healing per 1k HP, combat density, max sightline, per-zone balance tables, combat hotspots & chokepoints with click-to-jump navigation, balance alerts, and one-click **Auto-Fix Balance**.
- **Batch Seed Browser**: Click **Seeds…** to roll 6 / 8 / 12 candidate seeds in the background, ranked by validation status, playability grade/score, and mechanics count, with a live 2D mini-preview canvas and instant click-to-load.
- **Interactive Viewport**: Switch between **2D** blueprint and rotatable cutaway **Iso 3D** sector elevation view (`⟲` / `⟳`, `Cutaway`), step backward/forward with **Undo / Redo** (`↶` / `↷`, `Ctrl+Z` / `Ctrl+Y`), smooth zoom (scroll wheel), drag-pan, click-to-select rooms/corridors, multi-map switcher, layer toggles (`Sectors`, `Doors`, `Monsters`, `Items`, `Secrets`, `Mechanics`, `Flow`, `Grid`, `BSP`), **Heatmap** selector (`Off`, `Combat`, `Resources` in both 2D and Iso 3D), **Sightlines** & **Chokepoints** overlays, `Inspector` toggle, `Fit`, `PNG` (2D or Iso 3D export), **Sheet** (1920×1080 combined 2D + Iso 3D + Diagnostics poster PNG), dedicated hover/selection readout strip, corner overlay legend, and live `VALIDATED` status badge.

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
