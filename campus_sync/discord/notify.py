"""Build and deliver a compact Discord digest.

The digest is derived from the normalized JSON already written by the modules,
so delivery is cheap and never re-crawls. Unchanged digests are skipped unless
``DISCORD_NOTIFY_ON_UNCHANGED=true`` or ``force=True``.

Security: the webhook URL and bot token are never logged or included in the
message. Only course/assignment/mail metadata is sent.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..config import AppConfig
from ..errors import ExternalServiceError
from ..logging_setup import redact
from ..mail.normalize import is_proton_system_email
from ..schedule.agenda import (
    clean_location,
    day_heading,
    event_kind,
    event_room,
    event_teacher,
    parse_title,
    time_label,
)
from ..schedule.models import ScheduleEvent
from ..utils.dates import format_date_short_fr, format_time_fr
from ..utils.files import read_json, write_json
from ..utils.text import truncate

MAX_MESSAGE_CHARS = 1900

# The header date and the "Mis à jour à HH:MM" line change on every run. They
# are excluded from the hash so an unchanged digest is not re-sent every minute.
HASH_VOLATILE_RE = re.compile(
    r"^(?:📚 \*\*Campus Sync\*\* — .*|🛰️ \*\*SoWeSign\*\* — .*|_Mis à jour à .*_|<@!?\d+> .*)(?:\n|$)",
    re.MULTILINE,
)


def _load(path: Path) -> dict[str, Any]:
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed


def _is_proton_mail(raw: dict[str, Any]) -> bool:
    return is_proton_system_email(
        str(raw.get("sender_email") or ""),
        str(raw.get("sender_name") or ""),
        str(raw.get("subject") or ""),
    )


def _is_priority_mail(raw: dict[str, Any]) -> bool:
    """True for mail that deserves an immediate Discord ping.

    New normalized data carries an explicit ``priority`` flag. The fallback
    handles older ``latest.json`` files written before that field existed.
    """
    if raw.get("priority") is True:
        return True
    importance = raw.get("importance")
    if not isinstance(importance, dict):
        return False
    if importance.get("category") == "urgent":
        return True
    if importance.get("deadline"):
        return True
    try:
        return float(importance.get("score") or 0) >= 6
    except (TypeError, ValueError):
        return False


def _mail_key(raw: dict[str, Any]) -> str:
    """Stable identifier used to deduplicate critical-mail pings."""
    for key in ("message_id", "uid"):
        value = str(raw.get(key) or "").strip()
        if value:
            return value
    subject = str(raw.get("subject") or "")
    received = str(raw.get("received_at") or "")
    if not subject and not received:
        return ""
    digest = hashlib.sha256(f"{subject}\n{received}".encode("utf-8")).hexdigest()
    return f"fallback:{digest[:32]}"


def _mention_tag(value: str) -> str:
    """Return the numeric Discord user id, accepting ``123`` or ``<@123>``."""
    digits = re.sub(r"\D", "", value or "")
    return digits


def _allowed_mentions(text: str, mention_user_id: str = "") -> dict[str, Any]:
    """Allow only the configured user mention, never arbitrary IDs from mail."""
    tag = _mention_tag(mention_user_id)
    users: list[str] = []
    if tag and (f"<@{tag}>" in text or f"<@!{tag}>" in text):
        users.append(tag)
    payload: dict[str, Any] = {"parse": []}
    if users:
        payload["users"] = users
    return payload


def _status_line(report) -> str:
    if report is None or not getattr(report, "outcomes", None):
        return ""
    icons = {"ok": "✅", "skipped": "⏭️", "error": "❌"}
    parts = [
        f"{icons.get(item.status, '•')} {item.name}"
        for item in report.outcomes
    ]
    return " · ".join(parts)


def _event_from_raw(raw: dict[str, Any]) -> ScheduleEvent | None:
    start = _parse_iso(raw.get("start"))
    if start is None:
        return None
    return ScheduleEvent(
        uid=str(raw.get("uid") or ""),
        title=str(raw.get("title") or "Cours"),
        start=start,
        end=_parse_iso(raw.get("end")),
        all_day=bool(raw.get("all_day")),
        location=str(raw.get("location") or ""),
        room=str(raw.get("room") or ""),
        teacher=str(raw.get("teacher") or ""),
        notes=str(raw.get("notes") or ""),
        url=str(raw.get("url") or ""),
        cancelled=bool(raw.get("cancelled")),
    )


def _schedule_section(cfg: AppConfig, now: datetime) -> list[str]:
    data = _load(cfg.paths.schedule_normalized_dir / "latest.json")
    raw_events = data.get("events") or []
    if not isinstance(raw_events, list):
        return []

    today = now.date()
    tomorrow = today + timedelta(days=1)
    events: list[ScheduleEvent] = []
    for raw in raw_events:
        if not isinstance(raw, dict):
            continue
        event = _event_from_raw(raw)
        if event is not None and event.start.date() in (today, tomorrow):
            events.append(event)
    events.sort(key=lambda item: (item.start, item.title.lower()))

    lines: list[str] = []
    for day, label in ((today, "Aujourd'hui"), (tomorrow, "Demain")):
        day_events = [event for event in events if event.start.date() == day]
        if not day_events:
            continue
        lines.append(f"**{label} · {day_heading(day)}**")
        for event in day_events[:8]:
            parsed = parse_title(event.title, event.notes)
            course = parsed.course
            if event.cancelled:
                course = f"~~{course}~~"
            line = f"- `{time_label(event)}` **{course}**"
            teacher = event_teacher(event, parsed)
            if teacher:
                line += f" · _{teacher}_"
            room = event_room(event, max_parts=1)
            if room:
                line += f" · 📍 {room}"
            kind = event_kind(event.title, event.notes, parsed.kind)
            if kind and kind != "Cours":
                line += f" · _{kind}_"
            if event.cancelled:
                line += " · 🚫"
            lines.append(line)
        if len(day_events) > 8:
            lines.append(f"- _+{len(day_events) - 8} autre(s) cours_")
    return lines[:20]


def _homework_section(cfg: AppConfig, now: datetime) -> list[str]:
    data = _load(cfg.paths.boostcamp_normalized_dir / "latest.json")
    assignments = data.get("assignments") or []
    if not isinstance(assignments, list):
        return []
    horizon = now + timedelta(days=7)
    lines: list[str] = []
    for raw in assignments:
        if not isinstance(raw, dict):
            continue
        if raw.get("status") == "Remis":
            continue
        due = _parse_iso(raw.get("due"))
        if due is not None and due > horizon:
            continue
        # Do not resurrect assignments that have been overdue for over a week.
        if due is not None and due < now - timedelta(days=7):
            continue
        when = format_date_short_fr(due) if due else "sans date"
        if due is not None and due < now:
            when += " ⚠️"
        course = raw.get("course") or "Boostcamp"
        lines.append(f"{when} · {course} — {raw.get('title', 'Devoir')}")
    lines.sort()
    return lines[:10]


def _mail_section(cfg: AppConfig) -> list[str]:
    data = _load(cfg.paths.mail_normalized_dir / "latest.json")
    messages = data.get("messages") or []
    if not isinstance(messages, list):
        return []
    important = [
        raw
        for raw in messages
        if isinstance(raw, dict)
        and raw.get("important")
        and not _is_proton_mail(raw)
    ]
    important.sort(key=lambda raw: str(raw.get("received_at") or ""), reverse=True)
    lines: list[str] = []
    for raw in important[:5]:
        subject = str(raw.get("subject") or "(sans sujet)")
        if _is_priority_mail(raw):
            subject = f"🔴 {subject}"
        lines.append(subject)
    return lines


def _pending_priority_mail(cfg: AppConfig) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Critical school mail not yet used for a Discord ping."""
    data = _load(cfg.paths.mail_normalized_dir / "latest.json")
    messages = data.get("messages") or []
    if not isinstance(messages, list):
        return [], {}
    state = _load_state(cfg.paths.discord_mention_state_file)
    raw_notified = state.get("notified_ids") or []
    notified = {str(item) for item in raw_notified} if isinstance(raw_notified, list) else set()
    pending: list[dict[str, Any]] = []
    for raw in messages:
        if not isinstance(raw, dict):
            continue
        if not raw.get("important") or _is_proton_mail(raw):
            continue
        if not _is_priority_mail(raw):
            continue
        key = _mail_key(raw)
        if key and key not in notified:
            pending.append(raw)
    pending.sort(key=lambda raw: str(raw.get("received_at") or ""), reverse=True)
    return pending, state


