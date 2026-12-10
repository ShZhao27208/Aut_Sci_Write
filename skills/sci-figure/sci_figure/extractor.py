"""Figure extraction: layout-model regions paired with text-layer captions, rendered from the PDF."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pymupdf
from PIL import Image

from .captions import Caption, body_font_size, find_captions
from .detector import LayoutModel, Region
from .exceptions import PDFEncryptedError, SubfigureNotFoundError

if TYPE_CHECKING:
    from typing_extensions import Self

PRIMARY_SCORE = 0.25
MIN_SIDE = 30.0
PAD = 5.0
MAX_BELOW_RATIO = 0.3
MAX_SIDE_GAP_RATIO = 0.12
GROW_REACH = 10.0
GROW_LIMIT = 28.0
EDGE_BAND = 0.05
CROP_MARGIN = 3.0
MAX_PIXELS = 36_000_000
INK_KINDS = {"fill-path", "stroke-path", "fill-image", "fill-imgmask", "fill-shade"}
PANEL_LABEL = re.compile(r"^\(?([a-zA-Z])[).]?$")


@dataclass
class Panel:
    label: str
    rect: pymupdf.Rect


@dataclass
class Figure:
    number: str
    page: int
    rect: pymupdf.Rect
    caption: str
    score: float
    panels: list[Panel] = field(default_factory=list)

    @property
    def sublabels(self) -> list[str]:
        return [p.label for p in self.panels]

    def panel(self, label: str) -> Panel:
        for p in self.panels:
            if p.label == label.lower():
                return p
        raise SubfigureNotFoundError(self.number, label, self.sublabels)


class FigureExtractor:
    """Detects captioned figures on every page and crops them from the page's own vector content."""

    def __init__(self, pdf_path: str | Path, model: LayoutModel | None = None) -> None:
        self.doc = pymupdf.open(str(pdf_path))
        if self.doc.needs_pass:
            raise PDFEncryptedError(str(pdf_path))
        self.model = model or LayoutModel()
        self.body_size = body_font_size(self.doc)
        self.unmatched: list[Caption] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.doc.close()

    def detect(self) -> list[Figure]:
        figures: list[Figure] = []
        self.unmatched = []
        for page in self.doc:
            found, missed = self._page(page)
            figures.extend(found)
            self.unmatched.extend(missed)
        return _number(figures)

    def render(self, figure: Figure, dpi: int = 600, fmt: str = "png",
               panel: str | None = None) -> tuple[bytes, tuple[int, int]]:
        rect = figure.rect if panel is None else figure.panel(panel).rect
        page = self.doc[figure.page]
        clip = (rect + (-CROP_MARGIN, -CROP_MARGIN, CROP_MARGIN, CROP_MARGIN)) & page.rect
        dpi = min(dpi, int(72 * (MAX_PIXELS / max(clip.width * clip.height, 1.0)) ** 0.5))
        pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=pymupdf.csRGB, alpha=False)
        image = _trim_white(pix, margin=max(2, dpi // 60))
        return _encode(image, fmt, dpi), image.size

    def _page(self, page: pymupdf.Page) -> tuple[list[Figure], list[Caption]]:
        captions = find_captions(page, self.body_size)
        if not captions:
            return [], []
        regions = [r for r in self.model.detect(page)
                   if r.label == "figure" and min(r.rect.width, r.rect.height) >= MIN_SIDE]
        strong = _split_merged(page, [r for r in regions if r.score >= PRIMARY_SCORE], captions)
        groups = _assign(strong, captions, page.rect)
        rescue = _assign([r for r in regions if r.score < PRIMARY_SCORE], captions, page.rect)
        for i, parts in rescue.items():
            groups.setdefault(i, parts)
        ink = _PageInk(page, captions)
        figures = []
        for i, parts in groups.items():
            others = [_union([p.rect for p in g]) for j, g in groups.items() if j != i]
            figures.append(_build(page, captions[i], parts, ink, others))
        missed = [c for i, c in enumerate(captions) if i not in groups]
        return figures, missed


def _build(page: pymupdf.Page, cap: Caption, parts: list[Region], ink: _PageInk,
           others: list[pymupdf.Rect]) -> Figure:
    rect = _clamp(ink.grow(_clamp(_union([p.rect for p in parts]), cap), others), cap)
    panels = _panels(page, parts, ink, rect) if len(parts) > 1 else []
    return Figure(cap.number, page.number, rect, cap.text, max(p.score for p in parts), panels)


def _assign(subjects: list[Region], captions: list[Caption], page_rect: pymupdf.Rect) -> dict[int, list[Region]]:
    groups: dict[int, list[Region]] = {}
    for subject in sorted(subjects, key=lambda r: -r.score):
        index = _best_caption(subject.rect, captions, page_rect)
        if index is not None:
            groups.setdefault(index, []).append(subject)
    return groups


def _best_caption(rect: pymupdf.Rect, captions: list[Caption], page_rect: pymupdf.Rect) -> int | None:
    """Nearest caption below the figure wins; otherwise a top-aligned caption beside it."""
    below = [(c.rect.y0 - rect.y1, i) for i, c in enumerate(captions) if _is_below(rect, c, captions, page_rect)]
    if below:
        return min(below)[1]
    side = [(abs(c.rect.y0 - rect.y0), i) for i, c in enumerate(captions)
            if _beside(rect, c, page_rect) and abs(c.rect.y0 - rect.y0) <= max(rect.height * 0.5, 36.0)]
    return min(side)[1] if side else None


def _is_below(rect: pymupdf.Rect, cap: Caption, captions: list[Caption], page_rect: pymupdf.Rect) -> bool:
    if cap.overlaps_x(rect) <= 0 or cap.rect.y0 < rect.y1 - PAD:
        return False
    if cap.rect.y0 - rect.y1 > page_rect.height * MAX_BELOW_RATIO:
        return False
    return not any(o is not cap and o.overlaps_x(rect) > 0 and rect.y1 - PAD <= o.rect.y0 < cap.rect.y0
                   for o in captions)


def _beside(rect: pymupdf.Rect, cap: Caption, page_rect: pymupdf.Rect) -> bool:
    gap = max(cap.rect.x0 - rect.x1, rect.x0 - cap.rect.x1)
    return cap.overlaps_x(rect) <= PAD and gap <= page_rect.width * MAX_SIDE_GAP_RATIO and cap.overlaps_y(rect) > 0


def _split_merged(page: pymupdf.Page, regions: list[Region], captions: list[Caption]) -> list[Region]:
    """One detected box beside several stacked side captions is several figures; cut at the blank bands."""
    out: list[Region] = []
    for r in regions:
        side = sorted((c for c in captions if _beside(r.rect, c, page.rect)), key=lambda c: c.rect.y0)
        if len(side) < 2:
            out.append(r)
            continue
        cuts = [_blank_band(page, r.rect, a.rect.y0 + 12, b.rect.y0 + 6) for a, b in pairwise(side)]
        edges = [r.rect.y0, *cuts, r.rect.y1]
        out.extend(Region(r.label, r.score, pymupdf.Rect(r.rect.x0, y0, r.rect.x1, y1))
                   for y0, y1 in pairwise(edges) if y1 - y0 >= MIN_SIDE)
    return out


def _blank_band(page: pymupdf.Page, rect: pymupdf.Rect, lo: float, hi: float) -> float:
    clip = pymupdf.Rect(rect.x0, max(lo, rect.y0), rect.x1, min(hi, rect.y1))
    if clip.height < 2:
        return min(hi, rect.y1) - 4
    pix = page.get_pixmap(dpi=144, clip=clip, colorspace=pymupdf.csGRAY, alpha=False)
    rows = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width]
    blank = np.append((rows > 245).all(axis=1), False)
    best_len, best_mid, start = 0, None, None
    for y, is_blank in enumerate(blank):
        if is_blank and start is None:
            start = y
        elif not is_blank and start is not None:
            if y - start > best_len:
                best_len, best_mid = y - start, (start + y) / 2
            start = None
    if best_mid is None:
        return clip.y1 - 4
    return clip.y0 + best_mid * clip.height / pix.height


class _PageInk:
    """Drawn content on a page, used to pull axis labels and panel letters the model box cut off."""

    def __init__(self, page: pymupdf.Page, captions: list[Caption]) -> None:
        width, height = page.rect.width, page.rect.height
        lo, hi = height * EDGE_BAND, height * (1 - EDGE_BAND)
        self.boxes: list[pymupdf.Rect] = []
        for kind, bbox in page.get_bboxlog():
            r = pymupdf.Rect(bbox)
            if kind in INK_KINDS and r.width < 0.9 * width and r.y1 > lo and r.y0 < hi:
                self.boxes.append(r)
        self.blocked = [c.rect for c in captions]
        for x0, y0, x1, y1, text, _, kind in page.get_text("blocks"):
            if kind != 0:
                continue
            r = pymupdf.Rect(x0, y0, x1, y1)
            if len(text) > 60 or text.count("\n") > 2:
                self.blocked.append(r)
            elif r.y1 > lo and r.y0 < hi:
                self.boxes.append(r)

    def grow(self, rect: pymupdf.Rect, others: list[pymupdf.Rect]) -> pymupdf.Rect:
        blocked = self.blocked + others
        for _ in range(4):
            reach = rect + (-GROW_REACH, -GROW_REACH, GROW_REACH, GROW_REACH)
            changed = False
            for box in self.boxes:
                if not _touches(box, reach) or _inside(box, rect):
                    continue
                merged = _join(rect, box)
                if _growth(rect, merged) > GROW_LIMIT or _hits(rect, merged, blocked):
                    continue
                rect, changed = merged, True
            if not changed:
                break
        return rect


def _panels(page: pymupdf.Page, parts: list[Region], ink: _PageInk, rect: pymupdf.Rect) -> list[Panel]:
    """Panels are the separate model boxes of one figure, named by the letter printed in each."""
    words = [w for w in page.get_text("words") if PANEL_LABEL.match(w[4])]
    ordered = sorted(parts, key=lambda p: (round(p.rect.y0 / 20), p.rect.x0))
    panels = []
    for part in ordered:
        zone = part.rect + (-8, -8, 8, 8)
        labels = [w for w in words if _inside(pymupdf.Rect(w[:4]), zone)]
        if not labels:
            return []
        first = min(labels, key=lambda w: w[1] + 0.3 * w[0])
        others = [p.rect for p in ordered if p is not part]
        panels.append(Panel(PANEL_LABEL.match(first[4]).group(1).lower(), ink.grow(part.rect, others) & rect))
    return panels if len({p.label for p in panels}) == len(panels) else []


def _clamp(rect: pymupdf.Rect, cap: Caption) -> pymupdf.Rect:
    """Keep the crop off its own caption even when the model box runs into it."""
    r = pymupdf.Rect(rect)
    if cap.overlaps_x(r) > 0 and cap.rect.y0 >= r.y0 + r.height / 2:
        r.y1 = min(r.y1, cap.rect.y0 - 1)
    elif cap.rect.x1 <= r.x0 + r.width / 2:
        r.x0 = max(r.x0, cap.rect.x1 + 1)
    elif cap.rect.x0 >= r.x0 + r.width / 2:
        r.x1 = min(r.x1, cap.rect.x0 - 1)
    return r


def _number(figures: list[Figure]) -> list[Figure]:
    """Document order; a number seen twice (continued figure) gets a _2 suffix."""
    figures.sort(key=lambda f: (f.page, f.rect.y0, f.rect.x0))
    seen: dict[str, int] = {}
    for fig in figures:
        seen[fig.number] = seen.get(fig.number, 0) + 1
        if seen[fig.number] > 1:
            fig.number = f"{fig.number}_{seen[fig.number]}"
    return figures


def _union(rects: list[pymupdf.Rect]) -> pymupdf.Rect:
    out = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        out = _join(out, r)
    return out


def _join(a: pymupdf.Rect, b: pymupdf.Rect) -> pymupdf.Rect:
    return pymupdf.Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))


