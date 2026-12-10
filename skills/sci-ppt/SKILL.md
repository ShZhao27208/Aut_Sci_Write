---
name: sci-ppt
description: Builds academic PowerPoint decks (paper talks, journal clubs, seminar and defense slides) as editable PPTX. You read the paper and write a JSON deck spec that sets each slide's content and free layout; the tool measures every text block with real font metrics, places figures extracted from the PDF by sci-figure, and rejects any slide where content overflows or overlaps. Use when the user asks to make a PPT or slides from a paper or notes.
author: Shuo Zhao
license: AGPL-3.0-or-later
copyright: © 2026 Shuo Zhao
triggers:
  - 生成PPT
  - 做PPT
  - 制作PPT
  - 演示文稿
  - pptx
  - 汇报
  - 论文转PPT
  - 答辩PPT
  - 组会汇报
  - 文献汇报
  - 学术汇报
  - make presentation
  - create slides
  - paper to ppt
---

# Sci-PPT

You decide what every slide says and how it is laid out. The tool only measures, places, checks,
and writes the PPTX. There are no page templates: every slide is a tree of `row` / `column`
boxes holding text, figures, stats, tables and formulas, arranged however the content needs.

## Install

```bash
pip install -e ${SKILL_DIR}/../sci-figure
pip install -e ${SKILL_DIR}
```

`preview` additionally needs LibreOffice (`soffice`) and `pdftoppm`.

## Workflow

1. **Read the source.** Read the paper (or the user's notes) fully. Decide the audience and length
   with the user if unclear; 6-12 slides suits a paper talk.
2. **List figures.** `aut-sci-ppt figures paper.pdf` prints every figure number and caption that
   can be used as `{"type": "figure", "ref": "3"}`.
3. **Read `references/layout-guide.md`** for the canvas, node types, text roles and size ranges.
4. **Write `deck.json`.** One claim per slide, stated in the title. Short bullets in the
   presenter's language, numbers with units, no copied paragraphs. Arrange each slide for its
   content: a large figure with 2-4 bullets, a row of headline `stat`s, two columns for a
   comparison, a table only for real tabular data.
5. **Check:** `aut-sci-ppt check deck.json`. Every error names the node and the shortfall
   ("needs 3.10 in, has 2.40 in"). Fix it by shortening, splitting, re-weighting, or moving
   content; do not pin tiny font sizes. Treat warnings about empty space as defects too.
6. **Build:** `aut-sci-ppt build deck.json -o talk.pptx`. Errors block the build.
7. **Look:** `aut-sci-ppt preview talk.pptx` renders PNGs. View them and revise anything that
   looks crowded, empty or unbalanced. The checks catch overflow, not weak design.

## Rules

- Content comes from the source; do not invent results or numbers. Put the section, figure or
  table a slide draws on in its `source` field.
- Use `**…**` emphasis sparingly (it renders in red); one or two per slide at most.
- No arrows, emoji or decorative symbols in text. Bullets are rendered by the tool.
- Write the title as the slide's takeaway, at most about 30 Chinese characters.
- Prefer moving content to a new slide over shrinking it.

## Commands

| command | does |
|---|---|
| `aut-sci-ppt figures <pdf> [--json]` | list figure refs and captions (extracts via sci-figure, cached) |
| `aut-sci-ppt check <deck.json> [--json]` | lay out and report errors/warnings; writes nothing |
| `aut-sci-ppt build <deck.json> -o <out.pptx> [--force] [--json]` | lay out, check, write PPTX |
| `aut-sci-ppt preview <out.pptx> [-o dir] [--dpi 60]` | render slides to PNG |
| `aut-sci-ppt schema` | print the full deck JSON schema |

## License

AGPL-3.0-or-later. See the repository root `LICENSE` and `NOTICE`.
