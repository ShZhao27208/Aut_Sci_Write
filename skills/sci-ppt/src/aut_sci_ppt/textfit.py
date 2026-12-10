"""Turn text strings into paragraphs and size them against a box using real font metrics."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .geometry import Para, Run, TextLayout, TextStyle
from .measure import PT_PER_IN, layout_paragraphs, text_width_in
from .theme import BULLET_INDENT_EM, LATIN_FONT, Role, color

EPS = 1e-6
ORPHAN_RATIO = 0.15
_EMPHASIS = re.compile(r"(\*\*.+?\*\*)")
_UNIT_GAP = re.compile(r"(\d) (?=(?:[a-zA-Zµ°Å%]{1,4}|eV|nm|a\.u\.)(?:\b|[)）,，。;；]|$))")


def to_paras(texts: list[str], bullets: str | None, accent: str, base_bold: bool) -> tuple[Para, ...]:
    """`**x**` becomes a bold accent-coloured run; nothing else is interpreted."""
    paras = []
    for text in texts:
        text = _UNIT_GAP.sub("\\1\u00a0", text)
        runs = []
        for part in _EMPHASIS.split(text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                runs.append(Run(part[2:-2], bold=True, color=accent))
            else:
                runs.append(Run(part, bold=base_bold))
        paras.append(Para(tuple(runs), bullet=bullets))
    return tuple(paras)


@dataclass(frozen=True)
class Fitted:
    style: TextStyle
    layout: TextLayout
    indent: float

    @property
    def height(self) -> float:
        return self.layout.height


def style_for(role: Role, size: float, color_name: str | None, bold: bool | None) -> TextStyle:
    return TextStyle(size=size, line=role.line, para=role.para, color=color(color_name or role.color),
                     bold=role.bold if bold is None else bold)


def measure(paras: tuple[Para, ...], style: TextStyle, width: float, bullets: bool) -> tuple[TextLayout, float]:
    indent = BULLET_INDENT_EM * style.size / PT_PER_IN if bullets else 0.0
    layout = layout_paragraphs(paras, width, style.size, style.line, style.para, LATIN_FONT,
                               style.bold, style.color, indent)
    return layout, indent


def fits(layout: TextLayout, width: float, height: float) -> bool:
    return layout.height <= height + EPS and layout.max_line_width <= width + EPS


def best_size(paras, role: Role, width: float, height: float, *, lo: float, hi: float,
              color_name: str | None, bold: bool | None, bullets: bool) -> Fitted | None:
    """Largest whole-point size in [lo, hi] that fits the box; one point smaller if that removes
    a paragraph ending in a stranded one- or two-character last line."""
    size = int(hi)
    while size >= lo:
        got = _attempt(paras, role, size, width, height, color_name, bold, bullets)
        if got is not None:
            if _orphans(got, width) and size - 1 >= lo:
                smaller = _attempt(paras, role, size - 1, width, height, color_name, bold, bullets)
                if smaller is not None and _orphans(smaller, width) < _orphans(got, width):
                    return smaller
            return got
        size -= 1
    return None


def _attempt(paras, role, size, width, height, color_name, bold, bullets) -> Fitted | None:
    style = style_for(role, size, color_name, bold)
    layout, indent = measure(paras, style, width, bullets)
    return Fitted(style, layout, indent) if fits(layout, width, height) else None


def _orphans(fitted: Fitted, width: float) -> int:
    count, idx = 0, 0
    limit = (width - fitted.indent) * ORPHAN_RATIO
    for n in fitted.layout.para_line_counts:
        if n >= 2:
            last = fitted.layout.lines[idx + n - 1]
            w = sum(text_width_in(seg.text, LATIN_FONT, fitted.style.size, seg.bold) for seg in last)
            if w < limit:
                count += 1
        idx += n
    return count


def natural_height(paras, role: Role, size: float, width: float, color_name: str | None,
                   bold: bool | None, bullets: bool) -> float:
    layout, _ = measure(paras, style_for(role, size, color_name, bold), width, bullets)
    return layout.height


def min_width(paras, role: Role, size: float, bullets: bool) -> float:
    """Width of the longest unbreakable token, so a box never claims less than that."""
    style = style_for(role, size, None, None)
    layout, indent = measure(paras, style, 0.05, bullets)
    return layout.max_line_width + indent
