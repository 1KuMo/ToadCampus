"""Schedule event model."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class ScheduleEvent:
    uid: str
    title: str
    start: datetime
    end: datetime | None
    all_day: bool
    location: str = ""
    room: str = ""
    teacher: str = ""
    notes: str = ""
    url: str = ""
    cancelled: bool = False

    def to_dict(self) -> dict:
        return {
            "uid": self.uid,
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat() if self.end else None,
            "all_day": self.all_day,
            "location": self.location,
            "room": self.room,
            "teacher": self.teacher,
            "notes": self.notes,
            "url": self.url,
            "cancelled": self.cancelled,
        }
