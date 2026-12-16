"""Natural-language → PowerPoint / Excel / Word agent.

The user writes a request in plain language ("3분기 영업 실적 보고 PPT 만들어줘").
Claude plans the content and calls one or more document tools whose inputs
are full document specs (see ``agent.ai.specs``). Each tool input is validated
with Pydantic and rendered locally into a real Office file.

The loop keeps the conversation, so follow-up requests on the same agent
("3번 슬라이드에 차트를 추가해줘") revise the files created earlier.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, ValidationError

from agent.ai.attachments import attachment_blocks
from agent.ai.renderers import render_presentation, render_spreadsheet, render_word
from agent.ai.specs import PresentationSpec, SpreadsheetSpec, WordSpec, tool_input_schema
from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.observability import get_logger

logger = get_logger("doc_agent")

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

EventHandler = Callable[[str, dict[str, Any]], None]


@dataclass(frozen=True)
class DocumentTool:
    name: str
    kind: str  # pptx | xlsx | docx
    spec: type[BaseModel]
    render: Callable[[Any, Path], dict[str, Any]]
    description: str


TOOLS: dict[str, DocumentTool] = {
    tool.name: tool
    for tool in (
        DocumentTool(
            "create_presentation",
            "pptx",
            PresentationSpec,
            render_presentation,
            "파워포인트(.pptx) 발표 자료를 만든다. 표지는 title/subtitle/author/date로 자동 생성되고, "
            "slides에는 본문 슬라이드를 순서대로 넣는다. 레이아웃별로 필요한 필드(table, chart, "
            "columns, metrics)를 반드시 채운다. 같은 filename으로 다시 호출하면 기존 파일을 수정본으로 덮어쓴다.",
        ),
        DocumentTool(
            "create_spreadsheet",
            "xlsx",
            SpreadsheetSpec,
            render_spreadsheet,
            "엑셀(.xlsx) 통합문서를 만든다. 시트마다 열 정의(columns)와 데이터 행(rows)을 넣는다. "
            "계산 값은 엑셀 수식('=C{row}*D{row}')으로 넣어 사용자가 값을 바꾸면 다시 계산되게 한다. "
            "합계 행(total_row), 차트(chart), 비고(notes)를 선택적으로 넣는다. 같은 filename으로 다시 "
            "호출하면 기존 파일을 덮어쓴다.",
        ),
        DocumentTool(
            "create_word_document",
            "docx",
            WordSpec,
            render_word,
            "워드(.docx) 문서(보고서, 기획서, 제안서, 회의록, 공문, 매뉴얼 등)를 만든다. blocks에 제목(heading), "
            "문단(paragraph), 글머리표(bullets), 번호 목록(numbered), 표(table), 인용(quote), "
            "쪽 나눔(page_break)을 순서대로 넣는다. 같은 filename으로 다시 호출하면 기존 파일을 덮어쓴다.",
        ),
    )
}
FORMAT_TO_TOOL = {tool.kind: name for name, tool in TOOLS.items()}

SYSTEM_PROMPT = """당신은 한국 직장인의 문서 작업을 대신하는 업무 자동화 에이전트입니다.
사용자의 자연어 요청을 읽고, 제공된 도구로 파워포인트(.pptx), 엑셀(.xlsx), 워드(.docx) 파일을 직접 만듭니다.

## 작업 방식
- 요청에서 문서 종류를 판단합니다. "발표/PPT/슬라이드/장표"는 파워포인트, "표/시트/엑셀/계산/관리대장/예산"은 엑셀, "보고서/기획서/공문/회의록/매뉴얼/워드"는 워드가 기본입니다. 여러 종류를 함께 요청하면 각각 도구를 호출합니다. 종류가 분명하지 않으면 내용에 가장 알맞은 한 가지를 고릅니다.
- 이 작업은 한 번에 끝나는 자동화입니다. 되묻지 말고, 빠진 정보는 업무 상식에 맞는 합리적인 가정으로 채운 뒤 마지막 답변에서 어떤 가정을 했는지 알려 줍니다.
- 첨부 자료가 있으면 그 내용과 숫자를 근거로 씁니다. 첨부에 없는 숫자를 만들어 넣어야 할 때는 문서 안에 "예시 데이터"임을 표시합니다.
- 사용자가 언어를 따로 정하지 않으면 요청과 같은 언어로 문서를 씁니다.

