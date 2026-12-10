"""Offline tests for deterministic email importance scoring."""

from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from campus_sync.config import MailConfig
from campus_sync.mail.importance import classify_email
from campus_sync.mail.models import FetchedEmail

TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=TZ)


def mail_config(**overrides) -> MailConfig:
    values = {
        "host": "127.0.0.1",
        "port": 1143,
        "ssl_mode": "starttls",
        "tls_verify": False,
        "user": "student@example.test",
        "password": "secret",
        "mailbox": "INBOX",
        "lookback_days": 7,
        "unread_only": False,
        "max_messages": 50,
        "sender_hints": [],
        "require_sender_hint": False,
        "min_score": 3.0,
    }
    values.update(overrides)
    return MailConfig(**values)


def email(
    subject: str,
    body: str,
    *,
    sender_name: str = "Scolarité",
    sender_email: str = "scolarite@example.test",
) -> FetchedEmail:
    return FetchedEmail(
        uid="1",
        message_id="<1@example.test>",
        subject=subject,
        sender_name=sender_name,
        sender_email=sender_email,
        recipients="student@example.test",
        received_at=NOW,
        body_text=body,
        raw_html=f"<p>{body}</p>",
    )


class ImportanceTests(unittest.TestCase):
    def test_newsletter_is_ignored(self) -> None:
        result = classify_email(
            email(
                "Newsletter du campus",
                "Découvrez cette semaine nos offres et promotions.",
            ),
            mail_config(),
            TZ,
            now=NOW,
        )
        self.assertIsNone(result)

    def test_room_change_is_retained(self) -> None:
        result = classify_email(
            email(
                "Changement de salle",
                "Le cours de demain est déplacé en salle B204.",
            ),
            mail_config(),
            TZ,
            now=NOW,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.category_key, "schedule")
        self.assertIn("emploi du temps", result.action.lower())

    def test_deadline_is_extracted(self) -> None:
        result = classify_email(
            email(
                "Remise du rapport",
                "Merci de déposer le rapport avant le 15 décembre 2026 à 14h00.",
            ),
            mail_config(),
            TZ,
            now=NOW,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.category_key, "deadline")
        self.assertIsNotNone(result.deadline)
        assert result.deadline is not None
        self.assertEqual(
            result.deadline.when,
            datetime(2026, 12, 15, 14, 0, tzinfo=TZ),
        )

    def test_exam_is_retained_with_deadline(self) -> None:
        result = classify_email(
            email(
                "Convocation examen",
                "L'examen de mathématiques aura lieu le 18 décembre 2026 "
                "à 9h en amphi A.",
            ),
            mail_config(),
            TZ,
            now=NOW,
        )
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.category_key, "exam")
        self.assertIsNotNone(result.deadline)

    def test_sender_hint_is_required_when_configured(self) -> None:
        config = mail_config(
            require_sender_hint=True,
            sender_hints=["scolarite"],
        )
        ignored = classify_email(
            email(
                "Changement de salle",
                "Le cours est déplacé en salle B204.",
                sender_name="Newsletter",
                sender_email="news@example.test",
            ),
            config,
            TZ,
            now=NOW,
        )
        self.assertIsNone(ignored)

        kept = classify_email(
            email(
                "Changement de salle",
                "Le cours est déplacé en salle B204.",
                sender_name="Scolarité",
                sender_email="scolarite@example.test",
            ),
            config,
            TZ,
            now=NOW,
        )
        self.assertIsNotNone(kept)
        assert kept is not None
        self.assertTrue(kept.sender_hint)

    def test_proton_system_notice_is_never_important(self) -> None:
        results = [
            classify_email(
                email(
                    "Get started with Proton Mail and increase your storage for free",
                    "Upgrade now and discover the mobile app.",
                    sender_name="Proton Mail",
                    sender_email="no-reply@notify.proton.me",
                ),
                mail_config(),
                TZ,
                now=NOW,
            ),
            classify_email(
                email(
                    "Changement de salle",
                    "Le cours est déplacé en salle B204.",
                    sender_name="Proton Team",
                    sender_email="team@protonmail.com",
                ),
                mail_config(),
                TZ,
                now=NOW,
            ),
        ]
        self.assertEqual(results, [None, None])

    def test_a_school_mail_mentioning_proton_is_kept(self) -> None:
        result = classify_email(
            email(
                "Changement de salle",
                "Le cours est déplacé en salle B204 ; votre compte Proton reste actif.",
                sender_name="Scolarité",
                sender_email="scolarite@example.test",
            ),
            mail_config(),
            TZ,
            now=NOW,
        )
        self.assertIsNotNone(result)

    def test_high_threshold_filters_everything(self) -> None:
        result = classify_email(
            email("Changement de salle", "Le cours est en salle B204."),
            mail_config(min_score=50),
            TZ,
            now=NOW,
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
