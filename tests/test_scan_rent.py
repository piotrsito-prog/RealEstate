"""Skan ofert najmu i ich lokalizacja (RENT-01, RENT-02, GEO-01) — bez sieci."""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from realestate.config import load_config
from realestate.db.models import GeoPrecision, Listing, Rental
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.geo import GeocodeBudgetExceeded, GeocodeUnavailable, GeoResult
from realestate.services.scan import rentals_for_average, scan

from .conftest import write_config

FIX = Path(__file__).parent / "fixtures" / "otodom"
NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
NOW = datetime(2026, 12, 14, 18, 0, 0)


def _data(name: str) -> dict:
    return json.loads(NEXT_RE.search((FIX / name).read_text(encoding="utf-8")).group(1))


BASE_ITEM = _data("search_rent.html")["props"]["pageProps"]["data"]["searchAds"]["items"][0]
BASE_AD = _data("rent_ad_4Eptf.html")["props"]["pageProps"]["ad"]
SALE_ITEM = _data("search_mokotow.html")["props"]["pageProps"]["data"]["searchAds"]["items"][0]


def _html(data: dict) -> str:
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def rent_item(id_: int, *, rent=3000, street="Jana Kazimierza 33A/1", radius=0, area=43,
              rooms="TWO", district="Wola") -> dict:  # fmt: skip
    it = copy.deepcopy(BASE_ITEM)
    it.update(id=id_, slug=f"najem-ID{id_}", title=f"Najem {id_}", areaInSquareMeters=area,
              roomsNumber=rooms)  # fmt: skip
    it["totalPrice"] = {"value": rent, "currency": "PLN"}
    it["location"]["address"]["street"] = {"name": street, "number": None} if street else None
    it["location"]["mapDetails"] = {"radius": radius}
    for loc in it["location"]["reverseGeocoding"]["locations"]:
        if loc["locationLevel"] == "district":
            loc["name"] = district
    return it


def search_html(items: list[dict]) -> str:
    pag = {"itemsPerPage": 36, "totalItems": len(items), "totalPages": 1, "currentPage": 1}
    search_ads = {"items": items, "pagination": pag}
    return _html({"props": {"pageProps": {"data": {"searchAds": search_ads}}}})


def ad_html(id_: int, *, lat=52.2057, lon=21.1834, radius=0) -> str:
    ad = copy.deepcopy(BASE_AD)
    ad["id"] = id_
    ad["location"]["coordinates"] = {"latitude": lat, "longitude": lon} if lat else None
    ad["location"]["mapDetails"] = {"radius": radius}
    return _html({"props": {"pageProps": {"ad": ad}}})


class FakeFetcher:
    def __init__(self, rentals: list[dict] | None = None, sales: list[dict] | None = None):
        self.rentals = rentals or []
        self.sales = sales or []
        self.ads: dict[int, dict] = {}  # id → parametry ad_html
        self.errors: dict[str, Exception] = {}
        self.calls: list[str] = []

    def get(self, url, *, portal, expect=None):
        self.calls.append(url)
        for frag, exc in self.errors.items():
            if frag in url:
                raise exc
        if "/pl/wyniki/wynajem/" in url:
            return search_html(self.rentals)
        if "/pl/wyniki/sprzedaz/" in url:
            return search_html(self.sales)
        id_ = int(re.search(r"ID(\d+)$", url).group(1))
        return ad_html(id_, **self.ads.get(id_, {}))

    def ad_calls(self):
        return [c for c in self.calls if "/pl/oferta/najem" in c]


class FakeGeocoder:
    """Ulica → wynik; dzielnica → środek dzielnicy."""

    def __init__(self):
        self.streets = {"Jana Kazimierza": GeoResult(52.2229, 20.9402, GeoPrecision.BUILDING)}
        self.districts = {"Wola": GeoResult(52.236, 20.96, GeoPrecision.DISTRICT),
                          "Wawer": GeoResult(52.19, 21.17, GeoPrecision.DISTRICT)}  # fmt: skip
        self.calls: list[tuple] = []
        self.requests = 0
        self.fail: Exception | None = None
        self.budget: int | None = None

    def geocode(self, session, *, street, building_no=None, district=None, city=None,
                within_district=None):  # fmt: skip
        self.calls.append((street, building_no, district))
        if self.fail is not None:
            raise self.fail
        if self.budget is not None and self.requests >= self.budget:
            raise GeocodeBudgetExceeded("limit")
        self.requests += 1
        if street:
            return self.streets.get(street)
        return self.districts.get(district)


RENT = {"name": "najem", "transaction": "rent", "portals": ["otodom"], "max_pages": 1}
SALE = {"name": "sale", "transaction": "sale", "portals": ["otodom"], "districts": [],
        "max_pages": 1}  # fmt: skip


@pytest.fixture
def make_cfg(tmp_path):
    def _make(profiles=None, **over):
        path = write_config(tmp_path, {"search_profiles": profiles or [RENT], **over})
        return load_config(path)

    return _make


@pytest.fixture
def cfg(make_cfg):
    return make_cfg()