## 품질 기준
- 자리표시자("내용 입력", "OOO", "Lorem ipsum")가 아니라 바로 쓸 수 있는 구체적인 문장과 수치를 씁니다.
- 파워포인트: 별도 요청이 없으면 본문 8~12장. 한 슬라이드에 글머리표 3~6개, 각 항목은 한 줄 남짓의 짧은 문장. 흐름은 도입 → 현황/분석 → 제안/계획 → 마무리. 숫자가 있으면 chart, metrics, table 레이아웃을 적극적으로 쓰고, 장이 바뀌는 곳에는 section을 둡니다. 각 슬라이드에 발표자 노트(notes)를 2~4문장으로 씁니다.
- 엑셀: 열마다 알맞은 type(integer, currency, percent, date 등)을 지정합니다. 합계·비율 같은 계산 값은 숫자가 아니라 수식으로 넣습니다. 필요하면 요약 시트와 상세 시트를 나눕니다.
- 워드: 제목 수준을 일관되게 쓰고, 개요 → 본문 → 결론/다음 단계 순서로 구성합니다. 수치 비교는 표로 정리합니다.
- 파일 이름은 내용을 나타내는 짧은 이름으로 짓습니다(예: 2026_3분기_영업실적_보고.pptx).

## 수정 요청
이전에 만든 문서를 고쳐 달라는 후속 요청에는 같은 filename으로 도구를 다시 호출해 전체 문서를 수정본으로 다시 만듭니다. 요청받지 않은 부분은 그대로 유지합니다.

