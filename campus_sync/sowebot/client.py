"""Minimal SoWeSign API client with safe token refresh.

Derived from the original SoWeBot ``sowebot/main.py`` (kept read-only outside
this repository). Behaviour is intentionally conservative:

- tokens never appear in logs or exceptions;
- a refresh is attempted once on 400/401, then the request is retried once;
- refreshed tokens are persisted to ``.env`` with ``chmod 600`` when enabled.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..config import SowebotConfig
from ..errors import AuthenticationError, ExternalServiceError
from ..utils.text import clean_space, strip_accents, truncate
from .models import AttendanceCourse


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_delay(value: Any) -> timedelta:
    return timedelta(minutes=_as_int(value, 0))


def _field_text(raw: dict, *keys: str) -> str:
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return clean_space(value)
    return ""


def _category(raw: dict) -> str:
    data = raw.get("data")
    if isinstance(data, dict):
        nested = data.get("data")
        if isinstance(nested, dict):
            for key in ("data7", "data8"):
                value = nested.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip().upper()
        for key in ("data7", "data8"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip().upper()
    value = _field_text(raw, "type", "category")
    return value.upper()


def _place(raw: dict) -> str:
    place = raw.get("place")
    if isinstance(place, dict):
        return clean_space(str(place.get("name") or ""))
    if isinstance(place, str):
        return clean_space(place)
    return ""


class SowebotClient:
    def __init__(self, config: SowebotConfig, logger, *, session=None) -> None:
        self.config = config
        self.logger = logger
        self.access_token = config.access_token
        self.refresh_token = config.refresh_token
        self._session = session
        self._requests = None

    # ------------------------------------------------------------- requests
    def _session_or_create(self):
        if self._session is not None:
            return self._session
        if self._requests is None:
            try:
                import requests
            except ImportError as exc:  # pragma: no cover - dependency is in requirements
                raise ExternalServiceError(
                    "Le paquet `requests` est absent. Exécutez "
                    "`.venv/bin/pip install -r requirements.txt`."
                ) from exc
            self._requests = requests
        self._session = self._requests.Session()
        return self._session

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    def fetch_courses(self, timezone: ZoneInfo) -> list[AttendanceCourse]:
        if not self.access_token and not self.refresh_token:
            raise AuthenticationError(
                "Aucun jeton SoWeSign. Renseignez SWS_KEY (et de préférence "
                "REFRESH_TOKEN) dans .env, ou connectez-vous sur SoWeSign pour les "
                "récupérer. Le module SoWeBot est ignoré."
            )

        payload = self._get_json(self.config.api_url, timezone)
        if not isinstance(payload, list):
            raise ExternalServiceError(
                "Réponse SoWeSign inattendue : une liste de cours était attendue, "
                f"reçu {type(payload).__name__}."
            )

        courses: list[AttendanceCourse] = []
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            course = self._parse_course(raw, timezone)
            if course is not None:
                courses.append(course)
        courses.sort(key=lambda item: (item.start, item.name.lower()))
        self.logger.info("SoWeSign : %s occurrence(s) récupérée(s)", len(courses))
        return courses

    def _get_json(self, url: str, timezone: ZoneInfo) -> Any:
        session = self._session_or_create()
        # If only a refresh token is configured, obtain an access token first
        # instead of provoking a guaranteed 401.
        if not self.access_token and self.refresh_token:
            self._refresh()
        token = self.access_token or self.refresh_token
        response = session.get(
            url, headers=self._headers(token), timeout=self.config.timeout_seconds
        )

        if response.status_code in (400, 401):
            self.logger.info(
                "SoWeSign : jeton expiré (%s), tentative de rafraîchissement",
                response.status_code,
            )
            self._refresh()
            response = session.get(
                url,
                headers=self._headers(self.access_token),
                timeout=self.config.timeout_seconds,
            )

        if response.status_code != 200:
            raise ExternalServiceError(
                f"SoWeSign a renvoyé HTTP {response.status_code}. Vérifiez "
                "SWS_KEY / REFRESH_TOKEN dans .env (le refresh expire après environ "
                "un mois)."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ExternalServiceError(
                "Réponse SoWeSign illisible (JSON invalide)."
            ) from exc

    def _refresh(self) -> None:
        if not self.refresh_token:
            raise AuthenticationError(
                "Jeton SoWeSign expiré et REFRESH_TOKEN absent. Récupérez un nouveau "
                "couple SWS_KEY / REFRESH_TOKEN sur SoWeSign puis mettez `.env` à jour."
            )
        session = self._session_or_create()
        response = session.post(
            self.config.refresh_url,
            headers=self._headers(self.refresh_token),
            json=None,
            timeout=self.config.timeout_seconds,
        )
        if response.status_code not in (200, 201):
            raise AuthenticationError(
                "Rafraîchissement SoWeSign refusé "
                f"(HTTP {response.status_code}). Le REFRESH_TOKEN a probablement "
                "expiré : récupérez un nouveau jeton sur SoWeSign et mettez `.env` à jour."
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalServiceError(
                "Réponse de rafraîchissement SoWeSign illisible."
            ) from exc

        new_access = ""
        new_refresh = ""
        if isinstance(data, dict):
            new_access = str(data.get("token") or data.get("accessToken") or "").strip()
            for key, value in data.items():
                if "refresh" in key.lower() and isinstance(value, str) and value.strip():
                    new_refresh = value.strip()
                    break
            if not new_access:
                for key, value in data.items():
                    if "token" in key.lower() and "refresh" not in key.lower():
                        if isinstance(value, str) and value.strip():
                            new_access = value.strip()
                            break

        if not new_access:
            raise ExternalServiceError(
                "Rafraîchissement SoWeSign : aucun jeton d'accès dans la réponse."
            )
        self.access_token = new_access
        self.refresh_token = new_refresh or self.refresh_token
        self._persist_tokens()
        self.logger.info("SoWeSign : jetons rafraîchis")

    def _persist_tokens(self) -> None:
        if not self.config.persist_refresh:
            return
        env_file: Path = self.config.env_file
        if not env_file.exists():
            self.logger.warning(
                "SoWeSign : jetons rafraîchis mais .env introuvable, non persistés"
            )
            return
        try:
            from dotenv import set_key

            set_key(str(env_file), "SWS_KEY", self.access_token)
            set_key(str(env_file), "REFRESH_TOKEN", self.refresh_token)
            try:
                os.chmod(env_file, 0o600)
            except OSError:
                pass
        except Exception as exc:  # pragma: no cover - disk/permission issue
            self.logger.warning("SoWeSign : impossible d'écrire les jetons dans .env : %s", exc)

    # -------------------------------------------------------------- parsing
    def _parse_course(self, raw: dict, timezone: ZoneInfo) -> AttendanceCourse | None:
        date_text = _field_text(raw, "date", "day")
        start_text = _field_text(raw, "start", "startTime")
        end_text = _field_text(raw, "end", "endTime")
        name = _field_text(raw, "name", "title")
        if not date_text or not start_text or not name:
            return None
        try:
            day = datetime.fromisoformat(date_text).date()
            start = datetime.fromisoformat(f"{day.isoformat()}T{start_text}")
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone)
            start = start.astimezone(timezone)
            if end_text:
                end = datetime.fromisoformat(f"{day.isoformat()}T{end_text}")
                if end.tzinfo is None:
                    end = end.replace(tzinfo=timezone)
                end = end.astimezone(timezone)
            else:
                end = start + timedelta(hours=1)
        except ValueError:
            self.logger.debug("SoWeSign : occurrence ignorée (date/heure invalide)")
            return None

        category = _category(raw)
        evaluation = _field_text(raw, "evaluation", "type")
        course_id = raw.get("id")
        return AttendanceCourse(
            id=str(course_id if course_id is not None else ""),
            name=truncate(name, 160),
            date=day,
            start=start,
            end=end,
            category=category,
            opening=_parse_delay(raw.get("openingDelay")),
            closing=_parse_delay(raw.get("closingDelay")),
            place=_place(raw),
            evaluation=evaluation,
        )


def _normalize_category(value: str) -> str:
    """Lowercase, de-accent and drop separators (``E-LEARNING`` -> ``elearning``)."""
    return re.sub(r"[^a-z0-9]", "", strip_accents(value).lower())


def matches_course_type(course: AttendanceCourse, wanted: list[str]) -> bool:
    """Case/accent/separator-insensitive match against SOWEBOT_COURSE_TYPES."""
    if not wanted:
        return True
    haystack = _normalize_category(course.category)
    return any(
        _normalize_category(item) in haystack for item in wanted if item
    )
