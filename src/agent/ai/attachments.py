"""Turn local reference files (xlsx, csv, docx, pptx, txt, md, pdf) into message content blocks."""

from __future__ import annotations

import base64
import csv
from pathlib import Path
from typing import Any

from agent.core.connector import ConfigurationError

MAX_TEXT_CHARS = 600_000  # roughly the size where a single request becomes impractical


def _xlsx_text(path: Path) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(path, data_only=True, read_only=True)
    parts = []
    for sheet in workbook.worksheets:
        lines = []
        for row in sheet.iter_rows(values_only=True):
            if any(v is not None for v in row):
                lines.append("\t".join("" if v is None else str(v) for v in row))
        parts.append(f"[시트: {sheet.title}]\n" + "\n".join(lines))
    return "\n\n".join(parts)


def _csv_text(path: Path) -> str:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return "\n".join("\t".join(row) for row in csv.reader(handle))


def _docx_text(path: Path) -> str:
    from docx import Document

    document = Document(path)
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for index, table in enumerate(document.tables, start=1):
        parts.append(f"[표 {index}]")
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _pptx_text(path: Path) -> str:
    from pptx import Presentation

    presentation = Presentation(path)
    parts = []
    for number, slide in enumerate(presentation.slides, start=1):
        texts = [
            shape.text_frame.text
            for shape in slide.shapes
            if shape.has_text_frame and shape.text_frame.text.strip()
        ]
        parts.append(f"[슬라이드 {number}]\n" + "\n".join(texts))
    return "\n\n".join(parts)


READERS = {
    ".xlsx": _xlsx_text,
    ".xlsm": _xlsx_text,
    ".csv": _csv_text,
    ".docx": _docx_text,
    ".pptx": _pptx_text,
}


def attachment_blocks(paths: list[Path]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for raw in paths:
        path = Path(raw)
        if not path.exists():
            raise ConfigurationError(f"첨부 파일을 찾을 수 없습니다: {path}")
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
            blocks.append(
                {
                    "type": "document",
                    "source": {"type": "base64", "media_type": "application/pdf", "data": data},
                    "title": path.name,
                }
            )
            continue
        reader = READERS.get(suffix)
        text = reader(path) if reader else path.read_text(encoding="utf-8", errors="replace")
        if len(text) > MAX_TEXT_CHARS:
            raise ConfigurationError(
                f"첨부 파일 {path.name}이(가) 너무 큽니다({len(text):,}자). "
                "필요한 시트/부분만 잘라서 다시 첨부하세요."
            )
        blocks.append(
            {"type": "text", "text": f'<attachment name="{path.name}">\n{text}\n</attachment>'}
        )
    return blocks
