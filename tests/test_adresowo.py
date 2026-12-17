"""Wtyczka Adresowo (SCAN-12) i szacunek daty z numeru ID (SCAN-02) — na fixtures, bez sieci."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from realestate.config import SearchProfile
from realestate.fetch.blocking import detect_block
from realestate.portals import get_portal
from realestate.portals.adresowo import AdresowoPortal, floor_from, published_from, total_pages
from realestate.portals.base import detail_marker
from realestate.portals.warsaw_areas import district_of, district_of_slug
from realestate.services.id_dates import IdDateScale

FIX = Path(__file__).parent / "fixtures" / "adresowo"
NOW = datetime(2026, 12, 17, 10, 0)
P = AdresowoPortal()


def html(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


def profile(**kw) -> SearchProfile:
    return SearchProfile(**({"name": "p", "portals": ["adresowo"], "transaction": "sale"} | kw))


# --- adresy ---------------------------------------------------------------------------


def test_registered():
    assert get_portal("adresowo").name == "adresowo"


def test_search_urls_districts_and_city():
    urls = P.search_urls(profile(districts=["Mokotów", "Wola", "Ochota"]))
    assert urls == [
        "https://adresowo.pl/mieszkania/warszawa/mokotow-u/",
        "https://adresowo.pl/mieszkania/warszawa/wola-yq/",
        "https://adresowo.pl/mieszkania/warszawa/ochota-8/",
    ]
    # sprzedaż w całym mieście: lista miasta przekracza 21 stron — kolejno 18 dzielnic
    city = P.search_urls(profile())
    assert len(city) == 18 and all(
        u.startswith("https://adresowo.pl/mieszkania/warszawa/") for u in city
    )
    assert P.search_urls(profile(transaction="rent")) == [
        "https://adresowo.pl/mieszkania-wynajem/warszawa/"
    ]
    with pytest.raises(ValueError, match="dzielnica"):
        P.search_urls(profile(districts=["Atlantyda"]))
    with pytest.raises(ValueError, match="miasto"):
        P.search_urls(profile(city="Kraków"))


def test_page_url():
    base = "https://adresowo.pl/mieszkania/warszawa/mokotow-u/"
    assert P.page_url(base, 1) == base
    assert P.page_url(base, 3) == "https://adresowo.pl/mieszkania/warszawa/mokotow-u/_l3"


@pytest.mark.parametrize(
    ("total", "pages"), [(0, 0), (40, 1), (41, 2), (160, 2), (306, 4), (1779, 16), (3228, 21)]
)
def test_total_pages(total, pages):
    assert total_pages(total) == pages


# --- wyniki ---------------------------------------------------------------------------


def test_parse_search_cards():
    sp = P.parse_search(html("search-sale-mokotow-p1"))
    assert (sp.current_page, sp.total_pages, sp.truncated) == (1, 4, False)
    assert len(sp.items) == 5
    s = sp.items[0]
    assert (s.portal_id, s.price, s.area_m2, s.rooms) == ("4363462", 1_179_000, 59, 3)
    assert (s.street, s.building_no, s.district, s.city) == (
        "Antoniewska",
        "6",
        "Mokotów",
        "Warszawa",
    )
    assert s.is_business is False and s.price_m2 == 19983 and s.published_at is None
    assert (
        s.url
        == "https://adresowo.pl/o/mieszkanie-warszawa-mokotow-ul-antoniewska-3-pokojowe-o9a2j1"
    )
    assert s.title == "Mieszkanie 3-pokojowe Warszawa Mokotów, ul. Antoniewska"
    assert sp.items[4].is_business is True  # „przez agenta”


def test_parse_search_last_and_out_of_range_page():
    last = P.parse_search(html("search-sale-mokotow-last"))
    assert (last.current_page, last.total_pages) == (4, 4)
    # strona poza zakresem: portal zwraca stronę 1 (canonical bez `_lN`), te same pozycje
    out = P.parse_search(html("search-sale-mokotow-out-of-range"))
    first = P.parse_search(html("search-sale-mokotow-p1"))
    assert out.current_page == 1
    assert [s.portal_id for s in out.items] == [s.portal_id for s in first.items]


def test_parse_search_city_truncated_and_estate_names():
    sp = P.parse_search(html("search-sale-city-p1"))
    assert sp.truncated and sp.total_pages == 21  # 3228 > 2440
    by_id = {s.portal_id: s for s in sp.items}
    assert by_id["4367148"].price is None and by_id["4367148"].district == "Bemowo"  # Chrzanów
    rent = P.parse_search(html("search-rent-p1"))
    goclaw = rent.items[0]
    assert goclaw.district == "Praga-Południe" and goclaw.building_no == "6"  # „Warszawa Gocław”
    assert rent.total_pages == 16


def test_hidden_recaptcha_needs_marker():
    page = html("search-sale-mokotow-p1")
    assert "g-recaptcha" in page
    assert detect_block(200, page) == "captcha"
    assert detect_block(200, page, expect=P.page_marker) is None
    detail = html("detail-sale-private")
    assert detect_block(200, detail, expect=detail_marker(P)) is None
    assert detail_marker(P) == "GeoCoordinates"


# --- ogłoszenie -----------------------------------------------------------------------


def test_parse_detail_private_exact_area_and_date():
    d = P.parse_detail(html("detail-sale-private"), NOW)
    assert (d.price, d.area_m2, d.rooms, d.floor) == (680_000, 38.3, 2, 1)  # metraż dokładny
    assert (d.street, d.building_no, d.district) == ("1 Sierpnia", None, "Ochota")
    assert d.is_business is False and d.agency_name is None
    assert d.published_at == NOW - timedelta(days=2) and d.published_before is None  # przedwczoraj
    assert d.lat == pytest.approx(52.193137) and d.map_radius_m == 600
    assert d.description and "[numer]" not in d.description[:5]
    assert d.raw["fetched_at"] == "2026-12-17T10:00:00"


def test_parse_detail_agency_build_year_and_old_date():
    d = P.parse_detail(html("detail-sale-agency-old"), NOW)
    assert (d.agency_name, d.is_business, d.build_year, d.floor) == ("Piórek House", True, 1959, 2)
    # „dodana ponad miesiąc temu i zaktualizowana ponad tydzień temu”
    assert d.published_at is None and d.published_before == NOW - timedelta(days=30)


def test_parse_detail_rent_fees_and_ground_floor():
    d = P.parse_detail(html("detail-rent-private"), NOW)
    assert (d.price, d.admin_fee, d.floor, d.area_m2) == (5000, 1000, 0, 75)  # JSON-LD ma cenę 0
    assert (d.street, d.building_no, d.district) == ("Sokratesa", "13B", "Bielany")
    a = P.parse_detail(html("detail-rent-agency"), NOW)
    assert (a.price, a.area_m2, a.agency_name) == (4300, 67.5, "Wilsons")
    assert a.published_before == NOW - timedelta(days=7)


def test_parse_raw_roundtrip():
    d = P.parse_detail(html("detail-sale-agency"), NOW)
    again = P.parse_raw(d.raw)
    assert (again.price, again.area_m2, again.agency_name, again.published_at) == (
        d.price, d.area_m2, d.agency_name, d.published_at
    )  # fmt: skip


@pytest.mark.parametrize(
    ("text", "days", "before"),
    [("dodana dzisiaj", 0, None), ("dodana wczoraj", 1, None), ("dodana 5 dni temu", 5, None),
     ("dodana ponad tydzień temu", None, 7), ("dodana ponad miesiąc temu", None, 30),
     ("dodana wczoraj i zaktualizowana dzisiaj", 1, None), ("coś innego", None, None)],
)  # fmt: skip
def test_published_from(text, days, before):
    pub, bef = published_from(text, NOW)
    assert pub == (None if days is None else NOW - timedelta(days=days))
    assert bef == (None if before is None else NOW - timedelta(days=before))


def test_floor_from():
    assert (floor_from("parter"), floor_from("4 piętro"), floor_from("x")) == (0, 4, None)


def test_warsaw_areas():
    assert district_of("Warszawa Tarchomin") == "Białołęka"
    assert district_of("Warszawa Saska Kępa") == "Praga-Południe"
    assert district_of("Warszawa Ursynów-Centrum") == "Ursynów"
    assert district_of("Warszawa") is None and district_of("Warszawa Atlantyda") is None
    assert (
        district_of_slug("/o/mieszkanie-warszawa-saska-kepa-ul-x-2-pokojowe-ab12")
        == "Praga-Południe"
    )
    assert district_of_slug("/o/mieszkanie-wynajem-warszawa-ul-narbutta-3-pokojowe-j1") is None


# --- szacunek daty z ID (SCAN-02) -----------------------------------------------------

D15, D17 = datetime(2026, 12, 15, 10), datetime(2026, 12, 17, 10)


def test_id_scale_interpolation_and_extrapolation():
    sc = IdDateScale.build([(4_394_840, D15), (4_398_002, D17)])
    assert sc is not None
    assert sc.estimate(4_396_421, NOW) == D15 + timedelta(days=1)  # środek
    # starsze ID: tempem ~1581 ID/dobę wstecz; nowsze — nie później niż teraz
    old = sc.estimate(4_363_462, NOW)
    assert timedelta(days=19) < D15 - old < timedelta(days=21)
    assert sc.estimate(4_500_000, NOW) == NOW


def test_id_scale_needs_points_and_span():
    assert IdDateScale.build([]) is None
    assert IdDateScale.build([(1, D15)]) is None
    assert IdDateScale.build([(1, D15), (2, D15 + timedelta(hours=2))]) is None  # < 1 doby


def test_id_scale_monotonic_envelope():
    # punkt z późniejszą datą przy mniejszym ID nie odwraca skali
    sc = IdDateScale.build([(100, D15), (150, D17), (200, D15 + timedelta(days=1)), (300, D17)])
    assert sc is not None
    assert sc.estimate(175, NOW) == D17
