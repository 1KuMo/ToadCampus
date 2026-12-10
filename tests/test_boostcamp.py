"""Offline tests for Boostcamp models and deadline extraction.

The fake locator objects mimic only the small Playwright surface used by
``extract_due``: count(), nth(), inner_text() and get_attribute().
"""

from __future__ import annotations

import logging
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from campus_sync.boostcamp import auth
from campus_sync.boostcamp.crawl import BoostcampCrawler
from campus_sync.boostcamp.extract import (
    apply_prose_deadline,
    detect_week_label,
    extract_due,
    extract_prose_deadline,
)
from campus_sync.boostcamp.models import Assignment, CrawlResult, normalize_status
from campus_sync.boostcamp.render import render_homework
from campus_sync.boostcamp.selectors import DEFAULT_SELECTORS
from campus_sync.config import BoostcampConfig
from campus_sync.errors import AuthenticationError

TZ = ZoneInfo("Europe/Paris")

AUTH_SELECTORS = {
    "login_username_input": ["#userNameInput"],
    "login_password_input": ["#passwordInput"],
    "login_submit": ["#submitButton"],
    "user_menu": ["#logout"],
    "stay_signed_in_no": [],
}


def boostcamp_config(**overrides) -> BoostcampConfig:
    values = {
        "courses_url": "https://boostcamp.omneseducation.com/course/format/omnes_parcours/my_parcours.php",
        "home_url": "https://boostcamp.omneseducation.com/home/student",
        "calendar_url": "https://boostcamp.omneseducation.com/calendar/view.php?view=upcoming",
        "user": "student@example.test",
        "password": "secret",
        "profile_dir": Path("/tmp/campus-sync-test-profile"),
        "headless": True,
        "interactive": False,
        "login_timeout_ms": 3000,
        "two_factor_timeout_ms": 3000,
        "nav_timeout_ms": 3000,
        "max_courses": 10,
        "max_assignment_pages": 0,
        "save_snapshots": False,
    }
    values.update(overrides)
    return BoostcampConfig(**values)


class FakeCollection:
    def __init__(self, items) -> None:
        self._items = list(items)

    def count(self) -> int:
        return len(self._items)

    def nth(self, index: int):
        return self._items[index]

    def inner_text(self, timeout: int = 2000) -> str:
        if not self._items:
            return ""
        return self._items[0].inner_text(timeout=timeout)


class FakeAnchor:
    def __init__(self, href: str, title: str) -> None:
        self._href = href
        self._title = title

    def get_attribute(self, name: str) -> str:
        return self._href if name == "href" else ""

    def inner_text(self, timeout: int = 2000) -> str:
        return self._title

    def text_content(self) -> str:
        return self._title


class FakeCoursePage:
    url = "https://boostcamp.omneseducation.com/course/format/omnes_parcours/my_parcours.php"

    def __init__(self, anchors) -> None:
        self._anchors = list(anchors)

    def locator(self, selector: str):
        if "course/view.php" in selector:
            return FakeCollection(self._anchors)
        return FakeCollection([])


class FakeClickable:
    def __init__(self, href: str = "", visible: bool = True) -> None:
        self._href = href
        self._visible = visible
        self.clicks = 0

    def is_visible(self) -> bool:
        return self._visible

    def get_attribute(self, name: str) -> str:
        return self._href if name == "href" else ""

    def click(self, timeout: int = 1000) -> None:
        self.clicks += 1


class FakeExpandPage:
    def __init__(self, elements) -> None:
        self._elements = list(elements)
        self.waited: list[int] = []

    def locator(self, selector: str):
        return FakeCollection(self._elements)

    def wait_for_timeout(self, milliseconds: int) -> None:
        self.waited.append(milliseconds)


class FakeTime:
    def __init__(self, datetime_value: str) -> None:
        self._datetime = datetime_value

    def get_attribute(self, name: str) -> str:
        return self._datetime if name == "datetime" else ""


class FakeRow:
    def __init__(self, text: str, times) -> None:
        self._text = text
        self._times = list(times)

    def inner_text(self, timeout: int = 2000) -> str:
        return self._text

    def text_content(self, timeout: int = 2000) -> str:
        return self._text

    def locator(self, selector: str):
        if selector == "time[datetime]":
            return FakeCollection(self._times)
        return FakeCollection([])


class FakeElement:
    def __init__(self, rows) -> None:
        self._rows = list(rows)

    def locator(self, selector: str):
        return FakeCollection(self._rows)


