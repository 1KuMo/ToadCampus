"""Playwright persistent-context wrapper.

The browser profile lives outside git (browser_profile/ by default) and keeps
cookies/local storage between runs, including after a manual Microsoft login.
"""

from __future__ import annotations

from pathlib import Path

from ..config import BoostcampConfig
from ..errors import ExternalServiceError
from ..utils.files import ensure_dir


class BrowserSession:
    def __init__(self, config: BoostcampConfig, timezone_name: str) -> None:
        self.config = config
        self.timezone_name = timezone_name
        self._playwright = None
        self.context = None
        self.page = None

    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ExternalServiceError(
                "Playwright n'est pas installé. Exécutez : "
                "`.venv/bin/pip install -r requirements.txt` puis "
                "`.venv/bin/playwright install chromium`."
            ) from exc

        ensure_dir(self.config.profile_dir)

        try:
            self._playwright = sync_playwright().start()
            self.context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.config.profile_dir),
                headless=self.config.headless,
                viewport={"width": 1440, "height": 1000},
                locale="fr-FR",
                timezone_id=self.timezone_name,
                args=["--disable-blink-features=AutomationControlled"],
            )
            self.context.set_default_timeout(self.config.nav_timeout_ms)
            self.context.set_default_navigation_timeout(self.config.nav_timeout_ms)
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            self.page.set_default_timeout(self.config.nav_timeout_ms)
            self.page.set_default_navigation_timeout(self.config.nav_timeout_ms)
            return self
        except Exception as exc:
            self.__exit__(None, None, None)
            raise ExternalServiceError(
                "Impossible de lancer Chromium via Playwright. Vérifiez "
                "`.venv/bin/playwright install chromium` et les bibliothèques "
                f"système Arch Linux listées dans README.md. Détail : {exc}"
            ) from exc

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if self.context is not None:
                self.context.close()
        except Exception:
            pass
        finally:
            self.context = None
            self.page = None
            try:
                if self._playwright is not None:
                    self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    @property
    def profile_dir(self) -> Path:
        return self.config.profile_dir
