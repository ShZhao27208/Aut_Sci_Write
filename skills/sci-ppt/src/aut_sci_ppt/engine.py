"""Layout engine: places an agent-authored node tree in a box.

It never shrinks text below the role minimum, never crops or distorts images, and reports
every place where content does not fit, with the space needed versus the space available."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from . import theme as T
from .geometry import Box, Element, ImageEl, Issue, LineEl, RectEl, TableCell, TableEl, TextEl
from .measure import PT_PER_IN, text_width_in
from .spec import FigureNode, MathNode, RuleNode, SpacerNode, StackNode, StatNode, TableNode, TextNode
from .textfit import best_size, fits, measure, min_width, natural_height, style_for, to_paras

EPS = 1e-4
MAX_TEXT_SCALE = 1.35
TABLE_MAX_PT = 20
TABLE_PAD = (0.08, 0.05)


@dataclass
class Asset:
    path: str
    px_w: int
    px_h: int
    w_in: float | None = None
    h_in: float | None = None

    @property
    def aspect(self) -> float:
        return self.px_w / self.px_h


@dataclass
class Placed:
    elements: list[Element] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


Resolver = Callable[[FigureNode], Asset]
MathResolver = Callable[[MathNode, str], Asset]


class Layout:
    def __init__(self, slide_no: int, figures: Resolver, math: MathResolver, dark: bool = False) -> None:
        self.slide_no = slide_no
        self.figures = figures
        self.math = math
        self.dark = dark
        self.out = Placed()
        self._shared_scale: dict[int, float] = {}

    def run(self, node, box: Box, path: str = "body") -> Placed:
        self._place(node, box, path)
        return self.out

    # ---------- intrinsic minimum sizes ----------

    def min_len(self, node, axis: str, other: float) -> float:
        """Smallest length along `axis` ('v' or 'h') the node renders in, given its length on the other axis."""
        if node.size is not None:
            return node.size
        if isinstance(node, SpacerNode):
            return 0.0
        if isinstance(node, RuleNode):
            return node.thickness / PT_PER_IN
        if isinstance(node, StackNode):
            return self._stack_min(node, axis, other)
        if isinstance(node, FigureNode):
            return self._figure_min(node, axis, other)
        if isinstance(node, MathNode):
            asset = self._math(node, None)
            if asset is None:
                return 0.0
            return asset.h_in if axis == "v" else asset.w_in
        if axis == "h":
            return self._min_width(node)
        return self._min_height(node, other)

    def _stack_min(self, node: StackNode, axis: str, other: float) -> float:
        left, top, right, bottom = _padding(node)
        pad_axis = top + bottom if axis == "v" else left + right
        pad_other = left + right if axis == "v" else top + bottom
        inner_other = max(other - pad_other, 0.0)
        gaps = _gap(node) * (len(node.children) - 1)
        if (node.type == "column") == (axis == "v"):
            return sum(self.min_len(c, axis, inner_other) for c in node.children) + gaps + pad_axis
        if axis == "h":
            return max(self.min_len(c, "h", inner_other) for c in node.children) + pad_axis
        widths = self._lengths(node, inner_other, other_len=10.0)
        return max(self.min_len(c, "v", w) for c, w in zip(node.children, widths)) + pad_axis

    def _figure_min(self, node: FigureNode, axis: str, other: float) -> float:
        asset = self._figure(node, None)
        aspect = asset.aspect if asset else 1.5
        if axis == "v":
            return T.FIGURE_MIN_H + self._caption_block(node, other)
        return T.FIGURE_MIN_H * aspect

    def _min_height(self, node, width: float) -> float:
        if isinstance(node, TextNode):
            lo, _ = self._range(node)
            return natural_height(self._paras(node), T.ROLES[node.role], lo, width, None, node.bold,
                                  bool(node.bullets))
        if isinstance(node, StatNode):
            return self._stat_height(node, width)
        if isinstance(node, TableNode):
            size = node.font_size or T.ROLES["small"].min
            return self._table(node, width, size)[0]
        return 0.0

    def _min_width(self, node) -> float:
        if isinstance(node, TextNode):
            lo, _ = self._range(node)
            return min_width(self._paras(node), T.ROLES[node.role], lo, bool(node.bullets))
        if isinstance(node, StatNode):
            return min_width(to_paras([node.value], None, "", True), T.ROLES["stat"], T.ROLES["stat"].min, False)
        if isinstance(node, TableNode):
            return 0.6 * len(node.rows[0])
        return 0.0

    # ---------- main-axis distribution ----------

    def _lengths(self, node: StackNode, main_len: float, other_len: float) -> list[float]:
        """Main-axis length per child.

        `size` is fixed. Flexible children (see `flexible`) share the free space by weight, never below
        their minimum. Content-sized children get their preferred length; when space is short they
        shrink toward their minimum before anything is reported as overflowing."""
        axis = "v" if node.type == "column" else "h"
        children = node.children
        mins = [self.min_len(c, axis, other_len) for c in children]
        flex = [i for i, c in enumerate(children) if flexible(c, axis)]
        content = [i for i, c in enumerate(children) if c.size is None and i not in flex]
        scale = self._text_scale(node, children, content, flex, main_len, other_len) if axis == "v" else 1.0
        lengths = [0.0] * len(children)
        for i, c in enumerate(children):
            if c.size is not None:
                lengths[i] = c.size
            elif i in content:
                lengths[i] = max(self._preferred(c, axis, other_len, scale), mins[i])
        free = main_len - _gap(node) * (len(children) - 1) - sum(lengths)
        flex_min = sum(mins[i] for i in flex)
        if free < flex_min:
            deficit = flex_min - free
            slack = sum(lengths[i] - mins[i] for i in content)
            for i in content:
                give = lengths[i] - mins[i]
                lengths[i] -= deficit * give / slack if slack > deficit else give
            free = main_len - _gap(node) * (len(children) - 1) - sum(lengths)
        return _share(children, lengths, flex, mins, free)

    def _text_scale(self, node: StackNode, children, content, flex, main_len: float, other_len: float) -> float:
        """One shared growth factor for the text in a column with nothing flexible, so a sparse column
        fills its height with larger type instead of leaving a hole. Hierarchy is kept because every
        role grows by the same factor, each capped at its role maximum."""
        if id(node) in self._shared_scale:
            return self._shared_scale[id(node)]
        if flex or not any(isinstance(children[i], (TextNode, StatNode)) for i in content):
            return 1.0
        fixed = sum(c.size for c in children if c.size is not None) + _gap(node) * (len(children) - 1)
        for step in range(int((MAX_TEXT_SCALE - 1) / 0.05), -1, -1):
            k = 1 + step * 0.05
            total = fixed + sum(self._preferred(children[i], "v", other_len, k) for i in content)
            if total <= main_len + EPS:
                return k
        return 1.0

    def _share_scale(self, row: StackNode, widths: list[float], height: float) -> None:
        """Side-by-side text columns grow by the same factor, so their headings and bullets match."""
        cols = [(c, w) for c, w in zip(row.children, widths) if isinstance(c, StackNode) and c.type == "column"]
        if len(cols) < 2:
            return
        scales = []
        for col, width in cols:
            pad = _padding(col)
            inner_w, inner_h = width - pad[0] - pad[2], height - pad[1] - pad[3]
            content = [i for i, c in enumerate(col.children) if c.size is None and not flexible(c, "v")]
            flex = [i for i, c in enumerate(col.children) if flexible(c, "v")]
            scales.append(self._text_scale(col, col.children, content, flex, inner_h, inner_w))
        shared = min(scales)
        for col, _ in cols:
            self._shared_scale[id(col)] = shared

    def _preferred(self, node, axis: str, other: float, scale: float = 1.0) -> float:
        """Natural length of a content-sized node at its role's default size times `scale`."""
        if isinstance(node, MathNode):
            asset = self._math(node, None)
            return 0.0 if asset is None else (asset.h_in if axis == "v" else asset.w_in)
        if isinstance(node, RuleNode):
            return node.thickness / PT_PER_IN
        if isinstance(node, TextNode):
            role = T.ROLES[node.role]
            lo, hi = self._range(node)
            size = node.font_size or min(max(round(role.size * scale), lo), hi)
            return natural_height(self._paras(node), role, size, other, None, node.bold, bool(node.bullets))
        if isinstance(node, StatNode):
            parts = self._stat_parts(node)
            total = sum(natural_height(to_paras([t], None, "", False), T.ROLES[r],
                                       min(round(hi * scale), T.ROLES[r].max), other, None, None, False)
                        for r, t, _, hi in parts)
            return total + T.STAT_GAP * (len(parts) - 1)
        if isinstance(node, TableNode):
            return self._table(node, other, node.font_size or T.ROLES["small"].size)[0]
        return 0.0

    # ---------- placement ----------

    def _place(self, node, box: Box, path: str) -> None:
        if box.w <= EPS or box.h <= EPS:
            self._err(path, "has no space left", needed=0.01, available=0.0)
            return
        place = {StackNode: self._place_stack, TextNode: self._place_text, FigureNode: self._place_figure,
                 StatNode: self._place_stat, TableNode: self._place_table, MathNode: self._place_math,
                 RuleNode: self._place_rule, SpacerNode: lambda *a: None}[type(node)]
        place(node, box, path)

    def _place_stack(self, node: StackNode, box: Box, path: str) -> None:
        if node.fill or node.border:
            self.out.elements.append(RectEl(box, T.color(node.fill) if node.fill else None,
                                            T.color(node.border) if node.border else None, src=path))
        if node.accent:
            self.out.elements.append(RectEl(Box(box.x, box.y, 0.06, box.h), T.color(node.accent), src=path))
        inner = box.inset(*_padding(node))
        vertical = node.type == "column"
        main_len, other_len = (inner.h, inner.w) if vertical else (inner.w, inner.h)
        gap = _gap(node)
        lengths = self._lengths(node, main_len, other_len)
        if not vertical:
            self._share_scale(node, lengths, inner.h)
        used = sum(lengths) + gap * (len(lengths) - 1)
        if used > main_len + 0.01:
            self._err(path, f"{node.type} children need more {'height' if vertical else 'width'} than the box",
                      needed=used, available=main_len)
        axis = "v" if vertical else "h"
        grows = any(flexible(c, axis) for c in node.children)
        for i, (child, length, offset) in enumerate(zip(node.children, lengths,
                                                        _justify(node.justify, lengths, gap, main_len, grows))):
            sub = (Box(inner.x, inner.y + offset, inner.w, length) if vertical
                   else Box(inner.x + offset, inner.y, length, inner.h))
            self._place(child, sub, f"{path}.{node.type}[{i}]")

    def _place_text(self, node: TextNode, box: Box, path: str) -> None:
        role = T.ROLES[node.role]
        lo, hi = self._range(node)
        paras = self._paras(node)
        color_name = self._color(node.color, role.color)
        bullets = bool(node.bullets)
        got = best_size(paras, role, box.w, box.h, lo=lo, hi=hi, color_name=color_name, bold=node.bold,
                        bullets=bullets)
        if got is None:
            style = style_for(role, lo, color_name, node.bold)
            layout, indent = measure(paras, style, box.w, bullets)
            self._err(path, f"{node.role} text does not fit at its {lo:g}pt minimum", needed=layout.height,
                      available=box.h, fits_at=self._fits_at(paras, role, box, color_name, node.bold, bullets, lo))
            self.out.elements.append(TextEl(box, paras, style, layout, indent, node.align or "left", node.role,
                                            src=path))
            return
        y = _valign(box, got.height, node.valign or "top")
        self.out.elements.append(TextEl(Box(box.x, y, box.w, got.height), paras, got.style, got.layout,
                                        got.indent, node.align or "left", node.role, src=path))

    def _fits_at(self, paras, role, box, color_name, bold, bullets, lo) -> float | None:
        for size in range(int(lo) - 1, 7, -1):
            layout, _ = measure(paras, style_for(role, size, color_name, bold), box.w, bullets)
            if fits(layout, box.w, box.h):
                return float(size)
        return None

    def _place_figure(self, node: FigureNode, box: Box, path: str) -> None:
        asset = self._figure(node, path)
        if asset is None:
            return
        cap = self._caption_block(node, box.w)
        avail_h = box.h - cap
        w, h = box.w, box.w / asset.aspect
        if h > avail_h:
            h = max(avail_h, 0.0)
            w = h * asset.aspect
        if h < T.FIGURE_MIN_H - EPS:
            self._err(path, f"figure would be {h:.2f} in tall; minimum is {T.FIGURE_MIN_H} in",
                      needed=T.FIGURE_MIN_H + cap, available=box.h)
        elif h < T.FIGURE_WARN_H:
            self._warn(path, f"figure is only {h:.2f} in tall; give it more space")
        if asset.px_w / max(w, 0.01) < T.IMAGE_MIN_DPI:
            self._warn(path, f"image renders at {asset.px_w / max(w, 0.01):.0f} dpi; use a larger source")
        top = _valign(box, h + cap, node.valign or "middle")
        x = _halign(box, w, node.align or "center")
        self.out.elements.append(ImageEl(Box(x, top, w, h), asset.path, asset.px_w, asset.px_h, src=path))
        if cap:
            self._place_caption(node, Box(box.x, top + h + T.CAPTION_GAP, box.w, cap - T.CAPTION_GAP), path)

    def _caption_block(self, node: FigureNode, width: float) -> float:
        if not node.caption:
            return 0.0
        role = T.ROLES["caption"]
        paras = to_paras([node.caption], None, T.color("accent"), False)
        return natural_height(paras, role, role.size, width, None, None, False) + T.CAPTION_GAP

    def _place_caption(self, node: FigureNode, box: Box, path: str) -> None:
        role = T.ROLES["caption"]
        paras = to_paras([node.caption], None, T.color("accent"), False)
        got = best_size(paras, role, box.w, box.h + 0.01, lo=role.size, hi=role.size,
                        color_name=self._color(None, role.color), bold=None, bullets=False)
        if got:
            self.out.elements.append(TextEl(Box(box.x, box.y, box.w, got.height), paras, got.style, got.layout,
                                            0.0, "center", "caption", src=f"{path}.caption"))

    def _stat_parts(self, node: StatNode) -> list[tuple[str, str, float, float]]:
        stat = T.ROLES["stat"]
        hi = node.value_size or stat.size
        grow = min(stat.max / hi, MAX_TEXT_SCALE)
        parts = [("stat", node.value, min(stat.min, hi), hi * grow),
                 ("label", node.label, T.ROLES["label"].min, T.ROLES["label"].max)]
        if node.note:
            parts.append(("small", node.note, T.ROLES["small"].min, T.ROLES["small"].max))
        return parts

    def _stat_height(self, node: StatNode, width: float) -> float:
        parts = self._stat_parts(node)
        total = sum(natural_height(to_paras([t], None, "", False), T.ROLES[r], lo, width, None, None, False)
                    for r, t, lo, _ in parts)
        return total + T.STAT_GAP * (len(parts) - 1)

    def _place_stat(self, node: StatNode, box: Box, path: str) -> None:
        """Value, label and note scale down together (largest common factor) until the block fits."""
        parts = self._stat_parts(node)
        paras = [to_paras([t], None, T.color("accent"), False) for _, t, _, _ in parts]
        colors = [self._color(None, T.ROLES[r].color) for r, _, _, _ in parts]
        placed = None
        for step in range(41):
            k = 1 - step * 0.02
            attempt, total = [], 0.0
            for (role_name, _, lo, hi), p, c in zip(parts, paras, colors):
                role = T.ROLES[role_name]
                size = max(lo, int(hi * k))
                got = best_size(p, role, box.w, 10.0, lo=lo, hi=size, color_name=c, bold=None, bullets=False)
                if got is None or got.layout.max_line_width > box.w + EPS:
                    attempt = None
                    break
                attempt.append((p, got, role_name))
                total += got.height
            if attempt is None:
                continue
            total += T.STAT_GAP * (len(attempt) - 1)
            placed = (attempt, total)
            if total <= box.h + EPS:
                break
        if placed is None:
            self._err(path, "stat text is wider than its box", needed=self._min_width(node), available=box.w)
            return
        attempt, total = placed
        if total > box.h + 0.01:
            self._err(path, "stat block does not fit even at minimum sizes", needed=total, available=box.h)
        y = _valign(box, total, node.valign or "middle")
        for p, got, role_name in attempt:
            self.out.elements.append(TextEl(Box(box.x, y, box.w, got.height), p, got.style, got.layout, 0.0,
                                            node.align or "left", role_name, src=f"{path}.{role_name}"))
            y += got.height + T.STAT_GAP

    def _table(self, node: TableNode, width: float, size: float):
        role = T.ROLES["small"]
        weights = node.col_weights or [1.0] * len(node.rows[0])
        col_w = [width * w / sum(weights) for w in weights]
        pad_x, pad_y = TABLE_PAD
        body = style_for(role, size, self._color("text", "text"), False)
        head = style_for(role, size, self._color("ink", "ink"), True)
        rows, heights = [], []
        for r, row in enumerate(node.rows):
            style = head if node.header and r == 0 else body
            cells = []
            for c, text in enumerate(row):
                paras = to_paras([text or " "], None, T.color("accent"), style.bold)
                layout, _ = measure(paras, style, col_w[c] - 2 * pad_x, False)
                cells.append(TableCell(paras, layout))
            heights.append(max(cell.layout.height for cell in cells) + 2 * pad_y)
            rows.append(cells)
        return sum(heights), col_w, heights, rows, body

    def _place_table(self, node: TableNode, box: Box, path: str) -> None:
        hi = node.font_size or TABLE_MAX_PT
        lo = node.font_size or T.ROLES["small"].min
        size = hi
        total, col_w, heights, rows, style = self._table(node, box.w, size)
        while size > lo and (total > box.h + EPS or self._splits_words(node, col_w, size)):
            size -= 1
            total, col_w, heights, rows, style = self._table(node, box.w, size)
        if total > box.h + 0.01:
            self._err(path, f"table does not fit at {size:g}pt", needed=total, available=box.h)
        y = _valign(box, min(total, box.h), node.valign or "top")
        self.out.elements.append(TableEl(Box(box.x, y, box.w, total), col_w, heights, rows, style, node.header,
                                         *TABLE_PAD, src=path))

    def _splits_words(self, node: TableNode, col_w: list[float], size: float) -> bool:
        """True if some cell word (split on spaces only) is wider than its column at this size."""
        pad_x = TABLE_PAD[0]
        for r, row in enumerate(node.rows):
            bold = node.header and r == 0
            for c, text in enumerate(row):
                for word in str(text).split():
                    if text_width_in(word, T.LATIN_FONT, size, bold) > col_w[c] - 2 * pad_x + EPS:
                        return True
        return False

    def _place_math(self, node: MathNode, box: Box, path: str) -> None:
        asset = self._math(node, path)
        if asset is None:
            return
        w, h = asset.w_in, asset.h_in
        if w > box.w + EPS or h > box.h + EPS:
            over_h = h > box.h + EPS
            self._err(path, "formula does not fit at its font size", needed=h if over_h else w,
                      available=box.h if over_h else box.w)
        x = _halign(box, w, node.align or "center")
        y = _valign(box, h, node.valign or "middle")
        self.out.elements.append(ImageEl(Box(x, y, w, h), asset.path, asset.px_w, asset.px_h, src=path))

    def _place_rule(self, node: RuleNode, box: Box, path: str) -> None:
        c = T.color(node.color)
        if box.w >= box.h:
            y = box.y + box.h / 2
            self.out.elements.append(LineEl(box.x, y, box.right, y, c, node.thickness, src=path))
        else:
            x = box.x + box.w / 2
            self.out.elements.append(LineEl(x, box.y, x, box.bottom, c, node.thickness, src=path))

    # ---------- helpers ----------

    def _figure(self, node: FigureNode, path: str | None) -> Asset | None:
        try:
            return self.figures(node)
        except (FileNotFoundError, KeyError, ValueError, OSError) as exc:
            if path is not None:
                self._err(path, str(exc))
            return None

    def _math(self, node: MathNode, path: str | None) -> Asset | None:
        try:
            return self.math(node, T.color(self._color(node.color, "text") or "text"))
        except (ValueError, RuntimeError, OSError) as exc:
            if path is not None:
                self._err(path, f"formula failed to render: {exc}")
            return None

    def _paras(self, node: TextNode):
        return to_paras(node.paragraphs(), node.bullets, T.color("accent"), bool(node.bold))

    def _range(self, node: TextNode) -> tuple[float, float]:
        role = T.ROLES[node.role]
        if node.font_size:
            return node.font_size, node.font_size
        lo = node.min_font_size or role.min
        return lo, max(node.max_font_size or role.max, lo)

    def _color(self, explicit: str | None, role_color: str) -> str | None:
        if explicit:
            return explicit
        if not self.dark:
            return None
        return T.DARK_BG_COLORS.get(role_color, "accent" if role_color == "accent" else "white")

    def _err(self, where: str, msg: str, **kw) -> None:
        self.out.issues.append(Issue("error", self.slide_no, where, msg, **kw))

    def _warn(self, where: str, msg: str) -> None:
        self.out.issues.append(Issue("warn", self.slide_no, where, msg))


