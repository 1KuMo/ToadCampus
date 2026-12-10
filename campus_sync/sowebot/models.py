"""Attendance models for the SoWeSign integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta


@dataclass
class AttendanceCourse:
    """A single SoWeSign course occurrence and its manual check-in window."""

    id: str
    name: str
    date: date
    start: datetime
    end: datetime
    category: str
    opening: timedelta
    closing: timedelta
    place: str = ""
    evaluation: str = ""

    @property
    def window_open(self) -> datetime:
        # The original SoWeBot opens ``openingDelay`` minutes before the start.
        return self.start - self.opening

    @property
    def window_close(self) -> datetime:
        # ... and closes ``closingDelay`` minutes after the start.
        return self.start + self.closing

    def is_open(self, now: datetime) -> bool:
        return self.window_open <= now <= self.window_close

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "date": self.date.isoformat(),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "category": self.category,
            "opening": str(self.opening),
            "closing": str(self.closing),
            "window_open": self.window_open.isoformat(),
            "window_close": self.window_close.isoformat(),
            "place": self.place,
            "evaluation": self.evaluation,
        }


@dataclass
class AttendanceSnapshot:
    generated_at: datetime
    active: list[AttendanceCourse] = field(default_factory=list)
    upcoming_today: list[AttendanceCourse] = field(default_factory=list)
    upcoming: list[AttendanceCourse] = field(default_factory=list)
    past: list[AttendanceCourse] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.active) + len(self.upcoming_today) + len(self.upcoming)

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at.isoformat(),
            "counts": {
                "active": len(self.active),
                "upcoming_today": len(self.upcoming_today),
                "upcoming": len(self.upcoming),
                "past": len(self.past),
            },
            "active": [course.to_dict() for course in self.active],
            "upcoming_today": [course.to_dict() for course in self.upcoming_today],
            "upcoming": [course.to_dict() for course in self.upcoming],
            "past": [course.to_dict() for course in self.past],
        }
