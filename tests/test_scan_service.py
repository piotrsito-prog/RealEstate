"""Usługa skanu na podstawionym pobieraniu (bez sieci)."""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select

from realestate.config import load_config
from realestate.db.models import AnalysisState, Listing, PriceHistory, Property
from realestate.fetch import FetchError, NotFound, PortalBlocked
from realestate.portals.otodom import OtodomPortal
from realestate.services import scan as scan_mod
from realestate.services.properties import effective_value, set_override
from realestate.services.scan import UnknownProfile, scan

from .conftest import write_config

FIX = Path(__file__).parent / "fixtures" / "otodom"
NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
NOW = datetime(2026, 12, 14, 18, 0, 0)


def _data(name: str) -> dict:
    return json.loads(NEXT_RE.search((FIX / name).read_text(encoding="utf-8")).group(1))


BASE_ITEM = _data("search_mokotow.html")["props"]["pageProps"]["data"]["searchAds"]["items"][0]
BASE_AD = _data("ad_4Epep.html")["props"]["pageProps"]["ad"]


def _html(data: dict) -> str:
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def item(id_: int, *, price=700_000, area=45, rooms="TWO", city="Warszawa",
         district="Mokotów", created=NOW - timedelta(days=1)) -> dict:  # fmt: skip
    it = copy.deepcopy(BASE_ITEM)
    it.update(id=id_, slug=f"oferta-ID{id_}", title=f"Oferta {id_}", areaInSquareMeters=area,
              roomsNumber=rooms, createdAtFirst=created.isoformat() + "+00:00")  # fmt: skip
    it["totalPrice"] = {"value": price, "currency": "PLN"}
    it["pricePerSquareMeter"] = {"value": round(price / area, 2), "currency": "PLN"}
    for loc in it["location"]["reverseGeocoding"]["locations"]:
        if loc["locationLevel"] == "city_or_village":
            loc["name"] = city
        if loc["locationLevel"] == "district":
            loc["name"] = district
    return it


def search_html(items: list[dict], page: int = 1, total_pages: int = 1) -> str:
    pag = {"itemsPerPage": 36, "totalItems": len(items), "totalPages": total_pages,
           "currentPage": page}  # fmt: skip
    search_ads = {"items": items, "pagination": pag}
    return _html({"props": {"pageProps": {"data": {"searchAds": search_ads}}}})


def detail_html(id_: int, price: float = 700_000) -> str:
    ad = copy.deepcopy(BASE_AD)
    ad["id"] = id_
    for c in ad["characteristics"]:
        if c["key"] == "price":
            c["value"] = str(price)
    return _html({"props": {"pageProps": {"ad": ad}}})


class FakeFetcher:
    """Wyniki wg dzielnicy w adresie; ogłoszenia wg ID w adresie."""

    def __init__(self, results: dict[str, list[dict]] | None = None):
        self.results = results or {}  # dzielnica (slug) → pozycje
        self.prices: dict[int, float] = {}
        self.errors: dict[str, Exception] = {}  # fragment adresu → wyjątek
        self.calls: list[str] = []

    def get(self, url, *, portal, expect=None):
        self.calls.append(url)
        for frag, exc in self.errors.items():
            if frag in url:
                raise exc
        if "/pl/wyniki/" in url:
            district = url.split("?")[0].rsplit("/", 1)[1]
            return search_html(self.results.get(district, []))
        m = re.search(r"ID(\d+)$", url)
        id_ = int(m.group(1))
        return detail_html(id_, self.prices.get(id_, 700_000))

    def detail_calls(self):
        return [c for c in self.calls if "/pl/oferta/" in c]


PROFILE = {
    "name": "sale", "transaction": "sale", "portals": ["otodom"], "city": "Warszawa",
    "districts": ["Mokotów"], "price_max": 900_000, "area_min": 35, "area_max": 70,
    "rooms_min": 2, "rooms_max": 3, "max_age_days": 14, "max_pages": 2,
}  # fmt: skip
RENT = {"name": "rent", "transaction": "rent", "portals": ["otodom"]}


