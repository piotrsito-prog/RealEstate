"""Wykrywanie stron blokady, wyzwań Cloudflare i CAPTCHA (SCAN-09, decyzja 0005).

Wykrywamy tylko po to, by przerwać skan portalu — niczego nie obchodzimy.
"""

from __future__ import annotations

# Znaczniki stron wyzwań/blokad (małe litery). Zwykłe strony Cloudflare też ładują
# skrypty `challenge-platform`, dlatego strona z oczekiwanym znacznikiem danych
# (np. `__NEXT_DATA__`) nie jest uznawana za blokadę.
BLOCK_MARKERS: tuple[tuple[str, str], ...] = (
    ("<title>just a moment", "cloudflare-challenge"),
    ("attention required! | cloudflare", "cloudflare-block"),
    ("cf-chl-", "cloudflare-challenge"),
    ("__cf_chl", "cloudflare-challenge"),
    ("challenge-form", "cloudflare-challenge"),
    ("cf_chl_opt", "cloudflare-challenge"),
    ("captcha-delivery.com", "captcha"),
    ("datadome", "captcha"),
    ("g-recaptcha", "captcha"),
    ("h-captcha", "captcha"),
    ("cf-turnstile", "captcha"),
    ("request blocked", "blocked"),
    ("access denied", "blocked"),
)

BLOCK_STATUSES = frozenset({403, 429})


class FetchError(Exception):
    """Nieudane pobranie strony (po ponowieniach)."""


class NotFound(FetchError):
    """Strona nie istnieje (404/410) — np. ogłoszenie usunięte."""


class PortalBlocked(FetchError):
    """Portal zablokował dostęp (CAPTCHA, wyzwanie wymagające interakcji, 403/429)."""

    def __init__(self, portal: str, reason: str, url: str = "") -> None:
        self.portal = portal
        self.reason = reason
        self.url = url
        super().__init__(f"{portal}: blocked ({reason}) {url}".rstrip())


def detect_block(status: int, html: str, expect: str | None = None) -> str | None:
    """Powód blokady albo None, gdy strona wygląda na zwykłą.

    `expect` — znacznik, który ma zwykła strona z danymi (np. `__NEXT_DATA__`).
    """
    if status in BLOCK_STATUSES:
        return f"http-{status}"
    if expect is not None and expect in html:
        return None
    low = html.lower()
    for marker, reason in BLOCK_MARKERS:
        if marker in low:
            return reason
    return None
