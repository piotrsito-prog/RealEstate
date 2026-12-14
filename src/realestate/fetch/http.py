"""Pobieranie przez HTTP z opóźnieniami i ponowieniami; Playwright po blokadzie (SCAN-07).

Kolejność: zwykłe zapytanie httpx → przy blokadzie (lub braku danych, gdy strona wymaga
JS) ta sama strona przez przeglądarkę z trwałym profilem; od tej chwili portal jest
pobierany przeglądarką do końca przebiegu. Blokada także w przeglądarce → `PortalBlocked`.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from typing import Protocol

import httpx

from realestate.config import Scan

from .blocking import FetchError, NotFound, PortalBlocked, detect_block

log = logging.getLogger(__name__)

RETRY_BASE_S = 2.0


class PageSource(Protocol):
    """Źródło strony renderowanej w przeglądarce (BrowserFetcher lub atrapa w testach)."""

    def get(self, url: str, expect: str | None = None) -> tuple[int, str]: ...

    def close(self) -> None: ...


BrowserFactory = Callable[[str], PageSource]


class Fetcher:
    def __init__(
        self,
        scan_cfg: Scan,
        *,
        browser_factory: BrowserFactory | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.cfg = scan_cfg
        self._browser_factory = browser_factory
        self._browsers: dict[str, PageSource] = {}
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._requests = 0
        self.client = httpx.Client(
            transport=transport,
            timeout=scan_cfg.timeout_s,
            follow_redirects=True,
            headers={
                "User-Agent": scan_cfg.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.5",
            },
        )

    # --- API -------------------------------------------------------------------

    def get(self, url: str, *, portal: str, expect: str | None = None) -> str:
        """HTML strony. Rzuca `NotFound`, `PortalBlocked` lub `FetchError`."""
        if portal in self._browsers:
            return self._via_browser(url, portal, expect)
        status, html = self._http_get(url)
        if status in (404, 410):
            raise NotFound(f"{status} {url}")
        reason = detect_block(status, html, expect)
        if reason is None and expect is not None and expect not in html:
            reason = "no-data"  # strona bez danych — może wymagać JS
        if reason is None:
            return html
        log.warning("%s: HTTP zablokowane (%s), próba przez przeglądarkę: %s", portal, reason, url)
        if self._browser_factory is None:
            raise PortalBlocked(portal, reason, url)
        self._browsers[portal] = self._browser_factory(portal)
        return self._via_browser(url, portal, expect)

    def close(self) -> None:
        self.client.close()
        for b in self._browsers.values():
            try:
                b.close()
            except Exception:  # pragma: no cover - sprzątanie
                log.exception("zamykanie przeglądarki")
        self._browsers.clear()

    def __enter__(self) -> Fetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- wewnętrzne ------------------------------------------------------------

    def _polite_delay(self) -> None:
        if self._requests > 0:
            lo, hi = self.cfg.delay_s
            self._sleep(self._rng.uniform(lo, hi))
        self._requests += 1

    def _http_get(self, url: str) -> tuple[int, str]:
        attempts = self.cfg.max_retries + 1
        last: Exception | None = None
        for attempt in range(attempts):
            if attempt:
                self._sleep(RETRY_BASE_S * 2 ** (attempt - 1))
            self._polite_delay()
            try:
                r = self.client.get(url)
            except httpx.TransportError as e:  # timeout, połączenie
                last = e
                log.warning("błąd połączenia (%s/%s) %s: %s", attempt + 1, attempts, url, e)
                continue
            if r.status_code >= 500:
                last = FetchError(f"HTTP {r.status_code}")
                log.warning("HTTP %s (%s/%s) %s", r.status_code, attempt + 1, attempts, url)
                continue
            return r.status_code, r.text
        raise FetchError(f"nie udało się pobrać {url}: {last}")

    def _via_browser(self, url: str, portal: str, expect: str | None) -> str:
        self._polite_delay()
        try:
            status, html = self._browsers[portal].get(url, expect)
        except PortalBlocked:
            raise
        except Exception as e:
            raise FetchError(f"przeglądarka: {e}") from e
        if status in (404, 410):
            raise NotFound(f"{status} {url}")
        reason = detect_block(status, html, expect)
        if reason is None and expect is not None and expect not in html:
            reason = "no-data"
        if reason is not None:
            raise PortalBlocked(portal, reason, url)
        return html
