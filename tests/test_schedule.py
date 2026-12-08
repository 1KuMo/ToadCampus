"""Offline tests for iCal expansion, timezones and metadata extraction."""

from __future__ import annotations

import logging
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from campus_sync.config import ScheduleConfig
from campus_sync.schedule.normalize import group_by_day, parse_calendar

TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 8, 8, 0, tzinfo=TZ)

ICS_LINES = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//campus-sync tests//FR",
    "CALSCALE:GREGORIAN",
    "BEGIN:VEVENT",
    "UID:weekly-1",
    "DTSTART:20261208T130000Z",
    "DTEND:20261208T150000Z",
    "RRULE:FREQ=WEEKLY;COUNT=2",
    "SUMMARY:Mathématiques",
    "LOCATION:Salle B204",
    r"DESCRIPTION:Enseignant : M. Dupont\nApporter la calculatrice",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:exam-1",
    "DTSTART;VALUE=DATE:20261218",
    "DTEND;VALUE=DATE:20261219",
    "SUMMARY:Examen final",
    "DESCRIPTION:Salle : Amphi A",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:english-1",
    "DTSTART:20261209T130000Z",
    "DTEND:20261209T150000Z",
    "SUMMARY:Anglais",
    "LOCATION:Room C101",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:cancelled-1",
    "DTSTART:20261210T080000Z",
    "DTEND:20261210T100000Z",
    "SUMMARY:Cours annulé",
    "STATUS:CANCELLED",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:outside-1",
    "DTSTART:20270105T130000Z",
    "DTEND:20270105T150000Z",
    "SUMMARY:Hors fenêtre",
    "END:VEVENT",
    "END:VCALENDAR",
]
ICS = ("\r\n".join(ICS_LINES) + "\r\n").encode("utf-8")


class ScheduleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger("campus_sync.tests.schedule")
        self.logger.addHandler(logging.NullHandler())
        self.config = ScheduleConfig(ical_url="https://example.test/calendar.ics", days_ahead=14)

    def parse(self):
        return parse_calendar(
            ICS,
            config=self.config,
            timezone=TZ,
            logger=self.logger,
            now=NOW,
        )

    def test_window_is_current_and_next_week(self) -> None:
        _, start, end = self.parse()
        self.assertEqual(start.date().isoformat(), "2026-12-08")
        self.assertEqual(end.date().isoformat(), "2026-12-22")

    def test_recurrence_timezone_and_metadata(self) -> None:
        events, _, _ = self.parse()
        maths = sorted(
            (event for event in events if event.title == "Mathématiques"),
            key=lambda event: event.start,
        )
        self.assertEqual(len(maths), 2)
        self.assertEqual(maths[0].start, datetime(2026, 12, 8, 14, 0, tzinfo=TZ))
        self.assertEqual(maths[1].start, datetime(2026, 12, 15, 14, 0, tzinfo=TZ))
        self.assertEqual(maths[0].room, "Salle B204")
        self.assertEqual(maths[0].teacher, "M. Dupont")
        self.assertIn("calculatrice", maths[0].notes)

    def test_all_day_event(self) -> None:
        events, _, _ = self.parse()
        exam = next(event for event in events if event.title == "Examen final")
        self.assertTrue(exam.all_day)
        self.assertEqual(exam.start.date().isoformat(), "2026-12-18")
        self.assertEqual(exam.room, "Salle : Amphi A")

    def test_utc_event_is_converted(self) -> None:
        events, _, _ = self.parse()
        english = next(event for event in events if event.title == "Anglais")
        self.assertEqual(english.start.hour, 14)

    def test_cancelled_status_and_out_of_window_filter(self) -> None:
        events, _, _ = self.parse()
        titles = {event.title for event in events}
        self.assertIn("Cours annulé", titles)
        self.assertNotIn("Hors fenêtre", titles)
        cancelled = next(event for event in events if event.title == "Cours annulé")
        self.assertTrue(cancelled.cancelled)

    def test_group_by_day(self) -> None:
        events, _, _ = self.parse()
        grouped = group_by_day(events)
        self.assertIn(datetime(2026, 12, 8, tzinfo=TZ).date(), grouped)
        self.assertGreaterEqual(len(grouped[datetime(2026, 12, 8, tzinfo=TZ).date()]), 1)


if __name__ == "__main__":
    unittest.main()
