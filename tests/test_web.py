"""Tests for the web UI server (no network: a fake client stands in for Claude)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("multipart")

from starlette.testclient import TestClient

from agent.ai.doc_agent import DocumentAgent
from agent.core.config import Settings
from agent.web.app import create_app
from tests.test_doc_agent import SLIDES, FakeClient, _response, _text, _tool_use


def _settings(tmp_path: Path, **extra: str) -> Settings:
    return Settings({"AGENT_OUTPUT_DIR": str(tmp_path / "out"), "AGENT_EXCEL_MCP": "off", **extra})


def _events(client: TestClient, sid: str, job: str) -> list[dict]:
    events = []
    with client.stream("GET", f"/api/sessions/{sid}/jobs/{job}/events") as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def _fake_factory(fake: FakeClient, made: list):
    def factory(settings: Settings, emit):
        agent = DocumentAgent(settings=settings, client=fake, on_event=emit)
        made.append(agent)
        return agent

    return factory


@pytest.fixture()
def fake() -> FakeClient:
    return FakeClient([
        _response([_tool_use("create_presentation", SLIDES)], "tool_use"),
        _response([_text("발표 자료를 만들었습니다.\n- 8장 구성")], "end_turn"),
        _response([_text("제목을 바꿨습니다.")], "end_turn"),
    ])


def test_page_config_and_designs(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    page = client.get("/")
    assert page.status_code == 200 and "문서 자동화 에이전트" in page.text
    assert client.get("/static/app.js").status_code == 200

    config = client.get("/api/config").json()
    assert config["claude"] is False and config["auth_required"] is False

    designs = client.get("/api/designs").json()
    assert len(designs["packs"]) == 60
    first = designs["packs"][0]
    image = client.get(first["preview"])
    assert image.status_code == 200 and image.headers["content-type"] == "image/webp"
    assert client.get("/api/designs/../../etc/preview").status_code == 404
    assert client.get("/api/designs/ppt-nope/preview").status_code == 404
    assert len(client.get("/api/designs", params={"q": "다크"}).json()["packs"]) < 60


def test_claude_run_streams_progress_and_keeps_conversation(tmp_path: Path, fake: FakeClient) -> None:
    made: list = []
    client = TestClient(create_app(_settings(tmp_path), agent_factory=_fake_factory(fake, made)))
    assert client.get("/api/config").json()["claude"] is True
    sid = client.post("/api/sessions").json()["id"]

    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "3분기 보고 PPT", "formats": ["pptx"]}).json()["job"]
    events = _events(client, sid, job)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "status" and kinds[-1] == "done"
    assert {"type": "tool_start", "tool": "create_presentation", "label": "파워포인트(기본 테마) 작성"} in events
    saved = next(e for e in events if e["type"] == "file")
    assert saved["path"] == "분기 보고.pptx"  # relative to the session folder, never a server path

    done = events[-1]
    assert done["message"].startswith("발표 자료를 만들었습니다.")
    (file_info,) = done["files"]
    assert file_info["name"] == "분기 보고.pptx" and file_info["kind"] == "pptx" and file_info["group"] == "result"
    download = client.get(f"/api/sessions/{sid}/files/{file_info['name']}")
    assert download.status_code == 200 and download.content[:2] == b"PK"
    assert made[0].formats == ["pptx"]

    # the same agent answers the follow-up, with the earlier turns in its history
    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "제목 바꿔줘"}).json()["job"]
    assert _events(client, sid, job)[-1]["message"] == "제목을 바꿨습니다."
    assert len(made) == 1
    assert len(fake.calls[-1]["messages"]) == 5
    assert made[0].formats == ["pptx", "xlsx", "docx"]

    # resuming a stream skips events already received
    assert _events(client, sid, job) and client.get(
        f"/api/sessions/{sid}/jobs/{job}/events", params={"since": 999}
    ).text == ""

    listing = client.get(f"/api/sessions/{sid}").json()
    assert [f["name"] for f in listing["files"]] == ["분기 보고.pptx"]


def test_uploads_become_edit_targets_or_references(tmp_path: Path) -> None:
    from docx import Document

    fake = FakeClient([_response([_text("확인했습니다.")], "end_turn")])
    made: list = []
    client = TestClient(create_app(_settings(tmp_path), agent_factory=_fake_factory(fake, made)))
    sid = client.post("/api/sessions").json()["id"]

    source = tmp_path / "보고서.docx"
    doc = Document()
    doc.add_paragraph("원본")
    doc.save(source)
    response = client.post(
        f"/api/sessions/{sid}/upload",
        files=[("files", ("보고서.docx", source.read_bytes())), ("files", ("data.csv", b"a,b\n1,2\n"))],
    )
    assert response.status_code == 200
    roles = {f["label"]: f["role"] for f in response.json()["files"]}
    assert roles == {"보고서.docx": "edit", "data.csv": "reference"}
    assert response.json()["pending"] == ["data.csv"]

    bad = client.post(f"/api/sessions/{sid}/upload", files=[("files", ("run.exe", b"MZ"))])
    assert bad.status_code == 400

    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "이 보고서 요약해줘"}).json()["job"]
    assert _events(client, sid, job)[-1]["type"] == "done"
    content = fake.calls[0]["messages"][0]["content"]
    assert any('<attachment name="data.csv">' in block.get("text", "") for block in content)
    assert "편집 대상으로 열린 파일" in content[-1]["text"] and "보고서.docx" in content[-1]["text"]
    assert client.get(f"/api/sessions/{sid}").json()["pending"] == []  # references are used once


def test_offline_mode_and_design(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    sid = client.post("/api/sessions").json()["id"]
    job = client.post(
        f"/api/sessions/{sid}/run",
        json={"prompt": "AI 전략 발표", "formats": ["pptx"], "design": "다크 럭셔리 키노트"},
    ).json()["job"]
    done = _events(client, sid, job)[-1]
    assert done["type"] == "done", done
    assert done["files"][0]["name"].endswith("ppt-dark-luxury-keynote.pptx")
    assert "--offline" not in done["message"] and "ANTHROPIC_API_KEY" in done["message"]

    bad = client.post(f"/api/sessions/{sid}/run", json={"prompt": "x", "design": "없는디자인zz"})
    assert bad.status_code == 400
    assert client.post(f"/api/sessions/{sid}/run", json={"prompt": "  "}).status_code == 400


def test_errors_are_reported_not_raised(tmp_path: Path) -> None:
    def broken(settings: Settings, emit):
        class Boom:
            def set_formats(self, formats):
                pass

            def run(self, prompt, attachments=None):
                raise type("AuthenticationError", (Exception,), {})("invalid x-api-key")

            def close(self):
                pass

        return Boom()

    client = TestClient(create_app(_settings(tmp_path), agent_factory=broken))
    sid = client.post("/api/sessions").json()["id"]
    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "PPT"}).json()["job"]
    last = _events(client, sid, job)[-1]
    assert last["type"] == "error" and "ANTHROPIC_API_KEY" in last["message"]


def test_one_job_per_session(tmp_path: Path) -> None:
    gate = __import__("threading").Event()

    def slow(settings: Settings, emit):
        class Slow:
            formats = None
            design = None

            def run(self, prompt, attachments=None):
                gate.wait(5)
                from agent.ai.doc_agent import AgentResult

                return AgentResult(files=[], message="끝")

            def close(self):
                pass

        return Slow()

    client = TestClient(create_app(_settings(tmp_path), agent_factory=slow))
    sid = client.post("/api/sessions").json()["id"]
    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "a"}).json()["job"]
    assert client.post(f"/api/sessions/{sid}/run", json={"prompt": "b"}).status_code == 409
    assert client.get(f"/api/sessions/{sid}").json()["busy"] is True
    assert client.delete(f"/api/sessions/{sid}").status_code == 409
    gate.set()
    assert _events(client, sid, job)[-1]["message"] == "끝"


def test_files_stay_inside_the_session(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    one = client.post("/api/sessions").json()["id"]
    two = client.post("/api/sessions").json()["id"]
    client.post(f"/api/sessions/{one}/upload", files=[("files", ("a.txt", b"secret"))])
    assert client.get(f"/api/sessions/{one}/files/uploads/a.txt").content == b"secret"
    assert client.get(f"/api/sessions/{two}/files/uploads/a.txt").status_code == 404
    assert client.get(f"/api/sessions/{two}/files/../{one}/uploads/a.txt").status_code == 404
    assert client.get(f"/api/sessions/{two}/files/..%2F{one}%2Fuploads%2Fa.txt").status_code == 404
    assert client.get("/api/sessions/not-a-session").status_code == 404
    assert client.get("/api/sessions/" + "0" * 32).status_code == 404

    assert client.delete(f"/api/sessions/{one}").status_code == 200
    assert not (tmp_path / "out" / "web" / one).exists()


def test_session_survives_server_restart(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    first = TestClient(create_app(settings))
    sid = first.post("/api/sessions").json()["id"]
    first.post(f"/api/sessions/{sid}/upload", files=[("files", ("note.md", b"# hi"))])

    second = TestClient(create_app(settings))
    files = second.get(f"/api/sessions/{sid}").json()["files"]
    assert [f["name"] for f in files] == ["uploads/note.md"]


def test_access_token(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path, AGENT_WEB_TOKEN="s3cret")))
    config = client.get("/api/config").json()
    assert config["auth_required"] is True and config["authenticated"] is False
    assert client.post("/api/sessions").status_code == 401
    assert client.get("/api/designs").status_code == 401
    assert client.post("/api/login", json={"token": "wrong"}).status_code == 401

    assert client.post("/api/login", json={"token": "s3cret"}).status_code == 200
    assert client.get("/api/config").json()["authenticated"] is True
    assert client.post("/api/sessions").status_code == 200

    other = TestClient(create_app(_settings(tmp_path, AGENT_WEB_TOKEN="s3cret")))
    assert other.post("/api/sessions", headers={"X-Agent-Token": "s3cret"}).status_code == 200


@pytest.mark.skipif(not __import__("shutil").which("soffice"), reason="LibreOffice not installed")
def test_preview_renders_pages(tmp_path: Path) -> None:
    client = TestClient(create_app(_settings(tmp_path)))
    sid = client.post("/api/sessions").json()["id"]
    job = client.post(f"/api/sessions/{sid}/run", json={"prompt": "회의록", "formats": ["docx"]}).json()["job"]
    name = _events(client, sid, job)[-1]["files"][0]["name"]
    start = time.time()
    preview = client.get(f"/api/sessions/{sid}/preview/{name}").json()
    assert preview["pdf"].endswith("/doc.pdf")
    if preview["pages"]:
        page = client.get(preview["pages"][0])
        assert page.status_code == 200 and page.content[:4] == b"\x89PNG"
    assert client.get(preview["pdf"]).content[:4] == b"%PDF"
    assert time.time() - start < 180
    # cached previews are not listed or downloadable as session files
    assert all(".previews" not in f["name"] for f in client.get(f"/api/sessions/{sid}").json()["files"])
    assert client.get(f"/api/sessions/{sid}/preview-asset/zz/doc.pdf").status_code == 404
