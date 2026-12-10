"""Resilient, multi-strategy Boostcamp activity extraction.

Moodle themes and Omnes customisations change the DOM. Instead of depending on
one brittle selector, every extraction uses:
  1. configured selectors (config/selectors.json, then selectors.local.json),
  2. `<time datetime>` attributes when available,
  3. text around deadline/status labels,
  4. direct `/mod/assign/view.php` links as a final fallback.

Raw HTML snapshots should be captured by the crawler whenever a page looks
wrong, so selectors can be adjusted without guessing.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from ..utils.dates import find_deadline, parse_iso_datetime
from ..utils.html import clean_description
from ..utils.text import (
    clean_block,
    clean_space,
    meaningful_excerpt,
    normalize_key,
    split_sentences,
    strip_accents,
    truncate,
)
from .models import Assignment, Course, ProseDeadline, normalize_status

DUE_LABEL_RE = re.compile(
    r"(échéance|echeance|date limite|deadline|due date|due|remise|remettre|"
    r"à rendre|a rendre|rendre|soumettre|submission|fermeture|clôture|cloture|"
    r"date de fin|jusqu'au)",
    re.IGNORECASE,
)
STATUS_NOISE_RE = re.compile(
    r"^(remis|rendu|submitted|non remis|not submitted|en retard|overdue|"
    r"à faire|a faire|brouillon|draft|en attente|pending)\b",
    re.IGNORECASE,
)
GENERIC_TITLES = {
    "devoir", "devoirs", "assignment", "assignments", "activité", "activite",
    "activités", "activites", "voir", "ouvrir", "accéder", "acceder", "plus",
    "détails", "details", "cours", "course",
}

# Weekly blocks such as "W48", "S48", "Semaine 48" or "Week 48".
WEEK_LABEL_RE = re.compile(
    r"\b(?:W|S|semaine|semaines|week|weeks)\s*[-_: ]?\s*0?(\d{1,2})\b",
    re.IGNORECASE,
)
# "chaque dimanche", "tous les lundis", "every Sunday".
WEEKLY_DAY_RE = re.compile(
    r"\b(?:chaque|tous les|toutes les|every|each)\s+"
    r"(?:(?:semaines?|weeks?)\s*,?\s*(?:le|on)?\s+)?"
    r"(lundis?|mardis?|mercredis?|jeudis?|vendredis?|samedis?|dimanches?|"
    r"mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\b",
    re.IGNORECASE,
)
# "le vendredi de chaque semaine", "on Friday of each week".
WEEKLY_DAY_ALT_RE = re.compile(
    r"\b(?:le|on)?\s*"
    r"(lundis?|mardis?|mercredis?|jeudis?|vendredis?|samedis?|dimanches?|"
    r"mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?)\s+"
    r"(?:de chaque|of each|chaque|every|each)\s+(?:semaines?|weeks?)\b",
    re.IGNORECASE,
)
# "chaque semaine", "de chaque semaine", "respective week", "concernée".
PER_WEEK_RE = re.compile(
    r"\b(?:chaque|toutes? les?|every|each)\s+(?:semaines?|weeks?)\b"
    r"|\b(?:de|of)\s+(?:chaque|each)\s+(?:semaines?|weeks?)\b"
    r"|\b(?:respective|respectif|concernee?|correspondante?)\b",
    re.IGNORECASE,
)
# 23h55, 23:55, 9h (minutes optional).
PROSE_TIME_RE = re.compile(r"\b(\d{1,2})\s*(?:h|:)\s*(\d{2})?\b", re.IGNORECASE)

_WEEKDAY_INDEX = {
    "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
    "vendredi": 4, "samedi": 5, "dimanche": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def detect_week_label(value: str) -> str:
    """Return a normalized ``W48`` label found in a heading or URL text."""
    for match in WEEK_LABEL_RE.finditer(value or ""):
        number = int(match.group(1))
        if 1 <= number <= 53:
            return f"W{number:02d}"
    return ""


def _sentence_for(text: str, token: str) -> str:
    needle = strip_accents(token)
    for sentence in split_sentences(text):
        if needle and needle in strip_accents(sentence):
            return truncate(sentence, 320)
    return truncate(text, 320)


def _prose_time(sentence: str) -> tuple[int, int] | None:
    for match in PROSE_TIME_RE.finditer(sentence):
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    return None


def extract_prose_deadline(
    text: str,
    timezone: ZoneInfo,
    *,
    now: datetime | None = None,
) -> ProseDeadline | None:
    """Detect a deadline written as a recurring rule or a prose sentence.

    Handles wording such as "chaque dimanche à 23h55 de chaque semaine
    concernée" and returns the next concrete occurrence together with the
    original rule and an evidence sentence. Structured dates are left to
    :func:`extract_due`; this only needs to run when the DOM has no usable
    ``<time>`` element.
    """
    clean = clean_block(text)
    if not clean:
        return None
    moment = (now or datetime.now(timezone)).astimezone(timezone)

    weekday_match = WEEKLY_DAY_RE.search(clean) or WEEKLY_DAY_ALT_RE.search(clean)
    per_week = PER_WEEK_RE.search(clean)
    if weekday_match:
        token = strip_accents(weekday_match.group(1)).rstrip("s")
        weekday = _WEEKDAY_INDEX.get(token)
        if weekday is not None:
            rule_sentence = _sentence_for(clean, weekday_match.group(0))
            time_parts = _prose_time(rule_sentence) or _prose_time(clean)
            hour, minute = time_parts or (23, 55)
            when = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
            when += timedelta(days=(weekday - when.weekday()) % 7)
            if when < moment:
                when += timedelta(days=7)
            confidence = "moyenne" if (per_week or time_parts) else "faible"
            return ProseDeadline(
                due=when,
                rule=rule_sentence or weekday_match.group(0),
                evidence=rule_sentence or clean,
                confidence=confidence,
            )

    if per_week:
        time_parts = _prose_time(clean)
        if time_parts:
            hour, minute = time_parts
            # No weekday given: assume the end of the current week (Sunday) so
            # the reminder is still concrete, but flag the lower confidence.
            when = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
            when += timedelta(days=(6 - when.weekday()) % 7)
            if when < moment:
                when += timedelta(days=7)
            rule_sentence = _sentence_for(clean, per_week.group(0))
            return ProseDeadline(
                due=when,
                rule=rule_sentence or per_week.group(0),
                evidence=rule_sentence or clean,
                confidence="faible",
            )

    if DUE_LABEL_RE.search(clean):
        candidate = find_deadline(clean, timezone, now=moment)
        if candidate:
            sentence = _sentence_for(clean, candidate.raw)
            return ProseDeadline(
                due=candidate.when,
                rule=candidate.raw,
                evidence=sentence or candidate.raw,
                confidence="moyenne",
            )
    return None


def apply_prose_deadline(
    assignment: Assignment,
    text: str,
    timezone: ZoneInfo,
    *,
    now: datetime | None = None,
) -> Assignment:
    """Fill missing due/rule/evidence fields from prose around a drop box."""
    prose = extract_prose_deadline(text, timezone, now=now)
    if prose is None:
        return assignment
    if not assignment.due and prose.due:
        assignment.due = prose.due
        assignment.due_has_time = True
        assignment.due_text = prose.rule
        assignment.confidence = prose.confidence
    if prose.rule and not assignment.deadline_rule:
        assignment.deadline_rule = prose.rule
    if prose.evidence and not assignment.evidence:
        assignment.evidence = prose.evidence
    return assignment


def _text(locator, limit: int = 5000, timeout: int = 2000) -> str:
    try:
        value = locator.inner_text(timeout=timeout)
    except Exception:
        try:
            value = locator.text_content(timeout=timeout) or ""
        except Exception:
            return ""
    return truncate(clean_block(value).replace("\n", " "), limit)


def _first_locator(container, selectors: list[str], *, visible_only: bool = True):
    for selector in selectors:
        try:
            locator = container.locator(selector)
            count = min(locator.count(), 4)
            for index in range(count):
                element = locator.nth(index)
                try:
                    if not visible_only or element.is_visible():
                        return element
                except Exception:
                    continue
        except Exception:
            continue
    return None


def _attr(locator, name: str) -> str:
    try:
        return (locator.get_attribute(name) or "").strip()
    except Exception:
        return ""


def normalize_title(value: str) -> str:
    text = clean_space(value)
    text = re.sub(
        r"^(?:devoir|devoirs|assignment|activité|activite|tâche|tache|task)"
        r"\s*[:\-–]\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\s+(?:remis|rendu|submitted|non remis|not submitted|en retard|overdue)"
        r"\s*$",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\s+", " ", text).strip(" -–•\t")
    return truncate(text, 180)


def _resolve_url(base_url: str, href: str) -> str:
    if not href:
        return ""
    return urljoin(base_url, href).split("#")[0]


def _title_from(
    element,
    selectors: dict[str, Any],
    text: str,
) -> str:
    title = ""
    for selector in selectors.get("assignment_title", []):
        found = _first_locator(element, [selector])
        if found is not None:
            candidate = normalize_title(_text(found, 240))
            if candidate and strip_accents(candidate) not in GENERIC_TITLES:
                title = candidate
                break
    if not title:
        for line in clean_block(text).split("\n"):
            candidate = normalize_title(line)
            if candidate and strip_accents(candidate) not in GENERIC_TITLES:
                title = candidate
                break
    return title


def _link_from(element, selectors: dict[str, Any], base_url: str) -> str:
    candidates: list[str] = []
    for selector in selectors.get("assignment_link", []):
        try:
            locator = element.locator(selector)
            for index in range(min(locator.count(), 4)):
                href = _attr(locator.nth(index), "href")
                if href:
                    candidates.append(_resolve_url(base_url, href))
        except Exception:
            continue
    for direct in (
        _attr(element, "href"),
        _attr(element, "data-href"),
    ):
        if direct:
            candidates.append(_resolve_url(base_url, direct))
    if not candidates:
        try:
            nested = element.locator("a[href]").first
            href = _attr(nested, "href")
            if href:
                candidates.append(_resolve_url(base_url, href))
        except Exception:
            pass
    if not candidates:
        return ""
    for candidate in candidates:
        if "/mod/assign/" in candidate:
            return candidate
    return candidates[0]


def _has_time_component(value: str) -> bool:
    return bool(re.search(r"[T ]\d{1,2}:\d{2}", value)) or "T" in value


def _due_from_value(value: str, timezone: ZoneInfo) -> tuple[datetime, bool, str] | None:
    text = clean_space(value)
    if not text:
        return None
    parsed = parse_iso_datetime(text, timezone)
    if parsed:
        has_time = _has_time_component(text)
        if not has_time:
            parsed = parsed.replace(hour=23, minute=59)
        return parsed, has_time, text
    candidate = find_deadline(text, timezone)
    if candidate:
        return candidate.when, candidate.has_time, candidate.raw
    return None


def extract_due(
    element,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
) -> tuple[datetime | None, bool, str]:
    """Return (due datetime, has_time, raw text/attribute)."""
    # 1. Label rows first: Moodle often shows both "Ouvert" and "Remise" dates.
    # Reading the label prevents selecting the opening date as the deadline.
    for selector in selectors.get("due_label_rows", []):
        try:
            rows = element.locator(selector)
            for index in range(min(rows.count(), 40)):
                row = rows.nth(index)
                text = _text(row, 800)
                if not text or not DUE_LABEL_RE.search(text):
                    continue
                # A label row may contain both dates; take the one nearest a
                # deadline word, not blindly the first <time>. Then recover the
                # time-of-day from the matching <time datetime="...">.
                text_result = _due_from_value(text, timezone)
                times = row.locator("time[datetime]")
                time_results = []
                for time_index in range(min(times.count(), 6)):
                    value = _attr(times.nth(time_index), "datetime")
                    parsed = _due_from_value(value, timezone) if value else None
                    if parsed:
                        time_results.append(parsed)
                if text_result:
                    for parsed in time_results:
                        if parsed[0].date() == text_result[0].date():
                            return parsed
                    return text_result
                if time_results:
                    # Opening date is normally first, deadline last.
                    return time_results[-1]
        except Exception:
            continue

    # 2. Explicit configured due blocks.
    for selector in selectors.get("assignment_due", []):
        try:
            locator = element.locator(selector)
            count = min(locator.count(), 4)
            for index in range(count):
                candidate = locator.nth(index)
                for attribute in ("datetime", "data-datetime", "data-timestamp"):
                    value = _attr(candidate, attribute)
                    if value:
                        result = _due_from_value(value, timezone)
                        if result:
                            return result
                text = _text(candidate, 800)
                if text:
                    result = _due_from_value(text, timezone)
                    if result:
                        return result
        except Exception:
            continue

    # 3. Any time[datetime] inside the row.
    try:
        times = element.locator("time[datetime]")
        for index in range(min(times.count(), 4)):
            value = _attr(times.nth(index), "datetime")
            if value:
                result = _due_from_value(value, timezone)
                if result:
                    return result
    except Exception:
        pass

    # 4. Full row text, but only when it actually mentions a deadline label.
    full_text = _text(element, 3000)
    if full_text and DUE_LABEL_RE.search(full_text):
        candidate = find_deadline(full_text, timezone)
        if candidate:
            return candidate.when, candidate.has_time, candidate.raw
    return None, False, ""


def _status_from(element, selectors: dict[str, Any], text: str) -> str:
    classes = _attr(element, "class").lower()
    if "notsubmitted" in classes or "not-submitted" in classes:
        return "À faire"
    if "submitted" in classes:
        return "Remis"

    for selector in selectors.get("assignment_status", []):
        found = _first_locator(element, [selector], visible_only=False)
        if found is not None:
            status = normalize_status(_text(found, 200))
            if status != "Inconnu":
                return status
    return normalize_status(text)


def _clean_instructions(value: str, title: str, limit: int = 700) -> str:
    lines: list[str] = []
    normalized_title = normalize_key(title)
    for raw_line in clean_block(value).split("\n"):
        line = clean_space(raw_line)
        if not line:
            continue
        if DUE_LABEL_RE.search(line):
            continue
        if STATUS_NOISE_RE.search(line):
            continue
        if normalize_key(line) == normalized_title:
            continue
        if line.lower() in {
            "ajouter un devoir", "remettre le devoir", "modifier", "supprimer",
            "retour", "accueil", "voir", "détails", "details", "ouvrir",
        }:
            continue
        lines.append(line)
    return truncate(" ".join(lines), limit)


def _instructions_from(element, selectors: dict[str, Any], text: str, title: str) -> str:
    for selector in selectors.get("assignment_description", []):
        found = _first_locator(element, [selector], visible_only=False)
        if found is None:
            continue
        candidate = clean_description(_text(found, 1500), limit=700)
        if len(candidate) >= 20:
            cleaned = _clean_instructions(candidate, title)
            if cleaned:
                return cleaned
    return _clean_instructions(text, title)


def _looks_like_assignment(url: str, text: str, title: str) -> bool:
    if "/mod/assign/" in url:
        return True
    haystack = strip_accents(f"{title} {text[:1200]}")
    keywords = (
        "devoir", "assignment", "a rendre", "rendre", "remise", "remettre",
        "echeance", "deadline", "due", "soumettre", "submission", "tache",
        "task", "evaluer", "evaluation",
    )
    return any(keyword in haystack for keyword in keywords)


def _closest_container(anchor):
    for xpath in (
        "xpath=ancestor::li[contains(@class,'activity')][1]",
        "xpath=ancestor::li[1]",
        "xpath=ancestor::tr[1]",
        "xpath=ancestor::div[contains(@class,'activity')][1]",
        "xpath=ancestor::div[contains(@class,'assign')][1]",
        "xpath=ancestor::article[1]",
    ):
        try:
            found = anchor.locator(xpath)
            if found.count() > 0:
                return found.first
        except Exception:
            continue
    try:
        return anchor.locator("xpath=..")
    except Exception:
        return anchor


def _add_candidate(candidates: dict[str, Assignment], assignment: Assignment) -> None:
    if not assignment.title and not assignment.url:
        return
    key = assignment.key
    existing = candidates.get(key)
    if existing is None:
        candidates[key] = assignment
        return
    if not existing.url and assignment.url:
        existing.url = assignment.url
    if not existing.due and assignment.due:
        existing.due = assignment.due
        existing.due_has_time = assignment.due_has_time
        existing.due_text = assignment.due_text
    if existing.status == "Inconnu" and assignment.status != "Inconnu":
        existing.status = assignment.status
    if len(assignment.instructions) > len(existing.instructions):
        existing.instructions = assignment.instructions
    if assignment.section and not existing.section:
        existing.section = assignment.section
    if assignment.week and not existing.week:
        existing.week = assignment.week
    if assignment.deadline_rule and not existing.deadline_rule:
        existing.deadline_rule = assignment.deadline_rule
    if assignment.evidence and not existing.evidence:
        existing.evidence = assignment.evidence
    if existing.confidence == "faible" and assignment.confidence != "faible":
        existing.confidence = assignment.confidence


def _is_recurring_rule(prose: ProseDeadline | None) -> bool:
    if prose is None:
        return False
    return bool(WEEKLY_DAY_RE.search(prose.rule) or PER_WEEK_RE.search(prose.rule))


def _build_assignment(
    *,
    title: str,
    course: Course,
    url: str,
    due: datetime | None,
    has_time: bool,
    due_text: str,
    status: str,
    instructions: str,
    text: str,
    source: str,
    section: str,
    week: str,
    timezone: ZoneInfo,
    now: datetime | None,
) -> Assignment:
    assignment = Assignment(
        title=title or "Devoir sans titre",
        course=course.title,
        url=url,
        due=due,
        due_has_time=has_time,
        due_text=due_text,
        status=status,
        instructions=instructions,
        source=source,
        snippet=meaningful_excerpt(text, 300),
        section=section,
        week=week or detect_week_label(f"{title} {text[:500]}"),
        confidence="élevée" if due else "faible",
        evidence=due_text,
    )
    # A structured due date wins; prose only fills the rule/evidence or a
    # missing due date (weekly wording, "each Sunday at 23h55", ...).
    return apply_prose_deadline(assignment, text, timezone, now=now)


def _extract_container(
    container,
    course: Course,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
    logger,
    *,
    base_url: str,
    section: str = "",
    week: str = "",
    source: str = "cours",
    now: datetime | None = None,
) -> list[Assignment]:
    """Extract assignment rows/links from a page or a single section block."""
    candidates: dict[str, Assignment] = {}

    # Strategy 1: configured activity rows.
    for selector in selectors.get("assignment_item", []):
        try:
            items = container.locator(selector)
            count = min(items.count(), 120)
        except Exception:
            continue
        for index in range(count):
            item = items.nth(index)
            try:
                if not item.is_visible():
                    continue
                text = _text(item, 5000)
                title = _title_from(item, selectors, text)
                url = _link_from(item, selectors, base_url)
                due, has_time, due_text = extract_due(item, selectors, timezone)
                status = _status_from(item, selectors, text)
                instructions = _instructions_from(item, selectors, text, title)
                if not title and not url:
                    continue
                if not _looks_like_assignment(url, text, title):
                    continue
                _add_candidate(
                    candidates,
                    _build_assignment(
                        title=title,
                        course=course,
                        url=url,
                        due=due,
                        has_time=has_time,
                        due_text=due_text,
                        status=status,
                        instructions=instructions,
                        text=text,
                        source=source,
                        section=section,
                        week=week,
                        timezone=timezone,
                        now=now,
                    ),
                )
            except Exception as exc:
                logger.debug("Activité ignorée (%s) : %s", selector, exc)

    # Strategy 2: direct assignment links, useful when the theme has no li.activity.
    direct_selectors = selectors.get(
        "direct_assignment_link", ["a[href*='/mod/assign/view.php']"]
    )
    for selector in direct_selectors:
        try:
            links = container.locator(selector)
            count = min(links.count(), 200)
        except Exception:
            continue
        for index in range(count):
            anchor = links.nth(index)
            try:
                url = _resolve_url(base_url, _attr(anchor, "href"))
                if not url:
                    continue
                row = _closest_container(anchor)
                text = _text(row, 4000)
                title = normalize_title(_text(anchor, 200))
                if not title or strip_accents(title) in GENERIC_TITLES:
                    title = _title_from(row, selectors, text)
                due, has_time, due_text = extract_due(row, selectors, timezone)
                status = _status_from(row, selectors, text)
                instructions = _instructions_from(row, selectors, text, title)
                _add_candidate(
                    candidates,
                    _build_assignment(
                        title=title,
                        course=course,
                        url=url,
                        due=due,
                        has_time=has_time,
                        due_text=due_text,
                        status=status,
                        instructions=instructions,
                        text=text,
                        source=source,
                        section=section,
                        week=week,
                        timezone=timezone,
                        now=now,
                    ),
                )
            except Exception as exc:
                logger.debug("Lien devoir ignoré : %s", exc)

    return list(candidates.values())


def extract_from_course_page(
    page,
    course: Course,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
    logger,
    *,
    now: datetime | None = None,
) -> list[Assignment]:
    base_url = page.url
    candidates = _extract_container(
        page,
        course,
        selectors,
        timezone,
        logger,
        base_url=base_url,
        now=now,
    )

    # Page-level prose note (e.g. a summary above the activity list).
    try:
        body = _text(page.locator("body"), 12000)
    except Exception:
        body = ""
    prose = extract_prose_deadline(body, timezone, now=now)
    if _is_recurring_rule(prose):
        if candidates:
            for assignment in candidates:
                if not assignment.deadline_rule:
                    assignment.deadline_rule = prose.rule
                if not assignment.evidence:
                    assignment.evidence = prose.evidence
        else:
            candidates.append(
                Assignment(
                    title=f"Consigne hebdomadaire — {course.title}",
                    course=course.title,
                    due=prose.due,
                    due_has_time=True,
                    due_text=prose.rule,
                    status="À faire",
                    instructions=prose.evidence,
                    source="consigne",
                    snippet=prose.evidence,
                    week=detect_week_label(body[:800]),
                    deadline_rule=prose.rule,
                    confidence=prose.confidence,
                    evidence=prose.evidence,
                )
            )

    logger.debug("Cours %r : %s devoir(s) candidat(s)", course.title, len(candidates))
    return candidates


def _section_heading(section, selectors: dict[str, Any]) -> str:
    for selector in selectors.get("section_title", []):
        found = _first_locator(section, [selector], visible_only=False)
        if found is None:
            continue
        value = clean_space(_text(found, 220))
        if value:
            return truncate(value, 160)
    return ""


def extract_from_course_sections(
    page,
    course: Course,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
    logger,
    *,
    now: datetime | None = None,
) -> list[Assignment]:
    """Scan week/section blocks (W48–W51, tabs, labelled sections).

    Moodle usually renders every course section in the same page, so this is a
    DOM scan rather than a sequence of clicks. Each item keeps its section and
    week label, and prose rules found around a drop box are attached to the
    section's assignments (or become a standalone reminder).
    """
    base_url = page.url
    merged: dict[str, Assignment] = {}
    scanned = 0

    for selector in selectors.get("course_section", []):
        try:
            sections = page.locator(selector)
            count = min(sections.count(), 40)
        except Exception:
            continue
        for index in range(count):
            section = sections.nth(index)
            try:
                if not section.is_visible():
                    continue
            except Exception:
                pass
            try:
                heading = _section_heading(section, selectors)
                text = _text(section, 9000)
            except Exception as exc:
                logger.debug("Section ignorée (%s) : %s", selector, exc)
                continue
            if not text:
                continue
            scanned += 1
            week = detect_week_label(f"{heading} {text[:700]}")
            found = _extract_container(
                section,
                course,
                selectors,
                timezone,
                logger,
                base_url=base_url,
                section=heading,
                week=week,
                source="section",
                now=now,
            )
            prose = extract_prose_deadline(text, timezone, now=now)
            if _is_recurring_rule(prose):
                if found:
                    for assignment in found:
                        if not assignment.deadline_rule:
                            assignment.deadline_rule = prose.rule
                        if not assignment.evidence:
                            assignment.evidence = prose.evidence
                        if not assignment.section:
                            assignment.section = heading
                        if not assignment.week:
                            assignment.week = week
                        if not assignment.due and prose.due:
                            assignment.due = prose.due
                            assignment.due_has_time = True
                            assignment.due_text = prose.rule
                            assignment.confidence = prose.confidence
                else:
                    title = (
                        f"{heading} — {course.title}"
                        if heading
                        else f"Consigne — {course.title}"
                    )
                    found = [
                        Assignment(
                            title=truncate(title, 180),
                            course=course.title,
                            due=prose.due,
                            due_has_time=True,
                            due_text=prose.rule,
                            status="À faire",
                            instructions=prose.evidence,
                            source="consigne",
                            snippet=prose.evidence,
                            section=heading,
                            week=week,
                            deadline_rule=prose.rule,
                            confidence=prose.confidence,
                            evidence=prose.evidence,
                        )
                    ]
            for assignment in found:
                _add_candidate(merged, assignment)

    logger.debug(
        "Cours %r : %s section(s) scannée(s), %s élément(s)",
        course.title,
        scanned,
        len(merged),
    )
    return list(merged.values())


def enrich_from_assignment_page(
    page,
    assignment: Assignment,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
) -> Assignment:
    """Merge details from the assignment detail page."""
    now = datetime.now(timezone)
    page_title = ""
    found = _first_locator(page, selectors.get("assignment_page_title", []))
    if found is not None:
        page_title = normalize_title(_text(found, 240))
    if page_title and strip_accents(page_title) not in GENERIC_TITLES:
        if not assignment.title or len(page_title) > len(assignment.title):
            assignment.title = page_title

    due, has_time, due_text = extract_due(page, selectors, timezone)
    if due:
        assignment.due = due
        assignment.due_has_time = has_time
        assignment.due_text = due_text
        assignment.confidence = "élevée" if has_time else "moyenne"

    try:
        page_body = _text(page.locator("body"), 12000)
    except Exception:
        page_body = ""

    description = ""
    for selector in selectors.get("assignment_page_description", []):
        element = _first_locator(page, [selector], visible_only=False)
        if element is None:
            continue
        value = clean_description(_text(element, 4000), limit=1400)
        cleaned = _clean_instructions(value, assignment.title, limit=800)
        if len(cleaned) > len(assignment.instructions):
            assignment.instructions = cleaned
        if cleaned:
            description = cleaned
            break

    # Prose around the drop box: weekly rules, "chaque dimanche à 23h55", ...
    prose_source = description or page_body
    prose = extract_prose_deadline(prose_source, timezone, now=now)
    if prose:
        apply_prose_deadline(assignment, prose_source, timezone, now=now)
        if not assignment.deadline_rule:
            assignment.deadline_rule = prose.rule
        if not assignment.evidence:
            assignment.evidence = prose.evidence
        if not due and prose.due:
            assignment.confidence = prose.confidence
        elif due and prose.confidence == "faible":
            assignment.confidence = "moyenne"

    assignment.week = assignment.week or detect_week_label(
        f"{page_title} {page_body[:900]}"
    )

    status = _status_from(
        _first_locator(page, selectors.get("assignment_page_status", [])) or page,
        selectors,
        page_body,
    )
    if status != "Inconnu":
        assignment.status = status

    if not assignment.snippet:
        assignment.snippet = meaningful_excerpt(page_body, 300)
    if not assignment.due and not assignment.deadline_rule:
        assignment.confidence = "faible"
    return assignment


def extract_from_listing(
    page,
    selectors: dict[str, Any],
    timezone: ZoneInfo,
    logger,
    *,
    source: str,
    item_selectors: list[str],
    course_label: str,
) -> list[Assignment]:
    """Extract assignment-like rows from calendar/timeline/home listings."""
    base_url = page.url
    candidates: dict[str, Assignment] = {}

    for selector in item_selectors:
        try:
            items = page.locator(selector)
            count = min(items.count(), 150)
        except Exception:
            continue
        for index in range(count):
            item = items.nth(index)
            try:
                if not item.is_visible():
                    continue
                text = _text(item, 4000)
                title = ""
                for title_selector in selectors.get("calendar_title", []):
                    found = _first_locator(item, [title_selector])
                    if found is not None:
                        candidate_title = normalize_title(_text(found, 220))
                        if candidate_title and strip_accents(candidate_title) not in GENERIC_TITLES:
                            title = candidate_title
                            break
                if not title:
                    title = _title_from(item, selectors, text)

                url = _link_from(item, selectors, base_url)
                due, has_time, due_text = extract_due(item, selectors, timezone)
                if not due:
                    # Calendar-specific due selectors.
                    for due_selector in selectors.get("calendar_due", []):
                        found = _first_locator(item, [due_selector], visible_only=False)
                        if found is None:
                            continue
                        value = _attr(found, "datetime") or _text(found, 300)
                        result = _due_from_value(value, timezone) if value else None
                        if result:
                            due, has_time, due_text = result
                            break
                if not _looks_like_assignment(url, text, title):
                    continue
                status = _status_from(item, selectors, text)
                assignment = Assignment(
                    title=title or "Échéance sans titre",
                    course=course_label,
                    url=url,
                    due=due,
                    due_has_time=has_time,
                    due_text=due_text,
                    status=status if status != "Inconnu" else "À faire",
                    instructions=meaningful_excerpt(text, 400),
                    source=source,
                    snippet=meaningful_excerpt(text, 300),
                    week=detect_week_label(f"{title} {text[:400]}"),
                    confidence="moyenne" if due else "faible",
                    evidence=due_text,
                )
                _add_candidate(
                    candidates,
                    apply_prose_deadline(assignment, text, timezone),
                )
            except Exception as exc:
                logger.debug("Élément %s ignoré : %s", source, exc)
    logger.debug("%s : %s échéance(s) candidate(s)", source, len(candidates))
    return list(candidates.values())
