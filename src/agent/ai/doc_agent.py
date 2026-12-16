"""Natural-language → PowerPoint / Excel / Word agent that creates *and edits* files.

The user writes a request in plain language ("3분기 영업 실적 보고 PPT 만들어줘",
"이 엑셀로 지역별 피벗과 대시보드 만들어줘", "보고서 2장에 표 하나 추가해줘").
Claude plans the work and calls tools:

* generators: new .pptx / .xlsx / .docx from a validated spec
* design packs: 60 PowerPoint design packs; decks are built by cloning the
  pack's designed template slides and replacing their content
* editing: inspect and edit existing .pptx / .docx while keeping formatting
* Excel: every tool of haris-musa/excel-mcp-server (pivot tables, slicers,
  charts, tables, conditional formats, sparklines, formulas...) over MCP

The conversation is kept, so follow-up requests revise the same files.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, ValidationError

from agent.ai import edit_tools, packs
from agent.ai.attachments import attachment_blocks
from agent.ai.renderers import render_presentation, render_spreadsheet, render_word
from agent.ai.specs import PresentationSpec, SpreadsheetSpec, WordSpec, _Spec, tool_input_schema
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
            "create_presentation", "pptx", PresentationSpec, render_presentation,
            "기본 테마(6색)로 파워포인트(.pptx)를 새로 만든다. 디자인 팩을 쓸 수 없거나 사용자가 단순한 "
            "기본 디자인을 원할 때만 쓴다(보통은 create_presentation_from_design). 표지는 title/subtitle/"
            "author/date로 자동 생성, slides에는 본문을 순서대로 넣고 레이아웃별 필드(table, chart, columns, "
            "metrics)를 채운다.",
        ),
        DocumentTool(
            "create_spreadsheet", "xlsx", SpreadsheetSpec, render_spreadsheet,
            "엑셀(.xlsx) 통합문서를 데이터와 서식까지 한 번에 새로 만든다. 시트마다 열 정의(columns)와 "
            "데이터 행(rows)을 넣고, 계산 값은 수식('=C{row}*D{row}')으로 넣는다. 합계 행, 차트, 비고는 선택. "
            "피벗·슬라이서·조건부 서식·대시보드는 이후 excel_* 도구로 이 파일에 추가한다.",
        ),
        DocumentTool(
            "create_word_document", "docx", WordSpec, render_word,
            "워드(.docx) 문서(보고서, 기획서, 제안서, 회의록, 공문, 매뉴얼 등)를 새로 만든다. blocks에 "
            "heading, paragraph, bullets, numbered, table, quote, page_break를 순서대로 넣는다.",
        ),
    )
}
FORMAT_TO_TOOL = {tool.kind: name for name, tool in TOOLS.items()}


class _ListPacksSpec(_Spec):
    query: Optional[str] = None


class _DescribePackSpec(_Spec):
    design: str


SYSTEM_PROMPT = """당신은 한국 직장인의 문서 작업을 대신하는 업무 자동화 에이전트입니다.
사용자의 자연어 요청을 읽고, 도구로 파워포인트(.pptx)·엑셀(.xlsx)·워드(.docx) 파일을 직접 만들고, 저장하고, 수정합니다.

## 공통 원칙
- 요청에서 할 일을 판단합니다. "발표/PPT/슬라이드/장표"는 파워포인트, "표/시트/엑셀/계산/관리대장/예산/피벗/대시보드"는 엑셀, "보고서/기획서/공문/회의록/매뉴얼/워드"는 워드가 기본입니다. 여러 형식을 함께 요청하면 모두 만듭니다.
- 한 번에 끝나는 자동화입니다. 되묻지 말고, 빠진 정보는 업무 상식에 맞는 합리적인 가정으로 채운 뒤 마지막 답변에서 가정을 알려 줍니다.
- 첨부 자료가 있으면 그 내용과 숫자를 근거로 씁니다. 첨부에 없는 숫자를 만들어야 하면 문서 안에 "예시 데이터"라고 표시합니다.
- 사용자가 따로 정하지 않으면 요청과 같은 언어로 씁니다.
- 자리표시자("내용 입력", "OOO", "Lorem ipsum")가 아니라 바로 쓸 수 있는 구체적인 문장과 수치를 씁니다.
- 파일 이름은 내용을 나타내는 짧은 이름으로 짓습니다(예: 2026_3분기_영업실적_보고.pptx).
- 도구가 오류를 돌려주면 메시지를 읽고 인자를 고쳐 다시 호출합니다. 같은 실수를 반복하지 않습니다.

