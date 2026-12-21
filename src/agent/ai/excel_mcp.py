"""Bridge to haris-musa/excel-mcp-server (MIT): Excel tools for the document agent.

The server is started as a stdio MCP subprocess. Its tools (pivot tables,
slicers, charts, tables, conditional formats, sparklines, formulas, sorting,
data validation, ...) are exposed to Claude with an ``excel_`` prefix, and
calls are forwarded to the server. Workbooks must live in the allowed folders
(the output folder plus folders of files the user opened for editing).
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from agent.ai.specs import inline_schema
from agent.core.connector import ConfigurationError
from agent.core.observability import get_logger

logger = get_logger("excel_mcp")

PREFIX = "excel_"
# Remote-transfer helpers are not useful for a local agent.
EXCLUDED_TOOLS = {"export_workbook", "import_workbook"}
MAX_RESULT_CHARS = 60_000


def server_command(allow_dirs: list[Path]) -> list[str]:
    custom = os.environ.get("EXCEL_MCP_COMMAND")
    if custom:
        base = shlex.split(custom)
    elif shutil.which("excel-mcp-server"):
        base = [shutil.which("excel-mcp-server")]
    else:
        try:
            import excel_mcp  # noqa: F401
        except ImportError as exc:
            raise ConfigurationError(
                "excel-mcp-server가 설치되어 있지 않습니다. pip install excel-mcp-server 를 실행하거나 "
                "EXCEL_MCP_COMMAND(예: 'uvx excel-mcp-server')를 설정하세요."
            ) from exc
        base = [sys.executable, "-m", "excel_mcp"]
    args = base + ["stdio"]
    for folder in allow_dirs:
        args += ["--allow-dir", str(folder)]
    return args


class ExcelMcpBridge:
    def __init__(self, allow_dirs: list[Path], timeout: float = 180.0) -> None:
        self.allow_dirs = [Path(d).resolve() for d in allow_dirs]
        self.timeout = timeout
        self.instructions = ""
        self._tools: list[Any] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._session: Any = None
        self._stop: Optional[asyncio.Event] = None
        self._ready = threading.Event()
        self._error: Optional[BaseException] = None

    # ------------------------------------------------------------ lifecycle
    def start(self) -> "ExcelMcpBridge":
        if self._thread:
            return self
        command = server_command(self.allow_dirs)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, args=(command,), daemon=True)
        self._thread.start()
        if not self._ready.wait(self.timeout):
            raise ConfigurationError("excel-mcp-server가 제한 시간 안에 시작되지 않았습니다.")
        if self._error:
            raise ConfigurationError(f"excel-mcp-server 시작 실패: {self._error}") from self._error
        return self

    def _run(self, command: list[str]) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main(command))
        except BaseException as exc:  # surface startup errors to start()
            self._error = exc
            self._ready.set()

    async def _main(self, command: list[str]) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=command[0], args=command[1:])
        self._stop = asyncio.Event()
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                result = await session.initialize()
                self.instructions = getattr(result, "instructions", "") or ""
                self._tools = [t for t in (await session.list_tools()).tools if t.name not in EXCLUDED_TOOLS]
                self._session = session
                self._ready.set()
                await self._stop.wait()

    def close(self) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread:
            self._thread.join(timeout=10)
        self._thread = None

    def __enter__(self) -> "ExcelMcpBridge":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------ tools
    def tool_definitions(self) -> list[dict[str, Any]]:
        defs = []
        for tool in self._tools:
            schema = inline_schema(tool.input_schema or {"type": "object", "properties": {}})
            schema.setdefault("type", "object")
            defs.append(
                {
                    "name": PREFIX + tool.name,
                    "description": (tool.description or tool.name)[:4000],
                    "input_schema": schema,
                }
            )
        return defs

    def handles(self, name: str) -> bool:
        return name.startswith(PREFIX) and any(t.name == name[len(PREFIX):] for t in self._tools)

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        if not self._session or not self._loop:
            raise ConfigurationError("excel-mcp-server가 실행 중이 아닙니다.")
        tool_name = name[len(PREFIX):] if name.startswith(PREFIX) else name
        future = asyncio.run_coroutine_threadsafe(
            self._session.call_tool(tool_name, arguments), self._loop
        )
        try:
            result = future.result(self.timeout)
        except Exception as exc:  # protocol/transport errors go back to Claude as tool errors
            logger.warning("excel tool %s failed: %s", tool_name, exc)
            return f"{type(exc).__name__}: {exc}", True
        parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if not parts and result.structured_content is not None:
            parts = [json.dumps(result.structured_content, ensure_ascii=False)]
        text = "\n".join(parts) or "(결과 없음)"
        if len(text) > MAX_RESULT_CHARS:
            text = (
                text[:MAX_RESULT_CHARS]
                + f"\n…(결과가 길어 {MAX_RESULT_CHARS:,}자에서 잘렸습니다. 범위를 좁혀 다시 읽으세요.)"
            )
        return text, bool(result.is_error)
