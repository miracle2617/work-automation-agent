"""Command-line entry point.

Usage:
    python -m agent --help
    python -m agent connectors
    python -m agent workflow list
    python -m agent workflow run meeting_to_doc --demo
    python -m agent tekla "3층 철골 사무실, X방향 8m 4경간, Y방향 7m 3경간, 역V형 가새"
"""

from __future__ import annotations

import argparse
import sys

from agent.core.config import Settings
from agent.core.connector import ConfigurationError
from agent.core.observability import setup_logging
from agent.core.registry import builtin_registry

WORKFLOW_NAMES = ("morning_briefing", "meeting_to_doc", "excel_to_ppt", "tekla_design")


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
    if name == "tekla_design":
        from workflows import tekla_design

        return tekla_design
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
    for key in ("briefing", "minutes_path", "ppt_path", "summary"):
        if result.context.get(key):
            print(f"{key}: {result.context[key]}")
    return 0 if result.ok else 1


def _cmd_tekla(args: argparse.Namespace, settings: Settings) -> int:
    from agent.tekla import ALL_FORMATS, TeklaDesignAgent

    prompt = " ".join(args.prompt).strip()
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            prompt = (prompt + "\n" + fh.read()).strip()
    if not prompt:
        print("설계 요구사항(프롬프트)을 입력하세요. 예: python -m agent tekla \"폭 24m 길이 60m 철골 창고, 처마 9m\"")
        return 2
    formats = tuple(f.strip() for f in args.formats.split(",")) if args.formats else ALL_FORMATS
    unknown = [f for f in formats if f not in ALL_FORMATS]
    if unknown:
        print(f"알 수 없는 형식: {', '.join(unknown)} (사용 가능: {', '.join(ALL_FORMATS)})")
        return 2
    agent = TeklaDesignAgent(settings, use_llm=args.llm, llm_model=args.model)
    if args.dry_run:
        from agent.tekla import TeklaRun

        run = TeklaRun(prompt=prompt)
        agent.interpret(run)
        agent.design(run)
        print(run.title)
        print(run.spec.summary_ko())
        for c in run.result.checks:
            print(f"  {c.group:<16} {c.profile:<20} D/C {c.ratio:.3f}  {c.governing}")
        for w in run.warnings:
            print(f"! {w}")
        return 0
    run = agent.run(prompt, out_dir=args.out, formats=formats)
    print(run.summary_ko())
    return 0 if run.ok else 1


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

    tekla_parser = subparsers.add_parser(
        "tekla", help="자연어 → Tekla 철골 3D 모델 자동 설계 (매크로·IFC·3D뷰어·물량·보고서)"
    )
    tekla_parser.add_argument("prompt", nargs="*", help="설계 요구사항 (한국어/영어)")
    tekla_parser.add_argument("--file", help="요구사항이 적힌 텍스트 파일")
    tekla_parser.add_argument("--out", help="출력 폴더 (기본: output/tekla/<시각>)")
    tekla_parser.add_argument("--llm", action="store_true", help="Claude로 자유 서술 프롬프트 해석 (ant auth login 또는 ANTHROPIC_API_KEY)")
    tekla_parser.add_argument("--model", help="Claude 모델 ID (기본: claude-opus-5-5)")
    tekla_parser.add_argument("--formats", help="생성 형식, 쉼표 구분: macro,console,ifc,viewer,xlsx,report,spec")
    tekla_parser.add_argument("--dry-run", action="store_true", help="해석·부재 설계 결과만 출력 (파일 생성 안 함)")

    args = parser.parse_args(argv)
    settings = Settings()
    setup_logging(settings.log_level)

    if args.command == "connectors":
        return _cmd_connectors(settings)
    if args.command == "workflow" and args.workflow_command == "list":
        return _cmd_workflow_list()
    if args.command == "workflow" and args.workflow_command == "run":
        return _cmd_workflow_run(args.name, args.demo, settings)
    if args.command == "tekla":
        return _cmd_tekla(args, settings)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
