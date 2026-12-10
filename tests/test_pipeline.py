"""Offline tests for the watch loop's fail-fast behavior."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from campus_sync import pipeline
from campus_sync.status import ModuleOutcome, StatusReport

TZ = ZoneInfo("Europe/Paris")


class FakeLogger:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.infos: list[str] = []

    def info(self, message, *args, **kwargs) -> None:
        self.infos.append(message % args if args else message)

    def error(self, message, *args, **kwargs) -> None:
        self.errors.append(message % args if args else message)

    def warning(self, message, *args, **kwargs) -> None:
        pass


def make_config() -> SimpleNamespace:
    return SimpleNamespace(
        timezone=TZ,
        timezone_name="Europe/Paris",
        secrets=[],
        watch=SimpleNamespace(interval_seconds=900),
    )


class WatchTests(unittest.TestCase):
    def test_fatal_outcome_stops_the_loop(self) -> None:
        report = StatusReport(
            outcomes=[
                ModuleOutcome(
                    name="boostcamp",
                    status="error",
                    message="2FA requise",
                    fatal=True,
                )
            ]
        )
        logger = FakeLogger()
        with patch.object(pipeline, "execute_modules", return_value=report) as run:
            code = pipeline.run_watch(make_config(), logger, max_runs=5)

        self.assertEqual(code, 2)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(any("Boostcamp" in message for message in logger.errors))

    def test_non_fatal_outcomes_keep_running_until_max_runs(self) -> None:
        report = StatusReport(
            outcomes=[ModuleOutcome(name="mail", status="ok", message="ok")]
        )
        logger = FakeLogger()
        with patch.object(pipeline, "execute_modules", return_value=report) as run, patch.object(
            pipeline.time, "sleep"
        ) as sleep:
            code = pipeline.run_watch(make_config(), logger, max_runs=3)

        self.assertEqual(code, 0)
        self.assertEqual(run.call_count, 3)
        self.assertEqual(sleep.call_count, 2)


if __name__ == "__main__":
    unittest.main()
