"""Natural-language prompt -> structural design -> detailed Tekla steel 3D model + deliverables."""

from __future__ import annotations

from typing import Any

from agent.core.config import Settings
from agent.core.workflow import Step, Workflow, WorkflowResult, WorkflowRunner

DEMO_PROMPT = "3층 철골 사무실, X방향 8m 4경간, Y방향 7m 3경간, 1층 층고 4.5m, 기준층 4m, 역V형 가새"


def _interpret(context: dict[str, Any]) -> str:
    spec = context["agent"].interpret(context["run"])
    return spec.summary_ko()


def _design(context: dict[str, Any]) -> str:
    res = context["agent"].design(context["run"])
    return f"부재 검토 {len(res.checks)}건, 최대 D/C {res.max_ratio:.3f}"


def _build(context: dict[str, Any]) -> dict[str, Any]:
    model = context["agent"].build(context["run"])
    return model.stats()


def _check(context: dict[str, Any]) -> dict[str, int]:
    return context["agent"].check(context["run"])


def _export(context: dict[str, Any]) -> dict[str, str]:
    run = context["run"]
    files = context["agent"].export(run, context.get("out_dir"))
    context["output_dir"] = str(run.out_dir)
    context["viewer_path"] = str(files.get("viewer", ""))
    context["macro_path"] = str(files.get("macro", ""))
    context["summary"] = run.summary_ko()
    return {k: str(v) for k, v in files.items()}


def build_workflow() -> Workflow:
    return Workflow(
        name="tekla_design",
        description="자연어 요구사항 → 구조설계 → Tekla 철골 상세 3D 모델(매크로·IFC·뷰어·물량·보고서)",
        steps=[
            Step("요구사항 해석", _interpret),
            Step("구조 설계", _design),
            Step("3D 상세 모델 생성", _build),
            Step("간섭·볼트 검사", _check),
            Step("산출물 생성", _export),
        ],
    )


def run(
    settings: Settings | None = None,
    demo: bool = False,
    prompt: str | None = None,
    out_dir: str | None = None,
    use_llm: bool = False,
) -> WorkflowResult:
    from agent.tekla import TeklaDesignAgent, TeklaRun

    settings = settings or Settings()
    agent = TeklaDesignAgent(settings, use_llm=use_llm)
    context: dict[str, Any] = {
        "agent": agent,
        "run": TeklaRun(prompt=(prompt or DEMO_PROMPT).strip()),
        "out_dir": out_dir,
    }
    return WorkflowRunner().run(build_workflow(), context)


if __name__ == "__main__":
    result = run(demo=True)
    print(result.summary())
    print(result.context.get("summary", ""))
