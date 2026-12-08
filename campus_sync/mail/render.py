"""Render important emails as a clean Markdown page."""

from __future__ import annotations

from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..config import AppConfig
from ..utils.dates import format_date_long_fr, format_deadline_fr, format_time_fr
from ..utils.text import md_escape, md_link
from .models import ImportantEmail

TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
}


def _safe_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _sort_key(item: ImportantEmail) -> tuple:
    # Priority block first, then nearest deadline, then most recent message.
    return (
        0 if item.is_priority else 1,
        item.deadline.when.timestamp() if item.deadline else float("inf"),
        -item.email.received_at.timestamp(),
        -item.score,
    )


def _render_item(item: ImportantEmail) -> list[str]:
    email = item.email
    subject = md_escape(email.subject)
    sender = md_escape(email.sender_name)
    if email.sender_email:
        sender = f"{sender} <{md_escape(email.sender_email)}>"
    unread = " · **non lu**" if email.is_unread else ""
    lines = [
        f"### {subject}",
        "",
        f"**De :** {sender}  ",
        f"**Reçu :** {format_date_long_fr(email.received_at)} à "
        f"{format_time_fr(email.received_at)}{unread}  ",
        f"**Catégorie :** {md_escape(item.category_label)}",
        "",
        f"- **Pourquoi :** {md_escape(item.why)}",
        f"- **Action :** {md_escape(item.action)}",
    ]
    if item.deadline:
        lines.append(f"- **Échéance :** {md_escape(format_deadline_fr(item.deadline))}")
    if item.excerpt:
        lines.append(f"- **Extrait :** _{md_escape(item.excerpt)}_")
    if email.links:
        rendered = [md_link("Ouvrir le lien", _safe_url(url)) for url in email.links[:3]]
        lines.append(f"- **Liens :** {' · '.join(rendered)}")
    lines.append("")
    return lines


def render_mail(
    important: list[ImportantEmail],
    *,
    cfg: AppConfig,
    analyzed_count: int,
    now: datetime,
) -> str:
    important = sorted(important, key=_sort_key)
    priority = [item for item in important if item.is_priority]
    watch = [item for item in important if not item.is_priority]

    lines = [
        "# Mails importants",
        "",
        f"> Mis à jour : **{format_date_long_fr(now)} à {format_time_fr(now)}** "
        f"({cfg.timezone_name})  ",
        f"> Fenêtre : **{cfg.mail.lookback_days} derniers jours** · dossier "
        f"`{cfg.mail.mailbox}` · **{analyzed_count}** mail(s) analysé(s) · "
        f"**{len(important)}** retenu(s)",
        "",
    ]

    if not important:
        lines.extend(
            [
                "## Aucun mail important détecté",
                "",
                "Les mails récents ne dépassent pas le seuil d'importance actuel.",
                "",
                "À vérifier si vous attendiez quelque chose :",
                "",
                f"- Le seuil `MAIL_IMPORTANCE_MIN_SCORE` est à **{cfg.mail.min_score:g}**.",
                f"- La fenêtre `IMAP_LOOKBACK_DAYS` est de **{cfg.mail.lookback_days}** jours.",
                "- `IMAP_UNREAD_ONLY` filtre éventuellement les mails déjà lus.",
                "- Proton Mail Bridge est lancé et le dossier `"
                f"{cfg.mail.mailbox}` contient bien les mails attendus.",
                "",
            ]
        )
    else:
        if priority:
            lines.extend(["## 🔴 À traiter en priorité", ""])
            for item in priority:
                lines.extend(_render_item(item))
        if watch:
            lines.extend(["## 🟡 À connaître", ""])
            for item in watch:
                lines.extend(_render_item(item))

    lines.extend(
        [
            "---",
            "",
            "## Rappels",
            "",
            "- Les mails sont lus en **lecture seule** (`BODY.PEEK[]`) : les marquer lus "
            "dans le résumé ne change pas leur statut dans Proton.",
            "- Classification locale par mots-clés, sans envoi du contenu à un service tiers.",
            "- Pour ajuster : `MAIL_IMPORTANCE_MIN_SCORE`, `MAIL_SENDER_HINTS`, "
            "`MAIL_REQUIRE_SENDER_HINT` dans `.env`.",
            f"- Données brutes conservées dans `data/raw/mail/` (ignoré par git), "
            "normalisées dans `data/normalized/mail/`.",
            "",
        ]
    )
    return "\n".join(lines)