def _sowebot_section(cfg: AppConfig) -> tuple[list[str], list[str]]:
    data = _load(cfg.paths.sowebot_normalized_dir / "latest.json")
    active = data.get("active") or []
    today = data.get("upcoming_today") or []
    active_lines = []
    for raw in active if isinstance(active, list) else []:
        if not isinstance(raw, dict):
            continue
        active_lines.append(
            f"{_sowebot_name(raw)} · "
            f"{_short_time(raw.get('window_open'))} → {_short_time(raw.get('window_close'))}"
        )
    today_lines = []
    for raw in today if isinstance(today, list) else []:
        if not isinstance(raw, dict):
            continue
        today_lines.append(
            f"{_short_time(raw.get('window_open'))} · {_sowebot_name(raw)}"
        )
    return active_lines[:5], today_lines[:5]


def _short_time(value: Any) -> str:
    parsed = _parse_iso(value)
    return format_time_fr(parsed) if parsed else "?"


def _sowebot_name(raw: dict[str, Any]) -> str:
    return parse_title(str(raw.get("name") or "Pointage")).course


def _window_label(raw: dict[str, Any]) -> str:
    return f"{_short_time(raw.get('window_open'))}–{_short_time(raw.get('window_close'))}"


def build_sowebot_alert(
    cfg: AppConfig,
    *,
    report=None,
    now: datetime | None = None,
) -> str:
    """Focused SoWeSign message for the dedicated channel.

    Returns an empty string when there is nothing useful to send, so the
    caller can stay silent instead of posting an empty status every minute.
    """
    now = now or datetime.now(cfg.timezone)
    data = _load(cfg.paths.sowebot_normalized_dir / "latest.json")
    active = data.get("active") or []
    today = data.get("upcoming_today") or []
    upcoming = data.get("upcoming") or []

    lines = [
        f"🛰️ **SoWeSign** — {format_date_short_fr(now)}",
        f"_Mis à jour à {format_time_fr(now)} ({cfg.timezone_name})_",
        "",
    ]
    has_content = False

    if isinstance(active, list) and active:
        lines.append("**🟢 Pointage ouvert maintenant**")
        for raw in active[:5]:
            if not isinstance(raw, dict):
                continue
            label = f"- `{_window_label(raw)}` · **{_sowebot_name(raw)}**"
            place = clean_location(str(raw.get("place") or ""), max_parts=1)
            if place:
                label += f" · 📍 {place}"
            lines.append(label)
        lines.append("")
        has_content = True
    elif isinstance(today, list) and today:
        lines.append("**📅 Pointage plus tard aujourd'hui**")
        for raw in today[:5]:
            if not isinstance(raw, dict):
                continue
            lines.append(f"- `{_window_label(raw)}` · **{_sowebot_name(raw)}**")
        lines.append("")
        has_content = True
    elif isinstance(upcoming, list) and upcoming:
        lines.append("**⏳ Prochains pointages**")
        for raw in upcoming[:5]:
            if not isinstance(raw, dict):
                continue
            start = _parse_iso(raw.get("start"))
            day = format_date_short_fr(start) if start else "?"
            lines.append(
                f"- {day} `{_window_label(raw)}` · **{_sowebot_name(raw)}**"
            )
        lines.append("")
        has_content = True

    if report is not None:
        problem = next(
            (
                item
                for item in getattr(report, "outcomes", [])
                if item.name == "sowebot" and item.status == "error"
            ),
            None,
        )
        if problem is not None:
            message = redact(problem.message, cfg.secrets)
            lines.extend(
                [
                    "**❌ Erreur SoWeSign**",
                    f"- {truncate(message, 300)}",
                    "",
                ]
            )
            has_content = True

    if not has_content:
        return ""

    lines.append("_Rappel : campus-sync ne signe jamais à ta place._")
    return redact("\n".join(lines).rstrip(), cfg.secrets)


