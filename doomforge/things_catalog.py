"""Canonical Doom I & Doom II Thing catalog (DoomEd numbers)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThingDef:
    type_id: int
    name: str
    category: str  # start, monster, key, weapon, ammo, health, armor, powerup, hazard, decor
    radius: int
    height: int
    hp: int = 0
    doom2_only: bool = False
    tier: int = 1  # 1=low, 2=mid, 3=heavy, 4=boss
    blocking: bool = False
    damage_value: int = 0  # health/armor value or ammo estimate
    color: str = "#ffffff"
    combat_role: str = ""  # chaff, hitscan, rusher, skirmisher, turret, support, boss


THING_DEFS: tuple[ThingDef, ...] = (
    # Starts
    ThingDef(1, "Player 1 Start", "start", 16, 56, blocking=False, color="#39ff14"),
    ThingDef(2, "Player 2 Start", "start", 16, 56, blocking=False, color="#32cd32"),
    ThingDef(3, "Player 3 Start", "start", 16, 56, blocking=False, color="#32cd32"),
    ThingDef(4, "Player 4 Start", "start", 16, 56, blocking=False, color="#32cd32"),
    ThingDef(11, "Deathmatch Start", "start", 16, 56, blocking=False, color="#00fa9a"),
    ThingDef(14, "Teleport Destination", "teleport", 16, 56, blocking=False, color="#00e5ff"),
    # Monsters — universal (Doom I & Doom II)
    ThingDef(3004, "Zombieman", "monster", 20, 56, hp=20, tier=1, blocking=True, color="#e07a5f", combat_role="chaff"),
    ThingDef(9, "Shotgun Guy", "monster", 20, 56, hp=30, tier=1, blocking=True, color="#e07a5f", combat_role="hitscan"),
    ThingDef(3001, "Imp", "monster", 20, 56, hp=60, tier=1, blocking=True, color="#eb5e28", combat_role="chaff"),
    ThingDef(3002, "Demon", "monster", 30, 56, hp=150, tier=2, blocking=True, color="#f06595", combat_role="rusher"),
    ThingDef(58, "Spectre", "monster", 30, 56, hp=150, tier=2, blocking=True, color="#d0bfff", combat_role="rusher"),
    ThingDef(3006, "Lost Soul", "monster", 16, 56, hp=100, tier=2, blocking=True, color="#ffd43b", combat_role="rusher"),
    ThingDef(3005, "Cacodemon", "monster", 31, 56, hp=400, tier=2, blocking=True, color="#ff4d4d", combat_role="skirmisher"),
    ThingDef(3003, "Baron of Hell", "monster", 24, 64, hp=1000, tier=3, blocking=True, color="#c92a2a", combat_role="turret"),
    ThingDef(16, "Cyberdemon", "monster", 40, 110, hp=4000, tier=4, blocking=True, color="#ff0040", combat_role="boss"),
    ThingDef(7, "Spider Mastermind", "monster", 128, 100, hp=3000, tier=4, blocking=True, color="#ff006e", combat_role="boss"),
    # Monsters — Doom II ONLY
    ThingDef(65, "Chaingunner", "monster", 20, 56, hp=70, doom2_only=True, tier=2, blocking=True, color="#ff7b00", combat_role="hitscan"),
    ThingDef(69, "Hell Knight", "monster", 24, 64, hp=500, doom2_only=True, tier=2, blocking=True, color="#f59f00", combat_role="skirmisher"),
    ThingDef(66, "Revenant", "monster", 20, 56, hp=300, doom2_only=True, tier=3, blocking=True, color="#ffe066", combat_role="skirmisher"),
    ThingDef(67, "Mancubus", "monster", 48, 64, hp=600, doom2_only=True, tier=3, blocking=True, color="#d9480f", combat_role="turret"),
    ThingDef(68, "Arachnotron", "monster", 64, 64, hp=500, doom2_only=True, tier=3, blocking=True, color="#e8590c", combat_role="turret"),
    ThingDef(71, "Pain Elemental", "monster", 31, 56, hp=400, doom2_only=True, tier=3, blocking=True, color="#a61e4d", combat_role="support"),
    ThingDef(64, "Arch-Vile", "monster", 20, 56, hp=700, doom2_only=True, tier=4, blocking=True, color="#ffdd00", combat_role="support"),
    # Keys (universal)
    ThingDef(5, "Blue Keycard", "key", 20, 16, color="#339af0"),
    ThingDef(6, "Yellow Keycard", "key", 20, 16, color="#fcc419"),
    ThingDef(13, "Red Keycard", "key", 20, 16, color="#ff4d4d"),
    ThingDef(40, "Blue Skull Key", "key", 20, 16, color="#339af0"),
    ThingDef(39, "Yellow Skull Key", "key", 20, 16, color="#fcc419"),
    ThingDef(38, "Red Skull Key", "key", 20, 16, color="#ff4d4d"),
    # Weapons
    ThingDef(2005, "Chainsaw", "weapon", 20, 16, color="#74c0fc"),
    ThingDef(2001, "Shotgun", "weapon", 20, 16, color="#74c0fc"),
    ThingDef(82, "Super Shotgun", "weapon", 20, 16, doom2_only=True, color="#4dabf7"),
    ThingDef(2002, "Chaingun", "weapon", 20, 16, color="#4dabf7"),
    ThingDef(2003, "Rocket Launcher", "weapon", 20, 16, color="#339af0"),
    ThingDef(2004, "Plasma Gun", "weapon", 20, 16, color="#22b8cf"),
    ThingDef(2006, "BFG9000", "weapon", 20, 16, color="#63e6be"),
    # Ammo (damage_value = rough HP damage potential for balancing)
    ThingDef(2007, "Clip", "ammo", 20, 16, damage_value=100, color="#ffd8a8"),
    ThingDef(2048, "Box of Bullets", "ammo", 20, 16, damage_value=500, color="#ffc078"),
    ThingDef(2008, "Shells", "ammo", 20, 16, damage_value=240, color="#ffa94d"),
    ThingDef(2049, "Box of Shells", "ammo", 20, 16, damage_value=1200, color="#ff922b"),
    ThingDef(2010, "Rocket", "ammo", 20, 16, damage_value=180, color="#e8590c"),
    ThingDef(2046, "Box of Rockets", "ammo", 20, 16, damage_value=900, color="#d9480f"),
    ThingDef(2047, "Energy Cell", "ammo", 20, 16, damage_value=360, color="#66d9e8"),
    ThingDef(17, "Energy Cell Pack", "ammo", 20, 16, damage_value=1800, color="#22b8cf"),
    ThingDef(8, "Backpack", "ammo", 20, 16, damage_value=600, color="#fab005"),
    # Health / Armor / Powerups
    ThingDef(2014, "Health Bonus", "health", 20, 16, damage_value=1, color="#96f2d7"),
    ThingDef(2011, "Stimpack", "health", 20, 16, damage_value=10, color="#69db7c"),
    ThingDef(2012, "Medikit", "health", 20, 16, damage_value=25, color="#51cf66"),
    ThingDef(2015, "Armor Bonus", "armor", 20, 16, damage_value=1, color="#91a7ff"),
    ThingDef(2018, "Green Armor", "armor", 20, 16, damage_value=100, color="#40c057"),
    ThingDef(2019, "Blue Armor", "armor", 20, 16, damage_value=200, color="#339af0"),
    ThingDef(2013, "Soulsphere", "powerup", 20, 16, damage_value=100, color="#4dabf7"),
    ThingDef(2023, "Berserk", "powerup", 20, 16, damage_value=100, color="#ff6b6b"),
    ThingDef(2025, "Radiation Suit", "powerup", 20, 16, color="#d8f5a2"),
    ThingDef(2026, "Computer Area Map", "powerup", 20, 16, color="#63e6be"),
    ThingDef(83, "Megasphere", "powerup", 20, 16, doom2_only=True, damage_value=200, color="#e5dbff"),
    # Hazards & Decorations
    ThingDef(2035, "Explosive Barrel", "hazard", 10, 42, blocking=True, color="#94d82d"),
    ThingDef(48, "Tech Column", "decor", 16, 128, blocking=True, color="#868e96"),
    ThingDef(2028, "Floor Lamp", "decor", 16, 48, blocking=True, color="#ffe066"),
    ThingDef(34, "Candlestick", "decor", 20, 16, blocking=False, color="#fff3bf"),
    ThingDef(35, "Candelabra", "decor", 16, 60, blocking=True, color="#ffd43b"),
    ThingDef(44, "Tall Blue Firestick", "decor", 16, 96, blocking=True, color="#4dabf7"),
    ThingDef(45, "Tall Green Firestick", "decor", 16, 96, blocking=True, color="#69db7c"),
    ThingDef(46, "Tall Red Firestick", "decor", 16, 96, blocking=True, color="#ff6b6b"),
    ThingDef(55, "Short Green Firestick", "decor", 16, 64, blocking=True, color="#51cf66"),
    ThingDef(56, "Short Red Firestick", "decor", 16, 64, blocking=True, color="#fa5252"),
    ThingDef(57, "Short Blue Firestick", "decor", 16, 64, blocking=True, color="#339af0"),
    ThingDef(41, "Evil Eye", "decor", 16, 54, blocking=True, color="#a9e34b"),
    ThingDef(42, "Floating Skull", "decor", 16, 48, blocking=True, color="#dee2e6"),
    ThingDef(43, "Burnt Tree", "decor", 16, 56, blocking=True, color="#8d6e63"),
    ThingDef(47, "Stalagmite", "decor", 16, 48, blocking=True, color="#a1887f"),
    ThingDef(54, "Big Brown Tree", "decor", 32, 108, blocking=True, color="#795548"),
    ThingDef(85, "Tall Tech Lamp", "decor", 16, 80, doom2_only=True, blocking=True, color="#fff3bf"),
    ThingDef(86, "Short Tech Lamp", "decor", 16, 60, doom2_only=True, blocking=True, color="#ffe066"),
    # Universal environmental storytelling vignettes (Doom I & II)
    ThingDef(10, "Bloody Mess", "decor", 16, 16, blocking=False, color="#c92a2a"),
    ThingDef(15, "Dead Player", "decor", 16, 16, blocking=False, color="#e03131"),
    ThingDef(24, "Pool of Blood and Flesh", "decor", 16, 12, blocking=False, color="#a61e4d"),
    # GZDoom / UDMF dynamic point lights (only emitted in map_format="udmf")
    ThingDef(9800, "Point Light (UDMF)", "light", 8, 16, blocking=False, color="#fff3bf"),
    ThingDef(9801, "Pulsing Light (UDMF)", "light", 8, 16, blocking=False, color="#74c0fc"),
    ThingDef(9802, "Flicker Light (UDMF)", "light", 8, 16, blocking=False, color="#ffa94d"),
)

THINGS_BY_ID: dict[int, ThingDef] = {t.type_id: t for t in THING_DEFS}
DOOM2_ONLY_IDS: frozenset[int] = frozenset(t.type_id for t in THING_DEFS if t.doom2_only)

MONSTER_IDS: frozenset[int] = frozenset(t.type_id for t in THING_DEFS if t.category == "monster")
KEY_IDS: frozenset[int] = frozenset(t.type_id for t in THING_DEFS if t.category == "key")
WEAPON_IDS: frozenset[int] = frozenset(t.type_id for t in THING_DEFS if t.category == "weapon")

# Theme-appropriate key styles (keycards for tech/industrial, skulls for fortress/hell)
KEY_TYPES_TECH: dict[str, int] = {"blue": 5, "yellow": 6, "red": 13}
KEY_TYPES_SKULL: dict[str, int] = {"blue": 40, "yellow": 39, "red": 38}

THEME_DECORATIONS: dict[str, dict[str, tuple[int, ...]]] = {
    "techbase": {
        "doom1": (48, 2028, 34),
        "doom2": (48, 2028, 85, 86, 34),
    },
    "industrial": {
        "doom1": (48, 2028, 43, 34),
        "doom2": (48, 2028, 85, 86, 43),
    },
    "fortress": {
        "doom1": (35, 45, 46, 55, 56, 43, 47, 34),
        "doom2": (35, 45, 46, 55, 56, 43, 47, 34),
    },
    "hell": {
        "doom1": (44, 45, 46, 56, 57, 41, 42, 43, 47, 54),
        "doom2": (44, 45, 46, 56, 57, 41, 42, 43, 47, 54),
    },
}


def get_thing_def(type_id: int) -> ThingDef | None:
    return THINGS_BY_ID.get(type_id)


def get_monster_pool(game: str, tier: str, max_zone: int, allow_boss: bool) -> list[ThingDef]:
    """Return eligible monsters for a given game, tier setting, and progression zone."""
    allow_doom2 = game == "doom2"
    base = [
        t
        for t in THING_DEFS
        if t.category == "monster" and (allow_doom2 or not t.doom2_only)
    ]
    if tier == "low":
        allowed_tiers = {1} if max_zone == 0 else {1, 2}
    elif tier == "balanced":
        if max_zone == 0:
            allowed_tiers = {1}
        elif max_zone == 1:
            allowed_tiers = {1, 2}
        else:
            allowed_tiers = {1, 2, 3}
    elif tier == "heavy":
        allowed_tiers = {1, 2, 3} if max_zone == 0 else {2, 3}
    else:  # boss
        allowed_tiers = {2, 3, 4} if max_zone >= 1 else {1, 2, 3}

    pool = [t for t in base if t.tier in allowed_tiers]
    if not allow_boss:
        pool = [t for t in pool if t.type_id not in (16, 7)]
    elif tier in ("heavy", "boss") and max_zone >= 1:
        for b in base:
            if b.type_id in (16, 7) and b not in pool:
                pool.append(b)
    elif tier != "boss":
        pool = [t for t in pool if t.type_id not in (16, 7)]

    if not pool:
        pool = [t for t in base if t.tier == 1]
    return pool


def get_progressive_monster_pool(
    game: str,
    tier: str,
    progress: float,
    zone: int,
    allow_boss: bool,
) -> list[ThingDef]:
    """Return monster pool blending continuous progression [0.0..1.0] with zone and tier."""
    p = max(0.0, min(1.0, float(progress)))
    eff_zone = zone
    if tier == "balanced":
        if p < 0.28:
            eff_zone = 0
        elif p < 0.62:
            eff_zone = max(zone, 1)
        else:
            eff_zone = max(zone, 2)
    elif tier == "low":
        eff_zone = 0 if p < 0.45 else max(zone, 1)
    elif tier == "heavy":
        eff_zone = 0 if p < 0.18 else max(zone, 1)
    else:  # boss
        eff_zone = 0 if p < 0.15 else max(zone, 2 if p >= 0.65 else 1)
    return get_monster_pool(game, tier, eff_zone, allow_boss)


def get_key_thing_id(color: str, theme: str) -> int:
    if theme in ("fortress", "hell"):
        return KEY_TYPES_SKULL[color]
    return KEY_TYPES_TECH[color]
