"""Skan Oferty.net przez wspólną usługę (SCAN-13, SCAN-02, SCAN-10, SCAN-11) i klucz źródła
oferty (DATA-14) — podstawione pobieranie, bez sieci."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from realestate.config import SearchProfile, load_config
from realestate.db.models import Listing, MergeCandidate, MergeState, Property, Rental, ScanStat
from realestate.portals import ListingSummary, SearchPage
from realestate.services import merge as m
from realestate.services.scan import _beyond_window, matches, scan

from .conftest import write_config
from .test_merge import flat
from .test_oferty_net import NOW, html

SEARCH = "https://www.oferty.net/mieszkania/szukaj?"
DETAIL = {
    "1543515067": "detail-sale-agency",
    "1543515068": "detail-sale-private-city",  # inna cena — bez scalenia z 1543515067
    "1543509603": "detail-sale-private",
}


class FakeFetcher:
    """Mokotów: strony 1–3; prywatne (`owner`=4); najem; każda strona ogłoszenia — fixture."""

    def __init__(self, page1: str = "search-sale-mokotow-p1"):
        self.page1 = page1
        self.calls: list[tuple[str, str | None]] = []

    def get(self, url: str, *, portal: str, expect: str | None = None) -> str:
        assert portal == "oferty_net"
        self.calls.append((url, expect))
        if url.startswith(SEARCH):
            if "ps[transaction]=2" in url:
                return html("search-rent-p1")
            if url.endswith("&page=2"):
                return html("search-sale-mokotow-p2")
            if url.endswith("&page=3"):
                return html("search-sale-mokotow-last")
            return html(self.page1)
        pid = url.rsplit(",", 1)[-1]
        return html(DETAIL.get(pid, "detail-sale-agency"))

    def pages(self) -> list[str]:
        return [u for u, _ in self.calls if u.startswith(SEARCH)]


@pytest.fixture
def net_cfg(tmp_path):
    profiles = [
        {"name": "net-sale", "portals": ["oferty_net"], "transaction": "sale",
         "districts": ["Mokotów"], "max_age_days": 2, "max_pages": 10},
        {"name": "net-rent", "portals": ["oferty_net"], "transaction": "rent", "max_pages": 1},
    ]  # fmt: skip
    cfg = load_config(write_config(tmp_path, {"search_profiles": profiles}))
    cfg.scan.max_details_per_run = 2
    return cfg


def stat(session, profile: str) -> ScanStat:
    return session.scalar(select(ScanStat).where(ScanStat.profile == profile))


def test_sale_scan_window_end_stats_and_details(session, net_cfg):
    f = FakeFetcher()
    res = scan(session, net_cfg, f, profile="net-sale", now=NOW)
    assert res.ok, res.errors
    # strona 2: same zwykłe pozycje sprzed okna (2 dni) — strona 3 nie jest pobierana
    assert len(f.pages()) == 2 and f.pages()[1].endswith("&page=2")
    assert all(e == 'id="ps_transaction"' for u, e in f.calls if u.startswith(SEARCH))
    st = stat(session, "net-sale")
    assert (st.pages, st.pages_reported, st.page_limit_hit) == (2, 3, False)  # 51 / 19
    assert (st.max_age_days, st.portal_max_age_days) == (2, 7)
    cutoff = NOW - timedelta(days=2)
    stored = list(session.scalars(select(Listing)))
    assert stored and all(x.published_at >= cutoff for x in stored)
    assert st.fetched == 38 and st.new == len(stored) and st.filtered == 38 - len(stored)
    assert st.known == st.reposted == st.cross_linked == 0
    # szczegóły (limit 2): znacznik strony ogłoszenia, telefon z karty oferenta
    details = [(u, e) for u, e in f.calls if not u.startswith(SEARCH)]
    assert len(details) == 2 and all(e == 'class="baseParam"' for _, e in details)
    x = session.scalar(select(Listing).where(Listing.portal_id == "1543515067"))
    assert x.details_fetched_at is not None and x.description.startswith("Bez prowizji")
    assert (x.phone, x.phone_source) == ("+48600100200", "portal")
    assert x.published_at == datetime(2026, 12, 17, 12, 5)  # godzina z listy zostaje
    assert x.property.lat == 52.1949378 and x.property.heating is not None
    assert all(x.source_ref for x in stored)


def test_promoted_old_items_do_not_end_list():
    prof = SearchProfile(name="t", transaction="sale", max_age_days=2)
    old, new = NOW - timedelta(days=5), NOW - timedelta(hours=1)

    def page(*items: tuple[datetime, bool]) -> SearchPage:
        return SearchPage(
            items=[ListingSummary(portal_id=str(i), url="u", published_at=d, promoted=p)
                   for i, (d, p) in enumerate(items)],
            current_page=1, total_pages=5, sorted_by_date=True,
        )  # fmt: skip

    assert not _beyond_window(page((old, True), (new, False)), prof, NOW)
    assert _beyond_window(page((new, True), (old, False), (old, False)), prof, NOW)
    assert not _beyond_window(page((old, True)), prof, NOW)  # same wyróżnione — dalej
    unsorted = page((old, False))
    unsorted.sorted_by_date = False  # Otodom/OLX/Adresowo — bez wczesnego końca
    assert not _beyond_window(unsorted, prof, NOW)
    assert not _beyond_window(page((old, False)), prof.model_copy(update={"max_age_days": None}),
                              NOW)  # fmt: skip


def test_max_pages_inside_window_sets_page_limit(session, net_cfg):
    net_cfg.search_profiles[0].max_pages = 1
    net_cfg.search_profiles[0].max_age_days = 30
    net_cfg.scan.max_details_per_run = 0
    scan(session, net_cfg, FakeFetcher(), profile="net-sale", now=NOW)
    st = stat(session, "net-sale")
    assert (st.pages, st.page_limit_hit, st.portal_max_age_days) == (1, True, 30)


def test_local_rooms_filter_and_exclude_owner(session, net_cfg):
    p = net_cfg.search_profiles[0]
    p.rooms_min, p.max_age_days, p.max_pages = 3, None, 1
    p.exclude_owner = ["developer"]
    net_cfg.scan.max_details_per_run = 0
    f = FakeFetcher(page1="search-sale-p1")
    scan(session, net_cfg, f, profile="net-sale", now=NOW)
    assert "ps[owner][]=1&ps[owner][]=4&ps[owner][]=128" in f.pages()[0]
    stored = list(session.scalars(select(Listing)))
    assert stored and all(x.property.rooms >= 3 for x in stored)
    assert not any(x.source_ref.startswith("domy:f-") for x in stored)  # deweloperzy lokalnie


def test_exclude_owner_in_local_filter():
    p = SearchProfile(name="t", transaction="sale", exclude_owner=["developer"])
    dev = ListingSummary(portal_id="1", url="u", seller="developer")
    assert not matches(p, dev, NOW)
    assert matches(p, ListingSummary(portal_id="2", url="u", seller="agency"), NOW)
    assert matches(p, ListingSummary(portal_id="3", url="u"), NOW)  # typ nieznany


# --- klucz źródła (SCAN-10, DATA-14) ----------------------------------------------------


def _existing(session, portal: str, pid: str, ref: str | None) -> Property:
    when = NOW - timedelta(days=10)
    p = Property(title=pid, first_seen_at=when, last_seen_at=when)
    session.add(Listing(property=p, portal=portal, portal_id=pid, url=f"https://x/{pid}",
                        source_ref=ref, first_seen_at=when, last_seen_at=when,
                        details_fetched_at=when, active=True))  # fmt: skip
    session.commit()
    return p


def test_source_ref_repost_copy_and_plain(session, net_cfg):
    p = net_cfg.search_profiles[0]
    p.districts, p.max_age_days, p.max_pages = [], None, 1
    net_cfg.scan.max_details_per_run = 0
    repost = _existing(session, "oferty_net", "999", "gratka:50003080")  # ponowny eksport
    original = _existing(session, "gratka", "50024193", None)  # oryginał na portalu źródłowym
    res = scan(session, net_cfg, FakeFetcher(page1="search-sale-private"), profile="net-sale",
               now=NOW)  # fmt: skip
    assert res.ok, res.errors
    st = stat(session, "net-sale")
    assert (st.fetched, st.reposted, st.cross_linked, st.new) == (6, 1, 1, 4)  # N = D + S + W
    a = session.scalar(select(Listing).where(Listing.portal_id == "1543509603"))
    b = session.scalar(select(Listing).where(Listing.portal_id == "1543496066"))
    assert a.property_id == repost.id and b.property_id == original.id
    assert a.source_ref == "gratka:50003080" and a.details_fetched_at is not None
    # bez oryginału — zwykłe ogłoszenie (inaczej niż kopie OLX)
    c = session.scalar(select(Listing).where(Listing.portal_id == "1543505667"))
    assert c.property_id not in (repost.id, original.id) and c.source_ref == "gratka:50036962"


def test_same_source_ref_auto_merged(session, cfg):
    a = flat(session, 1, first_seen_at=NOW - timedelta(days=3), agency=None)
    b = flat(session, 2, portal="oferty_net", price=650_000, area=48.0, agency=None,
             first_seen_at=NOW)  # fmt: skip
    a.listings[0].source_ref = b.listings[0].source_ref = "domy:bned:695"
    session.commit()
    r = m.auto_merge(session, cfg, NOW)
    assert r.merged == 1 and r.pairs == [(b.id, a.id)]
    [c] = session.scalars(select(MergeCandidate)).all()
    assert c.state is MergeState.MERGED and c.auto
    assert c.reasons == ["scalono automatycznie", "ten sam kod źródła oferty: domy:bned:695"]


def test_same_source_ref_split_pair_stays_apart(session, cfg):
    a = flat(session, 1, first_seen_at=NOW - timedelta(days=3))
    b = flat(session, 2, portal="oferty_net", first_seen_at=NOW, price=1)
    a.listings[0].source_ref = b.listings[0].source_ref = "gratka:7"
    session.add(MergeCandidate(property_a_id=a.id, property_b_id=b.id, score=1, reasons=[],
                               state=MergeState.DISMISSED, created_at=NOW))  # fmt: skip
    session.commit()
    assert m.auto_merge(session, cfg, NOW).merged == 0


def test_rent_scan(session, net_cfg):
    f = FakeFetcher()
    res = scan(session, net_cfg, f, profile="net-rent", now=NOW)
    assert res.ok, res.errors
    rentals = {r.portal_id: r for r in session.scalars(select(Rental))}
    assert len(rentals) == 19 and res.rentals_new == 19
    r = rentals["1543514495"]
    assert (r.rent, r.area_m2, r.street, r.district, r.is_business) == (
        3100, 40, "Czerniakowska", "Mokotów", False
    )  # fmt: skip
    st = stat(session, "net-rent")
    assert (st.fetched, st.new, st.pages) == (19, 19, 1)
