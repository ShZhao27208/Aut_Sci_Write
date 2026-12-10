# aut-sci-ppt

Academic slide decks as editable PPTX, built from a JSON deck spec that an agent (or a person)
writes. Each slide is a free layout tree; the engine measures text with real font metrics,
places figures extracted from the source PDF by `sci-figure`, and refuses to write a slide whose
content overflows or overlaps.

```bash
pip install -e ../sci-figure
pip install -e .
aut-sci-ppt figures paper.pdf
aut-sci-ppt check deck.json
aut-sci-ppt build deck.json -o talk.pptx
aut-sci-ppt preview talk.pptx
```

See `SKILL.md` for the workflow and `references/layout-guide.md` for the spec format.

## Layout

- `src/aut_sci_ppt/spec.py` — deck spec (Pydantic models)
- `engine.py` — places the node tree, reports overflow with needed vs. available space
- `measure.py`, `textfit.py` — font metrics, line breaking, size fitting
- `chrome.py` — title band, footer, page number
- `checks.py` — bounds, overlap, coverage and empty-band checks
- `render.py` — native PPTX text, bullets, tables, images
- `assets.py` — figure refs via sci-figure, formulas via matplotlib mathtext
- `main.py` — CLI

License: AGPL-3.0-or-later. See the repository root `LICENSE` and `NOTICE`.
