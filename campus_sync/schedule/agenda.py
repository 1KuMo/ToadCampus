"""Shared Pronote-style presentation helpers for schedule events.

The Omnes iCal feed encodes a lot of context in ``SUMMARY``::

    Design & Data Visualisation - JAAFAR ROUA - Bch B1 ... Gr2 (inter) - CRS

and repeats the same information in ``DESCRIPTION``. This module turns that
into a compact, human-readable agenda used by both ``EMPLOI_DU_TEMPS.md`` and
the Discord digest, so the two outputs cannot drift apart.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from ..utils.dates import WEEKDAYS_FR, format_date_fr, format_time_fr
from ..utils.text import clean_space, strip_accents, truncate
from .models import ScheduleEvent

# A cohort/group segment looks like "Bch B1 Intelligence Artificielle Gr2
# (inter)" or "Bachelor 2 ... Groupe 4".
_COHORT_RE = re.compile(
    r"\b(?:Bch|Bac|Bachelor|Licence|Master|Mast[eè]re|Msc|BTS|DUT|L[1-3]|M[1-2]|B[1-3])\b",
    re.IGNORECASE,
)
_GROUP_RE = re.compile(r"\bGr(?:oupe)?\s*\d+\b", re.IGNORECASE)

# Course-type suffixes used by the Omnes feed.
_TYPE_TOKENS = {
    "CRS": "Cours",
    "COURS": "Cours",
    "CM": "CM",
    "TD": "TD",
    "TP": "TP",
    "AUTONOMIE": "Autonomie",
    "ELEARNING": "E-learning",
    "E-LEARNING": "E-learning",
    "EVALUATION": "Examen / évaluation",
    "ÉVALUATION": "Examen / évaluation",
    "EXAMEN": "Examen / évaluation",
    "EXAM": "Examen / évaluation",
    "CONFERENCE": "Conférence",
    "CONFÉRENCE": "Conférence",
    "ATELIER": "Atelier",
    "WORKSHOP": "Atelier",
}
_TYPE_RE = re.compile(r"^type\s*:\s*([A-Za-zÀ-ÿ-]+)\s*$", re.IGNORECASE | re.MULTILINE)

_TEACHER_TITLE_RE = re.compile(
    r"^(?:M\.|Mme|Mlle|Monsieur|Madame|Dr|Pr|Professeur|Teacher|Instructor)\b",
    re.IGNORECASE,
)
_ALL_CAPS_NAME_RE = re.compile(r"^[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ'’ .-]{2,}$")

# Lines repeated verbatim in the Omnes description. They add no information
# once the title, teacher and room are displayed.
_BOILERPLATE_PREFIXES = (
    "matière :",
    "matiere :",
    "td :",
    "groupe :",
    "classe :",
    "type :",
    "salle :",
    "salles :",
    "enseignant :",
    "intervenant :",
    "professeur :",
    "contenu pédagogique",
    "contenu pedagogique",
    "appel en ligne",
    "soewesign",
    "sowesign",
    "svp, ajoutez",
    "merci d'avance",
)
_BOILERPLATE_EXACT = {"contenu", "contenu pédagogique", "contenu pedagogique"}
_MEETUP_RE = re.compile(r"\s*\((?:meet-?up|visio|distanciel|présentiel|presentiel)\)", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedTitle:
    course: str
    teacher: str = ""
    kind: str = ""


def _is_cohort(part: str) -> bool:
    normalized = strip_accents(part).lower()
    if "inter" in normalized and ("gr" in normalized or "bch" in normalized):
        return True
    return bool(_COHORT_RE.search(part) or _GROUP_RE.search(part))


def _type_from_part(part: str) -> str:
    token = strip_accents(part).strip().upper()
    return _TYPE_TOKENS.get(token, "")


def _looks_like_teacher(part: str) -> bool:
    if _TEACHER_TITLE_RE.search(part):
        return True
    if not _ALL_CAPS_NAME_RE.fullmatch(part.strip()):
        return False
    # Avoid treating a one-word uppercase course as a teacher.
    return len(part.split()) >= 2


def parse_title(title: str, notes: str = "") -> ParsedTitle:
    """Split a raw iCal summary into course, teacher and course type."""
    raw = clean_space(title)
    parts = [clean_space(part) for part in raw.split(" - ") if clean_space(part)]
    course_parts: list[str] = []
    teacher = ""
    kind = ""

    for part in parts:
        if _is_cohort(part):
            continue
        part_kind = _type_from_part(part)
        if part_kind:
            kind = part_kind
            continue
        if not teacher and _looks_like_teacher(part):
            teacher = part
            continue
        course_parts.append(part)

    if notes:
        match = _TYPE_RE.search(strip_accents(notes))
        if match:
            kind = _TYPE_TOKENS.get(match.group(1).upper(), kind)

    course = " · ".join(course_parts) or raw or "(sans titre)"
    return ParsedTitle(course=course, teacher=teacher, kind=kind)


def event_kind(title: str, notes: str, parsed_kind: str = "") -> str:
    """Best-effort human label for the course type."""
    if parsed_kind:
        return parsed_kind
    haystack = strip_accents(f"{title} {notes}").lower()
    if any(token in haystack for token in ("examen", "exam", "partiel", "controle", "evaluation")):
        return "Examen / évaluation"
    if any(token in haystack for token in ("reunion", "meeting", "rendez-vous")):
        return "Réunion"
    if any(token in haystack for token in ("conference", "webinar", "visio")):
        return "Conférence"
    if any(token in haystack for token in ("atelier", "workshop", "td ", "tp ")):
        return "Atelier / TD"
    return "Cours"


def clean_location(value: str, *, max_parts: int = 0) -> str:
    """Normalize a room/location and optionally shorten multi-room lists."""
    text = clean_space(value or "")
    if not text:
        return ""
    text = _MEETUP_RE.sub("", text)
    text = text.replace(" - ", " · ")
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if max_parts and len(parts) > max_parts:
        extra = len(parts) - max_parts
        return ", ".join(parts[:max_parts]) + f" (+{extra})"
    return ", ".join(parts)


def clean_notes(
    notes: str,
    *,
    course: str,
    teacher: str,
    room: str,
    limit: int = 300,
) -> str:
    """Drop iCal boilerplate that merely repeats the title/teacher/room."""
    if not notes:
        return ""
    kept: list[str] = []
    for raw_line in notes.splitlines():
        line = clean_space(raw_line)
        normalized = strip_accents(line).lower().strip(" .:;")
        comparison = strip_accents(line).lower()
        if not line or normalized in _BOILERPLATE_EXACT:
            continue
        if any(comparison.startswith(prefix) for prefix in _BOILERPLATE_PREFIXES):
            continue
        if teacher and teacher.lower() in line.lower():
            continue
        if room and line.lower() == room.lower():
            continue
        if course and line.lower() == course.lower():
            continue
        memo = re.match(r"m[ée]mo\s*:\s*(.+)", line, re.IGNORECASE)
        if memo and course and memo.group(1).strip().lower() in course.lower():
            continue
        kept.append(line)
    return truncate(" · ".join(kept), limit)


def event_teacher(event: ScheduleEvent, parsed: ParsedTitle | None = None) -> str:
    parsed = parsed or parse_title(event.title, event.notes)
    return event.teacher or parsed.teacher


def event_room(event: ScheduleEvent, *, max_parts: int = 0) -> str:
    return clean_location(event.room or event.location, max_parts=max_parts)


def time_label(event: ScheduleEvent) -> str:
    """Compact ``08:30–10:15`` label (or ``Journée`` for all-day events)."""
    if event.all_day:
        return "Journée"
    if event.end and event.end.date() == event.start.date():
        return f"{format_time_fr(event.start)}–{format_time_fr(event.end)}"
    if event.end:
        return (
            f"{format_time_fr(event.start)} → "
            f"{format_date_fr(event.end, include_year=False)} "
            f"{format_time_fr(event.end)}"
        )
    return format_time_fr(event.start)


def day_heading(day: date, *, include_year: bool = False) -> str:
    """Capitalized French day heading, e.g. ``Vendredi 11 décembre``."""
    weekday = WEEKDAYS_FR[day.weekday()].capitalize()
    return f"{weekday} {format_date_fr(day, include_year=include_year)}"


def event_state(event: ScheduleEvent, now: datetime) -> str:
    if event.cancelled:
        return "annulé"
    if event.all_day:
        return "journée"
    end = event.end or event.start
    if end < now:
        return "terminé"
    if event.start <= now <= end:
        return "en cours"
    return "à venir"


def state_badge(state: str) -> str:
    return {
        "en cours": " · 🟢 **en cours**",
        "terminé": " · ⚪ terminé",
        "annulé": " · 🚫 **annulé**",
    }.get(state, "")


def event_summary_parts(event: ScheduleEvent, *, now: datetime | None = None) -> list[str]:
    """Reusable ``time · course · teacher · room`` parts for summaries."""
    parsed = parse_title(event.title, event.notes)
    parts = [f"`{time_label(event)}`", f"**{parsed.course}**"]
    teacher = event_teacher(event, parsed)
    if teacher:
        parts.append(f"_{teacher}_")
    room = event_room(event, max_parts=1)
    if room:
        parts.append(f"📍 {room}")
    return parts
