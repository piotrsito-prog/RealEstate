"""Otodom: adresy wyszukiwania i parsowanie `__NEXT_DATA__` (SCAN-02, SCAN-03, SCAN-05).

Ścieżki JSON zweryfikowane 2026-12-14 — docs/knowledge/otodom.md.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from realestate.config import SearchProfile
from realestate.db.models import Heating, Market, Renovation

from .base import (
    ListingDetail,
    ListingSummary,
    ParseError,
    SearchPage,
    fold,
    register,
    slugify,
    split_street,
)

BASE = "https://www.otodom.pl"
PAGE_SIZE = 36
DAYS_SINCE_CREATED = (1, 3, 7, 14, 30)
CITY_PATHS = {"warszawa": "mazowieckie/warszawa/warszawa/warszawa"}
TRANSACTIONS = {"sale": "sprzedaz", "rent": "wynajem"}

_WORDS = ["ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN"]
ROOMS = {w: i for i, w in enumerate(_WORDS) if i}
_ORDINALS = [
    "GROUND", "FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH",
    "SIXTH", "SEVENTH", "EIGHTH", "NINTH", "TENTH",
]  # fmt: skip
FLOORS = {w: i for i, w in enumerate(_ORDINALS)} | {"CELLAR": -1}

NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


# --- mapowania ------------------------------------------------------------------


def rooms_from(value: Any) -> int | None:
    """ "TWO" / "2" / 2 → 2; "MORE" i nieznane → None."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    s = str(value).strip().upper()
    if s.isdigit():
        return int(s)
    return ROOMS.get(s)


def floor_from(value: Any) -> int | None:
    """ "SIXTH" / "floor_6" / "ground_floor" / "GROUND" → liczba; poddasze, >10 → None."""
    if value is None:
        return None
    if isinstance(value, list):
        value = value[0] if value else None
        if value is None:
            return None
    s = str(value).strip()
    if s.upper() in FLOORS:
        return FLOORS[s.upper()]
    low = s.lower()
    if low in ("ground_floor", "ground", "parter"):
        return 0
    if low == "cellar":
        return -1
    m = re.fullmatch(r"floor_(\d+)", low)
    if m:
        return int(m.group(1))
    return int(low) if low.lstrip("-").isdigit() else None


def _num(v: Any) -> float | None:
    if isinstance(v, dict):
        v = v.get("value")
    if v in (None, ""):
        return None
    try:
        return float(v)
    except TypeError, ValueError:
        return None


def _int(v: Any) -> int | None:
    n = _num(v)
    return int(n) if n is not None else None


def _dt(v: Any) -> datetime | None:
    """ISO 8601 → naiwny UTC."""
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is not None:
        d = d.astimezone(UTC).replace(tzinfo=None)
    return d


def _market(v: Any) -> Market | None:
    s = str(v or "").lower()
    return {"primary": Market.PRIMARY, "secondary": Market.SECONDARY}.get(s)


HEATING = {
    "urban": Heating.URBAN, "gas": Heating.GAS, "electrical": Heating.ELECTRIC,
    "electric": Heating.ELECTRIC, "boiler_room": Heating.BOILER_ROOM,
    "tiled_stove": Heating.TILED_STOVE, "heat_pump": Heating.HEAT_PUMP, "other": Heating.OTHER,
}  # fmt: skip
# stan wykończenia; „to_renovation” (do remontu) nie mówi, czy pełny, czy częściowy — LLM
CONSTRUCTION_STATUS = {"to_completion": Renovation.DEVELOPER, "ready_to_use": Renovation.READY}


def _first(v: Any) -> str:
    if isinstance(v, list):
        v = v[0] if v else None
    return str(v or "").lower()


