"""Small, dependency-light text helpers used across modules."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Sequence

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ0-9])|\n+")
WS_RE = re.compile(r"[ \t\f\v]+")
MANY_NEWLINES_RE = re.compile(r"\n{3,}")

# Reply / forwarded separators. We cut reply history but preserve forwards.
REPLY_CUT_RE = re.compile(
    r"^\s*(?:"
    r"-{2,}\s*(?:original message|message d'origine|message transféré|forwarded message)\s*-{2,}"
    r"|on .+ wrote:\s*$"
    r"|le .+ a écrit\s*:\s*$"
    r"|_{10,}\s*$"
    r")",
    re.IGNORECASE,
)
SIGNATURE_RE = re.compile(r"^--\s*$")
HEADER_LINE_RE = re.compile(
    r"^\s*(?:from|de|sent|envoyé|to|à|cc|subject|objet|date)\s*:",
    re.IGNORECASE,
)
NOISE_LINE_RE = re.compile(
    r"(unsubscribe|désabonner|se désabonner|view in browser|voir dans le navigateur|"
    r"privacy policy|politique de confidentialité|manage preferences|gérer mes préférences)",
    re.IGNORECASE,
)


def clean_space(value: str | None) -> str:
    """Collapse horizontal whitespace and trim."""
    if not value:
        return ""
    return WS_RE.sub(" ", value.replace("\xa0", " ")).strip()


def clean_block(value: str | None) -> str:
    """Normalize a multi-line block while keeping paragraph breaks."""
    if not value:
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    lines = [clean_space(line) for line in text.split("\n")]
    text = "\n".join(lines)
    text = MANY_NEWLINES_RE.sub("\n\n", text)
    return text.strip()


def strip_accents(value: str) -> str:
    """Return a lowercase ASCII-ish version useful for keyword matching."""
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def normalize_key(value: str) -> str:
    """Normalize a title for deduplication."""
    value = strip_accents(value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def truncate(value: str, limit: int, suffix: str = "…") -> str:
    """Truncate on a word boundary where possible."""
    value = clean_space(value)
    if len(value) <= limit:
        return value
    cut = value[: max(0, limit - 1)].rstrip()
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + suffix


def dedupe(items: Iterable[str]) -> list[str]:
    """Dedupe strings while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


def split_sentences(value: str) -> list[str]:
    return [clean_space(part) for part in SENTENCE_SPLIT_RE.split(value) if clean_space(part)]


def first_sentence_with(value: str, keywords: Sequence[str], limit: int = 280) -> str:
    """Return the first sentence containing one of the keywords."""
    lowered_keywords = [keyword.lower() for keyword in keywords]
    for sentence in split_sentences(value):
        lowered = strip_accents(sentence)
        if any(strip_accents(keyword) in lowered for keyword in lowered_keywords):
            return truncate(sentence, limit)
    return ""


def strip_email_noise(value: str) -> str:
    """Remove quoted history, signatures and common footer noise.

    Forwarded message bodies are kept: only the transport header block is
    discarded.
    """
    if not value:
        return ""

    text = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    kept: list[str] = []
    skip_forward_headers = False
    signature_seen = False

    for line in lines:
        stripped = line.strip()

        if signature_seen:
            break
        if SIGNATURE_RE.match(stripped):
            signature_seen = True
            continue
        if REPLY_CUT_RE.match(stripped):
            break
        if stripped.startswith(">"):
            continue
        if NOISE_LINE_RE.search(stripped):
            continue

        if re.match(r"^-{2,}\s*(?:forwarded message|message transféré|message d'origine)\s*-{2,}$", stripped, re.I):
            skip_forward_headers = True
            continue
        if skip_forward_headers:
            if not stripped:
                skip_forward_headers = False
                continue
            if HEADER_LINE_RE.match(stripped):
                continue
            skip_forward_headers = False

        kept.append(line)

    return clean_block("\n".join(kept))


def meaningful_excerpt(value: str, limit: int = 320) -> str:
    """Pick readable body text, avoiding lines that are only URLs or dates."""
    for line in clean_block(value).split("\n"):
        candidate = clean_space(line)
        if len(candidate) < 30:
            continue
        without_urls = URL_RE.sub("", candidate).strip()
        if len(without_urls) < 30:
            continue
        return truncate(without_urls, limit)
    return truncate(clean_block(value), limit)


def md_escape(value: str) -> str:
    """Escape inline Markdown special characters for prose/cells."""
    value = clean_space(value)
    return re.sub(r"([\\`*_{}\[\]<>#|])", r"\\\1", value)


def md_cell(value: str) -> str:
    """Escape a value for a Markdown table cell."""
    return md_escape(value).replace("|", "\\|")


def md_link(label: str, url: str) -> str:
    """Build a safe Markdown link."""
    label = clean_space(label).replace("[", "(").replace("]", ")")
    url = url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    return f"[{label}]({url})"


def extract_urls(value: str) -> list[str]:
    urls = [url.rstrip(".,;:!?)") for url in URL_RE.findall(value or "")]
    return dedupe(urls)
