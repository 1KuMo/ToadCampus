"""Download the private iCal feed without logging its token."""

from __future__ import annotations

from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..errors import ExternalServiceError
from ..utils.files import atomic_write_bytes, ensure_dir, timestamp_slug


def normalize_ical_url(url: str) -> str:
    if url.lower().startswith("webcal://"):
        return "https://" + url[len("webcal://") :]
    return url


def fetch_ics(url: str, *, timeout: int, raw_dir: Path, logger) -> tuple[bytes, Path]:
    """Fetch the feed and archive the raw bytes under data/raw/ical/."""
    url = normalize_ical_url(url)
    request = Request(
        url,
        headers={
            "User-Agent": "campus-sync/1.0 (+personal school dashboard)",
            "Accept": "text/calendar, text/plain;q=0.9, */*;q=0.1",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read()
            status = getattr(response, "status", 200)
    except HTTPError as exc:
        # Do not include exc.url: it may contain the private token.
        raise ExternalServiceError(
            f"Le flux iCal a renvoyé HTTP {exc.code}. Vérifiez ICAL_URL dans .env "
            "(le lien a peut-être expiré ou son token a été révoqué)."
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ExternalServiceError(
            f"Impossible de télécharger le flux iCal : {reason}. "
            "Vérifiez la connexion réseau et ICAL_URL."
        ) from exc

    if status and int(status) >= 400:
        raise ExternalServiceError(f"Le flux iCal a renvoyé HTTP {status}.")
    if b"BEGIN:VCALENDAR" not in data:
        raise ExternalServiceError(
            "La réponse ICAL_URL n'est pas un calendrier iCal valide "
            "(BEGIN:VCALENDAR absent). Le token est peut-être expiré."
        )

    raw_dir = ensure_dir(raw_dir)
    raw_path = raw_dir / f"calendar-{timestamp_slug()}.ics"
    atomic_write_bytes(raw_path, data)
    logger.info("iCal téléchargé (%s octets) et archivé dans data/raw/ical/", len(data))
    return data, raw_path