def _locations(loc: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """(miasto, dzielnica) z `reverseGeocoding.locations`."""
    city = district = None
    for item in ((loc or {}).get("reverseGeocoding") or {}).get("locations") or []:
        level = item.get("locationLevel")
        if level == "city_or_village":
            city = item.get("name")
        elif level == "district":
            district = item.get("name")
    return city, district


def _street(loc: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """(ulica, numer budynku) z `location.address.street`."""
    st = (((loc or {}).get("address") or {}).get("street")) or {}
    return split_street(st.get("name"), st.get("number"))


def _radius(loc: dict[str, Any] | None) -> float | None:
    return _num(((loc or {}).get("mapDetails") or {}).get("radius"))


def html_to_text(s: str | None) -> str | None:
    if not s:
        return None
    t = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", s)
    t = re.sub(r"(?i)<li[^>]*>", "- ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html_lib.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n\s*\n+", "\n\n", t)
    return t.strip() or None


def next_data(html: str) -> dict[str, Any]:
    m = NEXT_RE.search(html)
    if not m:
        raise ParseError("brak __NEXT_DATA__")
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError as e:
        raise ParseError(f"__NEXT_DATA__: błędny JSON: {e}") from e


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


# --- wtyczka --------------------------------------------------------------------


# Pozycja zastępcza w wynikach (od 2026-12-15): `id` z puli 9000xxxxxx wspólny dla
# wszystkich stron, `dateCreated` 1999-02-29, a `slug` za każdym razem wskazuje inne
# ogłoszenie. Prawdziwe ogłoszenie i tak występuje w zwykłych wynikach (SCAN-04).
PLACEHOLDER_MIN_ID = 9_000_000_000


def _is_placeholder(i: dict[str, Any]) -> bool:
    try:
        if int(i["id"]) >= PLACEHOLDER_MIN_ID:
            return True
    except TypeError, ValueError:
        return True
    return str(i.get("dateCreated") or "").startswith("1999-")


class OtodomPortal:
    name = "otodom"
    page_marker = "__NEXT_DATA__"

    def search_urls(self, profile: SearchProfile) -> list[str]:
        city_path = CITY_PATHS.get(fold(profile.city))
        if city_path is None:
            raise ValueError(f"otodom: nieobsługiwane miasto {profile.city!r} (znane: Warszawa)")
        tx = TRANSACTIONS[profile.transaction]
        base = f"{BASE}/pl/wyniki/{tx}/mieszkanie/{city_path}"
        query = urlencode(self.query_params(profile), safe="[],")
        paths = [f"{base}/{slugify(d)}" for d in profile.districts] or [base]
        return [f"{p}?{query}" for p in paths]

    @staticmethod
    def sent_max_age_days(profile: SearchProfile) -> int | None:
        """Okno wieku wysłane do portalu: `max_age_days` zaokrąglone w górę do wartości
        `daysSinceCreated` (1/3/7/14/30); dokładne cięcie robi filtr lokalny (SCAN-11)."""
        if profile.max_age_days is None:
            return None
        return next((d for d in DAYS_SINCE_CREATED if d >= profile.max_age_days), None)

    @staticmethod
    def query_params(profile: SearchProfile) -> dict[str, str]:
        q: dict[str, str] = {"limit": str(PAGE_SIZE)}
        for key, val in [
            ("priceMin", profile.price_min),
            ("priceMax", profile.price_max),
            ("pricePerMeterMin", profile.price_m2_min),
            ("pricePerMeterMax", profile.price_m2_max),
            ("areaMin", profile.area_min),
            ("areaMax", profile.area_max),
        ]:
            if val is not None:
                q[key] = _fmt(val)
        if profile.rooms_min is not None or profile.rooms_max is not None:
            lo = profile.rooms_min or 1
            hi = profile.rooms_max or 10
            words = [_WORDS[i] for i in range(lo, min(hi, 10) + 1)]
            if profile.rooms_max is None:
                words.append("MORE")
            q["roomsNumber"] = "[" + ",".join(words) + "]"
        days = OtodomPortal.sent_max_age_days(profile)
        if days is not None:
            q["daysSinceCreated"] = str(days)
        q["by"] = "LATEST"
        q["direction"] = "DESC"
        return q

    def page_url(self, search_url: str, page: int) -> str:
        parts = urlsplit(search_url)
        q = [(k, v) for k, v in parse_qsl(parts.query) if k != "page"] + [("page", str(page))]
        return urlunsplit(parts._replace(query=urlencode(q, safe="[],")))

    def parse_search(self, html: str) -> SearchPage:
        data = next_data(html)
        try:
            sa = data["props"]["pageProps"]["data"]["searchAds"]
        except (KeyError, TypeError) as e:
            raise ParseError("brak props.pageProps.data.searchAds") from e
        if not sa:
            return SearchPage(items=[], current_page=1, total_pages=0)
        pag = sa.get("pagination") or {}
        items = [
            self._summary(i)
            for i in sa.get("items") or []
            if i.get("id") and i.get("slug") and not _is_placeholder(i)
        ]
        return SearchPage(
            items=items,
            current_page=int(pag.get("currentPage") or 1),
            total_pages=int(pag.get("totalPages") or 0),
        )

    @staticmethod
    def _summary(i: dict[str, Any]) -> ListingSummary:
        loc = i.get("location") or {}
        city, district = _locations(loc)
        dev = i.get("developmentId") or 0
        private = i.get("isPrivateOwner")
        street, building_no = _street(loc)
        return ListingSummary(
            portal_id=str(i["id"]),
            url=f"{BASE}/pl/oferta/{i['slug']}",
            title=i.get("title"),
            price=None if i.get("hidePrice") else _num(i.get("totalPrice")),
            price_m2=_num(i.get("pricePerSquareMeter")),
            area_m2=_num(i.get("areaInSquareMeters")),
            rooms=rooms_from(i.get("roomsNumber")),
            floor=floor_from(i.get("floorNumber")),
            admin_fee=_num(i.get("rentPrice")),
            street=street,
            building_no=building_no,
            district=district,
            city=city,
            agency_name=(i.get("agency") or {}).get("name"),
            is_business=None if private is None else not private,
            published_at=_dt(i.get("createdAtFirst") or i.get("dateCreated")),
            market=Market.PRIMARY if dev else None,
            promoted=bool(i.get("isPromoted")),
            map_radius_m=_radius(loc),
        )

    def parse_detail(self, html: str) -> ListingDetail:
        data = next_data(html)
        ad = ((data.get("props") or {}).get("pageProps") or {}).get("ad")
        if not ad or not ad.get("id"):
            raise ParseError("brak props.pageProps.ad")
        return self.parse_raw(ad)

    def parse_raw(self, ad: dict[str, Any]) -> ListingDetail:
        """Obiekt `ad` (także z migawki `raw_snapshot_ref`) → dane ogłoszenia."""
        ch = {c.get("key"): c.get("value") for c in ad.get("characteristics") or []}
        loc = ad.get("location") or {}
        coords = loc.get("coordinates") or {}
        city, district = _locations(loc)
        adv = str(ad.get("advertiserType") or "").lower()
        street, building_no = _street(loc)
        return ListingDetail(
            portal_id=str(ad["id"]),
            title=ad.get("title"),
            price=_num(ch.get("price")),
            area_m2=_num(ch.get("m")),
            rooms=rooms_from(ch.get("rooms_num")),
            floor=floor_from(ch.get("floor_no")),
            floors_total=_int(ch.get("building_floors_num")),
            market=_market(ad.get("market") or ch.get("market")),
            admin_fee=_num(ch.get("rent")),
            build_year=_int(ch.get("build_year")),
            heating=HEATING.get(_first(ch.get("heating"))),
            renovation=CONSTRUCTION_STATUS.get(_first(ch.get("construction_status"))),
            lat=_num(coords.get("latitude")),
            lon=_num(coords.get("longitude")),
            map_radius_m=_radius(loc),
            street=street,
            building_no=building_no,
            district=district,
            city=city,
            description=html_to_text(ad.get("description")),
            agency_name=(ad.get("agency") or {}).get("name"),
            agent_name=(ad.get("contactDetails") or {}).get("name"),
            is_business={"business": True, "private": False}.get(adv),
            raw=ad,
        )


otodom = register(OtodomPortal())
