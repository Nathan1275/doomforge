"""Campaign / Megawad progression planner and universal UMAPINFO / MAPINFO lump generators."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import MapConfig

# Verified universal Doom II music lumps (present in DOOM2.WAD & freedoom2.wad)
DOOM2_MUSIC: tuple[str, ...] = (
    "D_RUNNIN", "D_STALKS", "D_COUNTD", "D_BETWEE", "D_DOOM", "D_THE_DA", "D_SHAWN", "D_DDTBLU",
    "D_IN_CIT", "D_DEAD", "D_STLKS2", "D_THEDA2", "D_DOOM2", "D_DDTBL2", "D_RUNNI2", "D_DEAD2",
    "D_STLKS3", "D_ROMERO", "D_SHAWN2", "D_MESSAG", "D_COUNT2", "D_DDTBL3", "D_AMPIE", "D_THEDA3",
    "D_ADRIAN", "D_MESSG2", "D_ROMER2", "D_TENSE", "D_SHAWN3", "D_OPENIN", "D_EVIL", "D_ULTIMA",
)

# Verified universal Doom I music lumps (Episodes 1-3 only; retail DOOM.WAD omits D_E4M*)
DOOM1_MUSIC: tuple[str, ...] = (
    "D_E1M1", "D_E1M2", "D_E1M3", "D_E1M4", "D_E1M5", "D_E1M6", "D_E1M7", "D_E1M8", "D_E1M9",
    "D_E2M1", "D_E2M2", "D_E2M3", "D_E2M4", "D_E2M5", "D_E2M6", "D_E2M7", "D_E2M8", "D_E2M9",
    "D_E3M1", "D_E3M2", "D_E3M3", "D_E3M4", "D_E3M5", "D_E3M6", "D_E3M7", "D_E3M8", "D_E3M9",
)

UNIVERSAL_SKIES: tuple[str, ...] = ("SKY1", "SKY2", "SKY3")

CAMPAIGN_ARCS: tuple[str, ...] = (
    "Classic Escalation",
    "Hellish Descent",
    "Episodic Techbase",
    "Slaughter Gauntlet",
    "Uniform",
)

_THEME_TITLES: dict[str, tuple[str, ...]] = {
    "techbase": (
        "UAC Perimeter", "Telemetry Relay", "Reactor Annex", "Cargo Hangar",
        "Orbital Uplink", "Processing Bay", "Command Deck", "Containment Wing",
    ),
    "industrial": (
        "Slag Foundry", "Turbine Works", "Nukage Refinery", "Waste Conduit",
        "Iron Dredge", "Boiler Complex", "Pump Station", "Smelter Yard",
    ),
    "fortress": (
        "Stone Bastion", "Iron Keep", "Gothic Vault", "Watchtower Ward",
        "Obsidian Cloister", "Catacomb Gate", "Siege Courtyard", "Elder Citadel",
    ),
    "hell": (
        "Brimstone Crossing", "Cinder Sanctum", "Blood Arena", "Pit of Embers",
        "Crimson Spire", "Infernal Core", "Torment Engine", "Throne of Ash",
    ),
    "mixed": (
        "Fractured Outpost", "Breach Sector", "Shifting Foundry", "Threshold Keep",
        "Rift Convergence", "Outer Abyss", "Warp Conduit", "Final Crucible",
    ),
}

_VALID_SIZES = ("tiny", "small", "medium", "large", "huge")
_VALID_LAYOUTS = (
    "dungeon",
    "tech_complex",
    "arena_hub",
    "labyrinth",
    "open_courtyard",
    "grand_courtyard",
    "concentric_citadel",
    "cross_bridge_fortress",
    "dense_compound",
)
_VALID_DENSITIES = ("none", "low", "medium", "high", "slaughter")
_VALID_TIERS = ("low", "balanced", "heavy", "boss")


def _ascii_clean(text: str) -> str:
    """Sanitize strings to safe printable ASCII without unescaped quotes or backslashes."""
    out = []
    for ch in str(text):
        code = ord(ch)
        if ch in ('"', "\\"):
            out.append("'")
        elif ch == "\n":
            out.append("\n")
        elif 32 <= code <= 126:
            out.append(ch)
    return "".join(out)


def default_music_for_slot(game: str, episode: int, map_index: int) -> str:
    if game == "doom1":
        ep_clamped = max(1, min(3, int(episode)))
        idx = (ep_clamped - 1) * 9 + (map_index % 9)
        return DOOM1_MUSIC[idx % len(DOOM1_MUSIC)]
    return DOOM2_MUSIC[map_index % len(DOOM2_MUSIC)]


def default_sky_for_slot(game: str, episode: int, map_index: int, map_count: int) -> str:
    if game == "doom1":
        return UNIVERSAL_SKIES[max(0, min(2, int(episode) - 1))]
    if map_count <= 1:
        return "SKY1"
    frac = map_index / max(1, map_count - 1)
    if frac < 0.34:
        return "SKY1"
    if frac < 0.68:
        return "SKY2"
    return "SKY3"


@dataclass
class MapSlotPlan:
    """Per-map progression and metadata overrides inside a Campaign / Megawad."""

    map_index: int
    title: str = ""
    size: str | None = None
    theme: str | None = None
    layout: str | None = None
    monster_density: str | None = None
    monster_tier: str | None = None
    key_count: int | None = None
    allow_boss: bool | None = None
    sky: str = ""
    music: str = ""
    par_time: int = 0
    intertext: str = ""
    end_game: bool = False
    secret_next: str = ""
    next_map: str = ""

    def normalize(self, game: str = "doom2") -> "MapSlotPlan":
        import re
        slot_re = re.compile(r"^(MAP\d\d|E[1-4]M[1-9])$")
        self.map_index = max(0, int(self.map_index))
        self.title = _ascii_clean(self.title).replace("\n", " ").strip()
        if self.size is not None and self.size not in _VALID_SIZES:
            self.size = None
        if self.theme is not None:
            t = str(self.theme).strip().lower()
            self.theme = t if t else None
        if self.layout is not None and self.layout not in _VALID_LAYOUTS:
            self.layout = None
        if self.monster_density is not None and self.monster_density not in _VALID_DENSITIES:
            self.monster_density = None
        if self.monster_tier is not None and self.monster_tier not in _VALID_TIERS:
            self.monster_tier = None
        if self.key_count is not None:
            self.key_count = max(0, min(3, int(self.key_count)))
        if self.allow_boss is not None:
            self.allow_boss = bool(self.allow_boss)
        sky = str(self.sky or "").strip().upper()
        self.sky = sky if sky in UNIVERSAL_SKIES else ""
        mus = str(self.music or "").strip().upper()
        allowed_mus = DOOM1_MUSIC if game == "doom1" else DOOM2_MUSIC
        self.music = mus if mus in allowed_mus else ""
        self.par_time = max(0, min(3600, int(self.par_time)))
        self.intertext = _ascii_clean(self.intertext).strip()
        self.end_game = bool(self.end_game)
        sn = str(self.secret_next or "").strip().upper()
        self.secret_next = sn if slot_re.match(sn) else ""
        nm = str(self.next_map or "").strip().upper()
        self.next_map = nm if slot_re.match(nm) else ""
        return self

    def copy(self) -> "MapSlotPlan":
        return MapSlotPlan(**asdict(self))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], game: str = "doom2") -> "MapSlotPlan":
        return cls(
            map_index=int(data.get("map_index", 0)),
            title=str(data.get("title", "")),
            size=data.get("size"),
            theme=data.get("theme"),
            layout=data.get("layout"),
            monster_density=data.get("monster_density"),
            monster_tier=data.get("monster_tier"),
            key_count=data.get("key_count"),
            allow_boss=data.get("allow_boss"),
            sky=str(data.get("sky", "")),
            music=str(data.get("music", "")),
            par_time=int(data.get("par_time", 0)),
            intertext=str(data.get("intertext", "")),
            end_game=bool(data.get("end_game", False)),
            secret_next=str(data.get("secret_next", "")),
            next_map=str(data.get("next_map", "")),
        ).normalize(game)


@dataclass
class CampaignSettings:
    """Campaign / Megawad settings including progression arc and MAPINFO/UMAPINFO metadata."""

    enabled: bool = False
    campaign_name: str = "DoomForge Campaign"
    author: str = "DoomForge"
    arc: str = "Classic Escalation"
    emit_umapinfo: bool = True
    emit_mapinfo: bool = True
    include_secret_maps: bool = True
    intermission_flat: str = "FLOOR4_8"
    finale_text: str = "You have conquered the DoomForge stronghold.\nThe dimensional gate collapses behind you."
    slots: list[MapSlotPlan] = field(default_factory=list)

    def normalize(self, game: str = "doom2", map_count: int = 1) -> "CampaignSettings":
        self.enabled = bool(self.enabled)
        self.campaign_name = _ascii_clean(self.campaign_name or "DoomForge Campaign").replace("\n", " ").strip()
        self.author = _ascii_clean(self.author or "DoomForge").replace("\n", " ").strip()
        if self.arc not in CAMPAIGN_ARCS:
            self.arc = "Classic Escalation"
        self.emit_umapinfo = bool(self.emit_umapinfo)
        self.emit_mapinfo = bool(self.emit_mapinfo)
        self.include_secret_maps = bool(self.include_secret_maps)
        self.intermission_flat = str(self.intermission_flat or "FLOOR4_8").strip().upper() or "FLOOR4_8"
        self.finale_text = _ascii_clean(self.finale_text or "").strip()
        cleaned: list[MapSlotPlan] = []
        for idx, sp in enumerate(self.slots):
            if isinstance(sp, MapSlotPlan):
                cp = sp.copy()
                cp.map_index = idx
                cleaned.append(cp.normalize(game))
            elif isinstance(sp, dict):
                cp = MapSlotPlan.from_dict({**sp, "map_index": idx}, game=game)
                cleaned.append(cp)
        self.slots = cleaned
        return self

    def copy(self) -> "CampaignSettings":
        return CampaignSettings(
            enabled=self.enabled,
            campaign_name=self.campaign_name,
            author=self.author,
            arc=self.arc,
            emit_umapinfo=self.emit_umapinfo,
            emit_mapinfo=self.emit_mapinfo,
            include_secret_maps=self.include_secret_maps,
            intermission_flat=self.intermission_flat,
            finale_text=self.finale_text,
            slots=[s.copy() for s in self.slots],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "campaign_name": self.campaign_name,
            "author": self.author,
            "arc": self.arc,
            "emit_umapinfo": self.emit_umapinfo,
            "emit_mapinfo": self.emit_mapinfo,
            "include_secret_maps": self.include_secret_maps,
            "intermission_flat": self.intermission_flat,
            "finale_text": self.finale_text,
            "slots": [s.to_dict() for s in self.slots],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], game: str = "doom2", map_count: int = 1) -> "CampaignSettings":
        return cls(
            enabled=bool(data.get("enabled", False)),
            campaign_name=str(data.get("campaign_name", "DoomForge Campaign")),
            author=str(data.get("author", "DoomForge")),
            arc=str(data.get("arc", "Classic Escalation")),
            emit_umapinfo=bool(data.get("emit_umapinfo", True)),
            emit_mapinfo=bool(data.get("emit_mapinfo", True)),
            include_secret_maps=bool(data.get("include_secret_maps", True)),
            intermission_flat=str(data.get("intermission_flat", "FLOOR4_8")),
            finale_text=str(
                data.get(
                    "finale_text",
                    "You have conquered the DoomForge stronghold.\nThe dimensional gate collapses behind you.",
                )
            ),
            slots=[
                MapSlotPlan.from_dict(s, game=game)
                for s in (data.get("slots") or [])
                if isinstance(s, (dict, MapSlotPlan))
            ],
        ).normalize(game, map_count)


def _pick_arc_profile(arc: str, frac: float, idx: int, count: int, base_cfg: MapConfig) -> dict[str, Any]:
    is_final = idx == count - 1
    if arc == "Uniform":
        return {
            "size": base_cfg.size,
            "theme": base_cfg.theme,
            "layout": base_cfg.layout,
            "density": base_cfg.monster_density,
            "tier": base_cfg.monster_tier,
            "keys": base_cfg.key_count,
            "boss": base_cfg.allow_cyber_spider,
            "sky": default_sky_for_slot(base_cfg.game, base_cfg.episode, idx, count),
        }
    if arc == "Hellish Descent":
        theme = "fortress" if frac < 0.25 else ("mixed" if frac < 0.50 else "hell")
        if is_final:
            layout = "concentric_citadel" if count % 2 == 0 else "cross_bridge_fortress"
        else:
            layout = ("dungeon", "dense_compound", "concentric_citadel", "labyrinth", "cross_bridge_fortress", "arena_hub")[idx % 6]
        size = "medium" if frac < 0.45 else "large"
        density = "medium" if frac < 0.35 else "high"
        tier = "balanced" if frac < 0.30 else ("heavy" if not is_final else "boss")
        sky = "SKY2" if frac < 0.45 else "SKY3"
        keys = 2 if frac < 0.5 else 3
        boss = is_final or frac >= 0.70
    elif arc == "Episodic Techbase":
        theme = "techbase" if frac < 0.60 else ("industrial" if not is_final else "mixed")
        layout = ("tech_complex", "dense_compound", "open_courtyard", "grand_courtyard", "arena_hub")[idx % 5]
        size = "small" if frac < 0.30 else ("medium" if frac < 0.75 else "large")
        density = "low" if idx == 0 else ("medium" if frac < 0.75 else "high")
        tier = "low" if idx == 0 else ("balanced" if not is_final else "heavy")
        sky = "SKY1" if frac < 0.65 else "SKY2"
        keys = 1 if idx == 0 else (2 if not is_final else 3)
        boss = is_final and count >= 3
    elif arc == "Slaughter Gauntlet":
        theme = ("industrial", "fortress", "hell")[idx % 3] if not is_final else "hell"
        layout = ("grand_courtyard", "cross_bridge_fortress", "concentric_citadel", "open_courtyard", "arena_hub")[idx % 5]
        size = "large" if frac < 0.75 else "huge"
        density = "high" if idx == 0 else "slaughter"
        tier = "heavy" if frac < 0.4 else "boss"
        sky = "SKY2" if frac < 0.5 else "SKY3"
        keys = 2 if not is_final else 3
        boss = True
    else:  # Classic Escalation
        if frac < 0.34:
            theme = "techbase"
            layout = ("tech_complex", "dense_compound", "open_courtyard")[idx % 3]
            size = "small" if idx == 0 else "medium"
            density = "low" if idx == 0 else "medium"
            tier = "low" if idx == 0 else "balanced"
            keys = 1 if idx == 0 else 2
            sky = "SKY1"
            boss = False
        elif frac < 0.68:
            theme = "industrial" if idx % 2 == 0 else "fortress"
            layout = ("dungeon", "grand_courtyard", "labyrinth")[idx % 3]
            size = "medium" if frac < 0.55 else "large"
            density = "medium"
            tier = "balanced" if frac < 0.55 else "heavy"
            keys = 2
            sky = "SKY2"
            boss = False
        else:
            theme = "hell" if frac >= 0.78 else "mixed"
            layout = "concentric_citadel" if is_final else ("cross_bridge_fortress" if idx % 2 == 0 else "dungeon")
            size = "large"
            density = "high"
            tier = "boss" if is_final else "heavy"
            keys = 3
            sky = "SKY3"
            boss = is_final

    return {
        "size": size,
        "theme": theme,
        "layout": layout,
        "density": density,
        "tier": tier,
        "keys": keys,
        "boss": boss,
        "sky": sky,
    }


def build_campaign_slots(config: MapConfig, arc: str | None = None) -> list[MapSlotPlan]:
    """Generate a coherent progression curve of MapSlotPlan entries for config.map_count maps."""
    use_arc = arc if arc in CAMPAIGN_ARCS else config.campaign.arc
    count = max(1, int(config.map_count))
    slots: list[MapSlotPlan] = []
    used_titles: set[str] = set()

    for idx in range(count):
        frac = idx / max(1, count - 1) if count > 1 else 0.0
        prof = _pick_arc_profile(use_arc, frac, idx, count, config)
        theme_key = prof["theme"] if prof["theme"] in _THEME_TITLES else "mixed"
        title_pool = _THEME_TITLES[theme_key]
        title = title_pool[idx % len(title_pool)]
        if title in used_titles:
            title = f"{title} {idx + 1}"
        used_titles.add(title)

        par_map = {"tiny": 60, "small": 90, "medium": 150, "large": 210, "huge": 300}
        is_final = idx == count - 1
        sky = prof["sky"] if config.game == "doom2" else default_sky_for_slot(config.game, config.episode, idx, count)
        sp = MapSlotPlan(
            map_index=idx,
            title=title,
            size=prof["size"],
            theme=prof["theme"],
            layout=prof["layout"],
            monster_density=prof["density"],
            monster_tier=prof["tier"],
            key_count=prof["keys"],
            allow_boss=prof["boss"],
            sky=sky,
            music=default_music_for_slot(config.game, config.episode, idx),
            par_time=par_map.get(prof["size"], 150),
            intertext="",
            end_game=is_final,
        ).normalize(config.game)
        slots.append(sp)
    return slots


def resolve_slot_config(base_cfg: MapConfig, map_index: int) -> tuple[MapConfig, MapSlotPlan | None]:
    """Return effective MapConfig for map_index, applying campaign slot overrides when enabled."""
    if not base_cfg.campaign.enabled:
        return base_cfg, None
    slots = base_cfg.campaign.slots
    if not slots or map_index >= len(slots):
        auto = build_campaign_slots(base_cfg)
        sp = auto[min(map_index, len(auto) - 1)]
    else:
        sp = slots[map_index].copy().normalize(base_cfg.game)

    slot_cfg = base_cfg.copy()
    if sp.size:
        slot_cfg.size = sp.size
    if sp.theme:
        slot_cfg.theme = sp.theme
    if sp.layout:
        slot_cfg.layout = sp.layout
    if sp.monster_density:
        slot_cfg.monster_density = sp.monster_density
    if sp.monster_tier:
        slot_cfg.monster_tier = sp.monster_tier
    if sp.key_count is not None:
        slot_cfg.key_count = sp.key_count
    if sp.allow_boss is not None:
        slot_cfg.allow_cyber_spider = sp.allow_boss
    slot_cfg.validate()
    return slot_cfg, sp


def _format_intertext_umapinfo(text: str) -> str:
    lines = [_ascii_clean(ln).strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    if len(lines) == 1:
        return f'"{lines[0]}"'
    quoted = ",\n    ".join(f'"{ln}"' for ln in lines)
    return quoted


def plan_secret_bonus_maps(cfg: MapConfig, regular_slot_plans: list[MapSlotPlan]) -> tuple[int | None, list[tuple[str, MapSlotPlan]]]:
    """Configure host secret_next and return (host_idx, [(slot_name, bonus_slot_plan), ...])."""
    if not (cfg.campaign.enabled and cfg.campaign.include_secret_maps and cfg.include_secret_exits and cfg.map_count >= 2):
        return None, []

    bonuses: list[tuple[str, MapSlotPlan]] = []
    if cfg.game == "doom2" and cfg.map_count < 31:
        host_idx = min(cfg.map_count - 2, 14)
        ret_slot = cfg.map_slot_name(host_idx + 1)
        regular_slot_plans[host_idx].secret_next = "MAP31"
        has_super = cfg.map_count >= 4
        sp31 = MapSlotPlan(
            map_index=30,
            title="Secret Vault",
            size=cfg.size,
            theme="fortress",
            layout="concentric_citadel",
            monster_density=cfg.monster_density,
            monster_tier="heavy" if cfg.monster_density != "none" else "balanced",
            key_count=min(2, cfg.key_count) if cfg.key_count > 0 else 1,
            allow_boss=False,
            sky="SKY2",
            music="D_EVIL",
            par_time=210,
            end_game=False,
            secret_next="MAP32" if has_super else "",
            next_map=ret_slot,
        ).normalize("doom2")
        bonuses.append(("MAP31", sp31))
        if has_super:
            sp32 = MapSlotPlan(
                map_index=31,
                title="Super Secret Sanctum",
                size=cfg.size,
                theme="hell",
                layout="cross_bridge_fortress",
                monster_density=cfg.monster_density,
                monster_tier="boss" if cfg.monster_density != "none" else "balanced",
                key_count=min(2, cfg.key_count) if cfg.key_count > 0 else 1,
                allow_boss=cfg.allow_cyber_spider,
                sky="SKY3",
                music="D_ULTIMA",
                par_time=240,
                end_game=False,
                next_map=ret_slot,
            ).normalize("doom2")
            bonuses.append(("MAP32", sp32))
        return host_idx, bonuses

    if cfg.game == "doom1" and cfg.map_count < 9:
        host_idx = min(cfg.map_count - 2, 2)
        ret_slot = cfg.map_slot_name(host_idx + 1)
        secret_slot = f"E{cfg.episode}M9"
        regular_slot_plans[host_idx].secret_next = secret_slot
        sp9 = MapSlotPlan(
            map_index=8,
            title="Secret Sanctum",
            size=cfg.size,
            theme="fortress" if cfg.episode == 1 else "hell",
            layout="concentric_citadel",
            monster_density=cfg.monster_density,
            monster_tier="heavy" if cfg.monster_density != "none" else "balanced",
            key_count=min(2, cfg.key_count) if cfg.key_count > 0 else 1,
            allow_boss=False,
            sky=default_sky_for_slot("doom1", cfg.episode, 8, 9),
            music=default_music_for_slot("doom1", cfg.episode, 8),
            par_time=210,
            end_game=False,
            next_map=ret_slot,
        ).normalize("doom1")
        bonuses.append((secret_slot, sp9))
        return host_idx, bonuses

    return None, []


def generate_umapinfo(cfg: MapConfig, maps: list[Any], slot_plans: list[MapSlotPlan]) -> str:
    """Emit UMAPINFO Rev 2.2 lump compatible with DSDA-Doom, PrBoom+, Woof, and GZDoom."""
    blocks: list[str] = []
    camp = cfg.campaign
    author = _ascii_clean(camp.author or "DoomForge").replace("\n", " ")
    backdrop = str(camp.intermission_flat or "FLOOR4_8").strip().upper()
    total = len(maps)

    for idx, gm in enumerate(maps):
        slot_name = gm.map_data.slot.upper()
        sp = slot_plans[idx] if idx < len(slot_plans) else MapSlotPlan(map_index=idx)
        title = _ascii_clean(sp.title or gm.map_data.map_title or slot_name).replace("\n", " ")
        sky = (sp.sky or default_sky_for_slot(cfg.game, cfg.episode, idx, total)).upper()
        music = (sp.music or default_music_for_slot(cfg.game, cfg.episode, idx)).upper()
        par = sp.par_time if sp.par_time > 0 else max(30, int(round((gm.map_data.stats.estimated_minutes if gm.map_data.stats else 2.5) * 60)))

        is_last = (idx == total - 1 and not sp.next_map) or sp.end_game
        lines = [
            f"map {slot_name}",
            "{",
            f'  levelname = "{title}"',
            f'  label = "{slot_name}"',
            f'  author = "{author}"',
            f'  skytexture = "{sky}"',
            f'  music = "{music}"',
            f"  partime = {par}",
        ]
        if is_last:
            lines.append("  endgame = true")
            finale = sp.intertext or camp.finale_text
            if finale:
                lines.append(f'  interbackdrop = "{backdrop}"')
                lines.append(f"  intertext = {_format_intertext_umapinfo(finale)}")
        else:
            next_slot = sp.next_map.upper() if sp.next_map else maps[idx + 1].map_data.slot.upper()
            lines.append(f'  next = "{next_slot}"')
            if sp.secret_next:
                lines.append(f'  nextsecret = "{sp.secret_next.upper()}"')
            if sp.intertext:
                lines.append(f'  interbackdrop = "{backdrop}"')
                lines.append(f"  intertext = {_format_intertext_umapinfo(sp.intertext)}")
        lines.append("}")
        blocks.append("\n".join(lines))

    return "\n\n".join(blocks) + "\n"


def generate_mapinfo(cfg: MapConfig, maps: list[Any], slot_plans: list[MapSlotPlan]) -> str:
    """Emit ZDoom / GZDoom braced MAPINFO lump."""
    camp = cfg.campaign
    author = _ascii_clean(camp.author or "DoomForge").replace("\n", " ")
    backdrop = str(camp.intermission_flat or "FLOOR4_8").strip().upper()
    total = len(maps)
    blocks: list[str] = []

    for idx, gm in enumerate(maps):
        slot_name = gm.map_data.slot.upper()
        sp = slot_plans[idx] if idx < len(slot_plans) else MapSlotPlan(map_index=idx)
        title = _ascii_clean(sp.title or gm.map_data.map_title or slot_name).replace("\n", " ")
        sky = (sp.sky or default_sky_for_slot(cfg.game, cfg.episode, idx, total)).upper()
        music = (sp.music or default_music_for_slot(cfg.game, cfg.episode, idx)).upper()
        par = sp.par_time if sp.par_time > 0 else max(30, int(round((gm.map_data.stats.estimated_minutes if gm.map_data.stats else 2.5) * 60)))
        is_last = (idx == total - 1 and not sp.next_map) or sp.end_game

        lines = [
            f'map {slot_name} "{title}"',
            "{",
            f'  author = "{author}"',
            f'  sky1 = "{sky}", 0.0',
            f'  music = "{music}"',
            f"  par = {par}",
            "  cluster = 1",
        ]
        if is_last:
            end_target = "EndGame1" if cfg.game == "doom1" else "EndGameC"
            lines.append(f'  next = "{end_target}"')
        else:
            next_slot = sp.next_map.upper() if sp.next_map else maps[idx + 1].map_data.slot.upper()
            lines.append(f'  next = "{next_slot}"')
            if sp.secret_next:
                lines.append(f'  secretnext = "{sp.secret_next.upper()}"')
        lines.append("}")
        blocks.append("\n".join(lines))

    finale_lines = [_ascii_clean(ln).strip() for ln in (camp.finale_text or "").splitlines() if ln.strip()]
    if finale_lines:
        exittext = ",\n    ".join(f'"{ln}"' for ln in finale_lines)
        blocks.append(
            "\n".join([
                "clusterdef 1",
                "{",
                f'  flat = "{backdrop}"',
                f"  exittext = {exittext}",
                "}",
            ])
        )
    return "\n\n".join(blocks) + "\n"


def generate_zmapinfo(cfg: MapConfig, maps: list[Any], slot_plans: list[MapSlotPlan] | None = None) -> str:
    """Emit GZDoom-native ZMAPINFO lump with intermission story screens and UDMF map metadata."""
    camp = cfg.campaign
    author = _ascii_clean(camp.author or "DoomForge").replace("\n", " ")
    backdrop = str(camp.intermission_flat or "FLOOR4_8").strip().upper()
    total = len(maps)
    plans = slot_plans or []
    blocks: list[str] = []

    for idx, gm in enumerate(maps):
        slot_name = gm.map_data.slot.upper()
        sp = plans[idx] if (idx < len(plans) and plans[idx] is not None) else MapSlotPlan(map_index=idx)
        title = _ascii_clean(sp.title or gm.map_data.map_title or slot_name).replace("\n", " ")
        sky = (sp.sky or default_sky_for_slot(cfg.game, cfg.episode, idx, total)).upper()
        music = (sp.music or default_music_for_slot(cfg.game, cfg.episode, idx)).upper()
        par = sp.par_time if sp.par_time > 0 else max(30, int(round((gm.map_data.stats.estimated_minutes if gm.map_data.stats else 2.5) * 60)))
        is_last = (idx == total - 1 and not sp.next_map) or sp.end_game
        lines = [
            f'map {slot_name} "{title}"',
            "{",
            f'  author = "{author}"',
            f'  sky1 = "{sky}", 0',
            f'  music = "{music}"',
            f"  par = {par}",
            "  cluster = 1",
        ]
        if is_last:
            end_target = "EndGame1" if cfg.game == "doom1" else "EndGameC"
            lines.append(f'  next = "{end_target}"')
        else:
            next_slot = sp.next_map.upper() if sp.next_map else maps[idx + 1].map_data.slot.upper()
            lines.append(f'  next = "{next_slot}"')
            if sp.secret_next:
                lines.append(f'  secretnext = "{sp.secret_next.upper()}"')
        lines.append("}")
        blocks.append("\n".join(lines))

    finale_lines = [_ascii_clean(ln).strip() for ln in (camp.finale_text or "").splitlines() if ln.strip()]
    if finale_lines:
        exittext = ",\n    ".join(f'"{ln}"' for ln in finale_lines)
        blocks.append(
            "\n".join([
                "cluster 1",
                "{",
                f'  flat = "{backdrop}"',
                f"  exittext = {exittext}",
                "}",
            ])
        )
    return "\n\n".join(blocks) + "\n"


def build_zmapinfo(cfg: MapConfig, maps: list[Any], slot_plans: list[MapSlotPlan] | None = None) -> bytes:
    """Return UTF-8 encoded ZMAPINFO lump bytes for GZDoom."""
    return generate_zmapinfo(cfg, maps, slot_plans).encode("utf-8")