def _post_bot_to(cfg: AppConfig, text: str, channel_id: str) -> None:
    import requests

    url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
    headers = {
        "Authorization": f"Bot {cfg.discord.bot_token}",
        "Content-Type": "application/json",
    }
    for chunk in chunk_message(text):
        response = requests.post(
            url,
            headers=headers,
            json={"content": chunk, "allowed_mentions": _allowed_mentions(chunk, cfg.discord.mention_user_id)},
            timeout=cfg.discord.timeout_seconds,
        )
        if response.status_code not in (200, 201):
            raise ExternalServiceError(
                f"Discord a refusé l'envoi dans le salon {channel_id} "
                f"(HTTP {response.status_code}). Vérifiez DISCORD_BOT_TOKEN, "
                "DISCORD_CHANNEL_ID et DISCORD_SOWEBOT_CHANNEL_ID."
            )


def deliver_sowebot_alert(
    cfg: AppConfig,
    logger,
    *,
    report=None,
    force: bool = False,
) -> str:
    """Send SoWeSign windows to its dedicated channel when a bot is configured.

    A webhook is bound to one channel by Discord: in that case the SoWeSign
    section of the main digest already covers it, and no second message is sent.
    """
    if not cfg.discord.enabled:
        return "non configuré"
    if not (cfg.discord.bot_token and cfg.discord.sowebot_channel_id):
        if cfg.discord.webhook_url:
            logger.debug(
                "SoWeSign : webhook fixe, le statut reste dans le digest principal"
            )
            return "webhook (canal fixe)"
        return "non configuré"

    text = build_sowebot_alert(cfg, report=report)
    if not text:
        logger.debug("SoWeSign : aucun pointage à signaler")
        return "rien à signaler"

    current_hash = digest_hash(text)
    state = _load_state(cfg.paths.discord_sowebot_state_file)
    if (
        not force
        and not cfg.discord.notify_on_unchanged
        and state.get("last_hash") == current_hash
    ):
        logger.info("Discord : alerte SoWeSign inchangée, envoi ignoré")
        return "inchangé"

    _post_bot_to(cfg, text, cfg.discord.sowebot_channel_id)

    now = datetime.now(cfg.timezone)
    write_json(
        cfg.paths.discord_sowebot_state_file,
        {
            "last_hash": current_hash,
            "last_sent_at": now.isoformat(),
            "channel_id": cfg.discord.sowebot_channel_id,
            "chunks": len(chunk_message(text)),
        },
    )
    logger.info(
        "Discord : alerte SoWeSign envoyée dans le salon %s",
        cfg.discord.sowebot_channel_id,
    )
    return "envoyé"


