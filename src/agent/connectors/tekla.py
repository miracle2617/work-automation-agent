"""Tekla Structures connector: natural-language prompt → detailed steel 3D model files.

The connector works offline. It writes a Tekla Open API macro (C#), an IFC4 model,
a browser 3D viewer, an Excel BOM and a design report. Claude interpretation of free-form
prompts is optional (``use_llm=True``; credentials from ``ant auth login`` or ANTHROPIC_API_KEY).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector


class TeklaConnector(BaseConnector):
    name = "tekla"
    description = "자연어 → Tekla 철골 3D 모델(매크로·IFC·3D뷰어·물량·보고서) 자동 설계"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("design_model", self.design_model, "프롬프트로 설계·상세 모델·산출물 생성")
        self._register("parse_prompt", self.parse_prompt, "프롬프트를 설계 조건(JSON)으로 해석")

    def check_connection(self) -> dict[str, Any]:
        from agent.tekla.llm_parser import credentials_available

        llm = credentials_available(self.settings)
        return {
            "ok": True,
            "connector": self.name,
            "detail": "로컬 생성(자격증명 불필요). Claude 해석: " + ("사용 가능" if llm else "미설정(규칙 기반 파서 사용)"),
        }

    def parse_prompt(self, prompt: str, use_llm: bool = False) -> dict[str, Any]:
        from agent.tekla import TeklaDesignAgent, TeklaRun

        agent = TeklaDesignAgent(self.settings, use_llm=use_llm)
        run = TeklaRun(prompt=prompt)
        spec = agent.interpret(run)
        return {"title": run.title, "summary": spec.summary_ko(), "spec": asdict(spec), "warnings": run.warnings}

    def design_model(
        self,
        prompt: str,
        out_dir: str | None = None,
        use_llm: bool = False,
        formats: list[str] | None = None,
    ) -> dict[str, Any]:
        from agent.tekla import ALL_FORMATS, TeklaDesignAgent

        agent = TeklaDesignAgent(self.settings, use_llm=use_llm)
        run = agent.run(prompt, out_dir=out_dir, formats=tuple(formats) if formats else ALL_FORMATS)
        return {
            "title": run.title,
            "summary": run.summary_ko(),
            "stats": run.stats(),
            "files": {k: str(v) for k, v in run.files.items()},
            "out_dir": str(run.out_dir) if run.out_dir else None,
            "ok": run.ok,
        }
