"""Normalize email bodies and detect school-sender hints."""

from __future__ import annotations

import re

from ..utils.html import extract_links, html_to_text
from ..utils.text import (
    clean_block,
    extract_urls,
    meaningful_excerpt,
    strip_accents,
    strip_email_noise,
)

PROTON_DOMAINS = ("proton.me", "protonmail.com", "protonmail.ch")
_PROTON_NOTICE_RE = re.compile(
    r"(?:get started|increase your storage|storage|stockage|mobile app|"
    r"application mobile|welcome to proton|bienvenue chez proton|onboarding|"
    r"proton (?:mail|drive|vpn|calendar|pass)|upgrade|mise à niveau|"
    r"newsletter|tips|conseils|support)",
    re.IGNORECASE,
)


def sender_domain(sender_email: str) -> str:
    address = (sender_email or "").strip().lower()
    if "@" not in address:
        return ""
    return address.rsplit("@", 1)[-1].strip(" .<>")


def is_proton_system_email(
    sender_email: str,
    sender_name: str = "",
    subject: str = "",
    body: str = "",
) -> bool:
    """True for mail sent by Proton itself, never by the school.

    The domain check is the reliable signal. The subject/name fallback covers
    Proton onboarding/storage notices that some setups forward or rewrite,
    while requiring an explicit Proton mention to avoid false positives.
    """
    domain = sender_domain(sender_email)
    if any(domain == item or domain.endswith(f".{item}") for item in PROTON_DOMAINS):
        return True

    haystack = strip_accents(f"{sender_name} {subject}").lower()
    if "proton" not in haystack:
        return False
    return bool(_PROTON_NOTICE_RE.search(haystack))


def choose_body(plain: str, html: str) -> tuple[str, str, list[str]]:
    """Return (cleaned_text, raw_html, links) for an email."""
    plain_clean = clean_block(plain)
    html_clean = html_to_text(html) if html else ""
    links = extract_links(html) if html else []

    if len(plain_clean) >= 40:
        body = plain_clean
    elif html_clean:
        body = html_clean
    else:
        body = plain_clean

    body = strip_email_noise(body)
    if not body:
        body = meaningful_excerpt(html_clean or plain_clean, 2000)
    if not links:
        links = extract_urls(body)
    return body, html, links


def sender_matches_hints(
    hints: list[str],
    *,
    sender_name: str,
    sender_email: str,
    subject: str,
    body: str,
) -> bool:
    if not hints:
        return False
    haystack = " ".join(
        [sender_name, sender_email, subject, body[:1500]]
    ).lower()
    return any(hint in haystack for hint in hints)
