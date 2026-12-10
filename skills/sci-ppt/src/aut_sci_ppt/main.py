"""aut-sci-ppt CLI.

    aut-sci-ppt figures paper.pdf            list figure numbers and captions available as refs
    aut-sci-ppt check deck.json              lay out and report problems, write nothing
    aut-sci-ppt build deck.json -o out.pptx  lay out, check, and write the PPTX
    aut-sci-ppt preview out.pptx             render slides to PNG (needs LibreOffice)
    aut-sci-ppt schema                       print the deck JSON schema
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pydantic import ValidationError

from .assets import FigureSource
from .build import build, layout_deck
from .spec import Deck


def _load(path: str) -> tuple[Deck, Path]:
    file = Path(path)
    data = json.loads(file.read_text(encoding="utf-8"))
    return Deck.model_validate(data), file.resolve().parent


def _print_report(result, as_json: bool) -> None:
    report = result.report()
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    for issue in result.issues:
        print(issue.format())
    status = "OK" if report["ok"] else f"{len(report['errors'])} error(s)"
    print(f"{status}, {len(report['warnings'])} warning(s), {len(result.slides)} slide(s)"
          + (f" -> {report['output']}" if report["output"] else ""))


def cmd_check(args) -> int:
    deck, base = _load(args.deck)
    result = layout_deck(deck, base)
    _print_report(result, args.json)
    return 1 if result.errors else 0


def cmd_build(args) -> int:
    deck, base = _load(args.deck)
    output = args.output or str(Path(args.deck).with_suffix(".pptx"))
    result = build(deck, output, base, allow_errors=args.force)
    _print_report(result, args.json)
    if result.errors and not args.force:
        print("not written: fix the errors above (or pass --force to write anyway)", file=sys.stderr)
        return 1
    return 0


def cmd_figures(args) -> int:
    source = FigureSource(args.pdf, args.dpi, Path.cwd())
    figures = source.figures()
    captions = source.captions()
    if args.json:
        print(json.dumps([{"ref": k, "path": str(v), "caption": captions.get(k, "")} for k, v in figures.items()],
                         ensure_ascii=False, indent=2))
        return 0
    for ref, path in figures.items():
        print(f"{ref:<6} {path}\n       {captions.get(ref, '')[:160]}")
    print(f"{len(figures)} figure(s)")
    return 0


def cmd_preview(args) -> int:
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office or not shutil.which("pdftoppm"):
        print("preview needs LibreOffice (soffice) and pdftoppm", file=sys.stderr)
        return 1
    pptx = Path(args.pptx).resolve()
    out = Path(args.output or pptx.with_suffix("")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(pptx)],
                       check=True, capture_output=True, timeout=300)
        pdf = Path(tmp) / f"{pptx.stem}.pdf"
        subprocess.run(["pdftoppm", "-r", str(args.dpi), "-png", str(pdf), str(out / "slide")], check=True,
                       timeout=300)
    pages = sorted(out.glob("slide*.png"))
    for p in pages:
        print(p)
    return 0


def cmd_schema(_args) -> int:
    print(json.dumps(Deck.model_json_schema(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aut-sci-ppt", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("check", help="lay out a deck and report problems")
    p.add_argument("deck")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("build", help="lay out, check, and write a PPTX")
    p.add_argument("deck")
    p.add_argument("-o", "--output")
    p.add_argument("--force", action="store_true", help="write even if errors remain")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_build)
    p = sub.add_parser("figures", help="list figures extractable from a PDF")
    p.add_argument("pdf")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_figures)
    p = sub.add_parser("preview", help="render a PPTX to PNG images")
    p.add_argument("pptx")
    p.add_argument("-o", "--output")
    p.add_argument("--dpi", type=int, default=60)
    p.set_defaults(func=cmd_preview)
    p = sub.add_parser("schema", help="print the deck JSON schema")
    p.set_defaults(func=cmd_schema)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ValidationError as exc:
        print(f"invalid deck spec:\n{exc}", file=sys.stderr)
        return 2
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
