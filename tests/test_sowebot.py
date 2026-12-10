"""Offline tests for the read-only SoWeSign integration.

The fake session mimics the tiny ``requests`` surface used by
:class:`SowebotClient`: ``get`` and ``post`` returning objects with
``status_code`` and ``json()``.
"""

from __future__ import annotations

import logging
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from campus_sync.config import SowebotConfig
from campus_sync.errors import AuthenticationError
from campus_sync.sowebot.client import SowebotClient, matches_course_type
from campus_sync.sowebot.models import AttendanceCourse, AttendanceSnapshot
from campus_sync.sowebot.render import render_sowebot
from campus_sync.sowebot.service import build_snapshot

TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 10, 10, 0, tzinfo=TZ)


def sowebot_config(**overrides) -> SowebotConfig:
    values = {
        "enabled": True,
        "access_token": "access-token",
        "refresh_token": "refresh-token",
        "api_url": "https://sowesign.test/future-courses",
        "refresh_url": "https://sowesign.test/refresh",
        "course_types": ["ELEARNING", "CONFERENCE"],
        "timeout_seconds": 5,
        "persist_refresh": False,
        "env_file": Path("/tmp/campus-sync-test.env"),
        "lookahead_days": 7,
    }
    values.update(overrides)
    return SowebotConfig(**values)


class FakeResponse:
    def __init__(self, status_code: int, payload=None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, *, gets=None, posts=None) -> None:
        self._gets = list(gets or [])
        self._posts = list(posts or [])
        self.get_calls: list[dict] = []
        self.post_calls: list[dict] = []

    def get(self, url, headers=None, timeout=None):
        self.get_calls.append({"url": url, "headers": headers, "timeout": timeout})
        return self._gets.pop(0)

    def post(self, url, json=None, headers=None, timeout=None):
        self.post_calls.append({"url": url, "headers": headers, "timeout": timeout})
        return self._posts.pop(0)


def raw_course(**overrides) -> dict:
    values = {
        "id": 7,
        "name": "Anglais en ligne",
        "date": "2026-12-10",
        "start": "14:00",
        "end": "16:00",
        "openingDelay": 10,
        "closingDelay": 30,
        "data": {"data7": "ELEARNING"},
        "place": {"name": "Visioconférence"},
    }
    values.update(overrides)
    return values


class ParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger("campus_sync.tests.sowebot")
        self.logger.addHandler(logging.NullHandler())

    def test_parse_course_computes_window(self) -> None:
        session = FakeSession(gets=[FakeResponse(200, [raw_course()])])
        client = SowebotClient(sowebot_config(), self.logger, session=session)

        courses = client.fetch_courses(TZ)

        self.assertEqual(len(courses), 1)
        course = courses[0]
        self.assertEqual(course.category, "ELEARNING")
        self.assertEqual(course.place, "Visioconférence")
        self.assertEqual(course.start, datetime(2026, 12, 10, 14, 0, tzinfo=TZ))
        self.assertEqual(
            course.window_open, datetime(2026, 12, 10, 13, 50, tzinfo=TZ)
        )
        self.assertEqual(
            course.window_close, datetime(2026, 12, 10, 14, 30, tzinfo=TZ)
        )
        self.assertEqual(session.get_calls[0]["headers"]["Authorization"], "Bearer access-token")

    def test_invalid_row_is_skipped(self) -> None:
        session = FakeSession(
            gets=[FakeResponse(200, [raw_course(date=""), raw_course(name="")])]
        )
        client = SowebotClient(sowebot_config(), self.logger, session=session)
        self.assertEqual(client.fetch_courses(TZ), [])

    def test_missing_tokens_fail_loudly(self) -> None:
        client = SowebotClient(
            sowebot_config(access_token="", refresh_token=""),
            self.logger,
            session=FakeSession(),
        )
        with self.assertRaises(AuthenticationError):
            client.fetch_courses(TZ)

    def test_refresh_on_401_then_retry(self) -> None:
        session = FakeSession(
            gets=[FakeResponse(401), FakeResponse(200, [raw_course()])],
            posts=[
                FakeResponse(
                    200,
                    {"token": "new-access", "refreshToken": "new-refresh"},
                )
            ],
        )
        client = SowebotClient(sowebot_config(), self.logger, session=session)

        courses = client.fetch_courses(TZ)

        self.assertEqual(len(courses), 1)
        self.assertEqual(client.access_token, "new-access")
        self.assertEqual(client.refresh_token, "new-refresh")
        self.assertEqual(len(session.post_calls), 1)
        self.assertEqual(
            session.get_calls[1]["headers"]["Authorization"], "Bearer new-access"
        )

    def test_only_refresh_token_refreshes_before_get(self) -> None:
        session = FakeSession(
            gets=[FakeResponse(200, [raw_course()])],
            posts=[FakeResponse(201, {"token": "fresh", "refresh_token": "r2"})],
        )
        client = SowebotClient(
            sowebot_config(access_token=""), self.logger, session=session
        )

        client.fetch_courses(TZ)

        self.assertEqual(len(session.post_calls), 1)
        self.assertEqual(
            session.get_calls[0]["headers"]["Authorization"], "Bearer fresh"
        )

    def test_expired_refresh_token_is_authentication_error(self) -> None:
        session = FakeSession(
            gets=[FakeResponse(401)],
            posts=[FakeResponse(401)],
        )
        client = SowebotClient(sowebot_config(), self.logger, session=session)

        with self.assertRaises(AuthenticationError):
            client.fetch_courses(TZ)