@pytest.fixture
def make_cfg(tmp_path):
    def _make(profiles=None, **over):
        path = write_config(
            tmp_path,
            {"search_profiles": profiles if profiles is not None else [PROFILE, RENT], **over},
        )
        return load_config(path)

    return _make


@pytest.fixture
def cfg(make_cfg):
    return make_cfg()


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def listing(session, pid: int) -> Listing:
    return session.scalar(select(Listing).where(Listing.portal_id == str(pid)))


# --- SCAN-04 ---------------------------------------------------------------------


def test_new_then_known_no_duplicates(session, cfg):
    f = FakeFetcher({"mokotow": [item(1), item(2), item(3)]})
    r1 = scan(session, cfg, f, now=NOW)
    assert (r1.new, r1.updated, r1.pages) == (3, 0, 1)
    assert r1.ok, r1.errors
    r2 = scan(session, cfg, f, now=NOW + timedelta(hours=1))
    assert (r2.new, r2.updated) == (0, 3)
    assert count(session, Listing) == 3 and count(session, Property) == 3
    lst = listing(session, 1)
    assert lst.last_seen_at == NOW + timedelta(hours=1) and lst.first_seen_at == NOW
    assert lst.property.analysis_state is AnalysisState.PENDING
    assert lst.url == "https://www.otodom.pl/pl/oferta/oferta-ID1"
    assert lst.property.district == "Mokotów" and lst.property.rooms == 2


def test_rent_profile_skipped(session, cfg):
    r = scan(session, cfg, FakeFetcher(), now=NOW)
    assert any("E1.3" in s for s in r.skipped_profiles)


def test_disabled_profile_skipped_unless_named(session, make_cfg):
    cfg = make_cfg([{**PROFILE, "enabled": False}])
    f = FakeFetcher({"mokotow": [item(1)]})
    assert scan(session, cfg, f, now=NOW).new == 0 and f.calls == []
    assert scan(session, cfg, f, profile="sale", now=NOW).new == 1


def test_unknown_profile(session, cfg):
    with pytest.raises(UnknownProfile):
        scan(session, cfg, FakeFetcher(), profile="nie-ma")


def test_two_profiles_independent(session, make_cfg):
    cfg = make_cfg([PROFILE, {**PROFILE, "name": "wola", "districts": ["Wola"]}])
    f = FakeFetcher({"mokotow": [item(1)], "wola": [item(2, district="Wola")]})
    r = scan(session, cfg, f, now=NOW)
    assert r.new == 2


# --- SCAN-02 ---------------------------------------------------------------------


def test_local_filter(session, cfg):
    f = FakeFetcher({"mokotow": [
        item(1),
        item(2, city="Piaseczno"),            # promowane spoza miasta
        item(3, district="Wola"),             # inna dzielnica
        item(4, price=950_000),               # za drogie
        item(5, area=30),                     # za małe
        item(6, rooms="FOUR"),                # za dużo pokoi
        item(7, created=NOW - timedelta(days=20)),  # za stare
    ]})  # fmt: skip
    r = scan(session, cfg, f, now=NOW)
    assert r.new == 1 and r.filtered_out == 6
    assert [lst.portal_id for lst in session.scalars(select(Listing))] == ["1"]


def test_pagination_stops_at_last_page(session, cfg):
    f = FakeFetcher({"mokotow": [item(1)]})  # totalPages = 1
    scan(session, cfg, f, now=NOW)
    assert len([c for c in f.calls if "/pl/wyniki/" in c]) == 1


# --- DATA-03 ---------------------------------------------------------------------


