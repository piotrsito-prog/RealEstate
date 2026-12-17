"""Skan Adresowo przez wspólną usługę (SCAN-12, SCAN-02, SCAN-05, SCAN-11) i scalanie przy
metrażu zaokrąglonym (DATA-12, decyzja 0013) — podstawione pobieranie, bez sieci."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from realestate.config import load_config
from realestate.db.models import Listing, Market, MergeCandidate, Property, Rental, ScanStat
from realestate.portals import get_portal
from realestate.services import merge as m
from realestate.services import scan_stats as ss
from realestate.services.id_dates import scale_for
from realestate.services.scan import scan

from .conftest import write_config
from .test_merge import flat
from .test_scan_stats import TH, codes, row

FIX = Path(__file__).parent / "fixtures" / "adresowo"
NOW = datetime(2026, 12, 17, 12, 0)
BASE = "https://adresowo.pl/mieszkania/warszawa/mokotow-u/"


def html(name: str) -> str:
    return (FIX / f"{name}.html").read_text(encoding="utf-8")


class FakeFetcher:
    """Lista Mokotowa: strona 1, dalej `page2` (powtórzona strona 1 albo ostatnia)."""

    def __init__(self, page2: str = "search-sale-mokotow-out-of-range"):
        self.page2 = page2
        self.calls: list[tuple[str, str | None]] = []

    def get(self, url: str, *, portal: str, expect: str | None = None) -> str:
        assert portal == "adresowo"
        self.calls.append((url, expect))
        if url == BASE:
            return html("search-sale-mokotow-p1")
        if url == BASE + "_l2":
            return html(self.page2)
        if url.startswith("https://adresowo.pl/mieszkania-wynajem/warszawa/"):
            return html("search-rent-p1")
        if "/o/" in url:
            return html("detail-sale-private")
        raise AssertionError(f"nieoczekiwane zapytanie: {url}")


@pytest.fixture
def adr_cfg(tmp_path):
    profiles = [
        {"name": "adr-sale", "portals": ["adresowo"], "transaction": "sale",
         "districts": ["Mokotów"], "price_max": 2_000_000, "max_age_days": 14, "max_pages": 10},
        {"name": "adr-rent", "portals": ["adresowo"], "transaction": "rent", "max_pages": 1},
    ]  # fmt: skip
    return load_config(write_config(tmp_path, {"search_profiles": profiles}))


def calibrate(session) -> None:
    """Dwa ogłoszenia Adresowo z dokładną datą (punkty kalibracji ID → data)."""
    for pid, when in (
        ("4394840", datetime(2026, 12, 15, 10)),
        ("4398002", NOW - timedelta(hours=2)),
    ):
        p = Property(title=pid, first_seen_at=when, last_seen_at=when)
        session.add(Listing(property=p, portal="adresowo", portal_id=pid, url=f"https://a/{pid}",
                            published_at=when, first_seen_at=when, last_seen_at=when,
                            details_fetched_at=when, active=False))  # fmt: skip
    session.commit()


def stat(session, profile: str) -> ScanStat:
    return session.scalar(select(ScanStat).where(ScanStat.profile == profile))


def test_sale_scan_id_dates_local_filter_details_and_stats(session, adr_cfg):
    calibrate(session)
    f = FakeFetcher()
    res = scan(session, adr_cfg, f, profile="adr-sale", now=NOW)
    assert res.ok, res.errors
    pages = [u for u, _ in f.calls if "/o/" not in u]
    assert pages == [BASE, BASE + "_l2"]  # strona 2 powtarza stronę 1 — koniec bez pętli
    # 4363462: szacunek z ID ~20 dni (> 14), 4396044: cena 2,2 mln — filtr lokalny
    lst = {x.portal_id: x for x in session.scalars(select(Listing).where(Listing.active))}
    assert set(lst) == {"4397180", "4396520", "4394872"}
    st = stat(session, "adr-sale")
    assert (st.fetched, st.filtered, st.new, st.known) == (5, 2, 3, 0)
    assert (st.pages, st.pages_reported, st.page_limit_hit) == (1, 4, False)
    assert st.portal_max_age_days is None
    # szczegóły: znacznik strony ogłoszenia, data ze strony zastępuje szacunek z ID
    details = [(u, e) for u, e in f.calls if "/o/" in u]
    assert len(details) == 3 and all(e == "GeoCoordinates" for _, e in details)
    assert res.details_fetched == 3 and st.details_fetched == 3
    x = lst["4397180"]
    assert x.details_fetched_at is not None and x.published_at_estimated is False
    assert x.property.area_m2 == 38.3  # metraż dokładny ze strony ogłoszenia
    assert res.phones_fetched == 0  # „Pokaż numer” nie jest pobierany (decyzja 0010)


def test_first_scan_uses_fallback_scale_and_newest_details_first(session, adr_cfg):
    adr_cfg.scan.max_details_per_run = 1
    f = FakeFetcher()
    res = scan(session, adr_cfg, f, profile="adr-sale", now=NOW)
    assert res.ok, res.errors
    ids = set(session.scalars(select(Listing.portal_id)))
    # bez kalibracji w bazie: zapasowa skala wtyczki (ID 4398002 = 2026-12-17, 1500/dobę)
    assert ids == {"4397180", "4396520", "4394872"}
    # kolejka szczegółów: najpierw najwyższy numer ID
    assert [u for u, _ in f.calls if "/o/" in u] == [
        "https://adresowo.pl/o/mieszkanie-warszawa-mokotow-ul-gorska-1-pokoj-x4u3b8"
    ]


def test_scale_for_without_points_and_fallback(session):
    assert scale_for(session, "adresowo") is None
    assert scale_for(session, "adresowo", fallback=object()) is None
    sc = scale_for(session, "adresowo", fallback=get_portal("adresowo"))
    assert sc is not None and sc.estimate(4_398_002, NOW) == datetime(2026, 12, 17, 10)


def test_estimated_date_flag_without_details(session, adr_cfg):
    calibrate(session)
    adr_cfg.scan.max_details_per_run = 0
    scan(session, adr_cfg, FakeFetcher(), profile="adr-sale", now=NOW)
    x = session.scalar(select(Listing).where(Listing.portal_id == "4394872"))
    assert x.published_at_estimated is True
    assert abs(x.published_at - datetime(2026, 12, 15, 10)) < timedelta(hours=1)


def test_last_page_ends_list(session, adr_cfg):
    f = FakeFetcher(page2="search-sale-mokotow-last")
    adr_cfg.scan.max_details_per_run = 0
    scan(session, adr_cfg, f, profile="adr-sale", now=NOW)
    assert [u for u, _ in f.calls] == [BASE, BASE + "_l2"]  # canonical `_l4` = ostatnia (4/4)
    st = stat(session, "adr-sale")
    assert (st.pages, st.fetched) == (2, 10)


def test_truncated_list_sets_page_limit(session, adr_cfg):
    class City(FakeFetcher):
        def get(self, url, *, portal, expect=None):
            self.calls.append((url, expect))
            return html("search-sale-city-p1")

    adr_cfg.search_profiles[0].districts = []
    adr_cfg.search_profiles[0].max_pages = 1
    adr_cfg.scan.max_details_per_run = 0
    scan(session, adr_cfg, City(), profile="adr-sale", now=NOW)
    st = stat(session, "adr-sale")
    assert st.page_limit_hit  # licznik 3228 > 2440
    assert st.pages == 18  # cała Warszawa: po jednej stronie każdej z 18 dzielnic


def test_rent_scan_cards_without_detail_pages(session, adr_cfg):
    f = FakeFetcher()
    res = scan(session, adr_cfg, f, profile="adr-rent", now=NOW)
    assert res.ok, res.errors
    assert all("/o/" not in u for u, _ in f.calls)
    rentals = {r.portal_id: r for r in session.scalars(select(Rental))}
    assert len(rentals) == 5 and res.rentals_new == 5
    r = rentals["4285206"]
    assert (r.rent, r.area_m2, r.street, r.building_no, r.district) == (
        2600, 46, "gen. Tadeusza Bora-Komorowskiego", "6", "Praga-Południe"
    )  # fmt: skip


# --- scalanie przy metrażu zaokrąglonym (DATA-12, decyzja 0013) ------------------------


def pair(session, *, area_b=51.0, details=False, **kw_b):
    a = flat(session, 1, area=51.3, first_seen_at=NOW - timedelta(days=3))
    b = flat(session, 2, portal="adresowo", area=area_b, first_seen_at=NOW, **kw_b)
    if details:
        b.listings[0].details_fetched_at = NOW
    session.commit()
    return a, b


def test_rounded_area_same_agency_auto_merged(session, cfg):
    a, b = pair(session)
    r = m.auto_merge(session, cfg, NOW)
    assert r.merged == 1 and r.pairs == [(b.id, a.id)]
    [c] = session.scalars(select(MergeCandidate)).all()
    assert any("zaokrąglony" in x for x in c.reasons)


@pytest.mark.parametrize(
    "kw", [dict(area_b=50.4), dict(details=True), dict(market=Market.PRIMARY), dict(agency="Inne")]
)
def test_rounded_area_not_auto_merged(session, cfg, kw):
    pair(session, **kw)
    assert m.auto_merge(session, cfg, NOW).merged == 0


def test_rounded_area_candidate_with_approx_geo(session, cfg):
    # 50,4 vs 51 m² (zaokrąglone ±0,5) i współrzędne Adresowo przybliżone (~330 m)
    pair(session, area_b=50.4, lat=52.203)
    r = m.find_candidates(session, cfg, NOW)
    assert r.open == 1
    [c] = session.scalars(select(MergeCandidate)).all()
    assert any("zaokrąglony" in x for x in c.reasons)


# --- wnioski (SCAN-11) ----------------------------------------------------------------


def test_filtered_rule_annotated_for_local_filters_only():
    adr = row(
        0, portal="adresowo", fetched=100, filtered=95, known=3, new=2, portal_max_age_days=None
    )
    [ins] = ss.rule_filtered([adr], TH)
    assert ins["code"] == "filtered" and "nie przyjmuje filtrów" in ins["title"]
    assert "E3.4" not in ins["proposal"]
    olx = row(0, portal="olx", fetched=100, filtered=95, known=3, new=2, portal_max_age_days=None)
    assert "E3.4" in ss.rule_filtered([olx], TH)[0]["proposal"]
    assert codes(ss.rule_filtered([adr], TH)) == {"filtered"}
