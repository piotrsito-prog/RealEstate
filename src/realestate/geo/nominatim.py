"""Geokodowanie przez Nominatim (OpenStreetMap) z pamięcią podręczną `geocode_cache` (GEO-01).

Zasady korzystania z publicznego Nominatim: maks. 1 zapytanie/s, identyfikujący User-Agent
(nazwa aplikacji, bez danych osobowych), wyniki zapamiętywane. Zapytania strukturalne:
ulica + numer → precyzja `building`, ulica → `street`, dzielnica → `district`.
Puste wyniki też trafiają do pamięci (bez ponawiania zapytań o nieistniejące adresy).
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import Session

from realestate.config import Geocode
from realestate.db.base import utcnow
from realestate.db.models import GeocodeCache, GeoPrecision
from realestate.portals.base import fold

log = logging.getLogger(__name__)

CANDIDATES = 5  # wyników na zapytanie — wybór zgodnego z dzielnicą
_SUBURB_KEYS = ("suburb", "city_district", "borough")
_DISTRICT_TYPES = {"suburb", "city_district", "borough", "quarter", "neighbourhood", "district"}


class GeocodeUnavailable(Exception):
    """Nominatim niedostępny (błąd sieci, 429, 5xx) — przerwij geokodowanie w tym przebiegu."""


class GeocodeBudgetExceeded(Exception):
    """Wyczerpany limit zapytań sieciowych w przebiegu (`geocode.max_requests_per_run`)."""


@dataclass(frozen=True)
class GeoResult:
    lat: float
    lon: float
    precision: GeoPrecision


class Geocoder:
    def __init__(
        self,
        cfg: Geocode,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self.requests = 0  # zapytania sieciowe w tym przebiegu
        self.client = httpx.Client(
            transport=transport,
            base_url=cfg.base_url,
            timeout=cfg.timeout_s,
            headers={"User-Agent": cfg.user_agent, "Accept-Language": "pl"},
        )

    def close(self) -> None:
        self.client.close()

    # --- API -------------------------------------------------------------------

    def geocode(
        self,
        session: Session,
        *,
        street: str | None,
        building_no: str | None = None,
        district: str | None = None,
        city: str | None = "Warszawa",
        within_district: str | None = None,
    ) -> GeoResult | None:
        """Najdokładniejszy znaleziony wynik: budynek → ulica → dzielnica.

        `within_district` — ulica musi leżeć w tej dzielnicy (w mieście bywa kilka ulic o tej
        samej nazwie). `district` — zapasowe zapytanie o środek dzielnicy.
        Rzuca `GeocodeUnavailable` lub `GeocodeBudgetExceeded` (wynik nieustalony — ponów
        w kolejnym przebiegu); `None` = adresu nie znaleziono.
        """
        city = city or "Warszawa"
        if street and building_no:
            params = {"street": f"{building_no} {street}", "city": city}
            r = self.lookup(session, params, city, within=within_district)
            if r is not None:
                return r
        if street:
            r = self.lookup(session, {"street": street, "city": city}, city, within=within_district)
            if r is not None:
                return r
        if district:
            return self.lookup(session, {"q": f"{district}, {city}"}, city, district=True)
        return None

    def lookup(
        self,
        session: Session,
        params: dict[str, str],
        city: str,
        *,
        district: bool = False,
        within: str | None = None,
    ) -> GeoResult | None:
        key = cache_key({**params, "in": within} if within else params)
        cached = session.get(GeocodeCache, key)
        if cached is not None:
            if cached.lat is None or cached.lon is None or cached.precision is None:
                return None
            return GeoResult(cached.lat, cached.lon, cached.precision)
        data = self._request(params)
        result = interpret(data, city, district=district, within=within)
        session.add(
            GeocodeCache(
                query=key,
                lat=result.lat if result else None,
                lon=result.lon if result else None,
                precision=result.precision if result else None,
                created_at=utcnow(),
            )
        )
        session.flush()
        return result

    # --- wewnętrzne ------------------------------------------------------------

    def _throttle(self) -> None:
        if self._last is not None:
            wait = self.cfg.min_interval_s - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def _request(self, params: dict[str, str]) -> list[dict[str, Any]]:
        if self.requests >= self.cfg.max_requests_per_run:
            raise GeocodeBudgetExceeded(
                f"limit {self.cfg.max_requests_per_run} zapytań Nominatim w przebiegu"
            )
        self._throttle()
        self.requests += 1
        query = {
            **params,
            "format": "jsonv2",
            "addressdetails": "1",
            "limit": str(CANDIDATES),
            "countrycodes": "pl",
        }
        try:
            r = self.client.get("/search", params=query)
        except httpx.TransportError as e:
            raise GeocodeUnavailable(f"Nominatim: {e}") from e
        if r.status_code != 200:
            raise GeocodeUnavailable(f"Nominatim: HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as e:
            raise GeocodeUnavailable(f"Nominatim: błędny JSON: {e}") from e
        log.debug("nominatim %s → %d wyników", params, len(data))
        return data if isinstance(data, list) else []


def cache_key(params: dict[str, str]) -> str:
    """Znormalizowane zapytanie (kolejność kluczy, wielkość liter, spacje)."""
    parts = [f"{k}={re.sub(r'\s+', ' ', v.strip().lower())}" for k, v in sorted(params.items())]
    return "&".join(parts)


def interpret(
    data: list[dict[str, Any]], city: str, *, district: bool = False, within: str | None = None
) -> GeoResult | None:
    """Pierwszy pasujący wynik → współrzędne i precyzja.

    Odrzucane: wyniki spoza miasta, a przy `within` — spoza wskazanej dzielnicy (porównanie
    z `address.suburb`; wynik bez informacji o dzielnicy nie jest odrzucany).
    """
    for hit in data or []:
        r = _one(hit, city, district=district, within=within)
        if r is not None:
            return r
    return None


def _one(hit: dict[str, Any], city: str, *, district: bool, within: str | None) -> GeoResult | None:
    addr = hit.get("address") or {}
    found_city = addr.get("city") or addr.get("town") or addr.get("village")
    if found_city is not None and fold(found_city) != fold(city):
        log.info("nominatim: wynik spoza miasta %s: %s", city, hit.get("display_name"))
        return None
    if within:
        suburbs = [addr[k] for k in _SUBURB_KEYS if addr.get(k)]
        if suburbs and fold(within) not in {fold(x) for x in suburbs}:
            log.info("nominatim: wynik spoza dzielnicy %s: %s", within, hit.get("display_name"))
            return None
    try:
        lat, lon = float(hit["lat"]), float(hit["lon"])
    except KeyError, TypeError, ValueError:
        return None
    if district:
        if hit.get("addresstype") not in _DISTRICT_TYPES and hit.get("type") != "administrative":
            return None
        return GeoResult(lat, lon, GeoPrecision.DISTRICT)
    if addr.get("house_number"):
        return GeoResult(lat, lon, GeoPrecision.BUILDING)
    if addr.get("road") or hit.get("category") == "highway":
        return GeoResult(lat, lon, GeoPrecision.STREET)
    return None
