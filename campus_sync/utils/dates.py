"""Timezone-aware date parsing and French display helpers.

Deliberately dependency-light: French/English month names, numeric dates,
ISO dates and a few relative expressions are supported. This is enough for
school mail and Boostcamp cards without pulling in a heavy NLP parser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Iterable
from zoneinfo import ZoneInfo

from .text import clean_space, strip_accents

WEEKDAYS_FR = (
    "lundi",
    "mardi",
    "mercredi",
    "jeudi",
    "vendredi",
    "samedi",
    "dimanche",
)
WEEKDAYS_FR_SHORT = ("lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim.")
WEEKDAYS_FR_INDEX = {name: index for index, name in enumerate(WEEKDAYS_FR)}
MONTHS_FR = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
MONTHS_FR_SHORT = (
    "janv.",
    "févr.",
    "mars",
    "avr.",
    "mai",
    "juin",
    "juil.",
    "août",
    "sept.",
    "oct.",
    "nov.",
    "déc.",
)

# Normalized (accent-free) month token -> month number.
_MONTHS: dict[str, int] = {}
for _index, _name in enumerate(MONTHS_FR, start=1):
    _MONTHS[strip_accents(_name)] = _index
    _MONTHS[strip_accents(_name)[:4]] = _index
    _MONTHS[strip_accents(_name)[:3]] = _index
_MONTHS.update(
    {
        "janv": 1,
        "jan": 1,
        "fev": 2,
        "fevr": 2,
        "feb": 2,
        "february": 2,
        "mar": 3,
        "march": 3,
        "avr": 4,
        "apr": 4,
        "april": 4,
        "may": 5,
        "jui": 6,
        "jun": 6,
        "june": 6,
        "juil": 7,
        "jul": 7,
        "july": 7,
        "aou": 8,
        "aug": 8,
        "august": 8,
        "sep": 9,
        "sept": 9,
        "september": 9,
        "oct": 10,
        "october": 10,
        "nov": 11,
        "november": 11,
        "dec": 12,
        "december": 12,
    }
)

_MONTH_TOKEN = (
    r"janvier|janv\.?|février|fevrier|févr\.?|fevr\.?|january|jan\.?|"
    r"february|feb\.?|mars|march|avril|avr\.?|april|apr\.?|mai|may|"
    r"juin|june|jun\.?|juillet|july|juil\.?|jul\.?|août|aout|august|aug\.?|"
    r"septembre|sept\.?|september|sep\.?|octobre|oct\.?|october|"
    r"novembre|nov\.?|november|décembre|decembre|déc\.?|dec\.?|"
    r"december"
)

_ISO_RE = re.compile(
    r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})"
    r"(?:[ T](\d{1,2})[:h](\d{2})(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?(?!\d)",
    re.IGNORECASE,
)
_NUMERIC_RE = re.compile(
    r"(?<!\d)(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?"
    r"(?:[ \t]*(?:à|at|,|-)?[ \t]*(\d{1,2})[ \t]*[:h][ \t]*(\d{2})?)?(?!\d)",
    re.IGNORECASE,
)
_LONG_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})(?:er|e|st|nd|rd|th)?\s+({_MONTH_TOKEN})"
    r"(?:\s+(\d{4}))?"
    r"(?:\s*(?:à|at|,|-)?\s*(\d{1,2})\s*[:h]\s*(\d{2})?)?",
    re.IGNORECASE,
)
_WEEKDAY_DATE_RE = re.compile(
    rf"\b({ '|'.join(WEEKDAYS_FR) })\s+(\d{{1,2}})(?:\s+({_MONTH_TOKEN}))?"
    r"(?:\s+(\d{4}))?",
    re.IGNORECASE,
)
_RELATIVE_RE = re.compile(
    r"\b(aujourd'hui|aujourdhui|demain|après-demain|apres-demain|"
    r"dans\s+(\d{1,2})\s+(jours?|semaines?))\b",
    re.IGNORECASE,
)
_NEXT_WEEKDAY_RE = re.compile(
    rf"\b(?:avant|d'ici|dici|by|before)\s+({ '|'.join(WEEKDAYS_FR) })\b"
    rf"|\b({ '|'.join(WEEKDAYS_FR) })\s+(?:prochain|prochaine|next)\b",
    re.IGNORECASE,
)

DEADLINE_KEYWORDS = (
    "avant",
    "échéance",
    "echeance",
    "date limite",
    "deadline",
    "au plus tard",
    "dernier délai",
    "dernier delai",
    "fermeture",
    "clôture",
    "cloture",
    "date de fin",
    "jusqu'au",
    "jusqu’au",
    "à rendre",
    "a rendre",
    "rendre",
    "remise",
    "remettre",
    "soumettre",
    "déposer",
    "deposer",
    "due",
    "due date",
    "submit",
    "submission",
    "examen",
    "exam",
    "contrôle",
    "controle",
    "partiel",
    "rattrapage",
    "convocation",
    "paiement",
    "inscription",
    "réunion",
    "reunion",
)


@dataclass(frozen=True)
class DateCandidate:
    """A parsed date/time plus the raw expression it came from."""

    when: datetime
    has_time: bool
    raw: str
    index: int


def now_in(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


def parse_iso_datetime(value: str, tz: ZoneInfo) -> datetime | None:
    """Parse ISO-8601 values from iCal/HTML attributes."""
    if not value:
        return None
    text = clean_space(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(text), time.min)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz)


def _year_for(month: int, day: int, now: datetime, explicit_year: int | None) -> int | None:
    if explicit_year is not None:
        if explicit_year < 100:
            explicit_year += 2000
        return explicit_year
    year = now.year
    try:
        candidate = date(year, month, day)
    except ValueError:
        return None
    # A date more than 45 days in the past without a year is almost certainly
    # meant for the next year in deadlines/mail.
    if candidate < (now.date() - timedelta(days=45)):
        year += 1
    return year


def _build(
    *,
    year: int,
    month: int,
    day: int,
    hour: int | None,
    minute: int | None,
    tz: ZoneInfo,
    raw: str,
    index: int,
) -> DateCandidate | None:
    has_time = hour is not None
    try:
        if has_time:
            # French shorthand such as "14h" means 14:00.
            when = datetime(year, month, day, int(hour), int(minute or 0), tzinfo=tz)
        else:
            # Date-only deadlines stay open until end of day.
            when = datetime(year, month, day, 23, 59, tzinfo=tz)
    except ValueError:
        return None
    return DateCandidate(when=when, has_time=has_time, raw=clean_space(raw), index=index)


def _overlaps(start: int, end: int, spans: Iterable[tuple[int, int]]) -> bool:
    return any(start < other_end and end > other_start for other_start, other_end in spans)


def extract_date_candidates(
    value: str,
    tz: ZoneInfo,
    *,
    now: datetime | None = None,
) -> list[DateCandidate]:
    """Find plausible date expressions in text, in source order."""
    if not value:
        return []
    local_now = (now or now_in(tz)).astimezone(tz)
    candidates: list[DateCandidate] = []
    spans: list[tuple[int, int]] = []

    for match in _ISO_RE.finditer(value):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        hour = int(match.group(4)) if match.group(4) else None
        minute = int(match.group(5)) if match.group(5) else None
        candidate = _build(
            year=year, month=month, day=day, hour=hour, minute=minute,
            tz=tz, raw=match.group(0), index=match.start(),
        )
        if candidate:
            candidates.append(candidate)
            spans.append((match.start(), match.end()))

    for match in _LONG_RE.finditer(value):
        if _overlaps(match.start(), match.end(), spans):
            continue
        day = int(match.group(1))
        month = _MONTHS.get(strip_accents(match.group(2)).rstrip("."))
        if not month:
            continue
        year = _year_for(
            month, day, local_now,
            int(match.group(3)) if match.group(3) else None,
        )
        if year is None:
            continue
        hour = int(match.group(4)) if match.group(4) else None
        minute = int(match.group(5)) if match.group(5) else None
        candidate = _build(
            year=year, month=month, day=day, hour=hour, minute=minute,
            tz=tz, raw=match.group(0), index=match.start(),
        )
        if candidate:
            candidates.append(candidate)
            spans.append((match.start(), match.end()))

    for match in _NUMERIC_RE.finditer(value):
        if _overlaps(match.start(), match.end(), spans):
            continue
        day, month = int(match.group(1)), int(match.group(2))
        if not (1 <= day <= 31 and 1 <= month <= 12):
            continue
        explicit_year = int(match.group(3)) if match.group(3) else None
        year = _year_for(month, day, local_now, explicit_year)
        if year is None:
            continue
        hour = int(match.group(4)) if match.group(4) else None
        minute = int(match.group(5)) if match.group(5) else None
        candidate = _build(
            year=year, month=month, day=day, hour=hour, minute=minute,
            tz=tz, raw=match.group(0), index=match.start(),
        )
        if candidate:
            candidates.append(candidate)
            spans.append((match.start(), match.end()))

    for match in _WEEKDAY_DATE_RE.finditer(value):
        if _overlaps(match.start(), match.end(), spans):
            continue
        day = int(match.group(2))
        month_token = match.group(3)
        if not month_token:
            # "mardi 9" alone is too ambiguous; relative weekday regex below
            # handles "mardi prochain".
            continue
        month = _MONTHS.get(strip_accents(month_token).rstrip("."))
        if not month:
            continue
        year = _year_for(
            month, day, local_now,
            int(match.group(4)) if match.group(4) else None,
        )
        if year is None:
            continue
        candidate = _build(
            year=year, month=month, day=day, hour=None, minute=None,
            tz=tz, raw=match.group(0), index=match.start(),
        )
        if candidate:
            candidates.append(candidate)
            spans.append((match.start(), match.end()))

    for match in _RELATIVE_RE.finditer(value):
        if _overlaps(match.start(), match.end(), spans):
            continue
        token = strip_accents(match.group(1))
        if token.startswith("aujourd"):
            when = local_now
        elif token == "demain":
            when = local_now + timedelta(days=1)
        elif token.startswith("apres-demain"):
            when = local_now + timedelta(days=2)
        else:
            amount = int(match.group(2))
            unit = match.group(3)
            days = amount * (7 if unit.startswith("semaine") else 1)
            when = local_now + timedelta(days=days)
        candidate = DateCandidate(
            when=when.replace(hour=23, minute=59, second=0, microsecond=0),
            has_time=False,
            raw=match.group(0),
            index=match.start(),
        )
        candidates.append(candidate)
        spans.append((match.start(), match.end()))

    for match in _NEXT_WEEKDAY_RE.finditer(value):
        if _overlaps(match.start(), match.end(), spans):
            continue
        token = strip_accents(match.group(1) or match.group(2) or "")
        weekday = WEEKDAYS_FR_INDEX.get(token)
        if weekday is None:
            continue
        delta = (weekday - local_now.weekday()) % 7
        if delta == 0:
            delta = 7
        when = local_now + timedelta(days=delta)
        candidate = DateCandidate(
            when=when.replace(hour=23, minute=59, second=0, microsecond=0),
            has_time=False,
            raw=match.group(0),
            index=match.start(),
        )
        candidates.append(candidate)
        spans.append((match.start(), match.end()))

    candidates.sort(key=lambda item: item.index)
    # Drop exact duplicates (same timestamp and expression).
    unique: list[DateCandidate] = []
    seen: set[tuple[datetime, str]] = set()
    for candidate in candidates:
        key = (candidate.when, candidate.raw.lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique


def find_deadline(
    value: str,
    tz: ZoneInfo,
    *,
    now: datetime | None = None,
) -> DateCandidate | None:
    """Pick the most likely deadline date from a block of text.

    Candidates near deadline keywords win. Future candidates are preferred;
    when everything is past, the closest past candidate is returned so the
    caller can still show "en retard".
    """
    if not value:
        return None
    local_now = (now or now_in(tz)).astimezone(tz)
    candidates = extract_date_candidates(value, tz, now=local_now)
    if not candidates:
        return None

    lowered = strip_accents(value)
    keyword_positions: list[int] = []
    for keyword in DEADLINE_KEYWORDS:
        normalized = strip_accents(keyword)
        start = 0
        while True:
            index = lowered.find(normalized, start)
            if index < 0:
                break
            keyword_positions.append(index)
            start = index + len(normalized)

    def distance(candidate: DateCandidate) -> int:
        if not keyword_positions:
            return 0
        return min(abs(candidate.index - position) for position in keyword_positions)

    future = [item for item in candidates if item.when >= local_now - timedelta(hours=12)]
    pool = future or candidates
    # Prefer a candidate close to a keyword, then a candidate with a time, then
    # the earliest date (deadlines are usually the first upcoming date).
    pool.sort(
        key=lambda item: (
            distance(item),
            0 if item.has_time else 1,
            item.when,
        )
    )
    return pool[0]


def parse_loose_datetime(value: str, tz: ZoneInfo, *, now: datetime | None = None) -> datetime | None:
    """Parse an ISO attribute or a loose human date string."""
    parsed = parse_iso_datetime(value, tz)
    if parsed:
        return parsed
    candidate = find_deadline(value, tz, now=now)
    return candidate.when if candidate else None


def format_date_fr(moment: datetime | date, *, include_year: bool = True) -> str:
    if isinstance(moment, datetime):
        day = moment.day
        month = moment.month
        year = moment.year
    else:
        day, month, year = moment.day, moment.month, moment.year
    text = f"{day} {MONTHS_FR[month - 1]}"
    return f"{text} {year}" if include_year else text


def format_date_long_fr(moment: datetime | date) -> str:
    weekday = WEEKDAYS_FR[moment.weekday()]
    return f"{weekday} {format_date_fr(moment)}"


def format_date_short_fr(moment: datetime | date) -> str:
    return f"{WEEKDAYS_FR_SHORT[moment.weekday()]} {moment.day:02d}/{moment.month:02d}"


def format_time_fr(moment: datetime) -> str:
    return moment.strftime("%H:%M")


def format_deadline_fr(candidate: DateCandidate) -> str:
    if candidate.has_time:
        return f"{format_date_long_fr(candidate.when)} à {format_time_fr(candidate.when)}"
    return format_date_long_fr(candidate.when)


def format_due_fr(moment: datetime, *, now: datetime, has_time: bool = True) -> str:
    delta_days = (moment.date() - now.date()).days
    if delta_days == 0:
        prefix = "aujourd'hui"
    elif delta_days == 1:
        prefix = "demain"
    elif delta_days == -1:
        prefix = "hier"
    elif 2 <= delta_days <= 6:
        prefix = f"dans {delta_days} jours"
    elif -6 <= delta_days <= -2:
        prefix = f"il y a {abs(delta_days)} jours"
    else:
        prefix = ""
    date_part = format_date_long_fr(moment)
    time_part = f" à {format_time_fr(moment)}" if has_time else ""
    if prefix:
        return f"{prefix} ({date_part}{time_part})"
    return f"{date_part}{time_part}"


def humanize_duration(seconds: float) -> str:
    if seconds < 1:
        return "<1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes = int(seconds // 60)
    return f"{minutes} min"


def iso_or_none(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None
