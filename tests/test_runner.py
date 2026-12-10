"""Offline tests for the two-cadence Bash runner.

These tests never touch a real account: they replace the Python interpreter
with a tiny shell stub, so they only verify cadence wiring, locking/logging
paths and exit codes.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_loop.sh"

FAKE_PYTHON = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_LOG"
case "${2:-}" in
    sowebot) exit "${FAKE_SOWEBOT_EXIT:-0}" ;;
    all) exit "${FAKE_SYNC_EXIT:-0}" ;;
esac
exit 0
"""


@unittest.skipUnless(shutil.which("bash") and shutil.which("flock"), "bash/flock required")
class RunLoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.python = self.root / "fake-python"
        self.python.write_text(FAKE_PYTHON, encoding="utf-8")
        self.python.chmod(0o755)
        self.calls = self.root / "calls.log"
        self.run_log = self.root / "run_loop.log"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, **extra: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.update(
            {
                "CAMPUS_SYNC_ROOT": str(self.root),
                "PYTHON": str(self.python),
                "FAKE_LOG": str(self.calls),
                "RUN_LOOP_LOG_FILE": str(self.run_log),
            }
        )
        env.update(extra)
        return subprocess.run(
            [str(SCRIPT), "--once"],
            cwd=str(self.root),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_once_runs_sowebot_then_the_rest_and_exits_zero(self) -> None:
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].endswith("sowebot --notify"), calls[0])
        self.assertTrue(calls[1].endswith("all --skip-sowebot"), calls[1])
        self.assertIn("mode --once terminé", self.run_log.read_text(encoding="utf-8"))

    def test_once_still_runs_the_rest_and_reports_a_failure(self) -> None:
        result = self._run(FAKE_SOWEBOT_EXIT="7")
        self.assertEqual(result.returncode, 1)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 2)
        log = self.run_log.read_text(encoding="utf-8")
        self.assertIn("error sowebot (exit 7", log)
        self.assertIn("done sync", log)
        self.assertIn("mode --once terminé avec erreur(s)", log)

    def test_invalid_interval_is_rejected_before_running_anything(self) -> None:
        (self.root / ".env").write_text(
            "SOWEBOT_INTERVAL_SECONDS=5\n", encoding="utf-8"
        )
        result = self._run()
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.calls.exists())
        self.assertIn(
            "valeur invalide pour SOWEBOT_INTERVAL_SECONDS",
            self.run_log.read_text(encoding="utf-8"),
        )


if __name__ == "__main__":
    unittest.main()
