"""HTML -> readable text helpers.

BeautifulSoup's stdlib parser is used so the project does not need a native
HTML parser dependency. The output is text only; raw HTML stays in data/raw/.
"""

from __future__ import annotations

import html as html_module
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .text import clean_block, dedupe

BLOCK_TAGS = ("p", "div", "section", "article", "header", "footer", "tr", "table")
DROP_TAGS = ("script", "style", "head", "noscript", "svg", "iframe", "form")
TRACKING_QUERY_RE = re.compile(
    r"([?&])(utm_[^=&]+|fbclid|gclid|mc_cid|mc_eid|ref)=[^&]*",
    re.IGNORECASE,
)


def html_to_text(value: str) -> str:
    """Convert an HTML fragment to clean, readable plain text."""
    if not value:
        return ""
    soup = BeautifulSoup(value, "html.parser")
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for tag in soup.find_all(BLOCK_TAGS):
        tag.append("\n")
    for li in soup.find_all("li"):
        li.insert(0, "- ")
        li.append("\n")
    text = soup.get_text("\n")
    return clean_block(html_module.unescape(text))


def maybe_html_to_text(value: str) -> str:
    """Convert only when the value looks like HTML."""
    if not value:
        return ""
    if re.search(r"<[a-zA-Z][^>]*>", value):
        return html_to_text(value)
    return clean_block(html_module.unescape(value))


def extract_links(value: str, base_url: str | None = None) -> list[str]:
    """Extract http(s) links, removing tracking parameters and duplicates."""
    if not value:
        return []
    soup = BeautifulSoup(value, "html.parser")
    links: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if href.lower().startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absolute = urljoin(base_url, href) if base_url else href
        absolute = TRACKING_QUERY_RE.sub(r"\1", absolute)
        absolute = absolute.rstrip("?&")
        if absolute.startswith(("http://", "https://")):
            links.append(absolute)
    return dedupe(links)


def clean_description(value: str, limit: int = 800) -> str:
    """Turn an HTML or text description into compact Markdown-safe text."""
    text = maybe_html_to_text(value)
    lines = []
    for raw_line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        lines.append(line)
    compact = "\n".join(lines).strip()
    if len(compact) > limit:
        compact = compact[: limit - 1].rstrip() + "…"
    return compact
