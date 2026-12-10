"""Run status reporting and first-run placeholders."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .config import AppConfig
from .logging_setup import redact
from .utils.dates import format_date_long_fr, format_time_fr
from .utils.files import atomic_write_text, write_json

STATUS_ICONS = {"ok": "✅", "skipped": "⏭️", "error": "❌"}
MODULE_LABELS = {
    "mail": "Mails importants",
    "schedule": "Emploi du temps",
    "boostcamp": "Devoirs Boostcamp",
    "sowebot": "Pointages SoWeSign",
    "discord": "Digest Discord",
    "sowebot_discord": "Alerte SoWeSign",
}


@dataclass
class ModuleOutcome:
    name: str
    status: str
    message: str
    output: Path | None = None
    count: int | None = None
    duration_seconds: float = 0.0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    fatal: bool = False

    @property
    def label(self) -> str:
        return MODULE_LABELS.get(self.name, self.name)

    @property
    def icon(self) -> str:
        return STATUS_ICONS.get(self.status, "•")


@dataclass
class StatusReport:
    outcomes: list[ModuleOutcome] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def has_errors(self) -> bool:
        return any(item.status == "error" for item in self.outcomes)

    def add(self, outcome: ModuleOutcome) -> None:
        self.outcomes.append(outcome)

    def render_markdown(self, cfg: AppConfig) -> str:
        started = self.started_at or datetime.now(cfg.timezone)
        finished = self.finished_at or datetime.now(cfg.timezone)
        duration = max(0.0, (finished - started).total_seconds())
        lines = [
            "# État de synchronisation",
            "",
            f"> Dernière exécution : **{format_date_long_fr(finished)} à {format_time_fr(finished)}** "
            f"({cfg.timezone_name}) · durée {duration:.0f} s",
            f"> Journal : `{self._relative(cfg, cfg.paths.log_file)}`",
            "",
            "| Module | État | Résultat | Fichier |",
            "|---|---|---|---|",
        ]
        for outcome in self.outcomes:
            output = self._relative(cfg, outcome.output) if outcome.output else "—"
            message = redact(outcome.message, cfg.secrets).replace("|", "\\|")
            lines.append(
                f"| {outcome.label} | {outcome.icon} {outcome.status} | {message} | "
                f"{f'`{output}`' if output != '—' else '—'} |"
            )

        problems = [item for item in self.outcomes if item.status != "ok"]
        if problems:
            lines.extend(["", "## Détails"])
            for outcome in problems:
                detail = redact(outcome.message, cfg.secrets)
                if outcome.fatal:
                    detail += (
                        "\n\n**Action manuelle requise** : relancez "
                        "`sync.py boostcamp --login` (ou renouvelez les jetons "
                        "SoWeSign), puis redémarrez le rafraîchissement."
                    )
                lines.extend(
                    [
                        "",
                        f"### {outcome.icon} {outcome.label}",
                        "",
                        detail,
                    ]
                )

        lines.extend(
            [
                "",
                "---",
                "",
                "_`SYNC_STATUS.md` est généré à chaque exécution et ne contient aucun secret. "
                "Les fichiers de données brutes restent dans `data/` (ignoré par git)._",
                "",
            ]
        )
        return "\n".join(lines)

    def write(self, cfg: AppConfig) -> None:
        cfg.ensure_runtime_dirs()
        atomic_write_text(cfg.paths.status_output, self.render_markdown(cfg))
        payload = {
            "generated_at": (self.finished_at or datetime.now(cfg.timezone)).isoformat(),
            "timezone": cfg.timezone_name,
            "modules": [
                {
                    "name": item.name,
                    "status": item.status,
                    "message": redact(item.message, cfg.secrets),
                    "output": str(item.output) if item.output else None,
                    "count": item.count,
                    "duration_seconds": round(item.duration_seconds, 3),
                    "fatal": item.fatal,
                }
                for item in self.outcomes
            ],
        }
        write_json(cfg.paths.status_dir / "latest.json", payload)

    @staticmethod
    def _relative(cfg: AppConfig, path: Path) -> str:
        try:
            return str(path.relative_to(cfg.root))
        except ValueError:
            return str(path)


def write_placeholder(cfg: AppConfig, output: Path, module: str, message: str) -> None:
    """Create an explanatory file only when no previous good output exists."""
    if output.exists():
        return
    label = MODULE_LABELS.get(module, module)
    content = f"""# {label} — non généré

> Dernière tentative : {format_date_long_fr(datetime.now(cfg.timezone))} à {format_time_fr(datetime.now(cfg.timezone))} ({cfg.timezone_name})

La synchronisation n'a pas pu produire ce fichier :

{redact(message, cfg.secrets)}

## Que faire ?

1. Vérifiez `.env` (identifiants, URL, chemins).
2. Consultez `SYNC_STATUS.md` et le journal `data/logs/campus-sync.log`.
3. Si nécessaire, lancez le module seul en mode verbeux :

```bash
.venv/bin/python sync.py {module} --debug
```

_Un fichier déjà généré n'est jamais écrasé par une erreur : la dernière version valide reste disponible._
"""
    atomic_write_text(output, content)


def status_json_summary(cfg: AppConfig, report: StatusReport) -> str:
    """Small JSON string useful for logs/tests."""
    return json.dumps(
        {
            "generated_at": (report.finished_at or datetime.now(cfg.timezone)).isoformat(),
            "modules": [{"name": item.name, "status": item.status} for item in report.outcomes],
        },
        ensure_ascii=False,
    )
