"""Deck spec written by the agent: page content plus a free layout tree. No fixed page templates."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .theme import color

RoleName = Literal["display", "title", "heading", "lead", "body", "small", "label", "caption", "stat"]


class _Node(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight: float | None = Field(None, gt=0, description="Flexible share of the parent's free main-axis space")
    size: float | None = Field(None, gt=0, description="Fixed length in inches along the parent's main axis")
    align: Literal["left", "center", "right"] | None = None
    valign: Literal["top", "middle", "bottom"] | None = None


class TextNode(_Node):
    type: Literal["text"]
    text: str | list[str] = Field(description="One string, or several paragraphs. **x** = accent emphasis")
    role: RoleName = "body"
    bullets: Literal["dot", "num"] | None = None
    font_size: float | None = Field(None, gt=0, description="Pin the size in pt; otherwise largest that fits")
    max_font_size: float | None = Field(None, gt=0)
    min_font_size: float | None = Field(None, gt=0)
    color: str | None = None
    bold: bool | None = None

    @field_validator("text")
    @classmethod
    def _not_empty(cls, v):
        parts = [v] if isinstance(v, str) else v
        if not any(str(p).strip() for p in parts):
            raise ValueError("text must not be empty")
        return v

    @field_validator("color")
    @classmethod
    def _color(cls, v):
        if v is not None:
            color(v)
        return v

    def paragraphs(self) -> list[str]:
        parts = [self.text] if isinstance(self.text, str) else self.text
        return [str(p).strip() for p in parts if str(p).strip()]


class FigureNode(_Node):
    type: Literal["figure"]
    ref: str | None = Field(None, description="Figure number in the source PDF (e.g. '3', 'S2')")
    path: str | None = Field(None, description="Image file path, instead of ref")
    caption: str | None = Field(None, description="Caption below the image; omit for none")
    crop: tuple[float, float, float, float] | None = Field(
        None, description="Fractional crop (x0, y0, x1, y1) of the image, e.g. to show one panel")

    @model_validator(mode="after")
    def _source(self):
        if bool(self.ref) == bool(self.path):
            raise ValueError("figure needs exactly one of 'ref' or 'path'")
        if self.crop and not (0 <= self.crop[0] < self.crop[2] <= 1 and 0 <= self.crop[1] < self.crop[3] <= 1):
            raise ValueError("crop must be fractions 0 <= x0 < x1 <= 1, 0 <= y0 < y1 <= 1")
        return self


class StatNode(_Node):
    type: Literal["stat"]
    value: str
    label: str
    note: str | None = None
    value_size: float | None = Field(None, gt=0)


class TableNode(_Node):
    type: Literal["table"]
    rows: list[list[str]] = Field(min_length=1)
    header: bool = True
    font_size: float | None = Field(None, gt=0)
    col_weights: list[float] | None = None

    @model_validator(mode="after")
    def _shape(self):
        width = len(self.rows[0])
        if width == 0 or any(len(r) != width for r in self.rows):
            raise ValueError("all table rows need the same, non-zero number of cells")
        if self.col_weights and len(self.col_weights) != width:
            raise ValueError("col_weights needs one value per column")
        return self


class RuleNode(_Node):
    type: Literal["rule"]
    color: str = "rule"
    thickness: float = Field(1.0, gt=0, description="Line width in pt")


class SpacerNode(_Node):
    type: Literal["spacer"]


class MathNode(_Node):
    type: Literal["math"]
    latex: str = Field(min_length=1, description="matplotlib mathtext, without surrounding $")
    font_size: float = Field(24, gt=0)
    color: str | None = None

    @field_validator("color")
    @classmethod
    def _color(cls, v):
        if v is not None:
            color(v)
        return v


class StackNode(_Node):
    type: Literal["row", "column"]
    children: list[Node] = Field(min_length=1)
    gap: float | None = Field(None, ge=0, description="Gap between children in inches")
    justify: Literal["start", "center", "end", "space-between", "space-evenly"] = Field(
        "start", description="Where leftover main-axis space goes when no child is flexible")
    padding: float | tuple[float, float, float, float] | None = Field(None, description="Inches; or (l, t, r, b)")
    fill: str | None = None
    border: str | None = None
    accent: str | None = Field(None, description="Colour of a thin bar on the left edge")

    @field_validator("fill", "border", "accent")
    @classmethod
    def _color(cls, v):
        if v is not None:
            color(v)
        return v


Node = Annotated[TextNode | FigureNode | StatNode | TableNode | MathNode | RuleNode | SpacerNode | StackNode,
                 Field(discriminator="type")]
StackNode.model_rebuild()


class Slide(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, description="Header title; omit for a bare full-bleed slide")
    kicker: str | None = Field(None, description="Small label above the title, e.g. the section name")
    background: str = "white"
    body: Node
    source: str | None = Field(None, description="Footer source note, e.g. 'Fig. 3, Section 4.2'")
    notes: str | None = None
    number: bool | None = Field(None, description="Show the page number; default: true when titled")

    @field_validator("background")
    @classmethod
    def _bg(cls, v):
        color(v)
        return v


class Deck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = ""
    author: str = ""
    pdf: str | None = Field(None, description="Source paper; figure refs are extracted from it")
    figure_dpi: int = Field(300, ge=72, le=1200)
    slides: list[Slide] = Field(min_length=1)

