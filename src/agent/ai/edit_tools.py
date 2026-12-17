"""Tool specs and handlers for inspecting and editing existing Office files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, Optional, Union

from pydantic import Field

from agent.ai import docx_ops, pptx_ops
from agent.ai.packs import ChartSeriesFill
from agent.ai.specs import BlockSpec, TableSpec, _Spec

CellValue = Union[str, int, float, None]


class InspectSpec(_Spec):
    path: str = Field(description="살펴볼 파일 경로(.pptx, .docx, .xlsx)")


class PptxOp(_Spec):
    op: Literal[
        "set_text", "set_table", "set_chart", "remove_shape",
        "delete_slide", "move_slide", "duplicate_slide", "set_notes",
    ] = Field(
        description=(
            "set_text=텍스트 교체(서식 유지), set_table=표 내용 교체, set_chart=차트 데이터 교체, "
            "remove_shape=도형 삭제, delete_slide=슬라이드 삭제, move_slide=순서 이동(to), "
            "duplicate_slide=슬라이드 복제(맨 뒤에 추가 후 to가 있으면 그 위치로), set_notes=발표자 노트"
        )
    )
    slide: int = Field(description="대상 슬라이드 번호(1부터). 앞선 작업으로 바뀐 현재 번호 기준")
    shape_id: Optional[int] = Field(default=None, description="inspect_file이 알려준 shape id")
    text: Optional[Union[str, list[str]]] = Field(default=None, description="set_text: 새 문구(배열=여러 줄)")
    header: Optional[list[CellValue]] = None
    rows: Optional[list[list[CellValue]]] = None
    categories: Optional[list[str]] = None
    series: Optional[list[ChartSeriesFill]] = None
    to: Optional[int] = Field(default=None, description="move_slide/duplicate_slide의 목표 위치")
    notes: Optional[str] = None


class EditPresentationSpec(_Spec):
    path: str = Field(description="수정할 .pptx 경로")
    operations: list[PptxOp] = Field(description="순서대로 적용할 수정 작업")
    save_as: Optional[str] = Field(default=None, description="다른 이름으로 저장할 때만 새 파일 이름")


class DocxOp(_Spec):
    op: Literal["replace_text", "set_paragraph", "delete_blocks", "insert_blocks", "append_blocks", "set_table"] = Field(
        description=(
            "replace_text=문서 전체 찾아 바꾸기(find→replace), set_paragraph=블록 index 문단 교체, "
            "delete_blocks=indices 블록 삭제, insert_blocks=after 블록 뒤에 blocks 삽입(-1=맨 앞), "
            "append_blocks=끝에 blocks 추가, set_table=table 번호(1부터) 표 내용 교체"
        )
    )
    find: Optional[str] = None
    replace: Optional[str] = None
    index: Optional[int] = None
    text: Optional[str] = None
    style: Optional[str] = Field(default=None, description="set_paragraph: 바꿀 스타일 이름(예: Heading 1)")
    indices: Optional[list[int]] = None
    after: Optional[int] = None
    blocks: Optional[list[BlockSpec]] = None
    table: Optional[int] = None
    header: Optional[list[CellValue]] = None
    rows: Optional[list[list[CellValue]]] = None


class EditWordSpec(_Spec):
    path: str = Field(description="수정할 .docx 경로")
    operations: list[DocxOp] = Field(description="순서대로 적용할 수정 작업. 블록 번호는 inspect_file 기준이며 앞선 작업 뒤의 현재 상태에 적용")
    save_as: Optional[str] = None


# ------------------------------------------------------------------ handlers
def inspect(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pptx":
        from pptx import Presentation

        data = pptx_ops.describe_presentation(Presentation(path))
        return json.dumps({"file": str(path), "slides": data}, ensure_ascii=False)
    if suffix == ".docx":
        from docx import Document

        document = Document(path)
        return json.dumps(
            {"file": str(path), "tables": len(document.tables), "blocks": docx_ops.describe_document(document)},
            ensure_ascii=False,
        )
    if suffix in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True)
        sheets = []
        for sheet in workbook.worksheets:
            preview = [list(r) for r in sheet.iter_rows(max_row=8, values_only=True)]
            sheets.append({"name": sheet.title, "dimensions": sheet.calculate_dimension(), "preview": preview})
        return json.dumps({"file": str(path), "sheets": sheets}, ensure_ascii=False, default=str)
    raise ValueError(f"지원하지 않는 형식입니다: {suffix}")


def apply_pptx_ops(path: Path, ops: list[PptxOp], out: Path) -> dict[str, Any]:
    from pptx import Presentation

    prs = Presentation(path)
    done = 0
    for number, op in enumerate(ops, start=1):
        try:
            if op.op == "delete_slide":
                pptx_ops.delete_slide(prs, pptx_ops.get_slide(prs, op.slide))
            elif op.op == "move_slide":
                pptx_ops.move_slide(prs, op.slide, _need(op.to, "to"))
            elif op.op == "duplicate_slide":
                pptx_ops.duplicate_slide(prs, pptx_ops.get_slide(prs, op.slide))
                if op.to:
                    pptx_ops.move_slide(prs, len(prs.slides), op.to)
            elif op.op == "set_notes":
                pptx_ops.set_notes(pptx_ops.get_slide(prs, op.slide), op.notes or op.text or "")
            else:
                slide = pptx_ops.get_slide(prs, op.slide)
                shape = pptx_ops.find_shape(slide, _need(op.shape_id, "shape_id"))
                if op.op == "set_text":
                    pptx_ops.set_text(shape, _need(op.text, "text"))
                elif op.op == "set_table":
                    pptx_ops.set_table(shape, _need(op.rows, "rows"), op.header)
                elif op.op == "set_chart":
                    pptx_ops.set_chart(
                        shape, _need(op.categories, "categories"),
                        [s.model_dump() for s in _need(op.series, "series")],
                    )
                elif op.op == "remove_shape":
                    shape._element.getparent().remove(shape._element)
        except (pptx_ops.PptxEditError, ValueError) as exc:
            raise ValueError(f"작업 {number}({op.op}) 실패: {str(exc).rstrip(".")}. 앞선 작업도 저장되지 않았습니다.") from exc
        done += 1
    prs.save(out)
    return {"operations": done, "slides": len(prs.slides)}


def apply_docx_ops(path: Path, ops: list[DocxOp], out: Path) -> dict[str, Any]:
    from docx import Document

    document = Document(path)
    replaced = 0
    for number, op in enumerate(ops, start=1):
        try:
            if op.op == "replace_text":
                replaced += docx_ops.replace_text(document, _need(op.find, "find"), op.replace or "")
            elif op.op == "set_paragraph":
                docx_ops.set_paragraph(document, _need(op.index, "index"), op.text or "", op.style)
            elif op.op == "delete_blocks":
                docx_ops.delete_blocks(document, _need(op.indices, "indices"))
            elif op.op == "insert_blocks":
                docx_ops.insert_blocks(document, _need(op.after, "after"), _need(op.blocks, "blocks"))
            elif op.op == "append_blocks":
                docx_ops.insert_blocks(
                    document, len(docx_ops.body_elements(document)) - 1, _need(op.blocks, "blocks")
                )
            elif op.op == "set_table":
                docx_ops.set_table(document, _need(op.table, "table"), _need(op.rows, "rows"), op.header)
        except (docx_ops.DocxEditError, ValueError) as exc:
            raise ValueError(f"작업 {number}({op.op}) 실패: {str(exc).rstrip(".")}. 앞선 작업도 저장되지 않았습니다.") from exc
    document.save(out)
    return {"operations": len(ops), "replacements": replaced, "blocks": len(docx_ops.body_elements(document))}


def _need(value: Any, name: str) -> Any:
    if value is None:
        raise ValueError(f"'{name}' 값이 필요합니다.")
    return value


__all__ = [
    "InspectSpec", "EditPresentationSpec", "EditWordSpec", "PptxOp", "DocxOp", "TableSpec",
    "inspect", "apply_pptx_ops", "apply_docx_ops",
]
