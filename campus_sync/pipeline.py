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
    "sowebot": "Pointages SoWeSign",
    "discord": "Digest Discord",
    "sowebot_discord": "Alerte SoWeSign",
}

# Order used by `sync.py all`, `sync.py watch` and the systemd units.
ALL_MODULES = ("mail", "schedule", "boostcamp", "sowebot")


def _runners() -> dict[str, Callable[[AppConfig, object], ModuleRunResult]]:
    from .boostcamp.service import run_boostcamp
    from .mail.service import run_mail
    from .schedule.service import run_schedule
    from .sowebot.service import run_sowebot

    return {
        "mail": run_mail,
        "schedule": run_schedule,
        "boostcamp": run_boostcamp,
        "sowebot": run_sowebot,
    }


def _output(cfg: AppConfig, name: str):
    return {
        "mail": cfg.paths.mails_output,
        "schedule": cfg.paths.schedule_output,
        "boostcamp": cfg.paths.homework_output,
        "sowebot": cfg.paths.sowebot_status_output,
    }[name]


def _record(
    report: StatusReport,
    cfg: AppConfig,
    *,
    name: str,
    status: str,
    message: str,
    output=None,
    count: int | None = None,
    duration: float = 0.0,
    started_at: datetime | None = None,
    fatal: bool = False,
) -> None:
    report.add(
        ModuleOutcome(
            name=name,
            status=status,
            message=message,
            output=output,
            count=count,
            duration_seconds=duration,
            started_at=started_at,
            finished_at=datetime.now(cfg.timezone),
            fatal=fatal,
        )
    )


def execute_modules(
    names: list[str],
    cfg: AppConfig,
    logger,
    *,
    deliver: bool = False,
    force_digest: bool = False,
) -> StatusReport:
    """Run modules, optionally deliver a Discord digest, and write status."""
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
            _record(
                report,
                cfg,
                name=name,
                status="ok",
                message=result.message,
                output=result.output or output,
                count=result.count,
                duration=duration,
                started_at=started_at,
            )
            logger.info(
                "Module %s terminé en %.1f s : %s", name, duration, result.message
            )
        except ModuleDisabled as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.warning("Module %s ignoré : %s", name, message)
            write_placeholder(cfg, output, name, message)
            _record(
                report,
                cfg,
                name=name,
                status="skipped",
                message=message,
                output=output,
                duration=duration,
                started_at=started_at,
            )
        except AuthenticationError as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.error("Module %s : authentification impossible : %s", name, message)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            _record(
                report,
                cfg,
                name=name,
                status="error",
                message=message,
                output=output,
                duration=duration,
                started_at=started_at,
                fatal=True,
            )
        except CampusSyncError as exc:
            duration = time.monotonic() - started_monotonic
            message = redact(str(exc), cfg.secrets)
            logger.error("Module %s en erreur : %s", name, message)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            _record(
                report,
                cfg,
                name=name,
                status="error",
                message=message,
                output=output,
                duration=duration,
                started_at=started_at,
                fatal=name == "mail" and getattr(cfg.mail, "required", False),
            )
        except Exception as exc:  # unexpected; keep the other modules running
            duration = time.monotonic() - started_monotonic
            message = redact(f"Erreur inattendue : {exc}", cfg.secrets)
            logger.exception("Module %s : erreur inattendue", name)
            if output.exists():
                message += " · le dernier fichier valide a été conservé"
            write_placeholder(cfg, output, name, message)
            _record(
                report,
                cfg,
                name=name,
                status="error",
                message=message,
                output=output,
                duration=duration,
                started_at=started_at,
            )

    if deliver and cfg.discord.configured:
        started_monotonic = time.monotonic()
        started_at = datetime.now(cfg.timezone)
        try:
            from .discord.notify import deliver_digest

            delivery = deliver_digest(cfg, logger, report=report, force=force_digest)
            _record(
                report,
                cfg,
                name="discord",
                status="ok",
                message=f"Digest Discord : {delivery}",
                duration=time.monotonic() - started_monotonic,
                started_at=started_at,
            )
        except Exception as exc:
            message = redact(f"Livraison Discord impossible : {exc}", cfg.secrets)
            logger.error("%s", message)
            _record(
                report,
                cfg,
                name="discord",
                status="error",
                message=message,
                duration=time.monotonic() - started_monotonic,
                started_at=started_at,
            )

    if deliver and cfg.discord.sowebot_channel_configured:
        started_monotonic = time.monotonic()
        started_at = datetime.now(cfg.timezone)
        try:
            from .discord.notify import deliver_sowebot_alert

            delivery = deliver_sowebot_alert(
                cfg, logger, report=report, force=force_digest
            )
            _record(
                report,
                cfg,
                name="sowebot_discord",
                status="ok",
                message=f"Alerte SoWeSign : {delivery}",
                duration=time.monotonic() - started_monotonic,
                started_at=started_at,
            )
        except Exception as exc:
            message = redact(f"Livraison de l'alerte SoWeSign impossible : {exc}", cfg.secrets)
            logger.error("%s", message)
            _record(
                report,
                cfg,
                name="sowebot_discord",
                status="error",
                message=message,
                duration=time.monotonic() - started_monotonic,
                started_at=started_at,
            )

    report.finished_at = datetime.now(cfg.timezone)
    report.write(cfg)
    return report


def run_modules(
    names: list[str],
    cfg: AppConfig,
    logger,
    *,
    deliver: bool = False,
    force_digest: bool = False,
) -> int:
    report = execute_modules(
        names, cfg, logger, deliver=deliver, force_digest=force_digest
    )
    summary = " · ".join(f"{item.name}={item.status}" for item in report.outcomes)
    if report.has_errors:
        logger.error("Synchronisation terminée avec erreur(s) : %s", summary)
        return 1
    logger.info("Synchronisation terminée : %s", summary)
    return 0


def run_watch(
    cfg: AppConfig,
    logger,
    *,
    interval: int | None = None,
    max_runs: int = 0,
) -> int:
    """Refresh all modules continuously.

    A manual session renewal (Boostcamp 2FA, expired SoWeSign token) is fatal:
    the loop stops with a loud message instead of retrying forever or hanging.
    """
    pause = interval if interval is not None else cfg.watch.interval_seconds
    runs = 0
    while True:
        report = execute_modules(list(ALL_MODULES), cfg, logger, deliver=True)
        runs += 1

        fatal = [item for item in report.outcomes if item.fatal]
        if fatal:
            for item in fatal:
                logger.error(
                    "Rafraîchissement interrompu : action manuelle requise pour %s — %s",
                    item.label,
                    item.message,
                )
            return 2

        if max_runs and runs >= max_runs:
            return 0
        logger.info("Prochain rafraîchissement dans %s s", pause)
        time.sleep(max(1, pause))
