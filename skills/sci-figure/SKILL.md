---
name: sci-figure
description: Extracts figures from academic PDF papers as high-resolution PNG/JPG. Detects figure regions with a bundled DocLayout-YOLO model and pairs them with captions read from the PDF text layer (Fig./Figure/Supplementary/Extended Data Figure, 图). Use when user asks to "extract figure", "截取文献图片", "提取图片", "get figure from paper", "Supplementary Figure", or "Extended Data".
author: Shuo Zhao         
license: AGPL-3.0-or-later
copyright: © 2026 Shuo Zhao.
triggers:
  - 提取图片
  - 截取文献图片
  - 提取子图
  - 提取附图
  - 补充图
  - 方案图
  - 示意图
  - 图片提取
  - extract figure
  - extract subfigure
  - get figure from paper
  - Supplementary Figure
  - Extended Data
  - Scheme
  - figure extraction
---

# Sci-Figure — Scientific Figure Extractor

Extract figures from academic PDF papers as high-resolution images.

> **License note**: sci-figure is licensed under **AGPL-3.0-or-later**. It links [PyMuPDF](https://pymupdf.readthedocs.io/) (AGPL-3.0) and bundles a DocLayout-YOLO model redistributed from [zotero-figure](https://github.com/MuiseDestiny/zotero-figure) (AGPL-3.0-or-later).

## Installation

```bash
cd ${SKILL_DIR}
pip install -e .
```

This registers the `sh-sci-fig` command. The DocLayout-YOLO layout model (19 MB ONNX) ships inside the package; no download and no OCR engine are needed.

## How It Works

1. Every page is rendered at 640 px and passed through the bundled DocLayout-YOLO model (the same model and score thresholds zotero-figure uses) to find figure regions.
2. Captions are read from the PDF text layer, not OCR. A block counts as a caption only when it starts with `Fig. N` / `Figure N` / `图 N` and is set apart from body text (bold, smaller type, or a `|` `:` `.` separator), so body sentences like "Figure 5 shows ..." are ignored.
3. Each figure region is paired with the nearest caption below it; for side captions (Nature-style), with the top-aligned caption beside it. Several regions sharing one caption are merged into one figure.
4. The crop is extended to axis labels and panel letters the model box cut off, kept off its own caption, then rendered from the PDF's vector content at the requested DPI and trimmed of white margins and separator rules.

## Usage

```bash
sh-sci-fig <input.pdf> (--list | --all | -f N) [options]
```

| Option | Short | Description | Default |
|--------|-------|-------------|---------|
| `<input>` | | PDF file path | required |
| `--list` | `-l` | List detected figures with page and caption | |
| `--all` | | Extract every figure | |
| `--figure` | `-f` | Extract one figure by number (`3`, `S2`) | |
| `--subfigure` | `-s` | Panel label of the figure given by `-f` (when panels are detected) | whole figure |
| `--output` | `-o` | Output directory | `.` |
| `--dpi` | `-d` | Render resolution | 600 |
| `--format` | | `png` or `jpg` | png |
| `--json` | | Print results as JSON (number, page, bbox, caption, file) | |
| `--quiet` | `-q` | Suppress progress output | |

## Examples

```bash
sh-sci-fig paper.pdf --list
sh-sci-fig paper.pdf --all -o ./figures
sh-sci-fig paper.pdf -f 3 -d 300
sh-sci-fig paper.pdf --all --json -o ./figures
```

Output files are named `figure_<number>.png` (`figure_3c.png` for a panel). A figure number that appears twice (continued figure) gets a `_2` suffix.

## Python API

```python
from sci_figure.extractor import FigureExtractor

with FigureExtractor("paper.pdf") as ex:
    for fig in ex.detect():                 # number, page (0-based), rect (pt), caption, score, panels
        data, (w, h) = ex.render(fig, dpi=600)
        open(f"figure_{fig.number}.png", "wb").write(data)
    print(ex.unmatched)                     # captions with no detected figure region
```

## Error Handling

| Scenario | Behavior |
|----------|----------|
| Figure number not found | Exit 1, lists the detected figure numbers |
| Caption found, no figure region | Reported by `--list` and `ex.unmatched`; nothing is guessed |
| Scanned PDF without a text layer | No captions are found, so no figures are returned |
| Encrypted PDF | Exit 1 with an error |

## License

AGPL-3.0-or-later, like the rest of Aut_Sci_Write. See `LICENSE` and the repository root `NOTICE` for third-party attributions.
