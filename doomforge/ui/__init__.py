"""Modular DoomForge Tkinter studio UI subpackage (Phase 23)."""

from .canvas_view import CanvasViewMixin
from .inspector import InspectorPanelMixin
from .tabs import TabsBuilderMixin
from .theme import (
    ACCENT, ACCENT_HOVER, BG_CANVAS, BG_CARD, BG_HEADER, BG_PANEL, BG_ROOT,
    BORDER, BTN_DARK, FG_MUTED, FG_PRIMARY, GOLD, OK_GREEN, BTN_DARK_ACTIVE, ThemeStyleMixin,
    _ScrollableFrame, _choose_font,
)
