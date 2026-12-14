from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from realestate.config import SearchProfile
from realestate.db.models import Market
from realestate.portals import get_portal
from realestate.portals.base import slugify
from realestate.portals.otodom import (
    OtodomPortal,
    ParseError,
    floor_from,
    html_to_text,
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
