"""Design report (Markdown + Word) — one block list rendered to both formats."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agent.tekla.export import tables as T
from agent.tekla.model import SteelModel
from agent.tekla.spec import USAGE_KO

if TYPE_CHECKING:  # pragma: no cover
    from agent.tekla.clash import BoltIssue, Clash
    from agent.tekla.design import DesignResult

SYSTEM_KO = {
    "omf": "보통모멘트골조(OMF)",
    "ocbf-v": "보통중심가새골조 – 역V형",
    "ocbf-x": "보통중심가새골조 – X형",
    "ocbf-single": "보통중심가새골조 – 단일가새",
}
CONNECTION_KO = {"shear_plate": "전단 플레이트(핀)", "end_plate": "확장 엔드플레이트(강접)"}
BASE_KO = {"pinned": "핀 주각(앵커 4개)", "fixed": "고정 주각(리브 보강)"}


@dataclass
class Report:
    title: str
    blocks: list[tuple[str, Any]] = field(default_factory=list)

    def h(self, text: str, level: int = 2) -> None:
        self.blocks.append(("h", (level, text)))

    def p(self, text: str) -> None:
        self.blocks.append(("p", text))

    def bullets(self, items: list[str]) -> None:
        if items:
            self.blocks.append(("ul", list(items)))

    def table(self, headers: list[str], rows: list[list[Any]]) -> None:
        self.blocks.append(("table", (headers, rows)))

    # ------------------------------------------------------------ render
    def markdown(self) -> str:
        out = [f"# {self.title}", ""]
        for kind, data in self.blocks:
            if kind == "h":
                level, text = data
                out += ["#" * level + " " + text, ""]
            elif kind == "p":
                out += [data, ""]
            elif kind == "ul":
                out += [f"- {x}" for x in data] + [""]
            elif kind == "table":
                headers, rows = data
                out.append("| " + " | ".join(headers) + " |")
                out.append("|" + "|".join("---" for _ in headers) + "|")
                for r in rows:
                    out.append("| " + " | ".join(_cell(v).replace("|", "/") for v in r) + " |")
                out.append("")
        return "\n".join(out)

    def docx(self, path: Path) -> Path:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "Malgun Gothic"
        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Malgun Gothic")
        style.font.size = Pt(10)
        t = doc.add_heading(self.title, level=0)
        t.alignment = WD_ALIGN_PARAGRAPH.LEFT
        for kind, data in self.blocks:
            if kind == "h":
                level, text = data
                doc.add_heading(text, level=min(level, 4))
            elif kind == "p":
                doc.add_paragraph(data)
            elif kind == "ul":
                for x in data:
                    doc.add_paragraph(x, style="List Bullet")
            elif kind == "table":
                headers, rows = data
                tbl = doc.add_table(rows=1, cols=len(headers))
                tbl.style = "Light Grid Accent 1"
                for i, hd in enumerate(headers):
                    cell = tbl.rows[0].cells[i]
                    cell.text = hd
                    for r in cell.paragraphs[0].runs:
                        r.font.bold = True
                for row in rows:
                    cells = tbl.add_row().cells
                    for i, v in enumerate(row):
                        cells[i].text = _cell(v)
                        if isinstance(v, str) and v == "NG":
                            for r in cells[i].paragraphs[0].runs:
                                r.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
                for row in tbl.rows:
                    for c in row.cells:
                        for par in c.paragraphs:
                            for r in par.runs:
                                r.font.size = Pt(8.5)
                doc.add_paragraph()
        doc.save(path)
        return path


def _cell(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.3f}" if abs(v) < 10 else f"{v:,.1f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def build_report(
    model: SteelModel,
    result: "DesignResult",
    clashes: "list[Clash] | None" = None,
    bolt_issues: "list[BoltIssue] | None" = None,
    title: str = "",
    files: dict[str, str] | None = None,
) -> Report:
    spec = result.spec
    st = model.stats()
    rep = Report(title or model.name)
    rep.p(spec.summary_ko())

    rep.h("1. 요청 및 해석")
    rep.table(["항목", "내용"], [
        ["입력 프롬프트", spec.source_prompt or "-"],
        ["해석 방식", "Claude API (구조화 출력)" if spec.parser != "rules" else "규칙 기반 한국어 파서"],
        ["구조 형식", "단층 박공 라멘(포털 프레임)" if spec.structure_type == "portal_frame" else "다층 철골 골조"],
        ["용도", USAGE_KO.get(spec.usage, spec.usage)],
        ["X방향 스팬(mm)", " + ".join(f"{s:g}" for s in spec.spans_x) + f" = {spec.length_x:g}"],
        ["Y방향 스팬(mm)", " + ".join(f"{s:g}" for s in spec.spans_y) + f" = {spec.length_y:g}"],
        ["층고 / 처마높이(mm)", (f"처마 {spec.eave_height:g}, 경사 {spec.roof_slope:.3g}" if spec.structure_type == "portal_frame"
                           else " / ".join(f"{h:g}" for h in spec.story_heights))],
        ["강종", spec.steel_grade],
        ["접합 / 주각", f"{CONNECTION_KO.get(spec.connection, spec.connection)} / {BASE_KO.get(spec.base, spec.base)}"],
    ])
    rep.bullets([f"가정: {a}" for a in spec.assumptions] + [f"메모: {n}" for n in spec.notes])

    rep.h("2. 설계 하중 및 지진")
    rows = [[k, round(v, 3)] for k, v in result.loads.items()]
    rows += [[f"지진 {k}", round(v, 4)] for k, v in result.seismic.items()]
    rep.table(["항목", "값 (kN/m², kN)"], rows)
    if result.story_shear:
        rep.table(["층", "층전단력 (kN)"], [[f"{i}층", round(v, 1)] for i, v in enumerate(result.story_shear, start=1)])
    if spec.structure_type == "portal_frame":
        rep.p("해석: 2D 직접강성법 골조해석(라멘 프레임). 하중조합 1.4D, 1.2D+1.6Lr, 1.2D+0.5Lr±1.3W, 0.9D+1.3W, "
              "1.2D+1.0E+0.2S (LRFD). 지진하중은 등가정적법(KDS 41 17 00).")
    elif spec.bracing == "none":
        rep.p("해석: 중력 1.2D+1.6L 단순보 설계, 횡력은 등가정적 지진하중(KDS 41 17 00)과 풍하중 중 큰 값을 "
              "2D 직접강성법 모멘트골조 해석에 적용 (1.2D+1.6L, 1.2D+1.0L±1.0E/W, 0.9D+1.0E/W).")
    else:
        rep.p("해석: 중력 1.2D+1.6L 단순보 설계, 횡력은 등가정적 지진하중(KDS 41 17 00)과 풍하중 중 큰 값의 "
              "층전단력을 가새 구면에 정역학적으로 분배 (가새 축력, 기둥 전도 축력 포함).")

    rep.h("3. 구조 시스템 및 부재 단면")
    if result.systems:
        rep.bullets([f"{k.upper()}방향: {SYSTEM_KO.get(v, v)}" for k, v in result.systems.items()])
    rep.table(["부재 그룹", "단면"], [[k, p.name] for k, p in result.profiles.items()])

    rep.h("4. 부재 검토 (LRFD)")
    rep.table(["그룹", "단면", "길이(mm)", "소요강도", "설계강도", "D/C", "지배", "판정"],
              [[c.group, c.profile, round(c.length_mm), c.demand, c.capacity, round(c.ratio, 3), c.governing,
                "OK" if c.ok else "NG"] for c in result.checks])
    rep.p(f"최대 검토비 D/C = {result.max_ratio:.3f} "
          + ("— 모든 부재 만족." if result.max_ratio <= 1.0 else "— 1.0 초과 부재가 있어 단면 조정 필요."))
    rep.bullets(result.notes)

    rep.h("5. 접합부 상세")
    rep.table(["형식", "상세", "개소"], [[k, d, n] for k, d, n in T.connection_rows(model)])

    rep.h("6. 물량")
    rep.table(["항목", "값"], [
        ["강재량 (t)", round(st["weight_t"], 2)],
        ["형강 부재 (개)", st["members"]],
        ["플레이트 (개)", st["plates"]],
        ["어셈블리 (개)", len(model.assemblies())],
        ["고장력볼트 (개)", st["bolts"]],
        ["용접 (개소)", st["welds"]],
        ["도장면적 (m²)", round(T.paint_area(model), 1)],
    ])
    rep.table(["구분", "수량", "중량(kg)"], [[T.role_ko(r), n, round(w, 1)] for r, n, w in T.weight_by_role(model)])
    rep.table(["볼트", "길이(mm)", "등급", "구분", "수량"],
              [[b.size, b.length, b.grade, "현장" if b.site else "공장", b.count] for b in T.bolt_rows(model)])

    rep.h("7. 모델 품질 검사")
    checks = []
    if clashes is not None:
        checks.append(f"부재 간 간섭(관입 > 0.6 mm): {len(clashes)}건")
    if bolt_issues is not None:
        checks.append(f"볼트 관통·연단거리(≥1.2d) 검사 이상: {len(bolt_issues)}건")
    rep.bullets(checks)
    issues = [c.describe(model) for c in (clashes or [])[:20]] + [b.describe(model) for b in (bolt_issues or [])[:20]]
    rep.bullets(issues)

    rep.h("8. Tekla Structures 반영")
    rep.bullets([
        "tekla_macro.cs — 모델링 매크로: 모델 폴더(또는 XS_MACRO_DIRECTORY)의 modeling 폴더에 복사 후 "
        "[응용 프로그램 및 컴포넌트 > 매크로]에서 실행. 그리드·부재·플레이트·볼트·용접·따내기·피팅·UDA를 생성",
        "실행 후 번호 매기기(Numbering)를 수행하면 부재/어셈블리 마크가 확정됨 (본 보고서 마크와 동일 규칙: 형상 기준)",
        "프로파일/재질/볼트 규격은 환경 카탈로그에서 자동 선택 (없으면 파라메트릭 HI 단면, 일반 재질로 대체)",
        "tekla_console/ — 동일 빌더를 .NET Framework 콘솔 앱으로 제공 (Tekla 실행 중 dotnet build && run)",
        "model.ifc — IFC4 (형상·어셈블리·볼트·용접·속성) : Tekla 참조모델 또는 IFC 객체 변환으로 사용 가능",
        "viewer.html — 브라우저 3D 뷰어 (부재 선택, 어셈블리, 단면 절단, 검토표)",
    ])
    if files:
        rep.table(["산출물", "경로"], [[k, v] for k, v in files.items()])

    rep.h("9. 유의사항")
    rep.p("본 결과는 자연어 요구사항으로부터 자동 생성한 기본설계 수준의 모델입니다. 실제 시공·제작 전에 "
          "구조기술사의 검토(하중, 접합부 상세, 처짐·진동, 기초)를 반드시 거쳐야 합니다.")
    return rep


def export_report(
    model: SteelModel,
    result: "DesignResult",
    folder: str | Path,
    clashes: "list[Clash] | None" = None,
    bolt_issues: "list[BoltIssue] | None" = None,
    title: str = "",
    files: dict[str, str] | None = None,
    stem: str = "design_report",
) -> tuple[Path, Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rep = build_report(model, result, clashes, bolt_issues, title, files)
    md = folder / f"{stem}.md"
    md.write_text(rep.markdown(), encoding="utf-8")
    dx = rep.docx(folder / f"{stem}.docx")
    return md, dx
