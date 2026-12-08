"""IMAP retrieval for Proton Mail Bridge.

Uses BODY.PEEK[] and a read-only mailbox selection so fetching does not mark
messages as read. Raw MIME bytes are returned for storage under data/raw/.
"""

from __future__ import annotations

import imaplib
import re
import ssl
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from zoneinfo import ZoneInfo

from ..config import MailConfig
from ..errors import ExternalServiceError
from .models import FetchedEmail
from .normalize import choose_body

FLAGS_RE = re.compile(r"FLAGS \(([^)]*)\)", re.IGNORECASE)


def _imap_date(moment: datetime) -> str:
    # IMAP requires English month abbreviations regardless of system locale.
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{moment.day:02d}-{months[moment.month - 1]}-{moment.year}"


def _ssl_context(verify: bool) -> ssl.SSLContext:
    if verify:
        return ssl.create_default_context()
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class ImapClient:
    def __init__(self, config: MailConfig, timezone: ZoneInfo, logger) -> None:
        self.config = config
        self.timezone = timezone
        self.logger = logger
        self._connection: imaplib.IMAP4 | None = None

    def _connect(self) -> imaplib.IMAP4:
        cfg = self.config
        context = _ssl_context(cfg.tls_verify)
        try:
            if cfg.ssl_mode == "ssl":
                connection = imaplib.IMAP4_SSL(
                    cfg.host, cfg.port, ssl_context=context, timeout=cfg.timeout_seconds
                )
            else:
                connection = imaplib.IMAP4(
                    cfg.host, cfg.port, timeout=cfg.timeout_seconds
                )
                if cfg.ssl_mode == "starttls":
                    connection.starttls(ssl_context=context)
            connection.login(cfg.user, cfg.password)
        except (imaplib.IMAP4.error, OSError, ssl.SSLError) as exc:
            hint = (
                "Vérifiez que Proton Mail Bridge est lancé, que IMAP est activé, "
                "et que IMAP_USER / IMAP_PASSWORD utilisent le mot de passe Bridge "
                "(pas le mot de passe Proton)."
            )
            raise ExternalServiceError(f"Connexion IMAP impossible : {exc}. {hint}") from exc
        self._connection = connection
        return connection

    def _select(self, connection: imaplib.IMAP4) -> None:
        try:
            status, data = connection.select(self.config.mailbox, readonly=True)
        except imaplib.IMAP4.error as exc:
            raise ExternalServiceError(
                f"Dossier IMAP {self.config.mailbox!r} inaccessible : {exc}"
            ) from exc
        if status != "OK":
            raise ExternalServiceError(
                f"Dossier IMAP {self.config.mailbox!r} inaccessible "
                f"({status}: {data!r}). Vérifiez IMAP_MAILBOX dans .env."
            )

    def fetch(self) -> list[FetchedEmail]:
        cfg = self.config
        connection = self._connect()
        try:
            self._select(connection)
            since = datetime.now(self.timezone) - timedelta(days=cfg.lookback_days)
            criteria = ["SINCE", _imap_date(since)]
            if cfg.unread_only:
                criteria.append("UNSEEN")

            status, data = connection.uid("search", None, *criteria)
            if status != "OK":
                raise ExternalServiceError(f"Recherche IMAP refusée ({status}: {data!r})")

            raw_uids = data[0].split() if data and data[0] else []
            uids = sorted({item.decode("ascii", errors="ignore") for item in raw_uids}, key=int)
            uids = uids[-cfg.max_messages :]
            self.logger.info(
                "IMAP : %s message(s) dans la fenêtre de %s jour(s), %s récupéré(s)",
                len(raw_uids),
                cfg.lookback_days,
                len(uids),
            )

            messages: list[FetchedEmail] = []
            for uid in uids:
                try:
                    message = self._fetch_one(connection, uid)
                except Exception as exc:  # one bad message should not kill the batch
                    self.logger.warning("Message IMAP uid=%s ignoré : %s", uid, exc)
                    continue
                if message:
                    messages.append(message)
            return messages
        finally:
            try:
                connection.logout()
            except Exception:
                pass

    def _fetch_one(self, connection: imaplib.IMAP4, uid: str) -> FetchedEmail | None:
        status, parts = connection.uid("fetch", uid, "(FLAGS BODY.PEEK[])")
        if status != "OK" or not parts:
            raise ExternalServiceError(f"FETCH uid={uid} a échoué ({status})")

        raw_bytes = b""
        meta = ""
        for part in parts:
            if isinstance(part, tuple):
                meta_part, body = part
                meta += meta_part.decode("latin-1", errors="ignore")
                if body and len(body) > len(raw_bytes):
                    raw_bytes = body
            elif isinstance(part, bytes):
                meta += part.decode("latin-1", errors="ignore")

        if not raw_bytes:
            raise ExternalServiceError(f"Corps MIME vide pour uid={uid}")

        flags_match = FLAGS_RE.search(meta)
        flags = flags_match.group(1) if flags_match else ""
        is_unread = "\\Seen" not in flags

        parsed = BytesParser(policy=policy.default).parsebytes(raw_bytes)
        sender_name, sender_email = parseaddr(str(parsed.get("From", "")))
        subject = str(parsed.get("Subject", "")).strip() or "(sans objet)"
        recipients = str(parsed.get("To", "")).strip()
        message_id = str(parsed.get("Message-ID", "")).strip() or f"uid-{uid}"

        plain_parts: list[str] = []
        html_parts: list[str] = []
        for part in parsed.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if part.get_content_disposition() == "attachment":
                continue
            content_type = part.get_content_type()
            if content_type not in {"text/plain", "text/html"}:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if content_type == "text/plain":
                plain_parts.append(decoded)
            else:
                html_parts.append(decoded)

        body_text, raw_html, links = choose_body(
            "\n\n".join(plain_parts), "\n\n".join(html_parts)
        )

        received_at = datetime.now(self.timezone)
        date_header = str(parsed.get("Date", "")).strip()
        if date_header:
            try:
                parsed_date = parsedate_to_datetime(date_header)
                if parsed_date.tzinfo is None:
                    parsed_date = parsed_date.replace(tzinfo=self.timezone)
                received_at = parsed_date.astimezone(self.timezone)
            except (TypeError, ValueError):
                pass

        if not sender_name:
            sender_name = sender_email or "Expéditeur inconnu"

        return FetchedEmail(
            uid=uid,
            message_id=message_id,
            subject=subject,
            sender_name=sender_name,
            sender_email=sender_email,
            recipients=recipients,
            received_at=received_at,
            body_text=body_text,
            raw_html=raw_html,
            links=links,
            is_unread=is_unread,
            raw_bytes=raw_bytes,
        )
