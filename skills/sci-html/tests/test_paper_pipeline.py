import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401  # ensures src/ is importable without install
from sci_html.paper_pipeline import build_paper_deck_markdown, extract_paper_figures

_SCI_FIGURE = Path(__file__).resolve().parents[2] / "sci-figure"
if importlib.util.find_spec("sci_figure") is None and _SCI_FIGURE.is_dir():
    sys.path.insert(0, str(_SCI_FIGURE))
HAS_SCI_FIGURE = importlib.util.find_spec("sci_figure") is not None and \
    importlib.util.find_spec("onnxruntime") is not None


def _captioned_figure_pdf(path: Path) -> None:
    import random

    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for i in range(18):
        page.insert_text((60, 70 + i * 14), "Body text paragraph that keeps the body font size here.", fontsize=10)
    rng = random.Random(1)
    shape = page.new_shape()
    for _ in range(400):
        shape.draw_circle((rng.uniform(80, 500), rng.uniform(340, 600)), rng.uniform(2, 9))
    shape.finish(color=(0.1, 0.2, 0.6), fill=(0.3, 0.5, 0.9))
    shape.commit()
    page.draw_rect(pymupdf.Rect(70, 330, 520, 610), color=(0, 0, 0), width=1)
    page.insert_text((60, 650), "Fig. 1 Simulated scatter used as a layout test figure.", fontsize=8,
                     fontname="hebo")
    doc.save(path)


class PaperPipelineTests(unittest.TestCase):
    def test_build_paper_deck_markdown_includes_figures_and_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            figure = base / "figures" / "figure_1.png"
            figure.parent.mkdir()
            figure.write_bytes(b"placeholder")
            markdown = build_paper_deck_markdown(
                {
                    "metadata": {
                        "title": "Example Paper",
                        "authors": ["Alice A", "Bob B"],
                        "journal": "Example Journal",
                        "year": 2026,
                        "doi": "10.0000/example",
                    },
                    "core_insights": {
                        "research_problem": "A key problem is unclear.",
                        "methodology": ["The method combines extraction and rendering."],
                        "key_results": ["The result is a generated deck."],
                        "innovation": "A standalone workflow.",
                        "application": "Literature presentation.",
                        "limitations": "Manual review is still needed.",
                    },
                },
                [{"number": 1, "page": 2, "caption": "Main figure caption.", "image_path": str(figure)}],
                theme="academic-blue",
                author="Presenter",
                affiliation="Lab",
                report_date="2026-05-15",
                source_pdf=base / "paper.pdf",
                base_dir=base,
            )
            self.assertIn("title: Example Paper", markdown)
            self.assertIn("layout: section", markdown)
            self.assertIn("![Figure 1](figures/figure_1.png)", markdown)
            self.assertIn("**problem**", markdown.lower())

    def test_build_review_paper_deck_markdown_uses_review_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            markdown = build_paper_deck_markdown(
                {
                    "paper_type": "review",
                    "metadata": {
                        "title": "Example Review",
                        "authors": ["Alice A"],
                        "journal": "Review Journal",
                        "year": 2026,
                    },
                    "core_insights": {
                        "review_type": "Systematic review",
                        "review_scope": "This review maps the field.",
                        "taxonomy": ["Methods are grouped into three families."],
                        "literature_selection": "The authors searched major databases.",
                        "consensus_findings": "Most studies agree on the main trend.",
                        "controversies": "Evidence remains mixed across datasets.",
                        "evidence_quality": "Small samples limit confidence.",
                        "research_gaps": "External validation is missing.",
                        "future_directions": "Future work should standardize benchmarks.",
                    },
                },
                [],
                theme="academic-blue",
                author="Presenter",
                affiliation="Lab",
                report_date="2026-05-15",
                source_pdf=base / "review.pdf",
                base_dir=base,
            )
            self.assertIn("# Review Map", markdown)
            self.assertIn("# Evidence and Debate", markdown)
            self.assertIn("Paper Type**: Systematic review", markdown)
            self.assertIn("standardize benchmarks", markdown)


@unittest.skipUnless(HAS_SCI_FIGURE, "sci-figure or onnxruntime not installed")
class FigureExtractionTests(unittest.TestCase):
    def test_extract_paper_figures_uses_current_sci_figure_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "paper.pdf"
            _captioned_figure_pdf(pdf)
            manifest = extract_paper_figures(pdf, Path(tmp) / "figures", dpi=100)
        self.assertEqual(len(manifest), 1)
        fig = manifest[0]
        self.assertEqual((fig["number"], fig["page"]), ("1", 1))
        self.assertTrue(fig["caption"].startswith("Fig. 1"))
        self.assertTrue(fig["image_path"].endswith("figure_1.png"))


if __name__ == "__main__":
    unittest.main()
