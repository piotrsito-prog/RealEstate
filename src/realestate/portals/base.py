"""Wspólny interfejs wtyczek portali i rejestr (SCAN-01).

Wtyczka nie pobiera stron sama — buduje adresy i parsuje HTML; pobieranie (opóźnienia,
blokady, Playwright) robi `realestate.fetch.Fetcher`. Dzięki temu parsowanie testujemy na
zapisanych stronach, a nowy portal to nowy moduł + `register()`.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from realestate.config import SearchProfile
from realestate.db.models import Market


class ParseError(Exception):
    """Strona portalu nie ma oczekiwanych danych."""


@dataclass
class ListingSummary:
    """Pozycja z listy wyników (SCAN-03)."""

    portal_id: str
    url: str
    title: str | None = None
    price: float | None = None
    price_m2: float | None = None
    area_m2: float | None = None
    rooms: int | None = None
    floor: int | None = None
    admin_fee: float | None = None
    street: str | None = None
    district: str | None = None
    city: str | None = None
    agency_name: str | None = None
    is_business: bool | None = None
    published_at: datetime | None = None
    market: Market | None = None
    promoted: bool = False


@dataclass
class ListingDetail:
    """Dane ze strony ogłoszenia (SCAN-05). `raw` — surowe dane do snapshotu."""

    portal_id: str
    title: str | None = None
    price: float | None = None
    area_m2: float | None = None
    rooms: int | None = None
    floor: int | None = None
    floors_total: int | None = None
    market: Market | None = None
    admin_fee: float | None = None
    build_year: int | None = None
    lat: float | None = None
    lon: float | None = None
    street: str | None = None
    district: str | None = None
    city: str | None = None
    description: str | None = None
    agency_name: str | None = None
    agent_name: str | None = None
    is_business: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class SearchPage:
    items: list[ListingSummary]
    current_page: int
    total_pages: int


class Portal(Protocol):
    name: str
    #: znacznik obecny w każdej zwykłej stronie z danymi (wykrywanie blokad/JS)
    page_marker: str

    def search_urls(self, profile: SearchProfile) -> list[str]:
        """Adresy wyszukiwań dla profilu (bez numeru strony)."""
        ...

    def page_url(self, search_url: str, page: int) -> str: ...

    def parse_search(self, html: str) -> SearchPage: ...

    def parse_detail(self, html: str) -> ListingDetail: ...


_REGISTRY: dict[str, Portal] = {}


def register(portal: Portal) -> Portal:
    _REGISTRY[portal.name] = portal
    return portal


def get_portal(name: str) -> Portal | None:
    if not _REGISTRY:
        from . import otodom  # noqa: F401 — rejestracja przy imporcie
    return _REGISTRY.get(name)


_PL = str.maketrans({"ł": "l", "Ł": "L"})


def fold(text: str) -> str:
    """Bez polskich znaków, małe litery ("Praga-Południe" → "praga-poludnie")."""
    t = unicodedata.normalize("NFKD", text.translate(_PL))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.strip().lower()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")
