"""SoWeSign module orchestration (non-blocking attendance windows)."""

from __future__ import annotations

from datetime import datetime, timedelta

from ..config import AppConfig
from ..errors import ModuleDisabled
from ..results import ModuleRunResult
from ..utils.files import atomic_write_text, ensure_dir, timestamp_slug, write_json
from .client import SowebotClient, matches_course_type
from .models import AttendanceCourse, AttendanceSnapshot
from .render import render_sowebot


def build_snapshot(
    courses: list[AttendanceCourse],
    *,
    now: datetime,
    lookahead_days: int,
    course_types: list[str],
) -> AttendanceSnapshot:
    """Classify occurrences into active / today / upcoming / past."""
    snapshot = AttendanceSnapshot(generated_at=now)
    horizon = now + timedelta(days=lookahead_days)

    for course in courses:
        if not matches_course_type(course, course_types):
            continue
        if course.window_close < now:
            snapshot.past.append(course)
        elif course.is_open(now):
            snapshot.active.append(course)
        elif course.start.date() == now.date():
            snapshot.upcoming_today.append(course)
        elif course.start <= horizon:
            snapshot.upcoming.append(course)
        # Occurrences beyond the horizon are intentionally ignored.

    for group in (snapshot.active, snapshot.upcoming_today, snapshot.upcoming, snapshot.past):
        group.sort(key=lambda item: (item.start, item.name.lower()))
    return snapshot


def run_sowebot(cfg: AppConfig, logger) -> ModuleRunResult:
    if not cfg.sowebot.enabled:
        raise ModuleDisabled(
            "SOWEBOT_ENABLED=false : le module de pointages SoWeSign est désactivé."
        )
    if not cfg.sowebot.configured:
        raise ModuleDisabled(
            "SWS_KEY / REFRESH_TOKEN ne sont pas renseignés dans .env. Récupérez "
            "les jetons SoWeSign pour activer le suivi des fenêtres de pointage. "
            "Le module SoWeBot est ignoré pour l'instant."
        )

    now = datetime.now(cfg.timezone)
    client = SowebotClient(cfg.sowebot, logger)
    courses = client.fetch_courses(cfg.timezone)

    snapshot = build_snapshot(
        courses,
        now=now,
        lookahead_days=cfg.sowebot.lookahead_days,
        course_types=cfg.sowebot.course_types,
    )

    run_dir = ensure_dir(cfg.paths.sowebot_raw_dir / timestamp_slug(now))
    write_json(run_dir / "courses.json", [course.to_dict() for course in courses])

    write_json(cfg.paths.sowebot_normalized_dir / "latest.json", snapshot.to_dict())
    atomic_write_text(
        cfg.paths.sowebot_status_output,
        render_sowebot(
            snapshot,
            timezone_name=cfg.timezone_name,
            course_types=cfg.sowebot.course_types,
        ),
    )

    active = len(snapshot.active)
    message = (
        f"{active} fenêtre(s) ouverte(s), "
        f"{len(snapshot.upcoming_today)} plus tard aujourd'hui, "
        f"{len(snapshot.upcoming)} à venir"
    )
    logger.info("SoWeSign : %s", message)
    return ModuleRunResult(
        count=snapshot.count,
        message=message,
        output=cfg.paths.sowebot_status_output,
    )
