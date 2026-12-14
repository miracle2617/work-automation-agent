"""Document connector: Excel, PowerPoint, and Word file generation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Sequence

from agent.core.config import Settings
from agent.core.connector import BaseConnector, ConfigurationError

Row = Sequence[Any]


class DocumentsConnector(BaseConnector):
    name = "documents"
    description = "Excel·PowerPoint·Word 문서 생성과 읽기"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("create_excel", self.create_excel, "표 데이터로 엑셀 생성")
        self._register("read_excel", self.read_excel, "엑셀 시트 읽기")
        self._register("create_powerpoint", self.create_powerpoint, "파워포인트 생성")
        self._register("create_word", self.create_word, "워드 문서 생성")

    def check_connection(self) -> dict[str, Any]:
        return {"ok": True, "connector": self.name, "detail": "로컬 파일 작업, 자격증명 불필요"}

    def _resolve(self, filename: str) -> Path:
        path = Path(filename)
        if not path.is_absolute() and len(path.parts) == 1:
            path = self.settings.output_dir / path
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    # -- Excel ---------------------------------------------------------
    def create_excel(
        self,
        filename: str,
        headers: Sequence[str],
        rows: Iterable[Row],
        sheet_name: str = "Sheet1",
        title: str | None = None,
    ) -> str:
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            raise ConfigurationError(
                "openpyxl이 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = sheet_name[:31]
        start_row = 1
        if title:
            sheet.cell(row=1, column=1, value=title).font = Font(size=14, bold=True)
            start_row = 3
        header_fill = PatternFill("solid", fgColor="1F3864")
        header_font = Font(bold=True, color="FFFFFF")
        for col, header in enumerate(headers, start=1):
            cell = sheet.cell(row=start_row, column=col, value=header)
            cell.font = header_font
            cell.fill = header_fill
        for row_offset, row in enumerate(rows, start=1):
            for col, value in enumerate(row, start=1):
                sheet.cell(row=start_row + row_offset, column=col, value=value)
        for col, header in enumerate(headers, start=1):
            sheet.column_dimensions[get_column_letter(col)].width = max(14, len(str(header)) + 6)
        sheet.freeze_panes = sheet.cell(row=start_row + 1, column=1).coordinate
        path = self._resolve(filename)
        workbook.save(path)
        return str(path)

    def read_excel(self, filename: str, sheet_name: str | None = None) -> list[list[Any]]:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ConfigurationError(
                "openpyxl이 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc
        workbook = load_workbook(filename, data_only=True)
        sheet = workbook[sheet_name] if sheet_name else workbook.active
        return [list(row) for row in sheet.iter_rows(values_only=True)]

    # -- PowerPoint ----------------------------------------------------
    def create_powerpoint(
        self,
        filename: str,
        title: str,
        slides: Sequence[dict[str, Any]],
        subtitle: str = "",
    ) -> str:
        """slides: [{"title": str, "bullets": [str], "table": {"headers": [], "rows": [[]]}}]"""
        try:
            from pptx import Presentation
            from pptx.util import Inches
        except ImportError as exc:
            raise ConfigurationError(
                "python-pptx가 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc

        presentation = Presentation()
        title_slide = presentation.slides.add_slide(presentation.slide_layouts[0])
        title_slide.shapes.title.text = title
        if subtitle and len(title_slide.placeholders) > 1:
            title_slide.placeholders[1].text = subtitle

        for slide_data in slides:
            slide = presentation.slides.add_slide(presentation.slide_layouts[1])
            slide.shapes.title.text = slide_data.get("title", "")
            bullets = slide_data.get("bullets") or []
            if bullets:
                text_frame = slide.placeholders[1].text_frame
                text_frame.text = str(bullets[0])
                for bullet in bullets[1:]:
                    paragraph = text_frame.add_paragraph()
                    paragraph.text = str(bullet)
            table_data = slide_data.get("table")
            if table_data:
                headers = table_data.get("headers", [])
                rows = table_data.get("rows", [])
                shape = slide.shapes.add_table(
                    len(rows) + 1,
                    max(len(headers), 1),
                    Inches(0.5),
                    Inches(2.2),
                    Inches(9),
                    Inches(0.4 * (len(rows) + 1)),
                )
                table = shape.table
                for col, header in enumerate(headers):
                    table.cell(0, col).text = str(header)
                for row_idx, row in enumerate(rows, start=1):
                    for col, value in enumerate(row):
                        table.cell(row_idx, col).text = str(value)
        path = self._resolve(filename)
        presentation.save(path)
        return str(path)

    # -- Word ----------------------------------------------------------
    def create_word(
        self,
        filename: str,
        title: str,
        sections: Sequence[dict[str, Any]],
    ) -> str:
        """sections: [{"heading": str, "paragraphs": [str], "bullets": [str],
        "table": {"headers": [], "rows": [[]]}}]"""
        try:
            from docx import Document
            from docx.shared import Pt
        except ImportError as exc:
            raise ConfigurationError(
                "python-docx가 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc

        document = Document()
        style = document.styles["Normal"]
        style.font.name = "Malgun Gothic"
        style.font.size = Pt(10.5)
        document.add_heading(title, level=0)
        for section in sections:
            if section.get("heading"):
                document.add_heading(section["heading"], level=1)
            for paragraph in section.get("paragraphs") or []:
                document.add_paragraph(str(paragraph))
            for bullet in section.get("bullets") or []:
                document.add_paragraph(str(bullet), style="List Bullet")
            table_data = section.get("table")
            if table_data:
                headers = table_data.get("headers", [])
                rows = table_data.get("rows", [])
                table = document.add_table(rows=1, cols=max(len(headers), 1))
                table.style = "Table Grid"
                for col, header in enumerate(headers):
                    table.rows[0].cells[col].text = str(header)
                for row in rows:
                    cells = table.add_row().cells
                    for col, value in enumerate(row):
                        cells[col].text = str(value)
        path = self._resolve(filename)
        document.save(path)
        return str(path)
