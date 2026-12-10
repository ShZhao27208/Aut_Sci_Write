"""Design tokens for the single navy theme. references/layout-guide.md documents the same values."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .geometry import Box

SLIDE_W = 13.333
SLIDE_H = 7.5
MARGIN_X = 0.6

CONTENT_REGION = Box(MARGIN_X, 1.55, SLIDE_W - 2 * MARGIN_X, 5.3)
BARE_REGION = Box(MARGIN_X, 0.5, SLIDE_W - 2 * MARGIN_X, SLIDE_H - 1.0)

COLORS = {
    "primary": "1E3A5F",
    "primary_light": "3C6595",
    "ink": "15243A",
    "text": "222B36",
    "muted": "5F6B7A",
    "accent": "BF0000",
    "gold": "E8B339",
    "rule": "D4DBE4",
    "soft": "EEF3F8",
    "panel": "F6F8FB",
    "white": "FFFFFF",
    "on_dark_muted": "B8C7D9",
}

LATIN_FONT = "Arial"
EA_FONT = "微软雅黑"


@dataclass(frozen=True)
class Role:
    size: float
    min: float
    max: float
    line: float
    para: float
    bold: bool
    color: str


ROLES: dict[str, Role] = {
    "display": Role(40, 28, 54, 1.15, 0.2, True, "ink"),
    "title": Role(26, 26, 26, 1.15, 0.0, True, "ink"),
    "heading": Role(22, 16, 30, 1.2, 0.3, True, "primary"),
    "lead": Role(20, 14, 26, 1.3, 0.4, True, "ink"),
    "body": Role(18, 14, 24, 1.35, 0.5, False, "text"),
    "small": Role(14, 11, 16, 1.3, 0.4, False, "muted"),
    "label": Role(13, 12, 16, 1.2, 0.2, True, "primary"),
    "caption": Role(11, 9, 13, 1.25, 0.2, False, "muted"),
    "stat": Role(40, 24, 60, 1.0, 0.0, True, "primary"),
}
# On a primary-coloured background, roles without an explicit colour switch to these.
DARK_BG_COLORS = {"muted": "on_dark_muted", "primary": "gold"}

GAP = 0.3
BOX_PADDING = 0.25
TITLE_GAP = 0.12
CAPTION_GAP = 0.08
BULLET_INDENT_EM = 1.1
STAT_GAP = 0.06

FIGURE_MIN_H = 1.0
FIGURE_WARN_H = 1.8
IMAGE_MIN_DPI = 150

COVERAGE_WARN = 0.5
EMPTY_BAND_RATIO = 0.18
EMPTY_BAND_MIN = 0.9

_HEX = re.compile(r"^#?[0-9A-Fa-f]{6}$")


def color(name: str) -> str:
    """Token name or hex value -> 6-digit hex."""
    if name in COLORS:
        return COLORS[name]
    if _HEX.match(name):
        return name.lstrip("#").upper()
    raise ValueError(f"unknown colour {name!r}; use a token ({', '.join(COLORS)}) or #RRGGBB")
