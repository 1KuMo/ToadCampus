"""Dataclasses shared by the mail modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..utils.dates import DateCandidate


@dataclass
class FetchedEmail:
    uid: str
    message_id: str
    subject: str
    sender_name: str
    sender_email: str
    recipients: str
    received_at: datetime
    body_text: str
    raw_html: str
    links: list[str] = field(default_factory=list)
    is_unread: bool = False
    raw_bytes: bytes = b""


@dataclass
class ImportantEmail:
    email: FetchedEmail
    score: float
    category_key: str
    category_label: str
    why: str
    action: str
    excerpt: str
    deadline: DateCandidate | None = None
    sender_hint: bool = False

    @property
    def is_priority(self) -> bool:
        if self.category_key == "urgent":
            return True
        if self.score >= 6:
            return True
        if self.deadline:
            return True
        return False
