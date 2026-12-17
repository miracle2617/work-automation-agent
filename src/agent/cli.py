"""Command-line entry point.

Usage:
    python -m agent --help
    python -m agent connectors
    python -m agent workflow list
    python -m agent workflow run meeting_to_doc --demo
    python -m agent make "3분기 영업 실적 보고 PPT 만들어줘"
    python -m agent make "팀 예산 관리 엑셀" --format xlsx --input data.csv
    python -m agent make "투자자 IR 발표" --design ppt-goldman-ir-deck
    python -m agent edit 보고서.docx "2장 끝에 요약 표 추가해줘"
    python -m agent designs 다크
    python -m agent chat
    python -m agent web                      # 브라우저에서 사용 (http://127.0.0.1:8000)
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
    if kind == "tool_start":
        from agent.ai.doc_agent import tool_label

        print(f"  … {tool_label(data['tool'])}", flush=True)
    elif kind == "file":
        print(f"  ✓ 저장: {data['path']}", flush=True)
    elif kind == "backup":
        print(f"  ↺ 원본 백업: {data['path']}", flush=True)
    elif kind == "excel_mcp":
        print(f"  · 엑셀 MCP: {data['status']}", flush=True)
    elif kind == "retry":
        print("  … 출력 형식 오류로 다시 요청합니다", flush=True)


def _build_doc_agent(args: argparse.Namespace, settings: Settings):
    formats = args.format or None
    if args.offline:
        from agent.ai.offline import OfflineDocumentAgent

        return OfflineDocumentAgent(settings=settings, formats=formats, design=args.design)
    from pathlib import Path

    from agent.ai.doc_agent import DocumentAgent

    return DocumentAgent(
        settings=settings,
        model=args.model,
        effort=args.effort,
        formats=formats,
        design=args.design,
        edit_files=[Path(p) for p in (args.edit or [])],
        excel_mcp="off" if args.no_excel_mcp else None,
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


def _with_agent(args: argparse.Namespace, settings: Settings, body) -> int:
    from agent.ai.packs import PackError

    try:
        agent = _build_doc_agent(args, settings)
    except (ConfigurationError, PackError, ValueError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2
    try:
        return body(agent)
    finally:
        agent.close()


def _cmd_make(args: argparse.Namespace, settings: Settings) -> int:
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("만들 문서를 설명하는 요청을 입력하세요.", file=sys.stderr)
        return 2
    return _with_agent(args, settings, lambda agent: _run_doc_request(agent, prompt, args.input or []))


def _cmd_edit(args: argparse.Namespace, settings: Settings) -> int:
    args.edit = [args.file] + (args.edit or [])
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("무엇을 고칠지 입력하세요.", file=sys.stderr)
        return 2
    return _with_agent(args, settings, lambda agent: _run_doc_request(agent, prompt, args.input or []))


def _chat_loop(agent, initial_attachments: list[str]) -> int:
    from pathlib import Path

    from agent.ai.packs import PackError, resolve_slug

    print("문서 자동화 에이전트입니다. 만들 문서를 말씀하세요. 이어서 수정 요청도 할 수 있습니다.")
    print("명령: /첨부 경로 · /열기 경로(편집할 파일) · /디자인 팩이름 · /디자인목록 [검색어] · /종료")
    pending: list[str] = list(initial_attachments)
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
        command, _, rest = line.partition(" ")
        rest = rest.strip()
        try:
            if command in ("/첨부", "/attach") and rest:
                pending.append(rest)
                print(f"  첨부 예약: {rest}")
                continue
            if command in ("/열기", "/open") and rest:
                if not hasattr(agent, "open_file"):
                    print("  오프라인 모드에서는 파일 편집을 지원하지 않습니다.")
                    continue
                print(f"  편집 대상: {agent.open_file(Path(rest))}")
                continue
            if command in ("/디자인", "/design") and rest:
                agent.design = resolve_slug(rest)
                print(f"  디자인 팩: {agent.design}")
                continue
            if command in ("/디자인목록", "/designs"):
                _print_designs(rest or None)
                continue
        except (ConfigurationError, PackError) as exc:
            print(f"  오류: {exc}")
            continue
        _run_doc_request(agent, line, pending)
        pending = []


def _cmd_chat(args: argparse.Namespace, settings: Settings) -> int:
    return _with_agent(args, settings, lambda agent: _chat_loop(agent, args.input or []))


def _print_designs(query: str | None) -> None:
    from agent.ai.packs import catalog_listing

    rows = catalog_listing(query)
    for row in rows:
        print(f"- {row['slug']}  [{row['name']}] ({row['category']}, {row['slides']}장)")
        print(f"    {row['summary']}")
    print(f"\n총 {len(rows)}개. 사용: make \"...\" --design <slug>  /  미리보기: designs --gallery")


def _cmd_designs(args: argparse.Namespace, settings: Settings) -> int:
    if args.gallery:
        from agent.ai.gallery import write_gallery

        path = write_gallery(settings.output_dir / "design_gallery.html")
        print(f"디자인 갤러리: {path}  (브라우저로 여세요)")
        return 0
    _print_designs(" ".join(args.query) or None)
    return 0


def _cmd_web(args: argparse.Namespace, settings: Settings) -> int:
    try:
        from agent.web.app import serve
    except ImportError as exc:
        print(f"웹 서버 패키지가 없습니다({exc.name}). pip install -r requirements.txt 를 실행하세요.", file=sys.stderr)
        return 2
    host = args.host or settings.get("AGENT_WEB_HOST", "127.0.0.1") or "127.0.0.1"
    fixed_port = args.port or settings.get("AGENT_WEB_PORT") or settings.get("PORT")
    port = int(fixed_port or 8000)
    if not fixed_port:  # default port taken (another program, or a second copy): use the next free one
        port = _free_port(host, port)
    if host not in ("127.0.0.1", "localhost", "::1") and not settings.get("AGENT_WEB_TOKEN"):
        print("경고: 외부에 공개하는데 AGENT_WEB_TOKEN(접속 비밀번호)이 없습니다. 누구나 API 비용을 쓸 수 있습니다.",
              file=sys.stderr)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}"
    print(f"문서 자동화 에이전트 웹: {url}")
    print("브라우저에서 위 주소를 여세요. 끝내려면 이 창에서 Ctrl+C를 누르세요.")
    if args.open:
        import threading
        import webbrowser

        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    serve(settings, host, port)
    return 0


def _free_port(host: str, start: int) -> int:
    """First port from ``start`` that nothing answers on and that can be bound."""
    import socket

    probe_host = "127.0.0.1" if host in ("0.0.0.0", "", "localhost") else "::1" if host == "::" else host
    family = socket.AF_INET6 if ":" in probe_host else socket.AF_INET
    for port in range(start, start + 20):
        with socket.socket(family) as client:
            client.settimeout(0.3)
            if client.connect_ex((probe_host, port)) == 0:
                continue  # something is already serving here
        with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as probe:
            try:
                probe.bind((host, port))
            except OSError:
                continue
        return port
    return start


def _add_doc_options(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--format", "-f", action="append", choices=("pptx", "xlsx", "docx"),
        help="다룰 형식 제한(여러 번 사용 가능). 생략하면 요청을 보고 자동 선택",
    )
    sub.add_argument("--input", "-i", action="append", help="참고할 파일(xlsx, csv, docx, pptx, pdf, txt)")
    sub.add_argument("--edit", "-e", action="append", help="수정할 파일(.pptx, .xlsx, .docx). 수정 전 자동 백업")
    sub.add_argument("--design", "-d", help="파워포인트 디자인 팩 slug 또는 이름 (목록: designs)")
    sub.add_argument("--model", help="Claude 모델 ID (기본: AGENT_MODEL 또는 claude-opus-5-5)")
    sub.add_argument(
        "--effort", choices=("low", "medium", "high", "xhigh", "max"),
        help="추론 강도 (기본: AGENT_EFFORT 또는 medium)",
    )
    sub.add_argument("--no-excel-mcp", action="store_true", help="엑셀 MCP 서버를 쓰지 않음")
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

    edit_parser = subparsers.add_parser("edit", help="기존 PPT·엑셀·워드 파일을 자연어로 수정")
    edit_parser.add_argument("file", help="수정할 파일")
    edit_parser.add_argument("prompt", nargs="+", help="수정 요청")
    _add_doc_options(edit_parser)

    chat_parser = subparsers.add_parser("chat", help="대화하며 문서를 만들고 수정")
    _add_doc_options(chat_parser)

    designs_parser = subparsers.add_parser("designs", help="파워포인트 디자인 팩 목록·검색·갤러리")
    designs_parser.add_argument("query", nargs="*", help="검색어(예: 다크, 컨설팅, IR)")
    designs_parser.add_argument("--gallery", action="store_true", help="미리보기 이미지 갤러리 HTML 생성")

    web_parser = subparsers.add_parser("web", help="브라우저에서 쓰는 웹 화면 실행")
    web_parser.add_argument("--host", help="바인딩 주소 (기본 127.0.0.1, 외부 공개는 0.0.0.0)")
    web_parser.add_argument("--port", type=int, help="포트 (기본 8000, 사용 중이면 다음 빈 포트)")
    web_parser.add_argument("--open", action="store_true", help="실행 후 브라우저를 자동으로 열기")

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
    if args.command == "edit":
        return _cmd_edit(args, settings)
    if args.command == "chat":
        return _cmd_chat(args, settings)
    if args.command == "designs":
        return _cmd_designs(args, settings)
    if args.command == "web":
        return _cmd_web(args, settings)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
