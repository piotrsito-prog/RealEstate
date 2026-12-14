"""Geokoder Nominatim na nagranych odpowiedziach (GEO-01), bez sieci."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from realestate.config import Geocode
from realestate.db.models import GeocodeCache, GeoPrecision
from realestate.geo import GeocodeBudgetExceeded, Geocoder, GeocodeUnavailable, haversine_m
from realestate.geo.distance import bbox
from realestate.geo.nominatim import cache_key, interpret

FIX = Path(__file__).parent / "fixtures" / "nominatim"


def rec(name: str):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


# zapytanie (parametry bez stałych) → nagrana odpowiedź
RECORDED = {
    ("street", "33A Jana Kazimierza"): "building",
    ("street", "Zajęcza"): "street",
    ("q", "Mokotów, Warszawa"): "district",
}


class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def __call__(self):
        return self.t

    def sleep(self, s: float):
        self.sleeps.append(s)
        self.t += s


@pytest.fixture
def nominatim():
    calls: list[httpx.Request] = []
    status = {"code": 200}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if status["code"] != 200:
            return httpx.Response(status["code"])
        p = dict(req.url.params)
        for (k, v), name in RECORDED.items():
            if p.get(k) == v:
                return httpx.Response(200, json=rec(name))
        return httpx.Response(200, json=rec("empty"))

    clock = Clock()

    def make(**cfg):
        return Geocoder(
            Geocode(**cfg),
            transport=httpx.MockTransport(handler),
            clock=clock,
            sleep=clock.sleep,
        )

    make.calls = calls
    make.status = status
    make.clock = clock
    return make


def test_building_precision(session, nominatim):
    g = nominatim()
    r = g.geocode(session, street="Jana Kazimierza", building_no="33A")
    assert r.precision is GeoPrecision.BUILDING
    assert (r.lat, r.lon) == pytest.approx((52.2228779, 20.9401977))
    assert len(nominatim.calls) == 1
    req = nominatim.calls[0]
    assert req.headers["User-Agent"] == "realestate-personal-tool"
    assert req.url.host == "nominatim.openstreetmap.org" and req.url.path == "/search"
    assert (
        dict(req.url.params).items()
        >= {
            "street": "33A Jana Kazimierza",
            "city": "Warszawa",
            "format": "jsonv2",
            "countrycodes": "pl",
            "limit": "5",
        }.items()
    )


def test_street_precision(session, nominatim):
    r = nominatim().geocode(session, street="Zajęcza")
    assert r.precision is GeoPrecision.STREET and r.lat == pytest.approx(52.2384872)


def test_fallback_to_district(session, nominatim):
    r = nominatim().geocode(session, street="Nieistniejąca Testowa", district="Mokotów")
    assert r.precision is GeoPrecision.DISTRICT and r.lat == pytest.approx(52.1936725)
    assert len(nominatim.calls) == 2


def test_nothing_found(session, nominatim):
    g = nominatim()
    assert g.geocode(session, street="Nieistniejąca Testowa") is None
    assert g.geocode(session, street=None, district=None) is None


def test_cache_no_network_second_time(session, nominatim):
    g = nominatim()
    g.geocode(session, street="Zajęcza")
    g.geocode(session, street="Nieistniejąca Testowa")  # pusty wynik też zapamiętany
    session.commit()
    n = len(nominatim.calls)
    g2 = nominatim()
    assert g2.geocode(session, street="  zajęcza ").precision is GeoPrecision.STREET
    assert g2.geocode(session, street="Nieistniejąca Testowa") is None
    assert len(nominatim.calls) == n and g2.requests == 0
    assert session.scalar(select(func.count()).select_from(GeocodeCache)) == 2


def test_min_interval_between_requests(session, nominatim):
    g = nominatim()
    g.geocode(session, street="Zajęcza")
    nominatim.clock.t += 0.3
    g.geocode(session, street="Nieistniejąca Testowa", district="Mokotów")
    # 3 zapytania: przed 2. czekamy 0,7 s (minęło 0,3), przed 3. pełną sekundę
    assert nominatim.clock.sleeps == pytest.approx([0.7, 1.0])


def test_unavailable_on_429(session, nominatim):
    nominatim.status["code"] = 429
    with pytest.raises(GeocodeUnavailable):
        nominatim().geocode(session, street="Zajęcza")
    assert session.scalar(select(func.count()).select_from(GeocodeCache)) == 0


def test_budget(session, nominatim):
    g = nominatim(max_requests_per_run=1)
    g.geocode(session, street="Zajęcza")
    with pytest.raises(GeocodeBudgetExceeded):
        g.geocode(session, street="Nieistniejąca Testowa")
    # trafienie z pamięci nie zużywa limitu
    assert g.geocode(session, street="Zajęcza").precision is GeoPrecision.STREET


def test_result_outside_city_rejected():
    data = rec("street")
    data[0]["address"]["city"] = "Piaseczno"
    assert interpret(data, "Warszawa") is None


def test_street_in_wrong_district_skipped():
    """W Warszawie są dwie ulice Rejtana — wybierany wynik z dzielnicy ogłoszenia."""
    other = rec("street")[0] | {"lat": "52.2435", "lon": "21.2151"}
    other["address"] = other["address"] | {"suburb": "Wesoła"}
    right = rec("street")[0] | {"lat": "52.2010", "lon": "21.0230"}
    right["address"] = right["address"] | {"suburb": "Mokotów"}
    r = interpret([other, right], "Warszawa", within="Mokotów")
    assert (r.lat, r.lon) == (52.201, 21.023)
    assert interpret([other], "Warszawa", within="Mokotów") is None
    assert interpret([other], "Warszawa").lat == 52.2435


def test_within_district_cached_separately(session, nominatim):
    g = nominatim()
    assert g.geocode(session, street="Zajęcza", within_district="Mokotów") is None
    assert g.geocode(session, street="Zajęcza", within_district="Śródmieście") is not None
    assert g.geocode(session, street="Zajęcza").precision is GeoPrecision.STREET
    assert len(nominatim.calls) == 3


def test_district_query_needs_area_result():
    assert interpret(rec("street"), "Warszawa", district=True) is None
    assert interpret(rec("district"), "Warszawa", district=True).precision is GeoPrecision.DISTRICT


def test_cache_key_normalized():
    assert cache_key({"street": " Zajęcza ", "city": "Warszawa"}) == cache_key(
        {"city": "warszawa", "street": "zajęcza"}
    )


def test_haversine_and_bbox():
    # 0,01° szerokości ≈ 1112 m
    assert haversine_m(52.0, 21.0, 52.01, 21.0) == pytest.approx(1111.95, abs=0.5)
    lat0, lat1, lon0, lon1 = bbox(52.2, 21.0, 1000)
    assert haversine_m(52.2, 21.0, lat1, 21.0) == pytest.approx(1000, abs=0.5)
    assert haversine_m(52.2, 21.0, 52.2, lon1) == pytest.approx(1000, abs=1)
    assert lat0 < 52.2 < lat1 and lon0 < 21.0 < lon1
