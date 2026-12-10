"""Tests for the deck spec, layout engine, checks and PPTX output."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PIL import Image  # noqa: E402
from pptx import Presentation  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from aut_sci_ppt.build import build, layout_deck  # noqa: E402
from aut_sci_ppt.geometry import ImageEl, TextEl  # noqa: E402
from aut_sci_ppt.main import main  # noqa: E402
from aut_sci_ppt.measure import _TOKEN_RE, text_width_in  # noqa: E402
from aut_sci_ppt.spec import Deck  # noqa: E402
from aut_sci_ppt.textfit import to_paras  # noqa: E402

PAPER = Path("/home/shzhao/Work/test/10.1007_s44291-026-00293-w.pdf")
LONG = "交换关联泛函的选择会显著影响 HOMO–LUMO 能隙与激发能的计算精度，需要系统比较多种泛函与分子模型"


def _deck(body: dict, title: str | None = "标题", **extra) -> Deck:
    slide = {"body": body, **extra}
    if title:
        slide["title"] = title
    return Deck.model_validate({"slides": [slide]})


def _image(tmp: str, name: str = "fig.png", size=(1600, 1000)) -> str:
    path = str(Path(tmp) / name)
    Image.new("RGB", size, "#3C6595").save(path)
    return path


class SpecTests(unittest.TestCase):
    def test_rejects_unknown_fields_colours_and_figure_without_source(self):
        with self.assertRaises(ValidationError):
            _deck({"type": "text", "text": "a", "wieght": 2})
        with self.assertRaises(ValidationError):
            _deck({"type": "text", "text": "a", "color": "bluish"})
        with self.assertRaises(ValidationError):
            _deck({"type": "figure"})
        with self.assertRaises(ValidationError):
            _deck({"type": "table", "rows": [["a", "b"], ["c"]]})

    def test_nested_tree_parses(self):
        deck = _deck({"type": "row", "children": [{"type": "text", "text": ["a", "b"]},
                                                  {"type": "column", "children": [{"type": "stat", "value": "1",
                                                                                   "label": "x"}]}]})
        self.assertEqual(deck.slides[0].body.children[1].children[0].type, "stat")


class MeasureTests(unittest.TestCase):
    def test_cjk_wider_than_latin_and_scales_linearly(self):
        cn = text_width_in("研究方法", "Arial", 20)
        self.assertGreater(cn, text_width_in("abcd", "Arial", 20))
        self.assertAlmostEqual(text_width_in("研究方法", "Arial", 40), 2 * cn, places=3)

    def test_number_and_unit_stay_together_and_hyphens_break(self):
        runs = to_paras(["差异超过 1.7 eV 与 284 nm"], None, "BF0000", False)[0].runs
        self.assertIn("1.7 eV", runs[0].text)
        self.assertEqual(_TOKEN_RE.findall("6-311G(d)"), ["6-", "311G(d)"])


class EngineTests(unittest.TestCase):
    def test_short_text_grows_instead_of_leaving_the_body_empty(self):
        result = layout_deck(_deck({"type": "column", "children": [
            {"type": "text", "role": "heading", "text": "要点"},
            {"type": "text", "bullets": "dot", "text": ["一", "二", "三"]}]}), Path.cwd())
        body = [e for e in result.slides[0].elements if isinstance(e, TextEl) and e.role == "body"]
        self.assertGreater(body[0].style.size, 18)
        self.assertEqual(result.errors, [])

    def test_overflow_is_reported_with_needed_and_available_space(self):
        result = layout_deck(_deck({"type": "text", "text": [LONG] * 30}), Path.cwd())
        err = result.errors[0]
        self.assertEqual(err.where, "body")
        self.assertGreater(err.needed, err.available)
        self.assertAlmostEqual(err.available, 5.3, places=2)

    def test_figure_keeps_aspect_ratio_and_weights_split_the_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _image(tmp)
            result = layout_deck(_deck({"type": "row", "gap": 0, "children": [
                {"type": "text", "weight": 1, "text": "说明"},
                {"type": "figure", "weight": 3, "path": path}]}), Path(tmp))
        img = next(e for e in result.slides[0].elements if isinstance(e, ImageEl))
        self.assertAlmostEqual(img.box.w / img.box.h, 1.6, places=3)
        self.assertGreater(img.box.x, 0.6 + 12.13 * 0.24)
        self.assertEqual(result.errors, [])

    def test_missing_figure_ref_lists_what_exists(self):
        deck = _deck({"type": "figure", "path": "/nonexistent.png"})
        self.assertIn("image not found", layout_deck(deck, Path.cwd()).errors[0].message)

    def test_overlong_title_is_an_error(self):
        result = layout_deck(_deck({"type": "text", "text": "a"}, title=LONG * 2), Path.cwd())
        self.assertTrue(any(e.where == "title" for e in result.errors))


class CheckTests(unittest.TestCase):
    def test_text_pinned_small_at_the_top_warns_about_empty_space(self):
        result = layout_deck(_deck({"type": "column", "children": [
            {"type": "text", "font_size": 16, "text": "一行"}, {"type": "spacer", "weight": 1}]}), Path.cwd())
        messages = " ".join(w.message for w in result.issues if w.severity == "warn")
        self.assertIn("empty band", messages)
        self.assertIn("fills only", messages)


class BuildTests(unittest.TestCase):
    def test_build_writes_native_text_and_blocks_on_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a.pptx"
            ok = build(_deck({"type": "text", "bullets": "num", "text": ["**关键** 结果", "第二点"]}), out,
                       Path(tmp))
            self.assertEqual(ok.output, str(out))
            texts = [sh.text_frame.text for sh in Presentation(out).slides[0].shapes if sh.has_text_frame]
            self.assertTrue(any("关键 结果" in t for t in texts))
            bad = build(_deck({"type": "text", "text": [LONG] * 30}), Path(tmp) / "b.pptx", Path(tmp))
            self.assertIsNone(bad.output)
            self.assertFalse((Path(tmp) / "b.pptx").exists())

    def test_cli_check_returns_nonzero_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "deck.json"
            spec.write_text(json.dumps({"slides": [{"title": "t", "body": {"type": "text", "text": [LONG] * 30}}]}),
                            encoding="utf-8")
            self.assertEqual(main(["check", str(spec)]), 1)


@unittest.skipUnless(PAPER.is_file(), "test PDF not available")
class PaperTests(unittest.TestCase):
    def test_figure_refs_resolve_through_sci_figure(self):
        with tempfile.TemporaryDirectory() as tmp:
            deck = Deck.model_validate({"pdf": str(PAPER), "figure_dpi": 150, "slides": [
                {"title": "结果", "body": {"type": "row", "children": [
                    {"type": "figure", "ref": "3", "weight": 1.5, "caption": "图 3"},
                    {"type": "text", "text": ["要点一", "要点二"]}]}}]})
            result = build(deck, Path(tmp) / "p.pptx", Path(tmp))
            self.assertEqual(result.errors, [])
            img = next(e for e in result.slides[0].elements if isinstance(e, ImageEl))
            self.assertIn("figure_3", img.path)


if __name__ == "__main__":
    unittest.main()
