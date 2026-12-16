"""OLX: adresy wyszukiwania i parsowanie `window.__PRERENDERED_STATE__` (SCAN-10).

Wyniki wyszukiwania zawierają pełne dane ogłoszenia (opis, parametry, mapa, sprzedawca) —
`ListingSummary.detail` niesie je od razu, więc strony ogłoszenia nie otwieramy. Kopie ogłoszeń
Otodom mają `externalUrl` (link Otodom) — usługa skanu nie tworzy z nich nieruchomości.

Ścieżki JSON zweryfikowane 2026-12-16 — docs/knowledge/olx.md.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from realestate.config import SearchProfile
from realestate.db.models import Market

from .base import (
    ListingDetail,
    ListingSummary,
    ParseError,
    SearchPage,
    fold,
    register,
    split_street,
)
from .otodom import html_to_text

BASE = "https://www.olx.pl"
CATEGORY_PATHS = {
    "sale": "nieruchomosci/mieszkania/sprzedaz",
    "rent": "nieruchomosci/mieszkania/wynajem",
}
RENT_CATEGORY_ID = 15
CITY_SLUGS = {"warszawa": "warszawa"}
#: maks. stron wyników (OLX pokazuje najwyżej 1000 pozycji po 40)
MAX_PAGES = 25
# `search[district_id]` — z `metaData.facets.district` (2026-12-16)
DISTRICT_IDS = {
    "srodmiescie": 351, "mokotow": 353, "ochota": 355, "wlochy": 357, "wola": 359,
    "rembertow": 361, "zoliborz": 363, "bialoleka": 365, "bemowo": 367, "bielany": 369,
    "ursus": 371, "ursynow": 373, "wilanow": 375, "targowek": 377, "praga-polnoc": 379,
    "praga-poludnie": 381, "wawer": 383, "wesola": 533,
}  # fmt: skip
ROOM_WORDS = {1: "one", 2: "two", 3: "three", 4: "four"}  # „four” = 4 i więcej
ROOMS = {w: n for n, w in ROOM_WORDS.items()}
OTODOM_PARTNER = "otodom_pl"

STATE_RE = re.compile(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:[^"\\]|\\.)*")', re.S)
# ulica w tytule/opisie ogłoszenia najmu („ul. Marzanny 5”, „al. Jana Pawła II”); kolejne słowa
# nazwy — od wielkiej litery, ≥ 3 znaki (bez „Na”, „OD”), kropka kończy nazwę
_UPPER = "A-ZĄĆĘŁŃÓŚŹŻ"
STREET_RE = re.compile(
    rf"\b(?:ul\.?|ulica|ulicy|al\.|aleja|alei|pl\.|plac|placu)\s+"
    rf"((?:[{_UPPER}][\w\-]*|\d+)(?:\s+(?:[{_UPPER}][\w\-]{{2,}}|(?:I{{1,3}}|IV|VI{{0,3}}|V)\b)){{0,2}}"
    rf"(?:\s+\d+[a-zA-Z]?\b)?)"
)


def state(html: str) -> dict[str, Any]:
    """`window.__PRERENDERED_STATE__` (JSON zapisany jako łańcuch JS) → słownik."""
    m = STATE_RE.search(html)
    if not m:
        raise ParseError("brak window.__PRERENDERED_STATE__")
    try:
        return json.loads(json.loads(m.group(1)))
    except (json.JSONDecodeError, TypeError) as e:
        raise ParseError(f"__PRERENDERED_STATE__: błędny JSON: {e}") from e


# --- mapowania ------------------------------------------------------------------


def _num(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def floor_from(v: Any) -> int | None:
    """ "floor_3" → 3, "floor_0" → 0 (parter), "floor_-1" → -1; „powyżej 10” (11), poddasze
    (17) i nieznane → None."""
    m = re.fullmatch(r"floor_(-?\d+)", str(v or ""))
    if not m:
        return None
    n = int(m.group(1))
    return n if -1 <= n <= 10 else None


def _dt(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d


def street_from_text(*texts: str | None) -> tuple[str | None, str | None]:
    """Pierwsza ulica („ul. …”) z tekstów → (ulica, numer). Forma bywa odmieniona."""
    for t in texts:
        if not t:
            continue
        m = STREET_RE.search(t)
        if m:
            return split_street(m.group(1))
    return None, None


def is_otodom_copy(ad: dict[str, Any]) -> bool:
    return (ad.get("partner") or {}).get("code") == OTODOM_PARTNER or "otodom.pl" in str(
        ad.get("externalUrl") or ""
    )


def otodom_key(url: str | None) -> str | None:
    """Link Otodom → stały klucz ogłoszenia (`ID4Edwa` z końca adresu)."""
    if not url:
        return None
    path = urlsplit(url).path.rstrip("/")
    tail = path.rsplit("-", 1)[-1] if "-" in path else ""
    return tail if re.fullmatch(r"ID\w+", tail) else None


# --- wtyczka --------------------------------------------------------------------


class OlxPortal:
    name = "olx"
    page_marker = "__PRERENDERED_STATE__"

    def search_urls(self, profile: SearchProfile) -> list[str]:
        city = CITY_SLUGS.get(fold(profile.city))
        if city is None:
            raise ValueError(f"olx: nieobsługiwane miasto {profile.city!r} (znane: Warszawa)")
        base = f"{BASE}/{CATEGORY_PATHS[profile.transaction]}/{city}/"
        q = self.query_params(profile)
        if not profile.districts:
            return [f"{base}?{urlencode(q)}"]
        urls = []
        for d in profile.districts:
            did = DISTRICT_IDS.get(fold(d).replace(" ", "-"))
            if did is None:
                raise ValueError(f"olx: nieznana dzielnica {d!r}")
            urls.append(f"{base}?{urlencode([*q, ('search[district_id]', str(did))])}")
        return urls

    @staticmethod
    def query_params(profile: SearchProfile) -> list[tuple[str, str]]:
        q: list[tuple[str, str]] = [("search[order]", "created_at:desc")]
        pairs = [
            ("price", profile.price_min, profile.price_max),
            ("m", profile.area_min, profile.area_max),
        ]
        if profile.transaction == "sale":
            pairs.append(("price_per_m", profile.price_m2_min, profile.price_m2_max))
        for key, lo, hi in pairs:
            if lo is not None:
                q.append((f"search[filter_float_{key}:from]", _fmt(lo)))
            if hi is not None:
                q.append((f"search[filter_float_{key}:to]", _fmt(hi)))
        if profile.rooms_min is not None or profile.rooms_max is not None:
            lo = min(profile.rooms_min or 1, 4)
            hi = min(profile.rooms_max or 4, 4)
            for i, n in enumerate(range(lo, hi + 1)):
                q.append((f"search[filter_enum_rooms][{i}]", ROOM_WORDS[n]))
        return q

    def page_url(self, search_url: str, page: int) -> str:
        parts = urlsplit(search_url)
        q = [(k, v) for k, v in parse_qsl(parts.query) if k != "page"]
        if page > 1:
            q.append(("page", str(page)))
        return urlunsplit(parts._replace(query=urlencode(q)))

    def parse_search(self, html: str) -> SearchPage:
        st = state(html)
        try:
            lst = st["listing"]["listing"]
        except (KeyError, TypeError) as e:
            raise ParseError("brak listing.listing") from e
        items = [self.summary(ad) for ad in lst.get("ads") or [] if ad.get("id") and ad.get("url")]
        return SearchPage(
            items=items,
            current_page=int(lst.get("pageNumber") or 0) + 1,  # OLX liczy od 0
            total_pages=min(int(lst.get("totalPages") or 0), MAX_PAGES),
        )

    def summary(self, ad: dict[str, Any]) -> ListingSummary:
        d = self.parse_raw(ad)
        copy = is_otodom_copy(ad)
        return ListingSummary(
            portal_id=d.portal_id,
            url=str(ad["url"]).split("?")[0],
            title=d.title,
            price=d.price,
            price_m2=_num(_params(ad).get("price_per_m")),
            area_m2=d.area_m2,
            rooms=d.rooms,
            floor=d.floor,
            admin_fee=d.admin_fee,
            street=d.street,
            building_no=d.building_no,
            district=d.district,
            city=d.city,
            agency_name=d.agency_name,
            is_business=d.is_business,
            published_at=_dt(ad.get("createdTime")),
            market=d.market,
            promoted=bool(ad.get("isPromoted")),
            map_radius_m=d.map_radius_m,
            lat=d.lat,
            lon=d.lon,
            external_url=(ad.get("externalUrl") or None) if copy else None,
            detail=d,
        )

    def parse_detail(self, html: str) -> ListingDetail:
        ad = ((state(html).get("ad") or {}).get("ad")) or {}
        if not ad.get("id"):
            raise ParseError("brak ad.ad")
        return self.parse_raw(ad)

    def parse_raw(self, ad: dict[str, Any]) -> ListingDetail:
        """Obiekt ogłoszenia (wyniki, strona ogłoszenia, migawka) → dane ogłoszenia."""
        p = _params(ad)
        price = _num(((ad.get("price") or {}).get("regularPrice") or {}).get("value"))
        loc = ad.get("location") or {}
        mp = ad.get("map") or {}
        exact = bool(mp.get("show_detailed")) and _num(mp.get("radius")) == 0
        radius = _num(mp.get("radius"))
        user = ad.get("user") or {}
        business = ad.get("isBusiness")
        rent = ((ad.get("category") or {}).get("id")) == RENT_CATEGORY_ID
        admin_fee = _num(p.get("rent"))
        if admin_fee is not None and (admin_fee <= 0 or admin_fee == price):
            admin_fee = None  # „czynsz” równy cenie najmu — błąd ogłoszeniodawcy
        street, number = (
            street_from_text(ad.get("title"), _plain(ad.get("description")))
            if rent
            else (None, None)
        )
        contact = (ad.get("contact") or {}).get("name") or user.get("name")
        # biuro: nazwa firmy; bez niej (kopie Otodom) `user.name` to osoba — agent, nie biuro
        agency = (user.get("company_name") or None) if business else None
        return ListingDetail(
            portal_id=str(ad["id"]),
            title=ad.get("title"),
            price=price,
            area_m2=_num(p.get("m")),
            rooms=ROOMS.get(str(p.get("rooms") or "")),
            floor=floor_from(p.get("floor_select")),
            market={"primary": Market.PRIMARY, "secondary": Market.SECONDARY}.get(
                str(p.get("market") or "")
            ),
            admin_fee=admin_fee,
            lat=_num(mp.get("lat")) if exact else None,
            lon=_num(mp.get("lon")) if exact else None,
            map_radius_m=0.0 if exact else (radius * 1000 if radius is not None else None),
            street=street,
            building_no=number,
            district=loc.get("districtName"),
            city=loc.get("cityName"),
            description=html_to_text(ad.get("description")),
            agency_name=agency or None,
            agent_name=(contact if business and contact and contact != agency else None),
            is_business=None if business is None else bool(business),
            raw=ad,
        )


def _params(ad: dict[str, Any]) -> dict[str, Any]:
    return {x.get("key"): x.get("normalizedValue") for x in ad.get("params") or []}


def _plain(s: str | None) -> str | None:
    return html_to_text(s) if s else None


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


olx = register(OlxPortal())
