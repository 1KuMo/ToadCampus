"""Normalize email bodies and detect school-sender hints."""

from __future__ import annotations

from ..utils.html import extract_links, html_to_text
from ..utils.text import (
    clean_block,
    extract_urls,
    meaningful_excerpt,
    strip_email_noise,
)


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
