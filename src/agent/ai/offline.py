"""Offline template mode: no API key needed.

Detects the requested format(s) from keywords and renders a well-structured
template filled with clearly marked sample content. Useful for demos, tests,
and checking the renderers; use the Claude-powered DocumentAgent for real content.
"""

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Optional

from agent.ai import packs
from agent.ai.doc_agent import TOOLS, AgentResult, DocumentAgent, FORMAT_TO_TOOL
from agent.core.config import Settings

KEYWORDS = {
    "pptx": ("ppt", "파워포인트", "발표", "슬라이드", "장표", "프레젠테이션", "presentation", "deck"),
    "xlsx": ("엑셀", "excel", "xlsx", "시트", "스프레드시트", "관리대장", "가계부", "예산표", "spreadsheet"),
    "docx": ("워드", "word", "docx", "보고서", "기획서", "제안서", "회의록", "공문", "매뉴얼", "문서", "report"),
}


def detect_formats(prompt: str) -> list[str]:
    lowered = prompt.lower()
    found = [kind for kind, words in KEYWORDS.items() if any(w in lowered for w in words)]
    return found or ["docx"]


def _topic(prompt: str) -> str:
    text = re.sub(r"\s+", " ", prompt).strip()
    text = re.split(r"(?:에 대한|에 관한|관련|을|를)?\s*(?:ppt|PPT|파워포인트|엑셀|워드|보고서|문서|발표)", text)[0]
    return (text.strip(" .,") or "업무 문서")[:40]


def _safe(name: str) -> str:
    return re.sub(r"[^\w가-힣]+", "_", name).strip("_")[:40] or "document"


def build_inputs(prompt: str, kind: str) -> dict:
    topic = _topic(prompt)
    today = _dt.date.today().isoformat()
    base = _safe(topic)
    if kind == "pptx":
        return {
            "filename": f"{base}.pptx",
            "title": topic,
            "subtitle": "오프라인 템플릿 (예시 데이터)",
            "date": today,
            "slides": [
                {"layout": "section", "title": "개요", "subtitle": "배경과 목적"},
                {"layout": "bullets", "title": "추진 배경", "bullets": [
                    "현재 업무 방식의 **핵심 문제**를 한 문장으로 정리합니다",
                    "- 문제의 원인 1", "- 문제의 원인 2",
                    "개선이 필요한 이유와 기대 효과를 제시합니다"]},
                {"layout": "metrics", "title": "핵심 지표 (예시 데이터)", "metrics": [
                    {"value": "32%", "label": "처리 시간 단축"},
                    {"value": "₩1.2억", "label": "연간 비용 절감"},
                    {"value": "4.6점", "label": "만족도 (5점 만점)"}]},
                {"layout": "chart", "title": "분기별 추이 (예시 데이터)", "chart": {
                    "type": "column", "categories": ["1분기", "2분기", "3분기", "4분기"],
                    "series": [{"name": "목표", "values": [100, 120, 140, 160]},
                               {"name": "실적", "values": [95, 125, 150, 158]}]},
                 "bullets": ["3분기 목표 대비 **107%** 달성", "4분기는 목표 수준 유지 예상"]},
                {"layout": "two_column", "title": "현재 vs 개선 후", "columns": [
                    {"heading": "현재", "bullets": ["수작업 중심", "중복 입력", "취합 지연"]},
                    {"heading": "개선 후", "bullets": ["자동화된 흐름", "단일 입력", "실시간 공유"]}]},
                {"layout": "table", "title": "실행 계획", "table": {
                    "headers": ["단계", "주요 내용", "담당", "기한"],
                    "rows": [["1단계", "현황 분석", "기획팀", "1월"],
                             ["2단계", "시범 적용", "운영팀", "2~3월"],
                             ["3단계", "전사 확산", "전 부서", "4월~"]]}},
                {"layout": "quote", "title": "작게 시작해 빠르게 확산합니다"},
                {"layout": "closing", "title": "감사합니다", "subtitle": "Q&A"},
            ],
        }
    if kind == "xlsx":
        return {
            "filename": f"{base}.xlsx",
            "sheets": [{
                "name": "계획표",
                "title": topic,
                "description": "오프라인 템플릿 - 예시 데이터입니다. 값을 바꾸면 합계가 다시 계산됩니다.",
                "columns": [
                    {"header": "항목", "type": "text"},
                    {"header": "담당", "type": "text"},
                    {"header": "시작일", "type": "date"},
                    {"header": "수량", "type": "integer"},
                    {"header": "단가", "type": "currency"},
                    {"header": "금액", "type": "currency"},
                    {"header": "진행률", "type": "percent"},
                ],
                "rows": [
                    ["현황 조사", "김대리", "2026-01-05", 3, 500000, "=D{row}*E{row}", 1.0],
                    ["시스템 구축", "박과장", "2026-02-01", 1, 8000000, "=D{row}*E{row}", 0.6],
                    ["교육 진행", "이주임", "2026-03-10", 4, 300000, "=D{row}*E{row}", 0.2],
                    ["성과 측정", "최차장", "2026-04-01", 2, 400000, "=D{row}*E{row}", 0.0],
                ],
                "total_row": True,
                "chart": {"type": "column", "title": "항목별 금액", "category_column": "항목",
                          "value_columns": ["금액"]},
                "notes": ["금액 = 수량 × 단가 (수식)"],
            }],
        }
    return {
        "filename": f"{base}.docx",
        "title": topic,
        "subtitle": "오프라인 템플릿 (예시 내용)",
        "date": today,
        "blocks": [
            {"type": "heading", "text": "1. 개요", "level": 1},
            {"type": "paragraph", "text": f"본 문서는 **{topic}**에 대한 내용을 정리한 문서입니다. "
                                          "Claude 모드로 실행하면 요청에 맞는 실제 내용이 작성됩니다."},
            {"type": "heading", "text": "2. 현황", "level": 1},
            {"type": "bullets", "items": ["현재 상황 요약", "- 세부 사항", "주요 문제점"]},
            {"type": "table", "caption": "표 1. 주요 지표 (예시 데이터)", "table": {
                "headers": ["지표", "전년", "올해", "증감"],
                "rows": [["매출", 1200, 1450, "+20.8%"], ["비용", 800, 860, "+7.5%"]]}},
            {"type": "heading", "text": "3. 추진 계획", "level": 1},
            {"type": "numbered", "items": ["현황 분석", "시범 적용", "전사 확산"]},
            {"type": "heading", "text": "4. 결론 및 다음 단계", "level": 1},
            {"type": "quote", "text": "다음 회의까지 세부 일정과 담당자를 확정합니다."},
        ],
    }