def flexible(node, axis: str) -> bool:
    """Grows into free space along `axis`. An explicit weight always makes a node flexible.

    By default figures, stacks and spacers grow; text, stat and table blocks are sized to their
    content vertically (they grow horizontally in rows); formulas and rules never grow."""
    if node.size is not None:
        return False
    if node.weight is not None:
        return True
    if isinstance(node, (RuleNode, MathNode)):
        return False
    if axis == "v" and isinstance(node, (TextNode, StatNode, TableNode)):
        return False
    if axis == "v" and isinstance(node, StackNode) and node.type == "row" and not _has_flex(node, "v"):
        return False
    if axis == "v" and isinstance(node, StackNode) and node.type == "column" and not _has_flex(node, "v"):
        return False
    return True


def _has_flex(node: StackNode, axis: str) -> bool:
    """A stack grows vertically only if something inside it can use the extra height."""
    for child in node.children:
        if isinstance(child, StackNode):
            if child.weight is not None or _has_flex(child, axis):
                return True
        elif flexible(child, axis) and not isinstance(child, SpacerNode):
            return True
    return False


def _padding(node: StackNode) -> tuple[float, float, float, float]:
    p = node.padding
    if p is None:
        p = T.BOX_PADDING if (node.fill or node.border) else 0.0
    left, top, right, bottom = (p, p, p, p) if isinstance(p, (int, float)) else p
    if node.accent:
        left = max(left, 0.3)
    return left, top, right, bottom


