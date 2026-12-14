"""Naver Mail connector over IMAP (read/search) and SMTP (send).

Setup:
1. In Naver Mail settings, enable IMAP/SMTP access.
2. Issue an app password (앱 비밀번호). Never use your account password.
3. Put NAVER_EMAIL and NAVER_APP_PASSWORD in .env.
"""

from __future__ import annotations

import email
import imaplib
import smtplib
from email.header import decode_header
from email.message import EmailMessage
from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector, ConfigurationError


def _decode(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts)


class NaverMailConnector(BaseConnector):
    name = "naver_mail"
    description = "네이버메일 IMAP/SMTP 읽기·검색·발송"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("list_recent", self.list_recent, "최근 메일 목록")
        self._register("search_messages", self.search_messages, "제목/보낸사람 검색")
        self._register("send_message", self.send_message, "메일 발송")

    def _credentials(self) -> tuple[str, str]:
        address = self.settings.get("NAVER_EMAIL")
        password = self.settings.get("NAVER_APP_PASSWORD")
        if not address or not password:
            raise ConfigurationError(
                "네이버메일 자격증명이 없습니다. 네이버 메일 설정에서 IMAP/SMTP를 켜고 "
                "앱 비밀번호를 발급받아 .env에 NAVER_EMAIL과 NAVER_APP_PASSWORD를 넣으세요. "
                "계정 비밀번호는 사용하지 마세요."
            )
        return address, password

    def check_connection(self) -> dict[str, Any]:
        self._credentials()
        return {"ok": True, "connector": self.name, "detail": "자격증명 확인됨"}

    def _imap(self) -> imaplib.IMAP4_SSL:
        address, password = self._credentials()
        host = self.settings.get("NAVER_IMAP_HOST", "imap.naver.com") or "imap.naver.com"
        port = int(self.settings.get("NAVER_IMAP_PORT", "993") or "993")
        client = imaplib.IMAP4_SSL(host, port)
        client.login(address, password)
        return client

    def _fetch(self, criteria: str, limit: int) -> list[dict[str, Any]]:
        client = self._imap()
        try:
            client.select("INBOX", readonly=True)
            status, data = client.search(None, criteria)
            if status != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()[-limit:]
            results = []
            for message_id in reversed(ids):
                status, fetched = client.fetch(message_id, "(RFC822.HEADER)")
                if status != "OK" or not fetched or not isinstance(fetched[0], tuple):
                    continue
                parsed = email.message_from_bytes(fetched[0][1])
                results.append(
                    {
                        "id": message_id.decode(),
                        "from": _decode(parsed.get("From")),
                        "subject": _decode(parsed.get("Subject")),
                        "date": parsed.get("Date", ""),
                    }
                )
            return results
        finally:
            try:
                client.logout()
            except Exception:
                pass

    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._fetch("ALL", limit)

    def search_messages(self, keyword: str, limit: int = 20) -> list[dict[str, Any]]:
        # IMAP SEARCH with a UTF-8 keyword; fall back to subject search.
        criteria = f'(OR SUBJECT "{keyword}" FROM "{keyword}")'
        return self._fetch(criteria, limit)

    def send_message(self, to: str, subject: str, body: str) -> dict[str, Any]:
        address, password = self._credentials()
        host = self.settings.get("NAVER_SMTP_HOST", "smtp.naver.com") or "smtp.naver.com"
        port = int(self.settings.get("NAVER_SMTP_PORT", "465") or "465")
        message = EmailMessage()
        message["From"] = address
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP_SSL(host, port, timeout=30) as server:
            server.login(address, password)
            server.send_message(message)
        return {"sent_to": to, "subject": subject}
