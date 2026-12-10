"""
sh-sci-fig — extract figures from academic PDFs.

Usage:
    sh-sci-fig paper.pdf --list
    sh-sci-fig paper.pdf --all -o figures/
    sh-sci-fig paper.pdf -f 2
    sh-sci-fig paper.pdf -f 2 -s c
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .detector import ModelError
from .exceptions import FigureNotFoundError, SciFigureError
from .extractor import Figure, FigureExtractor


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="sh-sci-fig", description="Extract figures from academic PDFs.")
    p.add_argument("input", help="PDF file path")
    what = p.add_mutually_exclusive_group(required=True)
    what.add_argument("-l", "--list", action="store_true", help="List detected figures")
    what.add_argument("--all", action="store_true", dest="extract_all", help="Extract every figure")
    what.add_argument("-f", "--figure", help="Figure number to extract (e.g. 3, S2)")
    p.add_argument("-s", "--subfigure", help="Panel label (a, b, c...) of the figure given by -f")
    p.add_argument("-o", "--output", default=".", help="Output directory (default: .)")
    p.add_argument("-d", "--dpi", type=int, default=600, help="Render resolution (default: 600)")
    p.add_argument("--format", default="png", choices=["png", "jpg", "jpeg"])
    p.add_argument("--json", action="store_true", help="Print results as JSON")
    p.add_argument("-q", "--quiet", action="store_true")
    args = p.parse_args(argv)
    if args.subfigure and not args.figure:
        p.error("-s/--subfigure requires -f/--figure")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pdf = Path(args.input)
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        print(f"error: not a PDF file: {pdf}", file=sys.stderr)
        return 1
    try:
        return _run(args, pdf)
    except (ModelError, SciFigureError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace, pdf: Path) -> int:
    started = time.perf_counter()
    with FigureExtractor(pdf) as extractor:
        figures = extractor.detect()
        if args.list:
            return _list(figures, extractor, args)
        chosen = figures if args.extract_all else [_find(figures, args.figure)]
        out_dir = Path(args.output)
        out_dir.mkdir(parents=True, exist_ok=True)
        results = []
        for fig in chosen:
            panel = args.subfigure.lower() if args.subfigure else None
            data, (w, h) = extractor.render(fig, dpi=args.dpi, fmt=args.format, panel=panel)
            ext = "jpg" if args.format in ("jpg", "jpeg") else "png"
            path = out_dir / f"figure_{fig.number}{panel or ''}.{ext}"
            path.write_bytes(data)
            results.append({**_summary(fig), "file": str(path), "width": w, "height": h})
            if not args.quiet and not args.json:
                print(f"{path.name}  {w}x{h}  page {fig.page + 1}  {fig.caption[:70]}")
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    elif not args.quiet:
        print(f"{len(results)} figure(s) in {time.perf_counter() - started:.1f}s -> {Path(args.output).resolve()}")
    return 0


def _list(figures: list[Figure], extractor: FigureExtractor, args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps([_summary(f) for f in figures], ensure_ascii=False, indent=2))
        return 0
    for fig in figures:
        panels = f"  panels: {','.join(fig.sublabels)}" if fig.panels else ""
        print(f"Figure {fig.number:<5} page {fig.page + 1:<3}{panels}  {fig.caption[:80]}")
    for cap in extractor.unmatched:
        print(f"Figure {cap.number:<5} page {cap.page + 1:<3}  (caption found, no figure region detected)")
    print(f"{len(figures)} figure(s)")
    return 0


def _find(figures: list[Figure], number: str) -> Figure:
    for fig in figures:
        if fig.number.lower() == str(number).lower():
            return fig
    raise FigureNotFoundError(number, [f.number for f in figures])


def _summary(fig: Figure) -> dict:
    r = fig.rect
    return {
        "number": fig.number,
        "page": fig.page + 1,
        "bbox_pt": [round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)],
        "caption": fig.caption,
        "score": round(fig.score, 3),
        "panels": fig.sublabels,
    }


if __name__ == "__main__":
    raise SystemExit(main())
