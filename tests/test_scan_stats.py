"""Statystyki skanów per portal (SCAN-11), wnioski i ekran (WEB-20, WEB-21) — bez sieci."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realestate.config import ScanStats, load_config
from realestate.db.models import (
    JobKind,
    JobRun,
    JobState,
    JobTrigger,
    Listing,
    MergeCandidate,
    MergeState,
    ScanStat,
)
from realestate.db.session import engine_for, session_factory
from realestate.services import jobs
from realestate.services import scan as scan_mod
from realestate.services import scan_stats as ss
from realestate.services.scan import PortalStat, ScanResult, classify_new, scan
from realestate.web import create_app

from .conftest import write_config
from .test_merge import flat
from .test_scan_olx import _ads, page_html
from .test_scan_service import NOW, PROFILE, FakeFetcher, item, search_html

OLX_SALE = {"name": "olx-sale", "portals": ["olx"], "transaction": "sale", "max_pages": 1}


@pytest.fixture
def make_cfg(tmp_path):
    def _make(profiles=None, **over):
        data = {"search_profiles": profiles if profiles is not None else [PROFILE], **over}
        return load_config(write_config(tmp_path, data))

    return _make


def stats(session) -> dict[tuple[str, str], ScanStat]:
    """Wiersze ostatniego skanu wg (profil, portal)."""
    rows = list(session.scalars(select(ScanStat).order_by(ScanStat.id)))
    last = max(r.scan_at for r in rows)
    return {(r.profile, r.portal): r for r in rows if r.scan_at == last}


def balanced(r: ScanStat) -> bool:
    return ss.Row.of(r).balanced


class TwoPortals:
    """Otodom (wyniki wg dzielnicy) + OLX sprzedaż (fixture z kopią Otodom)."""

    def __init__(self, otodom: list[dict], olx: list[dict]):
        self.otodom, self.olx = otodom, olx

    def get(self, url, *, portal, expect=None):
        if "/pl/wyniki/" in url:
            return search_html(self.otodom)
        if "/sprzedaz/" in url:
            return page_html(self.olx)
        raise AssertionError(f"nieoczekiwane zapytanie: {url}")


# --- SCAN-11: liczniki ------------------------------------------------------------------


def test_two_portals_copy_known_and_price_change(session, make_cfg):
    cfg = make_cfg([PROFILE, OLX_SALE], **{"scan.max_details_per_run": 0, "merge.auto": False})
    original = item(7)
    original["slug"] = "oferta-ID4C8I8"  # oryginał kopii OLX (SCAN-10)
    oto = [item(1), item(2), original]
    olx = _ads("search_sale_mokotow")
    r1 = scan(session, cfg, TwoPortals(oto, olx), now=NOW)
    assert r1.ok, r1.errors
    s = stats(session)
    o, x = s[("sale", "otodom")], s[("olx-sale", "olx")]
    assert (o.fetched, o.filtered, o.new, o.known) == (3, 0, 3, 0)
    assert (x.fetched, x.cross_linked, x.copies_skipped, x.new) == (4, 1, 1, 2)
    assert o.pages == 1 and o.pages_reported == 1 and not o.page_limit_hit
    assert (o.max_age_days, o.portal_max_age_days, o.max_pages) == (14, 14, 2)
    assert x.portal_max_age_days is None
    assert o.oldest_published_at == NOW - timedelta(days=1) == o.oldest_new_published_at
    assert o.started_at and o.finished_at and o.search_s >= 0
    assert balanced(o) and balanced(x) and o.job_run_id is None

    # drugi skan: znane (D1), zmiana ceny (P), odrzucone filtrem (F)
    oto2 = [item(1, price=650_000), item(2), original, item(9, price=2_000_000)]
    later = NOW + timedelta(hours=6)
    scan(session, cfg, TwoPortals(oto2, olx), now=later)
    s = stats(session)
    o, x = s[("sale", "otodom")], s[("olx-sale", "olx")]
    assert (o.fetched, o.filtered, o.known, o.new, o.price_changes) == (4, 1, 3, 0, 1)
    assert (x.known, x.copies_skipped, x.new, x.cross_linked) == (3, 1, 0, 0)
    assert balanced(o) and balanced(x)

    pc = ss.price_changes(session, o.id)
    [ch] = pc["changes"]
    assert (ch["before"], ch["after"], ch["diff"]) == (700_000, 650_000, -50_000)
    assert ch["diff_pct"] == pytest.approx(-7.1) and ch["portal"] == "otodom"
    assert ch["price_m2_after"] == round(650_000 / 45)
    assert ss.price_changes(session, x.id)["changes"] == []  # OLX bez zmian
    with pytest.raises(ss.NotFoundStat):
        ss.price_changes(session, 99999)


def test_repost_same_portal_is_d2(session, make_cfg):
    cfg = make_cfg()
    scan(session, cfg, FakeFetcher({"mokotow": [item(1)]}), now=NOW)
    r = scan(session, cfg, FakeFetcher({"mokotow": [item(1), item(2)]}), now=NOW + timedelta(1))
    assert r.auto_merged == 1
    o = stats(session)[("sale", "otodom")]
    assert (o.fetched, o.known, o.reposted, o.new) == (2, 1, 1, 0) and balanced(o)


def test_duplicate_of_other_portal_is_s2(session, make_cfg):
    cfg = make_cfg()
    scan(session, cfg, FakeFetcher({"mokotow": [item(1)]}), now=NOW)
    lst = session.scalar(select(Listing))
    lst.portal, lst.portal_id = "olx", "555"  # ta sama nieruchomość — z innego portalu
    session.commit()
    scan(session, cfg, FakeFetcher({"mokotow": [item(2)]}), now=NOW + timedelta(1))
    o = stats(session)[("sale", "otodom")]
    assert (o.fetched, o.cross_merged, o.new, o.reposted) == (1, 1, 0, 0) and balanced(o)


def test_open_candidate_is_possible_cross(session, cfg):
    a = flat(session, 1)
    b = flat(session, 2, portal="olx")
    session.add(MergeCandidate(property_a_id=a.id, property_b_id=b.id, score=5, reasons=[],
                               state=MergeState.OPEN, created_at=NOW))  # fmt: skip
    session.commit()
    res = ScanResult()
    st = res.portal_stats[("p", "otodom")] = PortalStat("p", "otodom", "sale", fetched=1)
    st.added(a.listings[0].id, None)
    classify_new(session, res)
    assert (st.new, st.cross_possible, st.balanced) == (1, 1, True)  # S? zostaje w W


class LimitFetcher(FakeFetcher):
    def get(self, url, *, portal, expect=None):
        page = int(url.split("page=")[1]) if "page=" in url else 1
        return search_html([item(100 + page)], page=page, total_pages=5)


def test_page_limit_hit(session, make_cfg):
    cfg = make_cfg(**{"scan.max_details_per_run": 0})
    scan(session, cfg, LimitFetcher(), now=NOW)
    o = stats(session)[("sale", "otodom")]
    assert (o.pages, o.pages_reported, o.page_limit_hit) == (2, 5, True)


def test_stats_saved_on_cancel_with_run_id(session, make_cfg, monkeypatch):
    cfg = make_cfg()
    run = jobs.start(session, cfg, JobKind.SCAN, JobTrigger.CLI)

    def stop():
        raise jobs.JobCancelled()

    monkeypatch.setattr(scan_mod, "checkpoint", stop)
    with pytest.raises(jobs.JobCancelled):
        scan(session, cfg, FakeFetcher({"mokotow": [item(1), item(2)]}), now=NOW, run_id=run.id)
    [o] = session.scalars(select(ScanStat)).all()
    assert (o.job_run_id, o.pages, o.new, o.fetched) == (run.id, 1, 2, 2)


def test_summary_without_portal_stats(make_cfg):
    from realestate.cli import _summary

    res = ScanResult()
    res.portal_stats[("a", "b")] = PortalStat("a", "b", "sale")
    out = _summary(res)
    assert "portal_stats" not in out and "stat_of" not in out and "new" in out


# --- wnioski (reguły na listach wierszy) ----------------------------------------------------

T0 = datetime(2026, 12, 1, 8, 0)
TH = ScanStats()


def row(i: int = 0, *, gap_h: float = 24, **kw) -> ss.Row:
    base = dict(id=i + 1, run_id=None, scan_at=T0 + timedelta(hours=gap_h * i), profile="sale",
                portal="otodom", transaction="sale", pages=3, pages_reported=3, search_s=30,
                details_s=10, fetched=100, filtered=10, known=60, new=30, max_age_days=3,
                portal_max_age_days=3, max_pages=5)  # fmt: skip
    return ss.Row(**(base | kw))


def codes(out) -> set[str]:
    return {i["code"] for i in out}


def test_rule_gap():
    a, b = row(0), row(1, gap_h=100)
    out = ss.rule_gap([a, b], a, TH)
    assert codes(out) == {"window_gap"} and out[0]["level"] == ss.WARNING
    assert "max_age_days: 6" in out[0]["proposal"]
    assert ss.rule_gap([row(0), row(1)], row(0), TH) == []
    edge = row(1, oldest_new_published_at=T0 + timedelta(hours=24) - timedelta(days=3))
    assert codes(ss.rule_gap([edge], None, TH)) == {"window_edge"}


def test_rule_window_long():
    rows = [row(i, gap_h=12, known=88, new=2, max_age_days=7, pages=4) for i in range(4)]
    [ins] = ss.rule_window_long(rows, TH)
    assert ins["code"] == "window_long" and "max_age_days: 1" in ins["proposal"]
    assert "zaokrągli" not in ins["proposal"] and ins["evidence"]["wasted_pages"] == 3
    assert ss.rule_window_long([row(i) for i in range(4)], TH) == []  # znane 67%
    no_window = [row(i, known=88, new=2, max_age_days=None, pages=4) for i in range(2)]
    assert codes(ss.rule_window_long(no_window, TH)) == {"known_pages"}
    # zaokrąglenie z hooka wtyczki (Otodom: 1/3/7/14/30); bez hooka — portal nie dostaje okna
    gap60 = [row(i, gap_h=60, known=88, new=2, max_age_days=14, pages=4) for i in range(4)]
    assert "otodom zaokrągli do 7" in ss.rule_window_long(gap60, TH)[0]["proposal"]
    olx = [r.__class__(**(r.__dict__ | {"portal": "olx"})) for r in gap60]
    assert "nie dostaje okna" in ss.rule_window_long(olx, TH)[0]["proposal"]
    custom = ss.rule_window_long(gap60, TH, window_of=lambda p, d: 14)
    assert "zaokrągli do 14" in custom[0]["proposal"]
    assert ss.sent_window("otodom", 2) == 3 and ss.sent_window("otodom", 40) is None
    assert ss.sent_window("olx", 2) is False


def test_rule_page_limit_and_filtered():
    last = row(0, page_limit_hit=True, pages=5, pages_reported=9)
    assert codes(ss.rule_page_limit([last], TH)) == {"page_limit"}
    olx = row(0, portal="olx", fetched=100, filtered=95, known=3, new=2, portal_max_age_days=None)
    assert codes(ss.rule_filtered([olx], TH)) == {"filtered"}
    wide = row(0, max_age_days=2, portal_max_age_days=3)
    assert codes(ss.rule_filtered([wide], TH)) == {"portal_window"}


def test_rule_no_new_with_exclusive_opportunities():
    rows = [row(i, portal="olx", new=0, known=90) for i in range(5)]
    [ins] = ss.rule_no_new(rows, TH, exclusive=0)
    assert ins["level"] == ss.WARNING and "Żadna okazja" in ins["detail"]
    assert ss.rule_no_new(rows, TH, exclusive=2)[0]["level"] == ss.INFO
    assert ss.rule_no_new(rows[:4], TH, exclusive=0) == []  # za mało skanów
    cross = [row(i, portal="olx", new=1, cross_linked=19, known=70) for i in range(2)]
    assert "powiela" in ss.rule_no_new(cross, TH, None)[0]["title"]
    assert ss.rule_no_new([row(0, transaction="rent", new=0)] * 5, TH, None) == []


def test_rule_no_price_changes_errors_balance():
    rows = [row(i, price_changes=0, known=20) for i in range(10)]
    [ins] = ss.rule_no_price_changes(rows, TH, None)
    assert "nigdy" in ins["detail"]
    assert ss.rule_no_price_changes(rows[:9], TH, None) == []
    assert ss.rule_no_price_changes([row(i, known=5) for i in range(10)], TH, None) == []
    err = [row(0, errors=["x"]), row(1, errors=["strona 2: timeout"])]
    assert "timeout" in ss.rule_errors(err, TH)[0]["detail"]
    assert codes(ss.rule_errors([row(0, blocked=True)], TH)) == {"errors"}
    assert ss.rule_errors([row(0, errors=["x"]), row(1)], TH) == []
    bad = row(0, new=31)
    [b] = ss.rule_balance([row(1), bad], TH)
    assert b["stat_ids"] == [bad.id]


def test_rule_time_cost_and_evaluate():
    series = {
        ("sale", "otodom"): [row(i, search_s=20, details_s=0, new=30) for i in range(2)],
        ("olx-sale", "olx"): [
            row(i, profile="olx-sale", portal="olx", search_s=60, details_s=0, new=2, known=88)
            for i in range(2)
        ],
    }
    tc = {i["portal"]: i for i in ss.rule_time_cost(series)}
    assert tc["olx"]["evidence"]["time_share_pct"] == 75.0
    assert tc["olx"]["evidence"]["new_share_pct"] == pytest.approx(6.2)
    out = ss.evaluate(series, TH, {"olx": 0, "otodom": 3})
    assert "time_cost" in codes(out)
    assert out[0]["level"] == ss.WARNING or all(i["level"] == ss.INFO for i in out)


# --- przebiegi i WWW ---------------------------------------------------------------------


def _legacy_run(session) -> JobRun:
    run = JobRun(kind=JobKind.RUN, trigger=JobTrigger.CRON, started_at=NOW - timedelta(days=1),
                 finished_at=NOW - timedelta(days=1) + timedelta(minutes=5),
                 state=JobState.SUCCEEDED, summary={"scan": {"pages": 7, "new": 4,
                 "updated": 30, "price_changes": 2}})  # fmt: skip
    session.add(run)
    session.commit()
    return run


@pytest.fixture
def client(make_cfg, tmp_path):
    cfg = make_cfg([PROFILE, OLX_SALE], **{"scan.max_details_per_run": 0, "merge.auto": False})
    engine = engine_for(cfg)
    from realestate.services import db_admin

    db_admin.upgrade(cfg.db_url)
    factory = session_factory(engine)
    with factory() as s:
        _legacy_run(s)
        run = jobs.start(s, cfg, JobKind.SCAN, JobTrigger.WEB, now=NOW)
        scan(s, cfg, TwoPortals([item(1)], _ads("search_sale_mokotow")), now=NOW, run_id=run.id)
        scan(s, cfg, TwoPortals([item(1, price=600_000)], []), now=NOW + timedelta(hours=5))
        jobs.finish(s, run)
    with TestClient(create_app(cfg, factory)) as c:
        c.cfg = cfg
        yield c
    engine.dispose()


def test_runs_service_groups_and_legacy(client):
    with session_factory(engine_for(client.cfg))() as s:
        out = ss.runs(s, days=None, now=NOW + timedelta(hours=6))
    assert [g["legacy"] is not None for g in out] == [False, False, True]
    newest, first, legacy = out
    assert newest["id"] is None and [r["portal"] for r in newest["rows"]] == ["otodom", "olx"]
    assert first["kind"] == "scan" and first["state"] == "succeeded" and first["balanced"]
    assert legacy["legacy"]["new"] == 4 and legacy["rows"] == []
    assert first["totals"]["new"] == 3  # otodom 1 + olx 2


def test_scan_stats_page_and_api(client):
    page = client.get("/stats/scans?days=0")
    assert page.status_code == 200
    html = page.text
    assert "Statystyki skanów" in html and "dane zbiorcze" in html and "Legenda" in html
    assert 'href="/jobs/' in html and "/price-changes" in html
    assert "Statystyki skanów" in client.get("/stats").text  # link z „Statystyk”
    olx_only = client.get("/stats/scans?days=0&portal=olx").text
    assert "dane zbiorcze" not in olx_only
    api = client.get("/api/v1/stats/scans", params={"days": 0, "portal": "otodom"}).json()
    assert {r["portal"] for g in api["runs"] for r in g["rows"]} == {"otodom"}
    assert set(api) >= {"runs", "insights", "filters", "thresholds"}
    assert client.get("/api/v1/stats/scans", params={"transaction": "x"}).status_code == 422
    # 30 dni od dziś: dane testowe z 2026-12-14 — zależnie od daty; tylko poprawność odpowiedzi
    assert client.get("/stats/scans").status_code == 200


def test_price_changes_page_and_api(client):
    api = client.get("/api/v1/stats/scans", params={"days": 0, "portal": "otodom"}).json()
    newest = api["runs"][0]["rows"][0]
    assert newest["price_changes"] == 1
    data = client.get(f"/api/v1/stats/scans/{newest['id']}/price-changes").json()
    [x] = data["changes"]
    assert (x["before"], x["after"]) == (700_000, 600_000)
    page = client.get(f"/stats/scans/{newest['id']}/price-changes")
    assert page.status_code == 200 and "Cena przed" in page.text and "/properties/" in page.text
    assert client.get("/stats/scans/9999/price-changes").status_code == 404
    assert client.get("/api/v1/stats/scans/9999/price-changes").status_code == 404


def test_rolled_back_run_excluded_from_insights(session, make_cfg):
    cfg = make_cfg()
    run = jobs.start(session, cfg, JobKind.SCAN, JobTrigger.CLI, now=NOW)
    scan(session, cfg, FakeFetcher({"mokotow": [item(1)]}), now=NOW, run_id=run.id)
    assert ss._series(session, cfg.scan_stats) == {}  # trwający przebieg — pominięty
    run.state = JobState.SUCCEEDED
    session.commit()
    assert list(ss._series(session, cfg.scan_stats)) == [("sale", "otodom")]
    run.state, run.summary = JobState.CANCELLED, {"rollback": {"listings": 1}}
    session.commit()
    assert ss._series(session, cfg.scan_stats) == {}
    [g] = ss.runs(session, days=None, now=NOW)
    assert g["rolled_back"] and g["rows"][0]["new"] == 1  # wiersze zostają
