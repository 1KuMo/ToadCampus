"""Uniform return value for a module run."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModuleRunResult:
    count: int | None
    message: str
    output: Path | None = None
