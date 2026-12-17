"""Tekla steel design agent: parsing, design, detailed model quality and exporters."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from agent.core.config import Settings
from agent.tekla import TeklaDesignAgent, TeklaRun
from agent.tekla.builder import build_model
from agent.tekla.clash import check_bolts, find_clashes
from agent.tekla.design import design
from agent.tekla.nl_parser import parse_prompt

OFFICE = "3층 철골 사무실, X방향 8m 4경간, Y방향 7m 3경간, 1층 층고 4.5m, 기준층 4m, 역V형 가새"
WAREHOUSE = "폭 24m 길이 60m 철골 창고, 처마높이 9m, 지붕경사 1/10, 프레임 간격 7.5m"

MODEL_CASES = [
    OFFICE,
    WAREHOUSE,
    "5층 철골 모멘트골조 사무실 X방향 7m 5경간 Y방향 8m 3경간 층고 4m",
    "4층 철골 병원, X방향 8m 3경간, Y방향 7m 2경간, 층고 4m, X형 가새, SM355, 고정주각",
    "2층 철골 학교 X방향 9m 3경간 Y방향 7.5m 2경간 단일 가새",
    "물류창고 폭 60m 길이 90m 처마 12m 2경간",
    "물류창고 폭 15m 길이 48m 처마 6m 경사 5% 프레임 간격 9m M24",
]


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings({"AGENT_OUTPUT_DIR": str(tmp_path)})


# ------------------------------------------------------------------ parsing
def test_parse_braced_frame_prompt() -> None:
    spec = parse_prompt(OFFICE)
    assert spec.structure_type == "braced_frame"
    assert spec.spans_x == [8000] * 4
    assert spec.spans_y == [7000] * 3
    assert spec.story_heights == [4500, 4000, 4000]
    assert spec.bracing == "v"


def test_parse_decimal_spans_and_options() -> None:
    spec = parse_prompt("4층 철골 병원, X방향 7.2m 5경간, Y방향 8.4m 3경간, 층고 4m, X형 가새, SM355, 고정주각")
    assert spec.spans_x == [7200] * 5
    assert spec.spans_y == [8400] * 3
    assert spec.story_heights == [4000] * 4
    assert (spec.bracing, spec.base, spec.steel_grade) == ("x", "fixed", "SM355")


def test_parse_portal_prompt() -> None:
    spec = parse_prompt(WAREHOUSE)
    assert spec.structure_type == "portal_frame"
    assert spec.spans_y == [24000]
    assert sum(spec.spans_x) == 60000 and max(spec.spans_x) == 7500
    assert spec.eave_height == 9000
    assert spec.roof_slope == pytest.approx(0.1)


def test_parse_multi_span_portal() -> None:
    spec = parse_prompt("물류창고 폭 60m 길이 90m 처마 12m 2경간")
    assert spec.spans_y == [30000, 30000]


# ------------------------------------------------------------------ design + model
@pytest.mark.parametrize("prompt", MODEL_CASES)
def test_model_is_clash_free_and_bolts_valid(prompt: str) -> None:
    res = design(parse_prompt(prompt))
    assert res.max_ratio <= 1.0, [(c.group, c.ratio) for c in res.checks if c.ratio > 1]
    model = build_model(res)
    st = model.stats()
    assert st["members"] > 20 and st["plates"] > 50 and st["bolts"] > 50 and st["welds"] > 20
    clashes = find_clashes(model)
    assert not clashes, [c.describe(model) for c in clashes[:5]]
    issues = check_bolts(model)
    assert not issues, [b.describe(model) for b in issues[:5]]


def test_numbering_and_assemblies() -> None:
    model = build_model(design(parse_prompt(OFFICE)))
    assert all(p.mark and p.assembly_mark for p in model.parts.values())
    asm = model.assemblies()
    assert sum(len(v) for v in asm.values()) == len(model.parts)
    # identical parts share a mark
    columns = [p for p in model.parts.values() if p.role == "column"]
    assert len({p.mark for p in columns}) < len(columns)


# ------------------------------------------------------------------ agent + exporters
def test_agent_exports_all_formats(settings: Settings, tmp_path: Path) -> None:
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    run = TeklaDesignAgent(settings).run(WAREHOUSE, out_dir=tmp_path / "wh")
    assert run.ok
    for key in ("macro", "console", "ifc", "viewer", "xlsx", "report", "docx", "spec"):
        assert Path(run.files[key]).exists(), key
    macro = Path(run.files["macro"]).read_text(encoding="utf-8-sig")
    assert "Tekla.Technology.Akit.UserScript" in macro and "BoltArray" in macro and "Fitting" in macro
    assert macro.count("\nB|") + macro.count('@"B|') == len(run.model.bolts)
    ifc = Path(run.files["ifc"]).read_text(encoding="ascii")
    assert ifc.startswith("ISO-10303-21;") and "FILE_SCHEMA(('IFC4'))" in ifc
    assert ifc.count("=IFCCOLUMN(") >= 2 * len(run.result.spec.spans_x)
    viewer = Path(run.files["viewer"]).read_text(encoding="utf-8")
    assert viewer.startswith("<!DOCTYPE html>") and "three" in viewer.lower()
    data = json.loads(Path(run.files["spec"]).read_text(encoding="utf-8"))
    assert data["stats"]["clashes"] == 0
    from openpyxl import load_workbook

    wb = load_workbook(run.files["xlsx"])
    assert {"요약", "부재목록", "어셈블리", "볼트", "용접", "구조검토", "입력해석"} <= set(wb.sheetnames)
    assert "부재 검토" in Path(run.files["report"]).read_text(encoding="utf-8")


def test_ifc_schema_valid(tmp_path: Path) -> None:
    pytest.importorskip("ifcopenshell")
    import ifcopenshell
    import ifcopenshell.validate

    from agent.tekla.export.ifc import export_ifc

    model = build_model(design(parse_prompt("단층 철골 상가 12m x 18m 층고 5m")))
    path = export_ifc(model, tmp_path / "m.ifc")
    f = ifcopenshell.open(str(path))
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(f, log)
    assert log.statements == []
    assert len(f.by_type("IfcElementAssembly")) == len(model.assemblies())


@pytest.mark.skipif(shutil.which("mcs") is None, reason="Mono C# compiler not installed")
def test_macro_compiles_against_api_stub(tmp_path: Path) -> None:
    from agent.tekla.export.tekla_macro import export_macro

    stub = Path(__file__).parent / "fixtures" / "TeklaApiStub.cs"
    model = build_model(design(parse_prompt(OFFICE)))
    macro = export_macro(model, tmp_path / "macro.cs")
    runner = tmp_path / "Runner.cs"
    runner.write_text("public static class Runner { public static void Main() { "
                      "System.Console.WriteLine(SteelModelBuilder.Build(new Tekla.Structures.Model.Model())); } }")
    exe = tmp_path / "run.exe"
    out = subprocess.run(["mcs", "-nowarn:162,219", f"-out:{exe}", str(stub), str(macro), str(runner)],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    if shutil.which("mono"):
        res = subprocess.run(["mono", str(exe)], capture_output=True, text=True, timeout=120)
        assert res.returncode == 0, res.stderr
        assert res.stdout.rstrip().endswith("오류 0"), res.stdout


def test_connector_and_workflow(settings: Settings, tmp_path: Path) -> None:
    from agent.core.registry import builtin_registry
    from workflows import tekla_design

    tekla = builtin_registry(settings).get("tekla")
    assert tekla.check_connection()["ok"]
    parsed = tekla.run_action("parse_prompt", prompt=WAREHOUSE)
    assert parsed["spec"]["structure_type"] == "portal_frame"
    result = tekla_design.run(settings=settings, prompt=OFFICE, out_dir=str(tmp_path / "wf"))
    assert result.ok, result.summary()
    assert Path(result.context["viewer_path"]).exists()


def test_cli_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    from agent.cli import main

    assert main(["tekla", "--dry-run", WAREHOUSE]) == 0
    assert "라프터" in capsys.readouterr().out


def test_llm_flag_falls_back_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    import agent.tekla.llm_parser as llm

    def fail(prompt: str, model: str | None = None, effort: str = "medium"):
        raise llm.ConfigurationError("no credentials")

    monkeypatch.setattr(llm, "parse_with_claude", fail)
    agent = TeklaDesignAgent(Settings({}), use_llm=True)
    run = TeklaRun(prompt=WAREHOUSE)
    spec = agent.interpret(run)
    assert spec.structure_type == "portal_frame"
    assert run.warnings and "규칙 기반" in run.warnings[0]
