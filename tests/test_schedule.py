"""Offline tests for iCal expansion, timezones and metadata extraction."""

from __future__ import annotations

import logging
import unittest
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from campus_sync.config import ScheduleConfig
from campus_sync.schedule.models import ScheduleEvent
from campus_sync.schedule.normalize import group_by_day, parse_calendar
from campus_sync.schedule.render import render_schedule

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


class RenderTests(unittest.TestCase):
    NOW = datetime(2026, 12, 10, 13, 0, tzinfo=TZ)

    def event(self, title, start_hour, end_hour, **overrides) -> ScheduleEvent:
        values = {
            "uid": title,
            "title": title,
            "start": datetime(2026, 12, 10, start_hour, tzinfo=TZ),
            "end": (
                datetime(2026, 12, 10, end_hour, tzinfo=TZ)
                if end_hour is not None
                else None
            ),
            "all_day": False,
        }
        values.update(overrides)
        return ScheduleEvent(**values)

    def render(self, events) -> str:
        return render_schedule(
            events,
            cfg=SimpleNamespace(timezone_name="Europe/Paris"),
            window_start=datetime(2026, 12, 8, tzinfo=TZ),
            window_end=datetime(2026, 12, 22, tzinfo=TZ),
            now=self.NOW,
        )

    def test_groups_by_day_and_marks_current_state(self) -> None:
        text = self.render(
            [
                self.event("Mathématiques", 10, 12, room="B204"),
                self.event("Physique", 12, 14, room="Labo"),
                self.event("Anglais", 14, 16, room="C101"),
            ]
        )

        self.assertIn("## Semaine 50", text)
        self.assertIn("### Jeudi 10 décembre · **aujourd'hui**", text)
        self.assertIn("⚪ terminé", text)
        self.assertIn("🟢 **en cours**", text)
        self.assertIn("**Prochain :**", text)
        self.assertIn("`10:00–12:00`", text)
        body = text[text.index("### Jeudi") :]
        maths = body.index("Mathématiques")
        physique = body.index("Physique")
        anglais = body.index("Anglais")
        self.assertLess(maths, physique)
        self.assertLess(physique, anglais)

    def test_details_teacher_and_cancelled(self) -> None:
        text = self.render(
            [
                self.event(
                    "Cours annulé",
                    14,
                    16,
                    teacher="M. Dupont",
                    cancelled=True,
                    notes="Salle changée",
                ),
                self.event("Examen final", 0, None, all_day=True, room="Amphi A"),
            ]
        )

        self.assertIn("~~Cours annulé~~", text)
        self.assertIn("🚫 **annulé**", text)
        self.assertIn("_M. Dupont_", text)
        self.assertIn("**Notes :** Salle changée", text)
        self.assertIn("`Journée`", text)
        self.assertIn("Examen / évaluation", text)

    def test_cohort_and_type_suffixes_are_cleaned(self) -> None:
        text = self.render(
            [
                self.event(
                    "Design & Data Visualisation - JAAFAR ROUA - "
                    "Bch B1 Intelligence Artificielle Gr2 (inter) - CRS",
                    8,
                    10,
                    room="Salle EM224 (Laboratoire Electronique) - EIFFEL 1 (Meet-up)",
                    notes=(
                        "Matière : Design & Data Visualisation\n"
                        "TD : Bch B1 Intelligence Artificielle Gr2 (inter)\n"
                        "Type : CRS\n"
                        "Contenu pédagogique de cette séance :\n"
                        "contenu\n"
                        "Appel en ligne\n"
                        "SoWeSign avec le code établissement 7705\n"
                        "Svp, ajoutez vos documents ici..."
                    ),
                )
            ]
        )

        self.assertIn("**Design & Data Visualisation**", text)
        self.assertIn("_JAAFAR ROUA_", text)
        self.assertIn("📍 Salle EM224 (Laboratoire Electronique) · EIFFEL 1", text)
        self.assertNotIn("Bch B1", text)
        self.assertNotIn("CRS", text)
        self.assertNotIn("SoWeSign avec", text)
        self.assertNotIn("Svp, ajoutez", text)

    def test_type_is_shown_when_it_is_not_a_plain_course(self) -> None:
        text = self.render(
            [
                self.event(
                    "Front-End Web Development - Bch B1 Intelligence Artificielle "
                    "Gr2 (inter) - ELEARNING",
                    17,
                    19,
                )
            ]
        )
        self.assertIn("**Front-End Web Development**", text)
        self.assertIn("**Type :** E-learning", text)
        self.assertNotIn("Bch B1", text)

    def test_empty_window_message(self) -> None:
        text = self.render([])
        self.assertIn("Aucun cours dans la fenêtre", text)


if __name__ == "__main__":
    unittest.main()
