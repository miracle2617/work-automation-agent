"""Low-level PowerPoint operations on existing decks.

Used both to build decks from design-pack templates (clone template slides,
then replace their content) and to edit any existing .pptx file. Everything
stays a native, editable PowerPoint object: text keeps its run formatting,
tables keep their cell styling, charts keep their styling while the data changes.
"""

from __future__ import annotations

import copy
from typing import Any, Iterator, Optional, Sequence

from pptx.chart.data import CategoryChartData
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.parts.chart import ChartPart
from pptx.parts.embeddedpackage import EmbeddedXlsxPart
from pptx.opc.package import Part
from pptx.shapes.group import GroupShape

_R_ATTRS = (qn("r:id"), qn("r:embed"), qn("r:link"), qn("r:pict"))


class PptxEditError(ValueError):
    """An edit could not be applied (bad slide number, shape id, ...)."""


# ------------------------------------------------------------------ shapes
def iter_shapes(shapes) -> Iterator[Any]:
    """All shapes, descending into groups."""
    for shape in shapes:
        yield shape
        if isinstance(shape, GroupShape):
            yield from iter_shapes(shape.shapes)


def find_shape(slide, shape_id: int):
    for shape in iter_shapes(slide.shapes):
        if shape.shape_id == int(shape_id):
            return shape
    available = [s.shape_id for s in iter_shapes(slide.shapes) if _is_content(s)]
    raise PptxEditError(f"슬라이드에 shape id {shape_id}가 없습니다. 내용이 있는 shape id: {available}")


def _is_content(shape) -> bool:
    return (
        getattr(shape, "has_chart", False)
        or getattr(shape, "has_table", False)
        or (shape.has_text_frame and shape.text_frame.text.strip() != "")
    )


def get_slide(prs, number: int):
    slides = list(prs.slides)
    if not 1 <= int(number) <= len(slides):
        raise PptxEditError(f"슬라이드 번호 {number}가 범위를 벗어났습니다 (1~{len(slides)}).")
    return slides[int(number) - 1]


# ------------------------------------------------------------------ text
def _set_paragraph_text(paragraph, text: str) -> None:
    p = paragraph._p
    runs = p.findall(qn("a:r"))
    # keep the first run (its rPr carries the formatting); drop other runs, breaks, fields
    for child in list(p):
        if child.tag in (qn("a:br"), qn("a:fld")) or (child.tag == qn("a:r") and runs and child is not runs[0]):
            p.remove(child)
    if runs:
        runs[0].find(qn("a:t")).text = text
    else:
        run = paragraph.add_run()
        run.text = text
        end = p.find(qn("a:endParaRPr"))
        if end is not None:  # inherit the paragraph-end formatting
            rpr = copy.deepcopy(end)
            rpr.tag = qn("a:rPr")
            old = run._r.find(qn("a:rPr"))
            if old is not None:
                run._r.remove(old)
            run._r.insert(0, rpr)


def set_text(shape, value: Any) -> None:
    """Replace a shape's text, keeping formatting.

    ``value`` is a string (``\\n`` separates paragraphs) or a list of paragraphs.
    """
    if not shape.has_text_frame:
        raise PptxEditError(f"shape {shape.shape_id}에는 텍스트가 없습니다.")
    lines = value if isinstance(value, list) else str(value).split("\n")
    lines = [str(line) for line in lines] or [""]
    body = shape.text_frame._txBody
    paragraphs = body.findall(qn("a:p"))
    template_p = paragraphs[-1]
    while len(paragraphs) < len(lines):
        new_p = copy.deepcopy(template_p)
        template_p.addnext(new_p)
        template_p = new_p
        paragraphs = body.findall(qn("a:p"))
    for extra in paragraphs[len(lines):]:
        body.remove(extra)
    for paragraph, line in zip(shape.text_frame.paragraphs, lines):
        _set_paragraph_text(paragraph, line)


