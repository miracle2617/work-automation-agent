"""Excel bill of materials (부재/어셈블리/볼트/용접/접합부/구조검토/입력해석)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from agent.tekla.export import tables as T
from agent.tekla.model import SteelModel

if TYPE_CHECKING:  # pragma: no cover
    from agent.tekla.clash import BoltIssue, Clash
    from agent.tekla.design import DesignResult

HEAD_FILL = PatternFill("solid", fgColor="141517")
HEAD_FONT = Font(bold=True, color="FFFFFF")
ACCENT = PatternFill("solid", fgColor="FF4F00")
TOTAL_FILL = PatternFill("solid", fgColor="E9EAEC")
THIN = Side(style="thin", color="C9CCD1")
BORDER = Border(bottom=THIN)


def _sheet(wb: Workbook, title: str, headers: list[str], rows: list[list[Any]], widths: list[int],
           formats: dict[int, str] | None = None, total: dict[int, str] | None = None) -> Any:
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
    n = len(rows)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for col, fmt in (formats or {}).items():
        for r in range(2, n + 2):
            ws.cell(row=r, column=col).number_format = fmt
    if total and n:
        tr = n + 2
        ws.cell(row=tr, column=1, value="합계").font = Font(bold=True)
        for col, kind in total.items():
            L = get_column_letter(col)
            c = ws.cell(row=tr, column=col, value=f"={kind}({L}2:{L}{n + 1})")
            c.font = Font(bold=True)
            if formats and col in formats:
                c.number_format = formats[col]
        for c in range(1, len(headers) + 1):
            ws.cell(row=tr, column=c).fill = TOTAL_FILL
    ws.freeze_panes = "A2"
    if n:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{n + 1}"
    ws.row_dimensions[1].height = 30
    return ws


def export_bom(
    model: SteelModel,
    path: str | Path,
    result: "DesignResult | None" = None,
    clashes: "list[Clash] | None" = None,
    bolt_issues: "list[BoltIssue] | None" = None,
    title: str = "",
    files: dict[str, str] | None = None,
) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "요약"
    st = model.stats()
    spec = result.spec if result else None
    ws["A1"] = title or model.name
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = spec.summary_ko() if spec else ""
    ws["A2"].font = Font(color="5A5F66")
    rows: list[tuple[str, Any, str]] = [
        ("입력 프롬프트", spec.source_prompt if spec else "", ""),
        ("강재량", st["weight_t"], "t"),
        ("부재 (형강)", st["members"], "개"),
        ("플레이트", st["plates"], "개"),
        ("어셈블리", len(model.assemblies()), "개"),
        ("고장력볼트", st["bolts"], "개"),
        ("앵커볼트", sum(1 for p in model.parts.values() if p.role == "anchor"), "개"),
        ("용접", st["welds"], "개소"),
        ("접합부", st["connections"], "개소"),
        ("도장면적", T.paint_area(model), "m²"),
    ]
    if result is not None:
        rows.append(("최대 검토비 (D/C)", result.max_ratio, ""))
    if clashes is not None:
        rows.append(("간섭 (clash)", len(clashes), "건"))
    if bolt_issues is not None:
        rows.append(("볼트 검사 이상", len(bolt_issues), "건"))
    for i, (k, v, u) in enumerate(rows, start=4):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        c = ws.cell(row=i, column=2, value=v)
        if isinstance(v, float):
            c.number_format = "#,##0.00" if k != "강재량" else "#,##0.0"
        elif isinstance(v, int):
            c.number_format = "#,##0"
        ws.cell(row=i, column=3, value=u)
        for col in (1, 2, 3):
            ws.cell(row=i, column=col).border = BORDER
    r = 4 + len(rows) + 1
    if files:
        ws.cell(row=r, column=1, value="산출물").font = Font(bold=True, color="FF4F00")
        for k, v in files.items():
            r += 1
            ws.cell(row=r, column=1, value=k)
            ws.cell(row=r, column=2, value=v)
        r += 2
    ws.cell(row=r, column=1, value="부재별 중량").font = Font(bold=True, color="FF4F00")
    for role, n, w in T.weight_by_role(model):
        r += 1
        ws.cell(row=r, column=1, value=T.role_ko(role))
        ws.cell(row=r, column=2, value=n).number_format = "#,##0"
        ws.cell(row=r, column=3, value=round(w, 1)).number_format = "#,##0.0"
        ws.cell(row=r, column=4, value="kg")
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 60
    ws.column_dimensions["C"].width = 12

    parts = T.part_rows(model)
    _sheet(wb, "부재목록",
           ["부재마크", "이름", "구분", "규격", "재질", "길이(mm)", "수량", "단위중량(kg)", "총중량(kg)", "도장면적(m²/개)"],
           [[p.mark, p.name, T.role_ko(p.role), p.description, p.material, round(p.length), p.count, round(p.unit_weight, 2),
             round(p.total_weight, 2), round(p.area_m2, 3)] for p in parts],
           [11, 18, 14, 26, 9, 10, 7, 12, 12, 13], {6: "#,##0", 7: "#,##0", 8: "#,##0.00", 9: "#,##0.0", 10: "0.000"},
           {7: "SUM", 9: "SUM"})
    asm = T.assembly_rows(model)
    _sheet(wb, "어셈블리",
           ["어셈블리마크", "주부재마크", "이름", "구분", "주부재 규격", "수량", "구성부재수", "길이(mm)", "단위중량(kg)", "총중량(kg)"],
           [[a.mark, a.main_mark, a.name, T.role_ko(a.role), a.description, a.count, a.parts, round(a.length), round(a.unit_weight, 1),
             round(a.total_weight, 1)] for a in asm],
           [13, 11, 18, 14, 24, 7, 10, 10, 12, 12], {6: "#,##0", 8: "#,##0", 9: "#,##0.0", 10: "#,##0.0"}, {6: "SUM", 10: "SUM"})
    bolts = T.bolt_rows(model)
    ws_b = _sheet(wb, "볼트", ["규격", "길이(mm)", "등급", "구분", "그룹수", "수량"],
                  [[b.size, b.length, b.grade, "현장" if b.site else "공장", b.groups, b.count] for b in bolts],
                  [9, 10, 9, 8, 9, 10], {2: "#,##0", 5: "#,##0", 6: "#,##0"}, {5: "SUM", 6: "SUM"})
    anchors = T.anchor_rows(model)
    if anchors:
        r = len(bolts) + 5
        ws_b.cell(row=r, column=1, value="앵커볼트").font = Font(bold=True, color="FF4F00")
        for s, L, n in anchors:
            r += 1
            ws_b.cell(row=r, column=1, value=s)
            ws_b.cell(row=r, column=2, value=L)
            ws_b.cell(row=r, column=3, value="SS275")
            ws_b.cell(row=r, column=4, value="매입")
            ws_b.cell(row=r, column=6, value=n)
    welds = T.weld_rows(model)
    _sheet(wb, "용접", ["형식", "각장/두께(mm)", "구분", "개소", "용접길이(m)"],
           [["완전용입(CJP)" if w.kind == "cjp" else "필릿", w.size, "공장" if w.shop else "현장", w.count, round(w.length_m, 2)] for w in welds],
           [14, 13, 8, 8, 12], {4: "#,##0", 5: "#,##0.00"}, {4: "SUM", 5: "SUM"})
    _sheet(wb, "접합부", ["형식", "상세", "개소"], [[k, d, n] for k, d, n in T.connection_rows(model)], [18, 90, 8],
           {3: "#,##0"}, {3: "SUM"})

    if result is not None:
        ws_c = _sheet(wb, "구조검토", ["그룹", "구분", "단면", "길이(mm)", "소요강도", "설계강도", "검토비", "지배조건", "판정"],
                      [[c.group, c.role, c.profile, round(c.length_mm), c.demand, c.capacity, round(c.ratio, 3), c.governing,
                        "OK" if c.ok else "NG"] for c in result.checks],
                      [20, 10, 22, 10, 30, 26, 9, 22, 7], {4: "#,##0", 7: "0.000"})
        n = len(result.checks)
        if n:
            ws_c.conditional_formatting.add(f"G2:G{n + 1}", CellIsRule(operator="greaterThan", formula=["1"],
                                                                        fill=PatternFill("solid", fgColor="FFC7CE")))
            ws_c.conditional_formatting.add(f"G2:G{n + 1}", CellIsRule(operator="between", formula=["0.9", "1"],
                                                                        fill=PatternFill("solid", fgColor="FFE7B3")))
        spec_rows: list[list[Any]] = []
        for k, v in asdict(result.spec).items():
            if k in ("notes", "assumptions"):
                continue
            spec_rows.append(["입력", k, ", ".join(f"{x:g}" if isinstance(x, float) else str(x) for x in v) if isinstance(v, list) else v])
        for k, v in result.loads.items():
            spec_rows.append(["하중", k, round(v, 3)])
        for k, v in result.seismic.items():
            spec_rows.append(["지진", k, round(v, 4)])
        for i, v in enumerate(result.story_shear, start=1):
            spec_rows.append(["층전단력(kN)", f"{i}층", round(v, 1)])
        for k, v in result.systems.items():
            spec_rows.append(["횡력저항", f"{k.upper()}방향", v])
        for k, p in result.profiles.items():
            spec_rows.append(["단면", k, p.name])
        for a in result.spec.assumptions:
            spec_rows.append(["가정", "", a])
        for a in result.spec.notes:
            spec_rows.append(["메모", "", a])
        for nt in result.notes:
            spec_rows.append(["설계메모", "", nt])
        ws_i = _sheet(wb, "입력해석", ["구분", "항목", "값"], spec_rows, [14, 24, 90])
        for row in ws_i.iter_rows(min_row=2):
            row[2].alignment = Alignment(wrap_text=True, vertical="top")

    if clashes or bolt_issues:
        items = [["간섭", c.describe(model)] for c in (clashes or [])] + [["볼트", b.describe(model)] for b in (bolt_issues or [])]
        _sheet(wb, "검사이상", ["종류", "내용"], items, [8, 120])

    for s in wb.worksheets[1:]:
        s.sheet_properties.tabColor = "FF4F00" if s.title in ("부재목록", "어셈블리") else "141517"
    wb.save(path)
    return path
