"""Morning briefing: collect recent mail from Gmail/Naver and summarize.

Mail sources that are not configured yet are skipped with a note instead
of failing the whole briefing.
"""

from __future__ import annotations

from typing import Any

from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.registry import builtin_registry
from agent.core.workflow import Step, Workflow, WorkflowResult, WorkflowRunner

SOURCES = ("gmail", "naver_mail")


def _collect(source: str):
    def step(context: dict[str, Any]) -> list[dict[str, Any]]:
        registry = context["registry"]
        connector = registry.get(source)
        try:
            if source == "gmail":
                messages = connector.search_messages(query="newer_than:1d", max_results=20)
            else:
                messages = connector.list_recent(limit=20)
        except ConfigurationError as exc:
            context.setdefault("notes", []).append(f"{source}: {exc}")
            return []
        context.setdefault("messages", []).extend(
            {**message, "source": source} for message in messages
        )
        return messages

    return step


def _render(context: dict[str, Any]) -> str:
    messages = context.get("messages", [])
    lines = ["# 아침 브리핑", ""]
    if not messages:
        lines.append("최근 메일이 없거나, 메일 연동이 아직 설정되지 않았습니다.")
    for message in messages:
        lines.append(
            f"- [{message.get('source', '')}] {message.get('subject', '(제목 없음)')} "
            f"— {message.get('from', '')}"
        )
    for note in context.get("notes", []):
        lines.append(f"- 참고: {note}")
    briefing = "\n".join(lines) + "\n"
    context["briefing"] = briefing
    return briefing


def build_workflow() -> Workflow:
    steps = [Step(f"{source} 메일 수집", _collect(source)) for source in SOURCES]
    steps.append(Step("브리핑 렌더링", _render))
    return Workflow(
        name="morning_briefing",
        description="Gmail/네이버메일 최근 메일 아침 브리핑",
        steps=steps,
        stop_on_error=False,
    )


def run(settings: Settings | None = None, demo: bool = False) -> WorkflowResult:
    settings = settings or Settings()
    context: dict[str, Any] = {"registry": builtin_registry(settings)}
    return WorkflowRunner().run(build_workflow(), context)


if __name__ == "__main__":
    print(run().summary())
