"""Renderer-neutral slide elements, all lengths in inches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Layer = Literal["bg", "deco", "content"]
Align = Literal["left", "center", "right"]
VAlign = Literal["top", "middle", "bottom"]


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def inset(self, left: float, top: float, right: float, bottom: float) -> Box:
        return Box(self.x + left, self.y + top, max(self.w - left - right, 0.0), max(self.h - top - bottom, 0.0))

    def intersection_area(self, other: Box) -> float:
        dx = min(self.right, other.right) - max(self.x, other.x)
        dy = min(self.bottom, other.bottom) - max(self.y, other.y)
        return dx * dy if dx > 0 and dy > 0 else 0.0


@dataclass(frozen=True)
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    color: str | None = None


@dataclass(frozen=True)
class Para:
    runs: tuple[Run, ...]
    bullet: Literal["dot", "num"] | None = None


@dataclass(frozen=True)
class TextStyle:
    size: float
    line: float
    para: float
    color: str
    bold: bool = False


@dataclass(frozen=True)
class LineSeg:
    text: str
    bold: bool
    italic: bool
    color: str


@dataclass(frozen=True)
class TextLayout:
    lines: tuple[tuple[LineSeg, ...], ...]
    height: float
    max_line_width: float
    para_line_counts: tuple[int, ...] = ()


@dataclass
class RectEl:
    box: Box
    fill: str | None
    line_color: str | None = None
    shape: Literal["rect", "oval"] = "rect"
    layer: Layer = "deco"
    src: str = ""


@dataclass
class LineEl:
    x1: float
    y1: float
    x2: float
    y2: float
    color: str
    width_pt: float = 1.0
    layer: Layer = "deco"
    src: str = ""

    @property
    def box(self) -> Box:
        return Box(min(self.x1, self.x2), min(self.y1, self.y2), abs(self.x2 - self.x1), abs(self.y2 - self.y1))


@dataclass
class TextEl:
    box: Box
    paras: tuple[Para, ...]
    style: TextStyle
    layout: TextLayout
    indent: float = 0.0
    align: Align = "left"
    role: str = "body"
    layer: Layer = "content"
    src: str = ""

    def ink(self) -> Box:
        w = self.layout.max_line_width
        x = self.box.x if self.align == "left" else (
            self.box.x + (self.box.w - w) / 2 if self.align == "center" else self.box.right - w)
        return Box(x, self.box.y, w, self.layout.height)


@dataclass
class ImageEl:
    box: Box
    path: str
    px_w: int
    px_h: int
    layer: Layer = "content"
    src: str = ""


@dataclass
class TableCell:
    paras: tuple[Para, ...]
    layout: TextLayout


@dataclass
class TableEl:
    box: Box
    col_widths: list[float]
    row_heights: list[float]
    cells: list[list[TableCell]]
    style: TextStyle
    header: bool
    pad_x: float
    pad_y: float
    layer: Layer = "content"
    src: str = ""


Element = RectEl | LineEl | TextEl | ImageEl | TableEl


@dataclass(frozen=True)
class Issue:
    severity: Literal["error", "warn"]
    slide: int
    where: str
    message: str
    needed: float | None = None
    available: float | None = None
    fits_at: float | None = None

    def format(self) -> str:
        extra = []
        if self.needed is not None and self.available is not None:
            extra.append(f"needs {self.needed:.2f} in, has {self.available:.2f} in")
        if self.fits_at is not None:
            extra.append(f"fits at {self.fits_at:g}pt")
        tail = f" ({'; '.join(extra)})" if extra else ""
        return f"[{self.severity}] slide {self.slide} {self.where}: {self.message}{tail}"

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}
