"""Playwright z trwałym profilem przeglądarki (SCAN-08, SCAN-09, decyzja 0005).

Zwykłe Chromium Playwright, bez wtyczek „stealth” i bez ukrywania automatu. Baner zgody na
cookies jest akceptowany. Wyzwanie, które przeglądarka przechodzi sama, jest akceptowalne;
CAPTCHA wykrywa `detect_block` po stronie wywołującego.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Przyciski akceptacji cookies (OneTrust — Otodom/OLX).
COOKIE_ACCEPT_SELECTORS = ("#onetrust-accept-btn-handler",)

PORTAL_HOME = {
    "otodom": "https://www.otodom.pl/",
    "olx": "https://www.olx.pl/",
    "adresowo": "https://adresowo.pl/",
    "oferty_net": "https://www.oferty.net/",
}


def profile_dir_for(base: Path, portal: str) -> Path:
    return base / portal


def accept_cookies(page: Any, timeout_ms: int = 3000) -> bool:
    """Kliknij „akceptuję” na banerze cookies, jeśli się pojawi. True — kliknięto."""
    for sel in COOKIE_ACCEPT_SELECTORS:
        try:
            btn = page.locator(sel)
            btn.wait_for(state="visible", timeout=timeout_ms)
            btn.click()
            log.info("zaakceptowano baner cookies (%s)", sel)
            return True
        except Exception:
            continue
    return False


class BrowserFetcher:
    """Pobiera strony bezgłową przeglądarką z trwałym profilem (osobnym dla portalu)."""

    def __init__(self, profile_dir: Path, *, timeout_s: float = 30, headless: bool = True):
        from playwright.sync_api import sync_playwright

        profile_dir.mkdir(parents=True, exist_ok=True)
        self.timeout_ms = int(timeout_s * 1000)
        self._pw = sync_playwright().start()
        try:
            self._ctx = self._pw.chromium.launch_persistent_context(
                str(profile_dir), headless=headless, locale="pl-PL"
            )
        except Exception:
            self._pw.stop()
            raise
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._cookies_checked = False

    def get(self, url: str, expect: str | None = None) -> tuple[int, str]:
        resp = self._page.goto(url, timeout=self.timeout_ms, wait_until="domcontentloaded")
        status = resp.status if resp is not None else 0
        if not self._cookies_checked:
            accept_cookies(self._page)
            self._cookies_checked = True
        if expect == "__NEXT_DATA__":
            # wyzwanie przechodzone samoczynnie kończy się przeładowaniem strony z danymi
            try:
                self._page.wait_for_selector(
                    "script#__NEXT_DATA__", state="attached", timeout=self.timeout_ms
                )
                status = 200 if status in (403, 503) else status
            except Exception:
                log.warning("brak __NEXT_DATA__ po %s ms: %s", self.timeout_ms, url)
        return status, self._page.content()

    def close(self) -> None:
        try:
            self._ctx.close()
        finally:
            self._pw.stop()


def browser_login(profile_dir: Path, portal: str) -> None:
    """Widoczne okno z tym samym profilem; użytkownik przechodzi test i zamyka okno."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(profile_dir), headless=False, locale="pl-PL"
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(PORTAL_HOME.get(portal, PORTAL_HOME["otodom"]))
        accept_cookies(page)
        # czekaj, aż użytkownik zamknie okno (ostatnią kartę) lub całą przeglądarkę
        while ctx.pages:
            try:
                ctx.pages[0].wait_for_event("close", timeout=0)
            except Exception:
                break
        ctx.close()
