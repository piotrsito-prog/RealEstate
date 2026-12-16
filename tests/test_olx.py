"""Wtyczka OLX na zapisanych stronach (SCAN-10, SCAN-03, SCAN-06) — bez sieci."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

from realestate.config import SearchProfile
from realestate.db.models import Market
from realestate.portals import get_portal
from realestate.portals.base import ParseError, extract_phone, normalize_phone
from realestate.portals.olx import OlxPortal, floor_from, otodom_key, state, street_from_text

FIX = Path(__file__).parent / "fixtures" / "olx"
P = OlxPortal()


def html(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def profile(**kw) -> SearchProfile:
    return SearchProfile(**{"name": "t", "transaction": "sale", **kw})


def test_registry():
    assert get_portal("olx").name == "olx"
    assert get_portal("otodom").name == "otodom"


# --- adresy ------------------------------------------------------------------------


def test_search_url_sale_with_filters():
    pr = profile(districts=["Mokotów"], price_max=900000, price_m2_max=18000,
                 area_min=35, area_max=70.5, rooms_min=2, rooms_max=3)  # fmt: skip
    [url] = P.search_urls(pr)
    parts = urlsplit(url)
    assert parts.path == "/nieruchomosci/mieszkania/sprzedaz/warszawa/"
    q = parse_qsl(parts.query)
    assert ("search[order]", "created_at:desc") in q
    assert ("search[filter_float_price:to]", "900000") in q
    assert ("search[filter_float_price_per_m:to]", "18000") in q
    assert ("search[filter_float_m:from]", "35") in q and ("search[filter_float_m:to]", "70.5") in q
    assert ("search[filter_enum_rooms][0]", "two") in q
    assert ("search[filter_enum_rooms][1]", "three") in q
    assert ("search[district_id]", "353") in q


def test_search_url_rent_whole_city_no_price_per_m():
    [url] = P.search_urls(profile(transaction="rent", price_m2_max=100, rooms_min=3))
    assert "/nieruchomosci/mieszkania/wynajem/warszawa/" in url
    q = dict(parse_qsl(urlsplit(url).query))
    assert "search[filter_float_price_per_m:to]" not in q
    assert "search[district_id]" not in q
    assert (
        q["search[filter_enum_rooms][0]"] == "three" and q["search[filter_enum_rooms][1]"] == "four"
    )


def test_search_url_districts_and_errors():
    urls = P.search_urls(profile(districts=["Praga-Południe", "Białołęka"]))
    assert [dict(parse_qsl(urlsplit(u).query))["search[district_id]"] for u in urls] == [
        "381",
        "365",
    ]
    with pytest.raises(ValueError):
        P.search_urls(profile(districts=["Piaseczno"]))
    with pytest.raises(ValueError):
        P.search_urls(profile(city="Kraków"))


def test_page_url():
    base = P.search_urls(profile())[0]
    assert "page=" not in P.page_url(base, 1)
    p3 = P.page_url(P.page_url(base, 2), 3)
    assert dict(parse_qsl(urlsplit(p3).query))["page"] == "3"


# --- wyniki ------------------------------------------------------------------------


def test_parse_search_sale():
    sp = P.parse_search(html("search_sale_mokotow"))
    assert (sp.current_page, sp.total_pages) == (2, 3)  # OLX liczy strony od 0
    by_id = {i.portal_id: i for i in sp.items}
    own = by_id["1115725023"]  # ogłoszenie prywatne OLX
    assert own.price == 730000 and own.area_m2 == 47.57 and own.rooms == 3 and own.floor == 4
    assert own.district == "Mokotów" and own.city == "Warszawa"
    assert own.is_business is False and own.agency_name is None
    assert own.external_url is None
    assert own.url.startswith("https://www.olx.pl/d/oferta/") and own.url.endswith(".html")
    assert own.published_at.isoformat() == "2026-11-30T01:30:23"  # UTC
    assert own.lat is None and own.map_radius_m == 7000  # pinezka przybliżona
    assert own.price_m2 == pytest.approx(15345.81)
    # pełne dane w wynikach — bez otwierania strony ogłoszenia
    assert own.detail is not None and "Powsińskiej" in own.detail.description
    assert own.detail.market is Market.SECONDARY and own.detail.raw["id"] == 1115725023
    agency = by_id["1092863939"]
    assert agency.agency_name == "Domnet.waw sp. z o.o." and agency.detail.agent_name
    copy = by_id["1084617762"]  # kopia z Otodom
    assert copy.external_url.startswith("https://www.otodom.pl/pl/oferta/")
    assert copy.lat is not None and copy.map_radius_m == 0
    assert copy.agency_name is None and copy.detail.agent_name  # osoba, nie biuro


def test_parse_search_promoted_kept():
    sp = P.parse_search(html("search_sale_promoted"))
    promoted = [i for i in sp.items if i.promoted]
    assert promoted and all(i.portal_id.isdigit() for i in promoted)  # stałe ID, nie zastępcze
    assert sp.current_page == 1


def test_parse_search_rent():
    sp = P.parse_search(html("search_rent"))
    by_id = {i.portal_id: i for i in sp.items}
    assert len(by_id) == 6
    r = by_id["1117334434"]
    assert r.price == 3300 and r.admin_fee == 1300 and r.area_m2 == 54 and r.rooms == 2
    assert by_id["1119333478"].admin_fee is None  # „czynsz” równy cenie najmu — pominięty
    assert by_id["1119333478"].street == "Wrzeciono" and by_id["1119333478"].building_no == "54A"
    exact = [i for i in sp.items if i.map_radius_m == 0]
    assert exact and all(i.lat is not None for i in exact)
    assert sum(1 for i in sp.items if i.external_url) == 3


def test_parse_detail_and_raw():
    d = P.parse_detail(html("ad_sale"))
    assert d.portal_id == "1115725023" and d.price == 730000 and d.rooms == 3
    assert d.street is None  # sprzedaż: adres ustala LLM (odmiana w opisie)
    again = P.parse_raw(json.loads(json.dumps(d.raw)))
    assert again.area_m2 == d.area_m2
    copy = P.parse_detail(html("ad_otodom_copy"))
    assert copy.lat is not None and copy.map_radius_m == 0


def test_parse_errors():
    with pytest.raises(ParseError):
        P.parse_search("<html>nic</html>")
    with pytest.raises(ParseError):
        state('<script>window.__PRERENDERED_STATE__= "{zly";</script>')
    with pytest.raises(ParseError):
        P.parse_detail(html("search_rent"))


# --- mapowania ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("v", "n"),
    [("floor_0", 0), ("floor_3", 3), ("floor_-1", -1), ("floor_10", 10), ("floor_11", None),
     ("floor_17", None), (None, None), ("x", None)],
)  # fmt: skip
def test_floor(v, n):
    assert floor_from(v) == n


def test_otodom_key():
    assert otodom_key("https://www.otodom.pl/pl/oferta/a-b-c-ID4Edwa") == "ID4Edwa"
    assert otodom_key("https://www.otodom.pl/pl/oferta/a-b-c-ID4Edwa?x=1") == "ID4Edwa"
    assert otodom_key("https://www.otodom.pl/pl/oferta/bez-klucza") is None
    assert otodom_key(None) is None


def test_street_from_text():
    assert street_from_text("Kawalerka ul. Marzanny 5, Mokotów") == ("Marzanny", "5")
    assert street_from_text(None, "Mieszkanie przy al. Jana Pawła II, blisko metra") == (
        "Jana Pawła II",
        None,
    )
    assert street_from_text("Mieszkanie 2 pokoje Wola") == (None, None)
    assert street_from_text("blisko ul. Bednarskiej. To świetne miejsce") == ("Bednarskiej", None)
    assert street_from_text("ul. Krępowieckiego Na Woli") == ("Krępowieckiego", None)
    assert street_from_text("ul. Stalowa 15, Praga") == ("Stalowa", "15")
    assert street_from_text("ul. Okopowa 40m2") == ("Okopowa", None)
    assert street_from_text("ul. 11 Listopada 50") == ("11 Listopada", "50")


# --- telefony (SCAN-06) ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "phone"),
    [("tel. 600 285 666", "+48600285666"), ("Kontakt: +48 501-234-567.", "+48501234567"),
     ("601234567", "+48601234567"), ("KW WA1M/00012345/6", None), ("NIP 5213456789", None),
     ("biuro 22 123 45 67", None), ("cena 650 000 zł", None), (None, None)],
)  # fmt: skip
def test_extract_phone(text, phone):
    assert extract_phone(text) == phone


def test_normalize_phone():
    assert normalize_phone("+48 600 285 666") == "+48600285666"
    assert normalize_phone("0048600285666") == "+48600285666"
    assert normalize_phone("22 123 45 67") == "+48221234567"
    assert normalize_phone("123") is None and normalize_phone("") is None
