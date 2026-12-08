"""Boostcamp module orchestration."""

from __future__ import annotations

from datetime import datetime

from ..config import AppConfig
from ..results import ModuleRunResult
from ..utils.files import atomic_write_text, write_json
from .crawl import BoostcampCrawler
from .render import render_homework


def run_boostcamp(cfg: AppConfig, logger) -> ModuleRunResult:
    crawler = BoostcampCrawler(
        cfg.boostcamp,
        cfg.timezone_name,
        logger,
        raw_dir=cfg.paths.boostcamp_raw_dir,
    )
    result = crawler.run()

    now = datetime.now(cfg.timezone)
    markdown = render_homework(result, cfg=cfg, now=now)
    atomic_write_text(cfg.paths.homework_output, markdown)

    write_json(
        cfg.paths.boostcamp_normalized_dir / "latest.json",
        {
            "generated_at": now.isoformat(),
            "timezone": cfg.timezone_name,
            **result.to_dict(),
        },
    )

    warning_suffix = f" · {len(result.warnings)} alerte(s)" if result.warnings else ""
    message = (
        f"{len(result.assignments)} devoir(s) sur {len(result.courses)} cours"
        f"{warning_suffix}"
    )
    logger.info("Boostcamp : %s", message)
    return ModuleRunResult(
        count=len(result.assignments),
        message=message,
        output=cfg.paths.homework_output,
    )