## 파워포인트 — 디자인 팩 사용(기본)
60개 디자인 팩(컨설팅, IR, 공공기관, 테크, 럭셔리, 에디토리얼, 파스텔 등)이 있고, 각 팩에는 디자이너가 만든 원본 템플릿 슬라이드가 약 20장씩 있습니다.
1. 디자인 고르기: 사용자가 팩 이름/slug를 지정했으면 그대로 씁니다. 느낌만 말했으면("고급스러운 다크 톤", "공공기관 보고서") list_design_packs(query)로 찾아 가장 잘 맞는 팩을 고릅니다. 디자인 언급이 없으면 내용과 청중(이사회, 투자자, 고객, 내부 공유 등)에 맞는 팩을 직접 고릅니다.
2. describe_design_pack으로 템플릿 슬라이드 목록(번호·용도·shape id·예시 문구·글자 수)과 디자인 규칙을 읽습니다.
3. create_presentation_from_design으로 만듭니다. 내용 흐름에 맞는 template_slide를 고르고(같은 번호를 여러 번 써도 됨), 각 슬라이드의 텍스트 shape를 **빠짐없이** 새 내용으로 바꿉니다. 예시 문구의 글자 수·줄 수와 비슷하게 맞춰야 디자인이 깨지지 않습니다. 쓰지 않는 요소는 remove로 지우고, 차트·표는 charts/tables로 실제 데이터를 넣습니다. 차트 값이 바뀌어 맞지 않게 된 차트 위 주석·보조선 도형은 remove로 지웁니다. 별도 요청이 없으면 본문 8~14장, 표지와 마무리 포함.
4. 결과의 unchanged_template_text(예시 문구가 남은 곳)나 problems가 있으면 edit_presentation으로 모두 고칩니다.
create_presentation(기본 테마)은 디자인 팩을 쓸 수 없을 때나 사용자가 단순한 기본 디자인을 원할 때만 씁니다.

## 엑셀 — excel_* 도구(엑셀 MCP 서버)
excel_* 도구로 엑셀의 거의 모든 기능을 쓸 수 있습니다: 피벗 테이블(excel_create_pivot_table), 차트(피벗 범위를 원본으로 하면 피벗 차트), 슬라이서·타임라인, 표(excel_set_table), 조건부 서식, 데이터 유효성 검사, 스파크라인, 정렬·중복 제거, 서식, 틀 고정, 이름 정의, 메모, 수식 검증(excel_trace_formula) 등.
- 사용자는 함수를 몰라도 됩니다. 필요한 수식(SUMIFS, XLOOKUP, IFERROR, 구조적 참조 Sales[매출] 등)은 당신이 직접 넣고, 복잡한 수식 셀에는 excel_set_note로 쉬운 설명을 남깁니다.
- 경로는 도구 결과에 나온 절대 경로를 그대로 씁니다. 기존 파일은 먼저 excel_describe_workbook / excel_describe_sheet로 구조를 확인합니다.
- 새 데이터 파일은 create_spreadsheet로 한 번에 만든 뒤 excel_* 도구로 피벗·차트·조건부 서식을 더하는 것이 빠릅니다.
- 대시보드 요청의 기본 구성:
  1) 원본 데이터 시트를 표(excel_set_table)로 만든다.
  2) '대시보드' 시트 맨 위에 제목과 KPI 카드(합계·평균·증감률 등, 표를 참조하는 수식)를 크게 배치하고 excel_format_range로 카드처럼 꾸민다.
  3) 분석 관점별 피벗 테이블(기간별 추이, 항목별 비교, 구성비 등)을 만들고 각 피벗을 원본으로 차트를 만든다(추이=line, 비교=column/bar, 구성비=pie/doughnut).
  4) 핵심 필드에 슬라이서(connect로 여러 피벗 동시 필터), 날짜가 있으면 타임라인을 단다.
  5) 조건부 서식(데이터 막대·색조·아이콘)과 스파크라인으로 강조하고, 눈금선 숨기기·열 너비·틀 고정으로 정리한다.
  6) 도구 결과의 range를 보고 차트·슬라이서·표가 겹치지 않게 배치한 뒤 excel_describe_sheet로 확인한다.
