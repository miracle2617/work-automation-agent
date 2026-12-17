"""Inspect and edit existing Word (.docx) documents while keeping their formatting."""

from __future__ import annotations

import copy
from typing import Any, Optional

from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from agent.ai.renderers import WordWriter
from agent.ai.specs import BlockSpec, TableSpec


class DocxEditError(ValueError):
    pass


def body_elements(document) -> list[Any]:
    """Top-level paragraphs and tables in reading order (index = block number)."""
    out = []
    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            out.append(Paragraph(child, document._body))
        elif child.tag == qn("w:tbl"):
            out.append(Table(child, document._body))
    return out


def describe_document(document, max_text: int = 200) -> list[dict[str, Any]]:
    out = []
    table_no = 0
    for index, item in enumerate(body_elements(document)):
        if isinstance(item, Table):
            table_no += 1
            rows = [[cell.text for cell in row.cells] for row in item.rows]
            out.append(
                {"index": index, "kind": "table", "table": table_no,
                 "size": f"{len(rows)}x{len(item.columns)}", "rows": rows[:6]}
            )
        else:
            text = item.text
            if not text.strip() and not item._p.xpath(".//w:br[@w:type='page']"):
                continue
            out.append(
                {"index": index, "kind": "paragraph", "style": item.style.name if item.style else "",
                 "text": text if len(text) <= max_text else text[:max_text] + "…"}
            )
    return out


def _set_paragraph_text(paragraph: Paragraph, text: str) -> None:
    runs = paragraph.runs
    if not runs:
        paragraph.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run._r.getparent().remove(run._r)


def _all_paragraphs(document):
    yield from document.paragraphs
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
    for section in document.sections:
        for part in (section.header, section.footer):
            yield from part.paragraphs


def replace_text(document, find: str, replace: str) -> int:
    if not find:
        raise DocxEditError("find가 비어 있습니다.")
    count = 0
    for paragraph in _all_paragraphs(document):
        if find not in paragraph.text:
            continue
        hits = paragraph.text.count(find)
        done = False
        for run in paragraph.runs:  # keep formatting when the match sits inside one run
            if find in run.text:
                run.text = run.text.replace(find, replace)
                done = True
        if not done or find in paragraph.text:
            _set_paragraph_text(paragraph, paragraph.text.replace(find, replace))
        count += hits
    return count


def _element_at(document, index: int):
    items = body_elements(document)
    if not 0 <= index < len(items):
        raise DocxEditError(f"블록 번호 {index}가 범위를 벗어났습니다 (0~{len(items) - 1}).")
    return items[index]


def set_paragraph(document, index: int, text: str, style: Optional[str] = None) -> None:
    item = _element_at(document, index)
    if not isinstance(item, Paragraph):
        raise DocxEditError(f"블록 {index}는 문단이 아니라 표입니다.")
    _set_paragraph_text(item, text)
    if style:
        try:
            item.style = document.styles[style]
        except KeyError as exc:
            raise DocxEditError(f"스타일 '{style}'이(가) 없습니다.") from exc


def delete_blocks(document, indices: list[int]) -> None:
    items = body_elements(document)
    for index in sorted(set(indices), reverse=True):
        if not 0 <= index < len(items):
            raise DocxEditError(f"블록 번호 {index}가 범위를 벗어났습니다.")
        el = items[index]._element
        el.getparent().remove(el)


def insert_blocks(document, after: int, blocks: list[BlockSpec], theme: str = "navy") -> int:
    """Insert blocks after block ``after`` (-1 = at the very start). Returns blocks added."""
    body = document.element.body
    existing = list(body.iterchildren())  # hold references: lxml proxy ids are only stable while alive
    before = set(id(c) for c in existing)
    writer = WordWriter(document, theme)
    for block in blocks:
        writer.add_block(block)
    new = [c for c in body.iterchildren() if id(c) not in before]
    if after == -1:
        originals = [c for c in body.iterchildren() if id(c) in before]
        first = originals[0] if originals else None
        for el in new:
            if first is not None:
                first.addprevious(el)  # each lands just before the old first block: order kept
        return len(new)
    items = [i for i in body_elements(document) if id(i._element) in before]
    if not 0 <= after < len(items):
        raise DocxEditError(f"블록 번호 {after}가 범위를 벗어났습니다 (0~{len(items) - 1}).")
    anchor = items[after]._element
    for el in new:
        anchor.addnext(el)
        anchor = el
    return len(new)


def set_table(document, table_number: int, rows: list[list[Any]], header: Optional[list[Any]] = None) -> None:
    tables = document.tables
    if not 1 <= table_number <= len(tables):
        raise DocxEditError(f"표 번호 {table_number}가 범위를 벗어났습니다 (1~{len(tables)}).")
    table = tables[table_number - 1]
    tbl = table._tbl
    wanted = 1 + len(rows)
    trs = tbl.findall(qn("w:tr"))
    while len(trs) < wanted:
        trs[-1].addnext(copy.deepcopy(trs[-1]))
        trs = tbl.findall(qn("w:tr"))
    for extra in trs[wanted:]:
        tbl.remove(extra)
    n_cols = len(table.columns)
    if header is not None:
        for c in range(n_cols):
            _set_cell(table.cell(0, c), header[c] if c < len(header) else "")
    for r, row in enumerate(rows, start=1):
        for c in range(n_cols):
            _set_cell(table.cell(r, c), row[c] if c < len(row) else "")


def _set_cell(cell, value: Any) -> None:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = f"{value:,}" if isinstance(value, (int, float)) and not isinstance(value, bool) else (
        "" if value is None else str(value)
    )
    paragraphs = cell.paragraphs
    _set_paragraph_text(paragraphs[0], text)
    for extra in paragraphs[1:]:
        extra._p.getparent().remove(extra._p)


def append_table(document, data: TableSpec, caption: Optional[str] = None) -> None:
    WordWriter(document).add_table(data, caption)
