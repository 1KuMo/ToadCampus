"""Offline tests for Discord digest building, chunking and deduplication."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from campus_sync.discord import notify

TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 10, 9, 0, tzinfo=TZ)


def make_config(root: Path, *, webhook: str = "https://discord.test/hook") -> SimpleNamespace:
    data = root / "data"
    paths = SimpleNamespace(
        schedule_normalized_dir=data / "normalized" / "schedule",
        boostcamp_normalized_dir=data / "normalized" / "boostcamp",
        mail_normalized_dir=data / "normalized" / "mail",
        sowebot_normalized_dir=data / "normalized" / "sowebot",
        discord_state_file=data / "status" / "discord_last.json",
        discord_sowebot_state_file=data / "status" / "discord_sowebot_last.json",
        discord_mention_state_file=data / "status" / "discord_mentions.json",
    )
    for directory in (
        paths.schedule_normalized_dir,
        paths.boostcamp_normalized_dir,
        paths.mail_normalized_dir,
        paths.sowebot_normalized_dir,
        paths.discord_state_file.parent,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    discord = SimpleNamespace(
        enabled=True,
        configured=bool(webhook),
        webhook_url=webhook,
        bot_token="",
        channel_id="",
        sowebot_channel_id="1575450822660198482",
        mention_user_id="",
        notify_on_unchanged=False,
        timeout_seconds=5,
    )
    return SimpleNamespace(
        root=root,
        timezone=TZ,
        timezone_name="Europe/Paris",
        paths=paths,
        secrets=[],
        discord=discord,
    )


def write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


class DigestTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg = make_config(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_empty_digest_is_still_html(self) -> None:
        text = notify.build_digest(self.cfg, now=NOW)
        self.assertIn("Campus Sync", text)
        self.assertIn("Aucun changement", text)

    def test_sections_are_built_from_normalized_json(self) -> None:
        write_json(
            self.cfg.paths.schedule_normalized_dir / "latest.json",
            {
                "events": [
                    {
                        "title": "Mathématiques",
                        "start": "2026-12-10T14:00:00+01:00",
                        "all_day": False,
                        "room": "B204",
                    }
                ]
            },
        )
        write_json(
            self.cfg.paths.boostcamp_normalized_dir / "latest.json",
            {
                "assignments": [
                    {
                        "title": "Rapport",
                        "course": "Communication",
                        "due": "2026-12-11T23:55:00+01:00",
                        "status": "À faire",
                    }
                ]
            },
        )
        write_json(
            self.cfg.paths.mail_normalized_dir / "latest.json",
            {
                "messages": [
                    {
                        "subject": "Convocation examen",
                        "important": True,
                        "received_at": "2026-12-10T08:00:00+01:00",
                    }
                ]
            },
        )
        write_json(
            self.cfg.paths.sowebot_normalized_dir / "latest.json",
            {
                "active": [
                    {
                        "name": "Anglais",
                        "window_open": "2026-12-10T08:50:00+01:00",
                        "window_close": "2026-12-10T09:30:00+01:00",
                    }
                ],
                "upcoming_today": [],
            },
        )

        text = notify.build_digest(self.cfg, now=NOW)

        self.assertIn("Pointages ouverts", text)
        self.assertIn("Mathématiques", text)
        self.assertIn("Rapport", text)
        self.assertIn("Convocation examen", text)

    def test_schedule_section_is_grouped_and_cleaned(self) -> None:
        write_json(
            self.cfg.paths.schedule_normalized_dir / "latest.json",
            {
                "events": [
                    {
                        "title": "Design & Data Visualisation - JAAFAR ROUA - "
                        "Bch B1 Intelligence Artificielle Gr2 (inter) - CRS",
                        "start": "2026-12-11T08:30:00+01:00",
                        "end": "2026-12-11T10:30:00+01:00",
                        "all_day": False,
                        "room": "Salle EM224 (Laboratoire Electronique) - EIFFEL 1 (Meet-up)",
                        "teacher": "",
                    },
                    {
                        "title": "Front-End Web Development - Bch B1 Intelligence "
                        "Artificielle Gr2 (inter) - ELEARNING",
                        "start": "2026-12-10T17:30:00+01:00",
                        "end": "2026-12-10T19:30:00+01:00",
                        "all_day": False,
                        "room": "",
                    },
                ]
            },
        )

        text = notify.build_digest(self.cfg, now=NOW)

        self.assertIn("**Aujourd'hui · Jeudi 10 décembre**", text)
        self.assertIn("**Demain · Vendredi 11 décembre**", text)
        self.assertIn("`17:30–19:30` **Front-End Web Development**", text)
        self.assertIn("`08:30–10:30` **Design & Data Visualisation**", text)
        self.assertIn("_JAAFAR ROUA_", text)
        self.assertIn("📍 Salle EM224 (Laboratoire Electronique) · EIFFEL 1", text)
        self.assertIn("_E-learning_", text)
        self.assertNotIn("Bch B1", text)
        self.assertNotIn("CRS", text)

    def test_proton_mail_is_hidden_even_from_stale_normalized_data(self) -> None:
        write_json(
            self.cfg.paths.mail_normalized_dir / "latest.json",
            {
                "messages": [
                    {
                        "subject": "Get started with Proton Mail and increase your storage for free",
                        "sender_name": "Proton Mail",
                        "sender_email": "no-reply@notify.proton.me",
                        "important": True,
                        "received_at": "2026-12-10T08:00:00+01:00",
                    },
                    {
                        "subject": "Changement de salle",
                        "sender_name": "Scolarité",
                        "sender_email": "scolarite@example.test",
                        "important": True,
                        "received_at": "2026-12-10T07:00:00+01:00",
                    },
                ]
            },
        )
        text = notify.build_digest(self.cfg, now=NOW)
        self.assertIn("Changement de salle", text)
        self.assertNotIn("Proton Mail", text)
        self.assertNotIn("increase your storage", text)

    def test_priority_mail_pings_user_once_then_deduplicates(self) -> None:
        self.cfg.discord.mention_user_id = "<@123456789012345678>"
        write_json(
            self.cfg.paths.mail_normalized_dir / "latest.json",
            {
                "messages": [
                    {
                        "uid": "42",
                        "message_id": "<urgent@example.test>",
                        "subject": "Cours annulé demain",
                        "sender_name": "Scolarité",
                        "sender_email": "scolarite@example.test",
                        "received_at": "2026-12-10T08:00:00+01:00",
                        "important": True,
                        "priority": True,
                    }
                ]
            },
        )
        sent: list[str] = []

        def fake_post(cfg, text):
            sent.append(text)

        logger = SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)
        with patch.object(notify, "_post_webhook", fake_post):
            first = notify.deliver_digest(self.cfg, logger, force=True)
            second = notify.deliver_digest(self.cfg, logger)

        self.assertEqual(first, "envoyé")
        self.assertEqual(second, "inchangé")
        self.assertEqual(len(sent), 1)
        self.assertIn("<@123456789012345678>", sent[0])
        self.assertIn("Mail prioritaire", sent[0])
        self.assertIn("Cours annulé demain", sent[0])
        self.assertIn("🔴 Cours annulé demain", sent[0])
        state = json.loads(
            (self.cfg.paths.discord_mention_state_file).read_text(encoding="utf-8")
        )
        self.assertIn("<urgent@example.test>", state["notified_ids"])

    def test_priority_fallback_uses_importance_score(self) -> None:
        write_json(
            self.cfg.paths.mail_normalized_dir / "latest.json",
            {
                "messages": [
                    {
                        "uid": "old-format",
                        "subject": "Changement de salle",
                        "sender_name": "Scolarité",
                        "sender_email": "scolarite@example.test",
                        "received_at": "2026-12-10T08:00:00+01:00",
                        "important": True,
                        "importance": {"category": "schedule", "score": 7.5},
                    }
                ]
            },
        )
        text = notify.build_digest(self.cfg, now=NOW)
        self.assertIn("🔴 Changement de salle", text)

    def test_allowed_mentions_whitelists_only_configured_user(self) -> None:
        payload = notify._allowed_mentions(
            "Salut <@123> <@!456> <@789>", "<@123>"
        )
        self.assertEqual(payload["users"], ["123"])
        payload = notify._allowed_mentions("Salut <@456>", "123")
        self.assertEqual(payload, {"parse": []})
        self.assertEqual(notify._allowed_mentions("aucune mention", ""), {"parse": []})

    def test_old_and_remis_homework_is_hidden(self) -> None:
        write_json(
            self.cfg.paths.boostcamp_normalized_dir / "latest.json",
            {
                "assignments": [
                    {"title": "Ancien", "due": "2026-11-01T10:00:00+01:00"},
                    {"title": "Remis", "due": "2026-12-11T10:00:00+01:00", "status": "Remis"},
                    {"title": "Lointain", "due": "2027-01-20T10:00:00+01:00"},
                ]
            },
        )
        text = notify.build_digest(self.cfg, now=NOW)
        self.assertNotIn("Ancien", text)
        self.assertNotIn("Remis", text)
        self.assertNotIn("Lointain", text)

    def test_report_errors_are_included_and_redacted(self) -> None:
        self.cfg.secrets = ["super-secret"]
        report = SimpleNamespace(
            outcomes=[
                SimpleNamespace(
                    name="mail",
                    status="error",
                    message="échec super-secret",
                )
            ]
        )
        text = notify.build_digest(self.cfg, report=report, now=NOW)
        self.assertIn("Erreurs", text)
        self.assertIn("mail", text)
        self.assertNotIn("super-secret", text)

    def test_chunk_message_respects_limit(self) -> None:
        text = "\n".join(f"ligne {index} " + "x" * 50 for index in range(80))
        chunks = notify.chunk_message(text, limit=300)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 300)

    def test_digest_hash_is_stable(self) -> None:
        self.assertEqual(notify.digest_hash("abc"), notify.digest_hash("abc"))
        self.assertNotEqual(notify.digest_hash("abc"), notify.digest_hash("abd"))

    def test_digest_hash_ignores_header_timestamps(self) -> None:
        first = (
            "📚 **Campus Sync** — jeu. 10/12\n"
            "_Mis à jour à 09:00 (Europe/Paris)_\n\n"
            "**📝 Devoirs à rendre**\n- Rapport"
        )
        second = (
            "📚 **Campus Sync** — ven. 11/12\n"
            "_Mis à jour à 21:45 (Europe/Paris)_\n\n"
            "**📝 Devoirs à rendre**\n- Rapport"
        )
        changed = (
            "📚 **Campus Sync** — ven. 11/12\n"
            "_Mis à jour à 21:45 (Europe/Paris)_\n\n"
            "**📝 Devoirs à rendre**\n- Autre chose"
        )
        self.assertEqual(notify.digest_hash(first), notify.digest_hash(second))
        self.assertNotEqual(notify.digest_hash(first), notify.digest_hash(changed))

    def test_unchanged_digest_is_skipped_and_force_resends(self) -> None:
        sent: list[str] = []

        def fake_post(cfg, text):
            sent.append(text)

        logger = SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)
        with patch.object(notify, "_post_webhook", fake_post):
            first = notify.deliver_digest(self.cfg, logger, force=True)
            second = notify.deliver_digest(self.cfg, logger)
            forced = notify.deliver_digest(self.cfg, logger, force=True)

        self.assertEqual(first, "envoyé")
        self.assertEqual(second, "inchangé")
        self.assertEqual(forced, "envoyé")
        self.assertEqual(len(sent), 2)

    def test_unconfigured_discord_is_a_noop(self) -> None:
        cfg = make_config(self.root, webhook="")
        cfg.discord.configured = False
        logger = SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)
        self.assertEqual(notify.deliver_digest(cfg, logger), "non configuré")

    def test_sowebot_alert_routes_to_dedicated_channel_and_dedupes(self) -> None:
        self.cfg.discord.bot_token = "bot-token"
        self.cfg.discord.sowebot_channel_id = "1575450822660198482"
        write_json(
            self.cfg.paths.sowebot_normalized_dir / "latest.json",
            {
                "active": [
                    {
                        "name": "Anglais - JAAFAR ROUA - Bch B1 Intelligence "
                        "Artificielle Gr2 (inter) - CRS",
                        "window_open": "2026-12-10T08:50:00+01:00",
                        "window_close": "2026-12-10T09:30:00+01:00",
                        "place": "Salle EM224 - EIFFEL 1",
                    }
                ],
                "upcoming_today": [],
                "upcoming": [],
            },
        )
        sent: list[tuple[str, str]] = []

        def fake_post(cfg, text, channel_id):
            sent.append((text, channel_id))

        logger = SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)
        with patch.object(notify, "_post_bot_to", fake_post):
            first = notify.deliver_sowebot_alert(self.cfg, logger, force=True)
            second = notify.deliver_sowebot_alert(self.cfg, logger)
            forced = notify.deliver_sowebot_alert(self.cfg, logger, force=True)

        self.assertEqual(first, "envoyé")
        self.assertEqual(second, "inchangé")
        self.assertEqual(forced, "envoyé")
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(channel == "1575450822660198482" for _, channel in sent))
        self.assertIn("Pointage ouvert", sent[0][0])
        self.assertIn("Anglais", sent[0][0])
        self.assertNotIn("Bch B1", sent[0][0])

    def test_sowebot_alert_is_not_duplicated_with_a_webhook(self) -> None:
        self.cfg.discord.bot_token = ""
        logger = SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)
        with patch.object(notify, "_post_webhook") as webhook:
            result = notify.deliver_sowebot_alert(self.cfg, logger)
        self.assertIn("webhook", result)
        webhook.assert_not_called()

    def test_sowebot_alert_reports_token_errors(self) -> None:
        self.cfg.discord.bot_token = "bot-token"
        report = SimpleNamespace(
            outcomes=[
                SimpleNamespace(
                    name="sowebot",
                    status="error",
                    message="REFRESH_TOKEN expiré",
                )
            ]
        )
        text = notify.build_sowebot_alert(self.cfg, report=report, now=NOW)
        self.assertIn("Erreur SoWeSign", text)
        self.assertIn("REFRESH_TOKEN expiré", text)


if __name__ == "__main__":
    unittest.main()
