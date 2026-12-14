"""Zapier webhook bridge for apps without a dedicated connector.

Create a Zap with a "Catch Hook" trigger, copy the webhook URL into
ZAPIER_WEBHOOK_URL in .env, and any event sent here can drive actions in
the thousands of apps connected to Zapier.
"""

from __future__ import annotations

from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector, ConfigurationError


class ZapierConnector(BaseConnector):
    name = "zapier"
    description = "Zapier 웹훅 브리지 (전용 연동 없는 앱 연결)"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("trigger", self.trigger, "Zapier 웹훅으로 이벤트 전송")

    def _webhook_url(self) -> str:
        url = self.settings.get("ZAPIER_WEBHOOK_URL")
        if not url:
            raise ConfigurationError(
                "ZAPIER_WEBHOOK_URL이 설정되지 않았습니다. Zapier에서 Catch Hook 트리거를 만들고 "
                "발급된 웹훅 URL을 .env의 ZAPIER_WEBHOOK_URL에 넣으세요."
            )
        return url

    def check_connection(self) -> dict[str, Any]:
        self._webhook_url()
        return {"ok": True, "connector": self.name, "detail": "웹훅 URL 확인됨"}

    def trigger(self, event: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            import requests
        except ImportError as exc:
            raise ConfigurationError(
                "requests가 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc
        response = requests.post(
            self._webhook_url(),
            json={"event": event, "payload": payload or {}},
            timeout=30,
        )
        return {"status_code": response.status_code, "ok": response.ok}
