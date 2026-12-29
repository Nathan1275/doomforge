"""Reusable dark-styled hover tooltip system and complete DoomForge tooltip registry."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

TIP_BG = "#141821"
TIP_BORDER = "#3b465c"
TIP_TITLE = "#f2b84b"
TIP_TEXT = "#edf1f7"

# key -> (title, description)
TOOLTIPS: dict[str, tuple[str, str]] = {
    # Header controls
    "preset": ("Preset", "Load a curated configuration preset (Classic E1, Hell on Earth, Grand Courtyard, Citadel Ring, etc.)."),
    "seed": ("Map Seed", "Exact integer or text seed. Same seed + settings always builds the exact same byte-identical WAD."),
    "rand_seed": ("Randomize Seed", "Pick a fresh random seed and immediately generate a new map."),
    "reroll": ("Re-roll Unpinned", "Generate a fresh layout variation while keeping all pinned rooms and your edits locked."),
    "studio_menu": ("Studio Tools", "Open Theme Editor, Prefab Library, Campaign Builder, Batch Seed Browser, or Playability Diagnostics."),
    "file_menu": ("File & Exports", "Save/Load portable JSON presets, export the WAD, export a 2D/3D PNG, or export a 1920x1080 Map Sheet poster."),
    "help_btn": ("Shortcuts & Tips", "View keyboard shortcuts, mouse navigation, and quick map-editing tips."),
    "generate": ("Generate Map", "Rebuild the current map or campaign immediately with your latest settings."),
    "export_wad": ("Export WAD", "Compile and save a playable .wad file for GZDoom, DSDA-Doom, PrBoom+, Woof, or Crispy Doom."),
    "play": ("Play in Source Port", "Save the current WAD to a temp file and launch it immediately in your configured Doom port."),
    # Tabs
    "tab_world": ("World", "Game target, map count, episode, size, visual theme, overall layout style, passage width, and loopiness."),
    "tab_arch": ("Architecture", "Room detail, elevation changes, doors, lighting mood, L/T/Z/bevel silhouettes, courtyards, windows, and lighting."),
    "tab_mech": ("Mechanics", "Interactive Doom specials: lifts, teleporters, security bars, raising bridges, ambush traps, crushers, and boss arenas."),
    "tab_combat": ("Combat", "Key locks, secret vaults, smart sound-blocking/ambush AI, monster roster, ammo, health, armor, and multiplayer starts."),
    "tab_play": ("Play / Launch", "Auto-detected Doom source ports and IWAD files, skill level, warp slot, and one-click launch."),
    # World tab
    "game": ("Target Game", "Choose Doom II (MAP01-MAP32, Super Shotgun & Doom II monsters) or Doom I (E1M1-E4M9, universal roster)."),
    "map_count": ("Map Count", "Number of sequential maps to generate in this WAD (up to 32 for Doom II, 9 for Doom I)."),
    "episode": ("Doom I Episode", "Starting episode (E1-E4) when generating Doom I maps. Disabled for Doom II."),
    "wad_title": ("WAD Title", "Display title stored in campaign UMAPINFO/MAPINFO and shown on exported Map Sheet posters."),
    "campaign_btn": ("Campaign Builder", "Configure multi-map progression arcs, per-map titles, skies, music tracks, par times, and finale text."),
    "size": ("Map Size", "Target room count per map: Tiny (7) up to Huge (36). Larger maps support more setpieces and longer fights."),
    "theme": ("Theme", "Visual texture and flat palette for walls, floors, ceilings, and liquids. 'Mixed' transitions across zones."),
    "theme_edit_btn": ("Edit Themes", "Open the Custom Theme Editor to clone or craft themes using verified universal Doom I & II textures."),
    "layout": ("Layout Style", "Macro structure: Tech Complex, Dungeon, Arena Hub, Labyrinth, Open Courtyard, Grand Courtyard, Concentric Citadel, Cross-Bridge Fortress, Dense Compound, or Hub Quest (non-linear radiating wings)."),
    "corridor_width": ("Passage Width", "Preferred width for archways, foyers, and corridors (64u tight, 128u comfortable, 192u grand)."),
    "loop_factor": ("Loop Factor", "How many extra interconnected doorways/loops are added inside each key zone to allow flanking and flow."),
    "seed_browser_btn": ("Batch Seed Browser", "Roll 6-12 candidate seeds in the background and rank them by validation, balance grade, and mechanics."),
    "save_preset_btn": ("Save Preset", "Export all current settings, custom themes, prefabs, campaign data, and room edits to a JSON file."),
    "load_preset_btn": ("Load Preset", "Load a previously saved DoomForge JSON preset file."),
    # Architecture tab
    "room_detail": ("Room Detail", "Controls wall pilasters, overhead ceiling beams, floor runners, skylights, and lookout window counts."),
    "verticality": ("Verticality", "Maximum floor height difference between rooms and wings (Flat = 0u up to High = 64u+ steps and lifts)."),
    "door_frequency": ("Door Frequency", "How often doorways between unlocked rooms get doors instead of open archways. Key/secret doors are always placed."),
    "lighting": ("Lighting Mood", "Overall indoor and outdoor brightness baseline (Bright, Balanced, Moody, or Dark)."),
    "decoration_density": ("Decorations", "Density of theme-appropriate props like lamps, tech columns, firesticks, candelabras, and trees."),
    "include_shaped_rooms": ("Shaped Rooms", "Carve portal-safe diagonal bevels, L/T/Z shapes, cruciform halls, and 45-degree diagonal passages so maps feel handcrafted."),
    "include_octagons": ("Octagonal Chambers", "Allow deep 45-degree chamfered octagonal corners on eligible halls, shrines, and arenas."),
    "include_pillars": ("Interior Pillars", "Stamp symmetrical 2x2 cover pillars inside larger rooms for combat cover and visual rhythm."),
    "include_outdoor": ("Outdoor Sky Courtyards", "Allow open-air F_SKY1 courtyards and skylights for natural lighting and scenic height contrast."),
    "include_parapets": ("Courtyard Battlements", "Line outdoor courtyard edges with alternating sky-to-sky stone battlements and parapets."),
    "include_windows": ("Lookout Windows", "Cut recessed impassable sightline windows between nearby rooms (including 1-cell shared walls)."),
    "include_dynamic_lights": ("Dynamic Lighting", "Add subtle Doom flickering, blinking, and glowing sector light specials for atmosphere."),
    "prefabs_btn": ("Prefab Library", "Browse built-in rooms, stamp custom prefabs, or capture a selected room for reuse across seeds."),
    # Mechanics tab
    "include_lifts": ("Corridor Lifts", "Place SR/WR lowering floor elevators inside longer wing-connector shafts when elevations differ."),
    "include_teleporters": ("Teleporter Pairs", "Place WR teleport pads inside the same key-lock sub-zone and enable optional bidirectional teleport-linked satellite wings."),
    "include_switch_bars": ("Security Bars", "Block selected passages with floor-to-ceiling metal bars lowered by a remote S1 switch alcove."),
    "include_bridges": ("Hazard Bridges (S1 20)", "Convert hazard pits into escapable moats with a submerged bridge raised by a nearby switch."),
    "include_hazards": ("Hazard Pits", "Add damaging nukage, lava, or blood pits with safe walkways or escape steps (always paired with a Radsuit)."),
    "include_traps": ("Ambush Trap Closets", "Attach hidden W1-triggered monster closets behind key pedestals and selected room entrances."),
    "include_crushers": ("Crushing Ceilings (WR 73)", "Install slow cyclic crushing ceiling traps with bilateral walk-over triggers inside wing corridors."),
    "include_setpieces": ("Setpiece Rooms", "Include authored landmarks: Grand Plaza, Concentric Ring, Cross-Bridge Hall, Watchtower Court, Flared Bastion, Causeway Nave, Tiered Arena, Spiral Tower, Overlook Hall, and more."),
    "include_boss_arena": ("Boss Arena Finale", "Upgrade the climax/finale into a soaring boss arena with sunken battle ring, 4 cover monoliths, and central dais."),
    "mech_enable_all": ("Enable All Mechanics", "Turn on every interactive Doom special, trap, bridge, crusher, and setpiece."),
    "mech_classic": ("Classic Vanilla", "Keep lifts, hazards, and setpieces while turning off teleporters, crushers, bars, and bridges for pure E1 feel."),
    # Combat tab
    "key_count": ("Key Locks", "Number of colored keycard/skull key barriers (0-3: Blue, Yellow, Red) partitioning the map into progression zones."),
    "secret_count": ("Secret Rooms", "Number of hidden flush-door secret vaults with progress-scaled armor, powerups, weapons, and ammo."),
    "include_sound_blocking": ("Sound Blocking & Ambush AI", "Add ML_SOUNDBLOCK on room-to-passage seams (Doom's 2-line rule) and MTF_AMBUSH on flankers/snipers."),
    "progressive_difficulty": ("Progressive Difficulty", "Gradually escalate monster density and threat across consecutive maps in multi-map WADs."),
    "monster_density": ("Monster Density", "Overall enemy count multiplier from None (walkthrough tour) up to Slaughter."),
    "monster_tier": ("Monster Tier", "Enemy power curve: Low (fodder), Balanced (ramps by progress), Heavy (mid/heavy focus), or Boss."),
    "allow_cyber_spider": ("Allow Huge Bosses", "Permit Cyberdemons and Spider Masterminds in large/boss arenas (capped so maps stay fair)."),
    "ammo_balance": ("Ammo Balance", "Scales ammo relative to Hard monster HP. Higher weapons unlock matching ammo only once acquired."),
    "health_balance": ("Health / Armor", "Scales Medikits, Stimpacks, and late-game armor/powerup pickups relative to total monster HP."),
    "include_barrels": ("Explosive Barrels", "Place small tactical clusters of barrels near edges and cover lines for splash-damage plays."),
    "include_coop_starts": ("Co-op Starts", "Add Player 2, 3, and 4 start spots beside Player 1 for cooperative multiplayer."),
    "include_dm_starts": ("Deathmatch Starts", "Scatter Deathmatch arena spawn points across non-secret rooms."),
    # Launch tab
    "port_var": ("Source Port", "Path or command for your Doom executable (e.g., gzdoom, dsda-doom, woof, crispy-doom)."),
    "iwad_var": ("IWAD File", "Path to DOOM2.WAD, DOOM.WAD, freedoom2.wad, or freedoom1.wad matching your target game."),
    "skill_var": ("Skill Level", "Doom difficulty: 1=ITYTD, 2=HNTR, 3=HMP, 4=UV, 5=Nightmare!"),
    "warp_var": ("Warp Map #", "Starting map number to warp into when launching the generated WAD."),
    "save_paths_btn": ("Save Paths", "Remember your selected source port and IWAD paths for future sessions."),
    # Viewport Toolbar
    "view_2d": ("2D Blueprint View", "Top-down exact sector map showing bevels, L/T/Z shapes, archways, doors, mechanics, and things."),
    "view_iso": ("Iso 3D Cutaway View", "Rotatable 3D elevation preview showing vertical steps, lifts, balconies, boss dais, and room heights."),
    "rot_left": ("Rotate Left", "Rotate the Iso 3D view 45 degrees counter-clockwise (also press Q)."),
    "rot_right": ("Rotate Right", "Rotate the Iso 3D view 45 degrees clockwise (also press E)."),
    "cutaway": ("Cutaway Mode", "Hide room ceilings in Iso 3D so interior pits, stairs, balconies, and beams stay clearly visible."),
    "fit": ("Fit to View", "Recenter and zoom the map so the entire layout fits comfortably inside the viewport."),
    "undo": ("Undo (Ctrl+Z)", "Step backward to the previous configuration, seed, or room/corridor edit."),
    "redo": ("Redo (Ctrl+Y)", "Reapply an undone configuration or edit."),
    "grade_badge": ("Playability Grade", "Live balance score (A-D). Click to open Playability Diagnostics & one-click Auto-Fix Balance."),
    "overlays_menu": ("Overlays Menu", "Toggle all 11 map blueprint layers including Sectors, Doors, Secrets, Grid, and BSP split planes."),
    "inspector_btn": ("Toggle Inspector", "Show or hide the right-side Room / Corridor Inspector panel."),
    "heatmap": ("Heatmap Mode", "Color rooms by Combat HP density or Resource richness (ammo + health) in both 2D and Iso 3D."),
    "layer_sectors": ("Sectors Layer", "Show filled floor geometry including bevels, cutouts, pits, archways, stairs, and skylights."),
    "layer_doors": ("Doors Layer", "Highlight normal, key-locked (blue/yellow/red), and secret doors."),
    "layer_monsters": ("Monsters Layer", "Show placed enemies colored by roster type."),
    "layer_items": ("Items Layer", "Show weapons, keys, ammo, health, armor, and powerups."),
    "layer_secrets": ("Secrets Layer", "Show hidden secret vaults and secret door markers."),
    "layer_mechanics": ("Mechanics Layer", "Draw link lines and icons for lifts, teleporters, trap closets, security bars, bridges, and crushers."),
    "layer_flow": ("Progression Flow", "Overlay numbered Start -> Switch/Key -> Exit milestones and main route path."),
    "layer_grid": ("World Grid", "Show 64-unit / 256-unit Doom world coordinate grid lines."),
    "layer_bsp": ("BSP Splits", "Overlay the compiled Binary Space Partitioning split planes used by Doom's renderer."),
    "layer_sightlines": ("Sightlines", "Highlight the longest uninterrupted sightlines across rooms and corridors."),
    "layer_chokepoints": ("Chokepoints", "Highlight narrow, locked, or high-pressure passage bottlenecks."),
    "png_btn": ("Export PNG", "Save the current 2D or Iso 3D view as a clean high-resolution PNG image."),
    "sheet_btn": ("Export Map Sheet", "Export a 1920x1080 poster combining 2D Blueprint, Iso 3D Cutaway, KPI stats, and diagnostics alerts."),
    "diag_btn": ("Playability Diagnostics", "Inspect ammo/health ratios, zone balance tables, hotspots, chokepoints, and Auto-Fix Balance."),
    # Room / Corridor Inspector
    "insp_pin": ("Pin Room", "Freeze this room's archetype, theme, height, lighting, and flags when clicking 'Re-roll Unpinned'."),
    "insp_name": ("Custom Label", "Rename this room for display on the 2D blueprint, Inspector, and diagnostics list."),
    "insp_role": ("Archetype / Setpiece", "Change this room's architectural role (only options that fit its footprint are listed)."),
    "insp_theme": ("Room Theme", "Override this single room's texture theme, or keep (Auto) to follow the map's zone progression."),
    "insp_floor": ("Floor Height", "Base floor elevation in Doom units (snapped to 16u increments, -96 to +160)."),
    "insp_ceil": ("Ceiling Delta", "Height from floor to ceiling in Doom units (128u-256u; Boss Arena >=224u, Overlook/Tower >=192u)."),
    "insp_light": ("Light Level", "Sector brightness from 80 (very dark) to 248 (fullbright)."),
    "insp_monsters": ("Monster Scale", "Multiply this room's enemy count (0.00x = empty breather room, up to 2.50x = intense fight)."),
    "insp_outdoor": ("Outdoor Sky", "Replace the ceiling with F_SKY1 sky and outdoor courtyard wall trim."),
    "insp_pillars": ("Interior Pillars", "Add symmetrical 2x2 solid cover pillars (when room shape allows)."),
    "insp_octagon": ("Octagon Chamfers", "Chamfer portal-free room corners into a deep 45-degree octagon."),
    "insp_prefab": ("Stamp Prefab", "Apply a built-in or custom room prefab's role, theme, lighting, and interior feature stamps."),
    "insp_save_pf": ("Save as Prefab", "Capture the selected room's style into the Prefab Library for reuse on future maps."),
    "insp_reroll": ("Re-roll This Room", "Randomize this room's theme/detail/archetype while preserving everything else."),
    "insp_reset": ("Reset Room", "Remove all custom overrides and unpin this room."),
    "insp_clear_all": ("Clear All Edits", "Remove every room and corridor override across the map."),
    "corr_door": ("Door Mode", "Choose Auto, Open (no door), single Door, or Double Door (both ends on long corridors)."),
    "corr_lock": ("Key Lock", "Require Blue, Yellow, or Red key. Reverts automatically with a warning if it would soft-lock."),
    "corr_lift": ("Elevation Mech", "Choose Auto, Force Lift (SR/WR elevator), or Force Stairs between connected rooms."),
    "corr_bar": ("Security Bar", "Force or suppress a switch-operated metal bar. Reverts automatically if no valid switch host exists."),
    "corr_reset": ("Reset Corridor", "Restore this passage back to automatic generator settings."),
    # Phase 10-13 controls
    "include_caverns": ("Organic Caverns", "Allow eroded, natural cave rooms with winding jagged walls and rock outcrops."),
    "include_rotundas": ("Circular Rotundas", "Allow grand pillared octagonal/circular halls with curved arc staircases, crescent galleries, and sky oculus."),
    "include_balconies": ("Balcony Courtyards", "Allow courtyards with wrap-around +48u sniper balconies and flanking twin access ramps."),
    "include_secret_exits": ("Secret Exit Switch", "Place a hidden secret exit alcove (S1 51) leading to bonus campaign maps (MAP31/32 or E*M9)."),
    "include_walkover_traps": ("Lowering Wall Traps", "Add W1 38 walkover ambush closets where a disguised wall drops flush into the floor."),
    "include_remote_switches": ("Remote Switch Vaults", "Hide bonus gear behind secret flush doors opened from a remote S1 103 wall switch elsewhere in the zone."),
    "game_mode": ("Game Mode", "Switch between Singleplayer, Co-op (guaranteed 4P starts + multiplayer gear & reinforcements), and Deathmatch Arena (8-12 spaced starts, fast loops, zero key gates)."),
    "edit_select": ("Select / Pan Mode", "Click rooms or corridors to inspect, drag background to pan the viewport."),
    "edit_move": ("Move Room Mode", "Drag any room to reposition it snapped to a 64u grid; preview shows a yellow dashed ghost outline."),
    "edit_add_room": ("Add Custom Room", "Click empty blueprint space to place a new custom room linked into the layout."),
    "edit_link": ("Toggle Corridor Link", "Click Room A then Room B to create or toggle a direct link, or click an existing corridor to remove it."),
    "edit_reset": ("Reset Blueprint Edits", "Remove all manual room moves, custom rooms, deletions, and custom corridor links for this map."),
    "insp_delete_room": ("Delete Room", "Remove this room from the blueprint (disabled on Start/Exit rooms or when 3 or fewer non-secret rooms remain)."),
    "theme_import_pack": ("Import Texture Pack (WAD)", "Read TEXTURE1/TEXTURE2, PNAMES, and 4096-byte flats from any external PWAD or IWAD without leaving DoomForge."),
    "theme_autofill_pack": ("Auto-Fill from Pack", "Populate primary walls, floors, ceilings, and trims using textures imported from the loaded texture pack."),
    # Phase 14-18 controls
    "view_fps": ("First-Person 3D View", "Switch to interactive 2.5D raycast preview with WASD/Arrows movement, Q/E turning, drag mouselook, Space door toggle, N fly/noclip, T textures, H HUD, and minimap radar."),
    "edit_resize": ("Resize Room Mode", "Drag a room's SE corner handle to resize it (8..30 cells, snapped to 64u grid)."),
    "edit_thing": ("Thing Brush Mode", "Click anywhere in a room to place the selected Thing, drag custom Things to move them, or right-click to delete."),
    "insp_copy_room": ("Copy Room", "Copy this room's shape, dimensions, role, and theme to the Blueprint clipboard (Ctrl+C)."),
    "insp_paste_room": ("Paste Room", "Paste the copied room into the blueprint near the selection or cursor (Ctrl+V)."),
    "thing_palette": ("Thing Brush Palette", "Choose which monster, weapon, powerup, key, or prop to stamp in Thing Brush mode."),
    "map_format": ("Map Format / Target Port", "Vanilla guarantees DOOM/DOOM2.EXE limits. Boom (-complevel 9) and MBF21 (-complevel 21) enable conveyors, deep water, translucent glass, silent teleporters, and voodoo scripts."),
    "include_boom_conveyors": ("Boom Conveyors (253)", "Add off-map 253 scroll-carry control sectors to push players/items along hazard channels or runner strips."),
    "include_boom_translucent": ("Translucent Windows (260)", "Apply Boom special 260 translucent tinted glass to lookout windows."),
    "include_boom_silent_tp": ("Silent Teleporters (208)", "Use Boom special 208 silent angle-preserving teleporters instead of classic fog teleporters (97)."),
    "include_boom_voodoo": ("Voodoo-Doll Scripts", "Build an enclosed off-map conveyor track with a voodoo doll triggered by arena walkover pads to unleash scripted ambush closets."),
    "bundle_title_graphics": ("Bundle Title & Level Graphics", "Generate and embed procedural TITLEPIC, INTERPIC, M_DOOM logo, CREDIT screen, and CWILVxx/WILVxy intermission level-name patches inside the PWAD."),
    "bundle_skies": ("Bundle Procedural Skies", "Generate and embed seamlessly tiling 256x128 themed sky patches (RSKY1..3 for Doom II, SKY1..3 for Doom I)."),
    "bundle_dehacked": ("Bundle DeHackEd Names", "Embed a universal DeHackEd/BEX [STRINGS] lump so custom map names and finale text work in Vanilla, Crispy, DSDA-Doom, and GZDoom."),
    "bundle_music": ("Bundle Adaptive MIDI", "Generate and embed looping 16-bar procedural SMF Type 0 MIDI tracks adapted to theme & intensity (industrial, ambient, orchestral, thrash)."),
    "include_udmf_3d_floors": ("UDMF 3D Floors (160)", "Stamp true room-over-room floating 3D bridges/catwalks in UDMF mode (players walk freely underneath)."),
    "include_udmf_slopes": ("UDMF Sloped Ramps (181)", "Apply ZDoom Plane_Align slope lines across smooth stair and ramp transitions in UDMF mode."),
    "include_udmf_colored_lights": ("UDMF Colored Lighting & Fog", "Tint hazards, skylights, teleporters, exits, and outdoor/cavern atmosphere using UDMF lightcolor and fadecolor."),
    "include_udmf_overpasses": ("UDMF Multi-Story Overpasses", "Raise ceiling height (>=192u) and build a walkable elevated 3D catwalk bridge with flank approach stairs inside a large room."),
    "include_udmf_dynamic_lights": ("UDMF Dynamic Point Lights", "Emit GZDoom dynamic point light Things (9800-9802) on keys, teleporters, exits, hazard pits, and lamps."),
    "include_oneway_shortcuts": ("One-Way Dropoff Shortcuts", "Convert eligible loop corridors into elevated one-way dropoff chutes (>=48u drop) connecting back into earlier wings."),
    "include_multi_switches": ("Multi-Switch Sequence Locks", "Stamp a nested 2- or 3-shutter reward vault unlocked by separate remote S1 103 switches spread across different wings."),
    "mutator": ("Gameplay Mutator", "Apply an optional challenge ruleset: standard, pistol_start, tyson (Berserk/Chainsaw), speedrun, survival, or slaughter escalation."),
    "include_key_door_framing": ("Key Door Framing", "Flank blue, yellow, and red key doors with matching DOORBLU2/DOORYEL2/DOORRED2 wall strips and beacon torches (44/35/46)."),
    "include_monster_cages": ("Windowed Monster Cages & Consoles", "Carve MIDBARS3 windowed monster cages, recessed COMPSTA2/COMPUTE1 wall consoles, and animated SFALL1/BFALL1/WFALL1 liquid cascades."),
    "include_vignettes": ("Environmental Vignettes", "Place Doom-style storytelling clusters (dead marine, blood pool, bloody mess) next to warning pickups inside combat rooms."),
    "include_teleport_waves": ("Vanilla Teleport Ambush Waves", "Build vanilla-compatible sound-tunnel teleport closets (8u top slit + W1 38 lowering barrier + WR 97 teleport) linked to room ambush spots."),
    "include_udmf_water_pools": ("UDMF Swimmable 3D Water Pools", "Stamp translucent swimmable 3D liquid basins (action 160, floor_type=2, alpha=160) with a walkable rim step inside large rooms in UDMF mode."),
    "skill_filter": ("Skill Tier Filter", "Filter 2D and Iso 3D entity previews to Easy (1–2), Medium (3), or Hard (4–5) difficulty spawns. Player Start, keys, teleports, and lights always remain visible."),
    "play_here_btn": ("Play-Test From Here", "Launch your source port with Player 1 relocated to this room or current FPS camera plus a progression-appropriate starter kit."),
    "open_wad_btn": ("Open External WAD", "Load any existing Doom I/II binary PWAD/IWAD or UDMF WAD for 2D/Iso/Textured-FPS inspection, Diagnostics, Walkability, and Map Sheet export."),
    "verify_walk_btn": ("Verify 16u Walkability", "Run strict reachability verification (16u grid, >=12u clearance, <=24u step, >=56u headroom, dynamic keys/switches/lifts/teleporters) plus UV-Max 100% kills & secrets audit."),
}


class HoverTooltip:
    """Dark-themed floating tooltip triggered after a short hover delay, clamped to screen bounds."""

    def __init__(
        self,
        widget: tk.Widget,
        text: str,
        title: str | None = None,
        delay_ms: int = 400,
        bind_events: bool = True,
    ) -> None:
        self.widget = widget
        self.text = text
        self.title = title
        self.delay_ms = delay_ms
        self._after_id: str | None = None
        self._tip_win: tk.Toplevel | None = None
        self._last_x = 0
        self._last_y = 0

        if bind_events:
            widget.bind("<Enter>", self._on_enter, add="+")
            widget.bind("<Motion>", self._on_motion, add="+")
            widget.bind("<Leave>", self._on_leave, add="+")
            widget.bind("<ButtonPress>", self._on_leave, add="+")
            widget.bind("<FocusOut>", self._on_leave, add="+")
            widget.bind("<Destroy>", self._on_destroy, add="+")

    def _on_enter(self, evt: Any) -> None:
        self._last_x = int(getattr(evt, "x_root", 0))
        self._last_y = int(getattr(evt, "y_root", 0))
        self._schedule()

    def _on_motion(self, evt: Any) -> None:
        self._last_x = int(getattr(evt, "x_root", self._last_x))
        self._last_y = int(getattr(evt, "y_root", self._last_y))

    def _on_leave(self, _evt: Any = None) -> None:
        self._cancel()
        self.hide()

    def _on_destroy(self, _evt: Any = None) -> None:
        self._cancel()
        self.hide()

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _schedule(self) -> None:
        self._cancel()
        try:
            self._after_id = self.widget.after(self.delay_ms, self.show)
        except Exception:
            self._after_id = None

    def show(self) -> None:
        self._cancel()
        if not self.text:
            return
        try:
            if not self.widget.winfo_exists():
                return
        except Exception:
            return
        self.hide()
        try:
            tw = tk.Toplevel(self.widget)
            tw.wm_overrideredirect(True)
            try:
                tw.attributes("-topmost", True)
            except Exception:
                pass
            tw.configure(bg=TIP_BORDER)

            inner = tk.Frame(tw, bg=TIP_BG, padx=8, pady=6)
            inner.pack(padx=1, pady=1)

            if self.title:
                tk.Label(
                    inner,
                    text=self.title,
                    bg=TIP_BG,
                    fg=TIP_TITLE,
                    font=("TkDefaultFont", 8, "bold"),
                    anchor="w",
                    justify="left",
                ).pack(anchor="w", pady=(0, 2))
            tk.Label(
                inner,
                text=self.text,
                bg=TIP_BG,
                fg=TIP_TEXT,
                font=("TkDefaultFont", 8),
                wraplength=280,
                justify="left",
                anchor="w",
            ).pack(anchor="w")

            tw.update_idletasks()
            tip_w = tw.winfo_reqwidth()
            tip_h = tw.winfo_reqheight()
            scr_w = self.widget.winfo_screenwidth()
            scr_h = self.widget.winfo_screenheight()

            x = (self._last_x or self.widget.winfo_rootx()) + 14
            y = (self._last_y or self.widget.winfo_rooty() + self.widget.winfo_height()) + 16
            if x + tip_w > scr_w - 8:
                x = max(8, scr_w - tip_w - 8)
            if y + tip_h > scr_h - 8:
                y = max(8, (self._last_y or self.widget.winfo_rooty()) - tip_h - 10)
            tw.wm_geometry(f"+{x}+{y}")
            self._tip_win = tw
        except Exception:
            self._tip_win = None

    def hide(self) -> None:
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None


def attach_tooltip(
    widget: tk.Widget,
    key_or_text: str,
    title: str | None = None,
    delay_ms: int = 400,
) -> HoverTooltip:
    """Attach a hover tooltip using a TOOLTIPS registry key or explicit (text, title)."""
    if title is None and key_or_text in TOOLTIPS:
        t_title, t_text = TOOLTIPS[key_or_text]
    else:
        t_title, t_text = title, key_or_text
    tip = HoverTooltip(widget, t_text, title=t_title, delay_ms=delay_ms)
    # Keep reference alive on widget
    tips = getattr(widget, "_df_tooltips", [])
    tips.append(tip)
    setattr(widget, "_df_tooltips", tips)
    return tip


def attach_notebook_tooltips(
    notebook: ttk.Notebook,
    tab_keys: list[str],
    delay_ms: int = 450,
) -> None:
    """Show dynamic hover tooltips describing whichever ttk.Notebook tab is under the cursor."""
    shared_tip = HoverTooltip(notebook, "", title=None, delay_ms=delay_ms, bind_events=False)
    state: dict[str, Any] = {"idx": -1, "after": None}

    def _hide() -> None:
        if state["after"] is not None:
            try:
                notebook.after_cancel(state["after"])
            except Exception:
                pass
            state["after"] = None
        shared_tip.hide()

    def _show_for(idx: int, xr: int, yr: int) -> None:
        _hide()
        if not (0 <= idx < len(tab_keys)):
            return
        k = tab_keys[idx]
        if k not in TOOLTIPS:
            return
        t_title, t_text = TOOLTIPS[k]
        shared_tip.title = t_title
        shared_tip.text = t_text
        shared_tip._last_x = xr
        shared_tip._last_y = yr
        shared_tip.show()

    def _on_motion(evt: Any) -> None:
        try:
            elem = notebook.identify(evt.x, evt.y)
            if "label" not in str(elem) and "tab" not in str(elem):
                if state["idx"] != -1:
                    state["idx"] = -1
                    _hide()
                return
            idx = int(notebook.index(f"@{evt.x},{evt.y}"))
        except Exception:
            if state["idx"] != -1:
                state["idx"] = -1
                _hide()
            return
        if idx != state["idx"]:
            state["idx"] = idx
            _hide()
            xr, yr = int(evt.x_root), int(evt.y_root)
            try:
                state["after"] = notebook.after(delay_ms, lambda i=idx, x=xr, y=yr: _show_for(i, x, y))
            except Exception:
                pass

    def _on_leave(_evt: Any = None) -> None:
        state["idx"] = -1
        _hide()

    notebook.bind("<Motion>", _on_motion, add="+")
    notebook.bind("<Leave>", _on_leave, add="+")
    notebook.bind("<ButtonPress>", _on_leave, add="+")
    notebook.bind("<Destroy>", _on_leave, add="+")
