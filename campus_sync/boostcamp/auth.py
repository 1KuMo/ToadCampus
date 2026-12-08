"""Boostcamp gateway / Microsoft 2FA login detection and handling.

Rules:
- A valid persistent profile is used as-is.
- Interactive mode (``--login``) never submits the login form automatically:
  it may prefill empty fields, then waits for the user to finish ADFS/Microsoft
  login and any 2FA in the visible window.
- Non-interactive runs fill both ADFS/Microsoft fields before submitting. If a
  password field is visible but the username field cannot be found, the run
  stops instead of submitting an empty username.
- 2FA in a timer/headless run fails fast with an actionable message.
"""

from __future__ import annotations

import time
from typing import Any

from ..config import BoostcampConfig
from ..errors import AuthenticationError
from ..utils.text import strip_accents

LOGIN_URL_MARKERS = (
    "/login",
    "login/",
    "microsoftonline",
    "login.live.com",
    "adfs",
    "/saml",
    "/cas",
    "/auth",
    "/connexion",
    "sso.",
)

TWO_FACTOR_MARKERS = (
    "verifiez votre identite",
    "verify your identity",
    "authenticator",
    "authentification multifacteur",
    "multi-factor authentication",
    "multi factor authentication",
    "verification supplementaire",
    "additional verification",
    "code de securite",
    "security code",
    "code de verification",
    "saisissez le code",
    "entrez le code",
    "enter the code",
    "enter code",
    "approve sign in request",
    "approuver la demande",
    "two-step verification",
    "two step verification",
    "verification en deux etapes",
    "double authentification",
    "nous avons envoye un code",
    "we sent a code",
    "we've sent a code",
    "we have sent a code",
    "verification code",
)

ACCOUNT_PICKER_MARKERS = (
    "pick an account",
    "choisir un compte",
    "choose an account",
    "selectionnez un compte",
    "select an account",
)

LOGIN_PAGE_MARKERS = (
    "se connecter",
    "connexion",
    "sign in",
    "log in",
    "login",
    "mot de passe",
    "password",
)

# Normalized with strip_accents(): keep markers accent-free.
LOGIN_ERROR_MARKERS = (
    "invalid id",
    "invalid user id",
    "invalid username",
    "invalid user name",
    "incorrect user id",
    "incorrect username",
    "incorrect user name",
    "username or password is incorrect",
    "user name or password is incorrect",
    "the username or password is incorrect",
    "mot de passe incorrect",
    "identifiant invalide",
    "identifiant ou mot de passe incorrect",
    "nom d'utilisateur ou mot de passe incorrect",
    "nom dutilisateur ou mot de passe incorrect",
    "echec de la connexion",
    "sign-in failed",
    "login failed",
    "we couldn't sign you in",
    "we could not sign you in",
)


def _first_visible(page, selectors: list[str], limit: int = 5):
    for selector in selectors:
        try:
            locator = page.locator(selector)
            count = min(locator.count(), limit)
            for index in range(count):
                element = locator.nth(index)
                try:
                    if element.is_visible():
                        return element
                except Exception:
                    continue
        except Exception:
            continue
    return None


def _first_matching(page, selectors: list[str], limit: int = 5):
    """Return the first existing element, even when hidden."""
    for selector in selectors:
        try:
            locator = page.locator(selector)
            if locator.count() > 0:
                return locator.nth(0)
        except Exception:
            continue
    return None


def _body_text(page, limit: int = 8000) -> str:
    try:
        return strip_accents(page.locator("body").inner_text(timeout=3000))[:limit]
    except Exception:
        return ""


def _url_is_login(page) -> bool:
    url = (page.url or "").lower()
    return any(marker in url for marker in LOGIN_URL_MARKERS)


def is_two_factor_page(page) -> bool:
    body = _body_text(page, 5000)
    return any(marker in body for marker in TWO_FACTOR_MARKERS)


def _login_error(page) -> str:
    body = _body_text(page, 8000)
    for marker in LOGIN_ERROR_MARKERS:
        if marker in body:
            return marker
    return ""


