"""Skan OLX przez wspólną usługę (SCAN-10, SCAN-06, RENT-01) — podstawione pobieranie, bez sieci."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from realestate.config import load_config
from realestate.db.models import GeoPrecision, Listing, Property, Rental
from realestate.portals import base as portals_base
from realestate.portals.olx import OlxPortal, state
from realestate.services.scan import scan

from .conftest import write_config

FIX = Path(__file__).parent / "fixtures" / "olx"
NOW = datetime(2026, 12, 16, 12, 0, 0)
COPY_KNOWN = 1084617762  # kopia Otodom …-ID4C8I8 (oryginał w bazie)
COPY_UNKNOWN = 1116114687  # kopia Otodom, oryginału brak
OWN = (1115725023, 1092863939)  # ogłoszenia OLX


def _ads(name: str) -> list[dict]:
    return state((FIX / f"{name}.html").read_text(encoding="utf-8"))["listing"]["listing"]["ads"]


def page_html(ads: list[dict], page: int = 0, total_pages: int = 1) -> str:
    data = {"listing": {"listing": {"pageNumber": page, "totalPages": total_pages, "ads": ads}}}
    body = json.dumps(json.dumps(data))
    return f"<html><script>window.__PRERENDERED_STATE__= {body};</script></html>"


class FakeFetcher:
    def __init__(self, sale: list[dict] | None = None, rent: list[dict] | None = None):
        self.sale, self.rent = sale or [], rent or []
        self.calls: list[str] = []

    def get(self, url: str, *, portal: str, expect: str | None = None) -> str:
        self.calls.append(url)
        if "/sprzedaz/" in url:
            return page_html(self.sale)
        if "/wynajem/" in url:
            return page_html(self.rent)
        raise AssertionError(f"nieoczekiwane zapytanie: {url}")


@pytest.fixture
def olx_cfg(tmp_path):
    profiles = [
        {"name": "olx-sale", "portals": ["olx"], "transaction": "sale", "max_pages": 1},
        {"name": "olx-rent", "portals": ["olx"], "transaction": "rent", "max_pages": 1},
    ]
    return load_config(write_config(tmp_path, {"search_profiles": profiles}))


def _otodom_original(session) -> Property:
    prop = Property(title="Oryginał Otodom", area_m2=58.1, rooms=3, district="Mokotów",
                    first_seen_at=NOW, last_seen_at=NOW)  # fmt: skip
    session.add(Listing(property=prop, portal="otodom", portal_id="66000001", price=810000,
                        url="https://www.otodom.pl/pl/oferta/funkcjonalne-mieszkanie-na-mokotowie-ID4C8I8",
                        first_seen_at=NOW, last_seen_at=NOW))  # fmt: skip
    session.commit()
    return prop


def test_sale_scan_links_copies_and_applies_details(session, olx_cfg):
    original = _otodom_original(session)
    ads = _ads("search_sale_mokotow")
    f = FakeFetcher(sale=ads)
    res = scan(session, olx_cfg, f, profile="olx-sale", now=NOW)
    assert res.ok, res.errors
    assert f.calls and all("/sprzedaz/" in u for u in f.calls)  # bez stron ogłoszeń
    assert (res.new, res.copies_linked, res.copies_skipped) == (2, 1, 1)
    olx = {x.portal_id: x for x in session.scalars(select(Listing).where(Listing.portal == "olx"))}
    assert set(olx) == {str(COPY_KNOWN), *map(str, OWN)}
    assert olx[str(COPY_KNOWN)].property_id == original.id  # bez nowej nieruchomości
    assert len(original.listings) == 2
    own = olx[str(OWN[0])]
    assert own.details_fetched_at == NOW and own.description and own.raw_snapshot_ref
    assert (olx_cfg.snapshot_dir / own.raw_snapshot_ref).is_file()
    assert own.property.area_m2 == 47.57 and own.property.lat is None  # pinezka przybliżona
    assert res.details_pending == 0
    # drugi skan — bez duplikatów
    res2 = scan(session, olx_cfg, FakeFetcher(sale=ads), profile="olx-sale", now=NOW)
    assert (res2.new, res2.copies_linked, res2.updated) == (0, 0, 3)
    assert len(list(session.scalars(select(Listing).where(Listing.portal == "olx")))) == 3


def test_rent_scan_skips_copies_and_locates_exact_pins(session, olx_cfg):
    ads = copy.deepcopy(_ads("search_rent"))
    own_exact = copy.deepcopy(next(a for a in ads if a["externalUrl"]))
    own_exact.update(id=999, externalUrl=None, partner={"code": ""})  # własne, dokładna pinezka
    f = FakeFetcher(rent=[*ads, own_exact])
    res = scan(session, olx_cfg, f, profile="olx-rent", now=NOW)
    assert res.ok, res.errors
    assert (res.rentals_new, res.rentals_copies_skipped) == (4, 3)
    rentals = {r.portal_id: r for r in session.scalars(select(Rental))}
    assert all(r.portal == "olx" for r in rentals.values())
    exact = [r for r in rentals.values() if r.map_radius_m == 0]
    assert exact and all(r.geo_precision is GeoPrecision.STREET and r.geocoded_at for r in exact)
    approx = rentals["1119333478"]
    assert approx.geocoded_at is None and approx.street == "Wrzeciono"  # czeka na Nominatim
    assert res.merge_candidates == 0  # tylko najem — bez wyszukiwania kandydatów


def test_phone_from_description(session, olx_cfg):
    ads = copy.deepcopy([a for a in _ads("search_sale_mokotow") if a["id"] == OWN[0]])
    ads[0]["description"] += "<br />Kontakt: tel. 600 100 200"
    res = scan(session, olx_cfg, FakeFetcher(sale=ads), profile="olx-sale", now=NOW)
    lst = session.scalar(select(Listing))
    assert (lst.phone, lst.phone_source) == ("+48600100200", "description")
    assert res.phones_from_description == 1


class PhoneOlx(OlxPortal):
    """Wtyczka testowa z „pokaż numer” (SCAN-06) — prawdziwe OLX/Otodom go nie mają."""

    def __init__(self):
        self.asked: list[str] = []

    def fetch_phone(self, portal_id, url, fetcher):
        self.asked.append(portal_id)
        return "501 234 567"


@pytest.mark.parametrize("enabled", [False, True])
def test_fetch_phones_switch(session, olx_cfg, monkeypatch, enabled):
    portal = PhoneOlx()
    monkeypatch.setitem(portals_base._REGISTRY, "olx", portal)
    olx_cfg.scan.fetch_phones = enabled
    ads = [a for a in _ads("search_sale_mokotow") if a["id"] in OWN]
    res = scan(session, olx_cfg, FakeFetcher(sale=ads), profile="olx-sale", now=NOW)
    if not enabled:
        assert portal.asked == [] and res.phones_fetched == 0  # zero zapytań o telefon
    else:
        assert sorted(portal.asked) == sorted(map(str, OWN)) and res.phones_fetched == 2
        phones = {x.phone_source for x in session.scalars(select(Listing))}
        assert phones == {"portal"}
    # kolejny skan: ogłoszenia już znane — bez ponownych zapytań
    portal.asked.clear()
    scan(session, olx_cfg, FakeFetcher(sale=ads), profile="olx-sale", now=NOW)
    assert portal.asked == []
