"""Configuration loading from .env plus safe path and selector defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

from .errors import ConfigError
from .utils.files import ensure_dir, read_json


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int, *, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = _env(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} must be <= {maximum}")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "true" if default else "false").strip().lower()
    if raw in {"1", "true", "yes", "y", "on"}:
        return True
    if raw in {"0", "false", "no", "n", "off"}:
        return False
    raise ConfigError(f"{name} must be true/false, got {raw!r}")


def _env_list(name: str) -> list[str]:
    raw = _env(name, "")
    items = [item.strip().lower() for item in raw.replace(";", ",").split(",")]
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _resolve_path(root: Path, value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    return path.resolve()


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge selector dictionaries (lists are replaced)."""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


@dataclass(frozen=True)
class Paths:
    root: Path
    data_dir: Path
    raw_dir: Path
    normalized_dir: Path
    status_dir: Path
    logs_dir: Path
    mails_output: Path
    schedule_output: Path
    homework_output: Path
    status_output: Path
    mail_raw_dir: Path
    mail_normalized_dir: Path
    ical_raw_dir: Path
    schedule_normalized_dir: Path
    boostcamp_raw_dir: Path
    boostcamp_normalized_dir: Path
    log_file: Path


@dataclass(frozen=True)
class MailConfig:
    host: str
    port: int
    ssl_mode: str
    tls_verify: bool
    user: str
    password: str
    mailbox: str
    lookback_days: int
    unread_only: bool
    max_messages: int
    sender_hints: list[str]
    require_sender_hint: bool
    min_score: float
    timeout_seconds: int = 45

    @property
    def configured(self) -> bool:
        return bool(self.user and self.password)


@dataclass(frozen=True)
class ScheduleConfig:
    ical_url: str
    days_ahead: int
    days_back: int = 0
    timeout_seconds: int = 45

    @property
    def configured(self) -> bool:
        return bool(self.ical_url)


@dataclass(frozen=True)
class BoostcampConfig:
    courses_url: str
    home_url: str
    calendar_url: str
    user: str
    password: str
    profile_dir: Path
    headless: bool
    interactive: bool
    login_timeout_ms: int
    two_factor_timeout_ms: int
    nav_timeout_ms: int
    max_courses: int
    max_assignment_pages: int
    save_snapshots: bool
    selectors: dict[str, Any] = field(default_factory=dict)

    @property
    def has_credentials(self) -> bool:
        return bool(self.user and self.password)


@dataclass(frozen=True)
class AppConfig:
    root: Path
    timezone_name: str
    timezone: ZoneInfo
    log_level: str
    paths: Paths
    mail: MailConfig
    schedule: ScheduleConfig
    boostcamp: BoostcampConfig

    @property
    def secrets(self) -> list[str]:
        values = [self.mail.password, self.boostcamp.password, self.schedule.ical_url]
        return [value for value in values if value]

    def ensure_runtime_dirs(self) -> None:
        for path in (
            self.paths.data_dir,
            self.paths.raw_dir,
            self.paths.normalized_dir,
            self.paths.status_dir,
            self.paths.logs_dir,
            self.paths.mail_raw_dir,
            self.paths.mail_normalized_dir,
            self.paths.ical_raw_dir,
            self.paths.schedule_normalized_dir,
            self.paths.boostcamp_raw_dir,
            self.paths.boostcamp_normalized_dir,
        ):
            ensure_dir(path)
        ensure_dir(self.boostcamp.profile_dir)


def _load_selectors(root: Path, filename: str, local_filename: str) -> dict[str, Any]:
    # Imported lazily to keep this module importable during early setup.
    from .boostcamp.selectors import DEFAULT_SELECTORS

    selectors = dict(DEFAULT_SELECTORS)
    for relative in (filename, local_filename):
        if not relative:
            continue
        path = _resolve_path(root, relative)
        if not path.exists():
            continue
        try:
            override = read_json(path)
        except (OSError, ValueError) as exc:
            raise ConfigError(f"Cannot read selector file {path}: {exc}") from exc
        if not isinstance(override, dict):
            raise ConfigError(f"Selector file {path} must contain a JSON object")
        selectors = deep_merge(selectors, override)
    return selectors


