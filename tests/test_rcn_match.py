"""RCN-03, RCN-04, CALC-07: próba transakcji RCN, kroki promienia, okazja z RCN."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from realestate.db.models import GeoPrecision, Market, RcnTransaction
from realestate.services import rcn_admin
from realestate.services.rcn_match import build_context, match_property, percentile
from realestate.services.recalc import recalc

from .test_matching import LON, NOW, north
from .test_recalc import current, sale

DEED = date(2026, 6, 1)


def tx(session, i: int, *, dist=300.0, m2=12_000.0, area=50.0, market=Market.SECONDARY,
       share=1.0, deed=DEED, ttype="wolnyRynek", teryt="1465",
       precision=GeoPrecision.BUILDING, **kw) -> RcnTransaction:  # fmt: skip
    t = RcnTransaction(
        id=f"t{i}", teryt=teryt, deed_date=deed, unit_price_m2=m2, price_gross=m2 and m2 * area,
        unit_price_gross=m2 and m2 * area, area_m2=area, market=market, share=share,
        transaction_type=ttype, lat=north(dist), lon=LON, geo_precision=precision,
        fetched_at=NOW, first_fetched_at=NOW, **kw,
    )  # fmt: skip
    session.add(t)
    session.flush()
    return t


def ids(p) -> set[str]:
    return {link.rcn_id for link in p.rcn_links}


def run(session, cfg, p):
    ctx = build_context(session, cfg, NOW.date())
    res = match_property(session, cfg, ctx, p)
    session.commit()
    return res


def test_percentile_linear():
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([0, 10], 25) == 2.5


@pytest.mark.parametrize(("dists", "radius"), [
    ([100, 200, 300, 400, 450, 1500], 500),       # 5 w 500 m
    ([100, 200, 600, 800, 900, 1500], 1000),      # 2 w 500 m, 5 w 1000 m
    ([100, 600, 1200, 1500, 1900, 2500], 2000),   # 5 dopiero w 2000 m
])  # fmt: skip
def test_radius_steps(session, cfg, dists, radius):
    p = sale(session, 1)
    for i, d in enumerate(dists):
        tx(session, i, dist=d)
    r = run(session, cfg, p)
    assert r.radius_m == radius and r.sample_size == 5
    assert all(link.distance_m <= radius for link in p.rcn_links)


def test_too_few_uses_largest_radius_no_discount(session, cfg):
    p = sale(session, 1)
    for i, d in enumerate([100, 1500, 2500]):
        tx(session, i, dist=d)
    r = run(session, cfg, p)
    assert r.radius_m == 2000 and r.sample_size == 2 and r.median_m2 == 12_000
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.rcn_sample_size == 2 and a.discount_vs_rcn_pct is None and not a.is_opportunity_rcn


def test_filters_share_market_area_type_window_precision(session, cfg):
    p = sale(session, 1, area=50, market=Market.SECONDARY)
    tx(session, 1)  # pasuje
    tx(session, 2, share=0.5)  # udział
    tx(session, 3, market=Market.PRIMARY)  # inny rynek
    tx(session, 4, market=None)  # rynek nieznany — pasuje
    tx(session, 5, area=70)  # metraż > +30 %
    tx(session, 6, area=36)  # metraż w tolerancji
    tx(session, 7, ttype="sprzedazZBonifikata")
    tx(session, 8, deed=date(2024, 1, 1))  # poza oknem 24 miesięcy
    tx(session, 9, precision=GeoPrecision.STREET)  # adres tylko do ulicy
    tx(session, 10, m2=None)  # bez ceny/m²
    run(session, cfg, p)
    assert ids(p) == {"t1", "t4", "t6"}


def test_unknown_property_market_accepts_both(session, cfg):
    p = sale(session, 1, market=None)
    tx(session, 1, market=Market.PRIMARY)
    tx(session, 2, market=Market.SECONDARY)
    run(session, cfg, p)
    assert ids(p) == {"t1", "t2"}


def test_outliers_cut_by_county_market_percentile(session, cfg):
    p = sale(session, 1)
    for i in range(30):  # grupa (1465, wtórny) 10 000–12 900 zł/m², daleko od nieruchomości
        tx(session, 100 + i, dist=5000, m2=10_000 + 100 * i)
    tx(session, 1, m2=11_000)
    tx(session, 2, m2=200_000)  # odstająca
    tx(session, 3, m2=1_000)  # odstająca
    run(session, cfg, p)
    assert ids(p) == {"t1"}


def test_exclude_manual_survive_and_change_median(session, cfg):
    p = sale(session, 1)
    for i, m2 in enumerate([10_000, 11_000, 12_000, 13_000, 14_000, 20_000]):
        tx(session, i, m2=m2, dist=100 + 50 * i)
    far = tx(session, 99, dist=5000, m2=30_000, area=120)  # spoza kryteriów
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.rcn_sample_size == 6 and a.rcn_median_m2 == 12_500 and a.rcn_radius_m == 500

    rcn_admin.set_excluded(session, cfg, p, "t5", True, now=NOW)
    a = current(session, p)
    assert a.rcn_sample_size == 5 and a.rcn_median_m2 == 12_000
    assert "t5" not in a.inputs["rcn_sample"]

    rcn_admin.add(session, cfg, p, [far.id], now=NOW)
    a = current(session, p)
    assert a.rcn_sample_size == 6 and a.rcn_median_m2 == 12_500
    link = next(x for x in p.rcn_links if x.rcn_id == "t99")
    assert link.manual and not link.auto and link.distance_m == pytest.approx(5000, abs=1)

    recalc(session, cfg, now=NOW)  # zmiany ręczne przetrwają przeliczenie
    a = current(session, p)
    assert a.rcn_sample_size == 6 and {"t99"} <= set(a.inputs["rcn_sample"])

    rcn_admin.remove(session, cfg, p, "t99", now=NOW)  # ręczna → usunięta całkiem
    rcn_admin.remove(session, cfg, p, "t0", now=NOW)  # automatyczna → wykluczona
    assert "t99" not in ids(p)
    assert next(x for x in p.rcn_links if x.rcn_id == "t0").excluded
    rcn_admin.set_excluded(session, cfg, p, "t5", False, now=NOW)
    assert current(session, p).rcn_sample_size == 5


def test_errors(session, cfg):
    p = sale(session, 1)
    session.commit()
    with pytest.raises(rcn_admin.RcnAdminError):
        rcn_admin.add(session, cfg, p, ["brak"], now=NOW)
    with pytest.raises(rcn_admin.RcnAdminError):
        rcn_admin.set_excluded(session, cfg, p, "brak", True, now=NOW)
    tx(session, 1, m2=None)
    session.commit()
    with pytest.raises(rcn_admin.RcnAdminError, match="ceny"):
        rcn_admin.add(session, cfg, p, ["t1"], now=NOW)


def test_opportunity_from_rcn_only(session, cfg):
    """CALC-07: rabat vs RCN ≥ 10 % przy braku próby ofert → okazja ze źródła RCN."""
    p = sale(session, 1, price=500_000)  # 10 000 zł/m²
    for i in range(5):
        tx(session, i, m2=12_000)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.discount_vs_rcn_pct == pytest.approx(100 / 6)
    assert a.is_opportunity_rcn and not a.is_opportunity_offers and a.is_opportunity
    assert a.opportunity_source == "rcn" and a.discount_vs_offers_pct is None


def test_opportunity_from_both_and_share_never(session, cfg):
    target = sale(session, 1, price=500_000)
    for n in range(2, 7):  # próba ofert w dzielnicy: 12 000 zł/m²
        sale(session, n, price=600_000)
    for i in range(5):
        tx(session, i, m2=12_000)
    share = sale(session, 9, price=250_000, share_pct=50)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, target)
    assert a.is_opportunity_offers and a.is_opportunity_rcn and a.opportunity_source == "offers+rcn"
    s = current(session, share)
    assert not s.is_opportunity and s.discount_vs_rcn_pct is not None


def test_no_location_no_rcn(session, cfg):
    p = sale(session, 1, lat=None, lon=None)
    tx(session, 1)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.rcn_sample_size is None and a.rcn_median_m2 is None and not p.rcn_links


def test_auto_link_removed_when_no_longer_fitting(session, cfg):
    p = sale(session, 1)
    t = tx(session, 1)
    run(session, cfg, p)
    assert ids(p) == {"t1"}
    t.area_m2 = 200
    run(session, cfg, p)
    assert ids(p) == set()
    assert session.scalars(select(RcnTransaction)).all()
