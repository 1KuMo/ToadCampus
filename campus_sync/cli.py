"""Command-line interface: sync.py <all|mail|schedule|boostcamp|sowebot|watch|notify|doctor>."""

from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

from . import __version__
from .config import load_config
from .errors import ConfigError
from .logging_setup import setup_logging
from .pipeline import ALL_MODULES, execute_modules, run_modules, run_watch


def _common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--debug", action="store_true", help="Journal détaillé (DEBUG)."
    )
    common.add_argument(
        "--root",
        metavar="DIR",
        help="Racine du projet (par défaut : dossier de sync.py).",
    )
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common_parser()
    parser = argparse.ArgumentParser(
        prog="sync.py",
        description=(
            "Synchronise mails, emploi du temps, devoirs Boostcamp et pointages "
            "SoWeSign, puis envoie un digest Discord."
        ),
        parents=[common],
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    all_parser = sub.add_parser(
        "all",
        parents=[common],
        help="Exécuter tous les modules puis envoyer le digest Discord.",
    )
    all_parser.add_argument(
        "--skip-sowebot",
        action="store_true",
        help="Ne pas rafraîchir SoWeSign (utilisé par le runner à deux cadences).",
    )
    sub.add_parser("mail", parents=[common], help="Mails Proton -> MAILS_IMPORTANTS.md.")
    sub.add_parser(
        "schedule", parents=[common], help="Flux iCal -> EMPLOI_DU_TEMPS.md."
    )
    sowebot = sub.add_parser(
        "sowebot", parents=[common], help="Fenêtres de pointage SoWeSign -> SOWEBOT_STATUS.md."
    )
    sowebot.add_argument(
        "--notify",
        action="store_true",
        help="Envoyer aussi l'alerte SoWeSign sur son salon Discord dédié.",
    )

    boost = sub.add_parser(
        "boostcamp", parents=[common], help="Crawler Boostcamp -> DEVOIRS.md."
    )
    boost.add_argument(
        "--login",
        action="store_true",
        help="Ouvrir Chromium visible et autoriser l'attente manuelle de la 2FA.",
    )
    boost.add_argument(
        "--headed",
        action="store_true",
        help="Afficher Chromium sans attendre la 2FA (diagnostic).",
    )

    watch = sub.add_parser(
        "watch",
        parents=[common],
        help="Rafraîchir tous les modules en continu (boucle locale).",
    )
    watch.add_argument(
        "--interval",
        type=int,
        metavar="SECONDS",
        help="Délai entre deux rafraîchissements (défaut : WATCH_INTERVAL_SECONDS).",
    )
    watch.add_argument(
        "--once",
        action="store_true",
        help="Exécuter un seul cycle puis quitter (utile pour tester).",
    )

    notify = sub.add_parser(
        "notify",
        parents=[common],
        help="Envoyer immédiatement le digest Discord depuis les données locales.",
    )
    notify.add_argument(
        "--dry-run",
        action="store_true",
        help="Afficher le digest sans l'envoyer.",
    )

    doctor = sub.add_parser(
        "doctor", parents=[common], help="Vérifier l'environnement sans lancer de sync."
    )
    doctor.add_argument(
        "--online",
        action="store_true",
        help="Inclure les tests réseau (IMAP + flux iCal) — expérimental.",
    )
    return parser


def _apply_cli_overrides(args) -> None:
    if getattr(args, "debug", False):
        os.environ["LOG_LEVEL"] = "DEBUG"
    if getattr(args, "root", None):
        os.environ["CAMPUS_SYNC_ROOT"] = str(Path(args.root).expanduser().resolve())
    if getattr(args, "login", False):
        # Must be set before load_config() reads .env (dotenv does not override
        # existing environment variables).
        os.environ["BOOSTCAMP_HEADLESS"] = "false"
        os.environ["BOOSTCAMP_INTERACTIVE"] = "true"
    elif getattr(args, "headed", False):
        os.environ["BOOSTCAMP_HEADLESS"] = "false"


def _check_env_permissions(path: Path) -> str:
    try:
        mode = path.stat().st_mode
    except OSError:
        return "illisible"
    if mode & (stat.S_IRGRP | stat.S_IROTH):
        return "lisible par le groupe/autres — exécutez `chmod 600 .env`"
    return "privé (600 recommandé)"


def run_doctor(cfg, logger, *, online: bool) -> int:
    checks: list[tuple[bool, str]] = []

    checks.append((sys.version_info >= (3, 10), f"Python {sys.version.split()[0]} >= 3.10"))
    env_file = cfg.root / ".env"
    checks.append((env_file.exists(), f"Fichier .env présent ({env_file})"))
    if env_file.exists():
        logger.info("Permissions .env : %s", _check_env_permissions(env_file))

    for module_name, configured, hint in (
        (
            "IMAP",
            cfg.mail.configured,
            "IMAP_USER / IMAP_PASSWORD manquants — module mails ignoré",
        ),
        ("iCal", cfg.schedule.configured, "ICAL_URL manquant — module emploi du temps ignoré"),
        (
            "Boostcamp credentials",
            cfg.boostcamp.has_credentials,
            "BOOSTCAMP_USER/PASSWORD vides — session persistante uniquement",
        ),
        (
            "SoWeSign (SoWeBot)",
            cfg.sowebot.configured,
            "SWS_KEY / REFRESH_TOKEN absents — module pointages ignoré",
        ),
        (
            "Discord",
            cfg.discord.configured,
            "DISCORD_WEBHOOK_URL ou DISCORD_BOT_TOKEN + DISCORD_CHANNEL_ID absents "
            "— digest ignoré ; DISCORD_SOWEBOT_CHANNEL_ID route les alertes SoWeSign "
            "quand un bot est configuré",
        ),
    ):
        checks.append((configured, f"{module_name} configuré" if configured else hint))

    try:
        import bs4  # noqa: F401
        import icalendar  # noqa: F401
        import recurring_ical_events  # noqa: F401
        import requests  # noqa: F401
        import dotenv  # noqa: F401

        checks.append((True, "Dépendances Python principales importables"))
    except ImportError as exc:
        checks.append((False, f"Dépendance manquante : {exc} (pip install -r requirements.txt)"))

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            executable = Path(playwright.chromium.executable_path)
            checks.append(
                (
                    executable.exists(),
                    f"Chromium Playwright : {executable}"
                    if executable.exists()
                    else "Chromium absent — `.venv/bin/playwright install chromium`",
                )
            )
    except Exception as exc:
        checks.append((False, f"Playwright indisponible : {exc}"))

    checks.append(
        (
            cfg.boostcamp.profile_dir.exists(),
            f"Profil navigateur : {cfg.boostcamp.profile_dir}",
        )
    )
    checks.append((cfg.paths.data_dir.exists(), f"Dossier données : {cfg.paths.data_dir}"))

    for output in (
        cfg.paths.mails_output,
        cfg.paths.schedule_output,
        cfg.paths.homework_output,
        cfg.paths.sowebot_status_output,
    ):
        logger.info(
            "%s %s",
            "OK " if output.exists() else "—  ",
            output.name,
        )

    if online:
        if cfg.mail.configured:
            from .mail.imap_client import ImapClient

            try:
                client = ImapClient(cfg.mail, cfg.timezone, logger)
                emails = client.fetch()
                checks.append((True, f"IMAP OK — {len(emails)} message(s) récupéré(s)"))
            except Exception as exc:
                checks.append((False, f"IMAP en échec : {exc}"))
        else:
            checks.append((False, "Test IMAP impossible : identifiants absents"))

        if cfg.schedule.configured:
            from .schedule.loader import fetch_ics

            try:
                data, _ = fetch_ics(
                    cfg.schedule.ical_url,
                    timeout=cfg.schedule.timeout_seconds,
                    raw_dir=cfg.paths.ical_raw_dir,
                    logger=logger,
                )
                checks.append((True, f"iCal OK — {len(data)} octets"))
            except Exception as exc:
                checks.append((False, f"iCal en échec : {exc}"))
        else:
            checks.append((False, "Test iCal impossible : ICAL_URL absent"))

        if cfg.sowebot.configured:
            from .sowebot.client import SowebotClient

            try:
                courses = SowebotClient(cfg.sowebot, logger).fetch_courses(
                    cfg.timezone
                )
                checks.append(
                    (True, f"SoWeSign OK — {len(courses)} occurrence(s) récupérée(s)")
                )
            except Exception as exc:
                checks.append((False, f"SoWeSign en échec : {exc}"))
        else:
            checks.append((False, "Test SoWeSign impossible : jetons absents"))

    logger.info("Diagnostic campus-sync")
    hard_failure = False
    for ok, message in checks:
        logger.info("%s %s", "✅" if ok else "⚠️ ", message)
        if not ok and ("Python" in message or "Dépendance manquante" in message):
            hard_failure = True

    logger.info(
        "Conseil : `chmod 600 .env`, puis `.venv/bin/python sync.py all` pour un premier run."
    )
    return 1 if hard_failure else 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _apply_cli_overrides(args)

    try:
        cfg = load_config(Path(args.root).expanduser() if getattr(args, "root", None) else None)
    except ConfigError as exc:
        print(f"Erreur de configuration : {exc}", file=sys.stderr)
        return 2

    logger = setup_logging(cfg.log_level, cfg.paths.log_file, cfg.secrets)
    if not (cfg.root / ".env").exists():
        logger.warning(
            "Aucun fichier .env dans %s. Copiez .env.example vers .env et "
            "renseignez les identifiants.",
            cfg.root,
        )

    try:
        if args.command == "doctor":
            return run_doctor(cfg, logger, online=args.online)

        if args.command == "notify":
            from .discord.notify import (
                build_digest,
                build_sowebot_alert,
                deliver_digest,
                deliver_sowebot_alert,
            )

            if args.dry_run:
                print(build_digest(cfg))
                if cfg.discord.sowebot_channel_configured:
                    alert = build_sowebot_alert(cfg)
                    if alert:
                        print("\n---\n")
                        print(alert)
                return 0
            if not cfg.discord.configured and not cfg.discord.sowebot_channel_configured:
                logger.error(
                    "Discord n'est pas configuré : renseignez DISCORD_WEBHOOK_URL, "
                    "ou DISCORD_BOT_TOKEN + DISCORD_CHANNEL_ID "
                    "(+ DISCORD_SOWEBOT_CHANNEL_ID pour les alertes SoWeSign)."
                )
                return 2
            if cfg.discord.configured:
                result = deliver_digest(cfg, logger, force=True)
                logger.info("Digest Discord : %s", result)
            if cfg.discord.sowebot_channel_configured:
                result = deliver_sowebot_alert(cfg, logger, force=True)
                logger.info("Alerte SoWeSign : %s", result)
            return 0

        if args.command == "watch":
            logger.info(
                "Mode watch : rafraîchissement continu. Arrêt automatique si une "
                "action manuelle (2FA / jetons) est requise."
            )
            return run_watch(
                cfg,
                logger,
                interval=args.interval,
                max_runs=1 if args.once else 0,
            )

        if args.command == "sowebot" and args.notify:
            from .discord.notify import deliver_sowebot_alert

            report = execute_modules(["sowebot"], cfg, logger)
            if cfg.discord.sowebot_channel_configured:
                try:
                    result = deliver_sowebot_alert(cfg, logger, report=report)
                    logger.info("Alerte SoWeSign : %s", result)
                except Exception as exc:
                    logger.error("Alerte SoWeSign impossible : %s", exc)
                    return 1
            return 1 if report.has_errors else 0

        names = {
            "all": list(ALL_MODULES),
            "mail": ["mail"],
            "schedule": ["schedule"],
            "boostcamp": ["boostcamp"],
            "sowebot": ["sowebot"],
        }[args.command]
        if args.command == "all" and args.skip_sowebot:
            names = [name for name in names if name != "sowebot"]
        if args.command == "boostcamp" and args.login:
            logger.info(
                "Mode --login : Chromium visible. Terminez la connexion/2FA dans "
                "la fenêtre ; le script attend puis lance le crawl."
            )
        # `all` also delivers the Discord digest; single-module runs stay local
        # so they can be used for debugging without spamming the channel.
        return run_modules(names, cfg, logger, deliver=args.command == "all")
    except KeyboardInterrupt:
        logger.warning("Interrompu par l'utilisateur")
        return 130
    except Exception as exc:
        logger.exception("Erreur fatale : %s", exc)
        return 2
