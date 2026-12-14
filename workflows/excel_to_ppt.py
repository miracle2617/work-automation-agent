"""Excel table -> PowerPoint report.

In demo mode a small sample workbook is created first, then converted.
"""

from __future__ import annotations

from typing import Any

from agent.core.config import Settings
from agent.core.registry import builtin_registry
from agent.core.workflow import Step, Workflow, WorkflowResult, WorkflowRunner

DEMO_HEADERS = ["월", "매출(만원)", "비용(만원)", "이익(만원)"]
DEMO_ROWS = [
    ["2026-04", 1200, 800, 400],
    ["2026-05", 1450, 860, 590],
    ["2026-06", 1680, 910, 770],
]


def _prepare_excel(context: dict[str, Any]) -> str:
    if context.get("excel_path"):
        return context["excel_path"]
    documents = context["registry"].get("documents")
    path = documents.create_excel(
        "sample_sales.xlsx", DEMO_HEADERS, DEMO_ROWS, title="월별 매출 현황"
    )
    context["excel_path"] = path
    return path


def _read_excel(context: dict[str, Any]) -> list[list[Any]]:
    documents = context["registry"].get("documents")
    rows = documents.read_excel(context["excel_path"])
    # Drop title/blank rows: keep from the first row that looks like a header.
    cleaned = [row for row in rows if any(cell is not None for cell in row)]
    if cleaned and len(cleaned) > 1 and cleaned[1][0] == DEMO_HEADERS[0]:
        cleaned = cleaned[1:]
    context["table"] = cleaned
    return cleaned


def _create_ppt(context: dict[str, Any]) -> str:
    documents = context["registry"].get("documents")
    table = context["table"]
    headers = [str(cell) for cell in table[0]] if table else []
    rows = table[1:] if len(table) > 1 else []
    highlights = []
    if rows:
        highlights.append(f"데이터 {len(rows)}행, 열 {len(headers)}개")
        highlights.append(f"최근 행: {', '.join(str(cell) for cell in rows[-1])}")
    path = documents.create_powerpoint(
        context.get("ppt_filename", "보고서.pptx"),
        title=context.get("title", "데이터 보고서"),
        subtitle="엑셀 데이터에서 자동 생성",
        slides=[
            {"title": "요약", "bullets": highlights or ["데이터 없음"]},
            {
                "title": "데이터 표",
                "table": {"headers": headers, "rows": rows},
            },
        ],
    )
    context["ppt_path"] = path
    return path


def build_workflow() -> Workflow:
    return Workflow(
        name="excel_to_ppt",
        description="엑셀 표 데이터를 파워포인트 보고서로 변환",
        steps=[
            Step("엑셀 준비", _prepare_excel),
            Step("엑셀 읽기", _read_excel),
            Step("파워포인트 생성", _create_ppt),
        ],
    )


def run(
    settings: Settings | None = None,
    demo: bool = False,
    excel_path: str | None = None,
) -> WorkflowResult:
    settings = settings or Settings()
    context: dict[str, Any] = {
        "registry": builtin_registry(settings),
        "excel_path": excel_path,
        "title": "월별 매출 보고서",
    }
    return WorkflowRunner().run(build_workflow(), context)


if __name__ == "__main__":
    result = run(demo=True)
    print(result.summary())
    print("PPT:", result.context.get("ppt_path"))