def _touches(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    return a.x0 <= b.x1 and b.x0 <= a.x1 and a.y0 <= b.y1 and b.y0 <= a.y1


def _inside(inner: pymupdf.Rect, outer: pymupdf.Rect) -> bool:
    return outer.x0 <= inner.x0 and inner.x1 <= outer.x1 and outer.y0 <= inner.y0 and inner.y1 <= outer.y1


def _overlap(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    dx = min(a.x1, b.x1) - max(a.x0, b.x0)
    dy = min(a.y1, b.y1) - max(a.y0, b.y0)
    return dx * dy if dx > 0 and dy > 0 else 0.0


def _growth(old: pymupdf.Rect, new: pymupdf.Rect) -> float:
    return max(old.x0 - new.x0, old.y0 - new.y0, new.x1 - old.x1, new.y1 - old.y1)


def _hits(old: pymupdf.Rect, new: pymupdf.Rect, blocked: list[pymupdf.Rect]) -> bool:
    return any(_overlap(new, f) > _overlap(old, f) + 1.0 for f in blocked)


def _trim_white(pix: pymupdf.Pixmap, margin: int, threshold: int = 245) -> Image.Image:
    rows_px = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)
    arr = np.ascontiguousarray(rows_px[:, : pix.width * 3]).reshape(pix.height, pix.width, 3)
    image = Image.fromarray(arr, "RGB")
    ink = _drop_edge_rules(arr.min(axis=2) < threshold, max_rule=max(3, margin * 2))
    rows, cols = np.where(ink.any(axis=1))[0], np.where(ink.any(axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return image
    y0, y1 = max(int(rows[0]) - margin, 0), min(int(rows[-1]) + margin + 1, pix.height)
    x0, x1 = max(int(cols[0]) - margin, 0), min(int(cols[-1]) + margin + 1, pix.width)
    return image.crop((x0, y0, x1, y1))


def _drop_edge_rules(ink: np.ndarray, max_rule: int) -> np.ndarray:
    """Blank out journal separator rules: a thin, near-full-width band at the top or bottom edge."""
    ink = ink.copy()
    width = ink.shape[1]
    for _ in range(2):
        rows = np.where(ink.any(axis=1))[0]
        if rows.size < 2:
            break
        changed = False
        for edge in (rows[-1], rows[0]):
            band = _run(rows, edge)
            if len(band) > max_rule or ink[band].any(axis=0).sum() < 0.8 * width:
                continue
            rest = np.setdiff1d(rows, band)
            gap = (rest.min() - band.max()) if edge == rows[0] else (band.min() - rest.max())
            if rest.size and gap > max_rule:
                ink[band] = False
                changed = True
        if not changed:
            break
    return ink


def _run(rows: np.ndarray, edge: int) -> np.ndarray:
    """Contiguous ink rows starting at an edge row."""
    step = -1 if edge == rows[-1] else 1
    members = [edge]
    present = set(rows.tolist())
    while members[-1] + step in present:
        members.append(members[-1] + step)
    return np.array(sorted(members))


def _encode(image: Image.Image, fmt: str, dpi: int) -> bytes:
    buf = io.BytesIO()
    if fmt in ("jpg", "jpeg"):
        image.save(buf, "JPEG", quality=95, dpi=(dpi, dpi))
    else:
        image.save(buf, "PNG", dpi=(dpi, dpi), optimize=True)
    return buf.getvalue()
