"""Workflow definition and execution with per-step result recording."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from agent.core.observability import get_logger

logger = get_logger("workflow")

StepFunc = Callable[[dict[str, Any]], Any]


@dataclass
class Step:
    name: str
    func: StepFunc


@dataclass
class StepResult:
    name: str
    ok: bool
    duration_seconds: float
    value: Any = None
    error: str | None = None


@dataclass
class Workflow:
    name: str
    steps: list[Step]
    description: str = ""
    stop_on_error: bool = True


@dataclass
class WorkflowResult:
    workflow_name: str
    ok: bool
    steps: list[StepResult] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> str:
        lines = [f"워크플로 '{self.workflow_name}': {'성공' if self.ok else '실패'}"]
        for step in self.steps:
            mark = "OK " if step.ok else "FAIL"
            line = f"  [{mark}] {step.name} ({step.duration_seconds:.2f}s)"
            if step.error:
                line += f" - {step.error}"
            lines.append(line)
        return "\n".join(lines)


class WorkflowRunner:
    """Runs workflow steps sequentially over a shared context dict."""

    def run(
        self,
        workflow: Workflow,
        initial_context: dict[str, Any] | None = None,
    ) -> WorkflowResult:
        context: dict[str, Any] = dict(initial_context or {})
        result = WorkflowResult(workflow_name=workflow.name, ok=True, context=context)
        for step in workflow.steps:
            started = time.monotonic()
            try:
                value = step.func(context)
            except Exception as exc:  # record and decide whether to stop
                duration = time.monotonic() - started
                logger.exception("단계 실패: %s", step.name)
                result.steps.append(
                    StepResult(step.name, False, duration, error=f"{type(exc).__name__}: {exc}")
                )
                result.ok = False
                if workflow.stop_on_error:
                    break
            else:
                duration = time.monotonic() - started
                logger.info("단계 완료: %s (%.2fs)", step.name, duration)
                result.steps.append(StepResult(step.name, True, duration, value=value))
        return result
