"""Schedule module orchestration."""

from __future__ import annotations

from datetime import datetime

from ..config import AppConfig
from ..errors import ModuleDisabled
from ..results import ModuleRunResult
from ..utils.files import atomic_write_text, write_json
from .loader import fetch_ics
from .normalize import parse_calendar
from .render import render_schedule


def run_schedule(cfg: AppConfig, logger) -> ModuleRunResult:
    if not cfg.schedule.configured:
        raise ModuleDisabled(
            "ICAL_URL n'est pas renseigné dans .env. Copiez le lien .ics privé "
            "depuis Omnes/Boostcamp (il contient un token : ne le partagez pas) "
            "et relancez. Le module emploi du temps est ignoré pour l'instant."
        )

    now = datetime.now(cfg.timezone)
    data, _raw_path = fetch_ics(
        cfg.schedule.ical_url,
        timeout=cfg.schedule.timeout_seconds,
        raw_dir=cfg.paths.ical_raw_dir,
        logger=logger,
    )
    events, window_start, window_end = parse_calendar(
        data,
        config=cfg.schedule,
        timezone=cfg.timezone,
        logger=logger,
        now=now,
    )

    markdown = render_schedule(
        events,
        cfg=cfg,
        window_start=window_start,
        window_end=window_end,
        now=now,
    )
    atomic_write_text(cfg.paths.schedule_output, markdown)

    write_json(
        cfg.paths.schedule_normalized_dir / "latest.json",
        {
            "generated_at": now.isoformat(),
            "timezone": cfg.timezone_name,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "count": len(events),
            "events": [event.to_dict() for event in events],
        },
    )

    logger.info("Emploi du temps : %s événement(s) généré(s)", len(events))
    return ModuleRunResult(
        count=len(events),
        message=f"{len(events)} événement(s) du {window_start.date()} au {window_end.date()}",
        output=cfg.paths.schedule_output,
    )
