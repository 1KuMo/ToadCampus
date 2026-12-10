"""Render the iCal schedule as a Pronote-like weekly Markdown page."""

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
from .agenda import (
    clean_location,
    clean_notes,
    day_heading,
    event_kind,
    event_room,
    event_state,
    event_teacher,
    parse_title,
    state_badge,
    time_label,
)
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


def _summary(events: list[ScheduleEvent], now: datetime) -> list[str]:
    """Short "now / next" block shown under the header."""
    active = [
        event
        for event in events
        if not event.cancelled
        and not event.all_day
        and event.start <= now <= (event.end or event.start)
    ]
    upcoming = sorted(
        (
            event
            for event in events
            if not event.cancelled and event.start > now
        ),
        key=lambda event: (event.start, event.title.lower()),
    )

    def describe(event: ScheduleEvent) -> str:
        when = time_label(event)
        if event.start.date() != now.date():
            when = f"{format_date_short_fr(event.start)} {when}"
        parsed = parse_title(event.title, event.notes)
        parts = [f"`{when}`", f"**{md_escape(parsed.course)}**"]
        teacher = event_teacher(event, parsed)
        if teacher:
            parts.append(f"_{md_escape(teacher)}_")
        room = event_room(event, max_parts=1)
        if room:
            parts.append(f"📍 {md_escape(room)}")
        return " · ".join(parts)

    lines: list[str] = []
    if active:
        lines.append("> 🟢 **En cours :** " + " · ".join(describe(e) for e in active[:2]))
    if upcoming:
        prefix = "> **Prochain :**" if active else "> ⏭️ **Prochain cours :**"
        lines.append(f"{prefix} {describe(upcoming[0])}")
    return lines


def _render_event(event: ScheduleEvent, now: datetime) -> list[str]:
    parsed = parse_title(event.title, event.notes)
    course = md_escape(parsed.course)
    if event.cancelled:
        course = f"~~{course}~~"
    teacher = event_teacher(event, parsed)
    room = event_room(event)
    kind = event_kind(event.title, event.notes, parsed.kind)
    state = event_state(event, now)

    line = f"- `{time_label(event)}` **{course}**"
    if teacher:
        line += f" · _{md_escape(teacher)}_"
    if room:
        line += f" · 📍 {md_escape(room)}"
    line += state_badge(state)
    lines = [line]

    details: list[str] = []
    if kind and kind != "Cours":
        details.append(f"**Type :** {md_escape(kind)}")
    notes = clean_notes(
        event.notes,
        course=parsed.course,
        teacher=teacher,
        room=clean_location(event.room or event.location),
    )
    if notes:
        details.append(f"**Notes :** {md_escape(notes)}")
    if event.url:
        details.append(md_link("détails", event.url))
    if details:
        lines.append("  - " + " · ".join(details))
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
        day_events.sort(
            key=lambda item: (item.all_day is False, item.start, item.title.lower())
        )

    lines = [
        "# Emploi du temps",
        "",
        f"> Mis à jour : **{format_date_long_fr(now)} à {format_time_fr(now)}** "
        f"({cfg.timezone_name})  ",
        f"> Fenêtre : **{format_date_long_fr(window_start.date())} → "
        f"{format_date_long_fr(window_end.date())}** · "
        f"**{len(events)}** événement(s)",
    ]
    lines.extend(_summary(events, now))
    lines.append("")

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
        tomorrow = today + timedelta(days=1)
        while cursor <= window_end.date():
            day_events = grouped.get(cursor)
            if day_events:
                week_key = (cursor.isocalendar().year, cursor.isocalendar().week)
                if week_key != current_week:
                    current_week = week_key
                    lines.extend([f"## {_week_range_label(cursor)}", ""])
                heading = day_heading(cursor)
                if cursor == today:
                    heading += " · **aujourd'hui**"
                elif cursor == tomorrow:
                    heading += " · **demain**"
                lines.extend([f"### {heading}", ""])
                for event in day_events:
                    lines.extend(_render_event(event, now))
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
            "- Les titres sont nettoyés des suffixes de cohorte et de type "
            "(`Bch … Gr2`, code de séance) ainsi que des informations répétées "
            "du flux, pour garder un agenda lisible.",
            "- `🟢 en cours` / `⚪ terminé` sont calculés à partir de l'heure du "
            "rafraîchissement ; relancez le module pour actualiser.",
            "- **Fallback optionnel :** si le flux iCal est indisponible ou incomplet, "
            "SoWeSign et Boostcamp restent les sources de secours. Vérifiez les "
            "changements de salle la veille sur l'une de ces plateformes.",
            "- Données brutes : `data/raw/ical/` (le token du flux n'apparaît jamais "
            "dans les logs ni dans ce fichier).",
            "",
        ]
    )
    return "\n".join(lines)