def build_digest(
    cfg: AppConfig,
    *,
    report=None,
    now: datetime | None = None,
    mention_user_id: str = "",
    mention_subjects: list[str] | None = None,
) -> str:
    now = now or datetime.now(cfg.timezone)
    lines = [
        f"📚 **Campus Sync** — {format_date_short_fr(now)}",
        f"_Mis à jour à {format_time_fr(now)} ({cfg.timezone_name})_",
        "",
    ]

    status = _status_line(report)
    if status:
        lines.extend([f"**Modules :** {status}", ""])

    tag = _mention_tag(mention_user_id)
    if tag and mention_subjects:
        subjects = [truncate(str(item), 90) for item in mention_subjects[:3]]
        extra = len(mention_subjects) - len(subjects)
        label = " · ".join(subjects)
        if extra > 0:
            label += f" · (+{extra})"
        lines.extend(
            [f"<@{tag}> 🔴 **Mail prioritaire — action requise** — {label}", ""]
        )

    sowebot_active, sowebot_today = _sowebot_section(cfg)
    if sowebot_active:
        lines.append("**🟢 Pointages ouverts**")
        lines.extend(f"- {item}" for item in sowebot_active)
        lines.append("")
    elif sowebot_today:
        lines.append("**📅 Pointages aujourd'hui**")
        lines.extend(f"- {item}" for item in sowebot_today)
        lines.append("")

    schedule = _schedule_section(cfg, now)
    if schedule:
        lines.append("**🗓️ Cours (aujourd'hui/demain)**")
        lines.extend(schedule)
        lines.append("")

    homework = _homework_section(cfg, now)
    if homework:
        lines.append("**📝 Devoirs à rendre**")
        lines.extend(f"- {item}" for item in homework)
        lines.append("")

    mail = _mail_section(cfg)
    if mail:
        lines.append("**✉️ Mails importants**")
        lines.extend(f"- {item}" for item in mail)
        lines.append("")

    if report is not None:
        problems = [item for item in getattr(report, "outcomes", []) if item.status == "error"]
        if problems:
            lines.append("**❌ Erreurs**")
            for item in problems:
                message = redact(item.message, cfg.secrets)
                lines.append(f"- {item.name}: {truncate(message, 300)}")
            lines.append("")

    if len(lines) <= 4:
        lines.append("_Aucun changement à signaler._")

    return redact("\n".join(lines).rstrip(), cfg.secrets)