def load_config(root: Path | None = None) -> AppConfig:
    """Load .env and return a validated configuration object.

    Missing optional credentials do not fail here; modules report them as
    skipped with an actionable message. Malformed values do fail early.
    """
    env_root = os.getenv("CAMPUS_SYNC_ROOT", "").strip()
    if root is None:
        root = Path(env_root).expanduser() if env_root else Path(__file__).resolve().parent.parent
    root = root.resolve()

    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    timezone_name = _env("APP_TIMEZONE", "Europe/Paris").strip() or "Europe/Paris"
    try:
        timezone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"Unknown APP_TIMEZONE {timezone_name!r}") from exc

    log_level = _env("LOG_LEVEL", "INFO").strip().upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ConfigError(f"LOG_LEVEL must be DEBUG/INFO/WARNING/ERROR/CRITICAL, got {log_level!r}")

    data_dir = _resolve_path(root, _env("DATA_DIR", "data"))
    paths = Paths(
        root=root,
        data_dir=data_dir,
        raw_dir=data_dir / "raw",
        normalized_dir=data_dir / "normalized",
        status_dir=data_dir / "status",
        logs_dir=data_dir / "logs",
        mails_output=root / "MAILS_IMPORTANTS.md",
        schedule_output=root / "EMPLOI_DU_TEMPS.md",
        homework_output=root / "DEVOIRS.md",
        status_output=root / "SYNC_STATUS.md",
        mail_raw_dir=data_dir / "raw" / "mail",
        mail_normalized_dir=data_dir / "normalized" / "mail",
        ical_raw_dir=data_dir / "raw" / "ical",
        schedule_normalized_dir=data_dir / "normalized" / "schedule",
        boostcamp_raw_dir=data_dir / "raw" / "boostcamp",
        boostcamp_normalized_dir=data_dir / "normalized" / "boostcamp",
        log_file=data_dir / "logs" / "campus-sync.log",
    )

    ssl_mode = _env("IMAP_SSL_MODE", "starttls").strip().lower()
    if ssl_mode not in {"starttls", "ssl", "none"}:
        raise ConfigError("IMAP_SSL_MODE must be starttls, ssl or none")

    mail = MailConfig(
        host=_env("IMAP_HOST", "127.0.0.1").strip(),
        port=_env_int("IMAP_PORT", 1143, minimum=1, maximum=65535),
        ssl_mode=ssl_mode,
        tls_verify=_env_bool("IMAP_TLS_VERIFY", False),
        user=_env("IMAP_USER", "").strip(),
        # Do not strip passwords: spaces may be significant.
        password=_env("IMAP_PASSWORD", ""),
        mailbox=_env("IMAP_MAILBOX", "INBOX").strip() or "INBOX",
        lookback_days=_env_int("IMAP_LOOKBACK_DAYS", 7, minimum=1, maximum=365),
        unread_only=_env_bool("IMAP_UNREAD_ONLY", False),
        max_messages=_env_int("IMAP_MAX_MESSAGES", 50, minimum=1, maximum=500),
        sender_hints=_env_list("MAIL_SENDER_HINTS"),
        require_sender_hint=_env_bool("MAIL_REQUIRE_SENDER_HINT", False),
        min_score=float(_env("MAIL_IMPORTANCE_MIN_SCORE", "3") or 3),
        timeout_seconds=_env_int("IMAP_TIMEOUT_SECONDS", 45, minimum=5, maximum=300),
    )

    schedule = ScheduleConfig(
        ical_url=_env("ICAL_URL", "").strip(),
        days_ahead=_env_int("ICAL_DAYS_AHEAD", 14, minimum=1, maximum=120),
        days_back=_env_int("ICAL_DAYS_BACK", 0, minimum=0, maximum=31),
        timeout_seconds=_env_int("ICAL_TIMEOUT_SECONDS", 45, minimum=5, maximum=300),
    )

    profile_raw = _env("BOOSTCAMP_PROFILE_DIR", "./browser_profile").strip() or "./browser_profile"
    profile_dir = _resolve_path(root, profile_raw)

    selectors = _load_selectors(
        root,
        _env("BOOSTCAMP_SELECTORS_FILE", "config/selectors.json").strip(),
        _env("BOOSTCAMP_LOCAL_SELECTORS_FILE", "config/selectors.local.json").strip(),
    )

    boostcamp = BoostcampConfig(
        courses_url=_env(
            "BOOSTCAMP_COURSES_URL",
            "https://boostcamp.omneseducation.com/course/format/omnes_parcours/my_parcours.php"
            "?tab=ongoing&display=semester",
        ).strip(),
        home_url=_env(
            "BOOSTCAMP_HOME_URL", "https://boostcamp.omneseducation.com/home/student"
        ).strip(),
        calendar_url=_env(
            "BOOSTCAMP_CALENDAR_URL",
            "https://boostcamp.omneseducation.com/calendar/view.php?view=upcoming",
        ).strip(),
        user=_env("BOOSTCAMP_USER", "").strip(),
        password=_env("BOOSTCAMP_PASSWORD", ""),
        profile_dir=profile_dir,
        headless=_env_bool("BOOSTCAMP_HEADLESS", True),
        interactive=_env_bool("BOOSTCAMP_INTERACTIVE", False),
        login_timeout_ms=_env_int("BOOSTCAMP_LOGIN_TIMEOUT_MS", 60000, minimum=5000),
        two_factor_timeout_ms=_env_int("BOOSTCAMP_2FA_TIMEOUT_MS", 180000, minimum=10000),
        nav_timeout_ms=_env_int("BOOSTCAMP_NAV_TIMEOUT_MS", 45000, minimum=5000),
        max_courses=_env_int("BOOSTCAMP_MAX_COURSES", 30, minimum=1, maximum=200),
        max_assignment_pages=_env_int(
            "BOOSTCAMP_MAX_ASSIGNMENT_PAGES", 40, minimum=0, maximum=300
        ),
        save_snapshots=_env_bool("BOOSTCAMP_SAVE_SNAPSHOTS", True),
        selectors=selectors,
    )

    return AppConfig(
        root=root,
        timezone_name=timezone_name,
        timezone=timezone,
        log_level=log_level,
        paths=paths,
        mail=mail,
        schedule=schedule,
        boostcamp=boostcamp,
    )
