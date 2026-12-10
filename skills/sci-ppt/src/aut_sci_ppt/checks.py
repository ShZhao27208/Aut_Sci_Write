"""Post-layout checks on placed elements: bounds, overlap, and how much of the body is actually used."""

from __future__ import annotations

import numpy as np

from . import theme as T
from .geometry import Box, Element, ImageEl, Issue, LineEl, RectEl, TableEl, TextEl

GRID = 0.05
OVERLAP_TOL = 0.004


def check(slide_no: int, elements: list[Element], body: Box, titled: bool) -> tuple[list[Issue], dict]:
    issues: list[Issue] = []
    content = [e for e in elements if e.layer == "content"]
    for el in elements:
        box = _box(el)
        if box.x < -0.01 or box.y < -0.01 or box.right > T.SLIDE_W + 0.01 or box.bottom > T.SLIDE_H + 0.01:
            issues.append(Issue("error", slide_no, el.src, "runs off the slide"))
    for el in content:
        box = _ink(el)
        if (box.x < body.x - 0.02 or box.y < body.y - 0.02 or box.right > body.right + 0.02
                or box.bottom > body.bottom + 0.02):
            over = max(box.bottom - body.bottom, body.y - box.y, box.right - body.right, body.x - box.x)
            issues.append(Issue("error", slide_no, el.src, f"extends {over:.2f} in outside the body area"))
    for i, a in enumerate(content):
        for b in content[i + 1:]:
            area = _ink(a).intersection_area(_ink(b))
            if area > OVERLAP_TOL:
                issues.append(Issue("error", slide_no, a.src, f"overlaps {b.src} ({area:.2f} sq in)"))
    stats = _coverage(content, body)
    if titled and content:
        if stats["coverage"] < T.COVERAGE_WARN:
            issues.append(Issue("warn", slide_no, "body",
                                f"content fills only {stats['coverage']:.0%} of the body area; enlarge figures, "
                                f"raise text size, or merge with another slide"))
        band = stats["largest_empty_band"]
        if band >= max(T.EMPTY_BAND_MIN, T.EMPTY_BAND_RATIO * body.h):
            issues.append(Issue("warn", slide_no, "body",
                                f"{band:.2f} in tall empty band {stats['empty_band_at']}; "
                                f"distribute content or use valign/justify"))
    return issues, stats


def _coverage(content: list[Element], body: Box) -> dict:
    """Share of body cells covered by visible content, and the tallest fully empty horizontal band."""
    nx, ny = max(int(body.w / GRID), 1), max(int(body.h / GRID), 1)
    grid = np.zeros((ny, nx), dtype=bool)
    for el in content:
        b = _ink(el)
        x0 = int(max((b.x - body.x) / GRID, 0))
        x1 = int(min((b.right - body.x) / GRID + 0.999, nx))
        y0 = int(max((b.y - body.y) / GRID, 0))
        y1 = int(min((b.bottom - body.y) / GRID + 0.999, ny))
        if x1 > x0 and y1 > y0:
            grid[y0:y1, x0:x1] = True
    rows = grid.any(axis=1)
    best, best_start, run, start = 0, 0, 0, 0
    for y, filled in enumerate(np.append(rows, True)):
        if not filled:
            if run == 0:
                start = y
            run += 1
        else:
            if run > best:
                best, best_start = run, start
            run = 0
    where = "at the top" if best_start == 0 else ("at the bottom" if best_start + best >= ny else "mid-slide")
    return {"coverage": float(grid.mean()), "largest_empty_band": best * GRID, "empty_band_at": where}


def _ink(el: Element) -> Box:
    if isinstance(el, TextEl):
        return el.ink()
    return _box(el)


def _box(el: Element) -> Box:
    if isinstance(el, LineEl):
        return el.box
    if isinstance(el, (RectEl, ImageEl, TextEl, TableEl)):
        return el.box
    raise TypeError(type(el))