def test_price_change_writes_history(session, make_cfg):
    cfg = make_cfg(**{"scan.max_details_per_run": 0})
    f = FakeFetcher({"mokotow": [item(1, price=700_000)]})
    scan(session, cfg, f, now=NOW)
    f.results["mokotow"] = [item(1, price=680_000)]
    r = scan(session, cfg, f, now=NOW + timedelta(days=1))
    assert r.price_changes == 1
    lst = listing(session, 1)
    assert lst.price == 680_000
    hist = session.scalars(select(PriceHistory).order_by(PriceHistory.observed_at)).all()
    assert [(h.price, h.observed_at) for h in hist] == [
        (700_000, NOW), (680_000, NOW + timedelta(days=1)),
    ]  # fmt: skip
    # ta sama cena — bez nowego wpisu
    assert scan(session, cfg, f, now=NOW + timedelta(days=2)).price_changes == 0
    assert count(session, PriceHistory) == 2


# --- DATA-04 ---------------------------------------------------------------------


def test_deactivation_after_inactive_days(session, cfg):
    f = FakeFetcher({"mokotow": [item(1), item(2)]})
    scan(session, cfg, f, now=NOW)
    f.results["mokotow"] = [item(1)]
    r = scan(session, cfg, f, now=NOW + timedelta(days=6))
    assert r.deactivated == 0
    r = scan(session, cfg, f, now=NOW + timedelta(days=8))
    assert r.deactivated == 1
    assert listing(session, 1).active and listing(session, 1).property.active
    gone = listing(session, 2)
    assert not gone.active and not gone.property.active
    # wraca na portal → znów aktywne, dane nie są usuwane
    f.results["mokotow"] = [item(1), item(2)]
    scan(session, cfg, f, now=NOW + timedelta(days=9))
    assert listing(session, 2).active and listing(session, 2).property.active
    assert count(session, Listing) == 2


def test_blocked_portal_does_not_deactivate(session, cfg):
    f = FakeFetcher({"mokotow": [item(1)]})
    scan(session, cfg, f, now=NOW)
    f.errors["/pl/wyniki/"] = PortalBlocked("otodom", "captcha")
    r = scan(session, cfg, f, now=NOW + timedelta(days=10))
    assert r.deactivated == 0 and listing(session, 1).active
    assert "otodom" in r.blocked_portals


# --- SCAN-05 ---------------------------------------------------------------------


def test_details_limit_and_queue(session, make_cfg):
    cfg = make_cfg(**{"scan.max_details_per_run": 10})
    f = FakeFetcher({"mokotow": [item(i) for i in range(1, 13)]})
    r1 = scan(session, cfg, f, now=NOW)
    assert (r1.details_fetched, r1.details_pending) == (10, 2)
    assert len(f.detail_calls()) == 10
    r2 = scan(session, cfg, f, now=NOW + timedelta(hours=1))
    assert (r2.new, r2.details_fetched, r2.details_pending) == (0, 2, 0)
    r3 = scan(session, cfg, f, now=NOW + timedelta(hours=2))
    assert r3.details_fetched == 0 and len(f.detail_calls()) == 12


def test_details_fill_property_and_listing(session, cfg):
    f = FakeFetcher({"mokotow": [item(1)]})
    scan(session, cfg, f, now=NOW)
    lst = listing(session, 1)
    p = lst.property
    assert lst.details_fetched_at == NOW
    assert (p.floor, p.floors_total, p.build_year) == (2, 10, 1968)
    assert p.market.value == "secondary" and p.monthly_admin_fee == 1100
    assert p.lat == pytest.approx(52.18766)
    assert lst.description.startswith("Na sprzedaż")
    assert lst.agency_name == "Royalton Premium Real Estate" and lst.agent_name == "Jan Testowy"
    assert lst.is_business is True
    snap = cfg.snapshot_dir / lst.raw_snapshot_ref
    assert lst.raw_snapshot_ref == "otodom/1.json"
    assert json.loads(snap.read_text(encoding="utf-8"))["id"] == 1


