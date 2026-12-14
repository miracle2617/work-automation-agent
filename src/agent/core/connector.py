"""Connector base class and action registry.

Every external app, website, or API is wrapped in a connector that
implements this interface, so workflows never depend on a vendor SDK
directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

from agent.core.config import Settings


class ConfigurationError(RuntimeError):
    """Raised when required credentials or settings are missing.

    The message must tell the user exactly which environment variable to
    set and where to get the value.
    """


@dataclass
class Action:
    name: str
    func: Callable[..., Any]
    description: str = ""


class BaseConnector(ABC):
    """Base class for all connectors."""

    name: str = "base"
    description: str = ""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._actions: dict[str, Action] = {}

    def _register(self, name: str, func: Callable[..., Any], description: str = "") -> None:
        self._actions[name] = Action(name=name, func=func, description=description)

    @property
    def actions(self) -> dict[str, Action]:
        return dict(self._actions)

    @abstractmethod
    def check_connection(self) -> dict[str, Any]:
        """Verify credentials/connectivity.

        Return a small status dict, or raise ConfigurationError with setup
        guidance when something is missing.
        """

    def run_action(self, action_name: str, **kwargs: Any) -> Any:
        try:
            action = self._actions[action_name]
        except KeyError:
            available = ", ".join(sorted(self._actions)) or "(none)"
            raise KeyError(
                f"{self.name} 커넥터에 '{action_name}' 액션이 없습니다. 사용 가능: {available}"
            ) from None
        return action.func(**kwargs)
