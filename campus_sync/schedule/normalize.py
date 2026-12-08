"""Expand and normalize iCal events into local-time ScheduleEvent objects."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from icalendar import Calendar

from ..config import ScheduleConfig
from ..errors import ExternalServiceError
from ..utils.html import maybe_html_to_text
from ..utils.text import clean_block, clean_space, truncate
from .models import ScheduleEvent

TEACHER_RE = re.compile(
    r"(?:enseignant(?:e)?|intervenant(?:e)?|professeur|teacher|instructor)"
    r"\s*[:\-]\s*([^\n;|]+)",
    re.IGNORECASE,
)
ROOM_RE = re.compile(
    r"\b(?:salle|room|amphi(?:théâtre|theatre)?|bâtiment|batiment)"
    r"\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9 .\-]{0,30})",
    re.IGNORECASE,
)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def _as_local(value, tz: ZoneInfo) -> tuple[datetime, bool]:
    """Return (local datetime, all_day)."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(tz), False
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=tz), True
    raise ValueError(f"Unsupported date value: {value!r}")


def _extract_teacher(text: str) -> str:
    match = TEACHER_RE.search(text)
    return clean_space(match.group(1)) if match else ""


def _extract_room(location: str, description: str) -> str:
    if location:
        return clean_space(location)
    match = ROOM_RE.search(description)
    return clean_space(match.group(0)) if match else ""


def _notes(description: str, teacher: str, room: str) -> str:
    if not description:
        return ""
    lines: list[str] = []
    for line in description.split("\n"):
        cleaned = clean_space(line)
        if not cleaned:
            continue
        if teacher and teacher.lower() in cleaned.lower():
            continue
        if room and cleaned.lower() == room.lower():
            continue
        if URL_RE.fullmatch(cleaned):
            continue
        if cleaned.lower().startswith(("salle :", "salle:", "room:")):
            continue
        lines.append(cleaned)
    return truncate(clean_block("\n".join(lines)), 500)


def _dedupe_key(event: ScheduleEvent) -> tuple:
    return (event.uid or event.title, event.start.isoformat(), event.title)


def parse_calendar(
    data: bytes,
    *,
    config: ScheduleConfig,
    timezone: ZoneInfo,
    logger,
    now: datetime | None = None,
) -> tuple[list[ScheduleEvent], datetime, datetime]:
    now = (now or datetime.now(timezone)).astimezone(timezone)
    window_start = datetime.combine(
        now.date() - timedelta(days=config.days_back), time.min, tzinfo=timezone
    )
    window_end = datetime.combine(
        now.date() + timedelta(days=config.days_ahead), time.max, tzinfo=timezone
    )

    try:
        calendar = Calendar.from_ical(data)
    except Exception as exc:
        raise ExternalServiceError(f"Flux iCal illisible : {exc}") from exc

    try:
        import recurring_ical_events

        components = recurring_ical_events.of(calendar).between(window_start, window_end)
        expanded = True
    except ImportError:  # pragma: no cover - dependency is in requirements
        components = list(calendar.walk("VEVENT"))
        expanded = False
        logger.warning(
            "recurring-ical-events absent : les événements récurrents ne sont pas "
            "développés. Réinstallez requirements.txt."
        )

    events: list[ScheduleEvent] = []
    seen: set[tuple] = set()

    for component in components:
        try:
            dtstart = component.get("DTSTART")
            if dtstart is None:
                continue
            start, all_day = _as_local(dtstart.dt, timezone)

            end: datetime | None = None
            dtend = component.get("DTEND")
            if dtend is not None:
                end, _ = _as_local(dtend.dt, timezone)
            else:
                duration = component.get("DURATION")
                if duration is not None:
                    try:
                        end = start + duration.dt
                    except Exception:
                        end = None
                elif all_day:
                    end = start + timedelta(days=1)

            if end and end <= start:
                end = None

            # recurring_ical_events already filters, but a manual escape of
            # non-recurring events keeps behaviour sane if the fallback runs.
            event_day = start.date()
            if not expanded and not (window_start.date() <= event_day <= window_end.date()):
                continue

            title = clean_space(str(component.get("SUMMARY", ""))) or "(sans titre)"
            description_raw = str(component.get("DESCRIPTION", "") or "")
            location = clean_space(str(component.get("LOCATION", "") or ""))
            description = maybe_html_to_text(description_raw)
            teacher = _extract_teacher(description) or _extract_teacher(location)
            room = _extract_room(location, description)
            status = str(component.get("STATUS", "") or "").upper()
            event_url = str(component.get("URL", "") or "").strip()

            event = ScheduleEvent(
                uid=str(component.get("UID", "") or ""),
                title=title,
                start=start,
                end=end,
                all_day=all_day,
                location=location,
                room=room,
                teacher=teacher,
                notes=_notes(description, teacher, room),
                url=event_url,
                cancelled="CANCELLED" in status,
            )
            key = _dedupe_key(event)
            if key in seen:
                continue
            seen.add(key)
            events.append(event)
        except Exception as exc:
            logger.debug("Événement iCal ignoré : %s", exc)
            continue

    events.sort(key=lambda item: (item.start, item.all_day, item.title.lower()))
    logger.info("iCal : %s événement(s) dans la fenêtre affichée", len(events))
    return events, window_start, window_end


def group_by_day(events: Iterable[ScheduleEvent]) -> dict[date, list[ScheduleEvent]]:
    grouped: dict[date, list[ScheduleEvent]] = {}
    for event in events:
        grouped.setdefault(event.start.date(), []).append(event)
    for day_events in grouped.values():
        day_events.sort(key=lambda item: (item.all_day is False, item.start, item.title.lower()))
    return grouped
