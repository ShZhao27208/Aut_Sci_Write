"""Resolve figure refs (via sci-figure) and formulas (via matplotlib mathtext) to image files."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from PIL import Image

from .engine import Asset
from .spec import FigureNode, MathNode

MATH_DPI = 300
_SKILLS = Path(__file__).resolve().parents[3]


def cache_dir() -> Path:
    path = Path.home() / ".cache" / "aut_sci_write" / "sci-ppt"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _import_sci_figure():
    try:
        from sci_figure.extractor import FigureExtractor
    except ImportError:
        local = _SKILLS / "sci-figure"
        if not (local / "sci_figure").is_dir():
            raise
        sys.path.insert(0, str(local))
        from sci_figure.extractor import FigureExtractor
    return FigureExtractor


class FigureSource:
    """Extracts figures from the source PDF on first use and caches the PNGs by PDF hash."""

    def __init__(self, pdf: str | None, dpi: int, base_dir: Path) -> None:
        self.pdf = Path(pdf).expanduser() if pdf else None
        if self.pdf and not self.pdf.is_absolute():
            self.pdf = (base_dir / self.pdf).resolve()
        self.dpi = dpi
        self.base_dir = base_dir
        self._figures: dict[str, Path] | None = None
        self._crops: dict[tuple, Asset] = {}

    def __call__(self, node: FigureNode) -> Asset:
        if node.path:
            path = Path(node.path).expanduser()
            path = path if path.is_absolute() else (self.base_dir / path)
            if not path.is_file():
                raise FileNotFoundError(f"image not found: {path}")
            return self._crop(path, node.crop)
        figures = self.figures()
        ref = str(node.ref).strip().lower()
        if ref not in figures:
            raise KeyError(f"figure {node.ref!r} not found in the PDF; available: {', '.join(figures) or 'none'}")
        return self._crop(figures[ref], node.crop)

    def figures(self) -> dict[str, Path]:
        if self._figures is None:
            self._figures = self._extract()
        return self._figures

    def captions(self) -> dict[str, str]:
        out_dir = self._out_dir()
        index = out_dir / "captions.tsv"
        self.figures()
        if not index.is_file():
            return {}
        rows = (line.split("\t", 1) for line in index.read_text(encoding="utf-8").splitlines() if "\t" in line)
        return {k: v for k, v in rows}

    def _out_dir(self) -> Path:
        digest = hashlib.sha256(self.pdf.read_bytes()).hexdigest()[:16]
        return cache_dir() / "figures" / f"{digest}_{self.dpi}"

    def _extract(self) -> dict[str, Path]:
        if self.pdf is None:
            raise ValueError("figure refs need the deck's 'pdf' field")
        if not self.pdf.is_file():
            raise FileNotFoundError(f"source PDF not found: {self.pdf}")
        out_dir = self._out_dir()
        done = out_dir / ".complete"
        if not done.is_file():
            out_dir.mkdir(parents=True, exist_ok=True)
            FigureExtractor = _import_sci_figure()
            lines = []
            with FigureExtractor(self.pdf) as ex:
                for fig in ex.detect():
                    data, _ = ex.render(fig, dpi=self.dpi)
                    (out_dir / f"figure_{fig.number}.png").write_bytes(data)
                    lines.append(f"{fig.number.lower()}\t{fig.caption}")
            (out_dir / "captions.tsv").write_text("\n".join(lines), encoding="utf-8")
            done.touch()
        return {p.stem.removeprefix("figure_").lower(): p for p in sorted(out_dir.glob("figure_*.png"))}

    def _crop(self, path: Path, crop: tuple[float, float, float, float] | None) -> Asset:
        key = (str(path), crop)
        if key in self._crops:
            return self._crops[key]
        with Image.open(path) as im:
            w, h = im.size
            if crop:
                box = (round(crop[0] * w), round(crop[1] * h), round(crop[2] * w), round(crop[3] * h))
                digest = hashlib.sha1(f"{path}{crop}".encode()).hexdigest()[:12]
                out = cache_dir() / "crops" / f"{digest}.png"
                out.parent.mkdir(parents=True, exist_ok=True)
                if not out.is_file():
                    im.crop(box).save(out)
                path, w, h = out, box[2] - box[0], box[3] - box[1]
        if not w or not h:
            raise ValueError(f"empty image: {path}")
        asset = Asset(str(path), w, h)
        self._crops[key] = asset
        return asset


_MATH_CACHE: dict[tuple, Asset] = {}


def render_math(node: MathNode, hex_color: str) -> Asset:
    key = (node.latex, node.font_size, hex_color)
    if key in _MATH_CACHE:
        return _MATH_CACHE[key]
    digest = hashlib.sha1(repr(key).encode()).hexdigest()[:16]
    out = cache_dir() / "math" / f"{digest}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.is_file():
        _render_mathtext(node.latex, node.font_size, hex_color, out)
    with Image.open(out) as im:
        w, h = im.size
    asset = Asset(str(out), w, h, w_in=w / MATH_DPI, h_in=h / MATH_DPI)
    _MATH_CACHE[key] = asset
    return asset


def _render_mathtext(latex: str, size_pt: float, hex_color: str, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import mathtext
    from matplotlib.font_manager import FontProperties

    try:
        mathtext.math_to_image(f"${latex}$", str(out), prop=FontProperties(size=size_pt), dpi=MATH_DPI,
                               format="png", color=f"#{hex_color}")
    except ValueError as exc:
        raise ValueError(f"invalid mathtext {latex!r}: {exc}") from exc
    with Image.open(out) as im:
        im = im.convert("RGBA")
        bbox = im.getbbox()
        if bbox:
            pad = 6
            im.crop((max(bbox[0] - pad, 0), max(bbox[1] - pad, 0), min(bbox[2] + pad, im.width),
                     min(bbox[3] + pad, im.height))).save(out)
