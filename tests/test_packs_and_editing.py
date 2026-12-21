"""Design packs, editing existing files, and the Excel MCP bridge."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("pptx")
pytest.importorskip("docx")

from pptx import Presentation

from agent.ai import packs, pptx_ops
from agent.ai.doc_agent import DocumentAgent
from agent.core.config import Settings
from tests.test_doc_agent import FakeClient, _response, _text, _tool_use

CONSULTING = "ppt-consulting-precision-grid"


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings({"AGENT_OUTPUT_DIR": str(tmp_path / "out"), "AGENT_EXCEL_MCP": "off"})


def _agent(settings: Settings, **kwargs) -> DocumentAgent:
    return DocumentAgent(settings=settings, client=object(), **kwargs)


# ------------------------------------------------------------------ catalog
def test_catalog_has_sixty_packs_with_templates() -> None:
    catalog = packs.load_catalog()
    assert len(catalog) == 60
    for slug in catalog:
        assert (packs.PACKS_DIR / slug / "template.pptx").exists(), slug
    assert (packs.PACKS_DIR / "LICENSE").exists()


def test_resolve_slug_by_name_and_short_slug() -> None:
    assert packs.resolve_slug("컨설팅 정밀그리드") == CONSULTING
    assert packs.resolve_slug("consulting-precision-grid") == CONSULTING
    with pytest.raises(packs.PackError):
        packs.resolve_slug("없는-디자인")


def test_describe_pack_lists_template_slides() -> None:
    text = packs.describe_pack(CONSULTING)
    assert "#1 cover" in text and "chart" in text and "table" in text
    assert "하지 말 것" in text


# ------------------------------------------------------------------ design build
def test_build_from_design_clones_and_fills(settings: Settings) -> None:
    digest = packs._template_digest(CONSULTING, packs.PACKS_DIR)
    cover_ids = [s["id"] for s in digest[0]["shapes"] if s["kind"] == "text"]
    chart_slide = next(e for e in digest if any(s["kind"] == "chart" for s in e["shapes"]))
    chart_id = next(s["id"] for s in chart_slide["shapes"] if s["kind"] == "chart")
    table_slide = next(e for e in digest if any(s["kind"] == "table" for s in e["shapes"]))
    table_id = next(s["id"] for s in table_slide["shapes"] if s["kind"] == "table")

    payload = {
        "filename": "디자인 테스트",
        "design": CONSULTING,
        "slides": [
            {"template_slide": 1, "texts": {str(cover_ids[0]): ["새 표지 제목", "둘째 줄"]},
             "remove": cover_ids[1:3], "notes": "발표 노트"},
            {"template_slide": chart_slide["slide"],
             "charts": {str(chart_id): {"categories": ["1월", "2월"], "series": [{"name": "매출", "values": [10, 20]}]}}},
            {"template_slide": chart_slide["slide"]},
            {"template_slide": table_slide["slide"], "tables": {str(table_id): {"rows": [["가", 1], ["나", 2]]}}},
        ],
    }
    text, is_error, generated = _agent(settings).execute_tool("create_presentation_from_design", payload)
    assert not is_error, text
    result = json.loads(text)
    assert result["slides"] == 4 and result["unchanged_template_text"]  # untouched slides are reported

    prs = Presentation(generated.path)
    assert len(prs.slides) == 4
    cover = pptx_ops.find_shape(prs.slides[0], cover_ids[0])
    assert cover.text_frame.text == "새 표지 제목\n둘째 줄"
    with pytest.raises(pptx_ops.PptxEditError):
        pptx_ops.find_shape(prs.slides[0], cover_ids[1])
    assert prs.slides[0].notes_slide.notes_text_frame.text == "발표 노트"
    changed = pptx_ops.find_shape(prs.slides[1], chart_id).chart
    untouched = pptx_ops.find_shape(prs.slides[2], chart_id).chart
    assert list(changed.plots[0].categories) == ["1월", "2월"]
    assert list(untouched.plots[0].categories) != ["1월", "2월"]  # cloned charts are independent
    table = pptx_ops.find_shape(prs.slides[3], table_id).table
    assert len(table.rows) == 3 and table.cell(2, 0).text == "나"


def test_design_build_reports_bad_ids(settings: Settings) -> None:
    payload = {"filename": "x", "design": CONSULTING,
               "slides": [{"template_slide": 1, "texts": {"99999": "x"}}, {"template_slide": 999}]}
    text, is_error, _ = _agent(settings).execute_tool("create_presentation_from_design", payload)
    assert not is_error
    problems = json.loads(text)["problems"]
    assert any("99999" in p for p in problems) and any("999" in p for p in problems)


@pytest.mark.parametrize("slug", sorted(packs.load_catalog()))
def test_every_pack_can_be_cloned(slug: str, tmp_path: Path) -> None:
    spec = packs.DesignPresentationSpec.model_validate(
        {"filename": "x", "design": slug,
         "slides": [{"template_slide": n} for n in range(1, len(packs._template_digest(slug, packs.PACKS_DIR)) + 1)]}
    )
    out = tmp_path / "x.pptx"
    stats = packs.render_design_presentation(spec, out)
    assert "problems" not in stats
    assert len(Presentation(out).slides) == stats["slides"]


# ------------------------------------------------------------------ editing
def _make_deck(settings: Settings) -> Path:
    payload = {"filename": "deck", "title": "원본 제목", "slides": [
        {"layout": "bullets", "title": "첫 장", "bullets": ["하나", "둘"]},
        {"layout": "table", "title": "표", "table": {"headers": ["a", "b"], "rows": [[1, 2]]}},
        {"layout": "chart", "title": "차트", "chart": {"categories": ["x", "y"], "series": [{"name": "s", "values": [1, 2]}]}},
    ]}
    _, is_error, generated = _agent(settings).execute_tool("create_presentation", payload)
    assert not is_error
    return generated.path


def test_edit_presentation_ops(settings: Settings, tmp_path: Path) -> None:
    source = _make_deck(settings)
    user_file = tmp_path / "내파일.pptx"
    shutil.copy(source, user_file)
    agent = _agent(settings, edit_files=[user_file])

    info = json.loads(agent.execute_tool("inspect_file", {"path": str(user_file)})[0])
    slide2 = info["slides"][1]
    title_id = next(s["id"] for s in slide2["shapes"] if s["kind"] == "text" and s["text"] == "첫 장")
    table_id = next(s["id"] for s in info["slides"][2]["shapes"] if s["kind"] == "table")
    chart_id = next(s["id"] for s in info["slides"][3]["shapes"] if s["kind"] == "chart")

    ops = [
        {"op": "set_text", "slide": 2, "shape_id": title_id, "text": "바뀐 제목"},
        {"op": "set_table", "slide": 3, "shape_id": table_id, "rows": [[5, 6], [7, 8]]},
        {"op": "set_chart", "slide": 4, "shape_id": chart_id, "categories": ["a", "b", "c"],
         "series": [{"name": "s", "values": [3, 2, 1]}]},
        {"op": "duplicate_slide", "slide": 2, "to": 3},
        {"op": "move_slide", "slide": 5, "to": 2},
        {"op": "set_notes", "slide": 1, "notes": "노트"},
        {"op": "delete_slide", "slide": 5},
    ]
    text, is_error, _ = agent.execute_tool("edit_presentation", {"path": str(user_file), "operations": ops})
    assert not is_error, text
    assert list((settings.output_dir / "backups").glob("내파일.*.pptx")), "original must be backed up"
    prs = Presentation(user_file)
    assert len(prs.slides) == 4
    texts = [s.text_frame.text for s in prs.slides[2].shapes if s.has_text_frame]
    assert "바뀐 제목" in texts


def test_edit_presentation_is_atomic(settings: Settings) -> None:
    deck = _make_deck(settings)
    before = deck.read_bytes()
    ops = [{"op": "delete_slide", "slide": 1}, {"op": "set_text", "slide": 1, "shape_id": 99999, "text": "x"}]
    text, is_error, _ = _agent(settings).execute_tool("edit_presentation", {"path": str(deck), "operations": ops})
    assert is_error and "작업 2" in text
    assert deck.read_bytes() == before


def test_files_outside_allowed_paths_are_refused(settings: Settings, tmp_path: Path) -> None:
    outside = tmp_path / "secret.docx"
    shutil.copy(_make_word(settings), outside)
    text, is_error, _ = _agent(settings).execute_tool("inspect_file", {"path": str(outside)})
    assert is_error and "열린 파일이 아닙니다" in text


def _make_word(settings: Settings) -> Path:
    payload = {"filename": "report", "title": "보고서", "blocks": [
        {"type": "heading", "text": "개요"},
        {"type": "paragraph", "text": "회사명은 가나다입니다."},
        {"type": "table", "table": {"headers": ["항목", "값"], "rows": [["a", 1]]}},
        {"type": "heading", "text": "결론"},
    ]}
    _, is_error, generated = _agent(settings).execute_tool("create_word_document", payload)
    assert not is_error
    return generated.path


def test_edit_word_document_ops(settings: Settings) -> None:
    from docx import Document

    path = _make_word(settings)
    agent = _agent(settings)
    blocks = json.loads(agent.execute_tool("inspect_file", {"path": str(path)})[0])["blocks"]
    overview = next(b["index"] for b in blocks if b.get("text") == "개요")
    ops = [
        {"op": "replace_text", "find": "가나다", "replace": "라마바"},
        {"op": "insert_blocks", "after": overview, "blocks": [{"type": "paragraph", "text": "삽입된 문단"}]},
        {"op": "set_table", "table": 1, "rows": [["x", 10], ["y", 20]]},
        {"op": "append_blocks", "blocks": [{"type": "bullets", "items": ["마지막 항목"]}]},
    ]
    text, is_error, _ = agent.execute_tool("edit_word_document", {"path": str(path), "operations": ops, "save_as": "수정본"})
    assert not is_error, text
    out = Path(json.loads(text)["saved"])
    assert out.name == "수정본.docx"
    document = Document(out)
    paragraphs = [p.text for p in document.paragraphs]
    assert "회사명은 라마바입니다." in paragraphs
    assert paragraphs.index("삽입된 문단") == paragraphs.index("개요") + 1
    assert paragraphs[-1] == "마지막 항목"
    assert len(document.tables[0].rows) == 3 and document.tables[0].cell(2, 1).text == "20"


# ------------------------------------------------------------------ excel mcp
def test_excel_mcp_tools_through_agent(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    pytest.importorskip("excel_mcp")
    settings = Settings({"AGENT_OUTPUT_DIR": str(tmp_path / "out"), "AGENT_EXCEL_MCP": "on"})
    path = str((tmp_path / "out" / "sales.xlsx").resolve())
    client = FakeClient([
        _response([_tool_use("create_spreadsheet", {
            "filename": "sales", "sheets": [{"name": "데이터", "columns": [
                {"header": "지역"}, {"header": "매출", "type": "integer"}],
                "rows": [["서울", 10], ["부산", 20], ["서울", 5]]}]})], "tool_use"),
        _response([_tool_use("excel_create_sheet", {"path": path, "new_name": "대시보드"}, "t2")], "tool_use"),
        _response([_tool_use("excel_create_pivot_table", {
            "path": path, "sheet": "대시보드", "at": "A3", "source": "데이터!A1:B4",
            "row_fields": ["지역"], "value_fields": [{"field": "매출"}]}, "t3")], "tool_use"),
        _response([_text("완료")], "end_turn"),
    ])
    agent = DocumentAgent(settings=settings, client=client)
    try:
        result = agent.run("지역별 피벗 대시보드")
        names = [t["name"] for t in client.calls[0]["tools"]]
        assert "excel_create_pivot_table" in names and "excel_add_slicer" in names
        assert all("$ref" not in json.dumps(t["input_schema"]) for t in client.calls[0]["tools"])
        last = client.calls[-1]["messages"][-1]["content"][0]
        assert last["is_error"] is False, last["content"]
        assert [f.path.name for f in result.files] == ["sales.xlsx"]
        assert result.files[0].stats.get("excel_tools") == 2
    finally:
        agent.close()
    from openpyxl import load_workbook

    assert "대시보드" in load_workbook(path).sheetnames


def test_offline_design_mode(settings: Settings) -> None:
    from agent.ai.offline import OfflineDocumentAgent

    result = OfflineDocumentAgent(settings=settings, formats=["pptx"], design="ppt-dark-tech").run("신제품 발표")
    prs = Presentation(result.files[0].path)
    assert len(prs.slides) == packs.load_catalog()["ppt-dark-tech"]["slide_count"]
