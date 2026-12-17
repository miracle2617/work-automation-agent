"""Natural-language → Tekla Structures steel model agent.

Pipeline (each stage is a method so the workflow runner and the CLI share it):

1. interpret  – Korean/English prompt → BuildingSpec (rule parser, or Claude with ``use_llm``)
2. design     – loads, seismic, frame analysis, LRFD member and connection design
3. build      – detailed 3D model: members, plates, bolts, welds, fittings, copes, assemblies, marks
4. check      – clash detection and bolt checks (pass-through, edge distance)
5. export     – Tekla C# macro (+ console project), IFC4, 3D viewer, Excel BOM, report, spec JSON
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.core.config import Settings
from agent.core.observability import get_logger
from agent.tekla.builder import build_model
from agent.tekla.clash import BoltIssue, Clash, check_bolts, find_clashes
from agent.tekla.design import DesignResult, design
from agent.tekla.model import SteelModel
from agent.tekla.nl_parser import parse_prompt
from agent.tekla.spec import USAGE_KO, BuildingSpec

logger = get_logger("tekla")

DEFAULT_NAME = "철골 구조물"
ALL_FORMATS = ("macro", "console", "ifc", "viewer", "xlsx", "report", "spec")


def derive_title(spec: BuildingSpec) -> str:
    if spec.name and spec.name != DEFAULT_NAME:
        return spec.name
    usage = USAGE_KO.get(spec.usage, spec.usage)
    if spec.structure_type == "portal_frame":
        return f"철골 {usage} {spec.length_y / 1000:g}×{spec.length_x / 1000:g} m (박공 라멘)"
    system = "모멘트골조" if spec.bracing == "none" else "가새골조"
    return f"{spec.n_stories}층 철골 {usage} {spec.length_x / 1000:g}×{spec.length_y / 1000:g} m ({system})"


@dataclass
class TeklaRun:
    prompt: str
    spec: BuildingSpec | None = None
    result: DesignResult | None = None
    model: SteelModel | None = None
    clashes: list[Clash] = field(default_factory=list)
    bolt_issues: list[BoltIssue] = field(default_factory=list)
    files: dict[str, Path] = field(default_factory=dict)
    out_dir: Path | None = None
    title: str = ""
    timings: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.model is not None and not self.clashes and not self.bolt_issues

    def stats(self) -> dict[str, Any]:
        st = dict(self.model.stats()) if self.model else {}
        if self.result is not None:
            st["max_ratio"] = round(self.result.max_ratio, 3)
        st["clashes"] = len(self.clashes)
        st["bolt_issues"] = len(self.bolt_issues)
        return st

    def summary_ko(self) -> str:
        lines = [f"■ {self.title}"]
        if self.spec is not None:
            lines.append(f"  {self.spec.summary_ko()}")
        if self.model is not None:
            st = self.model.stats()
            lines.append(
                f"  강재량 {st['weight_t']:.1f} t · 부재 {st['members']:,} · 플레이트 {st['plates']:,} · "
                f"볼트 {st['bolts']:,} · 용접 {st['welds']:,} · 접합부 {st['connections']:,}"
            )
        if self.result is not None:
            lines.append(f"  최대 검토비 D/C {self.result.max_ratio:.3f} "
                         + ("(전 부재 OK)" if self.result.max_ratio <= 1.0 else "(1.0 초과 — 단면 조정 필요)"))
        lines.append(f"  간섭 {len(self.clashes)}건 · 볼트 검사 이상 {len(self.bolt_issues)}건")
        for w in self.warnings:
            lines.append(f"  ! {w}")
        if self.spec is not None:
            for a in self.spec.assumptions[:8]:
                lines.append(f"  - 가정: {a}")
            for n in self.spec.notes[:5]:
                lines.append(f"  - 메모: {n}")
        if self.files:
            lines.append("  산출물:")
            for k, v in self.files.items():
                lines.append(f"    {k:<8} {v}")
        return "\n".join(lines)


class TeklaDesignAgent:
    """Prompt → detailed steel model → Tekla/IFC/BOM/report files."""

    def __init__(self, settings: Settings | None = None, use_llm: bool = False, llm_model: str | None = None) -> None:
        self.settings = settings or Settings()
        self.use_llm = use_llm
        self.llm_model = llm_model

    # ------------------------------------------------------------ stages
    def interpret(self, run: TeklaRun) -> BuildingSpec:
        t = time.monotonic()
        spec: BuildingSpec | None = None
        if self.use_llm:
            from agent.tekla.llm_parser import parse_with_claude

            try:
                spec = parse_with_claude(run.prompt, model=self.llm_model)
            except Exception as exc:  # fall back to the rule parser, but say so
                run.warnings.append(f"Claude 해석 실패 → 규칙 기반 파서 사용 ({exc})")
                logger.warning("LLM parse failed: %s", exc)
        if spec is None:
            spec = parse_prompt(run.prompt)
        spec = spec.normalized()
        run.spec = spec
        run.title = derive_title(spec)
        if spec.name == DEFAULT_NAME:
            spec.name = run.title
        run.timings["interpret"] = time.monotonic() - t
        return spec

    def design(self, run: TeklaRun) -> DesignResult:
        assert run.spec is not None
        t = time.monotonic()
        run.result = design(run.spec)
        run.timings["design"] = time.monotonic() - t
        return run.result

    def build(self, run: TeklaRun) -> SteelModel:
        assert run.result is not None
        t = time.monotonic()
        run.model = build_model(run.result)
        run.model.name = run.title
        run.timings["build"] = time.monotonic() - t
        return run.model

    def check(self, run: TeklaRun) -> dict[str, int]:
        assert run.model is not None
        t = time.monotonic()
        run.clashes = find_clashes(run.model)
        run.bolt_issues = check_bolts(run.model)
        run.timings["check"] = time.monotonic() - t
        return {"clashes": len(run.clashes), "bolt_issues": len(run.bolt_issues)}

    def export(self, run: TeklaRun, out_dir: str | Path | None = None, formats: tuple[str, ...] = ALL_FORMATS) -> dict[str, Path]:
        assert run.model is not None and run.result is not None and run.spec is not None
        t = time.monotonic()
        folder = Path(out_dir) if out_dir else self.settings.output_dir / "tekla" / datetime.now().strftime("%Y%m%d_%H%M%S")
        folder.mkdir(parents=True, exist_ok=True)
        run.out_dir = folder
        model, res = run.model, run.result
        files: dict[str, Path] = {}
        planned = {
            "macro": "tekla_macro.cs",
            "console": "tekla_console/",
            "ifc": "model.ifc",
            "viewer": "viewer.html",
            "xlsx": "bom.xlsx",
            "report": "design_report.md / .docx",
            "spec": "spec.json",
        }
        listing = {k: v for k, v in planned.items() if k in formats}
        if "macro" in formats:
            from agent.tekla.export.tekla_macro import export_macro

            files["macro"] = export_macro(model, folder / "tekla_macro.cs", run.title)
        if "console" in formats:
            from agent.tekla.export.tekla_macro import export_console_project

            files["console"] = export_console_project(model, folder / "tekla_console", run.title)
        if "ifc" in formats:
            from agent.tekla.export.ifc import export_ifc

            files["ifc"] = export_ifc(model, folder / "model.ifc", run.title, run.spec.summary_ko())
        if "viewer" in formats:
            from agent.tekla.export.viewer import export_viewer

            checks = [dict(group=c.group, profile=c.profile, demand=c.demand, capacity=c.capacity, ratio=c.ratio,
                           governing=c.governing) for c in res.checks]
            meta = {"name": run.title, "title": run.title, "subtitle": run.spec.summary_ko(), "prompt": run.prompt,
                    "clashes": len(run.clashes), "bolt_issues": len(run.bolt_issues)}
            files["viewer"] = export_viewer(model, folder / "viewer.html", meta=meta, checks=checks)
        if "xlsx" in formats:
            from agent.tekla.export.bom import export_bom

            files["xlsx"] = export_bom(model, folder / "bom.xlsx", res, run.clashes, run.bolt_issues, run.title, listing)
        if "report" in formats:
            from agent.tekla.export.report import export_report

            md, dx = export_report(model, res, folder, run.clashes, run.bolt_issues, run.title, listing)
            files["report"] = md
            files["docx"] = dx
        if "spec" in formats:
            path = folder / "spec.json"
            data = {"prompt": run.prompt, "title": run.title, "spec": asdict(run.spec), "stats": run.stats(),
                    "profiles": {k: p.name for k, p in res.profiles.items()}, "warnings": run.warnings}
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            files["spec"] = path
        run.files = files
        run.timings["export"] = time.monotonic() - t
        return files

    # ------------------------------------------------------------ all
    def run(self, prompt: str, out_dir: str | Path | None = None, formats: tuple[str, ...] = ALL_FORMATS) -> TeklaRun:
        run = TeklaRun(prompt=prompt.strip())
        self.interpret(run)
        self.design(run)
        self.build(run)
        self.check(run)
        if formats:
            self.export(run, out_dir, formats)
        logger.info("tekla run: %s", run.stats())
        return run