def rental(session, pid: int) -> Rental:
    return session.scalar(select(Rental).where(Rental.portal_id == str(pid)))


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


# --- RENT-01 ---------------------------------------------------------------------


def test_new_then_known(session, cfg):
    f = FakeFetcher([rent_item(1), rent_item(2, rent=4000, street="ul. Zajęcza")])
    g = FakeGeocoder()
    r1 = scan(session, cfg, f, now=NOW, geocoder=g)
    assert (r1.rentals_new, r1.rentals_updated) == (2, 0) and r1.ok, r1.errors
    r = rental(session, 1)
    assert (r.rent, r.admin_fee, r.area_m2, r.rooms) == (3000, 1000, 43, 2)
    assert (r.street, r.building_no, r.district, r.city) == ("Jana Kazimierza", "33A", "Wola",
                                                             "Warszawa")  # fmt: skip
    assert r.url == "https://www.otodom.pl/pl/oferta/najem-ID1" and r.title == "Najem 1"
    assert r.first_seen_at == NOW and r.active and r.is_business is False
    assert count(session, Listing) == 0  # najem nie tworzy nieruchomości
    f.rentals = [rent_item(1, rent=3200), rent_item(2, rent=4000, street="ul. Zajęcza")]
    r2 = scan(session, cfg, f, now=NOW + timedelta(days=1), geocoder=g)
    assert (r2.rentals_new, r2.rentals_updated, r2.rentals_price_changes) == (0, 2, 1)
    assert count(session, Rental) == 2
    r = rental(session, 1)
    assert r.rent == 3200 and r.last_seen_at == NOW + timedelta(days=1) and r.first_seen_at == NOW


def test_sale_and_rent_profiles_independent(session, make_cfg):
    cfg = make_cfg([SALE, RENT], **{"scan.max_details_per_run": 0})
    item = copy.deepcopy(SALE_ITEM)
    f = FakeFetcher([rent_item(1)], sales=[item])
    r = scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert (r.new, r.rentals_new) == (1, 1)
    assert count(session, Listing) == 1 and count(session, Rental) == 1
    # skan tylko profilu sprzedaży nie dotyka najmu ani geokodera
    g = FakeGeocoder()
    r = scan(session, cfg, f, profile="sale", now=NOW + timedelta(days=10), geocoder=g)
    assert r.rentals_deactivated == 0 and rental(session, 1).active and g.calls == []


def test_rent_filter_by_profile(session, make_cfg):
    cfg = make_cfg([{**RENT, "price_max": 3500}])
    f = FakeFetcher([rent_item(1, rent=3000), rent_item(2, rent=5000)])
    r = scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert r.rentals_new == 1 and r.filtered_out == 1


# --- RENT-02 ---------------------------------------------------------------------


def test_deactivation_and_average_window(session, cfg):
    f = FakeFetcher([rent_item(1), rent_item(2)])
    g = FakeGeocoder()
    scan(session, cfg, f, now=NOW, geocoder=g)
    f.rentals = [rent_item(1)]
    assert scan(session, cfg, f, now=NOW + timedelta(days=6), geocoder=g).rentals_deactivated == 0
    r = scan(session, cfg, f, now=NOW + timedelta(days=8), geocoder=g)
    assert r.rentals_deactivated == 1 and r.rentals_changed
    assert rental(session, 1).active and not rental(session, 2).active

    def counted(now):
        q = select(Rental.portal_id).where(rentals_for_average(cfg, now)).order_by(Rental.id)
        return list(session.scalars(q))

    # nieaktywna (ostatnio widziana NOW) liczy się do średniej przez 90 dni
    assert counted(NOW + timedelta(days=30)) == ["1", "2"]
    assert counted(NOW + timedelta(days=91)) == ["1"]
    rental(session, 1).ignored = True
    assert counted(NOW + timedelta(days=30)) == ["2"]


def test_blocked_rent_scan_does_not_deactivate(session, cfg):
    f = FakeFetcher([rent_item(1)])
    scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    f.errors["/pl/wyniki/wynajem/"] = PortalBlocked("otodom", "captcha")
    r = scan(session, cfg, f, now=NOW + timedelta(days=10), geocoder=FakeGeocoder())
    assert r.rentals_deactivated == 0 and rental(session, 1).active
    assert "otodom" in r.blocked_portals and not r.ok


# --- GEO-01: lokalizacja ofert najmu ---------------------------------------------


def test_street_geocoded(session, cfg):
    g = FakeGeocoder()
    r = scan(session, cfg, FakeFetcher([rent_item(1)]), now=NOW, geocoder=g)
    x = rental(session, 1)
    assert (x.lat, x.lon, x.geo_precision) == (52.2229, 20.9402, GeoPrecision.BUILDING)
    assert x.geocoded_at == NOW and r.rentals_located == 1 and r.rentals_locate_pending == 0
    assert g.calls == [("Jana Kazimierza", "33A", None)]
    # znana oferta bez zmiany adresu nie jest geokodowana ponownie
    scan(session, cfg, FakeFetcher([rent_item(1)]), now=NOW + timedelta(hours=1), geocoder=g)
    assert len(g.calls) == 1


