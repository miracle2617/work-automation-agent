"""Smoke tests: registry, document generation, workflow runner, parsing."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.registry import builtin_registry
from agent.core.workflow import Step, Workflow, WorkflowRunner
from agent.connectors.documents import DocumentsConnector
from agent.connectors.gmail import GmailConnector
from agent.connectors.meeting import MeetingConnector, parse_meeting_notes
from agent.connectors.naver_mail import NaverMailConnector


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings({"AGENT_OUTPUT_DIR": str(tmp_path)})


def test_registry_has_all_connectors(settings: Settings) -> None:
    registry = builtin_registry(settings)
    assert registry.names() == [
        "documents",
        "gmail",
        "meeting",
        "naver_mail",
        "tekla",
        "web_api",
        "zapier",
    ]
    for connector in registry.all():
        assert connector.actions, f"{connector.name}에 액션이 없습니다"


def test_missing_credentials_raise_guidance(settings: Settings) -> None:
    with pytest.raises(ConfigurationError, match="GOOGLE_CREDENTIALS_PATH"):
        GmailConnector(settings).check_connection()
    with pytest.raises(ConfigurationError, match="NAVER_APP_PASSWORD"):
        NaverMailConnector(settings).check_connection()


def test_create_excel_and_read_back(settings: Settings) -> None:
    pytest.importorskip("openpyxl")
    documents = DocumentsConnector(settings)
    path = documents.create_excel(
        "test.xlsx", ["이름", "점수"], [["영준", 95], ["민지", 88]]
    )
    assert Path(path).exists()
    rows = documents.read_excel(path)
    assert rows[0] == ["이름", "점수"]
    assert rows[1] == ["영준", 95]


def test_create_word(settings: Settings) -> None:
    pytest.importorskip("docx")
    documents = DocumentsConnector(settings)
    path = documents.create_word(
        "test.docx",
        "테스트 보고서",
        [{"heading": "요약", "paragraphs": ["본문입니다."], "bullets": ["항목 1"]}],
    )
    assert Path(path).exists() and Path(path).stat().st_size > 0


def test_create_powerpoint(settings: Settings) -> None:
    pytest.importorskip("pptx")
    documents = DocumentsConnector(settings)
    path = documents.create_powerpoint(
        "test.pptx",
        "테스트 발표",
        [{"title": "첫 슬라이드", "bullets": ["포인트 1", "포인트 2"]}],
        subtitle="부제",
    )
    assert Path(path).exists() and Path(path).stat().st_size > 0


def test_meeting_parse_and_document(settings: Settings) -> None:
    minutes = parse_meeting_notes(
        "논의 내용\n결정: 금요일 발송\n할 일: 데이터 정리 담당: 영준 기한: 2026-07-10\n"
    )
    assert minutes.decisions == ["금요일 발송"]
    assert minutes.action_items[0].task == "데이터 정리"
    assert minutes.action_items[0].owner == "영준"
    assert minutes.action_items[0].due == "2026-07-10"
    assert "## 결정사항" in minutes.to_markdown()

    pytest.importorskip("docx")
    path = MeetingConnector(settings).create_minutes_document(
        "결정: 금요일 발송", filename="회의록.docx", title="주간 회의록"
    )
    assert Path(path).exists()


def test_workflow_runner_records_results() -> None:
    def add(context):
        context["value"] = context.get("value", 0) + 1
        return context["value"]

    def boom(context):
        raise ValueError("의도된 실패")

    workflow = Workflow(
        name="test",
        steps=[Step("증가", add), Step("실패", boom), Step("도달 불가", add)],
    )
    result = WorkflowRunner().run(workflow, {"value": 1})
    assert result.ok is False
    assert len(result.steps) == 2  # stop_on_error
    assert result.steps[0].ok and result.steps[0].value == 2
    assert "의도된 실패" in (result.steps[1].error or "")


def test_example_workflows_demo(settings: Settings) -> None:
    from workflows import excel_to_ppt, meeting_to_doc, morning_briefing

    briefing = morning_briefing.run(settings=settings, demo=True)
    assert briefing.ok
    assert "아침 브리핑" in briefing.context["briefing"]

    pytest.importorskip("docx")
    meeting = meeting_to_doc.run(settings=settings, demo=True)
    assert meeting.ok
    assert Path(meeting.context["minutes_path"]).exists()

    pytest.importorskip("openpyxl")
    pytest.importorskip("pptx")
    report = excel_to_ppt.run(settings=settings, demo=True)
    assert report.ok
    assert Path(report.context["ppt_path"]).exists()
