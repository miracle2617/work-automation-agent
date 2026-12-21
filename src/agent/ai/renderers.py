"""Render validated document specs into real .pptx / .xlsx / .docx files."""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any, Iterable

from agent.ai.specs import (
    BlockSpec,
    ChartSpec,
    PresentationSpec,
    SheetSpec,
    SlideSpec,
    SpreadsheetSpec,
    TableSpec,
    WordSpec,
)

FONT = "Malgun Gothic"

THEMES: dict[str, dict[str, str]] = {
    # primary, accent, dark text, light background
    "navy": {"primary": "1F3864", "accent": "2E75B6", "dark": "222A35", "light": "EAF0F8"},
    "green": {"primary": "1E5631", "accent": "4E9F3D", "dark": "1F2A22", "light": "EAF4EC"},
    "purple": {"primary": "3F2A6B", "accent": "7A5CC4", "dark": "2A2335", "light": "F0ECF8"},
    "orange": {"primary": "9C3D10", "accent": "E07B39", "dark": "33261F", "light": "FCF0E8"},
    "charcoal": {"primary": "2F3640", "accent": "E1A400", "dark": "1E2329", "light": "F0F1F3"},
    "teal": {"primary": "0B5563", "accent": "1BA098", "dark": "1A2B2E", "light": "E6F4F3"},
}

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def split_bold(text: str) -> list[tuple[str, bool]]:
    """'a **b** c' -> [('a ', False), ('b', True), (' c', False)]"""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for match in _BOLD.finditer(text):
        if match.start() > pos:
            parts.append((text[pos : match.start()], False))
        parts.append((match.group(1), True))
        pos = match.end()
    if pos < len(text):
        parts.append((text[pos:], False))
    return parts or [("", False)]


def _bullet_level(text: str) -> tuple[int, str]:
    stripped = text.lstrip()
    if stripped.startswith("- "):
        return 1, stripped[2:].strip()
    return 0, text.strip()


def _display_width(value: Any) -> int:
    text = str(value) if value is not None else ""
    return sum(2 if ord(ch) > 0x1100 else 1 for ch in text)


