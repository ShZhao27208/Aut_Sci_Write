"""Placed elements -> editable PPTX. Text, bullets and tables are native PowerPoint objects."""

from __future__ import annotations

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from . import theme as T
from .geometry import Element, ImageEl, LineEl, Para, RectEl, TableEl, TextEl, TextStyle

_ALIGN = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}
_LAYER = {"bg": 0, "deco": 1, "content": 2}
_PPR_ORDER = [qn(t) for t in ("a:lnSpc", "a:spcBef", "a:spcAft", "a:buClr", "a:buSzPct", "a:buFont",
                               "a:buNone", "a:buAutoNum", "a:buChar")]


def write_pptx(slides: list[tuple[list[Element], str | None]], output: str, title: str = "") -> str:
    prs = Presentation()
    prs.slide_width = Inches(T.SLIDE_W)
    prs.slide_height = Inches(T.SLIDE_H)
    blank = prs.slide_layouts[6]
    for elements, notes in slides:
        slide = prs.slides.add_slide(blank)
        for el in sorted(elements, key=lambda e: _LAYER[e.layer]):
            _draw(slide, el)
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
    if title:
        prs.core_properties.title = title
    prs.save(output)
    return output


def _draw(slide, el: Element) -> None:
    if isinstance(el, RectEl):
        _rect(slide, el)
    elif isinstance(el, LineEl):
        c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(el.x1), Inches(el.y1), Inches(el.x2),
                                       Inches(el.y2))
        c.line.color.rgb = RGBColor.from_string(el.color)
        c.line.width = Pt(el.width_pt)
    elif isinstance(el, ImageEl):
        slide.shapes.add_picture(el.path, Inches(el.box.x), Inches(el.box.y), Inches(el.box.w), Inches(el.box.h))
    elif isinstance(el, TextEl):
        _text(slide, el)
    elif isinstance(el, TableEl):
        _table(slide, el)


def _rect(slide, el: RectEl) -> None:
    shape = MSO_SHAPE.OVAL if el.shape == "oval" else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape, Inches(el.box.x), Inches(el.box.y), Inches(el.box.w), Inches(el.box.h))
    if el.fill:
        shp.fill.solid()
        shp.fill.fore_color.rgb = RGBColor.from_string(el.fill)
    else:
        shp.fill.background()
    if el.line_color:
        shp.line.color.rgb = RGBColor.from_string(el.line_color)
        shp.line.width = Pt(0.75)
    else:
        shp.line.fill.background()
    shp.shadow.inherit = False
    # Drop the theme style reference too, otherwise LibreOffice still draws the default effect shadow.
    style = shp._element.find(qn("p:style"))
    if style is not None:
        shp._element.remove(style)


def _text(slide, el: TextEl) -> None:
    # Give the frame a little extra height: some renderers add ascent above the first line.
    tb = slide.shapes.add_textbox(Inches(el.box.x), Inches(el.box.y), Inches(el.box.w), Inches(el.box.h + 0.02))
    tf = tb.text_frame
    tf.word_wrap = len(el.layout.lines) > 1 or el.role not in ("title", "kicker", "label", "stat", "small")
    _fill_frame(tf, el.paras, el.style, el.align, el.indent)


def _fill_frame(tf, paras: tuple[Para, ...], style: TextStyle, align: str, indent: float) -> None:
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for side in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, side, Emu(0))
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = _ALIGN[align]
        pPr = p._p.get_or_add_pPr()
        # Exact points: percentage spacing would scale with each font's own ascent/descent.
        ln = etree.SubElement(pPr, qn("a:lnSpc"))
        etree.SubElement(ln, qn("a:spcPts")).set("val", str(round(style.size * style.line * 100)))
        if i and style.para:
            before = etree.SubElement(pPr, qn("a:spcBef"))
            etree.SubElement(before, qn("a:spcPts")).set("val", str(round(style.para * style.size * 100)))
        if para.bullet:
            _bullet(pPr, para.bullet, indent)
        else:
            etree.SubElement(pPr, qn("a:buNone"))
        _order(pPr)
        for run in para.runs:
            r = p.add_run()
            r.text = run.text
            _font(r, style.size, style.bold or run.bold, run.italic, run.color or style.color)


