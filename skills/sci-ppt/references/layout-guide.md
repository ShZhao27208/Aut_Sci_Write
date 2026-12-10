# Layout guide

You write the deck as JSON: what each slide says and how it is arranged. The engine measures every
text block with real font metrics, places it, and reports anything that does not fit. It never
shrinks text below a role's minimum, never crops or stretches a figure, and never moves your
content around to hide a problem.

## Canvas

- Slide: 13.333 x 7.5 in (16:9). Side margins 0.6 in.
- Titled slide: header (optional kicker + title) on top, footer rule with source note and page
  number at the bottom. Body area: x 0.6, y 1.55, 12.13 x 5.3 in.
- Untitled slide (no `title`): body area is x 0.6, y 0.5, 12.13 x 6.5 in, no chrome. Use it for
  the cover and the closing slide.
- Title: one line at 20-26 pt, about 30 Chinese characters at most. Write it as the slide's
  claim ("B3LYP 的综合误差最小"), not a topic label ("结果").

## Theme

Colours (use the token name or `#RRGGBB`):

| token | hex | use |
|---|---|---|
| `primary` | 1E3A5F | structure: headings, bullets, accent bars, dark slide background |
| `ink` | 15243A | titles |
| `text` | 222B36 | body |
| `muted` | 5F6B7A | captions, secondary notes |
| `accent` | BF0000 | `**emphasis**` only; at most one or two per slide |
| `gold` | E8B339 | rare highlight; accent bars on dark backgrounds |
| `rule` | D4DBE4 | divider lines |
| `soft`, `panel` | EEF3F8, F6F8FB | box fills |
| `white`, `on_dark_muted` | | text on `primary` backgrounds |

Fonts: Arial for Latin text, 微软雅黑 for Chinese. Bullets are a plain dot or number in
`primary`; no arrows or decorative symbols.

## Roles

Text size is chosen automatically: the largest whole point size in the role's range that fits
the box. Pin it with `font_size`, or narrow the range with `min_font_size` / `max_font_size`.

| role | default | range (pt) | weight | for |
|---|---:|---:|---|---|
| `display` | 40 | 28-54 | bold | cover and closing titles |
| `heading` | 22 | 16-30 | bold | block headings inside the body |
| `lead` | 20 | 14-26 | bold | the one sentence a slide must land |
| `body` | 18 | 14-24 | regular | bullets and paragraphs |
| `small` | 14 | 11-16 | regular | dense side panels, footnote-like text |
| `label` | 13 | 12-16 | bold | small uppercase-style labels, stat labels |
| `caption` | 11 | 9-13 | regular | figure captions |
| `stat` | 40 | 24-60 | bold | the number in a `stat` block |

## Nodes

Every node accepts `weight`, `size`, `align` (`left|center|right`) and `valign`
(`top|middle|bottom`).

- `row` / `column`: `children`, `gap` (in, default 0.3), `padding` (in, or `[l, t, r, b]`),
  `fill`, `border`, `accent` (thin bar on the left edge), `justify`
  (`start|center|end|space-between|space-evenly`, used when no child grows).
- `text`: `text` (string or list of paragraphs), `role`, `bullets` (`dot|num`), `color`, `bold`,
  font-size controls. `**x**` marks emphasis.
- `figure`: `ref` (figure number in the deck's `pdf`) or `path`; `caption`; `crop`
  (`[x0, y0, x1, y1]` fractions, e.g. to show one panel). Keeps aspect ratio and is centered in
  its box.
- `stat`: `value`, `label`, optional `note`, `value_size`. A big number with its label.
- `table`: `rows` (first row is the header unless `header: false`), `col_weights`,
  `font_size`. Size is chosen like text (up to 20 pt) and never splits a word across lines.
- `math`: `latex` (matplotlib mathtext, no `$`), `font_size`.
- `rule`: a divider; horizontal in a wide box, vertical in a tall one.
- `spacer`: empty space; give it `weight` or `size`.

## How space is divided

Inside a `row` or `column`, along its main axis:

1. `size` is a fixed length in inches.
2. Figures, nested stacks, spacers and anything with a `weight` are **flexible**: they share the
   leftover space in proportion to `weight` (default 1).
3. Text, stat and table blocks inside a `column` are **content-sized**: they take their natural
   height. When a column has no flexible child, all its text grows by one common factor (up to
   1.35x, never past the role maximum) so the column fills its height instead of leaving a hole.
   Side-by-side columns in a row share that factor so their type sizes match.
4. In a `row`, every child is flexible horizontally unless it has a `size`.

So `{"type": "row", "children": [{"type": "text", "weight": 1, ...}, {"type": "figure",
"weight": 1.5, ...}]}` gives the figure 60% of the width.

## Checking

```bash
aut-sci-ppt figures paper.pdf      # refs and captions you can use
aut-sci-ppt check deck.json        # lay out and report, write nothing
aut-sci-ppt build deck.json -o deck.pptx
aut-sci-ppt preview deck.pptx      # PNG per slide, for looking at the result
```

Errors block the build. Each one names the node path and the shortfall:

```
[error] slide 4 body.row[0].column[1].text[2]: body text does not fit at its 14pt minimum
        (needs 3.10 in, has 2.40 in; fits at 11pt)
```

Fix it by editing the content or the layout, not by forcing a tiny font: shorten or split the
text, give that block more `weight`, move a figure to its own slide, or switch a dense list to
two columns.

Warnings do not block the build but usually mean the slide looks empty or cramped:

- `content fills only N% of the body area`: enlarge figures, raise `max_font_size`, or merge
  this slide's content into a neighbour.
- `X in tall empty band`: content is bunched at one end; use `valign: middle` on the block,
  `justify` on the stack, or add content.
- `figure is only X in tall` / `image renders at N dpi`: give the figure more room or a larger
  source image.

Always look at `preview` output for at least the slides you changed; the checks catch overflow
and emptiness, not weak design.

## Working pattern

1. Read the paper; decide 6-12 slides. One claim per slide.
2. Run `aut-sci-ppt figures` and pick the figures that carry each claim.
3. Write the deck. Default to: big figure + 2-4 short bullets; a row of 2-3 `stat` blocks for
   headline numbers; two columns for compare/contrast; a `table` only for real tabular data.
4. `check`, fix errors and warnings, `build`, `preview`, look, revise.

## Example

```json
{
  "title": "Paper talk",
  "author": "张三",
  "pdf": "paper.pdf",
  "slides": [
    {"background": "primary", "number": false,
     "body": {"type": "column", "gap": 0, "children": [
       {"type": "spacer", "weight": 1},
       {"type": "text", "role": "display", "text": "论文标题"},
       {"type": "spacer", "size": 0.3},
       {"type": "text", "role": "lead", "color": "on_dark_muted", "text": "汇报人 · 日期"},
       {"type": "spacer", "weight": 1}]}},
    {"kicker": "核心结果", "title": "能隙随泛函中 HF 交换比例增加而增大", "source": "Fig. 3",
     "body": {"type": "row", "gap": 0.5, "children": [
       {"type": "figure", "ref": "3", "weight": 1.5, "caption": "图 3  TD-DFT 模拟吸收光谱"},
       {"type": "column", "weight": 1, "justify": "center", "children": [
         {"type": "stat", "value": "3.28–5.05 eV", "label": "能隙范围"},
         {"type": "text", "bullets": "dot", "text": ["PBEPBE 红移最大", "**MPW1PW91** 蓝移最大"]}]}]}}
  ]
}
```
