"""Connector registry: one place that knows every available connector."""

from __future__ import annotations

from agent.core.config import Settings
from agent.core.connector import BaseConnector


class ConnectorRegistry:
    def __init__(self) -> None:
        self._connectors: dict[str, BaseConnector] = {}

    def register(self, connector: BaseConnector) -> None:
        self._connectors[connector.name] = connector

    def get(self, name: str) -> BaseConnector:
        try:
            return self._connectors[name]
        except KeyError:
            available = ", ".join(sorted(self._connectors))
            raise KeyError(f"'{name}' 커넥터가 없습니다. 사용 가능: {available}") from None

    def names(self) -> list[str]:
        return sorted(self._connectors)

    def all(self) -> list[BaseConnector]:
        return [self._connectors[name] for name in self.names()]


def builtin_registry(settings: Settings | None = None) -> ConnectorRegistry:
    """Registry preloaded with every built-in connector."""
    from agent.connectors.documents import DocumentsConnector
    from agent.connectors.gmail import GmailConnector
    from agent.connectors.meeting import MeetingConnector
    from agent.connectors.naver_mail import NaverMailConnector
    from agent.connectors.tekla import TeklaConnector
    from agent.connectors.web_api import WebApiConnector
    from agent.connectors.zapier import ZapierConnector

    settings = settings or Settings()
    registry = ConnectorRegistry()
    for connector_cls in (
        GmailConnector,
        NaverMailConnector,
        DocumentsConnector,
        MeetingConnector,
        WebApiConnector,
        ZapierConnector,
        TeklaConnector,
    ):
        registry.register(connector_cls(settings))
    return registry