# ====================================================================== PPTX
def render_presentation(spec: PresentationSpec, path: Path) -> dict[str, Any]:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Inches, Pt

    theme = {k: RGBColor.from_string(v) for k, v in THEMES[spec.theme].items()}
    white = RGBColor(0xFF, 0xFF, 0xFF)
    gray = RGBColor(0x6B, 0x72, 0x80)

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    W, H = prs.slide_width, prs.slide_height
    blank = prs.slide_layouts[6]

    def set_font(run, size=None, bold=None, color=None):
        run.font.name = FONT
        rpr = run._r.get_or_add_rPr()
        for tag in ("a:ea", "a:cs"):
            el = rpr.find(qn(tag))
            if el is None:
                el = rpr.makeelement(qn(tag), {})
                rpr.append(el)
            el.set("typeface", FONT)
        if size:
            run.font.size = Pt(size)
        if bold is not None:
            run.font.bold = bold
        if color is not None:
            run.font.color.rgb = color

    def rect(slide, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE):
        box = slide.shapes.add_shape(shape, x, y, w, h)
        box.fill.solid()
        box.fill.fore_color.rgb = color
        box.line.fill.background()
        box.shadow.inherit = False
        return box

    def text(slide, x, y, w, h, value, size=18, bold=False, color=None, align=PP_ALIGN.LEFT,
             anchor=MSO_ANCHOR.TOP):
        box = slide.shapes.add_textbox(x, y, w, h)
        frame = box.text_frame
        frame.word_wrap = True
        frame.vertical_anchor = anchor
        para = frame.paragraphs[0]
        para.alignment = align
        for segment, is_bold in split_bold(value or ""):
            set_font(para.add_run(), size, bold or is_bold, color or theme["dark"])
            para.runs[-1].text = segment
        return box

    def bullets(slide, x, y, w, h, items: list[str], base_size=20):
        box = slide.shapes.add_textbox(x, y, w, h)
        frame = box.text_frame
        frame.word_wrap = True
        total_chars = sum(len(i) for i in items)
        size = base_size
        if len(items) > 6 or total_chars > 320:
            size = base_size - 4
        elif len(items) > 4 or total_chars > 220:
            size = base_size - 2
        for idx, item in enumerate(items):
            level, content = _bullet_level(item)
            para = frame.paragraphs[0] if idx == 0 else frame.add_paragraph()
            para.space_after = Pt(10 if level == 0 else 4)
            marker = para.add_run()
            marker.text = "■  " if level == 0 else "      –  "
            set_font(marker, (size - 8) if level == 0 else size - 2, False,
                     theme["accent"] if level == 0 else gray)
            for segment, is_bold in split_bold(content):
                run = para.add_run()
                run.text = segment
                set_font(run, size if level == 0 else size - 3, is_bold,
                         theme["dark"] if level == 0 else gray)
        return box

    def header(slide, title: str, number: int):
        rect(slide, 0, 0, W, Inches(0.12), theme["primary"])
        text(slide, Inches(0.6), Inches(0.35), W - Inches(1.2), Inches(0.9), title, 28, True,
             theme["primary"], anchor=MSO_ANCHOR.MIDDLE)
        rect(slide, Inches(0.6), Inches(1.25), Inches(1.2), Inches(0.06), theme["accent"])
        text(slide, W - Inches(1.2), H - Inches(0.5), Inches(0.8), Inches(0.35), str(number), 11,
             color=gray, align=PP_ALIGN.RIGHT)
        if spec.title:
            text(slide, Inches(0.6), H - Inches(0.5), Inches(8), Inches(0.35), spec.title, 10,
                 color=gray)

    def table(slide, data: TableSpec, x, y, w, max_h):
        n_rows, n_cols = len(data.rows) + 1, max(len(data.headers), 1)
        row_h = min(Inches(0.5), int(max_h / n_rows))
        shape = slide.shapes.add_table(n_rows, n_cols, x, y, w, row_h * n_rows)
        tbl = shape.table
        size = 14 if n_rows <= 6 else 12 if n_rows <= 10 else 10
        for c, head in enumerate(data.headers):
            cell = tbl.cell(0, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = theme["primary"]
            cell.text_frame.paragraphs[0].text = ""
            run = cell.text_frame.paragraphs[0].add_run()
            run.text = str(head)
            set_font(run, size, True, white)
        for r, row in enumerate(data.rows, start=1):
            for c in range(n_cols):
                value = row[c] if c < len(row) else ""
                cell = tbl.cell(r, c)
                cell.fill.solid()
                cell.fill.fore_color.rgb = theme["light"] if r % 2 == 0 else white
                para = cell.text_frame.paragraphs[0]
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    para.alignment = PP_ALIGN.RIGHT
                    value = f"{value:,}"
                run = para.add_run()
                run.text = "" if value is None else str(value)
                set_font(run, size, False, theme["dark"])

    def chart(slide, data: ChartSpec, x, y, w, h):
        chart_data = CategoryChartData()
        chart_data.categories = data.categories
        series = data.series[:1] if data.type in ("pie", "doughnut") else data.series
        for s in series:
            chart_data.add_series(s.name, s.values)
        kind = {
            "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
            "bar": XL_CHART_TYPE.BAR_CLUSTERED,
            "line": XL_CHART_TYPE.LINE_MARKERS,
            "pie": XL_CHART_TYPE.PIE,
            "doughnut": XL_CHART_TYPE.DOUGHNUT,
        }[data.type]
        graphic = slide.shapes.add_chart(kind, x, y, w, h, chart_data).chart
        graphic.font.size = Pt(12)
        graphic.font.name = FONT
        if data.title:
            graphic.has_title = True
            graphic.chart_title.text_frame.text = data.title
            for run in graphic.chart_title.text_frame.paragraphs[0].runs:
                set_font(run, 14, True, theme["dark"])
        else:
            graphic.has_title = False
        palette = [theme["primary"], theme["accent"], RGBColor(0xA5, 0xA5, 0xA5),
                   RGBColor(0xF2, 0xB1, 0x34), RGBColor(0x5B, 0x9B, 0xD5)]
        if data.type in ("pie", "doughnut"):
            graphic.has_legend = True
            graphic.legend.position = XL_LEGEND_POSITION.RIGHT
            graphic.legend.include_in_layout = False
            plot = graphic.plots[0]
            plot.has_data_labels = True
            plot.data_labels.number_format = "0%"
            plot.data_labels.show_percentage = True
            plot.data_labels.show_value = False
            for idx, point in enumerate(plot.series[0].points):
                point.format.fill.solid()
                point.format.fill.fore_color.rgb = palette[idx % len(palette)]
        else:
            graphic.has_legend = len(series) > 1
            if graphic.has_legend:
                graphic.legend.position = XL_LEGEND_POSITION.BOTTOM
                graphic.legend.include_in_layout = False
            for idx, s in enumerate(graphic.plots[0].series):
                color = palette[idx % len(palette)]
                if data.type == "line":
                    s.format.line.color.rgb = color
                    s.format.line.width = Pt(2.5)
                else:
                    s.format.fill.solid()
                    s.format.fill.fore_color.rgb = color

    # ---------------- cover
    slide = prs.slides.add_slide(blank)
    rect(slide, 0, 0, W, H, theme["primary"])
    rect(slide, Inches(0.8), Inches(2.6), Inches(1.5), Inches(0.08), theme["accent"])
    text(slide, Inches(0.8), Inches(2.8), W - Inches(1.6), Inches(1.6), spec.title, 40, True, white)
    if spec.subtitle:
        text(slide, Inches(0.8), Inches(4.3), W - Inches(1.6), Inches(0.8), spec.subtitle, 20,
             color=RGBColor(0xDD, 0xE3, 0xEE))
    meta = "  |  ".join(v for v in (spec.author, spec.date) if v)
    if meta:
        text(slide, Inches(0.8), H - Inches(1.2), W - Inches(1.6), Inches(0.5), meta, 14,
             color=RGBColor(0xDD, 0xE3, 0xEE))

    body_x, body_y = Inches(0.6), Inches(1.6)
    body_w, body_h = W - Inches(1.2), H - Inches(2.3)

    section_no = 0
    for number, s in enumerate(spec.slides, start=2):
        slide = prs.slides.add_slide(blank)
        layout = s.layout
        if layout == "section":
            section_no += 1
            rect(slide, 0, 0, Inches(5), H, theme["primary"])
            text(slide, Inches(0.6), Inches(2.6), Inches(4), Inches(1.5), f"{section_no:02d}", 54,
                 True, white)
            text(slide, Inches(5.6), Inches(2.7), Inches(7), Inches(1.4), s.title, 34, True,
                 theme["primary"])
            if s.subtitle:
                text(slide, Inches(5.6), Inches(4.0), Inches(7), Inches(1.5), s.subtitle, 18,
                     color=gray)
        elif layout in ("quote", "closing"):
            bg = theme["light"] if layout == "quote" else theme["primary"]
            fg = theme["primary"] if layout == "quote" else white
            rect(slide, 0, 0, W, H, bg)
            text(slide, Inches(1.2), Inches(2.3), W - Inches(2.4), Inches(2.0), s.title,
                 32 if len(s.title) < 60 else 26, True, fg, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
            if s.subtitle:
                text(slide, Inches(1.2), Inches(4.5), W - Inches(2.4), Inches(1.0), s.subtitle, 18,
                     color=gray if layout == "quote" else RGBColor(0xDD, 0xE3, 0xEE),
                     align=PP_ALIGN.CENTER)
            if s.bullets:
                bullets(slide, Inches(2.5), Inches(5.3), W - Inches(5), Inches(1.8), s.bullets, 16)
        else:
            header(slide, s.title, number)
            if layout == "two_column" and s.columns:
                cols = s.columns[:2]
                gap = Inches(0.4)
                col_w = int((body_w - gap) / len(cols))
                for idx, col in enumerate(cols):
                    cx = body_x + idx * (col_w + gap)
                    rect(slide, cx, body_y, col_w, body_h, theme["light"])
                    rect(slide, cx, body_y, col_w, Inches(0.6),
                         theme["primary"] if idx == 0 else theme["accent"])
                    text(slide, cx + Inches(0.2), body_y, col_w - Inches(0.4), Inches(0.6),
                         col.heading, 18, True, white, anchor=MSO_ANCHOR.MIDDLE)
                    bullets(slide, cx + Inches(0.25), body_y + Inches(0.8), col_w - Inches(0.5),
                            body_h - Inches(1.0), col.bullets, 17)
            elif layout == "table" and s.table:
                top = body_y
                if s.bullets:
                    bullets(slide, body_x, body_y, body_w, Inches(1.0), s.bullets[:2], 16)
                    top = body_y + Inches(1.0)
                table(slide, s.table, body_x, top, body_w, body_h - (top - body_y))
            elif layout == "chart" and s.chart:
                if s.bullets:
                    chart_w = int(body_w * 0.6)
                    chart(slide, s.chart, body_x, body_y, chart_w, body_h)
                    bullets(slide, body_x + chart_w + Inches(0.3), body_y + Inches(0.3),
                            body_w - chart_w - Inches(0.3), body_h, s.bullets, 16)
                else:
                    chart(slide, s.chart, body_x, body_y, body_w, body_h)
            elif layout == "metrics" and s.metrics:
                cards = s.metrics[:4]
                gap = Inches(0.3)
                card_w = int((body_w - gap * (len(cards) - 1)) / len(cards))
                card_h = Inches(2.4)
                for idx, metric in enumerate(cards):
                    cx = body_x + idx * (card_w + gap)
                    card = rect(slide, cx, body_y + Inches(0.2), card_w, card_h, theme["light"],
                                MSO_SHAPE.ROUNDED_RECTANGLE)
                    card.adjustments[0] = 0.08
                    text(slide, cx, body_y + Inches(0.5), card_w, Inches(1.1), metric.value, 36, True,
                         theme["primary"], PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
                    text(slide, cx + Inches(0.2), body_y + Inches(1.6), card_w - Inches(0.4),
                         Inches(0.9), metric.label, 15, color=theme["dark"], align=PP_ALIGN.CENTER)
                if s.bullets:
                    bullets(slide, body_x, body_y + Inches(3.0), body_w, body_h - Inches(3.0),
                            s.bullets, 16)
            else:  # bullets (and any layout whose payload is missing)
                items = list(s.bullets)
                if not items:
                    for col in s.columns:
                        items.append(f"**{col.heading}**")
                        items.extend(f"- {b}" for b in col.bullets)
                bullets(slide, body_x, body_y, body_w, body_h, items)
        if s.notes:
            slide.notes_slide.notes_text_frame.text = s.notes

    prs.save(path)
    return {"slides": len(prs.slides._sldIdLst)}


# ====================================================================== XLSX
def _col_letter(index: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(index)


def render_spreadsheet(spec: SpreadsheetSpec, path: Path) -> dict[str, Any]:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, PieChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    colors = THEMES[spec.theme]
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    formats = {
        "integer": "#,##0",
        "number": "#,##0.##",
        "currency": f'"{spec.currency_symbol}"#,##0',
        "percent": "0.0%",
        "date": "yyyy-mm-dd",
    }
    numeric_types = {"integer", "number", "currency"}

    workbook = Workbook()
    workbook.remove(workbook.active)
    used_names: set[str] = set()
    total_rows = 0

    for sheet_spec in spec.sheets:
        name = re.sub(r"[\[\]\*\?/\\:]", "_", sheet_spec.name)[:31] or "Sheet"
        while name in used_names:
            name = (name[:28] + f"_{len(used_names)}")[:31]
        used_names.add(name)
        ws = workbook.create_sheet(name)
        ws.sheet_view.showGridLines = False
        n_cols = max(len(sheet_spec.columns), 1)
        row = 1
        if sheet_spec.title:
            ws.cell(row=row, column=1, value=sheet_spec.title).font = Font(
                name=FONT, size=16, bold=True, color=colors["primary"]
            )
            ws.row_dimensions[row].height = 26
            row += 1
        if sheet_spec.description:
            ws.cell(row=row, column=1, value=sheet_spec.description).font = Font(
                name=FONT, size=10, italic=True, color="6B7280"
            )
            row += 1
        if row > 1:
            row += 1
        header_row = row
        for c, col in enumerate(sheet_spec.columns, start=1):
            cell = ws.cell(row=header_row, column=c, value=col.header)
            cell.font = Font(name=FONT, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor=colors["primary"])
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border
        ws.row_dimensions[header_row].height = 22

        widths = [_display_width(col.header) for col in sheet_spec.columns]
        first_data = header_row + 1
        for r_offset, values in enumerate(sheet_spec.rows):
            r = first_data + r_offset
            for c, col in enumerate(sheet_spec.columns, start=1):
                value = values[c - 1] if c - 1 < len(values) else None
                if isinstance(value, str):
                    if value.startswith("="):
                        value = value.replace("{row}", str(r))
                    elif col.type == "date":
                        try:
                            value = _dt.date.fromisoformat(value)
                        except ValueError:
                            pass
                    elif col.type in numeric_types | {"percent"}:
                        cleaned = value.replace(",", "").replace(spec.currency_symbol, "").strip()
                        try:
                            value = float(cleaned.rstrip("%")) / (100 if cleaned.endswith("%") else 1)
                        except ValueError:
                            pass
                cell = ws.cell(row=r, column=c, value=value)
                cell.font = Font(name=FONT)
                cell.border = border
                if col.type in formats:
                    cell.number_format = formats[col.type]
                if r_offset % 2 == 1:
                    cell.fill = PatternFill("solid", fgColor=colors["light"])
                widths[c - 1] = max(widths[c - 1], _display_width(
                    value if not (isinstance(value, str) and value.startswith("=")) else "000,000,000"
                ))
        last_data = first_data + len(sheet_spec.rows) - 1
        total_rows += len(sheet_spec.rows)

        if sheet_spec.total_row and sheet_spec.rows:
            r = last_data + 1
            for c, col in enumerate(sheet_spec.columns, start=1):
                cell = ws.cell(row=r, column=c)
                if c == 1:
                    cell.value = "합계"
                elif col.type in numeric_types:
                    letter = _col_letter(c)
                    cell.value = f"=SUM({letter}{first_data}:{letter}{last_data})"
                    cell.number_format = formats[col.type]
                cell.font = Font(name=FONT, bold=True)
                cell.fill = PatternFill("solid", fgColor="D9D9D9")
                cell.border = Border(left=thin, right=thin, top=Side(style="medium"), bottom=thin)

        for c, col in enumerate(sheet_spec.columns, start=1):
            ws.column_dimensions[_col_letter(c)].width = col.width or min(max(widths[c - 1] + 4, 10), 60)
        ws.freeze_panes = ws.cell(row=first_data, column=1).coordinate
        if sheet_spec.rows:
            ws.auto_filter.ref = f"A{header_row}:{_col_letter(n_cols)}{last_data}"

        note_row = last_data + (3 if sheet_spec.total_row else 2)
        for note in sheet_spec.notes:
            ws.cell(row=note_row, column=1, value=f"※ {note}").font = Font(
                name=FONT, size=9, color="6B7280"
            )
            note_row += 1

        if sheet_spec.chart and sheet_spec.rows:
            headers = [col.header for col in sheet_spec.columns]
            cs = sheet_spec.chart
            if cs.category_column in headers and any(v in headers for v in cs.value_columns):
                chart_cls = {"column": BarChart, "bar": BarChart, "line": LineChart, "pie": PieChart}
                graphic = chart_cls[cs.type]()
                if cs.type == "bar":
                    graphic.type = "bar"
                elif cs.type == "column":
                    graphic.type = "col"
                graphic.title = cs.title
                graphic.height, graphic.width = 8, 16
                value_cols = [headers.index(v) + 1 for v in cs.value_columns if v in headers]
                if cs.type == "pie":
                    value_cols = value_cols[:1]
                for c in value_cols:
                    ref = Reference(ws, min_col=c, min_row=header_row, max_row=last_data)
                    graphic.add_data(ref, titles_from_data=True)
                cat_col = headers.index(cs.category_column) + 1
                graphic.set_categories(
                    Reference(ws, min_col=cat_col, min_row=first_data, max_row=last_data)
                )
                ws.add_chart(graphic, f"{_col_letter(n_cols + 2)}{header_row}")

    workbook.save(path)
    return {"sheets": len(spec.sheets), "rows": total_rows}


# ====================================================================== DOCX
class WordWriter:
    """Appends styled blocks to a python-docx Document (new or existing)."""

    def __init__(self, document, theme: str = "navy") -> None:
        from docx.shared import RGBColor

        self.document = document
        self.colors = THEMES.get(theme, THEMES["navy"])
        self.primary = RGBColor.from_string(self.colors["primary"])
        self.tables = 0

    # -- styles --------------------------------------------------------
    @staticmethod
    def east_asian(style_or_run, name: str = FONT) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        rpr = style_or_run.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.insert(0, fonts)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            fonts.set(qn(attr), name)

    def setup_new_document(self) -> None:
        from docx.shared import Cm, Pt

        document = self.document
        for section in document.sections:
            section.top_margin = section.bottom_margin = Cm(2.2)
            section.left_margin = section.right_margin = Cm(2.4)
        normal = document.styles["Normal"]
        normal.font.size = Pt(10.5)
        self.east_asian(normal)
        normal.paragraph_format.space_after = Pt(6)
        normal.paragraph_format.line_spacing = 1.3
        for style_name, size in (("Title", 24), ("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11.5)):
            style = document.styles[style_name]
            self.east_asian(style)
            style.font.size = Pt(size)
            style.font.color.rgb = self.primary
            style.font.bold = True

    def add_title_block(self, title: str, subtitle=None, author=None, date=None) -> None:
        from docx.shared import Pt, RGBColor

        self.document.add_paragraph(title, style="Title")
        if subtitle:
            run = self.document.add_paragraph().add_run(subtitle)
            run.font.size = Pt(13)
            run.font.color.rgb = RGBColor(0x59, 0x59, 0x59)
        meta = "  |  ".join(v for v in (author, date) if v)
        if meta:
            run = self.document.add_paragraph().add_run(meta)
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)

    def add_page_number_footer(self) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        footer = self.document.sections[0].footer.paragraphs[0]
        footer.alignment = 1
        run = footer.add_run()
        for tag, attrs in (("w:fldChar", {"w:fldCharType": "begin"}), ("w:instrText", None),
                           ("w:fldChar", {"w:fldCharType": "end"})):
            el = OxmlElement(tag)
            if attrs:
                for k, v in attrs.items():
                    el.set(qn(k), v)
            else:
                el.set(qn("xml:space"), "preserve")
                el.text = "PAGE"
            run._r.append(el)

    # -- blocks --------------------------------------------------------
    def _style(self, name: str, fallback: str = "Normal"):
        try:
            return self.document.styles[name]
        except KeyError:
            return self.document.styles[fallback]

    def add_runs(self, paragraph, value: str) -> None:
        for segment, bold in split_bold(value):
            run = paragraph.add_run(segment)
            run.bold = bold or None

    def shade(self, cell, hex_color: str) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        tc_pr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hex_color)
        tc_pr.append(shd)

    def add_table(self, data: TableSpec, caption=None) -> None:
        from docx.shared import Pt, RGBColor

        document = self.document
        if caption:
            run = document.add_paragraph().add_run(caption)
            run.bold = True
            run.font.size = Pt(9.5)
        n_cols = max(len(data.headers), 1)
        tbl = document.add_table(rows=1, cols=n_cols)
        try:
            tbl.style = "Table Grid"
        except (KeyError, ValueError):
            pass
        for c, head in enumerate(data.headers):
            cell = tbl.rows[0].cells[c]
            cell.text = ""
            run = cell.paragraphs[0].add_run(str(head))
            run.bold = True
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            self.shade(cell, self.colors["primary"])
        for r_idx, row in enumerate(data.rows):
            cells = tbl.add_row().cells
            for c in range(n_cols):
                value = row[c] if c < len(row) else ""
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    cells[c].text = f"{value:,}"
                    cells[c].paragraphs[0].alignment = 2  # right
                else:
                    cells[c].text = "" if value is None else str(value)
                if r_idx % 2 == 1:
                    self.shade(cells[c], self.colors["light"])
        document.add_paragraph()
        self.tables += 1

    def add_block(self, block: BlockSpec) -> None:
        from docx.enum.text import WD_BREAK

        document = self.document
        kind = block.type
        if kind == "heading" and block.text:
            document.add_paragraph(block.text, style=self._style(f"Heading {min(max(block.level, 1), 3)}"))
        elif kind == "paragraph" and block.text:
            for chunk in block.text.split("\n\n"):
                self.add_runs(document.add_paragraph(), chunk.strip())
        elif kind == "quote" and block.text:
            self.add_runs(document.add_paragraph(style=self._style("Intense Quote", "Quote")), block.text)
        elif kind in ("bullets", "numbered"):
            base = "List Number" if kind == "numbered" else "List Bullet"
            for item in block.items:
                level, content = _bullet_level(item)
                style = self._style(base if level == 0 else f"{base} 2", base)
                self.add_runs(document.add_paragraph(style=style), content)
        elif kind == "table" and block.table:
            self.add_table(block.table, block.caption)
        elif kind == "page_break":
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def render_word(spec: WordSpec, path: Path) -> dict[str, Any]:
    from docx import Document

    document = Document()
    writer = WordWriter(document, spec.theme)
    writer.setup_new_document()
    writer.add_title_block(spec.title, spec.subtitle, spec.author, spec.date)
    for block in spec.blocks:
        writer.add_block(block)
    writer.add_page_number_footer()
    document.core_properties.title = spec.title
    if spec.author:
        document.core_properties.author = spec.author
    document.save(path)
    return {"blocks": len(spec.blocks), "tables": writer.tables}