def is_logged_in(page, selectors: dict[str, Any]) -> bool:
    if _first_visible(page, selectors.get("login_password_input", [])):
        return False
    if _url_is_login(page):
        return False
    if is_two_factor_page(page):
        return False
    if _first_visible(page, selectors.get("user_menu", [])):
        return True

    body = _body_text(page, 6000)
    if any(token in body for token in ("deconnexion", "logout", "se deconnecter")):
        return True
    if _first_visible(page, selectors.get("login_username_input", [])):
        return False

    # A Boostcamp page reached without a login form is treated as authenticated.
    url = (page.url or "").lower()
    if "boostcamp.omneseducation.com" in url:
        return True
    return False


def _has_login_form(page, selectors: dict[str, Any]) -> bool:
    if _first_visible(page, selectors.get("login_password_input", [])):
        return True
    if _url_is_login(page):
        return True
    if _first_visible(page, selectors.get("login_username_input", [])):
        body = _body_text(page, 4000)
        return any(marker in body for marker in LOGIN_PAGE_MARKERS)
    return False


def _click_first(page, selectors: list[str]) -> bool:
    element = _first_visible(page, selectors)
    if element is None:
        return False
    try:
        element.click()
        return True
    except Exception:
        return False


def _try_account_tile(page, username: str) -> bool:
    if not username:
        return False
    try:
        tile = page.get_by_text(username, exact=False).first
        if tile.is_visible():
            tile.click()
            page.wait_for_timeout(1200)
            return True
    except Exception:
        pass
    return False


def _element_value(element) -> str:
    try:
        return str(element.input_value() or "").strip()
    except Exception:
        try:
            return str(element.get_attribute("value") or "").strip()
        except Exception:
            return ""


def _fill_element(element, value: str, label: str) -> None:
    try:
        element.fill(value)
    except Exception as exc:
        raise AuthenticationError(
            f"Impossible de remplir le champ {label}. Le formulaire ADFS/Microsoft "
            "a peut-être changé : inspectez la page et ajustez "
            "config/selectors.local.json."
        ) from exc


def _submit_login(page, anchor, selectors: dict[str, Any]) -> None:
    if _click_first(page, selectors.get("login_submit", [])):
        return
    try:
        anchor.press("Enter")
        return
    except Exception as exc:
        raise AuthenticationError(
            "Bouton de connexion introuvable. Vérifiez login_submit dans "
            "config/selectors.local.json (ADFS utilise souvent #submitButton)."
        ) from exc


