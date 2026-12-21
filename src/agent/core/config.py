"""Configuration loading from environment variables (.env).

Secrets are read from the environment only. Never hard-code tokens or
passwords in source code, and never commit a real .env file to Git.
"""

from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    """Load .env if python-dotenv is installed; otherwise skip quietly."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


class Settings:
    """Thin wrapper around environment variables with helpful accessors."""

    def __init__(self, values: dict[str, str] | None = None) -> None:
        _load_dotenv()
        self._values = dict(os.environ if values is None else values)

    def get(self, key: str, default: str | None = None) -> str | None:
        value = self._values.get(key, default)
        if value is not None and value.strip() == "":
            return default
        return value

    def with_overrides(self, **values: str) -> "Settings":
        """A copy of these settings with some keys replaced (e.g. a per-user AGENT_OUTPUT_DIR)."""
        return Settings({**self._values, **values})

    def require(self, key: str, hint: str) -> str:
        value = self.get(key)
        if not value:
            from agent.core.connector import ConfigurationError

            raise ConfigurationError(f"{key}가 설정되지 않았습니다. {hint}")
        return value

    @property
    def output_dir(self) -> Path:
        path = Path(self.get("AGENT_OUTPUT_DIR", "output") or "output")
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def log_level(self) -> str:
        return (self.get("AGENT_LOG_LEVEL", "INFO") or "INFO").upper()