def _bullet(pPr, kind: str, indent: float) -> None:
    pPr.set("marL", str(int(Inches(indent))))
    pPr.set("indent", str(-int(Inches(indent))))
    clr = etree.SubElement(pPr, qn("a:buClr"))
    etree.SubElement(clr, qn("a:srgbClr")).set("val", T.color("primary"))
    if kind == "num":
        etree.SubElement(pPr, qn("a:buFont")).set("typeface", T.LATIN_FONT)
        etree.SubElement(pPr, qn("a:buAutoNum")).set("type", "arabicPeriod")
    else:
        etree.SubElement(pPr, qn("a:buFont")).set("typeface", T.LATIN_FONT)
        etree.SubElement(pPr, qn("a:buChar")).set("char", "•")


def _order(pPr) -> None:
    children = [c for c in pPr if c.tag in _PPR_ORDER]
    for c in children:
        pPr.remove(c)
    for c in sorted(children, key=lambda c: _PPR_ORDER.index(c.tag)):
        pPr.append(c)


def _font(run, size: float, bold: bool, italic: bool, hex_color: str) -> None:
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.color.rgb = RGBColor.from_string(hex_color)
    f.name = T.LATIN_FONT
    rPr = run._r.get_or_add_rPr()
    for tag, face in (("a:ea", T.EA_FONT), ("a:cs", T.LATIN_FONT)):
        node = rPr.find(qn(tag))
        if node is None:
            node = etree.SubElement(rPr, qn(tag))
        node.set("typeface", face)


def _table(slide, el: TableEl) -> None:
    rows, cols = len(el.cells), len(el.col_widths)
    gf = slide.shapes.add_table(rows, cols, Inches(el.box.x), Inches(el.box.y), Inches(el.box.w),
                                Inches(el.box.h))
    table = gf.table
    tbl_pr = gf._element.graphic.graphicData.tbl.tblPr
    for attr in ("bandRow", "firstRow"):
        tbl_pr.set(attr, "0")
    style_id = tbl_pr.find(qn("a:tableStyleId"))
    if style_id is not None:
        style_id.text = "{5940675A-B579-460E-94D1-54222C63F5DA}"
    for c, w in enumerate(el.col_widths):
        table.columns[c].width = Inches(w)
    for r, h in enumerate(el.row_heights):
        table.rows[r].height = Inches(h)
        for c in range(cols):
            cell = table.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(el.pad_x)
            cell.margin_top = cell.margin_bottom = Inches(el.pad_y)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            head = el.header and r == 0
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor.from_string(T.color("soft" if head else "white"))
            style = TextStyle(el.style.size, el.style.line, 0.0, T.color("ink" if head else "text"), head)
            _fill_cell(cell.text_frame, el.cells[r][c].paras, style)
            _cell_border(cell, bottom=T.color("primary" if head else "rule"))


def _fill_cell(tf, paras, style) -> None:
    tf.word_wrap = True
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        ln = etree.SubElement(pPr, qn("a:lnSpc"))
        etree.SubElement(ln, qn("a:spcPts")).set("val", str(round(style.size * style.line * 100)))
        for run in para.runs:
            r = p.add_run()
            r.text = run.text
            _font(r, style.size, style.bold or run.bold, run.italic, run.color or style.color)


def _cell_border(cell, bottom: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for tag, show in (("a:lnL", False), ("a:lnR", False), ("a:lnT", False), ("a:lnB", True)):
        ln = etree.SubElement(tcPr, qn(tag))
        ln.set("w", str(int(Pt(0.75))) if show else "0")
        if show:
            fill = etree.SubElement(ln, qn("a:solidFill"))
            etree.SubElement(fill, qn("a:srgbClr")).set("val", bottom)
        else:
            etree.SubElement(ln, qn("a:noFill"))
    # Borders must precede the cell fill in the schema.
    fills = [c for c in tcPr if c.tag in (qn("a:solidFill"), qn("a:noFill"))]
    for f in fills:
        tcPr.remove(f)
        tcPr.append(f)
