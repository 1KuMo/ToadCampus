"""Deterministic importance scoring for school email.

No LLM is involved. Each category has weighted French/English keyword
patterns; subject hits count double. The result explains why a message was
kept and what action it seems to require.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from ..config import MailConfig
from ..utils.dates import DateCandidate, find_deadline
from ..utils.text import (
    first_sentence_with,
    meaningful_excerpt,
    split_sentences,
    strip_accents,
    truncate,
)
from .models import FetchedEmail, ImportantEmail
from .normalize import is_proton_system_email, sender_matches_hints


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    why: str
    action: str
    weight: float
    patterns: tuple[str, ...]


RULES: tuple[Rule, ...] = (
    Rule(
        key="urgent",
        label="Urgent",
        why="Le message signale une urgence ou demande une réaction rapide.",
        action="Lire le message et agir aujourd'hui si nécessaire.",
        weight=2.5,
        patterns=(
            "urgent", "urgence", "important", "attention", "rappel",
            "action requise", "obligatoire", "impératif", "imperatif",
            "dernier délai", "dernier delai", "dès que possible",
            "des que possible", "asap", "immediately", "required",
            "mandatory", "action required",
        ),
    ),
    Rule(
        key="deadline",
        label="Échéance / remise",
        why="Une remise ou une démarche a une date limite.",
        action="Planifier la remise avant l'échéance indiquée.",
        weight=3.0,
        patterns=(
            "date limite", "deadline", "échéance", "echeance", "à rendre",
            "a rendre", "rendre avant", "remise", "remettre", "déposer",
            "deposer", "soumettre", "au plus tard", "due date", "due by",
            "submit by", "submission", "turn in", "hand in",
        ),
    ),
    Rule(
        key="exam",
        label="Examen / évaluation",
        why="Une évaluation ou un examen demande une préparation et parfois une convocation.",
        action="Confirmer la date, l'horaire, la salle et le matériel autorisé.",
        weight=3.0,
        patterns=(
            "examen", "examens", "partiel", "partiels", "contrôle continu",
            "controle continu", "évaluation", "evaluation", "rattrapage",
            "soutenance", "convocation", "épreuve", "epreuve", "qcm",
            "exam", "midterm", "final exam", "assessment", "quiz",
        ),
    ),
    Rule(
        key="schedule",
        label="Emploi du temps / salle",
        why="Un changement d'horaire, de salle ou d'organisation peut affecter votre présence.",
        action="Vérifier l'emploi du temps et noter le changement.",
        weight=3.0,
        patterns=(
            "changement de salle", "changement d'horaire", "changement d'emploi du temps",
            "emploi du temps", "edt", "salle", "cours annulé", "cours annule",
            "cours reporté", "cours reporte", "cours déplacé", "cours deplace",
            "horaire", "reporté", "reporte", "décalé", "decale",
            "schedule change", "room change", "class cancelled",
            "class canceled", "class moved", "timetable",
        ),
    ),
    Rule(
        key="admin",
        label="Administration / scolarité",
        why="Une démarche administrative peut bloquer votre dossier si elle est ignorée.",
        action="Vérifier les pièces demandées et compléter la démarche.",
        weight=3.0,
        patterns=(
            "inscription", "réinscription", "reinscription", "scolarité",
            "scolarite", "administration", "paiement", "frais de scolarité",
            "frais de scolarite", "attestation", "certificat", "bourse",
            "stage", "convention", "carte étudiante", "carte etudiante",
            "dossier", "justificatif", "absence", "absences", "registrar",
            "tuition", "enrollment", "enrolment", "administrative",
        ),
    ),
    Rule(
        key="task",
        label="Tâche demandée",
        why="Le message contient une demande concrète à réaliser.",
        action="Identifier la demande et la traiter.",
        weight=2.0,
        patterns=(
            "merci de", "veuillez", "il faut", "vous devez", "doit",
            "doivent", "compléter", "completer", "remplir", "signer",
            "confirmer", "répondre", "repondre", "envoyer", "apporter",
            "participer", "bring", "complete", "fill", "sign", "confirm",
            "reply", "send", "register", "pay",
        ),
    ),
)

PRIORITY_ORDER = {rule.key: index for index, rule in enumerate(RULES)}
ACTION_HINTS = (
    "merci de", "veuillez", "il faut", "vous devez", "doit", "doivent",
    "avant le", "avant", "rendre", "remettre", "soumettre", "déposer",
    "deposer", "envoyer", "signer", "confirmer", "répondre", "repondre",
    "apporter", "participer", "compléter", "completer", "remplir",
    "bring", "submit", "complete", "confirm", "register", "pay",
    "contact", "présentez", "presentez",
)
# Polite closings are not actions, even though they contain "merci de".
LOW_VALUE_SENTENCES = (
    "merci de votre attention", "merci de votre comprehension",
    "merci de votre compréhension", "merci d'avance", "merci davance",
    "cordialement", "bien cordialement", "bien a vous", "bien à vous",
    "bonne journee", "bonne journée", "bonne soiree", "bonne soirée",
    "merci", "best regards", "regards", "thanks", "thank you",
)
_NORMALIZED_RULES = tuple(
    (rule, tuple(strip_accents(pattern) for pattern in rule.patterns))
    for rule in RULES
)


def _sentence(value: str, pattern: str, limit: int = 300) -> str:
    found = first_sentence_with(value, (pattern,), limit=limit)
    return found.strip(" -•\t")


def _action_sentence(value: str, limit: int = 300) -> str:
    for sentence in split_sentences(value):
        cleaned = sentence.strip(" -•\t")
        normalized = strip_accents(cleaned).strip(" .!?;:")
        if len(cleaned) < 15 or normalized in LOW_VALUE_SENTENCES:
            continue
        if any(
            len(phrase) > 10 and phrase in normalized
            for phrase in LOW_VALUE_SENTENCES
        ):
            continue
        if any(strip_accents(hint) in normalized for hint in ACTION_HINTS):
            return truncate(cleaned, limit)
    return ""


def classify_email(
    email: FetchedEmail,
    config: MailConfig,
    timezone: ZoneInfo,
    *,
    now: datetime | None = None,
) -> ImportantEmail | None:
    subject = strip_accents(email.subject)
    body = strip_accents(email.body_text[:12000])
    if is_proton_system_email(
        email.sender_email,
        email.sender_name,
        email.subject,
        email.body_text,
    ):
        return None
    hint_match = sender_matches_hints(
        config.sender_hints,
        sender_name=email.sender_name,
        sender_email=email.sender_email,
        subject=email.subject,
        body=email.body_text,
    )

    if config.require_sender_hint and not hint_match:
        return None

    points_by_rule: dict[str, float] = {}
    matched_rules: list[Rule] = []
    for rule, patterns in _NORMALIZED_RULES:
        subject_hits = sum(1 for pattern in patterns if pattern in subject)
        body_hits = sum(1 for pattern in patterns if pattern in body)
        if not subject_hits and not body_hits:
            continue
        points = 0.0
        if subject_hits:
            points += rule.weight * 2 + min(rule.weight, (subject_hits - 1) * 0.5)
        if body_hits:
            points += rule.weight + min(rule.weight * 0.5, (body_hits - 1) * 0.25)
        points_by_rule[rule.key] = points
        matched_rules.append(rule)

    score = sum(points_by_rule.values())
    if hint_match:
        score += 1.0
    if score < config.min_score:
        return None

    primary = max(
        matched_rules,
        key=lambda rule: (points_by_rule[rule.key], -PRIORITY_ORDER[rule.key]),
    )

    deadline: DateCandidate | None = find_deadline(
        f"{email.subject}\n{email.body_text}", timezone, now=now
    )

    action = _action_sentence(email.body_text, limit=300)
    if not action:
        # Use the sentence around the primary category keyword as a fallback.
        action = _sentence(email.body_text, primary.patterns[0], limit=300)
    if not action:
        action = primary.action

    why = primary.why
    if matched_rules and primary.key not in {"urgent", "deadline"}:
        others = [rule.label for rule in matched_rules if rule.key != primary.key]
        if others:
            why += f" Thèmes détectés : {', '.join(others[:3])}."

    excerpt = meaningful_excerpt(action or email.body_text, limit=340)
    if not excerpt:
        excerpt = truncate(email.body_text, 340)

    return ImportantEmail(
        email=email,
        score=round(score, 2),
        category_key=primary.key,
        category_label=primary.label,
        why=why,
        action=truncate(action, 300),
        excerpt=excerpt,
        deadline=deadline,
        sender_hint=hint_match,
    )
