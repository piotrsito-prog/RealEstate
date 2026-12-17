"""Wtyczka Oferty.net (SCAN-13): adresy wyszukiwań, wiersze wyników, strona ogłoszenia — fixtures
z rozpoznania 2026-12-17 (`tests/fixtures/oferty_net/`), bez sieci."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from realestate.config import SearchProfile
from realestate.db.models import Heating, Market, Renovation
from realestate.portals import get_portal
from realestate.portals.base import ParseError
from realestate.portals.oferty_net import (
    heating_from,
    local_to_utc,
    renovation_from,
    source_ref,
    street_of,
)

FIX = Path(__file__).parent / "fixtures" / "oferty_net"
#: chwila rozpoznania: 2026-12-17 13:30 w Warszawie (UTC+1)
NOW = datetime(2026, 12, 17, 12, 30)
P = get_portal("oferty_net")


def html(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def prof(**kw) -> SearchProfile:
    return SearchProfile(**({"name": "t", "portals": ["oferty_net"], "transaction": "sale"} | kw))


def query(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query)


# --- adresy ---------------------------------------------------------------------------


def test_search_url_filters_districts_window_and_sort():
    p = prof(districts=["Mokotów", "wola"], price_max=900_000, area_min=25, area_max=70,
             rooms_min=2, max_age_days=2)  # fmt: skip
    [url] = P.search_urls(p)
    assert url.startswith("https://www.oferty.net/mieszkania/szukaj?")
    q = query(url)
    assert ("ps[location][text_queue][]", "Warszawa, Mokotów") in q
    assert ("ps[location][text_queue][]", "Warszawa, Wola") in q
    assert ("ps[transaction]", "1") in q and ("ps[price_to]", "900000") in q
    assert ("ps[living_area_from]", "25") in q and ("ps[living_area_to]", "70") in q
    assert ("ps[date_filter]", "added_at_7") in q  # 2 dni → 7 (zaokrąglenie w górę)
    assert ("ps[sort_order]", "added_at_desc") in q
    assert not any(k.startswith("ps[owner]") for k, _ in q)  # bez wykluczeń: wszyscy
    assert not any("rooms" in k for k, _ in q)  # pokoje — filtr lokalny


def test_search_url_city_rent_and_exclude_owner():
    [url] = P.search_urls(prof(transaction="rent", exclude_owner=["developer"]))
    q = query(url)
    assert ("ps[location][text]", "Warszawa") in q and ("ps[transaction]", "2") in q
    assert [v for k, v in q if k == "ps[owner][]"] == ["1", "4", "128"]
    assert not any(k == "ps[date_filter]" for k, _ in q)


def test_search_url_errors():
    with pytest.raises(ValueError, match="dzielnica"):
        P.search_urls(prof(districts=["Atlantyda"]))
    with pytest.raises(ValueError, match="miasto"):
        P.search_urls(prof(city="Kraków"))


@pytest.mark.parametrize(("days", "sent"), [(None, None), (1, 1), (2, 7), (8, 30), (360, 360),
                                            (361, None)])  # fmt: skip
def test_sent_max_age_days(days, sent):
    assert P.sent_max_age_days(prof(max_age_days=days)) == sent


def test_page_url():
    assert P.page_url("https://x/szukaj?a=1", 1) == "https://x/szukaj?a=1"
    assert P.page_url("https://x/szukaj?a=1", 3) == "https://x/szukaj?a=1&page=3"


# --- wyniki ---------------------------------------------------------------------------


def test_parse_search_rows_promoted_dates_and_source_refs():
    sp = P.parse_search(html("search-sale-p1"), now=NOW)
    assert (sp.current_page, sp.total_pages, sp.sorted_by_date) == (1, 26, True)  # 480 / 19
    assert len(sp.items) == 19 and sum(s.promoted for s in sp.items) == 12
    by = {s.portal_id: s for s in sp.items}
    a = by["1543505912"]  # wyróżniona, osiedle Skorosze → Ursus (z opisu miniatury)
    assert a.url.endswith("-ba,1543505912") and a.promoted
    assert (a.price, a.area_m2, a.rooms, a.floor, a.price_m2) == (720_000, 46, 3, 1, 15652.17)
    assert (a.street, a.district, a.city) == ("Dzieci Warszawy", "Ursus", "Warszawa")
    assert (a.seller, a.is_business, a.market) == ("agency", True, None)
    assert a.source_ref == "domy:nowb2019:102"  # konto biura z miniatury + numer CRM
    assert a.published_at == datetime(2026, 12, 14, 23)  # 15-12-2026 00:00 w Warszawie
    today = by["1543515067"]
    assert today.published_at == datetime(2026, 12, 17, 12, 5)  # „dziś o 13:05”
    assert not today.promoted and today.street is None and today.district == "Mokotów"
    assert by["1543491033"].floor == 0  # parter
    assert by["1543515018"].district == "Wola"  # Muranów: opis miniatury, nie adres (srodmiescie)
    dev = by["1543490890"]
    assert (dev.seller, dev.market, dev.source_ref) == ("developer", Market.PRIMARY,
                                                         "domy:f-486402")  # fmt: skip
    assert (dev.street, dev.building_no) == ("Rudnickiego", "7")
    assert by["1543501642"].source_ref == "domy:atutsc:1062/2473/OMS"


def test_parse_search_private_gratka_codes():
    sp = P.parse_search(html("search-sale-private"), now=NOW)
    assert [s.source_ref for s in sp.items][:2] == ["gratka:50003080", "gratka:50036962"]
    assert all(s.seller == "private" and s.is_business is False for s in sp.items)
    assert sp.total_pages == 1


def test_parse_search_last_page_and_next():
    last = P.parse_search(html("search-sale-mokotow-last"), now=NOW)
    assert (last.current_page, last.total_pages, len(last.items)) == (3, 3, 10)
    p2 = P.parse_search(html("search-sale-mokotow-p2"), now=NOW)
    assert (p2.current_page, p2.total_pages) == (2, 3)


def test_parse_search_rent():
    sp = P.parse_search(html("search-rent-p1"), now=NOW)
    assert len(sp.items) == 19 and sum(s.promoted for s in sp.items) == 6
    r = next(s for s in sp.items if s.portal_id == "1543514495")
    assert (r.price, r.area_m2, r.rooms, r.street, r.district) == (
        3100, 40, 2, "Czerniakowska", "Mokotów"
    )  # fmt: skip
    assert r.source_ref == "gratka:50047831" and r.seller == "private"


def test_parse_search_errors_and_empty():
    with pytest.raises(ParseError):
        P.parse_search("<html><body>nic</body></html>", now=NOW)
    empty = P.parse_search('<html><select id="ps_transaction"></select></html>', now=NOW)
    assert empty.items == [] and empty.total_pages == 0


# --- ogłoszenie -------------------------------------------------------------------------


def test_detail_agency_exact_coordinates():
    d = P.parse_detail(html("detail-sale-agency"), fetched_at=NOW)
    assert d.portal_id == "1543515067"
    assert (d.price, d.area_m2, d.rooms, d.floor, d.floors_total) == (855_304, 56.27, 3, 1, 5)
    assert (d.market, d.build_year, d.heating) == (Market.PRIMARY, 2026, Heating.URBAN)
    assert (d.lat, d.lon, d.map_radius_m) == (52.1949378, 21.0883814, 0)  # data-prc=0
    assert d.district == "Mokotów" and d.street is None
    assert d.agency_name.startswith("FREEDOM FRANCHISE") and d.agent_name == "Anna Agentka"
    assert d.phone == "+48600100200" and d.is_business is True
    assert d.published_at is None  # data z godziną jest na liście wyników
    assert d.description.startswith("Bez prowizji")
    assert d.raw["base"]["Numer oferty"] == "NET-OMS56148"
    assert d.raw["advert"] == "agencja"  # „agencja nieruchomości”


def test_detail_developer_investment():
    d = P.parse_detail(html("detail-sale-developer"), fetched_at=NOW)
    assert (d.street, d.building_no, d.district, d.floor) == ("Antoniewska", "6", "Mokotów", 0)
    assert d.market is Market.PRIMARY and d.agency_name is None and d.is_business is True
    assert d.raw["investment_id"] == "11315" and d.lat is not None


def test_detail_private_approximate_pin_dropped():
    d = P.parse_detail(html("detail-sale-private"), fetched_at=NOW)
    assert (d.lat, d.lon, d.map_radius_m) == (None, None, 2000)  # data-prc=-1 (Gratka)
    assert (d.street, d.district, d.admin_fee) == ("Skierniewicka", "Wola", 550)
    assert d.is_business is False and d.agent_name is None and d.phone == "+48600100200"
    assert d.raw["advert"] == "dodane"  # „dodane online”
    city = P.parse_detail(html("detail-sale-private-city"), fetched_at=NOW)
    assert (city.street, city.district, city.lat) == (None, None, None)


def test_detail_street_without_district_and_rent():
    d = P.parse_detail(html("detail-sale-agency-street"), fetched_at=NOW)
    assert (d.street, d.district, d.lat) == ("Rembielińska", None, 52.2873048)
    assert d.build_year == 1979 and d.heating is Heating.URBAN
    r = P.parse_detail(html("detail-rent-agency"), fetched_at=NOW)
    assert (r.price, r.lat, r.map_radius_m) == (5500, None, 2000)  # data-prc=3 — dzielnica
    assert r.renovation is Renovation.READY and r.phone == "+48600100200"  # pierwszy numer
    rp = P.parse_detail(html("detail-rent-private"), fetched_at=NOW)
    assert (rp.price, rp.street, rp.district) == (3100, "Czerniakowska", "Mokotów")


def test_parse_raw_roundtrip():
    d = P.parse_detail(html("detail-sale-developer"), fetched_at=NOW)
    again = P.parse_raw(d.raw)
    assert (again.price, again.street, again.lat, again.raw) == (d.price, d.street, d.lat, d.raw)


def test_detail_without_base_param():
    with pytest.raises(ParseError):
        P.parse_detail("<html><body><h1>x</h1></body></html>")


# --- pomocnicze -------------------------------------------------------------------------


def test_local_to_utc_winter_and_summer():
    assert local_to_utc(datetime(2026, 12, 15)) == datetime(2026, 12, 14, 23)
    assert local_to_utc(datetime(2026, 7, 1, 12)) == datetime(2026, 7, 1, 10)


def test_source_ref_variants():
    thumb = "http://media.domy.pl/img/zdjecia/bned/3/bned_ms_695_1.jpg"
    assert source_ref("NET-695", thumb) == "domy:bned:695"
    assert source_ref("NET-695", None) is None  # numer CRM bez konta — nie jest unikalny
    assert source_ref("NET-gratka-1", None) == "gratka:1"
    assert source_ref("NET-f-12", None) == "domy:f-12"
    assert source_ref("ABC", thumb) is None


@pytest.mark.parametrize(
    ("text", "value"),
    [("CO miejskie", Heating.URBAN), ("C.O. Z SIECI MIEJSKIEJ", Heating.URBAN),
     ("gazowe", Heating.GAS), ("elektryczne", Heating.ELECTRIC), ("kotłownia", Heating.BOILER_ROOM),
     ("piece kaflowe", Heating.TILED_STOVE), ("inne", Heating.OTHER), ("", None)],
)  # fmt: skip
def test_heating_from(text, value):
    assert heating_from(text) is value


def test_renovation_and_street_helpers():
    assert renovation_from("stan deweloperski") is Renovation.DEVELOPER
    assert renovation_from("do remontu") is None
    assert street_of(["mazowieckie", "Warszawa", "Mokotów", "Sielce", "Czerniakowska"]) == (
        "Czerniakowska"
    )
    assert street_of(["Warszawa", "Mokotów"]) is None
    assert street_of(["mazowieckie", "Warszawa"]) is None
