"""PowerPoint design packs (60 packs from epoko77-ai/design-diversity, MIT).

Each pack ships a native ``template.pptx`` (~20 designed slides: cover, agenda,
section, KPI, charts, tables, roadmap, closing...), ``tokens.json`` and a
design spec ``prompt.md``. Following the packs' recommended "mode A", a deck is
built by cloning the template slides that fit the content and replacing their
text, table and chart data, so the result keeps the pack's design exactly and
stays fully editable.
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Union

from pydantic import Field

from agent.ai import pptx_ops
from agent.ai.specs import _Spec

PACKS_DIR = Path(os.environ.get("DESIGN_PACKS_DIR") or Path(__file__).resolve().parents[3] / "design_packs")

PROMPT_SECTIONS = ("정체성", "원형 라이브러리", "문장·데이터 규칙", "하지 말 것")


class PackError(ValueError):
    pass


# ------------------------------------------------------------------ catalog
@lru_cache(maxsize=4)
def load_catalog(packs_dir: Path = PACKS_DIR) -> dict[str, dict[str, Any]]:
    path = packs_dir / "catalog.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {p["slug"]: p for p in data["packs"]}


def resolve_slug(name: str, packs_dir: Path = PACKS_DIR) -> str:
    catalog = load_catalog(packs_dir)
    key = name.strip()
    if key in catalog:
        return key
    if f"ppt-{key}" in catalog:
        return f"ppt-{key}"
    for slug, pack in catalog.items():
        if pack.get("display_name") == key:
            return slug
    matches = [s for s, p in catalog.items() if key.lower() in s or key in (p.get("display_name") or "")]
    if len(matches) == 1:
        return matches[0]
    raise PackError(
        f"디자인 팩 '{name}'을(를) 찾지 못했습니다."
        + (f" 후보: {', '.join(matches[:8])}" if matches else " list_design_packs로 목록을 확인하세요.")
    )


def catalog_listing(query: Optional[str] = None, packs_dir: Path = PACKS_DIR) -> list[dict[str, Any]]:
    """Compact rows for Claude/CLI; ``query`` filters by words in any field."""
    rows = []
    words = [w for w in re.split(r"\s+", (query or "").lower()) if w]
    for slug, pack in load_catalog(packs_dir).items():
        axes = pack.get("axes") or {}
        haystack = " ".join(
            [slug, pack.get("display_name", ""), pack.get("summary", ""), pack.get("category", "")]
            + [str(v) for v in axes.values()]
        ).lower()
        if words and not any(w in haystack for w in words):
            continue
        rows.append(
            {
                "slug": slug,
                "name": pack.get("display_name"),
                "summary": pack.get("summary"),
                "category": pack.get("category"),
                "style": "/".join(str(v) for v in axes.values()),
                "slides": pack.get("slide_count"),
            }
        )
    return rows


def _prompt_excerpt(slug: str, packs_dir: Path, limit: int = 6000) -> str:
    path = packs_dir / slug / "prompt.md"
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^## ", text)
    keep = [f"## {p.strip()}" for p in parts[1:] if any(key in p.split("\n", 1)[0] for key in PROMPT_SECTIONS)]
    excerpt = "\n\n".join(keep)
    return excerpt[:limit]


@lru_cache(maxsize=16)
def _template_digest(slug: str, packs_dir: Path) -> list[dict[str, Any]]:
    from pptx import Presentation

    prs = Presentation(packs_dir / slug / "template.pptx")
    return pptx_ops.describe_presentation(prs, max_text=90)


def describe_pack(name: str, packs_dir: Path = PACKS_DIR) -> str:
    """Everything Claude needs to build a deck with this pack, as compact text."""
    slug = resolve_slug(name, packs_dir)
    pack = load_catalog(packs_dir)[slug]
    labels = pack.get("pages") or []
    lines = [
        f"# 디자인 팩 {slug} · {pack.get('display_name')}",
        pack.get("summary", ""),
        "",
        "## 템플릿 슬라이드 목록 (template_slide 번호로 골라 복제)",
        "표기: t<id>=텍스트(현재 예시 문구, 글자 수/줄 수), table<id>=표, chart<id>=차트. 예시 문구는 모두 바꿔야 한다.",
    ]
    for entry in _template_digest(slug, packs_dir):
        label = labels[entry["slide"] - 1] if entry["slide"] - 1 < len(labels) else ""
        lines.append(f"\n### #{entry['slide']} {label} ({entry['layout']})")
        for shape in entry["shapes"]:
            if shape["kind"] == "text":
                text = shape["text"].replace("\n", " / ")
                lines.append(f"- t{shape['id']} [{shape['chars']}자/{shape['lines']}줄] {text}")
            elif shape["kind"] == "table":
                lines.append(
                    f"- table{shape['id']} {shape['size']} 머리글={shape['header']} 첫행={shape['first_row']}"
                )
            else:
                lines.append(
                    f"- chart{shape['id']} {shape['chart_type']} 항목 {len(shape['categories'])}개"
                    f"={shape['categories'][:6]} 계열={shape['series']}"
                )
        if entry.get("notes"):
            lines.append(f"- 사용 규칙: {entry['notes'][:300]}")
    excerpt = _prompt_excerpt(slug, packs_dir)
    if excerpt:
        lines += ["", "## 디자인 명세 발췌 (prompt.md)", excerpt]
    return "\n".join(lines)


# ------------------------------------------------------------------ build spec
class TableFill(_Spec):
    header: Optional[list[str]] = Field(default=None, description="머리글 행을 바꿀 때만")
    rows: list[list[Union[str, int, float, None]]] = Field(description="본문 행(행 수는 자동으로 늘거나 줄어듦)")


class ChartSeriesFill(_Spec):
    name: str
    values: list[float]


class ChartFill(_Spec):
    categories: list[str]
    series: list[ChartSeriesFill]


class DesignSlide(_Spec):
    template_slide: int = Field(description="복제할 템플릿 슬라이드 번호(describe_design_pack의 #번호). 같은 번호 반복 가능")
    texts: dict[str, Union[str, list[str]]] = Field(
        default_factory=dict,
        description="shape id(숫자 문자열) → 새 문구. 여러 줄은 문자열 배열(또는 \\n). 예: {\"2\": \"제목\", \"5\": [\"1행\", \"2행\"]}",
    )
    tables: dict[str, TableFill] = Field(default_factory=dict, description="표 shape id → 내용")
    charts: dict[str, ChartFill] = Field(default_factory=dict, description="차트 shape id → 데이터")
    remove: list[int] = Field(
        default_factory=list,
        description="지울 shape id. 쓰지 않는 예시 요소, 데이터와 맞지 않게 된 차트 위 주석/보조선 등",
    )
    notes: Optional[str] = Field(default=None, description="발표자 노트")


class DesignPresentationSpec(_Spec):
    filename: str = Field(description="저장할 파일 이름(.pptx)")
    design: str = Field(description="디자인 팩 slug (예: ppt-consulting-precision-grid)")
    title: Optional[str] = Field(default=None, description="문서 속성에 기록할 제목")
    slides: list[DesignSlide] = Field(description="만들 슬라이드를 순서대로")


def _apply_slide_fill(slide, fill: DesignSlide) -> list[str]:
    errors: list[str] = []
    for key, value in fill.texts.items():
        try:
            pptx_ops.set_text(pptx_ops.find_shape(slide, int(key)), value)
        except (ValueError, pptx_ops.PptxEditError) as exc:
            errors.append(f"t{key}: {exc}")
    for key, table in fill.tables.items():
        try:
            pptx_ops.set_table(pptx_ops.find_shape(slide, int(key)), table.rows, table.header)
        except (ValueError, pptx_ops.PptxEditError) as exc:
            errors.append(f"table{key}: {exc}")
    for key, chart in fill.charts.items():
        try:
            pptx_ops.set_chart(
                pptx_ops.find_shape(slide, int(key)),
                chart.categories,
                [s.model_dump() for s in chart.series],
            )
        except (ValueError, pptx_ops.PptxEditError) as exc:
            errors.append(f"chart{key}: {exc}")
    for shape_id in fill.remove:
        try:
            shape = pptx_ops.find_shape(slide, shape_id)
            shape._element.getparent().remove(shape._element)
        except pptx_ops.PptxEditError as exc:
            errors.append(f"remove {shape_id}: {exc}")
    if fill.notes:
        pptx_ops.set_notes(slide, fill.notes)
    return errors


def render_design_presentation(
    spec: DesignPresentationSpec, path: Path, packs_dir: Path = PACKS_DIR
) -> dict[str, Any]:
    from pptx import Presentation

    slug = resolve_slug(spec.design, packs_dir)
    prs = Presentation(packs_dir / slug / "template.pptx")
    originals = list(prs.slides)
    problems: list[str] = []
    leftovers: list[str] = []
    for number, fill in enumerate(spec.slides, start=1):
        if not 1 <= fill.template_slide <= len(originals):
            problems.append(f"슬라이드 {number}: template_slide {fill.template_slide}는 1~{len(originals)} 범위 밖")
            continue
        source = originals[fill.template_slide - 1]
        before = {
            s.shape_id: s.text_frame.text
            for s in pptx_ops.iter_shapes(source.shapes)
            if s.has_text_frame and s.text_frame.text.strip()
        }
        slide = pptx_ops.duplicate_slide(prs, source)
        problems += [f"슬라이드 {number}: {e}" for e in _apply_slide_fill(slide, fill)]
        for shape in pptx_ops.iter_shapes(slide.shapes):
            if shape.has_text_frame and before.get(shape.shape_id) == shape.text_frame.text:
                text = shape.text_frame.text.strip()
                if len(text) > 3 and not re.fullmatch(r"[\d\s.%/#·—–-]+", text):
                    leftovers.append(f"{number}:t{shape.shape_id} '{text[:30]}'")
    for slide in originals:
        pptx_ops.delete_slide(prs, slide)
    if spec.title:
        prs.core_properties.title = spec.title
    prs.save(path)
    stats: dict[str, Any] = {"design": slug, "slides": len(spec.slides)}
    if problems:
        stats["problems"] = problems[:30]
    if leftovers:
        stats["unchanged_template_text"] = leftovers[:60]
        stats["hint"] = (
            "unchanged_template_text는 템플릿 예시 문구가 그대로 남은 곳이다. "
            "edit_presentation의 set_text 또는 remove_shape로 고쳐라."
        )
    return stats
