"""Document specifications that Claude fills in through tool calls.

Each spec is a Pydantic model. The same model is used to (1) build the JSON
schema that is sent to Claude as a tool ``input_schema`` and (2) validate the
tool input that comes back before anything is rendered.
"""

from __future__ import annotations

import copy
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

ThemeName = Literal["navy", "green", "purple", "orange", "charcoal", "teal"]
CellValue = Union[str, int, float, bool, None]


class _Spec(BaseModel):
    model_config = ConfigDict(extra="ignore")


# ---------------------------------------------------------------- common
class TableSpec(_Spec):
    headers: list[str] = Field(description="표 머리글")
    rows: list[list[CellValue]] = Field(description="표 본문 행. 각 행의 길이는 headers와 같게")


class ChartSeries(_Spec):
    name: str = Field(description="계열 이름 (범례에 표시)")
    values: list[float] = Field(description="categories와 같은 개수의 숫자 값")


class ChartSpec(_Spec):
    type: Literal["column", "bar", "line", "pie", "doughnut"] = Field(
        default="column", description="column=세로 막대, bar=가로 막대, line=꺾은선, pie/doughnut=비율"
    )
    title: Optional[str] = None
    categories: list[str] = Field(description="X축 항목(또는 파이 조각) 이름")
    series: list[ChartSeries] = Field(description="데이터 계열. pie/doughnut은 계열 1개만 사용")


# ---------------------------------------------------------------- PowerPoint
class Metric(_Spec):
    value: str = Field(description="강조할 수치, 예: '32%', '₩1.2억', '4.8점'")
    label: str = Field(description="수치 설명")


class Column(_Spec):
    heading: str
    bullets: list[str] = Field(default_factory=list)


class SlideSpec(_Spec):
    layout: Literal[
        "section", "bullets", "two_column", "table", "chart", "metrics", "quote", "closing"
    ] = Field(
        description=(
            "section=장 구분 슬라이드, bullets=제목+글머리표, two_column=좌우 비교, "
            "table=표, chart=차트(+선택적 글머리표), metrics=핵심 수치 카드, "
            "quote=핵심 메시지 한 문장, closing=마무리/Q&A"
        )
    )
    title: str
    subtitle: Optional[str] = Field(default=None, description="section/closing/quote의 보조 문구")
    bullets: list[str] = Field(
        default_factory=list,
        description="글머리표. 한 항목은 짧은 한 문장. '- '로 시작하면 하위 항목. **굵게** 지원",
    )
    columns: list[Column] = Field(default_factory=list, description="two_column 전용, 정확히 2개")
    table: Optional[TableSpec] = Field(default=None, description="table 전용")
    chart: Optional[ChartSpec] = Field(default=None, description="chart 전용")
    metrics: list[Metric] = Field(default_factory=list, description="metrics 전용, 2~4개")
    notes: Optional[str] = Field(default=None, description="발표자 노트(대본)")


class PresentationSpec(_Spec):
    filename: str = Field(description="저장할 파일 이름(확장자 .pptx). 내용을 나타내는 한글/영문 이름")
    title: str = Field(description="표지 제목")
    subtitle: Optional[str] = Field(default=None, description="표지 부제")
    author: Optional[str] = Field(default=None, description="작성자/부서")
    date: Optional[str] = Field(default=None, description="표지에 표시할 날짜")
    theme: ThemeName = Field(default="navy", description="색상 테마")
    slides: list[SlideSpec] = Field(description="표지를 제외한 본문 슬라이드")


# ---------------------------------------------------------------- Excel
class ColumnSpec(_Spec):
    header: str
    type: Literal["text", "integer", "number", "currency", "percent", "date"] = Field(
        default="text",
        description="표시 형식. percent는 0.25 → 25% 처럼 소수로 입력, date는 'YYYY-MM-DD'",
    )
    width: Optional[float] = Field(default=None, description="열 너비(생략 시 자동)")


class SheetChartSpec(_Spec):
    type: Literal["column", "bar", "line", "pie"] = "column"
    title: Optional[str] = None
    category_column: str = Field(description="X축으로 쓸 열의 header")
    value_columns: list[str] = Field(description="값으로 쓸 열의 header 목록")


class SheetSpec(_Spec):
    name: str = Field(description="시트 이름(31자 이하)")
    title: Optional[str] = Field(default=None, description="표 위에 표시할 제목")
    description: Optional[str] = Field(default=None, description="제목 아래 설명 한 줄")
    columns: list[ColumnSpec]
    rows: list[list[CellValue]] = Field(
        description=(
            "데이터 행. 값 대신 엑셀 수식을 넣을 수 있음: '='로 시작하고 같은 행은 {row}로 표기. "
            "열 문자는 columns 순서대로 A,B,C... 예: '=C{row}*D{row}'"
        )
    )
    total_row: bool = Field(default=False, description="true면 숫자 열의 합계(SUM) 행 추가")
    chart: Optional[SheetChartSpec] = None
    notes: list[str] = Field(default_factory=list, description="표 아래에 적을 비고/가정")


class SpreadsheetSpec(_Spec):
    filename: str = Field(description="저장할 파일 이름(확장자 .xlsx)")
    theme: ThemeName = "navy"
    currency_symbol: str = Field(default="₩", description="currency 열에 쓸 통화 기호")
    sheets: list[SheetSpec]


# ---------------------------------------------------------------- Word
class BlockSpec(_Spec):
    type: Literal["heading", "paragraph", "bullets", "numbered", "table", "quote", "page_break"]
    text: Optional[str] = Field(default=None, description="heading/paragraph/quote의 본문. **굵게** 지원")
    level: int = Field(default=1, description="heading 수준 1~3")
    items: list[str] = Field(
        default_factory=list, description="bullets/numbered 항목. '- '로 시작하면 하위 항목"
    )
    table: Optional[TableSpec] = None
    caption: Optional[str] = Field(default=None, description="표 제목")


class WordSpec(_Spec):
    filename: str = Field(description="저장할 파일 이름(확장자 .docx)")
    title: str
    subtitle: Optional[str] = None
    author: Optional[str] = None
    date: Optional[str] = None
    theme: ThemeName = "navy"
    blocks: list[BlockSpec] = Field(description="본문 블록을 순서대로")


# ---------------------------------------------------------------- schema helper
def inline_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline ``$ref``s (``#/$defs/...``) and drop noisy ``title`` strings."""

    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def resolve(node: Any, depth: int = 0) -> Any:
        if depth > 40:
            return node
        if isinstance(node, dict):
            if "$ref" in node and str(node["$ref"]).startswith("#/$defs/"):
                target = copy.deepcopy(defs[node["$ref"].split("/")[-1]])
                target.update({k: v for k, v in node.items() if k != "$ref"})
                return resolve(target, depth + 1)
            return {
                k: resolve(v, depth + 1)
                for k, v in node.items()
                if k != "title" or not isinstance(v, str)
            }
        if isinstance(node, list):
            return [resolve(item, depth + 1) for item in node]
        return node

    return resolve(schema)


def tool_input_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for a tool, built from a Pydantic model."""

    return inline_schema(model.model_json_schema())