- excel_* 도구를 쓸 수 없는 환경이면 create_spreadsheet의 수식·합계 행·차트로 최대한 구현합니다.

## 워드
제목 수준을 일관되게 쓰고, 개요 → 본문 → 결론/다음 단계 순서로 구성합니다. 수치 비교는 표로 정리합니다.

## 기존 파일 수정
- 사용자가 연 파일(편집 대상)이나 이번 대화에서 만든 파일을 고칠 수 있습니다. 먼저 inspect_file로 구조(슬라이드·shape id, 문단 블록 번호, 시트)를 확인합니다.
- 파워포인트는 edit_presentation, 워드는 edit_word_document, 엑셀은 excel_* 도구로 고칩니다. 요청받지 않은 부분은 그대로 둡니다.
- 새로 만든 문서를 전면 수정할 때는 같은 filename으로 생성 도구를 다시 호출해도 됩니다.
- 사용자가 연 원본 파일은 수정 전에 자동으로 백업됩니다.

## 마지막 답변
작업을 마치면 만든/수정한 파일과 구성(몇 장·몇 시트·주요 섹션, 사용한 디자인 팩)을 3~7줄로 요약하고, 가정한 내용이 있으면 함께 적습니다."""


TOOL_LABELS = {
    "create_presentation": "파워포인트(기본 테마) 작성",
    "create_presentation_from_design": "디자인 팩으로 파워포인트 작성",
    "create_spreadsheet": "엑셀 작성",
    "create_word_document": "워드 작성",
    "list_design_packs": "디자인 팩 검색",
    "describe_design_pack": "디자인 팩 템플릿 읽는 중",
    "inspect_file": "파일 구조 확인",
    "edit_presentation": "파워포인트 수정",
    "edit_word_document": "워드 수정",
}


def tool_label(tool: str) -> str:
    """Korean progress label for a tool name (excel_* tools come from excel-mcp-server)."""
    if tool in TOOL_LABELS:
        return TOOL_LABELS[tool]
    return f"엑셀: {tool[6:]}" if tool.startswith("excel_") else tool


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
            stats = ", ".join(
                f"{k}={v}" for k, v in item.stats.items() if not isinstance(v, (list, dict)) and k != "hint"
            )
            lines.append(f"- [{item.kind}] {item.path} ({stats})")
        return "\n".join(lines)


class DocumentAgentError(RuntimeError):
    """The agent could not finish (refusal, repeated invalid output, turn limit...)."""


_INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_KINDS = {".pptx": "pptx", ".xlsx": "xlsx", ".xlsm": "xlsx", ".docx": "docx"}


class DocumentAgent:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        client: Any = None,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        formats: Optional[list[str]] = None,
        design: Optional[str] = None,
        edit_files: Optional[list[Path]] = None,
        excel_mcp: Optional[str] = None,
        on_event: Optional[EventHandler] = None,
        max_turns: int = 40,
        max_tokens: int = 64000,
        packs_dir: Path = packs.PACKS_DIR,
    ) -> None:
        self.settings = settings or Settings()
        self.model = model or self.settings.get("AGENT_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL
        self.effort = effort or self.settings.get("AGENT_EFFORT", DEFAULT_EFFORT) or DEFAULT_EFFORT
        self.max_turns = max_turns
        self.max_tokens = max_tokens
        self.on_event = on_event or (lambda kind, data: None)
        self.packs_dir = packs_dir
        self.design = packs.resolve_slug(design, packs_dir) if design else None
        self._client = client
        self.messages: list[dict[str, Any]] = []
        self._session_files: dict[str, Path] = {}
        self._created: set[Path] = set()
        self._opened: set[Path] = set()
        self._backed_up: set[Path] = set()

        mode = (excel_mcp or self.settings.get("AGENT_EXCEL_MCP", "auto") or "auto").lower()
        if mode not in ("auto", "on", "off"):
            raise ValueError("excel_mcp는 auto, on, off 중 하나여야 합니다.")
        self._excel_requested = mode
        self._excel: Any = None
        self._excel_dirs: list[Path] = []
        self.excel_status = ""
        self.set_formats(formats)

        for path in edit_files or []:
            self.open_file(path)

    def set_formats(self, formats: Optional[list[str]]) -> None:
        """Restrict (or widen) the document types for the next requests; None means all three."""
        unknown = [f for f in formats or [] if f not in FORMAT_TO_TOOL]
        if unknown:
            raise ValueError(f"지원하지 않는 형식: {unknown}. 사용 가능: pptx, xlsx, docx")
        self.formats = list(dict.fromkeys(formats)) if formats else ["pptx", "xlsx", "docx"]
        if "xlsx" not in self.formats:
            self.excel_mode = "off"
            if self._excel is not None:
                self._excel.close()
                self._excel = None
            self.excel_status = "꺼짐"
        elif self._excel is None:
            unavailable = str(getattr(self, "excel_status", "")).startswith("사용 불가")
            self.excel_mode = "off" if unavailable else self._excel_requested
            if not unavailable:
                self.excel_status = "꺼짐" if self.excel_mode == "off" else "대기"

    # ------------------------------------------------------------ files
    def open_file(self, path: Path) -> Path:
        """Register a user file as an edit target."""
        resolved = Path(path).expanduser().resolve()
        if not resolved.exists():
            raise ConfigurationError(f"파일을 찾을 수 없습니다: {resolved}")
        if resolved.suffix.lower() not in _KINDS:
            raise ConfigurationError(f"편집할 수 없는 형식입니다(.pptx, .xlsx, .docx만 가능): {resolved.name}")
        self._opened.add(resolved)
        if self._excel is not None and resolved.suffix.lower() in (".xlsx", ".xlsm"):
            if resolved.parent not in self._excel_dirs:  # restart with the new folder allowed
                self._excel.close()
                self._excel = None
                self.excel_status = "대기"
        return resolved

    def _allowed_path(self, raw: str) -> Path:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = self.settings.output_dir / path
        path = path.resolve()
        out_dir = self.settings.output_dir.resolve()
        if path in self._opened or path in self._created or out_dir in path.parents:
            if not path.exists():
                raise ValueError(f"파일이 없습니다: {path}")
            return path
        raise ValueError(
            f"{path}은(는) 편집 대상으로 열린 파일이 아닙니다. 출력 폴더의 파일, 이번 대화에서 만든 파일, "
            "사용자가 연 파일만 다룰 수 있습니다."
        )

    def _backup(self, path: Path) -> None:
        if path in self._created or path in self._backed_up or not path.exists():
            return
        backup_dir = self.settings.output_dir / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        target = backup_dir / f"{path.stem}.{stamp}{path.suffix}"
        shutil.copy2(path, target)
        self._backed_up.add(path)
        self.on_event("backup", {"path": str(target)})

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
        self._created.add(path.resolve())
        return path

    def _save_target(self, source: Path, save_as: Optional[str]) -> Path:
        if not save_as:
            self._backup(source)
            return source
        return self._target_path(_KINDS[source.suffix.lower()], save_as)

    # ------------------------------------------------------------ excel mcp
    def _ensure_excel(self) -> None:
        if self.excel_mode == "off" or self._excel is not None:
            return
        dirs = [self.settings.output_dir.resolve()]
        dirs += sorted({p.parent for p in self._opened if p.suffix.lower() in (".xlsx", ".xlsm")} - set(dirs))
        try:
            from agent.ai.excel_mcp import ExcelMcpBridge

            self._excel = ExcelMcpBridge(dirs).start()
            self._excel_dirs = dirs
            self.excel_status = f"켜짐 (도구 {len(self._excel.tool_definitions())}개)"
        except (ConfigurationError, ImportError) as exc:
            if self.excel_mode == "on":
                raise ConfigurationError(f"엑셀 MCP 서버를 시작하지 못했습니다: {exc}") from exc
            logger.warning("excel-mcp-server unavailable, continuing without it: %s", exc)
            self.excel_mode = "off"
            self.excel_status = f"사용 불가 ({exc})"
        self.on_event("excel_mcp", {"status": self.excel_status})

    def close(self) -> None:
        if self._excel is not None:
            self._excel.close()
            self._excel = None

    # ------------------------------------------------------------ tool table
    def tool_definitions(self) -> list[dict[str, Any]]:
        defs: list[dict[str, Any]] = []

        def add(name: str, description: str, spec: type[BaseModel]) -> None:
            defs.append({"name": name, "description": description, "input_schema": tool_input_schema(spec)})

        for kind in self.formats:
            tool = TOOLS[FORMAT_TO_TOOL[kind]]
            add(tool.name, tool.description, tool.spec)
        if "pptx" in self.formats and packs.load_catalog(self.packs_dir):
            add("list_design_packs",
                "파워포인트 디자인 팩 목록(slug, 이름, 요약, 스타일 축). query로 느낌·용도 키워드 검색(예: '다크', "
                "'컨설팅', 'IR', '공공', '파스텔'). 비우면 60개 전체.", _ListPacksSpec)
            add("describe_design_pack",
                "디자인 팩의 템플릿 슬라이드 목록(번호·용도·shape id·예시 문구·글자 수·표·차트)과 디자인 규칙. "
                "create_presentation_from_design 전에 반드시 호출한다.", _DescribePackSpec)
            add("create_presentation_from_design",
                "디자인 팩의 원본 템플릿 슬라이드를 골라 복제하고 텍스트·표·차트를 새 내용으로 바꿔 디자인이 "
                "적용된 편집 가능한 .pptx를 만든다. 같은 filename으로 다시 호출하면 수정본으로 덮어쓴다.",
                packs.DesignPresentationSpec)
        add("inspect_file",
            "기존 .pptx/.docx/.xlsx 파일의 구조를 본다: 슬라이드별 shape id·텍스트·표·차트, 워드 블록 번호·스타일·"
            "텍스트·표, 엑셀 시트 미리보기. 수정 전에 호출한다.", edit_tools.InspectSpec)
        if "pptx" in self.formats:
            add("edit_presentation",
                "기존 .pptx를 수정한다(서식 유지): 텍스트·표·차트 교체, 도형 삭제, 슬라이드 삭제·이동·복제, "
                "발표자 노트. 작업은 순서대로 적용되고 하나라도 실패하면 저장하지 않는다.",
                edit_tools.EditPresentationSpec)
        if "docx" in self.formats:
            add("edit_word_document",
                "기존 .docx를 수정한다(서식 유지): 찾아 바꾸기, 문단 교체, 블록 삭제·삽입·추가, 표 내용 교체. "
                "작업은 순서대로 적용되고 하나라도 실패하면 저장하지 않는다.", edit_tools.EditWordSpec)
        if self._excel is not None:
            defs += self._excel.tool_definitions()
        for tool in defs:
            tool["eager_input_streaming"] = True
        return defs

    @property
    def tools(self) -> list[dict[str, Any]]:
        return self.tool_definitions()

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

    def _request_kwargs(self, tools: list[dict[str, Any]]) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT,
            "tools": tools,
            "messages": self.messages,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        if not self.model.startswith("claude-haiku"):  # server-side refusal fallback
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    def _call_model(self, tools: list[dict[str, Any]]) -> Any:
        """One streamed request. Re-issues the request if a tool input arrives as broken JSON."""
        for attempt in range(3):
            try:
                with self.client.beta.messages.stream(**self._request_kwargs(tools)) as stream:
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

    # ------------------------------------------------------------ tool execution
    @staticmethod
    def _validate(spec: type[BaseModel], tool_input: Any) -> Any:
        if not isinstance(tool_input, dict):
            raise _ToolInputError(json.dumps({"INVALID_JSON": str(tool_input)}, ensure_ascii=False))
        try:
            return spec.model_validate(tool_input)
        except ValidationError as exc:
            problems = [
                {"loc": ".".join(str(p) for p in err["loc"]), "msg": err["msg"]} for err in exc.errors()[:20]
            ]
            raise _ToolInputError(
                "입력이 스키마와 맞지 않아 실행하지 않았습니다. 고쳐서 다시 호출하세요: "
                + json.dumps(problems, ensure_ascii=False)
            ) from None

    def _record(self, path: Path, kind: str, stats: dict[str, Any]) -> "GeneratedFile":
        generated = GeneratedFile(path=path, kind=kind, stats=stats)
        self.on_event("file", {"path": str(path), "kind": kind, "stats": stats})
        return generated

    def execute_tool(self, name: str, tool_input: Any) -> tuple[str, bool, Optional[GeneratedFile]]:
        try:
            return self._execute(name, tool_input)
        except _ToolInputError as exc:
            return str(exc), True, None
        except (ValueError, packs.PackError, ConfigurationError) as exc:
            return f"오류: {exc}", True, None
        except Exception as exc:  # renderer bug or odd input: let Claude adjust
            logger.exception("tool %s failed", name)
            return f"도구 실행 중 오류: {type(exc).__name__}: {exc}", True, None

    def _execute(self, name: str, tool_input: Any) -> tuple[str, bool, Optional[GeneratedFile]]:
        if name in TOOLS:
            tool = TOOLS[name]
            spec = self._validate(tool.spec, tool_input)
            path = self._target_path(tool.kind, spec.filename)
            stats = tool.render(spec, path)
            return json.dumps({"saved": str(path), **stats}, ensure_ascii=False), False, self._record(
                path, tool.kind, stats
            )
        if name == "list_design_packs":
            spec = self._validate(_ListPacksSpec, tool_input)
            rows = packs.catalog_listing(spec.query, self.packs_dir) or packs.catalog_listing(None, self.packs_dir)
            return json.dumps(rows, ensure_ascii=False), False, None
        if name == "describe_design_pack":
            spec = self._validate(_DescribePackSpec, tool_input)
            return packs.describe_pack(spec.design, self.packs_dir), False, None
        if name == "create_presentation_from_design":
            spec = self._validate(packs.DesignPresentationSpec, tool_input)
            path = self._target_path("pptx", spec.filename)
            stats = packs.render_design_presentation(spec, path, self.packs_dir)
            return json.dumps({"saved": str(path), **stats}, ensure_ascii=False), False, self._record(
                path, "pptx", stats
            )
        if name == "inspect_file":
            spec = self._validate(edit_tools.InspectSpec, tool_input)
            return edit_tools.inspect(self._allowed_path(spec.path)), False, None
        if name == "edit_presentation":
            spec = self._validate(edit_tools.EditPresentationSpec, tool_input)
            source = self._allowed_path(spec.path)
            out = self._save_target(source, spec.save_as)
            stats = edit_tools.apply_pptx_ops(source, spec.operations, out)
            return json.dumps({"saved": str(out), **stats}, ensure_ascii=False), False, self._record(
                out, "pptx", stats
            )
        if name == "edit_word_document":
            spec = self._validate(edit_tools.EditWordSpec, tool_input)
            source = self._allowed_path(spec.path)
            out = self._save_target(source, spec.save_as)
            stats = edit_tools.apply_docx_ops(source, spec.operations, out)
            return json.dumps({"saved": str(out), **stats}, ensure_ascii=False), False, self._record(
                out, "docx", stats
            )
        if self._excel is not None and self._excel.handles(name):
            if not isinstance(tool_input, dict):
                raise _ToolInputError(json.dumps({"INVALID_JSON": str(tool_input)}, ensure_ascii=False))
            raw_path = tool_input.get("path")
            target: Optional[Path] = None
            if isinstance(raw_path, str) and raw_path:
                candidate = Path(raw_path).expanduser()
                if not candidate.is_absolute():
                    candidate = self.settings.output_dir / candidate
                target = candidate.resolve()
                if target in self._opened:
                    self._backup(target)
            text, is_error = self._excel.call(name, tool_input)
            generated = None
            if not is_error and target is not None and target.exists():
                generated = GeneratedFile(path=target, kind="xlsx", stats={"last_tool": name})
            return text, is_error, generated
        return f"알 수 없는 도구: {name}", True, None

    # ------------------------------------------------------------ loop
    def run(self, prompt: str, attachments: Optional[list[Path]] = None) -> AgentResult:
        self._ensure_excel()
        content: list[dict[str, Any]] = attachment_blocks(attachments or [])
        notes = []
        if not self.messages:
            notes.append(f"오늘 날짜: {_dt.date.today().isoformat()}")
            notes.append(f"출력 폴더: {self.settings.output_dir.resolve()}")
        if self.design:
            notes.append(f"파워포인트는 디자인 팩 '{self.design}'을(를) 사용하세요.")
        if self._opened:
            notes.append("편집 대상으로 열린 파일: " + ", ".join(str(p) for p in sorted(self._opened)))
        if self.excel_mode == "off" and "xlsx" in self.formats:
            notes.append("이번 환경에서는 excel_* 도구를 쓸 수 없습니다.")
        if notes:
            prompt = "(" + " / ".join(notes) + ")\n\n" + prompt
        content.append({"type": "text", "text": prompt})
        start_len = len(self.messages)
        self.messages.append({"role": "user", "content": content})

        tools = self.tool_definitions()
        files: dict[Path, GeneratedFile] = {}
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        final_text = ""

        for _ in range(self.max_turns):
            response = self._call_model(tools)
            for key in usage:
                usage[key] += getattr(response.usage, key, 0) or 0

            if response.stop_reason == "refusal":
                details = getattr(response, "stop_details", None)
                category = getattr(details, "category", None) if details else None
                del self.messages[start_len:]  # drop this request so the session stays usable
                raise DocumentAgentError(
                    f"요청이 거절되었습니다 (category={category}). 요청 내용을 바꿔 다시 시도하세요."
                )

            self.messages.append({"role": "assistant", "content": response.content})
            texts = [b.text for b in response.content if getattr(b, "type", None) == "text"]
            if texts:
                final_text = "\n".join(texts)

            if response.stop_reason == "pause_turn":
                continue

            tool_uses = [b for b in response.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                return AgentResult(files=list(files.values()), message=final_text, usage=usage)

            results = []
            for block in tool_uses:
                if response.stop_reason == "max_tokens":
                    text, is_error, generated = (
                        "출력 길이 한도에 걸려 입력이 잘렸습니다. 실행하지 않았습니다. "
                        "내용을 줄이거나 여러 번의 호출로 나눠 다시 시도하세요.",
                        True,
                        None,
                    )
                else:
                    text, is_error, generated = self.execute_tool(block.name, block.input)
                if generated:
                    previous = files.get(generated.path)
                    if previous and generated.kind == "xlsx" and "last_tool" in generated.stats:
                        previous.stats["excel_tools"] = previous.stats.get("excel_tools", 0) + 1
                    else:
                        if "last_tool" in generated.stats:
                            generated.stats = {"excel_tools": 1}
                        files[generated.path] = generated
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error}
                )
            self.messages.append({"role": "user", "content": results})

        raise DocumentAgentError(f"{self.max_turns}턴 안에 작업을 끝내지 못했습니다.")


class _ToolInputError(ValueError):
    pass
