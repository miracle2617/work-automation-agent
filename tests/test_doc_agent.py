"""Tests for the natural-language document agent (no network: a fake client stands in for Claude)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pptx")
pytest.importorskip("openpyxl")
pytest.importorskip("docx")

from agent.ai.doc_agent import DocumentAgent, DocumentAgentError, TOOLS
from agent.ai.offline import OfflineDocumentAgent, detect_formats
from agent.ai.specs import tool_input_schema
from agent.core.config import Settings


# ------------------------------------------------------------------ fakes
def _tool_use(name: str, payload: dict, block_id: str = "toolu_1") -> Any:
    return SimpleNamespace(type="tool_use", id=block_id, name=name, input=payload)


def _text(value: str) -> Any:
    return SimpleNamespace(type="text", text=value)


def _response(content: list, stop_reason: str) -> Any:
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0)
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=usage, stop_details=None)


class _Stream:
    def __init__(self, response: Any) -> None:
        self.response = response

    def __enter__(self) -> "_Stream":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def __iter__(self):
        for block in self.response.content:
            if block.type == "tool_use":
                yield SimpleNamespace(type="content_block_start", content_block=block)

    def get_final_message(self) -> Any:
        return self.response


class FakeClient:
    def __init__(self, responses: list) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs: Any) -> _Stream:
        snapshot = dict(kwargs)
        snapshot["messages"] = list(kwargs["messages"])
        self.calls.append(snapshot)
        return _Stream(self.responses.pop(0))


SLIDES = {
    "filename": "분기 보고.pptx",
    "title": "3분기 실적 보고",
    "slides": [
        {"layout": "section", "title": "현황"},
        {"layout": "bullets", "title": "요약", "bullets": ["매출 **20%** 성장", "- 신규 고객 증가"]},
        {"layout": "chart", "title": "추이", "chart": {
            "type": "line", "categories": ["7월", "8월", "9월"],
            "series": [{"name": "매출", "values": [1, 2, 3]}]}},
        {"layout": "table", "title": "표", "table": {"headers": ["a", "b"], "rows": [[1, "x"]]}},
        {"layout": "metrics", "title": "지표", "metrics": [{"value": "10%", "label": "성장"}]},
        {"layout": "two_column", "title": "비교", "columns": [
            {"heading": "A", "bullets": ["1"]}, {"heading": "B", "bullets": ["2"]}]},
        {"layout": "closing", "title": "감사합니다"},
    ],
}


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings({"AGENT_OUTPUT_DIR": str(tmp_path), "AGENT_EXCEL_MCP": "off"})


# ------------------------------------------------------------------ tests
def test_tool_schemas_are_self_contained() -> None:
    for tool in TOOLS.values():
        schema = tool_input_schema(tool.spec)
        assert "$ref" not in json.dumps(schema)
        assert schema["type"] == "object"
        assert "filename" in schema["required"]


def test_agent_creates_presentation(settings: Settings) -> None:
    client = FakeClient([
        _response([_tool_use("create_presentation", SLIDES)], "tool_use"),
        _response([_text("발표 자료를 만들었습니다.")], "end_turn"),
    ])
    agent = DocumentAgent(settings=settings, client=client)
    result = agent.run("3분기 실적 보고 PPT 만들어줘")

    assert result.message == "발표 자료를 만들었습니다."
    assert len(result.files) == 1
    path = result.files[0].path
    assert path.name == "분기 보고.pptx" and path.exists()
    assert result.files[0].stats["slides"] == len(SLIDES["slides"]) + 1

    first = client.calls[0]
    assert first["model"] == "claude-opus-5-5"
    assert first["fallbacks"] == "default"
    assert all(t["eager_input_streaming"] for t in first["tools"])
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is False


def test_invalid_input_is_reported_back(settings: Settings) -> None:
    client = FakeClient([
        _response([_tool_use("create_spreadsheet", {"filename": "x.xlsx"})], "tool_use"),
        _response([_text("done")], "end_turn"),
    ])
    agent = DocumentAgent(settings=settings, client=client)
    result = agent.run("엑셀")
    assert result.files == []
    tool_result = client.calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is True
    assert "sheets" in tool_result["content"]


def test_follow_up_revises_same_file(settings: Settings) -> None:
    client = FakeClient([
        _response([_tool_use("create_presentation", SLIDES)], "tool_use"),
        _response([_text("1차")], "end_turn"),
        _response([_tool_use("create_presentation", {**SLIDES, "title": "수정본"}, "toolu_2")], "tool_use"),
        _response([_text("수정")], "end_turn"),
    ])
    agent = DocumentAgent(settings=settings, client=client)
    first = agent.run("PPT 만들어줘").files[0].path
    second = agent.run("제목을 수정본으로 바꿔줘").files[0].path
    assert first == second
    assert len(list(Path(settings.output_dir).glob("*.pptx"))) == 1


def test_existing_files_are_not_overwritten(settings: Settings) -> None:
    (settings.output_dir / "분기 보고.pptx").write_bytes(b"old")
    client = FakeClient([
        _response([_tool_use("create_presentation", SLIDES)], "tool_use"),
        _response([_text("ok")], "end_turn"),
    ])
    path = DocumentAgent(settings=settings, client=client).run("PPT").files[0].path
    assert path.name == "분기 보고_2.pptx"


def test_refusal_raises_and_rolls_back(settings: Settings) -> None:
    client = FakeClient([_response([], "refusal")])
    agent = DocumentAgent(settings=settings, client=client)
    with pytest.raises(DocumentAgentError):
        agent.run("...")
    assert agent.messages == []


def test_max_tokens_truncation_is_not_rendered(settings: Settings) -> None:
    client = FakeClient([
        _response([_tool_use("create_presentation", {"filename": "a"})], "max_tokens"),
        _response([_text("줄여서 다시")], "end_turn"),
    ])
    result = DocumentAgent(settings=settings, client=client).run("PPT")
    assert result.files == []
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_format_restriction_limits_tools(settings: Settings) -> None:
    agent = DocumentAgent(settings=settings, client=object(), formats=["xlsx"])
    assert [t["name"] for t in agent.tools] == ["create_spreadsheet", "inspect_file"]
    names = [t["name"] for t in DocumentAgent(settings=settings, client=object(), formats=["pptx"]).tools]
    assert "create_presentation_from_design" in names and "edit_presentation" in names
    assert "create_word_document" not in names


def test_spreadsheet_formulas_and_totals(settings: Settings) -> None:
    from openpyxl import load_workbook

    agent = DocumentAgent(settings=settings, client=object())
    payload = {
        "filename": "budget",
        "sheets": [{
            "name": "예산",
            "title": "예산표",
            "columns": [
                {"header": "항목"}, {"header": "수량", "type": "integer"},
                {"header": "단가", "type": "currency"}, {"header": "금액", "type": "currency"},
            ],
            "rows": [["A", 2, 100, "=B{row}*C{row}"], ["B", 3, 200, "=B{row}*C{row}"]],
            "total_row": True,
            "chart": {"category_column": "항목", "value_columns": ["금액"]},
        }],
    }
    text, is_error, generated = agent.execute_tool("create_spreadsheet", payload)
    assert not is_error, text
    assert generated.path.name == "budget.xlsx"
    ws = load_workbook(generated.path)["예산"]
    assert ws["D4"].value == "=B4*C4"
    assert ws["D6"].value == "=SUM(D4:D5)"
    assert ws["A6"].value == "합계"


def test_word_document_renders(settings: Settings) -> None:
    from docx import Document

    agent = DocumentAgent(settings=settings, client=object())
    payload = {
        "filename": "report.docx",
        "title": "보고서",
        "blocks": [
            {"type": "heading", "text": "개요"},
            {"type": "paragraph", "text": "**중요** 내용"},
            {"type": "bullets", "items": ["a", "- b"]},
            {"type": "numbered", "items": ["1", "2"]},
            {"type": "table", "table": {"headers": ["x", "y"], "rows": [[1, 2]]}},
            {"type": "page_break"},
            {"type": "quote", "text": "끝"},
        ],
    }
    _, is_error, generated = agent.execute_tool("create_word_document", payload)
    assert not is_error
    text = "\n".join(p.text for p in Document(generated.path).paragraphs)
    assert "보고서" in text and "중요 내용" in text


def test_offline_mode_and_format_detection(settings: Settings) -> None:
    assert detect_formats("분기 실적 발표 PPT") == ["pptx"]
    assert detect_formats("예산 엑셀과 보고서") == ["xlsx", "docx"]
    assert detect_formats("아무거나") == ["docx"]
    result = OfflineDocumentAgent(settings=settings).run("마케팅 PPT, 엑셀, 워드 만들어줘")
    assert sorted(f.kind for f in result.files) == ["docx", "pptx", "xlsx"]
    assert all(f.path.exists() for f in result.files)


def test_cli_make_offline(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from agent.cli import main

    monkeypatch.setenv("AGENT_OUTPUT_DIR", str(tmp_path / "cli"))
    assert main(["make", "주간 업무 보고서", "--offline"]) == 0
    assert list((tmp_path / "cli").glob("*.docx"))