def _prefill_login_fields(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> None:
    """Prefill empty login fields in interactive mode, without submitting."""
    username = _first_visible(page, selectors.get("login_username_input", []))
    password = _first_visible(page, selectors.get("login_password_input", []))

    if username is None and password is None:
        return
    if not cfg.has_credentials:
        logger.info(
            "Connexion manuelle : aucun identifiant dans .env, le formulaire est "
            "laissé vide. Connectez-vous dans la fenêtre Chromium."
        )
        return
    if username is None:
        if password is not None:
            logger.warning(
                "Champ mot de passe détecté mais champ identifiant introuvable. "
                "Sur ADFS Omnes, ajoutez `input[name='UserName']:visible` ou "
                "`#userNameInput:visible` à login_username_input. Aucune soumission "
                "automatique ne sera faite."
            )
        return

    if not _element_value(username):
        _fill_element(username, cfg.user, "identifiant")
        logger.info("Connexion manuelle : identifiant prérempli")
    if password is not None and not _element_value(password):
        _fill_element(password, cfg.password, "mot de passe")
        logger.info("Connexion manuelle : mot de passe prérempli")

    logger.info(
        "Connexion manuelle : validez le formulaire ADFS/Microsoft puis la 2FA "
        "dans la fenêtre Chromium (aucune soumission automatique)."
    )


def _attempt_password_login(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> None:
    if not cfg.has_credentials:
        raise AuthenticationError(
            "Boostcamp demande une connexion mais BOOSTCAMP_USER / BOOSTCAMP_PASSWORD "
            "sont vides. Ajoutez-les dans .env, ou lancez une première fois : "
            "`.venv/bin/python sync.py boostcamp --login` pour utiliser la fenêtre "
            "visible et le profil persistant."
        )

    body = _body_text(page, 4000)
    if any(marker in body for marker in ACCOUNT_PICKER_MARKERS):
        if _try_account_tile(page, cfg.user):
            page.wait_for_timeout(1000)

    username = _first_visible(page, selectors.get("login_username_input", []))
    password = _first_visible(page, selectors.get("login_password_input", []))

    # Some Microsoft flows keep the username in a hidden input after an account
    # tile is selected. Treat a non-empty hidden value as already provided.
    username_prefilled = False
    if username is None:
        hidden_username = _first_matching(page, selectors.get("login_username_input", []))
        if hidden_username is not None:
            username_prefilled = bool(_element_value(hidden_username))

    if username is None and password is None:
        raise AuthenticationError(
            "Formulaire de connexion détecté, mais aucun champ identifiant/mot de "
            "passe reconnu. Inspectez la page et ajustez login_username_input / "
            "login_password_input dans config/selectors.local.json."
        )
    if username is None and not username_prefilled:
        raise AuthenticationError(
            "Un champ mot de passe est visible mais le champ identifiant n'a pas "
            "été reconnu. Sur ADFS Omnes, ajoutez "
            "`input[name='UserName']:visible` ou `#userNameInput:visible` à "
            "login_username_input. Aucun envoi n'a été tenté pour éviter une "
            "erreur « invalid ID »."
        )

    if username is not None:
        logger.info("Connexion : saisie de l'identifiant")
        _fill_element(username, cfg.user, "identifiant")
        if not _element_value(username):
            raise AuthenticationError(
                "Le champ identifiant est resté vide après remplissage. "
                "Aucune soumission n'a été tentée. Vérifiez login_username_input."
            )
    else:
        logger.info("Connexion : identifiant déjà fourni dans un champ non visible")

    if password is None:
        logger.info("Connexion : validation de l'identifiant")
        _submit_login(page, username, selectors)
        page.wait_for_timeout(1500)
        password = _first_visible(page, selectors.get("login_password_input", []))
        if password is None:
            # The page may now show 2FA or a login error; the caller evaluates it.
            logger.info(
                "Connexion : le formulaire a évolué après l'identifiant "
                "(2FA, erreur ou redirection), poursuite de l'évaluation."
            )
            return

    logger.info("Connexion : saisie du mot de passe puis validation")
    _fill_element(password, cfg.password, "mot de passe")
    _submit_login(page, password, selectors)
    page.wait_for_timeout(1800)

    # Microsoft "Stay signed in?" reduces interruptions on a persistent profile.
    if _click_first(page, selectors.get("stay_signed_in_no", [])):
        page.wait_for_timeout(1000)


def _wait_for_manual_login(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> None:
    """Wait for a human to finish login/2FA without touching the form."""
    timeout_seconds = max(cfg.login_timeout_ms, cfg.two_factor_timeout_ms) / 1000
    logger.warning(
        "Connexion manuelle requise. Terminez la connexion ADFS/Microsoft et la "
        "2FA dans la fenêtre Chromium. Attente maximale : %.0f min.",
        timeout_seconds / 60,
    )
    try:
        page.bring_to_front()
    except Exception:
        pass

    deadline = time.monotonic() + timeout_seconds
    announced_login = False
    announced_two_factor = False
    announced_error = False
    while time.monotonic() < deadline:
        if page.is_closed():
            raise AuthenticationError(
                "Fenêtre Chromium fermée pendant la connexion manuelle. Relancez "
                "`sync.py boostcamp --login`."
            )
        if is_logged_in(page, selectors):
            logger.info("Connexion manuelle terminée, session Boostcamp authentifiée")
            return

        error = _login_error(page)
        if error and not announced_error:
            logger.warning(
                "Message de connexion détecté (%s). Corrigez le formulaire dans la "
                "fenêtre Chromium ; le script continue d'attendre.",
                error,
            )
            announced_error = True

        if is_two_factor_page(page):
            if not announced_two_factor:
                logger.warning(
                    "Vérification 2FA détectée. Validez-la dans la fenêtre Chromium."
                )
                announced_two_factor = True
        elif not announced_login and _has_login_form(page, selectors):
            logger.info(
                "Formulaire de connexion visible : terminez-le dans la fenêtre "
                "Chromium (aucune soumission automatique)."
            )
            announced_login = True

        page.wait_for_timeout(1000)

    raise AuthenticationError(
        f"Connexion manuelle non terminée après {timeout_seconds / 60:.0f} min. "
        "Terminez la connexion ADFS/Microsoft et la 2FA dans la fenêtre Chromium, "
        "puis relancez `sync.py boostcamp --login`. Augmentez "
        "BOOSTCAMP_2FA_TIMEOUT_MS si nécessaire."
    )


def _wait_for_two_factor(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> None:
    if cfg.headless or not cfg.interactive:
        raise AuthenticationError(
            "Microsoft 2FA est requis, mais la session est non interactive "
            f"(headless={cfg.headless}, interactive={cfg.interactive}), donc le run "
            "s'arrête au lieu d'attendre indéfiniment. Sur un poste avec écran, lancez "
            "une fois : `.venv/bin/python sync.py boostcamp --login` puis validez la "
            "2FA dans la fenêtre Chromium. Le profil persistant sera réutilisé ensuite."
        )

    timeout_seconds = cfg.two_factor_timeout_ms / 1000
    logger.warning(
        "Microsoft 2FA requise. Complétez la vérification dans la fenêtre Chromium. "
        "Attente maximale : %.0f min.",
        timeout_seconds / 60,
    )
    try:
        page.bring_to_front()
    except Exception:
        pass

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if page.is_closed():
            raise AuthenticationError(
                "Fenêtre Chromium fermée pendant la 2FA. Relancez "
                "`sync.py boostcamp --login`."
            )
        if is_logged_in(page, selectors):
            logger.info("2FA validée, session Boostcamp authentifiée")
            return
        page.wait_for_timeout(2000)

    raise AuthenticationError(
        f"Délai de {timeout_seconds / 60:.0f} min dépassé pour la 2FA. "
        "Relancez `sync.py boostcamp --login` et validez la vérification, ou "
        "augmentez BOOSTCAMP_2FA_TIMEOUT_MS."
    )


def _ensure_logged_in_automatically(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> str:
    """Fill and submit the login form for timer/headless runs."""
    deadline = time.monotonic() + (cfg.login_timeout_ms / 1000)
    attempts = 0

    while time.monotonic() < deadline:
        if page.is_closed():
            raise AuthenticationError("Fenêtre Chromium fermée pendant la connexion.")

        if is_two_factor_page(page):
            _wait_for_two_factor(page, cfg, selectors, logger)
            if is_logged_in(page, selectors):
                return "Connexion avec 2FA"
            continue

        if is_logged_in(page, selectors):
            return "Session existante réutilisée"

        if _has_login_form(page, selectors):
            error = _login_error(page)
            if error:
                raise AuthenticationError(
                    f"Connexion refusée ({error}). Vérifiez BOOSTCAMP_USER / "
                    "BOOSTCAMP_PASSWORD, ou utilisez `sync.py boostcamp --login` "
                    "pour vous connecter manuellement."
                )
            if attempts >= 2:
                raise AuthenticationError(
                    "Connexion refusée après deux tentatives. Vérifiez "
                    "BOOSTCAMP_USER / BOOSTCAMP_PASSWORD, ou utilisez "
                    "`sync.py boostcamp --login` pour vous connecter manuellement."
                )
            attempts += 1
            _attempt_password_login(page, cfg, selectors, logger)
            page.wait_for_timeout(1500)
            continue

        # Interstitial page (cookie/consent/loading): give it a moment.
        page.wait_for_timeout(1200)

    url = (page.url or "").split("?")[0]
    raise AuthenticationError(
        f"Impossible de confirmer la connexion Boostcamp (URL actuelle : {url}). "
        "Lancez `sync.py boostcamp --login` en mode visible pour voir la page, puis "
        "ajustez config/selectors.local.json si le formulaire est personnalisé."
    )


def ensure_logged_in(
    page,
    cfg: BoostcampConfig,
    selectors: dict[str, Any],
    logger,
) -> str:
    """Check the loaded page and log in if needed. Returns a short status note."""
    if page.is_closed():
        raise AuthenticationError("Fenêtre Chromium fermée pendant la connexion.")

    if is_logged_in(page, selectors):
        return "Session existante réutilisée"

    if cfg.interactive and not cfg.headless:
        if _has_login_form(page, selectors):
            _prefill_login_fields(page, cfg, selectors, logger)
        _wait_for_manual_login(page, cfg, selectors, logger)
        return "Connexion manuelle terminée"

    return _ensure_logged_in_automatically(page, cfg, selectors, logger)
