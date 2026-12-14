"""Generic REST API connector for any service with an HTTP API."""

from __future__ import annotations

import time
from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector, ConfigurationError
from agent.core.observability import get_logger

logger = get_logger("web_api")


class WebApiConnector(BaseConnector):
    name = "web_api"
    description = "임의 REST API 호출 (인증 헤더·재시도·타임아웃)"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("request", self.request, "임의 메서드 HTTP 요청")
        self._register("get", self.get, "GET 요청")
        self._register("post", self.post, "POST 요청")

    def check_connection(self) -> dict[str, Any]:
        base_url = self.settings.get("WEB_API_BASE_URL")
        if not base_url:
            raise ConfigurationError(
                "WEB_API_BASE_URL이 설정되지 않았습니다. .env에 WEB_API_BASE_URL=https://api.example.com "
                "형식으로 대상 API 주소를 넣고, 토큰이 필요하면 WEB_API_TOKEN도 채우세요."
            )
        return {"ok": True, "connector": self.name, "base_url": base_url}

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        retries: int = 3,
    ) -> dict[str, Any]:
        self.check_connection()
        try:
            import requests
        except ImportError as exc:
            raise ConfigurationError(
                "requests가 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc

        base_url = (self.settings.get("WEB_API_BASE_URL") or "").rstrip("/")
        url = path if path.startswith("http") else f"{base_url}/{path.lstrip('/')}"
        timeout = float(self.settings.get("WEB_API_TIMEOUT", "30") or "30")
        request_headers = {"Accept": "application/json"}
        token = self.settings.get("WEB_API_TOKEN")
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        if headers:
            request_headers.update(headers)

        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                response = requests.request(
                    method.upper(),
                    url,
                    params=params,
                    json=json_body,
                    headers=request_headers,
                    timeout=timeout,
                )
                if response.status_code >= 500 and attempt < retries:
                    raise RuntimeError(f"서버 오류 {response.status_code}, 재시도합니다")
                try:
                    payload: Any = response.json()
                except ValueError:
                    payload = response.text
                return {
                    "status_code": response.status_code,
                    "ok": response.ok,
                    "data": payload,
                }
            except Exception as exc:  # network error or retryable 5xx
                last_error = exc
                if attempt >= retries:
                    break
                wait = 2**attempt
                logger.warning("API 요청 실패, %s초 후 재시도: %s", wait, exc)
                time.sleep(wait)
        raise RuntimeError(f"API 요청이 {retries + 1}회 모두 실패했습니다: {last_error}")

    def get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, json_body: Any = None, **kwargs: Any) -> dict[str, Any]:
        return self.request("POST", path, json_body=json_body, **kwargs)
