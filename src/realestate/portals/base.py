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
from realestate.db.models import Heating, Market, Renovation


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
    building_no: str | None = None
    district: str | None = None
    city: str | None = None
    agency_name: str | None = None
    is_business: bool | None = None
    published_at: datetime | None = None
    market: Market | None = None
    promoted: bool = False
    #: promień przybliżenia pinezki na mapie portalu (m); 0 = dokładna
    map_radius_m: float | None = None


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
    heating: Heating | None = None
    renovation: Renovation | None = None  # ze stanu wykończenia portalu (gdy jednoznaczny)
    lat: float | None = None
    lon: float | None = None
    map_radius_m: float | None = None
    street: str | None = None
    building_no: str | None = None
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

    def parse_raw(self, raw: dict[str, Any]) -> ListingDetail:
        """Surowe dane z migawki (`ListingDetail.raw`) → dane ogłoszenia."""
        ...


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


_STREET_PREFIX = re.compile(r"^(?:ul\.|ul\s|ulica\s)\s*", re.I)
_STREET_ABBR = [
    (re.compile(r"^al\.\s*", re.I), "aleja "),
    (re.compile(r"^pl\.\s*", re.I), "plac "),
    (re.compile(r"^os\.\s*", re.I), "osiedle "),
]
# numer budynku na końcu nazwy: "Jana Kazimierza 33A/18", "Puławska 12 m. 5", "Prosta 2-4"
_TRAILING_NO = re.compile(
    r"^(?P<street>.*?\D)\s+(?P<no>\d+[a-zA-Z]?(?:-\d+[a-zA-Z]?)?)(?:\s*(?:/|m\.|lok\.)\s*\w+)?$"
)
_NO = re.compile(r"^\d+[a-zA-Z]?(?:-\d+[a-zA-Z]?)?")


def split_street(name: str | None, number: str | None = None) -> tuple[str | None, str | None]:
    """Nazwa ulicy z portalu → (ulica bez prefiksu „ul.”, numer budynku bez numeru lokalu).

    >>> split_street("ul. Zajęcza")
    ('Zajęcza', None)
    >>> split_street("Jana Kazimierza 33A/18")
    ('Jana Kazimierza', '33A')
    """
    if not name or not name.strip():
        return None, None
    s = re.sub(r"\s+", " ", name.strip().strip(","))
    s = _STREET_PREFIX.sub("", s)
    for rx, repl in _STREET_ABBR:
        s = rx.sub(repl, s)
    no = None
    m = _TRAILING_NO.match(s)
    if m:
        s, no = m.group("street").strip().rstrip(","), m.group("no")
    if number:
        m2 = _NO.match(str(number).strip())
        no = m2.group(0) if m2 else no
    return (s or None), (no.upper() if no else None)