class FakeInput:
    def __init__(self, value: str = "", visible: bool = True) -> None:
        self.value = value
        self.visible = visible
        self.fills: list[str] = []
        self.presses: list[str] = []
        self.clicks = 0

    def is_visible(self) -> bool:
        return self.visible

    def fill(self, value: str) -> None:
        self.value = value
        self.fills.append(value)

    def input_value(self) -> str:
        return self.value

    def get_attribute(self, name: str) -> str:
        return self.value if name == "value" else ""

    def press(self, key: str) -> None:
        self.presses.append(key)

    def click(self) -> None:
        self.clicks += 1


class FakeButton:
    def __init__(self, visible: bool = True) -> None:
        self.visible = visible
        self.clicks = 0

    def is_visible(self) -> bool:
        return self.visible

    def click(self) -> None:
        self.clicks += 1


class FakeBody:
    def __init__(self, text: str) -> None:
        self.text = text

    def inner_text(self, timeout: int = 2000) -> str:
        return self.text


class FakeAuthPage:
    LOGIN_URL = "https://adfs.omneseducation.com/adfs/ls/?SAMLRequest=test"
    HOME_URL = "https://boostcamp.omneseducation.com/my/"

    def __init__(
        self,
        *,
        url: str | None = None,
        body: str = "Connexion ADFS",
        fields: dict | None = None,
        on_wait=None,
    ) -> None:
        self.url = url or self.LOGIN_URL
        self.body_text = body
        self.fields = fields or {}
        self.on_wait = on_wait
        self.wait_calls: list[int] = []
        self.closed = False
        self.bring_to_front_calls = 0

    def locator(self, selector: str):
        if selector == "body":
            return FakeCollection([FakeBody(self.body_text)])
        element = self.fields.get(selector)
        if element is None:
            return FakeCollection([])
        if isinstance(element, (list, tuple)):
            return FakeCollection(element)
        return FakeCollection([element])

    def wait_for_timeout(self, milliseconds: int) -> None:
        self.wait_calls.append(milliseconds)
        if self.on_wait is not None:
            self.on_wait(self)

    def is_closed(self) -> bool:
        return self.closed

    def bring_to_front(self) -> None:
        self.bring_to_front_calls += 1

    def get_by_text(self, text: str, exact: bool = False):
        return FakeCollection([])


def complete_login(page: FakeAuthPage) -> None:
    page.url = FakeAuthPage.HOME_URL
    page.body_text = "Tableau de bord"
    for element in page.fields.values():
        if isinstance(element, (list, tuple)):
            continue
        if hasattr(element, "visible"):
            element.visible = False


class StatusTests(unittest.TestCase):
    def test_status_normalization(self) -> None:
        self.assertEqual(normalize_status("Non remis"), "À faire")
        self.assertEqual(normalize_status("Not submitted"), "À faire")
        self.assertEqual(normalize_status("Remis"), "Remis")
        self.assertEqual(normalize_status("Submitted for grading"), "Remis")
        self.assertEqual(normalize_status("En retard"), "En retard")
        self.assertEqual(normalize_status("Brouillon"), "Brouillon")
        self.assertEqual(normalize_status("En attente"), "En attente")
        self.assertEqual(normalize_status("autre chose"), "Inconnu")

    def test_assignment_keys(self) -> None:
        assignment = Assignment(
            title="Rapport de stage",
            course="Communication",
            url="https://example.test/mod/assign/view.php?id=123&sesskey=abc",
        )
        self.assertEqual(assignment.key, "assign:123")

        fallback = Assignment(
            title="Rapport de stage",
            course="Communication",
            due=datetime(2026, 12, 15, 14, 0, tzinfo=TZ),
        )
        self.assertEqual(fallback.key, fallback.semantic_key)
        self.assertIn("rapport", fallback.key)

    def test_is_submitted(self) -> None:
        assignment = Assignment(title="X", course="Y", status="Remis")
        self.assertTrue(assignment.is_submitted)


class AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger("campus_sync.tests.auth")
        self.logger.addHandler(logging.NullHandler())

    def test_adfs_selectors_are_default(self) -> None:
        self.assertIn(
            "input[name='UserName']:visible",
            DEFAULT_SELECTORS["login_username_input"],
        )
        self.assertIn("#userNameInput:visible", DEFAULT_SELECTORS["login_username_input"])
        self.assertIn("#passwordInput:visible", DEFAULT_SELECTORS["login_password_input"])
        self.assertIn("#submitButton:visible", DEFAULT_SELECTORS["login_submit"])

    def test_adfs_auto_fills_username_before_password(self) -> None:
        username = FakeInput()
        password = FakeInput()
        submit = FakeButton()
        page = FakeAuthPage(
            fields={
                "#userNameInput": username,
                "#passwordInput": password,
                "#submitButton": submit,
            }
        )

        def on_wait(current: FakeAuthPage) -> None:
            if submit.clicks:
                complete_login(current)

        page.on_wait = on_wait
        cfg = boostcamp_config(
            user="OMNES\\student",
            password="secret",
            headless=True,
            interactive=False,
        )

        auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertEqual(username.fills, ["OMNES\\student"])
        self.assertEqual(password.fills, ["secret"])
        self.assertEqual(submit.clicks, 1)

    def test_auto_login_refuses_to_submit_without_username_field(self) -> None:
        password = FakeInput()
        submit = FakeButton()
        page = FakeAuthPage(
            fields={
                "#passwordInput": password,
                "#submitButton": submit,
            }
        )
        cfg = boostcamp_config(user="OMNES\\student", password="secret")

        with self.assertRaises(AuthenticationError) as caught:
            auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertIn("identifiant", str(caught.exception).lower())
        self.assertEqual(password.fills, [])
        self.assertEqual(submit.clicks, 0)

    def test_login_mode_prefills_but_waits_without_submitting(self) -> None:
        username = FakeInput()
        password = FakeInput()
        submit = FakeButton()
        page = FakeAuthPage(
            fields={
                "#userNameInput": username,
                "#passwordInput": password,
                "#submitButton": submit,
            }
        )

        def on_wait(current: FakeAuthPage) -> None:
            if len(current.wait_calls) >= 2:
                complete_login(current)

        page.on_wait = on_wait
        cfg = boostcamp_config(
            user="OMNES\\student",
            password="secret",
            headless=False,
            interactive=True,
        )

        note = auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertEqual(note, "Connexion manuelle terminée")
        self.assertEqual(username.fills, ["OMNES\\student"])
        self.assertEqual(password.fills, ["secret"])
        self.assertEqual(submit.clicks, 0)
        self.assertGreaterEqual(page.bring_to_front_calls, 1)

    def test_login_mode_waits_without_credentials(self) -> None:
        username = FakeInput()
        password = FakeInput()
        submit = FakeButton()
        page = FakeAuthPage(
            fields={
                "#userNameInput": username,
                "#passwordInput": password,
                "#submitButton": submit,
            }
        )
        page.on_wait = lambda current: complete_login(current)
        cfg = boostcamp_config(
            user="",
            password="",
            headless=False,
            interactive=True,
        )

        note = auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertEqual(note, "Connexion manuelle terminée")
        self.assertEqual(username.fills, [])
        self.assertEqual(password.fills, [])
        self.assertEqual(submit.clicks, 0)

    def test_login_mode_waits_through_two_factor(self) -> None:
        username = FakeInput()
        password = FakeInput()
        submit = FakeButton()
        page = FakeAuthPage(
            fields={
                "#userNameInput": username,
                "#passwordInput": password,
                "#submitButton": submit,
            }
        )

        def on_wait(current: FakeAuthPage) -> None:
            if len(current.wait_calls) == 1:
                username.visible = False
                password.visible = False
                current.body_text = (
                    "Verifiez votre identite. Saisissez le code de securite."
                )
            elif len(current.wait_calls) >= 2:
                complete_login(current)

        page.on_wait = on_wait
        cfg = boostcamp_config(headless=False, interactive=True)

        note = auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertEqual(note, "Connexion manuelle terminée")
        self.assertEqual(submit.clicks, 0)

    def test_auto_mode_fails_fast_on_two_factor(self) -> None:
        page = FakeAuthPage(
            body="Verifiez votre identite. Saisissez le code de securite."
        )
        cfg = boostcamp_config(headless=True, interactive=False)

        with self.assertRaises(AuthenticationError) as caught:
            auth.ensure_logged_in(page, cfg, AUTH_SELECTORS, self.logger)

        self.assertIn("2FA", str(caught.exception))


