"""DoomForge — Procedural Doom I & Doom II map generator."""

__version__ = "0.1.0"
__app_name__ = "DoomForge"

from .config import MapConfig, PRESETS
from .generator import generate_map, generate_wad, GeneratedMap, GeneratedWad
from .validator import validate_wad, ValidationReport

__all__ = [
    "__version__",
    "__app_name__",
    "MapConfig",
    "PRESETS",
    "generate_map",
    "generate_wad",
    "GeneratedMap",
    "GeneratedWad",
    "validate_wad",
    "ValidationReport",
]
