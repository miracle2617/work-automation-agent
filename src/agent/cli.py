"""Command-line entry point.

Usage:
    python -m agent --help
    python -m agent connectors
    python -m agent workflow list
    python -m agent workflow run meeting_to_doc --demo
    python -m agent make "3분기 영업 실적 보고 PPT 만들어줘"
    python -m agent make "팀 예산 관리 엑셀" --format xlsx --input data.csv
    python -m agent chat
"""

from __future__ import annotations

import argparse
import sys

from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.observability import setup_logging
from agent.core.registry import builtin_registry

WORKFLOW_NAMES = ("morning_briefing", "meeting_to_doc", "excel_to_ppt")


def _load_workflow(name: str):
    if name == "morning_briefing":
        from workflows import morning_briefing

        return morning_briefing
    if name == "meeting_to_doc":
        from workflows import meeting_to_doc

        return meeting_to_doc
    if name == "excel_to_ppt":
        from workflows import excel_to_ppt

        return excel_to_ppt
    raise KeyError(name)


def _cmd_connectors(settings: Settings) -> int:
    registry = builtin_registry(settings)
    for connector in registry.all():
        try:
            status = connector.check_connection()
            state = "연결 가능" if status.get("ok") else "확인 필요"
        except ConfigurationError as exc:
            state = f"설정 필요: {exc}"
        actions = ", ".join(sorted(connector.actions))
        print(f"- {connector.name}: {connector.description}")
        print(f"  상태: {state}")
        print(f"  액션: {actions}")
    return 0


def _cmd_workflow_list() -> int:
    for name in WORKFLOW_NAMES:
        module = _load_workflow(name)
        workflow = module.build_workflow()
        print(f"- {workflow.name}: {workflow.description}")
    return 0


def _cmd_workflow_run(name: str, demo: bool, settings: Settings) -> int:
    module = _load_workflow(name)
    result = module.run(settings=settings, demo=demo)
    print(result.summary())
    for key in ("briefing", "minutes_path", "ppt_path"):
        if result.context.get(key):
            print(f"{key}: {result.context[key]}")
    return 0 if result.ok else 1


def _print_event(kind: str, data: dict) -> None:
    labels = {
        "create_presentation": "파워포인트",
        "create_spreadsheet": "엑셀",
        "create_word_document": "워드",
    }
    if kind == "tool_start":
        print(f"  … {labels.get(data['tool'], data['tool'])} 문서 작성 중", flush=True)
    elif kind == "file":
        print(f"  ✓ 저장: {data['path']}", flush=True)
    elif kind == "retry":
        print("  … 출력 형식 오류로 다시 요청합니다", flush=True)


def _build_doc_agent(args: argparse.Namespace, settings: Settings):
    formats = args.format or None
    if args.offline:
        from agent.ai.offline import OfflineDocumentAgent

        return OfflineDocumentAgent(settings=settings, formats=formats)
    from agent.ai.doc_agent import DocumentAgent

    return DocumentAgent(
        settings=settings,
        model=args.model,
        effort=args.effort,
        formats=formats,
        on_event=_print_event,
    )


def _run_doc_request(agent, prompt: str, attachments: list[str]) -> int:
    from pathlib import Path

    from agent.ai.doc_agent import DocumentAgentError

    try:
        result = agent.run(prompt, attachments=[Path(p) for p in attachments])
    except (DocumentAgentError, ConfigurationError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # API/auth/network errors from the SDK
        name = type(exc).__name__
        hint = ""
        if name in ("AuthenticationError", "TypeError"):
            hint = (
                "\nAnthropic 자격증명이 필요합니다: `ant auth login` 으로 로그인하거나 "
                ".env에 ANTHROPIC_API_KEY를 설정하세요. 키 없이 시험하려면 --offline 을 붙이세요."
            )
        print(f"오류({name}): {exc}{hint}", file=sys.stderr)
        return 1
    print()
    print(result.summary())
    if result.usage.get("output_tokens"):
        u = result.usage
        print(f"\n(tokens: in {u['input_tokens']:,} / cached {u['cache_read_input_tokens']:,} / out {u['output_tokens']:,})")
    return 0


def _cmd_make(args: argparse.Namespace, settings: Settings) -> int:
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("만들 문서를 설명하는 요청을 입력하세요.", file=sys.stderr)
        return 2
    return _run_doc_request(_build_doc_agent(args, settings), prompt, args.input or [])


def _cmd_chat(args: argparse.Namespace, settings: Settings) -> int:
    agent = _build_doc_agent(args, settings)
    print("문서 자동화 에이전트입니다. 만들 문서를 말씀하세요. 이어서 수정 요청도 할 수 있습니다.")
    print("첨부: '/첨부 경로' · 종료: '/종료' 또는 Ctrl+D")
    pending: list[str] = list(args.input or [])
    while True:
        try:
            line = input("\n요청> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/종료", "/exit", "/quit"):
            return 0
        if line.startswith(("/첨부 ", "/attach ")):
            pending.append(line.split(" ", 1)[1].strip())
            print(f"  첨부 예약: {pending[-1]}")
            continue
        _run_doc_request(agent, line, pending)
        pending = []


def _add_doc_options(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--format", "-f", action="append", choices=("pptx", "xlsx", "docx"),
        help="만들 형식 지정(여러 번 사용 가능). 생략하면 요청을 보고 자동 선택",
    )
    sub.add_argument("--input", "-i", action="append", help="참고할 파일(xlsx, csv, docx, pptx, pdf, txt)")
    sub.add_argument("--model", help="Claude 모델 ID (기본: AGENT_MODEL 또는 claude-opus-5-5)")
    sub.add_argument(
        "--effort", choices=("low", "medium", "high", "xhigh", "max"),
        help="추론 강도 (기본: AGENT_EFFORT 또는 medium)",
    )
    sub.add_argument("--offline", action="store_true", help="API 없이 템플릿으로 생성(예시 내용)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agent",
        description="업무 자동화 에이전트: 앱·웹사이트·API를 연결해 반복 업무를 자동화합니다.",
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("connectors", help="커넥터 목록과 연결 상태 조회")

    workflow_parser = subparsers.add_parser("workflow", help="워크플로 조회·실행")
    workflow_sub = workflow_parser.add_subparsers(dest="workflow_command")
    workflow_sub.add_parser("list", help="워크플로 목록")
    run_parser = workflow_sub.add_parser("run", help="워크플로 실행")
    run_parser.add_argument("name", choices=WORKFLOW_NAMES)
    run_parser.add_argument("--demo", action="store_true", help="샘플 데이터로 실행")

    make_parser = subparsers.add_parser("make", help="자연어 요청으로 PPT·엑셀·워드 문서 생성")
    make_parser.add_argument("prompt", nargs="+", help="만들 문서에 대한 자연어 설명")
    _add_doc_options(make_parser)

    chat_parser = subparsers.add_parser("chat", help="대화하며 문서를 만들고 수정")
    _add_doc_options(chat_parser)

    args = parser.parse_args(argv)
    settings = Settings()
    setup_logging(settings.log_level)

    if args.command == "connectors":
        return _cmd_connectors(settings)
    if args.command == "workflow" and args.workflow_command == "list":
        return _cmd_workflow_list()
    if args.command == "workflow" and args.workflow_command == "run":
        return _cmd_workflow_run(args.name, args.demo, settings)

    if args.command == "make":
        return _cmd_make(args, settings)
    if args.command == "chat":
        return _cmd_chat(args, settings)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