def digest_hash(text: str) -> str:
    """Hash the stable part of a digest (timestamps and one-shot pings excluded)."""
    canonical = HASH_VOLATILE_RE.sub("", text)
    canonical = re.sub(r"\n{2,}", "\n", canonical).strip()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def chunk_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> list[str]:
    """Split a digest on line boundaries, staying under Discord's limit."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for line in text.split("\n"):
        line_size = len(line) + 1
        if size + line_size > limit and current:
            chunks.append("\n".join(current).rstrip())
            current = [line]
            size = line_size
        else:
            current.append(line)
            size += line_size
    if current:
        chunks.append("\n".join(current).rstrip())
    return chunks or [""]


def _post_webhook(cfg: AppConfig, text: str) -> None:
    import requests

    for chunk in chunk_message(text):
        response = requests.post(
            cfg.discord.webhook_url,
            json={"content": chunk, "allowed_mentions": _allowed_mentions(chunk, cfg.discord.mention_user_id)},
            timeout=cfg.discord.timeout_seconds,
        )
        if response.status_code not in (200, 204):
            raise ExternalServiceError(
                f"Discord a refusé le webhook (HTTP {response.status_code}). "
                "Vérifiez DISCORD_WEBHOOK_URL."
            )


def _post_bot(cfg: AppConfig, text: str) -> None:
    _post_bot_to(cfg, text, cfg.discord.channel_id)


def _load_state(path: Path) -> dict[str, Any]:
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def deliver_digest(
    cfg: AppConfig,
    logger,
    *,
    report=None,
    force: bool = False,
) -> str:
    if not cfg.discord.configured:
        logger.debug("Discord non configuré : livraison ignorée")
        return "non configuré"

    mention_tag = _mention_tag(cfg.discord.mention_user_id)
    pending: list[dict[str, Any]] = []
    mention_state: dict[str, Any] = {}
    if mention_tag:
        pending, mention_state = _pending_priority_mail(cfg)

    text = build_digest(
        cfg,
        report=report,
        mention_user_id=mention_tag if pending else "",
        mention_subjects=[str(raw.get("subject") or "(sans sujet)") for raw in pending],
    )
    current_hash = digest_hash(text)
    state = _load_state(cfg.paths.discord_state_file)

    # A newly detected critical email forces a send even when the rest of the
    # digest is unchanged, so the ping cannot be lost. Older critical emails
    # are already recorded in the mention state and never ping twice.
    if (
        not force
        and not pending
        and not cfg.discord.notify_on_unchanged
        and state.get("last_hash") == current_hash
    ):
        logger.info("Discord : digest inchangé, envoi ignoré")
        return "inchangé"

    if cfg.discord.webhook_url:
        _post_webhook(cfg, text)
    else:
        _post_bot(cfg, text)

    now = datetime.now(cfg.timezone)
    if pending:
        raw_notified = mention_state.get("notified_ids") or []
        notified = set(str(item) for item in raw_notified) if isinstance(raw_notified, list) else set()
        notified.update(key for key in (_mail_key(raw) for raw in pending) if key)
        # Keep the state file bounded without losing recent history.
        kept = sorted(notified)[-1000:]
        write_json(
            cfg.paths.discord_mention_state_file,
            {
                "notified_ids": kept,
                "last_ping_at": now.isoformat(),
                "count": len(kept),
            },
        )
        logger.info(
            "Discord : %s mail(s) prioritaire(s) signalé(s) avec mention", len(pending)
        )

    write_json(
        cfg.paths.discord_state_file,
        {
            "last_hash": current_hash,
            "last_sent_at": now.isoformat(),
            "chunks": len(chunk_message(text)),
        },
    )
    logger.info("Discord : digest envoyé")
    return "envoyé"