# ------------------------------------------------------------------ tables
def set_table(shape, rows: Sequence[Sequence[Any]], header: Optional[Sequence[Any]] = None) -> None:
    """Fill a table. ``rows`` are body rows; ``header`` (optional) replaces row 1.

    Rows are added (copying the last row's styling) or removed to fit; extra
    values beyond the table's columns are ignored, missing ones become blank.
    """
    if not shape.has_table:
        raise PptxEditError(f"shape {shape.shape_id}은(는) 표가 아닙니다.")
    table = shape.table
    tbl = table._tbl
    n_cols = len(table.columns)
    has_header = len(table.rows) > 1 or header is not None
    body_start = 1 if has_header else 0
    wanted = body_start + len(rows)
    trs = tbl.findall(qn("a:tr"))
    if wanted < 1:
        wanted = 1
    while len(trs) < wanted:
        new_tr = copy.deepcopy(trs[-1] if len(trs) > body_start else trs[0])
        trs[-1].addnext(new_tr)
        trs = tbl.findall(qn("a:tr"))
    for extra in trs[wanted:]:
        tbl.remove(extra)
    if header is not None:
        for c in range(n_cols):
            set_text(_CellShim(table.cell(0, c)), "" if c >= len(header) else _fmt(header[c]))
    for r, row in enumerate(rows):
        for c in range(n_cols):
            value = row[c] if c < len(row) else ""
            set_text(_CellShim(table.cell(body_start + r, c)), _fmt(value))


class _CellShim:
    """Lets set_text work on a table cell."""

    def __init__(self, cell) -> None:
        self.text_frame = cell.text_frame
        self.has_text_frame = True
        self.shape_id = -1


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value)


# ------------------------------------------------------------------ charts
def set_chart(shape, categories: Sequence[str], series: Sequence[dict]) -> None:
    if not getattr(shape, "has_chart", False):
        raise PptxEditError(f"shape {shape.shape_id}은(는) 차트가 아닙니다.")
    data = CategoryChartData()
    data.categories = [str(c) for c in categories]
    for s in series:
        values = list(s.get("values", []))
        if len(values) != len(categories):
            raise PptxEditError(
                f"계열 '{s.get('name')}'의 값 개수({len(values)})가 항목 개수({len(categories)})와 다릅니다."
            )
        data.add_series(str(s.get("name", "")), values)
    shape.chart.replace_data(data)


# ------------------------------------------------------------------ slides
def _clone_part(part: Part, package, template: str) -> Part:
    """Copy a (non-slide) part, recursively copying its own internal relationships."""
    partname = package.next_partname(template)
    if isinstance(part, ChartPart):
        new = ChartPart.load(partname, part.content_type, package, part.blob)
    elif isinstance(part, EmbeddedXlsxPart):
        new = EmbeddedXlsxPart(partname, part.content_type, package, part.blob)
    else:
        new = Part(partname, part.content_type, package, part.blob)
    rid_map: dict[str, str] = {}
    for rel in part.rels.values():
        if rel.is_external:
            rid_map[rel.rId] = new.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
            continue
        target = rel.target_part
        ext = str(target.partname).rsplit(".", 1)[-1]
        sub_template = str(target.partname).rsplit("/", 1)[0] + f"/clone%d.{ext}"
        rid_map[rel.rId] = new.relate_to(_clone_part(target, package, sub_template), rel.reltype)
    if isinstance(new, ChartPart):
        _remap_rids(new._element, rid_map)
    return new


def _remap_rids(root, rid_map: dict[str, str]) -> None:
    """Rewrite relationship ids in one pass (so renames can never collide)."""
    if not rid_map:
        return
    for el in root.iter():
        for attr in _R_ATTRS:
            value = el.get(attr)
            if value in rid_map:
                el.set(attr, rid_map[value])