def test_no_street_located_from_portal_map(session, cfg):
    f = FakeFetcher([rent_item(5, street=None, radius=0)])
    f.ads[5] = {"lat": 52.2057, "lon": 21.1834, "radius": 0}
    r = scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    x = rental(session, 5)
    assert (x.lat, x.lon, x.geo_precision) == (52.2057, 21.1834, GeoPrecision.STREET)
    assert r.rentals_map_fetched == 1 and not x.needs_map and x.map_radius_m == 0
    assert f.ad_calls() == ["https://www.otodom.pl/pl/oferta/najem-ID5"]


def test_street_not_found_then_map(session, cfg):
    f = FakeFetcher([rent_item(6, street="Nieznana")])
    f.ads[6] = {"radius": 100}
    scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert rental(session, 6).geo_precision is GeoPrecision.STREET


def test_approximate_pin_gives_district(session, cfg):
    # promień z wyników > 500 m → bez otwierania strony, środek dzielnicy
    f = FakeFetcher([rent_item(7, street=None, radius=7500)])
    scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    x = rental(session, 7)
    assert x.geo_precision is GeoPrecision.DISTRICT and f.ad_calls() == []
    # promień 0 w wynikach, ale strona oferty pokazuje przybliżenie → dzielnica
    f = FakeFetcher([rent_item(8, street=None, radius=0)])
    f.ads[8] = {"radius": 2000}
    scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert rental(session, 8).geo_precision is GeoPrecision.DISTRICT


def test_unlocatable_not_retried(session, cfg):
    f = FakeFetcher([rent_item(9, street=None, radius=0, district="Nieznana")])
    f.ads[9] = {"lat": None}
    g = FakeGeocoder()
    scan(session, cfg, f, now=NOW, geocoder=g)
    x = rental(session, 9)
    assert x.lat is None and x.geocoded_at == NOW
    n = len(g.calls)
    scan(session, cfg, f, now=NOW + timedelta(hours=1), geocoder=g)
    assert len(g.calls) == n and len(f.ad_calls()) == 1


def test_map_page_limit_and_queue(session, make_cfg):
    cfg = make_cfg(**{"scan.max_rental_details_per_run": 2})
    f = FakeFetcher([rent_item(i, street=None) for i in range(10, 15)])
    r = scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert r.rentals_map_fetched == 2 and r.rentals_locate_pending == 3
    r = scan(session, cfg, f, now=NOW + timedelta(hours=1), geocoder=FakeGeocoder())
    assert r.rentals_map_fetched == 2 and r.rentals_locate_pending == 1


def test_map_page_errors(session, cfg):
    f = FakeFetcher([rent_item(20, street=None), rent_item(21, street=None)])
    f.errors["ID20"] = NotFound("404")
    f.errors["ID21"] = FetchError("timeout")
    r = scan(session, cfg, f, now=NOW, geocoder=FakeGeocoder())
    assert not rental(session, 20).active  # usunięta
    assert rental(session, 21).needs_map and r.rentals_locate_pending == 1 and not r.ok


def test_geocoder_budget_leaves_queue(session, cfg):
    g = FakeGeocoder()
    g.budget = 1
    r = scan(session, cfg, FakeFetcher([rent_item(i) for i in (30, 31, 32)]), now=NOW, geocoder=g)
    assert r.rentals_located == 1 and r.rentals_locate_pending == 2 and r.ok


def test_geocoder_unavailable_is_error(session, cfg):
    g = FakeGeocoder()
    g.fail = GeocodeUnavailable("HTTP 429")
    r = scan(session, cfg, FakeFetcher([rent_item(40)]), now=NOW, geocoder=g)
    assert r.rentals_locate_pending == 1 and any("429" in e for e in r.errors)


def test_without_geocoder_rentals_wait(session, cfg):
    r = scan(session, cfg, FakeFetcher([rent_item(50)]), now=NOW)
    assert r.rentals_new == 1 and r.rentals_locate_pending == 1


def test_address_change_relocates(session, cfg):
    g = FakeGeocoder()
    scan(session, cfg, FakeFetcher([rent_item(60)]), now=NOW, geocoder=g)
    g.streets["Prosta"] = GeoResult(52.23, 20.98, GeoPrecision.STREET)
    scan(session, cfg, FakeFetcher([rent_item(60, street="Prosta")]), now=NOW, geocoder=g)
    x = rental(session, 60)
    assert (x.street, x.geo_precision, x.lat) == ("Prosta", GeoPrecision.STREET, 52.23)


def test_map_pins_used_when_nominatim_budget_exhausted(session, cfg):
    g = FakeGeocoder()
    g.budget = 0
    f = FakeFetcher([rent_item(70), rent_item(71, street=None)])
    r = scan(session, cfg, f, now=NOW, geocoder=g)
    assert rental(session, 71).geo_precision is GeoPrecision.STREET  # z mapy, bez Nominatim
    assert rental(session, 70).geocoded_at is None and r.rentals_locate_pending == 1
