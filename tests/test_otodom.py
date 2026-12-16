import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from realestate.config import SearchProfile
from realestate.db.models import Market
from realestate.portals import get_portal
from realestate.portals.base import slugify, split_street
from realestate.portals.otodom import (
    OtodomPortal,
    ParseError,
    floor_from,
    html_to_text,
    next_data,
    rooms_from,
)

FIX = Path(__file__).parent / "fixtures" / "otodom"
P = OtodomPortal()


def profile(**kw) -> SearchProfile:
    return SearchProfile(**{"name": "t", "transaction": "sale", **kw})


# --- URL ------------------------------------------------------------------------


def test_registry():
    assert get_portal("otodom").name == "otodom"
    assert get_portal("nieznany") is None


def test_url_params():
    pr = profile(
        districts=["Mokotów"], price_max=900000, price_m2_max=18000, area_min=35, area_max=70.5,
        rooms_min=2, rooms_max=3, max_age_days=14,
    )  # fmt: skip
    [url] = P.search_urls(pr)
    parts = urlsplit(url)
    assert parts.path == (
        "/pl/wyniki/sprzedaz/mieszkanie/mazowieckie/warszawa/warszawa/warszawa/mokotow"
    )
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert q["priceMax"] == "900000"
    assert q["pricePerMeterMax"] == "18000"
    assert q["areaMin"] == "35" and q["areaMax"] == "70.5"
    assert q["roomsNumber"] == "[TWO,THREE]"
    assert q["daysSinceCreated"] == "14"
    assert q["by"] == "LATEST" and q["limit"] == "36"
    assert "priceMin" not in q
    assert "[TWO,THREE]" in url  # nawiasy bez kodowania


def test_district_per_url_and_whole_city():
    urls = P.search_urls(profile(districts=["Praga-Południe", "Białołęka", "Śródmieście"]))
    assert [u.split("?")[0].rsplit("/", 1)[1] for u in urls] == [
        "praga-poludnie", "bialoleka", "srodmiescie",
    ]  # fmt: skip
    [url] = P.search_urls(profile(transaction="rent"))
    assert "/wynajem/mieszkanie/mazowieckie/warszawa/warszawa/warszawa?" in url


def test_slugify():
    assert slugify("Praga-Południe") == "praga-poludnie"
    assert slugify(" Żoliborz ") == "zoliborz"


@pytest.mark.parametrize(("age", "days"), [(1, "1"), (2, "3"), (5, "7"), (14, "14"), (20, "30")])
def test_days_since_created_rounding(age, days):
    assert P.query_params(profile(max_age_days=age))["daysSinceCreated"] == days


def test_days_since_created_omitted_above_30():
    assert "daysSinceCreated" not in P.query_params(profile(max_age_days=60))


def test_rooms_open_range():
    assert P.query_params(profile(rooms_min=4))["roomsNumber"].endswith("TEN,MORE]")
    assert P.query_params(profile(rooms_max=2))["roomsNumber"] == "[ONE,TWO]"


def test_unknown_city():
    with pytest.raises(ValueError):
        P.search_urls(profile(city="Kraków"))


def test_page_url_replaces_page():
    u = P.page_url("https://www.otodom.pl/pl/wyniki/x?limit=36&page=1&roomsNumber=[TWO]", 3)
    assert u.endswith("roomsNumber=[TWO]&page=3")


# --- mapowania ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("v", "n"),
    [("GROUND", 0), ("SIXTH", 6), ("TENTH", 10), ("floor_6", 6), (["floor_2"], 2),
     ("ground_floor", 0), ("CELLAR", -1), ("ABOVE_TENTH", None), ("garret", None), (None, None)],
)  # fmt: skip
def test_floor_mapping(v, n):
    assert floor_from(v) == n


@pytest.mark.parametrize(("v", "n"), [("TWO", 2), ("2", 2), (3, 3), ("MORE", None), (None, None)])
def test_rooms_mapping(v, n):
    assert rooms_from(v) == n


def test_html_to_text():
    assert html_to_text("A&nbsp;b<br><br>C<ul><li>x</li></ul>") == "A b\n\nC- x"


# --- parsowanie fixtures ----------------------------------------------------------


def test_parse_search_fixture():
    page = P.parse_search((FIX / "search_mokotow.html").read_text(encoding="utf-8"))
    assert page.current_page == 1 and page.total_pages >= 1
    assert len(page.items) == 8
    s = page.items[0]
    assert s.portal_id == "68735457"
    assert (
        s.url
        == "https://www.otodom.pl/pl/oferta/2-pokoje-na-mokotowie-gotowe-do-wprowadzenia-ID4Epep"
    )
    assert s.title.startswith("2 pokoje na Mokotowie")
    assert s.price == 799000 and s.price_m2 == pytest.approx(19023.81)
    assert s.area_m2 == 42 and s.rooms == 2 and s.floor == 2
    assert s.admin_fee == 1100
    assert s.street == "Okęcka"
    assert s.city == "Warszawa" and s.district == "Mokotów"
    assert s.agency_name == "Royalton Premium Real Estate"
    assert s.is_business is True
    assert s.published_at == datetime(2026, 12, 14, 14, 28, 28)
    assert s.market is None  # bez developmentId nie wiadomo
    assert all(i.city == "Warszawa" for i in page.items)


