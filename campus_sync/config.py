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
    sowebot_raw_dir: Path
    sowebot_normalized_dir: Path
    sowebot_status_output: Path
    discord_state_file: Path
    discord_sowebot_state_file: Path
    discord_mention_state_file: Path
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
    required: bool = False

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
class SowebotConfig:
    """SoWeSign attendance windows, derived from the original SoWeBot."""

    enabled: bool
    access_token: str
    refresh_token: str
    api_url: str
    refresh_url: str
    course_types: list[str]
    timeout_seconds: int
    persist_refresh: bool
    env_file: Path
    lookahead_days: int

    @property
    def configured(self) -> bool:
        return self.enabled and bool(self.access_token or self.refresh_token)


@dataclass(frozen=True)
class DiscordConfig:
    """Optional digest delivery through a webhook or a bot token."""

    enabled: bool
    webhook_url: str
    bot_token: str
    channel_id: str
    sowebot_channel_id: str
    mention_user_id: str
    notify_on_unchanged: bool
    timeout_seconds: int

    @property
    def configured(self) -> bool:
        if not self.enabled:
            return False
        return bool(self.webhook_url or (self.bot_token and self.channel_id))

    @property
    def sowebot_channel_configured(self) -> bool:
        """True when a bot can route SoWeSign alerts to its own channel."""
        return bool(self.enabled and self.bot_token and self.sowebot_channel_id)


@dataclass(frozen=True)
class WatchConfig:
    interval_seconds: int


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
    sowebot: SowebotConfig
    discord: DiscordConfig
    watch: WatchConfig

    @property
    def secrets(self) -> list[str]:
        values = [
            self.mail.password,
            self.boostcamp.password,
            self.schedule.ical_url,
            self.sowebot.access_token,
            self.sowebot.refresh_token,
            self.discord.webhook_url,
            self.discord.bot_token,
        ]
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
            self.paths.sowebot_raw_dir,
            self.paths.sowebot_normalized_dir,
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
    sowebot_status_output = _resolve_path(
        root, _env("SOWEBOT_STATUS_FILE", "SOWEBOT_STATUS.md").strip() or "SOWEBOT_STATUS.md"
    )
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
        sowebot_raw_dir=data_dir / "raw" / "sowebot",
        sowebot_normalized_dir=data_dir / "normalized" / "sowebot",
        sowebot_status_output=sowebot_status_output,
        discord_state_file=data_dir / "status" / "discord_last.json",
        discord_sowebot_state_file=data_dir / "status" / "discord_sowebot_last.json",
        discord_mention_state_file=data_dir / "status" / "discord_mentions.json",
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
        required=_env_bool("MAIL_REQUIRED", False),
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

    sowebot = SowebotConfig(
        enabled=_env_bool("SOWEBOT_ENABLED", True),
        access_token=_env("SWS_KEY", "").strip() or _env("SOWEBOT_ACCESS_TOKEN", "").strip(),
        refresh_token=_env("REFRESH_TOKEN", "").strip()
        or _env("SOWEBOT_REFRESH_TOKEN", "").strip(),
        api_url=_env(
            "SOWEBOT_API_URL",
            "https://app.sowesign.com/api/student-portal/future-courses?limit=25",
        ).strip(),
        refresh_url=_env(
            "SOWEBOT_REFRESH_URL",
            "https://app.sowesign.com/api/portal/authentication/token/refresh",
        ).strip(),
        course_types=[
            item.upper() for item in _env_list("SOWEBOT_COURSE_TYPES") or ["elearning", "conference"]
        ],
        timeout_seconds=_env_int("SOWEBOT_TIMEOUT_SECONDS", 15, minimum=5, maximum=120),
        persist_refresh=_env_bool("SOWEBOT_PERSIST_REFRESH", True),
        env_file=env_file,
        lookahead_days=_env_int("SOWEBOT_LOOKAHEAD_DAYS", 7, minimum=1, maximum=60),
    )

    discord = DiscordConfig(
        enabled=_env_bool("DISCORD_ENABLED", True),
        webhook_url=_env("DISCORD_WEBHOOK_URL", "").strip(),
        bot_token=_env("DISCORD_BOT_TOKEN", "").strip(),
        channel_id=_env("DISCORD_CHANNEL_ID", "").strip(),
        sowebot_channel_id=_env(
            "DISCORD_SOWEBOT_CHANNEL_ID", "1575450822660198482"
        ).strip(),
        mention_user_id=_env("DISCORD_MENTION_USER_ID", "").strip(),
        notify_on_unchanged=_env_bool("DISCORD_NOTIFY_ON_UNCHANGED", False),
        timeout_seconds=_env_int("DISCORD_TIMEOUT_SECONDS", 20, minimum=5, maximum=120),
    )

    watch = WatchConfig(
        interval_seconds=_env_int("WATCH_INTERVAL_SECONDS", 900, minimum=60, maximum=86400),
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
        sowebot=sowebot,
        discord=discord,
        watch=watch,
    )
