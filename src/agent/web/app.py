"""Web UI for the document agent.

Run with ``python -m agent web`` and open http://127.0.0.1:8000 .

Each browser gets its own *session*: a folder for its files (uploads, generated
documents, backups) and one long-lived agent, so follow-up requests such as
"3번 슬라이드 제목 바꿔줘" revise the same documents. Work runs in a background
thread and its progress is streamed to the page as server-sent events.

Environment variables (all optional):
    AGENT_WEB_TOKEN        access password; when set, every API call needs it
    AGENT_WEB_MODE         auto | claude | offline   (auto: Claude when a key is set)
    AGENT_WEB_DATA_DIR     where session folders live (default: <output>/web)
    AGENT_WEB_MAX_JOBS     documents generated at the same time (default 3)
    AGENT_WEB_SESSION_TTL  hours before an idle session's agent is released (default 6)
    AGENT_WEB_MAX_UPLOAD_MB  per-file upload limit (default 30)
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from agent.ai import packs
from agent.core.config import Settings
from agent.core.connector import ConfigurationError

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).with_name("static")
EDITABLE = {".pptx", ".xlsx", ".xlsm", ".docx"}
REFERENCE = {".csv", ".txt", ".md", ".json", ".pdf"}
_SESSION_ID = re.compile(r"^[0-9a-f]{32}$")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_COOKIE = "agent_web_token"
PREVIEW_PAGES = 40
_PREVIEW_ASSET = re.compile(r"^(doc\.pdf|page-\d+\.png)$")
_DIGEST = re.compile(r"^[0-9a-f]{16}$")
_KIND = {".pptx": "pptx", ".xlsx": "xlsx", ".xlsm": "xlsx", ".docx": "docx", ".pdf": "pdf"}

AgentFactory = Callable[[Settings, Callable[[str, dict], None]], Any]


# ---------------------------------------------------------------- state
@dataclass
class Job:
    id: str
    events: list[dict] = field(default_factory=list)
    done: bool = False
    cond: threading.Condition = field(default_factory=threading.Condition)

    def emit(self, kind: str, data: Optional[dict] = None) -> None:
        with self.cond:
            self.events.append({"type": kind, **(data or {})})
            if kind in ("done", "error"):
                self.done = True
            self.cond.notify_all()


@dataclass
class WebSession:
    id: str
    folder: Path
    agent: Any = None
    agent_mode: str = ""
    opened: list[Path] = field(default_factory=list)
    pending: list[Path] = field(default_factory=list)
    job: Optional[Job] = None
    last_used: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def busy(self) -> bool:
        return self.job is not None and not self.job.done

    def release_agent(self) -> None:
        if self.agent is not None:
            try:
                self.agent.close()
            except Exception:  # a stuck MCP subprocess must not break cleanup
                logger.exception("closing agent failed")
            self.agent = None
            self.agent_mode = ""


def _safe_name(name: str, default: str = "file") -> str:
    cleaned = _BAD_NAME.sub("_", Path(name or "").name).strip(" .")
    return cleaned[:150] or default


def _unique(folder: Path, name: str) -> Path:
    path = folder / name
    stem, suffix, n = Path(name).stem, Path(name).suffix, 2
    while path.exists():
        path = folder / f"{stem}_{n}{suffix}"
        n += 1
    return path


class WebState:
    def __init__(
        self,
        settings: Settings,
        agent_factory: Optional[AgentFactory] = None,
        offline_factory: Optional[AgentFactory] = None,
    ) -> None:
        self.settings = settings
        self.data_dir = Path(settings.get("AGENT_WEB_DATA_DIR") or settings.output_dir / "web").resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token = settings.get("AGENT_WEB_TOKEN") or ""
        self.mode = (settings.get("AGENT_WEB_MODE", "auto") or "auto").lower()
        self.claude_ready = self.mode == "claude" or (
            self.mode == "auto"
            and bool(settings.get("ANTHROPIC_API_KEY") or settings.get("ANTHROPIC_AUTH_TOKEN") or agent_factory)
        )
        self.max_upload = int(float(settings.get("AGENT_WEB_MAX_UPLOAD_MB", "30") or 30) * 1024 * 1024)
        self.ttl = float(settings.get("AGENT_WEB_SESSION_TTL", "6") or 6) * 3600
        self.slots = threading.BoundedSemaphore(max(1, int(settings.get("AGENT_WEB_MAX_JOBS", "3") or 3)))
        self.agent_factory = agent_factory or _default_agent
        self.offline_factory = offline_factory or _default_offline
        self.sessions: dict[str, WebSession] = {}
        self.guard = threading.Lock()
        self.soffice = shutil.which("soffice") or shutil.which("libreoffice")
        self.pdftoppm = shutil.which("pdftoppm")
        self.preview_lock = threading.Lock()

    # sessions -----------------------------------------------------
    def create(self) -> WebSession:
        self.sweep()
        sid = uuid.uuid4().hex
        folder = self.data_dir / sid
        folder.mkdir(parents=True)
        with self.guard:
            self.sessions[sid] = WebSession(sid, folder)
            return self.sessions[sid]

    def get(self, sid: str) -> Optional[WebSession]:
        if not _SESSION_ID.match(sid or ""):
            return None
        with self.guard:
            session = self.sessions.get(sid)
            if session is None and (self.data_dir / sid).is_dir():  # server restarted: files survive
                session = self.sessions[sid] = WebSession(sid, self.data_dir / sid)
                session.opened = sorted(
                    p for p in (session.folder / "uploads").glob("*") if p.suffix.lower() in EDITABLE
                )
        if session:
            session.last_used = time.time()
        return session

    def delete(self, session: WebSession) -> None:
        with self.guard:
            self.sessions.pop(session.id, None)
        session.release_agent()
        shutil.rmtree(session.folder, ignore_errors=True)

    def sweep(self) -> None:
        """Release agents (and their Excel MCP processes) of sessions idle longer than the TTL."""
        cutoff = time.time() - self.ttl
        with self.guard:
            idle = [s for s in self.sessions.values() if s.last_used < cutoff and not s.busy]
            for session in idle:
                self.sessions.pop(session.id, None)
        for session in idle:
            session.release_agent()

    def close(self) -> None:
        with self.guard:
            sessions = list(self.sessions.values())
        for session in sessions:
            session.release_agent()

    # files ---------------------------------------------------------
    def resolve(self, session: WebSession, relative: str) -> Optional[Path]:
        target = (session.folder / relative).resolve()
        root = session.folder.resolve()
        if root not in target.parents or not target.is_file() or ".previews" in target.relative_to(root).parts:
            return None
        return target

    def file_info(self, session: WebSession, path: Path) -> Optional[dict]:
        try:
            rel = path.resolve().relative_to(session.folder.resolve())
        except ValueError:
            return None
        if not path.exists() or rel.parts[0] == ".previews":
            return None
        stat = path.stat()
        group = "backup" if rel.parts[0] == "backups" else "upload" if rel.parts[0] == "uploads" else "result"
        return {
            "name": rel.as_posix(),
            "label": path.name,
            "kind": _KIND.get(path.suffix.lower(), "file"),
            "group": group,
            "size": stat.st_size,
            "modified": stat.st_mtime,
            "previewable": bool(self.soffice) and path.suffix.lower() in EDITABLE | {".pdf"},
        }

    def list_files(self, session: WebSession) -> list[dict]:
        rows = [self.file_info(session, p) for p in session.folder.rglob("*") if p.is_file()]
        return sorted((r for r in rows if r), key=lambda r: (-r["modified"], r["name"]))

    def preview(self, source: Path, cache_dir: Path) -> tuple[str, list[str]]:
        """Render a document to page images (and a PDF) through LibreOffice; cached by content.

        Returns the cache key and the file names inside ``cache_dir/<key>``.
        """
        digest = hashlib.sha1(source.read_bytes()).hexdigest()[:16]
        folder = cache_dir / digest
        pdf = folder / "doc.pdf"
        with self.preview_lock:
            if not pdf.exists():
                folder.mkdir(parents=True, exist_ok=True)
                if source.suffix.lower() == ".pdf":
                    shutil.copy2(source, pdf)
                else:
                    with tempfile.TemporaryDirectory() as work:
                        work_dir = Path(work)
                        staged = work_dir / f"doc{source.suffix.lower()}"
                        shutil.copy2(source, staged)
                        subprocess.run(
                            [self.soffice, f"-env:UserInstallation=file://{work_dir / 'profile'}", "--headless",
                             "--convert-to", "pdf", "--outdir", str(work_dir), str(staged)],
                            check=True, capture_output=True, timeout=180,
                        )
                        shutil.move(str(work_dir / "doc.pdf"), pdf)
            pages = sorted(p.name for p in folder.glob("page-*.png"))
            if not pages and self.pdftoppm:
                subprocess.run(
                    [self.pdftoppm, "-png", "-r", "90", "-l", str(PREVIEW_PAGES), str(pdf), str(folder / "page")],
                    check=True, capture_output=True, timeout=180,
                )
                pages = sorted(p.name for p in folder.glob("page-*.png"))
        return digest, pages

    # agents --------------------------------------------------------
    def agent_for(self, session: WebSession, offline: bool, job: Job) -> Any:
        mode = "offline" if offline or not self.claude_ready else "claude"
        if session.agent is not None and session.agent_mode != mode:
            session.release_agent()
        if session.agent is None:
            emit = lambda kind, data: job_ref[0].emit(kind, data)  # noqa: E731
            job_ref = [job]
            settings = self.settings.with_overrides(AGENT_OUTPUT_DIR=str(session.folder))
            factory = self.offline_factory if mode == "offline" else self.agent_factory
            session.agent = factory(settings, emit)
            session.agent._web_job_ref = job_ref  # the event sink follows the current job
            session.agent_mode = mode
            if hasattr(session.agent, "open_file"):
                for path in session.opened:
                    if path.exists():
                        session.agent.open_file(path)
        session.agent._web_job_ref[0] = job
        return session.agent


def _default_agent(settings: Settings, emit: Callable[[str, dict], None]) -> Any:
    from agent.ai.doc_agent import DocumentAgent

    return DocumentAgent(settings=settings, on_event=emit)


def _default_offline(settings: Settings, emit: Callable[[str, dict], None]) -> Any:
    from agent.ai.offline import OfflineDocumentAgent

    return OfflineDocumentAgent(settings=settings)


# ---------------------------------------------------------------- work
def _error_text(exc: Exception) -> str:
    from agent.ai.doc_agent import DocumentAgentError
    from agent.ai.packs import PackError

    if isinstance(exc, (DocumentAgentError, ConfigurationError, PackError, ValueError)):
        return str(exc)
    name = type(exc).__name__
    if name in ("AuthenticationError", "PermissionDeniedError") or "api_key" in str(exc).lower():
        return ("Anthropic API 인증에 실패했습니다. 서버의 ANTHROPIC_API_KEY를 확인하세요. "
                "키 없이 시험하려면 '예시 모드'를 켜세요.")
    if name in ("RateLimitError", "OverloadedError", "InternalServerError", "APIConnectionError", "APITimeoutError"):
        return f"Claude API가 일시적으로 응답하지 않습니다({name}). 잠시 후 다시 시도하세요."
    return f"처리 중 오류가 발생했습니다({name}): {exc}"


def _run_job(state: WebState, session: WebSession, job: Job, body: dict) -> None:
    from agent.ai.doc_agent import tool_label

    acquired = state.slots.acquire(blocking=False)
    if not acquired:
        job.emit("status", {"text": "다른 문서를 만드는 중이라 순서를 기다립니다…"})
        state.slots.acquire()
    try:
        with session.lock:
            agent = state.agent_for(session, bool(body.get("offline")), job)
            formats = body.get("formats") or None
            if hasattr(agent, "set_formats"):
                agent.set_formats(formats)
            else:
                agent.formats = formats
            agent.design = packs.resolve_slug(body["design"]) if body.get("design") else None
            attachments, session.pending = session.pending, []
            mode_text = "Claude가 요청을 분석하는 중" if session.agent_mode == "claude" else "예시 모드로 만드는 중"
            job.emit("status", {"text": mode_text + "…"})

            original = job.emit

            def relay(kind: str, data: Optional[dict] = None) -> None:
                data = dict(data or {})
                if kind == "tool_start":
                    data["label"] = tool_label(data.get("tool", ""))
                if "path" in data:
                    info = state.file_info(session, Path(data["path"]))
                    data["path"] = info["name"] if info else Path(data["path"]).name
                original(kind, data)

            job.emit = relay  # type: ignore[method-assign]
            try:
                result = agent.run(body["prompt"], attachments=attachments)
            finally:
                job.emit = original  # type: ignore[method-assign]
        files = [state.file_info(session, item.path) for item in result.files]
        message = result.message
        if session.agent_mode == "offline":
            advice = ("왼쪽의 '예시 모드'를 끄고 다시 요청하세요." if state.claude_ready
                      else "서버의 .env에 ANTHROPIC_API_KEY를 넣고 다시 시작하세요.")
            message = message.replace("Anthropic API 자격증명을 설정하고 --offline 없이 실행하세요.",
                                      advice)
        job.emit("done", {
            "message": message,
            "files": [f for f in files if f],
            "usage": result.usage,
        })
    except Exception as exc:  # reported to the page, never crashes the server
        logger.exception("job %s failed", job.id)
        job.emit("error", {"message": _error_text(exc)})
    finally:
        state.slots.release()
        session.last_used = time.time()


# ---------------------------------------------------------------- http
def _json_error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(
    settings: Optional[Settings] = None,
    agent_factory: Optional[AgentFactory] = None,
    offline_factory: Optional[AgentFactory] = None,
) -> Starlette:
    state = WebState(settings or Settings(), agent_factory, offline_factory)

    def authorized(request: Request) -> bool:
        if not state.token:
            return True
        given = request.cookies.get(_COOKIE) or request.headers.get("x-agent-token") or ""
        return secrets.compare_digest(given.encode(), state.token.encode())

    def session_or_error(request: Request) -> tuple[Optional[WebSession], Optional[Response]]:
        if not authorized(request):
            return None, _json_error("접속 비밀번호가 필요합니다.", 401)
        session = state.get(request.path_params["sid"])
        if session is None:
            return None, _json_error("세션이 없습니다. 페이지를 새로고침하세요.", 404)
        return session, None

    async def index(request: Request) -> Response:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def config(request: Request) -> Response:
        return JSONResponse({
            "claude": state.claude_ready,
            "auth_required": bool(state.token),
            "authenticated": authorized(request),
            "preview": bool(state.soffice),
            "max_upload_mb": state.max_upload // (1024 * 1024),
            "editable": sorted(EDITABLE),
            "reference": sorted(REFERENCE),
            "model": state.settings.get("AGENT_MODEL") or "claude-opus-5-5",
        })

    async def login(request: Request) -> Response:
        try:
            given = str((await request.json()).get("token", ""))
        except (ValueError, AttributeError):
            given = ""
        if not state.token or not secrets.compare_digest(given.encode(), state.token.encode()):
            return _json_error("비밀번호가 맞지 않습니다.", 401)
        response = JSONResponse({"ok": True})
        response.set_cookie(_COOKIE, given, httponly=True, samesite="strict", max_age=60 * 60 * 24 * 30,
                            secure=request.url.scheme == "https")
        return response

    async def designs(request: Request) -> Response:
        if not authorized(request):
            return _json_error("접속 비밀번호가 필요합니다.", 401)
        rows = packs.catalog_listing(request.query_params.get("q") or None)
        for row in rows:
            row["preview"] = f"/api/designs/{row['slug']}/preview"
        categories = sorted({r["category"] for r in rows if r.get("category")})
        return JSONResponse({"packs": rows, "categories": categories})

    async def design_preview(request: Request) -> Response:
        if not authorized(request):
            return _json_error("접속 비밀번호가 필요합니다.", 401)
        slug = request.path_params["slug"]
        if slug not in packs.load_catalog():
            return _json_error("디자인 팩이 없습니다.", 404)
        path = packs.PACKS_DIR / slug / "preview.webp"
        if not path.exists():
            return _json_error("미리보기가 없습니다.", 404)
        return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})

    async def new_session(request: Request) -> Response:
        if not authorized(request):
            return _json_error("접속 비밀번호가 필요합니다.", 401)
        session = state.create()
        return JSONResponse({"id": session.id, "files": []})

    async def session_detail(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        if request.method == "DELETE":
            if session.busy:
                return _json_error("작업이 끝난 뒤에 지울 수 있습니다.", 409)
            await run_in_threadpool(state.delete, session)
            return JSONResponse({"ok": True})
        return JSONResponse({
            "id": session.id,
            "files": state.list_files(session),
            "pending": [p.name for p in session.pending],
            "busy": session.busy,
            "job": session.job.id if session.busy else None,
        })

    async def upload(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        if session.busy:
            return _json_error("작업 중에는 파일을 올릴 수 없습니다.", 409)
        form = await request.form(max_files=20, max_part_size=state.max_upload)
        saved = []
        try:
            for item in form.getlist("files"):
                if not hasattr(item, "filename"):
                    continue
                name = _safe_name(item.filename or "")
                suffix = Path(name).suffix.lower()
                if suffix not in EDITABLE | REFERENCE:
                    return _json_error(
                        f"{name}: 지원하지 않는 형식입니다. 편집: pptx·xlsx·docx / 참고: csv·txt·md·json·pdf", 400
                    )
                data = await item.read()
                if len(data) > state.max_upload:
                    return _json_error(f"{name}: 파일이 너무 큽니다(최대 {state.max_upload // 1048576}MB).", 413)
                folder = session.folder / "uploads"
                folder.mkdir(exist_ok=True)
                path = _unique(folder, name)
                path.write_bytes(data)
                if suffix in EDITABLE:
                    session.opened.append(path)
                    if session.agent is not None and hasattr(session.agent, "open_file"):
                        session.agent.open_file(path)
                    role = "edit"
                else:
                    session.pending.append(path)
                    role = "reference"
                info = state.file_info(session, path) or {}
                saved.append({**info, "role": role})
        finally:
            await form.close()
        return JSONResponse({"files": saved, "pending": [p.name for p in session.pending]})

    async def run(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        try:
            body = await request.json()
        except ValueError:
            return _json_error("요청 형식이 잘못되었습니다.", 400)
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return _json_error("요청 내용을 입력하세요.", 400)
        if len(prompt) > 20000:
            return _json_error("요청이 너무 깁니다(최대 20,000자). 긴 자료는 파일로 첨부하세요.", 400)
        formats = [f for f in body.get("formats") or [] if f in ("pptx", "xlsx", "docx")]
        design = body.get("design") or None
        if design:
            try:
                design = packs.resolve_slug(str(design))
            except packs.PackError as exc:
                return _json_error(str(exc), 400)
        with state.guard:
            if session.busy:
                return _json_error("이전 요청을 처리하고 있습니다. 끝난 뒤 다시 보내세요.", 409)
            job = session.job = Job(uuid.uuid4().hex)
        payload = {"prompt": prompt, "formats": formats, "design": design, "offline": bool(body.get("offline"))}
        threading.Thread(target=_run_job, args=(state, session, job, payload), daemon=True).start()
        return JSONResponse({"job": job.id})

    async def events(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        job = session.job
        if job is None or job.id != request.path_params["jid"]:
            return _json_error("작업을 찾을 수 없습니다.", 404)

        try:
            start = max(0, int(request.query_params.get("since", "0")))
        except ValueError:
            start = 0

        async def stream():
            index, last_beat = start, time.time()
            while True:
                with job.cond:
                    batch, done = job.events[index:], job.done
                index += len(batch)
                for event in batch:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if done and index >= len(job.events):
                    return
                if await request.is_disconnected():
                    return
                if time.time() - last_beat > 15:
                    last_beat = time.time()
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)

        return StreamingResponse(
            stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def download(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        path = state.resolve(session, request.path_params["path"])
        if path is None:
            return _json_error("파일이 없습니다.", 404)
        return FileResponse(path, filename=path.name)

    async def preview(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        if not state.soffice:
            return _json_error("이 서버에는 LibreOffice가 없어 미리보기를 만들 수 없습니다.", 501)
        path = state.resolve(session, request.path_params["path"])
        if path is None or path.suffix.lower() not in EDITABLE | {".pdf"}:
            return _json_error("미리볼 수 없는 파일입니다.", 404)
        try:
            digest, pages = await run_in_threadpool(state.preview, path, session.folder / ".previews")
        except (subprocess.SubprocessError, OSError) as exc:
            return _json_error(f"미리보기를 만들지 못했습니다: {type(exc).__name__}", 500)
        base = f"/api/sessions/{session.id}/preview-asset/{digest}"
        return JSONResponse({
            "pages": [f"{base}/{name}" for name in pages],
            "pdf": f"{base}/doc.pdf",
            "truncated": len(pages) >= PREVIEW_PAGES,
        })

    async def preview_asset(request: Request) -> Response:
        session, error = session_or_error(request)
        if error:
            return error
        digest, name = request.path_params["digest"], request.path_params["name"]
        path = session.folder / ".previews" / digest / name
        if not (_DIGEST.match(digest) and _PREVIEW_ASSET.match(name) and path.is_file()):
            return _json_error("미리보기가 없습니다.", 404)
        media = "application/pdf" if name.endswith(".pdf") else "image/png"
        return FileResponse(path, media_type=media,
                            headers={"Content-Disposition": "inline", "Cache-Control": "private, max-age=3600"})

    routes = [
        Route("/", index),
        Route("/api/config", config),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/designs", designs),
        Route("/api/designs/{slug}/preview", design_preview),
        Route("/api/sessions", new_session, methods=["POST"]),
        Route("/api/sessions/{sid}", session_detail, methods=["GET", "DELETE"]),
        Route("/api/sessions/{sid}/upload", upload, methods=["POST"]),
        Route("/api/sessions/{sid}/run", run, methods=["POST"]),
        Route("/api/sessions/{sid}/jobs/{jid}/events", events),
        Route("/api/sessions/{sid}/files/{path:path}", download),
        Route("/api/sessions/{sid}/preview/{path:path}", preview),
        Route("/api/sessions/{sid}/preview-asset/{digest}/{name}", preview_asset),
        Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"),
    ]
    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        yield
        state.close()

    app = Starlette(routes=routes, lifespan=lifespan)
    app.state.web = state
    return app


def serve(settings: Settings, host: str, port: int) -> None:
    import uvicorn

    uvicorn.run(create_app(settings), host=host, port=port, log_level=settings.log_level.lower())
