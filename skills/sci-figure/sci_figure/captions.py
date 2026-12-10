"""Figure captions from the PDF text layer: exact text, number and position."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

import pymupdf

CAPTION_START = re.compile(
    r"^\s*(?:Extended\s+Data\s+|Supplementary\s+)?(?:Fig(?:ure)?s?\.?|FIG\.?|Scheme|Chart|图|圖)\s*(S?\d+)\b",
    re.IGNORECASE)
REFERENCE_VERBS = re.compile(r"^\s*\S+\s*S?\d+\s*(?:shows?|displays?|presents?|illustrates?|depicts?|"
                             r"summari[sz]es|compares|reveals|indicates|demonstrates|and|[,;)])", re.IGNORECASE)
ALIGN_TOL = 4.0
CONTINUATION_GAP = 30.0


@dataclass
class Caption:
    number: str
    page: int
    rect: pymupdf.Rect
    text: str

    def overlaps_x(self, rect: pymupdf.Rect) -> float:
        return min(self.rect.x1, rect.x1) - max(self.rect.x0, rect.x0)

    def overlaps_y(self, rect: pymupdf.Rect) -> float:
        return min(self.rect.y1, rect.y1) - max(self.rect.y0, rect.y0)


@dataclass
class _Block:
    rect: pymupdf.Rect
    text: str
    size: float
    bold: bool


def body_font_size(doc: pymupdf.Document) -> float:
    sizes: Counter[float] = Counter()
    for page in doc:
        for block in _blocks(page):
            sizes[round(block.size, 1)] += len(block.text)
    return sizes.most_common(1)[0][0] if sizes else 10.0


def find_captions(page: pymupdf.Page, body_size: float) -> list[Caption]:
    blocks = _blocks(page)
    captions: list[Caption] = []
    used: set[int] = set()
    for i, block in enumerate(blocks):
        match = CAPTION_START.match(block.text)
        if not match or not _looks_like_caption(block, body_size):
            continue
        rect, text = pymupdf.Rect(block.rect), block.text
        for j in _continuations(blocks, i, used):
            rect |= blocks[j].rect
            text = f"{text} {blocks[j].text}"
            used.add(j)
        captions.append(Caption(match.group(1), page.number, rect, _clean(text)))
    return captions


def _looks_like_caption(block: _Block, body_size: float) -> bool:
    """Separates captions from body sentences that merely start with 'Figure 5 shows ...'."""
    if REFERENCE_VERBS.match(block.text):
        return False
    return block.bold or block.size < body_size - 0.3 or bool(
        re.match(r"^\s*\S+\s*S?\d+\s*[|:.]", block.text))


def _continuations(blocks: list[_Block], index: int, used: set[int]) -> list[int]:
    """Caption text that flows into the neighbouring column at the same top edge."""
    head = blocks[index]
    out = []
    for j, other in enumerate(blocks):
        if j == index or j in used or CAPTION_START.match(other.text):
            continue
        same_top = abs(other.rect.y0 - head.rect.y0) <= ALIGN_TOL
        same_type = abs(other.size - head.size) <= 0.3
        gap = max(other.rect.x0 - head.rect.x1, head.rect.x0 - other.rect.x1)
        if same_top and same_type and 0 <= gap <= CONTINUATION_GAP:
            out.append(j)
    return out


def _blocks(page: pymupdf.Page) -> list[_Block]:
    out = []
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        spans = [s for line in block.get("lines", []) for s in line["spans"] if s["text"].strip()]
        if not spans:
            continue
        lines = [" ".join(s["text"] for s in line["spans"]) for line in block["lines"]]
        first = spans[0]
        bold = bool(first["flags"] & 16) or "bold" in first["font"].lower() or first["font"].endswith(".B")
        out.append(_Block(pymupdf.Rect(block["bbox"]), _clean(" ".join(lines)), first["size"], bold))
    return out


def _clean(text: str) -> str:
    text = re.sub(r"(\w)-\s+(\w)", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip()
