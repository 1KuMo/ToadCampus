"""Render Boostcamp assignments as a chronological Markdown task list."""

from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..config import AppConfig
from ..utils.dates import format_date_long_fr, format_due_fr, format_time_fr
from ..utils.text import md_escape, md_link, truncate
from .models import Assignment, CrawlResult


def safe_boostcamp_url(url: str) -> str:
    """Keep only the identifier needed to open an activity, dropping sesskey."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    keep = {"id", "course", "section"}
    query = [(key, value) for key, value in parse_qsl(parts.query) if key in keep]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def _effective_status(assignment: Assignment, now: datetime) -> str:
    if assignment.status == "Remis":
        return "Remis"
    if assignment.due and assignment.due < now:
        if assignment.status in {"À faire", "Brouillon", "En attente"}:
            return "En retard"
        return "À vérifier"
    if assignment.status == "Inconnu":
        return "À vérifier"
    return assignment.status


def _due_label(assignment: Assignment, now: datetime) -> str:
    if assignment.due:
        return format_due_fr(
            assignment.due, now=now, has_time=assignment.due_has_time
        )
    if assignment.deadline_rule or assignment.due_text:
        return assignment.deadline_rule or assignment.due_text
    return "Non détectée — à vérifier sur Boostcamp"


CONFIDENCE_ICONS = {"élevée": "🟢", "moyenne": "🟡", "faible": "🟠"}
SOURCE_LABELS = {
    "cours": "page de cours",
    "section": "section / onglet",
    "consigne": "consigne autour de la remise",
    "calendrier": "calendrier Boostcamp",
    "accueil": "accueil Boostcamp",
}


def _group(assignment: Assignment, now: datetime) -> str:
    status = _effective_status(assignment, now)
    if status == "Remis":
        return "remis"
    if assignment.due is None:
        return "sans"
    if assignment.due < now:
        return "retard"
    if assignment.due.date() == now.date():
        return "aujourdhui"
    if assignment.due <= now + timedelta(days=7):
        return "semaine"
    return "avenir"


GROUP_ORDER = (
    ("retard", "⚠️ En retard / à vérifier"),
    ("aujourdhui", "📅 Aujourd'hui"),
    ("semaine", "🗓️ Cette semaine"),
    ("avenir", "⏳ À venir"),
    ("sans", "❔ Sans échéance"),
    ("remis", "✅ Déjà remis"),
)


def _render_assignment(assignment: Assignment, now: datetime) -> list[str]:
    course = md_escape(assignment.course or "Boostcamp")
    title = md_escape(assignment.title)
    status = _effective_status(assignment, now)
    confidence = assignment.confidence or "faible"
    icon = CONFIDENCE_ICONS.get(confidence, "•")
    source = SOURCE_LABELS.get(assignment.source, assignment.source or "inconnue")

    lines = [
        f"### {course} — {title}",
        "",
        f"- **Échéance :** {md_escape(_due_label(assignment, now))}",
    ]
    if assignment.week or assignment.section:
        location = " · ".join(
            part for part in (assignment.week, assignment.section) if part
        )
        lines.append(f"- **Semaine / section :** {md_escape(location)}")
    if assignment.deadline_rule:
        lines.append(f"- **Règle de remise :** {md_escape(assignment.deadline_rule)}")
    lines.extend(
        [
            f"- **Statut :** {md_escape(status)}",
            f"- **Confiance :** {icon} {md_escape(confidence)} · source : {md_escape(source)}",
        ]
    )
    if assignment.instructions:
        instructions = truncate(
            assignment.instructions.replace("\n", " "), 700
        )
        lines.append(f"- **Consignes :** {md_escape(instructions)}")
    else:
        lines.append("- **Consignes :** non détectées — ouvrir le devoir sur Boostcamp")
    if assignment.evidence and assignment.evidence != assignment.deadline_rule:
        lines.append(
            f"- **Extrait :** _{md_escape(truncate(assignment.evidence, 320))}_"
        )
    if assignment.url:
        lines.append(
            f"- **Lien :** {md_link('Ouvrir sur Boostcamp', safe_boostcamp_url(assignment.url))}"
        )
    lines.append("")
    return lines


def _render_rules(assignments: list[Assignment]) -> list[str]:
    """Summarize recurring prose rules ("each Sunday at 23h55", ...)."""
    seen: set[str] = set()
    lines: list[str] = []
    for assignment in assignments:
        rule = assignment.deadline_rule or ""
        key = rule.lower().strip()
        if not rule or key in seen:
            continue
        seen.add(key)
        location = assignment.week or assignment.section or assignment.course
        lines.append(
            f"- **{md_escape(rule)}** — {md_escape(location)} "
            f"({md_escape(assignment.title)})"
        )
    if not lines:
        return []
    return ["## 🔁 Règles de remise détectées", "", *lines, ""]


def render_homework(result: CrawlResult, *, cfg: AppConfig, now: datetime) -> str:
    groups: dict[str, list[Assignment]] = {}
    for assignment in result.assignments:
        groups.setdefault(_group(assignment, now), []).append(assignment)
    for items in groups.values():
        items.sort(
            key=lambda item: (
                item.due is None,
                item.due or datetime.max.replace(tzinfo=now.tzinfo),
                item.course.lower(),
                item.title.lower(),
            )
        )

    lines = [
        "# Devoirs et échéances",
        "",
        f"> Mis à jour : **{format_date_long_fr(now)} à {format_time_fr(now)}** "
        f"({cfg.timezone_name})  ",
        f"> Source : Boostcamp · **{len(result.courses)}** cours parcouru(s) · "
        f"**{len(result.assignments)}** devoir(s)/échéance(s)  ",
        f"> Collecte : pages de cours, sections/onglets (W48–W51), pages de "
        "devoir et prose autour des remises  ",
        f"> Session : {md_escape(result.auth_note or 'inconnue')}",
        "",
    ]

    if result.warnings:
        lines.extend(["## ⚠️ Alertes de collecte", ""])
        for warning in result.warnings[:12]:
            lines.append(f"- {md_escape(warning)}")
        lines.append("")

    lines.extend(_render_rules(result.assignments))

    if not result.assignments:
        lines.extend(
            [
                "## Aucun devoir détecté",
                "",
                "Le crawl a abouti mais aucune échéance n'a été reconnue. Causes possibles :",
                "",
                "- Aucun devoir actif sur la page `my_parcours.php`.",
                "- Le thème Boostcamp a changé : inspectez les snapshots HTML dans "
                "`data/raw/boostcamp/` et ajustez `config/selectors.local.json`.",
                "- La session a été redirigée vers une page vide ou un accueil sans timeline.",
                "- Les devoirs existent uniquement dans un cours non listé comme actif "
                "(vérifiez l'onglet du parcours et `BOOSTCAMP_MAX_COURSES`).",
                "",
                "Pour diagnostiquer :",
                "",
                "```bash",
                ".venv/bin/python sync.py boostcamp --login --debug",
                "```",
                "",
            ]
        )
    else:
        for key, label in GROUP_ORDER:
            items = groups.get(key)
            if not items:
                continue
            lines.extend([f"## {label} ({len(items)})", ""])
            for assignment in items:
                lines.extend(_render_assignment(assignment, now))

    lines.extend(
        [
            "---",
            "",
            "## Notes",
            "",
            "- Les statuts sont lus sur la page Boostcamp ; les statuts inconnus sont "
            "marqués **À vérifier** plutôt que supposés terminés.",
            "- **Confiance** : 🟢 date structurée (`<time>`/attribut), 🟡 date lue "
            "dans le texte, 🟠 règle récurrente ou échéance non détectée.",
            "- Les règles du type « chaque dimanche à 23h55 » sont conservées "
            "telles quelles et converties en prochaine occurrence ; vérifiez la "
            "semaine concernée sur Boostcamp.",
            "- Les échéances sans heure sont affichées sans heure ; les dates sont "
            "converties dans `APP_TIMEZONE`.",
            "- Un devoir peut apparaître depuis le cours, une section, la page de "
            "devoir ou le calendrier : les doublons sont fusionnés par "
            "identifiant/nom + date.",
            "- La session et la 2FA sont conservées dans `browser_profile/` "
            "(ignoré par git). En cas d'expiration, relancer "
            "`.venv/bin/python sync.py boostcamp --login`.",
            "- Pour ajuster la collecte : `config/selectors.local.json` "
            "(ignoré par git) et les snapshots HTML de `data/raw/boostcamp/`.",
            "",
        ]
    )
    return "\n".join(lines)
