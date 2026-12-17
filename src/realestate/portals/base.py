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
    #: `published_at` oszacowane (Adresowo: z numeru ID — SCAN-02), nie podane przez portal
    published_at_estimated: bool = False
    market: Market | None = None
    promoted: bool = False
    #: promień przybliżenia pinezki na mapie portalu (m); 0 = dokładna
    map_radius_m: float | None = None
    #: współrzędne dokładnej pinezki z wyników (OLX); przybliżone nie są podawane
    lat: float | None = None
    lon: float | None = None
    #: ogłoszenie jest kopią z innego portalu (OLX → Otodom: link oryginału) — SCAN-10
    external_url: str | None = None
    #: klucz źródła oferty `<portal>:<id>` lub `domy:<konto>:<numer>` (Oferty.net) — DATA-14
    source_ref: str | None = None
    #: typ ogłoszeniodawcy, gdy portal go podaje: private / agency / developer / municipality
    seller: str | None = None
    #: pełne dane ogłoszenia, gdy są już w wynikach (OLX) — bez otwierania strony (SCAN-05)
    detail: ListingDetail | None = field(default=None, repr=False)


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
    #: telefon oferenta wprost w stronie ogłoszenia (Oferty.net, bez „pokaż numer”) — SCAN-06
    phone: str | None = None
    #: data dodania ze strony ogłoszenia (Adresowo: „dodana wczoraj”, dokładna do 7 dni)
    published_at: datetime | None = None
    #: górna granica daty, gdy strona podaje tylko „ponad tydzień/miesiąc temu”
    published_before: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class SearchPage:
    items: list[ListingSummary]
    current_page: int
    total_pages: int
    #: licznik portalu przekracza limit stron — część ofert poza zasięgiem listy (SCAN-11)
    truncated: bool = False
    #: zwykłe (niewyróżnione) pozycje od najnowszych — wczesny koniec listy (SCAN-02)
    sorted_by_date: bool = False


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


class PageFetcher(Protocol):
    def get(self, url: str, *, portal: str, expect: str | None = None) -> str: ...


class PhonePortal(Protocol):
    """Opcjonalne rozszerzenie wtyczki: telefon z portalu („pokaż numer”, SCAN-06).

    Tylko gdy portal udostępnia numer bez CAPTCHA i bez ukrywania automatu (decyzja 0010);
    Otodom i OLX tego nie implementują. Zwraca numer (dowolny zapis) albo None.
    """

    def fetch_phone(self, portal_id: str, url: str, fetcher: PageFetcher) -> str | None: ...


def parse_search_at(portal: Portal, html: str, now: datetime) -> SearchPage:
    """Strona wyników; wtyczka z datami względnymi (`relative_dates`) dostaje chwilę skanu."""
    if getattr(portal, "relative_dates", False):
        return portal.parse_search(html, now=now)  # type: ignore[call-arg]
    return portal.parse_search(html)


def detail_marker(portal: Portal) -> str:
    """Znacznik zwykłej strony ogłoszenia (`detail_marker`, domyślnie `page_marker`)."""
    return getattr(portal, "detail_marker", None) or portal.page_marker


def supports_phone(portal: object) -> bool:
    return callable(getattr(portal, "fetch_phone", None))


_REGISTRY: dict[str, Portal] = {}


def register(portal: Portal) -> Portal:
    _REGISTRY[portal.name] = portal
    return portal


def get_portal(name: str) -> Portal | None:
    if name not in _REGISTRY:
        from . import adresowo, oferty_net, olx, otodom  # noqa: F401 — rejestracja przy imporcie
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


# --- telefony (SCAN-06) ----------------------------------------------------------------

# Prefiksy komórkowe w Polsce (numer 9-cyfrowy); stacjonarne pomijamy — w opisach częściej
# są to numery biur, a ryzyko pomyłki z innymi liczbami (KW, NIP) większe.
MOBILE_PREFIXES = ("45", "50", "51", "53", "57", "60", "66", "69", "72", "73", "78", "79", "88")
_PHONE_RE = re.compile(
    r"(?<![\d/.,-])(?:(?:\+|00)\s?48[\s.-]?)?(\d{3})[\s.-]?(\d{3})[\s.-]?(\d{3})(?![\d/.,]\d|\d)"
)


def normalize_phone(text: str | None) -> str | None:
    """Numer w dowolnym zapisie → „+48XXXXXXXXX” (9 cyfr krajowych) albo None."""
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if digits.startswith("0048"):
        digits = digits[4:]
    elif digits.startswith("48") and len(digits) == 11:
        digits = digits[2:]
    return f"+48{digits}" if len(digits) == 9 and digits[0] != "0" else None


def extract_phone(text: str | None) -> str | None:
    """Pierwszy numer komórkowy z tekstu ogłoszenia (znormalizowany) albo None."""
    if not text:
        return None
    for m in _PHONE_RE.finditer(text):
        digits = "".join(m.groups())
        if digits[:2] in MOBILE_PREFIXES:
            return "+48" + digits
    return None
