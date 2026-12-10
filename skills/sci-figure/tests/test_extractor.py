"""Tests for caption parsing, figure/caption pairing, and end-to-end extraction."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image
from sci_figure.captions import body_font_size, find_captions
from sci_figure.cli import main
from sci_figure.detector import Region
from sci_figure.extractor import FigureExtractor, _best_caption, _clamp, _trim_white

TEST_DIR = Path("/home/shzhao/Work/test")
SPRINGER = TEST_DIR / "10.1007_s44291-026-00293-w.pdf"
NATURE = TEST_DIR / "10.1038_s42005-026-02850-x.pdf"


def _pdf_with_text(lines: list[tuple[float, str, float, bool]]) -> pymupdf.Document:
    """One page; each entry is (y, text, fontsize, bold)."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for y, text, size, bold in lines:
        page.insert_text((60, y), text, fontsize=size, fontname="hebo" if bold else "helv")
    return doc


class CaptionTests(unittest.TestCase):
    def test_caption_found_but_body_reference_ignored(self):
        doc = _pdf_with_text([
            (100, "Body text paragraph that is long enough to be the dominant size here.", 10, False),
            (130, "More body text paragraph that keeps the body font size at ten points.", 10, False),
            (160, "Figure 5 shows the relationship between the gap and the wavelength.", 10, False),
            (400, "Fig. 5 Relationship between the calculated gap and the wavelength.", 8, True),
        ])
        caps = find_captions(doc[0], body_font_size(doc))
        self.assertEqual([c.number for c in caps], ["5"])
        self.assertTrue(caps[0].text.startswith("Fig. 5 Relationship"))

    def test_chinese_and_supplementary_captions(self):
        doc = _pdf_with_text([
            (100, "Body text paragraph that is long enough to be the dominant size here.", 10, False),
            (300, "Fig. S2 | Supplementary measurement of the device response.", 8, False),
        ])
        caps = find_captions(doc[0], body_font_size(doc))
        self.assertEqual([c.number for c in caps], ["S2"])


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.page = pymupdf.Rect(0, 0, 595, 842)
        doc = _pdf_with_text([
            (100, "Body text paragraph that is long enough to be the dominant size here.", 10, False),
            (420, "Fig. 1 First caption under the first figure.", 8, True),
            (720, "Fig. 2 Second caption under the second figure.", 8, True),
        ])
        self.caps = find_captions(doc[0], body_font_size(doc))

    def test_figure_pairs_with_nearest_caption_below(self):
        self.assertEqual(_best_caption(pymupdf.Rect(60, 200, 500, 400), self.caps, self.page), 0)
        self.assertEqual(_best_caption(pymupdf.Rect(60, 500, 500, 700), self.caps, self.page), 1)

    def test_caption_in_between_blocks_the_farther_caption(self):
        from sci_figure.extractor import _is_below

        figure = pymupdf.Rect(60, 200, 500, 400)
        self.assertTrue(_is_below(figure, self.caps[0], self.caps, self.page))
        self.assertFalse(_is_below(figure, self.caps[1], self.caps, self.page))

    def test_crop_is_clamped_off_its_caption(self):
        cap = self.caps[0]
        rect = _clamp(pymupdf.Rect(60, 200, 500, cap.rect.y1), cap)
        self.assertLess(rect.y1, cap.rect.y0)

    def test_region_type(self):
        r = Region("figure", 0.9, pymupdf.Rect(0, 0, 10, 10))
        self.assertEqual(r.label, "figure")


class TrimTests(unittest.TestCase):
    def test_trim_removes_border_and_edge_rule(self):
        doc = pymupdf.open()
        page = doc.new_page(width=300, height=300)
        page.draw_rect(pymupdf.Rect(80, 60, 220, 180), color=(0, 0, 0), fill=(0.2, 0.4, 0.8))
        page.draw_line((10, 260), (290, 260), color=(0, 0, 0), width=0.6)
        pix = page.get_pixmap(dpi=72, alpha=False)
        image = _trim_white(pix, margin=2)
        self.assertLess(image.height, 140)
        self.assertLess(image.width, 150)


@unittest.skipUnless(SPRINGER.is_file() and NATURE.is_file(), "test PDFs not available")
class EndToEndTests(unittest.TestCase):
    def test_springer_paper_all_figures(self):
        with FigureExtractor(SPRINGER) as ex:
            figs = ex.detect()
            self.assertEqual([f.number for f in figs], ["1", "2", "3", "4", "5"])
            self.assertEqual(ex.unmatched, [])
            for f in figs:
                self.assertTrue(f.caption.startswith(f"Fig. {f.number}"))
                data, (w, h) = ex.render(f, dpi=200)
                self.assertGreater(min(w, h), 250)
                Image.open(io.BytesIO(data)).verify()

    def test_nature_paper_side_captions_and_stacked_figures(self):
        with FigureExtractor(NATURE) as ex:
            figs = ex.detect()
            self.assertEqual([f.number for f in figs], ["1", "2", "3", "4", "5", "6"])
            by_num = {f.number: f for f in figs}
            self.assertLessEqual(by_num["5"].rect.y1, by_num["6"].rect.y0 + 1)
            self.assertEqual(by_num["5"].page, by_num["6"].page)

    def test_cli_extracts_all_and_single(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main([str(SPRINGER), "--all", "-o", tmp, "-d", "150", "-q"]), 0)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()),
                             [f"figure_{n}.png" for n in range(1, 6)])
            self.assertEqual(main([str(SPRINGER), "-f", "9", "-o", tmp, "-q"]), 1)


if __name__ == "__main__":
    unittest.main()
