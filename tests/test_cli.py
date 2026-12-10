"""Offline tests for CLI parsing of the two-cadence runner helpers."""

from __future__ import annotations

import unittest

from campus_sync.cli import build_parser


class CliTests(unittest.TestCase):
    def test_all_can_skip_sowebot(self) -> None:
        args = build_parser().parse_args(["all", "--skip-sowebot"])
        self.assertEqual(args.command, "all")
        self.assertTrue(args.skip_sowebot)

    def test_sowebot_can_notify_without_the_main_digest(self) -> None:
        args = build_parser().parse_args(["sowebot", "--notify"])
        self.assertEqual(args.command, "sowebot")
        self.assertTrue(args.notify)


if __name__ == "__main__":
    unittest.main()