class CourseCollectionTests(unittest.TestCase):
    def test_course_url_and_key(self) -> None:
        base = "https://boostcamp.omneseducation.com/course/format/omnes_parcours/my_parcours.php"
        absolute = BoostcampCrawler._course_url(base, "/course/view.php?id=42")
        self.assertEqual(
            absolute,
            "https://boostcamp.omneseducation.com/course/view.php?id=42",
        )
        self.assertEqual(BoostcampCrawler._course_key(urlsplit(absolute)), "course:42")
        self.assertEqual(
            BoostcampCrawler._course_url(base, "/course/management.php"),
            "",
        )

    def test_collect_courses_dedupes_and_keeps_longest_title(self) -> None:
        page = FakeCoursePage(
            [
                FakeAnchor("/course/view.php?id=42", "Communication"),
                FakeAnchor("/course/view.php?id=42", "Communication avancée"),
                FakeAnchor("/course/view.php?id=43", "Marketing"),
                FakeAnchor("/course/management.php", "Gestion"),
                FakeAnchor(
                    "https://other.example.test/course/view.php?id=99",
                    "Externe",
                ),
            ]
        )
        crawler = object.__new__(BoostcampCrawler)
        crawler.config = SimpleNamespace(max_courses=30)
        crawler.selectors = {"course_link": ["a[href*='/course/view.php']"]}
        crawler.logger = logging.getLogger("campus_sync.tests.crawl")
        crawler.logger.addHandler(logging.NullHandler())

        courses = crawler._collect_courses(page)

        self.assertEqual([course.key for course in courses], ["course:42", "course:43"])
        self.assertEqual(courses[0].title, "Communication avancée")
        self.assertEqual(courses[1].title, "Marketing")


class MergeTests(unittest.TestCase):
    def test_course_data_wins_over_calendar_duplicate(self) -> None:
        due = datetime(2026, 12, 15, 14, 0, tzinfo=TZ)
        calendar = Assignment(
            title="Rapport",
            course="Calendrier Boostcamp",
            due=due,
            source="calendrier",
        )
        course = Assignment(
            title="Rapport",
            course="Communication",
            url="https://example.test/mod/assign/view.php?id=7",
            due=due,
            status="À faire",
            instructions="Consignes détaillées",
            source="cours",
        )
        crawler = object.__new__(BoostcampCrawler)

        merged = crawler._merge([calendar, course])

        self.assertEqual(len(merged), 1)
        result = merged[0]
        self.assertEqual(result.course, "Communication")
        self.assertEqual(result.source, "cours")
        self.assertEqual(result.url, "https://example.test/mod/assign/view.php?id=7")
        self.assertEqual(result.status, "À faire")
        self.assertEqual(result.instructions, "Consignes détaillées")


class DueExtractionTests(unittest.TestCase):
    def test_opening_date_is_not_used_as_deadline(self) -> None:
        row = FakeRow(
            "Ouvert le 1 décembre 2026 à 09h00\n"
            "Remise le 15 décembre 2026 à 14h00",
            [
                FakeTime("2026-12-01T09:00:00+01:00"),
                FakeTime("2026-12-15T14:00:00+01:00"),
            ],
        )
        selectors = {"due_label_rows": ["fake-row"], "assignment_due": []}
        due, has_time, raw = extract_due(FakeElement([row]), selectors, TZ)
        self.assertTrue(has_time)
        self.assertEqual(due, datetime(2026, 12, 15, 14, 0, tzinfo=TZ))
        self.assertIn("15", raw)

    def test_iso_time_attribute(self) -> None:
        times = [FakeTime("2026-12-20T23:59:00+01:00")]
        row = FakeRow("Échéance : 20 décembre 2026", times)
        selectors = {"due_label_rows": ["fake-row"]}
        due, has_time, _ = extract_due(FakeElement([row]), selectors, TZ)
        self.assertTrue(has_time)
        self.assertEqual(due, datetime(2026, 12, 20, 23, 59, tzinfo=TZ))


class SectionExpansionTests(unittest.TestCase):
    def test_only_in_page_tabs_are_clicked(self) -> None:
        in_page = FakeClickable("#section-48")
        external = FakeClickable("/course/view.php?id=42")
        no_href = FakeClickable("")
        hidden = FakeClickable("#section-49", visible=False)
        page = FakeExpandPage([in_page, external, no_href, hidden])

        crawler = object.__new__(BoostcampCrawler)
        crawler.selectors = {
            "course_tab": ["fake-tab"],
            "section_toggle": [],
        }
        crawler.logger = logging.getLogger("campus_sync.tests.expand")
        crawler.logger.addHandler(logging.NullHandler())

        clicked = crawler._expand_course_sections(page)

        self.assertEqual(clicked, 2)
        self.assertEqual(in_page.clicks, 1)
        self.assertEqual(no_href.clicks, 1)
        self.assertEqual(external.clicks, 0)
        self.assertEqual(hidden.clicks, 0)
        self.assertEqual(page.waited, [250])


