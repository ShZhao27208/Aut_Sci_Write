"""Page chrome around the agent's body: title band, footer rule, source note, page number."""

from __future__ import annotations

from . import theme as T
from .geometry import Box, Element, LineEl, RectEl, TextEl
from .spec import Slide
from .textfit import best_size, to_paras

HEADER_TOP = 0.36
KICKER_H = 0.3
TITLE_H = 0.5
HEADER_RULE_Y = 1.25
FOOTER_RULE_Y = 7.02
FOOTER_TEXT_Y = 7.08
FOOTER_TEXT_H = 0.26


def body_region(slide: Slide) -> Box:
    return T.CONTENT_REGION if slide.title else T.BARE_REGION


def draw(slide: Slide, page_no: int, total: int, dark: bool) -> tuple[list[Element], list[tuple[str, str]]]:
    """Chrome elements, plus (where, message) pairs for chrome text that does not fit."""
    els: list[Element] = []
    problems: list[tuple[str, str]] = []
    if slide.background != "white":
        els.append(RectEl(Box(0, 0, T.SLIDE_W, T.SLIDE_H), T.color(slide.background), layer="bg", src="background"))
    if slide.title:
        _header(slide, els, problems, dark)
    show_number = slide.number if slide.number is not None else bool(slide.title)
    if slide.title or slide.source or show_number:
        if slide.title:
            els.append(LineEl(T.MARGIN_X, FOOTER_RULE_Y, T.SLIDE_W - T.MARGIN_X, FOOTER_RULE_Y,
                              T.color("primary"), 1.0, src="footer"))
        if slide.source:
            _line(els, problems, slide.source, "small", Box(T.MARGIN_X, FOOTER_TEXT_Y, T.SLIDE_W - 2.2,
                                                            FOOTER_TEXT_H), "left", "source", dark, lo=10, hi=11)
        if show_number:
            _line(els, problems, f"{page_no} / {total}", "small",
                  Box(T.SLIDE_W - T.MARGIN_X - 1.2, FOOTER_TEXT_Y, 1.2, FOOTER_TEXT_H), "right", "page_number",
                  dark, lo=10, hi=11)
    return els, problems


def _header(slide: Slide, els, problems, dark: bool) -> None:
    width = T.SLIDE_W - 2 * T.MARGIN_X
    y = HEADER_TOP
    if slide.kicker:
        _line(els, problems, slide.kicker, "label", Box(T.MARGIN_X, y, width, KICKER_H), "left", "kicker", dark,
              lo=13, hi=14)
        y += KICKER_H
    else:
        y += 0.12
    _line(els, problems, slide.title, "title", Box(T.MARGIN_X, y, width, TITLE_H), "left", "title", dark,
          lo=20, hi=26)
    els.append(LineEl(T.MARGIN_X, HEADER_RULE_Y, T.SLIDE_W - T.MARGIN_X, HEADER_RULE_Y,
                      T.color("rule"), 0.75, src="header"))
    els.append(RectEl(Box(T.MARGIN_X, HEADER_RULE_Y - 0.03, 0.9, 0.06), T.color("gold" if dark else "primary"),
                      src="header"))


def _line(els, problems, text, role_name, box, align, where, dark, lo, hi) -> None:
    role = T.ROLES[role_name]
    color_name = None
    if dark:
        color_name = T.DARK_BG_COLORS.get(role.color, "white")
    paras = to_paras([text], None, T.color("accent"), False)
    got = best_size(paras, role, box.w, box.h, lo=lo, hi=hi, color_name=color_name, bold=None, bullets=False)
    if got is None:
        problems.append((where, f"{where} '{text[:40]}' does not fit on one line at {lo}pt; shorten it"))
        got = best_size(paras, role, box.w, 10.0, lo=lo, hi=lo, color_name=color_name, bold=None, bullets=False)
        if got is None:
            return
    y = box.y + max(box.h - got.height, 0) / 2
    els.append(TextEl(Box(box.x, y, box.w, got.height), paras, got.style, got.layout, 0.0, align, role_name,
                      layer="deco", src=where))