class SnapshotTests(unittest.TestCase):
    def course(self, start_hour: int, *, opening: int = 15, closing: int = 30) -> AttendanceCourse:
        start = NOW.replace(hour=start_hour, minute=0)
        return AttendanceCourse(
            id=str(start_hour),
            name=f"Cours {start_hour}h",
            date=start.date(),
            start=start,
            end=start + timedelta(hours=1),
            category="ELEARNING",
            opening=timedelta(minutes=opening),
            closing=timedelta(minutes=closing),
        )

    def test_snapshot_classifies_active_today_upcoming_and_past(self) -> None:
        courses = [
            self.course(10),  # window 09:45 -> 10:30, open at 10:00
            self.course(14),  # later today
            self.course(8),  # window closed at 08:30
        ]
        tomorrow = NOW.replace(day=11, hour=9, minute=0)
        courses.append(
            AttendanceCourse(
                id="tomorrow",
                name="Cours demain",
                date=tomorrow.date(),
                start=tomorrow,
                end=tomorrow + timedelta(hours=1),
                category="CONFERENCE",
                opening=timedelta(minutes=10),
                closing=timedelta(minutes=20),
            )
        )

        snapshot = build_snapshot(
            courses,
            now=NOW,
            lookahead_days=7,
            course_types=["ELEARNING", "CONFERENCE"],
        )

        self.assertEqual([c.name for c in snapshot.active], ["Cours 10h"])
        self.assertEqual([c.name for c in snapshot.upcoming_today], ["Cours 14h"])
        self.assertEqual([c.name for c in snapshot.upcoming], ["Cours demain"])
        self.assertEqual([c.name for c in snapshot.past], ["Cours 8h"])

    def test_snapshot_filters_unwatched_categories_and_horizon(self) -> None:
        far = NOW + timedelta(days=30)
        courses = [
            self.course(14),
            AttendanceCourse(
                id="far",
                name="Trop loin",
                date=far.date(),
                start=far,
                end=far + timedelta(hours=1),
                category="ELEARNING",
                opening=timedelta(0),
                closing=timedelta(0),
            ),
            AttendanceCourse(
                id="exam",
                name="Examen",
                date=NOW.date(),
                start=NOW.replace(hour=15, minute=0),
                end=NOW.replace(hour=16, minute=0),
                category="EXAM",
                opening=timedelta(0),
                closing=timedelta(0),
            ),
        ]

        snapshot = build_snapshot(
            courses,
            now=NOW,
            lookahead_days=7,
            course_types=["ELEARNING"],
        )

        names = {c.name for c in snapshot.upcoming_today + snapshot.upcoming}
        self.assertIn("Cours 14h", names)
        self.assertNotIn("Trop loin", names)
        self.assertNotIn("Examen", names)

    def test_course_type_matching_is_accent_insensitive(self) -> None:
        course = self.course(14)
        course.category = "E-LEARNING"
        self.assertTrue(matches_course_type(course, ["elearning"]))
        self.assertFalse(matches_course_type(course, ["conference"]))
        self.assertTrue(matches_course_type(course, []))

    def test_render_explains_it_never_signs(self) -> None:
        snapshot = AttendanceSnapshot(generated_at=NOW, active=[self.course(10)])
        text = render_sowebot(
            snapshot,
            timezone_name="Europe/Paris",
            course_types=["ELEARNING", "CONFERENCE"],
        )
        self.assertIn("ne signe jamais", text)
        self.assertIn("Fenêtre ouverte", text)
        self.assertIn("ouvert maintenant", text)


if __name__ == "__main__":
    unittest.main()