def duplicate_slide(prs, source):
    """Append a copy of ``source`` (from this presentation) and return it."""
    new = prs.slides.add_slide(source.slide_layout)
    for shape in list(new.shapes):  # drop placeholders the layout added
        shape._element.getparent().remove(shape._element)
    rid_map: dict[str, str] = {}
    package = prs.part.package
    for rel in source.part.rels.values():
        if rel.reltype in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            continue
        if rel.is_external:
            rid_map[rel.rId] = new.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
        elif rel.reltype == RT.CHART:
            clone = _clone_part(rel.target_part, package, "/ppt/charts/chart%d.xml")
            rid_map[rel.rId] = new.part.relate_to(clone, RT.CHART)
        else:  # images, media, other slides: share the same target part
            rid_map[rel.rId] = new.part.relate_to(rel.target_part, rel.reltype)
    sp_tree = new.shapes._spTree
    for child in source.shapes._spTree:
        if child.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            continue
        sp_tree.append(copy.deepcopy(child))
    _remap_rids(sp_tree, rid_map)
    # background (solid/gradient/picture) lives on cSld
    src_bg = source._element.cSld.find(qn("p:bg"))
    if src_bg is not None:
        bg = copy.deepcopy(src_bg)
        _remap_rids(bg, rid_map)
        new._element.cSld.insert(0, bg)
    return new


def delete_slide(prs, slide) -> None:
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        if prs.part.related_part(sld_id.rId) is slide.part:
            prs.part.drop_rel(sld_id.rId)
            sld_id_lst.remove(sld_id)
            return
    raise PptxEditError("삭제할 슬라이드를 찾지 못했습니다.")


def move_slide(prs, number: int, to: int) -> None:
    sld_id_lst = prs.slides._sldIdLst
    items = list(sld_id_lst)
    if not (1 <= number <= len(items) and 1 <= to <= len(items)):
        raise PptxEditError(f"슬라이드 번호가 범위를 벗어났습니다 (1~{len(items)}).")
    item = items[number - 1]
    sld_id_lst.remove(item)
    sld_id_lst.insert(to - 1, item)


def set_notes(slide, text: str) -> None:
    slide.notes_slide.notes_text_frame.text = text or ""


# ------------------------------------------------------------------ inspection
def describe_shape(shape, max_text: int = 160) -> Optional[dict[str, Any]]:
    if getattr(shape, "has_chart", False):
        chart = shape.chart
        try:
            categories = [str(c) for c in chart.plots[0].categories]
        except (IndexError, AttributeError):
            categories = []
        return {
            "id": shape.shape_id,
            "kind": "chart",
            "chart_type": str(chart.chart_type).split(" ")[0].split(".")[-1],
            "categories": categories[:24],
            "series": [s.name for s in chart.plots[0].series] if chart.plots else [],
        }
    if getattr(shape, "has_table", False):
        rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
        return {
            "id": shape.shape_id,
            "kind": "table",
            "size": f"{len(rows)}x{len(shape.table.columns)}",
            "header": rows[0] if rows else [],
            "first_row": rows[1] if len(rows) > 1 else [],
        }
    if shape.has_text_frame and shape.text_frame.text.strip():
        text = shape.text_frame.text.replace("\x0b", "\n")
        return {
            "id": shape.shape_id,
            "kind": "text",
            "text": text if len(text) <= max_text else text[:max_text] + "…",
            "chars": len(text),
            "lines": len(shape.text_frame.paragraphs),
        }
    return None


def describe_presentation(prs, max_text: int = 160) -> list[dict[str, Any]]:
    out = []
    for number, slide in enumerate(prs.slides, start=1):
        shapes = [d for d in (describe_shape(s, max_text) for s in iter_shapes(slide.shapes)) if d]
        entry: dict[str, Any] = {"slide": number, "layout": slide.slide_layout.name, "shapes": shapes}
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            entry["notes"] = slide.notes_slide.notes_text_frame.text[:max_text * 3]
        out.append(entry)
    return out
