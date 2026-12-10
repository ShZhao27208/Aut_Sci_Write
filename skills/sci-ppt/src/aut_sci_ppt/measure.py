"""Font metrics and line breaking measured from real font files."""

from __future__ import annotations

import os
import re
from functools import cache, lru_cache
from pathlib import Path

from .geometry import LineSeg, Para, TextLayout

PT_PER_IN = 72.0
_REF_PX = 200
# Office and LibreOffice wrap slightly differently from FreeType advances; this margin
# keeps the renderer from wrapping earlier than the layout engine predicted.
WIDTH_SAFETY = 1.04

_WIN = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
_FONT_FILES: dict[tuple[str, bool], list[tuple[str, int]]] = {
    ("cjk", False): [
        (str(_WIN / "msyh.ttc"), 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
        ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", 2),
        ("/System/Library/Fonts/PingFang.ttc", 0),
    ],
    ("cjk", True): [
        (str(_WIN / "msyhbd.ttc"), 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
        ("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc", 2),
        ("/System/Library/Fonts/PingFang.ttc", 0),
    ],
    ("sans", False): [
        (str(_WIN / "arial.ttf"), 0),
        ("/usr/share/fonts/truetype/msttcorefonts/Arial.ttf", 0),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
        ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
    ],
    ("sans", True): [
        (str(_WIN / "arialbd.ttf"), 0),
        ("/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf", 0),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
        ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ],
}
# Latin font name -> metric class; anything else measures as full-width CJK
_FONT_CLASS = {"Arial": "sans"}

_CJK = "\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f"
# Only ordinary whitespace breaks lines; U+00A0 keeps a number and its unit together.
# Renderers also break after a hyphen inside a word ("6-311G" -> "6-" / "311G"), so we do too.
_TOKEN_RE = re.compile(rf"[{_CJK}]|[^ \t\n\r{_CJK}-]+-+(?=[^ \t\n\r{_CJK}])|[^ \t\n\r{_CJK}]+[ \t\n\r]*|[ \t\n\r]+")
_NO_LINE_START = set("，。、；：？！）】》」』”’,.;:?!)]%")
_NO_LINE_END = set("（【《「『“‘([")


@cache
def _load(metric_class: str, bold: bool):
    from PIL import ImageFont

    for path, index in _FONT_FILES[(metric_class, bold)]:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, _REF_PX, index=index)
            except OSError:
                continue
    return None


@lru_cache(maxsize=200_000)
def _advance_em(text: str, metric_class: str, bold: bool) -> float:
    font = _load(metric_class, bold)
    if font is not None:
        return font.getlength(text) / _REF_PX
    return sum(1.0 if _is_cjk(ch) else 0.52 for ch in text)


def _is_cjk(ch: str) -> bool:
    return bool(re.match(rf"[{_CJK}]", ch))


def text_width_in(text: str, latin_font: str, size_pt: float, bold: bool = False) -> float:
    """Width in inches of a single-line string, splitting CJK and Latin glyph classes."""
    latin_class = _FONT_CLASS.get(latin_font, "cjk")
    total = 0.0
    for chunk in re.findall(rf"[{_CJK}]+|[^{_CJK}]+", text):
        cls = "cjk" if _is_cjk(chunk[0]) else latin_class
        total += _advance_em(chunk, cls, bold)
    return total * size_pt / PT_PER_IN * WIDTH_SAFETY


def _tokens(paragraph: Para) -> list[tuple[str, int]]:
    """Break opportunities as (token, run_index), applying CJK line-start/end rules."""
    tokens: list[tuple[str, int]] = []
    for ri, run in enumerate(paragraph.runs):
        for tok in _TOKEN_RE.findall(run.text):
            if tokens and tok[0] in _NO_LINE_START and tokens[-1][1] == ri:
                tokens[-1] = (tokens[-1][0] + tok, ri)
            elif tokens and tokens[-1][0][-1:] in _NO_LINE_END and tokens[-1][1] == ri:
                tokens[-1] = (tokens[-1][0] + tok, ri)
            else:
                tokens.append((tok, ri))
    return tokens


def layout_paragraphs(
    paras: tuple[Para, ...],
    width_in: float,
    size_pt: float,
    line_factor: float,
    para_space_em: float,
    latin_font: str,
    base_bold: bool,
    base_color: str,
    indent_in: float = 0.0,
) -> TextLayout:
    """Greedy line breaking with real advances. Height uses exact line pitch."""
    all_lines: list[tuple[LineSeg, ...]] = []
    counts: list[int] = []
    max_w = 0.0
    avail = max(width_in - indent_in, 0.05)
    for para in paras:
        lines, widest = _break_para(para, avail, size_pt, latin_font, base_bold, base_color)
        counts.append(len(lines))
        all_lines.extend(lines)
        max_w = max(max_w, widest + indent_in)
    pitch = size_pt * line_factor / PT_PER_IN
    gaps = max(sum(1 for c in counts if c) - 1, 0)
    height = len(all_lines) * pitch + gaps * para_space_em * size_pt / PT_PER_IN
    return TextLayout(
        lines=tuple(all_lines), height=height, max_line_width=max_w, para_line_counts=tuple(counts)
    )


def _break_para(para, avail, size_pt, latin_font, base_bold, base_color):
    lines: list[tuple[LineSeg, ...]] = []
    current: list[tuple[str, int]] = []
    cur_w = 0.0
    widest = 0.0

    def width_of(tok: str, ri: int) -> float:
        run = para.runs[ri]
        return text_width_in(tok, latin_font, size_pt, base_bold or run.bold)

    def flush():
        nonlocal current, cur_w, widest
        if current:
            widest = max(widest, cur_w)
            lines.append(_to_segments(para, current, base_bold, base_color))
        current, cur_w = [], 0.0

    for tok, ri in _tokens(para):
        w_full = width_of(tok, ri)
        w_trim = width_of(tok.rstrip(), ri) if tok != tok.rstrip() else w_full
        if current and cur_w + w_trim > avail:
            flush()
            if not tok.strip():
                continue
        if not current and w_trim > avail:
            for ch in tok:
                cw = width_of(ch, ri)
                if current and cur_w + cw > avail:
                    flush()
                current.append((ch, ri))
                cur_w += cw
            continue
        current.append((tok, ri))
        cur_w += w_full
    flush()
    return lines, widest


def _to_segments(para, tokens, base_bold, base_color) -> tuple[LineSeg, ...]:
    segs: list[LineSeg] = []
    for tok, ri in tokens:
        run = para.runs[ri]
        seg = LineSeg(tok, base_bold or run.bold, run.italic, run.color or base_color)
        if segs and (segs[-1].bold, segs[-1].italic, segs[-1].color) == (seg.bold, seg.italic, seg.color):
            segs[-1] = LineSeg(segs[-1].text + tok, seg.bold, seg.italic, seg.color)
        else:
            segs.append(seg)
    if segs:
        segs[-1] = LineSeg(segs[-1].text.rstrip(), segs[-1].bold, segs[-1].italic, segs[-1].color)
    return tuple(segs)


def metrics_backend() -> str:
    """Report which font files back the measurements (for QA reports)."""
    names = []
    for key in (("cjk", False), ("sans", False)):
        font = _load(*key)
        names.append(" ".join(font.getname()) if font else f"{key[0]}:approx")
    return ", ".join(names)
