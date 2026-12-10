"""Boostcamp course/assignment models and status normalization."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from ..utils.text import normalize_key, strip_accents


def normalize_status(text: str) -> str:
    """Map French/English Moodle status text to a short display status."""
    lowered = strip_accents(text or "")
    if any(token in lowered for token in ("en retard", "overdue", "late submission", "rendu en retard")):
        return "En retard"
    if any(
        token in lowered
        for token in (
            "non remis", "not submitted", "not yet submitted", "pas encore remis",
            "a remettre", "a rendre", "not turned in", "non rendu",
        )
    ):
        return "À faire"
    if "brouillon" in lowered or "draft" in lowered:
        return "Brouillon"
    if any(token in lowered for token in ("remis", "submitted", "rendu", "depose", "turn in")):
        return "Remis"
    if any(token in lowered for token in ("en attente", "pending", "awaiting")):
        return "En attente"
    return "Inconnu"


@dataclass
class ProseDeadline:
    """A deadline expressed in prose rather than by a structured field.

    Example: "chaque dimanche à 23h55 de chaque semaine concernée". ``due`` is
    the next occurrence of the rule at extraction time; ``rule`` keeps the
    original wording so the reader can verify it.
    """

    due: datetime | None
    rule: str
    evidence: str
    confidence: str = "moyenne"


@dataclass
class Course:
    title: str
    url: str
    key: str


@dataclass
class Assignment:
    title: str
    course: str
    url: str = ""
    due: datetime | None = None
    due_has_time: bool = False
    due_text: str = ""
    status: str = "Inconnu"
    instructions: str = ""
    source: str = "cours"
    snippet: str = ""
    section: str = ""
    week: str = ""
    deadline_rule: str = ""
    confidence: str = "moyenne"
    evidence: str = ""

    @property
    def key(self) -> str:
        match = re.search(r"/mod/assign/view\.php\?id=(\d+)", self.url)
        if match:
            return f"assign:{match.group(1)}"
        if self.url:
            return "url:" + self.url.split("?")[0].rstrip("/")
        return self.semantic_key

    @property
    def semantic_key(self) -> str:
        due_part = self.due.date().isoformat() if self.due else ""
        return (
            f"{normalize_key(self.course)}|{normalize_key(self.title)}|{due_part}"
        )

    @property
    def is_submitted(self) -> bool:
        return self.status == "Remis"

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "course": self.course,
            "url": self.url,
            "due": self.due.isoformat() if self.due else None,
            "due_has_time": self.due_has_time,
            "due_text": self.due_text,
            "status": self.status,
            "instructions": self.instructions,
            "source": self.source,
            "snippet": self.snippet,
            "section": self.section,
            "week": self.week,
            "deadline_rule": self.deadline_rule,
            "confidence": self.confidence,
            "evidence": self.evidence,
        }


@dataclass
class CrawlResult:
    courses: list[Course] = field(default_factory=list)
    assignments: list[Assignment] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    auth_note: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None

    def to_dict(self) -> dict:
        return {
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "auth_note": self.auth_note,
            "warnings": self.warnings,
            "courses": [
                {"title": course.title, "url": course.url, "key": course.key}
                for course in self.courses
            ],
            "assignments": [assignment.to_dict() for assignment in self.assignments],
        }
