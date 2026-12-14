"""Meeting notes -> structured minutes (Word) -> optional email delivery."""

from __future__ import annotations

from typing import Any

from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.registry import builtin_registry
from agent.core.workflow import Step, Workflow, WorkflowResult, WorkflowRunner

DEMO_NOTES = """
지난주 매출 리뷰를 진행했다.
결정: 다음 달부터 주간 리포트를 금요일에 발송한다.
할 일: 7월 매출 데이터 정리 담당: 영준 기한: 2026-07-10
할 일: 신규 고객사 미팅 일정 조율 담당: 민지 기한: 2026-07-12
예산 승인 절차는 다음 회의에서 다시 논의하기로 했다.
""".strip()


def _structure(context: dict[str, Any]):
    meeting = context["registry"].get("meeting")
    minutes = meeting.structure_notes(
        context["notes_text"],
        title=context.get("title", "회의록"),
        date=context.get("date", ""),
        attendees=context.get("attendees"),
    )
    context["minutes"] = minutes
    return minutes


def _create_document(context: dict[str, Any]) -> str:
    meeting = context["registry"].get("meeting")
    path = meeting.create_minutes_document(
        context["notes_text"],
        filename=context.get("filename", "회의록.docx"),
        title=context.get("title", "회의록"),
        date=context.get("date", ""),
        attendees=context.get("attendees"),
    )
    context["minutes_path"] = path
    return path


def _send_email(context: dict[str, Any]) -> str:
    recipient = context.get("send_to")
    if not recipient:
        return "발송 대상이 없어 메일 발송을 건너뜁니다."
    minutes = context["minutes"]
    body = minutes.to_markdown()
    for source in ("gmail", "naver_mail"):
        connector = context["registry"].get(source)
        try:
            connector.send_message(
                to=recipient,
                subject=f"[회의록] {minutes.title}",
                body=body,
            )
            return f"{source}로 {recipient}에게 회의록을 발송했습니다."
        except ConfigurationError:
            continue
    return "메일 연동이 설정되지 않아 발송을 건너뜁니다. 문서 파일은 생성되었습니다."


def build_workflow() -> Workflow:
    return Workflow(
        name="meeting_to_doc",
        description="회의 메모를 회의록 Word 문서로 만들고 선택적으로 메일 발송",
        steps=[
            Step("회의록 구조화", _structure),
            Step("Word 문서 생성", _create_document),
            Step("메일 발송(선택)", _send_email),
        ],
    )


def run(
    settings: Settings | None = None,
    demo: bool = False,
    notes_text: str | None = None,
    send_to: str | None = None,
) -> WorkflowResult:
    settings = settings or Settings()
    context: dict[str, Any] = {
        "registry": builtin_registry(settings),
        "notes_text": notes_text or DEMO_NOTES,
        "title": "주간 업무 회의록",
        "send_to": send_to,
    }
    return WorkflowRunner().run(build_workflow(), context)


if __name__ == "__main__":
    result = run(demo=True)
    print(result.summary())
    print("문서:", result.context.get("minutes_path"))
