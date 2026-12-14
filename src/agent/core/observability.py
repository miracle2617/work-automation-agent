"""Logging setup. Never log secrets, tokens, or mail bodies."""

from __future__ import annotations

import logging
import sys


def setup_logging(level: str = "INFO") -> logging.Logger:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    return logging.getLogger("agent")


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"agent.{name}")