def _cover_title_id(slug: str) -> Optional[int]:
    """The cover's most prominent text shape (largest font)."""
    from pptx import Presentation

    from agent.ai.pptx_ops import iter_shapes

    cover = Presentation(packs.PACKS_DIR / slug / "template.pptx").slides[0]
    best, best_size = None, -1.0
    for shape in iter_shapes(cover.shapes):
        if not (shape.has_text_frame and shape.text_frame.text.strip()):
            continue
        sizes = [r.font.size.pt for p in shape.text_frame.paragraphs for r in p.runs if r.font.size]
        size = max(sizes) if sizes else 0.0
        if size > best_size:
            best, best_size = shape.shape_id, size
    return best


def build_design_inputs(prompt: str, design: str) -> dict:
    """Whole template of a pack with the cover title replaced (offline preview of a pack)."""
    slug = packs.resolve_slug(design)
    count = len(packs._template_digest(slug, packs.PACKS_DIR))
    title_id = _cover_title_id(slug)
    first = {str(title_id): _topic(prompt)} if title_id is not None else {}
    slides = [{"template_slide": 1, "texts": first}] + [{"template_slide": n} for n in range(2, count + 1)]
    return {"filename": f"{_safe(_topic(prompt))}_{slug}.pptx", "design": slug, "slides": slides}


class OfflineDocumentAgent:
    """Same interface as DocumentAgent.run, without calling any API."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        formats: Optional[list[str]] = None,
        design: Optional[str] = None,
    ) -> None:
        self._agent = DocumentAgent(settings=settings, client=object(), formats=formats, excel_mcp="off")
        self.formats = formats
        self.design = design

    def run(self, prompt: str, attachments: Optional[list[Path]] = None) -> AgentResult:
        files = []
        for kind in self.formats or detect_formats(prompt):
            if kind == "pptx" and self.design:
                name, payload = "create_presentation_from_design", build_design_inputs(prompt, self.design)
            else:
                name, payload = FORMAT_TO_TOOL[kind], build_inputs(prompt, kind)
            text, is_error, generated = self._agent.execute_tool(name, payload)
            if is_error:
                raise RuntimeError(text)
            files.append(generated)
        message = (
            "오프라인 템플릿 모드로 만들었습니다(예시 내용). 실제 내용을 채우려면 Anthropic API 자격증명을 "
            "설정하고 --offline 없이 실행하세요."
        )
        if self.design:
            message += f" 디자인 팩 '{self.design}'의 원본 템플릿 전체를 표지 제목만 바꿔 넣었습니다."
        return AgentResult(files=files, message=message)

    def close(self) -> None:
        pass


__all__ = ["OfflineDocumentAgent", "detect_formats", "build_inputs", "build_design_inputs", "TOOLS"]
