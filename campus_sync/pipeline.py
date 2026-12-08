"""Run one or more sync modules and always write a status report."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Callable

from .config import AppConfig
from .errors import AuthenticationError, CampusSyncError, ModuleDisabled
from .logging_setup import redact
from .results import ModuleRunResult
from .status import ModuleOutcome, StatusReport, write_placeholder

MODULE_LABELS = {
    "mail": "Mails importants",
    "schedule": "Emploi du temps",
    "boostcamp": "Devoirs Boostcamp",
}


def _runners() -> dict[str, Callable[[AppConfig, object], ModuleRunResult]]:
    from .boostcamp.service import run_boostcamp
    from .mail.service import run_mail
    from .schedule.service import run_schedule

    return {
        "mail": run_mail,
        "schedule": run_schedule,
        "boostcamp": run_boostcamp,
    }


def _output(cfg: AppConfig, name: str):
    return {
        "mail": cfg.paths.mails_output,
        "schedule": cfg.paths.schedule_output,
        "boostcamp": cfg.paths.homework_output,
    }[name]


def run_modules(names: list[str], cfg: AppConfig, logger) -> int:
    cfg.ensure_runtime_dirs()
    runners = _runners()
    report = StatusReport(started_at=datetime.now(cfg.timezone))

    for name in names:
        runner = runners[name]
        output = _output(cfg, name)
        started_monotonic = time.monotonic()
        started_at = datetime.now(cfg.timezone)
        logger.info("=== %s ===", MODULE_LABELS[name])

        try:
            result = runner(cfg, logger)
            duration = time.monotonic() - started_monotonic
            outcome = ModuleOutcome(
                name=name,
                status="ok",
                message=result.message,
                output=result.output or output,
                count=result.count,
                duration_seconds=duration,
                started_at=started_at,
                finished_at=datetime.now(cfg.timezone),
            )
            logger.info(
                "Module %s terminé en %.1f s : %s", name, duration, result.message
            )
        except ModuleDisabled as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.warning("Module %s ignoré : %s", name, message)
            write_placeholder(cfg, output, name, message)
            outcome = ModuleOutcome(
                name=name,
                status="skipped",
                message=message,
                output=output,
                duration_seconds=duration,
                started_at=started_at,
                finished_at=datetime.now(cfg.timezone),
            )
        except AuthenticationError as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.error("Module %s : authentification impossible : %s", name, message)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            outcome = ModuleOutcome(
                name=name,
                status="error",
                message=message,
                output=output,
                duration_seconds=duration,
                started_at=started_at,
                finished_at=datetime.now(cfg.timezone),
            )
        except CampusSyncError as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.error("Module %s en erreur : %s", name, message)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            outcome = ModuleOutcome(
                name=name,
                status="error",
                message=message,
                output=output,
                duration_seconds=duration,
                started_at=started_at,
                finished_at=datetime.now(cfg.timezone),
            )
        except Exception as exc:  # unexpected; keep the other modules running
            duration = time.monotonic() - started_monotonic
            message = redact(f"Erreur inattendue : {exc}", cfg.secrets)
            logger.exception("Module %s : erreur inattendue", name)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            outcome = ModuleOutcome(
                name=name,
                status="error",
                message=message,
                output=output,
                duration_seconds=duration,
                started_at=started_at,
                finished_at=datetime.now(cfg.timezone),
            )

        report.add(outcome)

    report.finished_at = datetime.now(cfg.timezone)
    report.write(cfg)

    summary = " · ".join(
        f"{item.name}={item.status}" for item in report.outcomes
    )
    if report.has_errors:
        logger.error("Synchronisation terminée avec erreur(s) : %s", summary)
        return 1
    logger.info("Synchronisation terminée : %s", summary)
    return 0
