"""Boostcamp crawl orchestration.

One run:
  login check -> my_parcours courses -> each course page -> assignment pages
  -> upcoming calendar -> home timeline -> merge/dedupe -> raw snapshots.

Every visited page can be archived under data/raw/boostcamp/<run-id>/ for
selector debugging. Those files are gitignored.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from ..config import BoostcampConfig
from ..errors import AuthenticationError, ExternalServiceError
from ..utils.files import ensure_dir, safe_filename, timestamp_slug, write_json
from ..utils.text import clean_space, normalize_key, strip_accents, truncate
from . import auth, extract
from .browser import BrowserSession
from .models import Assignment, Course, CrawlResult
from .selectors import DEFAULT_SELECTORS

COURSE_TITLE_NOISE = {
    "voir", "ouvrir", "accéder", "acceder", "plus", "détails", "details",
    "cours", "course", "mes cours", "my courses", "tableau de bord",
}


class BoostcampCrawler:
    def __init__(
        self,
        config: BoostcampConfig,
        timezone_name: str,
        logger,
        *,
        raw_dir: Path,
    ) -> None:
        self.config = config
        self.timezone_name = timezone_name
        self.timezone = ZoneInfo(timezone_name)
        self.logger = logger
        self.run_dir = ensure_dir(raw_dir / timestamp_slug())
        self.selectors = config.selectors or DEFAULT_SELECTORS
        self.visited_assignment_urls: set[str] = set()
        self.assignment_pages_left = config.max_assignment_pages
        self.snapshot_count = 0
        self.snapshot_limit = 120

    # ------------------------------------------------------------------ run
    def run(self) -> CrawlResult:
        started = datetime.now()
        result = CrawlResult(started_at=started)
        with BrowserSession(self.config, self.timezone_name) as session:
            page = session.page
            self._goto(page, self.config.courses_url, guard=False)
            self._dismiss_cookies(page)

            try:
                result.auth_note = auth.ensure_logged_in(
                    page, self.config, self.selectors, self.logger
                )
            except AuthenticationError:
                self._snapshot(page, "auth-failure")
                raise

            # Ensure we actually start from the course overview after login.
            self._goto(page, self.config.courses_url, guard=True)
            self._dismiss_cookies(page)
            self._snapshot(page, "my_parcours")

            result.courses = self._collect_courses(page)
            if not result.courses:
                result.warnings.append(
                    "Aucun cours détecté sur my_parcours.php. La page a peut-être "
                    "changé de structure, ou aucun cours n'est actif ce semestre."
                )
                self.logger.warning(result.warnings[-1])

            for index, course in enumerate(result.courses, start=1):
                self.logger.info(
                    "Cours %s/%s : %s", index, len(result.courses), course.title
                )
                try:
                    result.assignments.extend(self._scan_course(page, course))
                except AuthenticationError:
                    self._snapshot(page, "auth-expired")
                    raise
                except Exception as exc:
                    message = f"Cours {course.title!r} ignoré : {exc}"
                    result.warnings.append(message)
                    self.logger.warning(message)

            for scan_name, scan in (
                ("calendrier", self._scan_calendar),
                ("accueil", self._scan_home),
            ):
                try:
                    result.assignments.extend(scan(page))
                except AuthenticationError:
                    self._snapshot(page, "auth-expired")
                    raise
                except Exception as exc:
                    message = f"Scan {scan_name} ignoré : {exc}"
                    result.warnings.append(message)
                    self.logger.warning(message)

            result.assignments = self._merge(result.assignments)
            result.finished_at = datetime.now()

            write_json(
                self.run_dir / "manifest.json",
                {
                    "started_at": result.started_at.isoformat() if result.started_at else None,
                    "finished_at": result.finished_at.isoformat() if result.finished_at else None,
                    "auth_note": result.auth_note,
                    "course_count": len(result.courses),
                    "assignment_count": len(result.assignments),
                    "warnings": result.warnings,
                    "courses": [course.title for course in result.courses],
                },
            )

        self.logger.info(
            "Boostcamp : %s cours, %s devoir(s), %s alerte(s) · snapshots dans data/raw/boostcamp/",
            len(result.courses),
            len(result.assignments),
            len(result.warnings),
        )
        return result

    # ------------------------------------------------------------- browsing
    def _goto(self, page, url: str, *, guard: bool) -> None:
        if not url:
            raise ExternalServiceError("URL Boostcamp vide dans .env")
        try:
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(700)
        except Exception as exc:
            path = urlsplit(url).path
            raise ExternalServiceError(
                f"Navigation Boostcamp impossible vers {path} : {exc}. "
                "Vérifiez la connexion réseau et les URL dans .env."
            ) from exc
        if guard:
            self._guard_session(page)

    def _guard_session(self, page) -> None:
        if auth.is_logged_in(page, self.selectors):
            return
        self.logger.warning("Session Boostcamp expirée ou redirection login, nouvelle tentative")
        auth.ensure_logged_in(page, self.config, self.selectors, self.logger)
        if not auth.is_logged_in(page, self.selectors):
            raise AuthenticationError(
                "Session Boostcamp non rétablie. Relancez `sync.py boostcamp --login`."
            )

    def _dismiss_cookies(self, page) -> None:
        for selector in self.selectors.get("cookie_accept", []):
            try:
                locator = page.locator(selector)
                for index in range(min(locator.count(), 3)):
                    element = locator.nth(index)
                    if element.is_visible():
                        element.click(timeout=2500)
                        page.wait_for_timeout(300)
                        return
            except Exception:
                continue

    def _snapshot(self, page, name: str) -> None:
        if not self.config.save_snapshots or self.snapshot_count >= self.snapshot_limit:
            return
        if page is None or page.is_closed():
            return
        self.snapshot_count += 1
        stem = safe_filename(f"{self.snapshot_count:03d}-{name}")
        try:
            html = page.content()
            (self.run_dir / f"{stem}.html").write_text(html, encoding="utf-8")
        except Exception as exc:
            self.logger.debug("Snapshot HTML impossible (%s) : %s", name, exc)
        try:
            page.screenshot(path=str(self.run_dir / f"{stem}.png"), full_page=False)
        except Exception:
            pass

    # --------------------------------------------------------------- courses
    def _collect_courses(self, page) -> list[Course]:
        current_host = urlsplit(page.url).netloc
        found: dict[str, Course] = {}

        for selector in self.selectors.get("course_link", []):
            try:
                elements = page.locator(selector)
                count = min(elements.count(), 300)
            except Exception:
                continue
            for index in range(count):
                element = elements.nth(index)
                try:
                    href = element.get_attribute("href") or ""
                    if not href:
                        continue
                    absolute = self._course_url(page.url, href)
                    if not absolute:
                        continue
                    parsed = urlsplit(absolute)
                    if parsed.netloc and parsed.netloc != current_host:
                        continue
                    key = self._course_key(parsed)
                    if not key:
                        continue
                    title = self._course_title(element, parsed)
                    existing = found.get(key)
                    if existing is None:
                        found[key] = Course(title=title, url=absolute, key=key)
                    elif title and len(title) > len(existing.title):
                        existing.title = title
                except Exception:
                    continue

        courses = list(found.values())[: self.config.max_courses]
        self.logger.info("my_parcours : %s cours détecté(s)", len(courses))
        return courses

    @staticmethod
    def _course_url(base_url: str, href: str) -> str:
        from urllib.parse import urljoin

        absolute = urljoin(base_url, href).split("#")[0]
        parsed = urlsplit(absolute)
        path = parsed.path
        if "/course/view.php" in path:
            return absolute
        if re.match(r"^/course/[^/]+/?$", path) and not path.rstrip("/").endswith(
            ("index.php", "management.php")
        ):
            return absolute
        return ""

    @staticmethod
    def _course_key(parsed) -> str:
        query = parse_qs(parsed.query)
        if query.get("id"):
            return f"course:{query['id'][0]}"
        path = parsed.path.rstrip("/")
        if "/course/view.php" in path:
            return ""
        return f"path:{path}"

    @staticmethod
    def _course_title(element, parsed) -> str:
        text = ""
        try:
            text = element.inner_text(timeout=2000)
        except Exception:
            text = element.text_content() or ""
        title = ""
        for line in str(text).splitlines():
            candidate = clean_space(line)
            if candidate and strip_accents(candidate) not in COURSE_TITLE_NOISE:
                title = candidate
                break
        if not title:
            try:
                context = element.evaluate(
                    "e => { const c = e.closest('.coursebox,.card,[data-region=\"course-content\"],article,li,tr');"
                    " return c ? c.innerText : ''; }"
                )
                for line in str(context).splitlines():
                    candidate = clean_space(line)
                    if len(candidate) >= 3 and strip_accents(candidate) not in COURSE_TITLE_NOISE:
                        title = candidate
                        break
            except Exception:
                title = ""
        title = re.sub(r"^(?:cours|course)\s*[:\-–]\s*", "", title, flags=re.IGNORECASE)
        if not title:
            query = parse_qs(parsed.query)
            suffix = query.get("id", [""])[0]
            title = f"Cours {suffix}".strip()
        return truncate(title, 140)

    # ---------------------------------------------------------------- scans
    def _expand_course_sections(self, page) -> int:
        """Best-effort: open tabs/collapsed sections before extracting.

        Only in-page anchors (``href`` empty or starting with ``#``) are
        clicked, so this never navigates away from the course. Failures are
        ignored: the DOM scan still sees whatever sections are already visible.
        """
        clicked = 0
        for key in ("course_tab", "section_toggle"):
            for selector in self.selectors.get(key, []):
                try:
                    items = page.locator(selector)
                    count = min(items.count(), 25)
                except Exception:
                    continue
                for index in range(count):
                    if clicked >= 30:
                        break
                    element = items.nth(index)
                    try:
                        if not element.is_visible():
                            continue
                        href = element.get_attribute("href") or ""
                        if href and not href.startswith("#"):
                            continue
                        element.click(timeout=1200)
                        clicked += 1
                    except Exception:
                        continue
        if clicked:
            try:
                page.wait_for_timeout(250)
            except Exception:
                pass
            self.logger.debug("%s onglet(s)/section(s) déplié(s)", clicked)
        return clicked

    def _scan_course(self, page, course: Course) -> list[Assignment]:
        self._goto(page, course.url, guard=True)
        self._dismiss_cookies(page)
        self._snapshot(page, f"course-{course.title}")

        page_title = self._page_title(page)
        if page_title and strip_accents(page_title) not in COURSE_TITLE_NOISE:
            course.title = page_title

        self._expand_course_sections(page)

        now = datetime.now(self.timezone)
        assignments = extract.extract_from_course_page(
            page,
            course,
            self.selectors,
            self.timezone,
            self.logger,
            now=now,
        )
        try:
            assignments.extend(
                extract.extract_from_course_sections(
                    page,
                    course,
                    self.selectors,
                    self.timezone,
                    self.logger,
                    now=now,
                )
            )
        except Exception as exc:
            self.logger.debug(
                "Sections du cours %r ignorées : %s", course.title, exc
            )

        enriched: dict[str, Assignment] = {}
        for assignment in assignments:
            enriched[assignment.key] = assignment
            if self.assignment_pages_left <= 0:
                continue
            if not assignment.url or "/mod/assign/" not in assignment.url:
                continue
            if assignment.url in self.visited_assignment_urls:
                continue
            self.visited_assignment_urls.add(assignment.url)
            self.assignment_pages_left -= 1
            try:
                self._goto(page, assignment.url, guard=True)
                self._snapshot(page, f"assignment-{assignment.title}")
                extract.enrich_from_assignment_page(
                    page,
                    assignment,
                    self.selectors,
                    self.timezone,
                )
            except AuthenticationError:
                raise
            except Exception as exc:
                self.logger.debug("Détail devoir ignoré (%s) : %s", assignment.title, exc)

        return list(enriched.values())

    def _scan_calendar(self, page) -> list[Assignment]:
        self._goto(page, self.config.calendar_url, guard=True)
        self._dismiss_cookies(page)
        self._snapshot(page, "calendar-upcoming")
        return extract.extract_from_listing(
            page,
            self.selectors,
            self.timezone,
            self.logger,
            source="calendrier",
            item_selectors=self.selectors.get("calendar_event", []),
            course_label="Calendrier Boostcamp",
        )

    def _scan_home(self, page) -> list[Assignment]:
        self._goto(page, self.config.home_url, guard=True)
        self._dismiss_cookies(page)
        self._snapshot(page, "home-student")
        return extract.extract_from_listing(
            page,
            self.selectors,
            self.timezone,
            self.logger,
            source="accueil",
            item_selectors=self.selectors.get("timeline_event", []),
            course_label="Accueil Boostcamp",
        )

    def _page_title(self, page) -> str:
        for selector in self.selectors.get("course_title", []):
            try:
                locator = page.locator(selector)
                for index in range(min(locator.count(), 3)):
                    element = locator.nth(index)
                    if element.is_visible():
                        value = clean_space(element.inner_text(timeout=2000))
                        if value and strip_accents(value) not in COURSE_TITLE_NOISE:
                            return truncate(value, 140)
            except Exception:
                continue
        return ""

    # ---------------------------------------------------------------- merge
    def _merge(self, assignments: list[Assignment]) -> list[Assignment]:
        by_key: dict[str, Assignment] = {}
        ordered: list[Assignment] = []

        for assignment in assignments:
            keys = [assignment.key, "sem:" + assignment.semantic_key]
            if assignment.due:
                title_key = (
                    f"title:{normalize_key(assignment.title)}|{assignment.due.date().isoformat()}"
                )
                keys.append(title_key)

            existing = next((by_key[key] for key in keys if key in by_key), None)
            if existing is None:
                ordered.append(assignment)
                for key in keys:
                    by_key[key] = assignment
                continue

            self._merge_into(existing, assignment)
            for key in keys:
                by_key[key] = existing

        ordered.sort(
            key=lambda item: (
                item.due is None,
                item.due or datetime.max,
                strip_accents(item.course),
                strip_accents(item.title),
            )
        )
        return ordered

    @staticmethod
    def _merge_into(existing: Assignment, incoming: Assignment) -> None:
        # Prefer a real course over calendar/home labels.
        if existing.source in {"calendrier", "accueil"} and incoming.source == "cours":
            existing.course = incoming.course
            existing.source = "cours"
        if not existing.url and incoming.url:
            existing.url = incoming.url
        elif incoming.url and "/mod/assign/" in incoming.url and "/mod/assign/" not in existing.url:
            existing.url = incoming.url

        if not existing.due and incoming.due:
            existing.due = incoming.due
            existing.due_has_time = incoming.due_has_time
            existing.due_text = incoming.due_text
        elif (
            existing.due
            and incoming.due
            and existing.source in {"calendrier", "accueil"}
            and incoming.source == "cours"
        ):
            existing.due = incoming.due
            existing.due_has_time = incoming.due_has_time
            existing.due_text = incoming.due_text

        if existing.status == "Inconnu" and incoming.status != "Inconnu":
            existing.status = incoming.status
        if len(incoming.instructions) > len(existing.instructions):
            existing.instructions = incoming.instructions
        for attribute in ("section", "week", "deadline_rule", "evidence"):
            if not getattr(existing, attribute) and getattr(incoming, attribute):
                setattr(existing, attribute, getattr(incoming, attribute))
        if existing.confidence == "faible" and incoming.confidence != "faible":
            existing.confidence = incoming.confidence
        if len(incoming.title) > len(existing.title) and incoming.source == "cours":
            existing.title = incoming.title
