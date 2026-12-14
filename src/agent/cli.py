"""Command-line entry point.

Usage:
    python -m agent --help
    python -m agent connectors
    python -m agent workflow list
    python -m agent workflow run meeting_to_doc --demo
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

    args = parser.parse_args(argv)
    settings = Settings()
    setup_logging(settings.log_level)

    if args.command == "connectors":
        return _cmd_connectors(settings)
    if args.command == "workflow" and args.workflow_command == "list":
        return _cmd_workflow_list()
    if args.command == "workflow" and args.workflow_command == "run":
        return _cmd_workflow_run(args.name, args.demo, settings)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
