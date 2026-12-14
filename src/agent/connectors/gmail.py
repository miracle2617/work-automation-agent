"""Gmail connector based on the Gmail API (OAuth 2.0).

Setup:
1. In Google Cloud Console, enable the Gmail API and create an OAuth
   client ID (Desktop app). Download the client JSON.
2. Put its path in GOOGLE_CREDENTIALS_PATH in .env.
3. On first use a browser consent flow runs and the token is stored at
   GOOGLE_TOKEN_PATH. Keep that file private (chmod 600).
"""

from __future__ import annotations

import base64
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector, ConfigurationError

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
]


class GmailConnector(BaseConnector):
    name = "gmail"
    description = "Gmail API 검색·읽기·초안·발송"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._service = None
        self._register("search_messages", self.search_messages, "쿼리로 메일 검색")
        self._register("get_message", self.get_message, "메일 한 건 읽기")
        self._register("create_draft", self.create_draft, "초안 작성")
        self._register("send_message", self.send_message, "메일 발송")

    # -- setup ---------------------------------------------------------
    def _credentials_path(self) -> Path:
        raw = self.settings.get("GOOGLE_CREDENTIALS_PATH")
        if not raw or not Path(raw).exists():
            raise ConfigurationError(
                "Gmail 자격증명이 없습니다. Google Cloud Console에서 Gmail API를 활성화하고 "
                "OAuth 클라이언트 JSON을 내려받아 .env의 GOOGLE_CREDENTIALS_PATH에 경로를 지정하세요. "
                "예: GOOGLE_CREDENTIALS_PATH=credentials.json"
            )
        return Path(raw)

    def check_connection(self) -> dict[str, Any]:
        self._credentials_path()
        return {"ok": True, "connector": self.name, "detail": "자격증명 파일 확인됨"}

    def _build_service(self):
        if self._service is not None:
            return self._service
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise ConfigurationError(
                "Google API 라이브러리가 없습니다. pip install -r requirements.txt 를 실행하세요."
            ) from exc

        token_path = Path(self.settings.get("GOOGLE_TOKEN_PATH", "token.json") or "token.json")
        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self._credentials_path()), SCOPES
                )
                creds = flow.run_local_server(port=0)
            token_path.write_text(creds.to_json(), encoding="utf-8")
        self._service = build("gmail", "v1", credentials=creds)
        return self._service

    @property
    def _user_id(self) -> str:
        return self.settings.get("GMAIL_USER_ID", "me") or "me"

    # -- actions -------------------------------------------------------
    def search_messages(self, query: str = "", max_results: int = 20) -> list[dict[str, Any]]:
        service = self._build_service()
        response = (
            service.users()
            .messages()
            .list(userId=self._user_id, q=query, maxResults=max_results)
            .execute()
        )
        results = []
        for item in response.get("messages", []):
            results.append(self.get_message(item["id"]))
        return results

    def get_message(self, message_id: str) -> dict[str, Any]:
        service = self._build_service()
        raw = (
            service.users()
            .messages()
            .get(userId=self._user_id, id=message_id, format="metadata",
                 metadataHeaders=["From", "Subject", "Date"])
            .execute()
        )
        headers = {
            h["name"]: h["value"]
            for h in raw.get("payload", {}).get("headers", [])
        }
        return {
            "id": raw.get("id"),
            "from": headers.get("From", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "snippet": raw.get("snippet", ""),
        }

    def _encode(self, to: str, subject: str, body: str) -> str:
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        return base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

    def create_draft(self, to: str, subject: str, body: str) -> dict[str, Any]:
        service = self._build_service()
        draft = (
            service.users()
            .drafts()
            .create(userId=self._user_id,
                    body={"message": {"raw": self._encode(to, subject, body)}})
            .execute()
        )
        return {"draft_id": draft.get("id")}

    def send_message(self, to: str, subject: str, body: str) -> dict[str, Any]:
        service = self._build_service()
        sent = (
            service.users()
            .messages()
            .send(userId=self._user_id,
                  body={"raw": self._encode(to, subject, body)})
            .execute()
        )
        return {"message_id": sent.get("id")}
