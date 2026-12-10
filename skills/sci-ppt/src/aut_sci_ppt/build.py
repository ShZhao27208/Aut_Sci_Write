"""Deck spec -> laid-out slides -> checks -> PPTX. Errors block output unless explicitly allowed."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import chrome
from . import theme as T
from .assets import FigureSource, render_math
from .checks import check
from .engine import Layout
from .geometry import Element, Issue
from .render import write_pptx
from .spec import Deck


@dataclass
class SlideResult:
    index: int
    elements: list[Element]
    issues: list[Issue]
    stats: dict


@dataclass
class BuildResult:
    slides: list[SlideResult] = field(default_factory=list)
    output: str | None = None

    @property
    def issues(self) -> list[Issue]:
        return [i for s in self.slides for i in s.issues]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    def report(self) -> dict:
        return {
            "ok": not self.errors,
            "output": self.output,
            "errors": [i.to_dict() for i in self.errors],
            "warnings": [i.to_dict() for i in self.issues if i.severity == "warn"],
            "slides": [{"slide": s.index, "coverage": round(s.stats.get("coverage", 0.0), 2),
                        "largest_empty_band_in": round(s.stats.get("largest_empty_band", 0.0), 2)}
                       for s in self.slides],
        }


def layout_deck(deck: Deck, base_dir: Path) -> BuildResult:
    figures = FigureSource(deck.pdf, deck.figure_dpi, base_dir)
    result = BuildResult()
    total = len(deck.slides)
    for i, slide in enumerate(deck.slides, 1):
        dark = slide.background not in ("white", "panel", "soft") and T.color(slide.background) != "FFFFFF"
        els, chrome_problems = chrome.draw(slide, i, total, dark)
        body = chrome.body_region(slide)
        placed = Layout(i, figures, render_math, dark).run(slide.body, body)
        issues = [Issue("error", i, where, msg) for where, msg in chrome_problems] + placed.issues
        all_els = els + placed.elements
        found, stats = check(i, all_els, body, bool(slide.title))
        issues += found
        result.slides.append(SlideResult(i, all_els, _dedupe(issues), stats))
    return result


def build(deck: Deck, output: str | Path, base_dir: Path, allow_errors: bool = False) -> BuildResult:
    result = layout_deck(deck, base_dir)
    if result.errors and not allow_errors:
        return result
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_pptx([(s.elements, deck.slides[s.index - 1].notes) for s in result.slides], str(out), deck.title)
    result.output = str(out)
    return result


def _dedupe(issues: list[Issue]) -> list[Issue]:
    """A child that overflows also makes every ancestor overflow; report only the innermost one."""
    errors = [i for i in issues if i.severity == "error" and i.needed is not None]
    out = []
    for issue in issues:
        if issue.severity == "error" and issue.needed is not None and any(
                other is not issue and other.where.startswith(issue.where + ".") for other in errors):
            continue
        out.append(issue)
    return out