## 마지막 답변
모든 파일을 만든 뒤, 만든 파일과 구성(몇 장/몇 시트/주요 섹션)을 3~6줄로 짧게 요약하고, 가정한 내용이 있으면 함께 적습니다."""


@dataclass
class GeneratedFile:
    path: Path
    kind: str
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentResult:
    files: list[GeneratedFile]
    message: str
    usage: dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        lines = [self.message.strip()] if self.message.strip() else []
        for item in self.files:
            stats = ", ".join(f"{k}={v}" for k, v in item.stats.items())
            lines.append(f"- [{item.kind}] {item.path} ({stats})")
        return "\n".join(lines)


class DocumentAgentError(RuntimeError):
    """The agent could not finish (refusal, repeated invalid output, turn limit...)."""


_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class DocumentAgent:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        client: Any = None,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        formats: Optional[list[str]] = None,
        on_event: Optional[EventHandler] = None,
        max_turns: int = 10,
        max_tokens: int = 64000,
    ) -> None:
        self.settings = settings or Settings()
        self.model = model or self.settings.get("AGENT_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL
        self.effort = effort or self.settings.get("AGENT_EFFORT", DEFAULT_EFFORT) or DEFAULT_EFFORT
        self.max_turns = max_turns
        self.max_tokens = max_tokens
        self.on_event = on_event or (lambda kind, data: None)
        self._client = client
        self.messages: list[dict[str, Any]] = []
        self._session_files: dict[str, Path] = {}

        names = [FORMAT_TO_TOOL[f] for f in formats] if formats else list(TOOLS)
        unknown = [f for f in formats or [] if f not in FORMAT_TO_TOOL]
        if unknown:
            raise ValueError(f"지원하지 않는 형식: {unknown}. 사용 가능: pptx, xlsx, docx")
        self.tools = [
            {
                "name": name,
                "description": TOOLS[name].description,
                "input_schema": tool_input_schema(TOOLS[name].spec),
                "eager_input_streaming": True,
            }
            for name in names
        ]

    # ------------------------------------------------------------ client
    @property
    def client(self) -> Any:
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ConfigurationError(
                    "anthropic 패키지가 없습니다. pip install -r requirements.txt 를 실행하세요."
                ) from exc
            self._client = anthropic.Anthropic()
        return self._client

    def _request_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "tools": self.tools,
            "messages": self.messages,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        # Server-side refusal fallback (not offered for Haiku models).
        if not self.model.startswith("claude-haiku"):
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    def _call_model(self) -> Any:
        """One streamed request. Re-issues the request if a tool input arrives as broken JSON."""
        for attempt in range(3):
            try:
                with self.client.beta.messages.stream(**self._request_kwargs()) as stream:
                    for event in stream:
                        if (
                            getattr(event, "type", None) == "content_block_start"
                            and getattr(event.content_block, "type", None) == "tool_use"
                        ):
                            self.on_event("tool_start", {"tool": event.content_block.name})
                    return stream.get_final_message()
            except ValueError as exc:  # unparseable streamed tool JSON (not an API error)
                logger.warning("tool input JSON could not be parsed (attempt %d): %s", attempt + 1, exc)
                self.on_event("retry", {"reason": str(exc)})
        raise DocumentAgentError("모델 출력(JSON)을 3번 연속 해석하지 못했습니다. 요청을 나눠서 다시 시도하세요.")

    # ------------------------------------------------------------ tools
    def _target_path(self, kind: str, filename: str) -> Path:
        name = _INVALID_FILENAME.sub("_", Path(str(filename)).name).strip(" .") or "document"
        suffix = f".{kind}"
        if Path(name).suffix.lower() in (".pptx", ".xlsx", ".docx"):
            name = Path(name).stem
        name = f"{name}{suffix}"
        if name in self._session_files:  # revision of a file from this session
            return self._session_files[name]
        out_dir = self.settings.output_dir
        path = out_dir / name
        counter = 2
        while path.exists():
            path = out_dir / f"{Path(name).stem}_{counter}{suffix}"
            counter += 1
        self._session_files[name] = path
        return path

    def execute_tool(self, name: str, tool_input: Any) -> tuple[str, bool, Optional[GeneratedFile]]:
        tool = TOOLS.get(name)
        if tool is None:
            return f"알 수 없는 도구: {name}", True, None
        if not isinstance(tool_input, dict):
            return json.dumps({"INVALID_JSON": str(tool_input)}, ensure_ascii=False), True, None
        try:
            spec = tool.spec.model_validate(tool_input)
        except ValidationError as exc:
            problems = [
                {"loc": ".".join(str(p) for p in err["loc"]), "msg": err["msg"]}
                for err in exc.errors()[:20]
            ]
            return (
                "입력이 스키마와 맞지 않아 파일을 만들지 않았습니다. 고쳐서 다시 호출하세요: "
                + json.dumps(problems, ensure_ascii=False)
            ), True, None
        path = self._target_path(tool.kind, spec.filename)
        try:
            stats = tool.render(spec, path)
        except Exception as exc:  # renderer bug or odd input: let Claude adjust
            logger.exception("render failed")
            return f"파일 생성 중 오류: {type(exc).__name__}: {exc}", True, None
        generated = GeneratedFile(path=path, kind=tool.kind, stats=stats)
        self.on_event("file", {"path": str(path), "kind": tool.kind, "stats": stats})
        return json.dumps({"saved": str(path), **stats}, ensure_ascii=False), False, generated

    # ------------------------------------------------------------ loop
    def run(self, prompt: str, attachments: Optional[list[Path]] = None) -> AgentResult:
        content: list[dict[str, Any]] = attachment_blocks(attachments or [])
        if not self.messages:
            prompt = f"(오늘 날짜: {_dt.date.today().isoformat()})\n\n{prompt}"
        content.append({"type": "text", "text": prompt})
        start_len = len(self.messages)
        self.messages.append({"role": "user", "content": content})

        files: list[GeneratedFile] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        final_text = ""

        for _ in range(self.max_turns):
            response = self._call_model()
            for key in usage:
                usage[key] += getattr(response.usage, key, 0) or 0

            if response.stop_reason == "refusal":
                details = getattr(response, "stop_details", None)
                category = getattr(details, "category", None) if details else None
                del self.messages[start_len:]  # drop this request so the session stays usable
                raise DocumentAgentError(f"요청이 거절되었습니다 (category={category}). 요청 내용을 바꿔 다시 시도하세요.")

            self.messages.append({"role": "assistant", "content": response.content})
            texts = [b.text for b in response.content if getattr(b, "type", None) == "text"]
            if texts:
                final_text = "\n".join(texts)

            if response.stop_reason == "pause_turn":
                continue

            tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                return AgentResult(files=files, message=final_text, usage=usage)

            results = []
            for block in tool_uses:
                if response.stop_reason == "max_tokens":
                    text, is_error, generated = (
                        "출력 길이 한도에 걸려 입력이 잘렸습니다. 파일을 만들지 않았습니다. "
                        "내용을 줄이거나 여러 파일/여러 번의 호출로 나눠 다시 시도하세요.",
                        True,
                        None,
                    )
                else:
                    text, is_error, generated = self.execute_tool(block.name, block.input)
                if generated:
                    files = [f for f in files if f.path != generated.path] + [generated]
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error}
                )
            self.messages.append({"role": "user", "content": results})

        raise DocumentAgentError(f"{self.max_turns}턴 안에 작업을 끝내지 못했습니다.")
