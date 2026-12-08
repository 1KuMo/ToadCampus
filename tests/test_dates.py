"""Offline tests for French/English date parsing and deadline selection."""

from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from campus_sync.utils.dates import (
    extract_date_candidates,
    find_deadline,
    format_deadline_fr,
    parse_iso_datetime,
    parse_loose_datetime,
)

TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=TZ)


class DateParsingTests(unittest.TestCase):
    def test_iso_datetime(self) -> None:
        candidates = extract_date_candidates("Rendu le 2026-12-15 14:30", TZ, now=NOW)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertTrue(candidate.has_time)
        self.assertEqual(candidate.when, datetime(2026, 12, 15, 14, 30, tzinfo=TZ))

    def test_french_long_date_with_14h(self) -> None:
        candidates = extract_date_candidates(
            "Vendredi 11 décembre 2026 à 14h", TZ, now=NOW
        )
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertTrue(candidate.has_time)
        self.assertEqual(candidate.when, datetime(2026, 12, 11, 14, 0, tzinfo=TZ))

    def test_numeric_date_with_time(self) -> None:
        candidates = extract_date_candidates("15/12/2026 09h30", TZ, now=NOW)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertTrue(candidate.has_time)
        self.assertEqual(candidate.when, datetime(2026, 12, 15, 9, 30, tzinfo=TZ))

    def test_relative_tomorrow_is_end_of_day(self) -> None:
        candidates = extract_date_candidates("À rendre demain", TZ, now=NOW)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertFalse(candidate.has_time)
        self.assertEqual(candidate.when, datetime(2026, 12, 9, 23, 59, tzinfo=TZ))

    def test_deadline_label_wins_over_opening_date(self) -> None:
        text = (
            "Ouverture le 1 décembre 2026 à 09h00\n"
            "Date limite : 15 décembre 2026 à 14h00"
        )
        candidate = find_deadline(text, TZ, now=NOW)
        self.assertIsNotNone(candidate)
        assert candidate is not None
        self.assertEqual(candidate.when, datetime(2026, 12, 15, 14, 0, tzinfo=TZ))
        self.assertIn("15 décembre 2026", format_deadline_fr(candidate))

    def test_iso_utc_is_converted_to_paris(self) -> None:
        parsed = parse_iso_datetime("2026-12-15T14:30:00Z", TZ)
        self.assertEqual(parsed, datetime(2026, 12, 15, 15, 30, tzinfo=TZ))

    def test_iso_date_only(self) -> None:
        parsed = parse_iso_datetime("2026-12-15", TZ)
        self.assertEqual(parsed, datetime(2026, 12, 15, 0, 0, tzinfo=TZ))

    def test_no_false_positive_without_date(self) -> None:
        self.assertEqual(extract_date_candidates("Aucune date ici", TZ, now=NOW), [])

    def test_loose_datetime_accepts_human_text(self) -> None:
        parsed = parse_loose_datetime("échéance le 20 janvier 2027", TZ, now=NOW)
        self.assertEqual(parsed, datetime(2027, 1, 20, 23, 59, tzinfo=TZ))


if __name__ == "__main__":
    unittest.main()
