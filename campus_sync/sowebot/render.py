"""Render SoWeSign attendance windows as a concise status page."""

from __future__ import annotations

from datetime import datetime

from ..utils.dates import format_date_long_fr, format_time_fr
from ..utils.text import md_escape
from .models import AttendanceCourse, AttendanceSnapshot


def _window(course: AttendanceCourse) -> str:
    return (
        f"{format_time_fr(course.window_open)} → {format_time_fr(course.window_close)}"
    )


def _line(course: AttendanceCourse, now: datetime) -> str:
    start = format_time_fr(course.start)
    end = format_time_fr(course.end)
    details = [f"`{start} – {end}`", f"**{md_escape(course.name)}**"]
    if course.place:
        details.append(md_escape(course.place))
    if course.category:
        details.append(f"_{md_escape(course.category)}_")
    details.append(f"pointage **{_window(course)}**")
    if course.is_open(now):
        details.append("🟢 **ouvert maintenant**")
    return "- " + " · ".join(details)


def render_sowebot(
    snapshot: AttendanceSnapshot,
    *,
    timezone_name: str,
    course_types: list[str],
) -> str:
    now = snapshot.generated_at
    lines = [
        "# Pointages SoWeSign",
        "",
        f"> Mis à jour : **{format_date_long_fr(now)} à {format_time_fr(now)}** "
        f"({timezone_name})  ",
        f"> Types surveillés : **{md_escape(', '.join(course_types) or 'tous')}**  ",
        "> Rappel : **campus-sync ne signe jamais à votre place.** Il indique "
        "seulement quand la fenêtre de pointage est ouverte.",
        "",
    ]

    if not snapshot.active and not snapshot.upcoming_today and not snapshot.upcoming:
        lines.extend(
            [
                "## Aucun pointage à venir",
                "",
                "Aucune occurrence Elearning/Conférence n'ouvre de fenêtre dans la "
                "période analysée.",
                "",
                "- Vérifiez `SOWEBOT_COURSE_TYPES` si d'autres catégories vous concernent.",
                "- Les jetons SoWeSign expirés sont rafraîchis automatiquement si "
                "`REFRESH_TOKEN` est présent.",
                "",
            ]
        )
    else:
        if snapshot.active:
            lines.extend(["## 🟢 Fenêtre ouverte maintenant", ""])
            for course in snapshot.active:
                lines.append(_line(course, now))
            lines.append("")
        if snapshot.upcoming_today:
            lines.extend(["## 📅 Plus tard aujourd'hui", ""])
            for course in snapshot.upcoming_today:
                lines.append(_line(course, now))
            lines.append("")
        if snapshot.upcoming:
            lines.extend(["## ⏳ À venir", ""])
            current_day = None
            for course in snapshot.upcoming:
                if course.date != current_day:
                    current_day = course.date
                    lines.extend(["", f"### {format_date_long_fr(current_day)}", ""])
                lines.append(_line(course, now))
            lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## Notes",
            "",
            "- Fenêtre calculée comme SoWeBot : `début - openingDelay` → "
            "`début + closingDelay`.",
            "- Aucune signature automatique : ouvrez SoWeSign et pointez manuellement.",
            "- `SWS_KEY` et `REFRESH_TOKEN` sont masqués dans les logs. Le refresh est "
            "persisté dans `.env` (ignoré par git) et expire après environ un mois.",
            "",
        ]
    )
    return "\n".join(lines)
