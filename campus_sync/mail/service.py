"""Mail module orchestration."""

from __future__ import annotations

from datetime import datetime

from ..config import AppConfig
from ..errors import ModuleDisabled
from ..results import ModuleRunResult
from ..utils.dates import format_date_long_fr, format_time_fr
from ..utils.files import atomic_write_bytes, atomic_write_text, ensure_dir, timestamp_slug, write_json
from .imap_client import ImapClient
from .importance import classify_email
from .models import ImportantEmail
from .normalize import is_proton_system_email, sender_matches_hints
from .render import render_mail


def run_mail(cfg: AppConfig, logger) -> ModuleRunResult:
    if not cfg.mail.configured:
        raise ModuleDisabled(
            "IMAP_USER / IMAP_PASSWORD ne sont pas renseignés dans .env. "
            "Lancez Proton Mail Bridge, activez IMAP, puis copiez le mot de passe "
            "Bridge dans IMAP_PASSWORD. Le module mails est ignoré pour l'instant."
        )

    now = datetime.now(cfg.timezone)
    client = ImapClient(cfg.mail, cfg.timezone, logger)
    emails = client.fetch()

    # Proton's own onboarding/storage notices are never school mail. Drop them
    # before scoring and before writing normalized data (and keep only a count,
    # not their subjects, in logs).
    fetched_count = len(emails)
    emails = [
        email
        for email in emails
        if not is_proton_system_email(
            email.sender_email,
            email.sender_name,
            email.subject,
            email.body_text,
        )
    ]
    proton_ignored = fetched_count - len(emails)
    if proton_ignored:
        logger.info("Mails : %s message(s) Proton ignoré(s)", proton_ignored)

    run_dir = ensure_dir(cfg.paths.mail_raw_dir / timestamp_slug(now))
    for email in emails:
        if email.raw_bytes:
            atomic_write_bytes(run_dir / f"{email.uid}.eml", email.raw_bytes)

    important: list[ImportantEmail] = []
    for email in emails:
        if cfg.mail.require_sender_hint and not sender_matches_hints(
            cfg.mail.sender_hints,
            sender_name=email.sender_name,
            sender_email=email.sender_email,
            subject=email.subject,
            body=email.body_text,
        ):
            continue
        classified = classify_email(email, cfg.mail, cfg.timezone, now=now)
        if classified:
            important.append(classified)
            logger.debug(
                "Mail retenu : score=%.1f catégorie=%s sujet=%r",
                classified.score,
                classified.category_key,
                email.subject,
            )

    markdown = render_mail(
        important,
        cfg=cfg,
        analyzed_count=len(emails),
        now=now,
    )
    atomic_write_text(cfg.paths.mails_output, markdown)

    payload = {
        "generated_at": now.isoformat(),
        "timezone": cfg.timezone_name,
        "mailbox": cfg.mail.mailbox,
        "lookback_days": cfg.mail.lookback_days,
        "unread_only": cfg.mail.unread_only,
        "fetched": fetched_count,
        "proton_ignored": proton_ignored,
        "analyzed": len(emails),
        "retained": len(important),
        "messages": [
            {
                "uid": email.uid,
                "message_id": email.message_id,
                "subject": email.subject,
                "sender_name": email.sender_name,
                "sender_email": email.sender_email,
                "received_at": email.received_at.isoformat(),
                "unread": email.is_unread,
                "important": any(item.email.uid == email.uid for item in important),
                "priority": any(
                    item.email.uid == email.uid and item.is_priority
                    for item in important
                ),
                "importance": next(
                    (
                        {
                            "score": item.score,
                            "category": item.category_key,
                            "why": item.why,
                            "action": item.action,
                            "deadline": item.deadline.when.isoformat() if item.deadline else None,
                        }
                        for item in important
                        if item.email.uid == email.uid
                    ),
                    None,
                ),
            }
            for email in emails
        ],
    }
    write_json(cfg.paths.mail_normalized_dir / "latest.json", payload)

    logger.info(
        "Mails : %s retenu(s) sur %s analysé(s) · généré à %s %s",
        len(important),
        len(emails),
        format_date_long_fr(now),
        format_time_fr(now),
    )
    return ModuleRunResult(
        count=len(important),
        message=f"{len(important)} mail(s) important(s) sur {len(emails)} analysé(s)",
        output=cfg.paths.mails_output,
    )