def _gap(node: StackNode) -> float:
    return T.GAP if node.gap is None else node.gap


def _share(children, lengths: list[float], grow: list[int], mins: list[float], free: float) -> list[float]:
    """Weighted split of free space among `grow`; a child whose share is below its minimum gets the minimum."""
    out = list(lengths)
    pending = set(grow)
    remaining = free
    while pending:
        total = sum(children[i].weight or 1.0 for i in pending)
        under = [i for i in pending if remaining * (children[i].weight or 1.0) / total < mins[i] - EPS]
        if not under:
            for i in pending:
                out[i] = max(remaining * (children[i].weight or 1.0) / total, 0.0)
            break
        for i in under:
            out[i] = mins[i]
            remaining -= mins[i]
            pending.discard(i)
    return out


def _justify(mode: str, lengths: list[float], gap: float, main_len: float, grows: bool) -> list[float]:
    leftover = 0.0 if grows else max(main_len - sum(lengths) - gap * (len(lengths) - 1), 0.0)
    n = len(lengths)
    start, extra = 0.0, 0.0
    if mode == "center":
        start = leftover / 2
    elif mode == "end":
        start = leftover
    elif mode == "space-between" and n > 1:
        extra = leftover / (n - 1)
    elif mode == "space-evenly":
        start = extra = leftover / (n + 1)
    offsets, pos = [], start
    for length in lengths:
        offsets.append(pos)
        pos += length + gap + extra
    return offsets


def _valign(box: Box, h: float, mode: str) -> float:
    if mode == "middle":
        return box.y + max(box.h - h, 0.0) / 2
    if mode == "bottom":
        return box.y + max(box.h - h, 0.0)
    return box.y


def _halign(box: Box, w: float, mode: str) -> float:
    if mode == "center":
        return box.x + max(box.w - w, 0.0) / 2
    if mode == "right":
        return box.x + max(box.w - w, 0.0)
    return box.x