def test_parse_search_skips_placeholder():
    """Pozycja zastępcza Otodom (id 9000xxxxxx, data 1999) nie jest ogłoszeniem — SCAN-04."""
    html = (FIX / "search_mokotow.html").read_text(encoding="utf-8")
    real = [i.portal_id for i in P.parse_search(html).items]
    data = next_data(html)
    items = data["props"]["pageProps"]["data"]["searchAds"]["items"]
    fake = dict(items[0], id=9000062410, slug="inne-ogloszenie-ID4EqnU")
    old_date = dict(items[1], id=68000001, slug="stara-ID4Eaaa", dateCreated="1999-02-29 00:00:01")
    items[:0] = [fake, old_date]
    doc = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(data) + "</script>"
    assert [i.portal_id for i in P.parse_search(doc).items] == real


def test_parse_detail_fixture():
    d = P.parse_detail((FIX / "ad_4Epep.html").read_text(encoding="utf-8"))
    assert d.portal_id == "68735457"
    assert d.price == 799000 and d.area_m2 == 42 and d.rooms == 2
    assert d.floor == 2 and d.floors_total == 10 and d.build_year == 1968
    assert d.market is Market.SECONDARY
    assert d.admin_fee == 1100
    assert d.lat == pytest.approx(52.18766) and d.lon == pytest.approx(21.01471)
    assert d.street == "Okęcka" and d.district == "Mokotów"
    assert d.description.startswith("Na sprzedaż jasne, 2-pokojowe")
    assert "<br" not in d.description
    assert d.agency_name == "Royalton Premium Real Estate"
    assert d.agent_name == "Jan Testowy"
    assert d.is_business is True
    assert d.raw["id"] == 68735457


def test_parse_errors():
    with pytest.raises(ParseError):
        P.parse_search("<html></html>")
    with pytest.raises(ParseError):
        P.parse_detail('<script id="__NEXT_DATA__">{"props":{"pageProps":{}}}</script>')


# --- najem (RENT-01) ----------------------------------------------------------------


def test_rent_url():
    [url] = P.search_urls(profile(transaction="rent"))
    assert url.startswith(
        "https://www.otodom.pl/pl/wyniki/wynajem/mieszkanie/mazowieckie/warszawa/warszawa/warszawa?"
    )


def test_parse_rent_search_fixture():
    page = P.parse_search((FIX / "search_rent.html").read_text(encoding="utf-8"))
    assert page.total_pages == 210 and len(page.items) == 8
    by_id = {i.portal_id: i for i in page.items}
    a = by_id["68736385"]
    assert a.price == 3000 and a.admin_fee == 1000  # najem i czynsz administracyjny
    assert a.area_m2 == 43 and a.rooms == 2 and a.floor == 4
    assert (a.street, a.building_no) == ("Jana Kazimierza", "33A")
    assert (a.district, a.city) == ("Wola", "Warszawa") and a.map_radius_m == 0
    assert a.is_business is False
    no_street = by_id["68736377"]
    assert no_street.street is None and no_street.district == "Wawer"
    assert no_street.admin_fee is None
    assert by_id["68736325"].street == "Zajęcza"  # bez „ul.”
    assert by_id["68736315"].admin_fee == 0
    assert by_id["68735959"].map_radius_m == 7500


def test_parse_rent_detail_fixture():
    d = P.parse_detail((FIX / "rent_ad_4Eptf.html").read_text(encoding="utf-8"))
    assert d.portal_id == "68736377"
    assert d.lat == pytest.approx(52.205708) and d.lon == pytest.approx(21.183372)
    assert d.map_radius_m == 0 and d.street is None and d.district == "Wawer"
    assert d.price == 3500 and d.area_m2 == 61 and d.rooms == 3


@pytest.mark.parametrize(
    ("name", "number", "expected"),
    [
        ("Okęcka", None, ("Okęcka", None)),
        ("ul. Zajęcza", None, ("Zajęcza", None)),
        ("ul.Zajęcza 5", None, ("Zajęcza", "5")),
        ("Jana Kazimierza 33A/18", None, ("Jana Kazimierza", "33A")),
        ("Puławska 12 m. 5", None, ("Puławska", "12")),
        ("al. Jana Pawła II 27", None, ("aleja Jana Pawła II", "27")),
        ("Aleja Wilanowska", None, ("Aleja Wilanowska", None)),
        ("pl. Konstytucji", None, ("plac Konstytucji", None)),
        ("11 Listopada", None, ("11 Listopada", None)),
        ("Prosta 2-4", None, ("Prosta", "2-4")),
        ("Wynalazek", "6b", ("Wynalazek", "6B")),
        (None, None, (None, None)),
        ("  ", None, (None, None)),
    ],
)
def test_split_street(name, number, expected):
    assert split_street(name, number) == expected