def test_detail_price_change_recorded(session, cfg):
    f = FakeFetcher({"mokotow": [item(1, price=700_000)]})
    f.prices[1] = 690_000
    r = scan(session, cfg, f, now=NOW)
    assert r.price_changes == 1 and listing(session, 1).price == 690_000


def test_manual_override_survives_details(session, make_cfg):
    cfg = make_cfg(**{"scan.max_details_per_run": 0})
    f = FakeFetcher({"mokotow": [item(1)]})
    scan(session, cfg, f, now=NOW)
    p = listing(session, 1).property
    set_override(session, p, "floor", 5)
    set_override(session, p, "monthly_admin_fee", 900)
    session.commit()
    cfg.scan.max_details_per_run = 10
    scan(session, cfg, f, now=NOW + timedelta(hours=1))
    p = listing(session, 1).property
    assert p.floor == 2 and p.monthly_admin_fee == 1100  # dane ze skanu
    assert effective_value(p, "floor") == 5  # nadpisanie wygrywa
    assert effective_value(p, "monthly_admin_fee") == 900


def test_removed_listing_not_retried(session, cfg):
    f = FakeFetcher({"mokotow": [item(1)]})
    f.errors["ID1"] = NotFound("404")
    r = scan(session, cfg, f, now=NOW)
    assert r.ok and r.details_pending == 0
    assert not listing(session, 1).active


def test_detail_fetch_error_stays_in_queue(session, cfg):
    f = FakeFetcher({"mokotow": [item(1), item(2)]})
    f.errors["ID2"] = FetchError("timeout")
    r = scan(session, cfg, f, now=NOW)
    assert r.details_fetched == 1 and r.details_pending == 1 and not r.ok


# --- SCAN-09 ---------------------------------------------------------------------


def test_block_interrupts_portal_keeps_saved_data(session, make_cfg):
    cfg = make_cfg([PROFILE, {**PROFILE, "name": "wola", "districts": ["Wola"]}])
    f = FakeFetcher({"mokotow": [item(1)]})
    f.errors["/wola?"] = PortalBlocked("otodom", "captcha")
    r = scan(session, cfg, f, now=NOW)
    assert r.new == 1  # zapisane przed blokadą
    assert r.blocked_portals == {"otodom"} and any("captcha" in e for e in r.errors)
    assert r.details_fetched == 0 and r.details_pending == 1  # zablokowany portal — bez szczegółów


def test_fetch_error_in_one_profile_does_not_stop_other(session, make_cfg):
    cfg = make_cfg([{**PROFILE, "name": "a"}, {**PROFILE, "name": "b", "districts": ["Wola"]}])
    f = FakeFetcher({"wola": [item(2, district="Wola")]})
    f.errors["/mokotow?"] = FetchError("HTTP 500")
    r = scan(session, cfg, f, now=NOW)
    assert r.new == 1 and len(r.errors) == 1


def test_block_of_one_portal_does_not_stop_other_portal(session, make_cfg, monkeypatch):
    """Druga wtyczka (atrapa pod nazwą olx) działa mimo blokady Otodom (SCAN-01, SCAN-09)."""

    class FakePortal(OtodomPortal):
        name = "olx"

    fake = FakePortal()
    real = scan_mod.get_portal
    monkeypatch.setattr(scan_mod, "get_portal", lambda n: fake if n == "olx" else real(n))
    cfg = make_cfg([PROFILE, {**PROFILE, "name": "olx", "portals": ["olx"]}])

    class PerPortal(FakeFetcher):
        def get(self, url, *, portal, expect=None):
            if portal == "otodom":
                raise PortalBlocked("otodom", "captcha", url)
            return super().get(url, portal=portal, expect=expect)

    r = scan(session, cfg, PerPortal({"mokotow": [item(1)]}), now=NOW)
    assert r.blocked_portals == {"otodom"}
    assert r.new == 1 and r.details_fetched == 1
    assert listing(session, 1).portal == "olx"
