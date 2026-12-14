"""Meeting connector: structure raw notes/transcripts into minutes.

Input tips: mark lines with 결정:, 할 일:, 담당:, 기한: (or TODO:) and the
parser will place them into the right section. Unmarked lines become
discussion notes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from agent.core.config import Settings
from agent.core.connector import BaseConnector
from agent.connectors.documents import DocumentsConnector

_DECISION = re.compile(r"^(결정|합의|decision)\s*[:：]\s*(.+)$", re.IGNORECASE)
_ACTION = re.compile(r"^(할\s*일|액션|todo|action)\s*[:：]\s*(.+)$", re.IGNORECASE)
_OWNER = re.compile(r"담당\s*[:：]\s*([^\s,;/]+)")
_DUE = re.compile(r"기한\s*[:：]\s*([^\s,;/]+)")


@dataclass
class ActionItem:
    task: str
    owner: str = ""
    due: str = ""


@dataclass
class MeetingMinutes:
    title: str = "회의록"
    date: str = ""
    attendees: list[str] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)
    action_items: list[ActionItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_markdown(self) -> str:
        lines = [f"# {self.title}", ""]
        if self.date:
            lines.append(f"- 일시: {self.date}")
        if self.attendees:
            lines.append(f"- 참석자: {', '.join(self.attendees)}")
        lines += ["", "## 결정사항"]
        lines += [f"- {item}" for item in self.decisions] or ["- (없음)"]
        lines += ["", "## 할 일"]
        if self.action_items:
            lines += ["| 할 일 | 담당자 | 기한 |", "|---|---|---|"]
            lines += [
                f"| {item.task} | {item.owner or '-'} | {item.due or '-'} |"
                for item in self.action_items
            ]
        else:
            lines.append("- (없음)")
        lines += ["", "## 논의 메모"]
        lines += [f"- {note}" for note in self.notes] or ["- (없음)"]
        return "\n".join(lines) + "\n"


def parse_meeting_notes(
    text: str,
    title: str = "회의록",
    date: str = "",
    attendees: list[str] | None = None,
) -> MeetingMinutes:
    minutes = MeetingMinutes(title=title, date=date, attendees=attendees or [])
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("-*• ").strip()
        if not line:
            continue
        decision = _DECISION.match(line)
        if decision:
            minutes.decisions.append(decision.group(2).strip())
            continue
        action = _ACTION.match(line)
        if action:
            body = action.group(2).strip()
            owner = _OWNER.search(body)
            due = _DUE.search(body)
            task = _OWNER.sub("", _DUE.sub("", body)).strip(" ,;/")
            minutes.action_items.append(
                ActionItem(
                    task=task,
                    owner=owner.group(1) if owner else "",
                    due=due.group(1) if due else "",
                )
            )
            continue
        minutes.notes.append(line)
    return minutes


class MeetingConnector(BaseConnector):
    name = "meeting"
    description = "회의 메모/녹취 텍스트를 회의록으로 구조화"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self._register("structure_notes", self.structure_notes, "메모를 구조화된 회의록으로 변환")
        self._register(
            "create_minutes_document", self.create_minutes_document, "회의록 Word 문서 생성"
        )

    def check_connection(self) -> dict[str, Any]:
        return {"ok": True, "connector": self.name, "detail": "로컬 텍스트 처리, 자격증명 불필요"}

    def structure_notes(
        self,
        text: str,
        title: str = "회의록",
        date: str = "",
        attendees: list[str] | None = None,
    ) -> MeetingMinutes:
        return parse_meeting_notes(text, title=title, date=date, attendees=attendees)

    def create_minutes_document(
        self,
        text: str,
        filename: str = "회의록.docx",
        title: str = "회의록",
        date: str = "",
        attendees: list[str] | None = None,
    ) -> str:
        minutes = self.structure_notes(text, title=title, date=date, attendees=attendees)
        meta = []
        if minutes.date:
            meta.append(f"일시: {minutes.date}")
        if minutes.attendees:
            meta.append(f"참석자: {', '.join(minutes.attendees)}")
        sections: list[dict[str, Any]] = []
        if meta:
            sections.append({"heading": "회의 정보", "bullets": meta})
        sections.append(
            {"heading": "결정사항", "bullets": minutes.decisions or ["(없음)"]}
        )
        sections.append(
            {
                "heading": "할 일",
                "table": {
                    "headers": ["할 일", "담당자", "기한"],
                    "rows": [
                        [item.task, item.owner or "-", item.due or "-"]
                        for item in minutes.action_items
                    ],
                },
            }
        )
        sections.append({"heading": "논의 메모", "bullets": minutes.notes or ["(없음)"]})
        documents = DocumentsConnector(self.settings)
        return documents.create_word(filename, title, sections)
