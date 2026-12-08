"""Render the iCal schedule as a readable weekly Markdown page."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from ..config import AppConfig
from ..utils.dates import (
    MONTHS_FR_SHORT,
    format_date_long_fr,
    format_date_short_fr,
    format_time_fr,
)
from ..utils.text import md_escape, md_link
from .models import ScheduleEvent


def _week_range_label(day: date) -> str:
    monday = day - timedelta(days=day.weekday())
    sunday = monday + timedelta(days=6)
    week = day.isocalendar().week
    if monday.month == sunday.month:
        days = f"{monday.day}–{sunday.day} {MONTHS_FR_SHORT[sunday.month - 1]} {sunday.year}"
    else:
        days = (
            f"{monday.day} {MONTHS_FR_SHORT[monday.month - 1]} – "
            f"{sunday.day} {MONTHS_FR_SHORT[sunday.month - 1]} {sunday.year}"
        )
    return f"Semaine {week} · {days}"


def _time_label(event: ScheduleEvent) -> str:
    if event.all_day:
        return "Journée"
    if event.end and event.end.date() == event.start.date():
        return f"{format_time_fr(event.start)} – {format_time_fr(event.end)}"
    if event.end:
        return (
            f"{format_time_fr(event.start)} → "
            f"{format_date_short_fr(event.end)} {format_time_fr(event.end)}"
        )
    return format_time_fr(event.start)


def _render_event(event: ScheduleEvent) -> list[str]:
    title = md_escape(event.title)
    if event.cancelled:
        title = f"~~{title}~~ · **ANNULÉ**"

    line = f"- `{_time_label(event)}` **{title}**"
    if event.room:
        line += f" · {md_escape(event.room)}"
    if event.url:
        line += f" · {md_link('détails', event.url)}"
    lines = [line]

    if event.location and event.location != event.room:
        lines.append(f"  - **Lieu :** {md_escape(event.location)}")
    if event.teacher:
        lines.append(f"  - **Enseignant :** {md_escape(event.teacher)}")
    if event.notes:
        note_text = event.notes.replace("\n", " ").strip()
        lines.append(f"  - **Notes :** {md_escape(note_text)}")
    return lines


def render_schedule(
    events: list[ScheduleEvent],
    *,
    cfg: AppConfig,
    window_start: datetime,
    window_end: datetime,
    now: datetime,
) -> str:
    grouped: dict[date, list[ScheduleEvent]] = {}
    for event in events:
        grouped.setdefault(event.start.date(), []).append(event)
    for day_events in grouped.values():
        day_events.sort(key=lambda item: (item.all_day is False, item.start, item.title.lower()))

    lines = [
        "# Emploi du temps",
        "",
        f"> Mis à jour : **{format_date_long_fr(now)} à {format_time_fr(now)}** "
        f"({cfg.timezone_name})  ",
        f"> Fenêtre : **{format_date_long_fr(window_start.date())} → "
        f"{format_date_long_fr(window_end.date())}** · "
        f"**{len(events)}** événement(s)",
        "",
    ]

    if not events:
        lines.extend(
            [
                "## Aucun cours dans la fenêtre",
                "",
                "Le flux iCal a été lu, mais aucun événement ne couvre cette période.",
                "",
                "- Vérifiez que `ICAL_DAYS_AHEAD` est assez grand.",
                "- Le flux est peut-être vide en dehors des semaines de cours.",
                "- Le token du flux a peut-être expiré : régénérez-le côté Omnes puis "
                "mettez à jour `ICAL_URL` dans `.env`.",
                "",
            ]
        )
    else:
        current_week: tuple[int, int] | None = None
        cursor = window_start.date()
        today = now.date()
        while cursor <= window_end.date():
            day_events = grouped.get(cursor)
            if day_events:
                week_key = (cursor.isocalendar().year, cursor.isocalendar().week)
                if week_key != current_week:
                    current_week = week_key
                    lines.extend([f"## {_week_range_label(cursor)}", ""])
                heading = format_date_long_fr(cursor)
                if cursor == today:
                    heading += " · **aujourd'hui**"
                lines.extend([f"### {heading}", ""])
                for event in day_events:
                    lines.extend(_render_event(event))
                lines.append("")
            cursor += timedelta(days=1)

    lines.extend(
        [
            "---",
            "",
            "## Notes",
            "",
            "- Les dates sont converties dans le fuseau `APP_TIMEZONE`.",
            "- Les événements récurrents sont développés via `recurring-ical-events`.",
            "- **Fallback optionnel :** si le flux iCal est indisponible ou incomplet, "
            "SoWeSign et Boostcamp restent les sources de secours. Vérifiez les "
            "changements de salle la veille sur l'une de ces plateformes.",
            "- Données brutes : `data/raw/ical/` (le token du flux n'apparaît jamais "
            "dans les logs ni dans ce fichier).",
            "",
        ]
    )
    return "\n".join(lines)