class ProseDeadlineTests(unittest.TestCase):
    NOW = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)

    def test_weekly_prose_rule_becomes_next_occurrence(self) -> None:
        prose = extract_prose_deadline(
            "Remise chaque dimanche à 23h55 de chaque semaine concernée.",
            TZ,
            now=self.NOW,
        )
        self.assertIsNotNone(prose)
        assert prose is not None
        self.assertEqual(prose.due, datetime(2026, 12, 13, 23, 55, tzinfo=TZ))
        self.assertIn("dimanche", prose.rule.lower())
        self.assertIn(prose.confidence, {"moyenne", "faible"})

    def test_weekly_wording_variants(self) -> None:
        cases = {
            "Dépôt toutes les semaines le vendredi à 18h.": datetime(
                2026, 12, 11, 18, 0, tzinfo=TZ
            ),
            "Dépôt le vendredi de chaque semaine à 18h.": datetime(
                2026, 12, 11, 18, 0, tzinfo=TZ
            ),
            "Every week on Friday at 18:00.": datetime(
                2026, 12, 11, 18, 0, tzinfo=TZ
            ),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                prose = extract_prose_deadline(text, TZ, now=self.NOW)
                self.assertIsNotNone(prose)
                self.assertEqual(prose.due, expected)

    def test_explicit_date_in_prose(self) -> None:
        prose = extract_prose_deadline(
            "À rendre avant le 15 décembre 2026 à 14h00.", TZ, now=self.NOW
        )
        self.assertIsNotNone(prose)
        self.assertEqual(prose.due, datetime(2026, 12, 15, 14, 0, tzinfo=TZ))

    def test_non_deadline_text_returns_none(self) -> None:
        self.assertIsNone(
            extract_prose_deadline(
                "Bienvenue dans ce cours. Bonne lecture !", TZ, now=self.NOW
            )
        )

    def test_week_label_detection(self) -> None:
        self.assertEqual(detect_week_label("Semaine 48 — Projet"), "W48")
        self.assertEqual(detect_week_label("Bloc W51"), "W51")
        self.assertEqual(detect_week_label("Week 7"), "W07")
        self.assertEqual(detect_week_label("Aucune semaine ici"), "")

    def test_apply_prose_fills_missing_due_only(self) -> None:
        assignment = Assignment(
            title="Projet",
            course="Communication",
            status="À faire",
        )
        apply_prose_deadline(
            assignment,
            "Remise chaque dimanche à 23h55 de chaque semaine concernée.",
            TZ,
            now=self.NOW,
        )
        self.assertEqual(
            assignment.due, datetime(2026, 12, 13, 23, 55, tzinfo=TZ)
        )
        self.assertTrue(assignment.due_has_time)
        self.assertTrue(assignment.deadline_rule)
        self.assertTrue(assignment.evidence)

        structured = Assignment(
            title="Projet",
            course="Communication",
            due=datetime(2026, 12, 12, 10, 0, tzinfo=TZ),
        )
        apply_prose_deadline(
            structured,
            "Remise chaque dimanche à 23h55.",
            TZ,
            now=self.NOW,
        )
        self.assertEqual(
            structured.due, datetime(2026, 12, 12, 10, 0, tzinfo=TZ)
        )

    def test_render_shows_rule_and_confidence(self) -> None:
        result = CrawlResult(
            courses=[],
            assignments=[
                Assignment(
                    title="Projet W48",
                    course="Communication",
                    due=datetime(2026, 12, 13, 23, 55, tzinfo=TZ),
                    due_has_time=True,
                    status="À faire",
                    section="W48",
                    week="W48",
                    deadline_rule="chaque dimanche à 23h55",
                    confidence="moyenne",
                    evidence="Remise chaque dimanche à 23h55.",
                )
            ],
        )
        cfg = SimpleNamespace(timezone_name="Europe/Paris")
        text = render_homework(result, cfg=cfg, now=self.NOW)
        self.assertIn("Règles de remise détectées", text)
        self.assertIn("chaque dimanche à 23h55", text)
        self.assertIn("Semaine / section", text)
        self.assertIn("🟡", text)


if __name__ == "__main__":
    unittest.main()
