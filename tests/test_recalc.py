"""Przeliczanie analizy na bazie (CALC-06, CALC-08, RENT-04, DATA-03)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from realestate.db.models import Analysis, AnalysisState, Listing, Market, Renovation
from realestate.services.calc import A_NO_LOCATION, A_NO_RENT
from realestate.services.properties import set_override
from realestate.services.recalc import recalc

from .test_matching import NOW, make_prop, make_rental


def sale(session, n: int, *, price=600_000, area=50, district="Mokotów", market=Market.SECONDARY,
         state=AnalysisState.DONE, **kw):  # fmt: skip
    fields = dict(district=district, area_m2=area, market=market, renovation=Renovation.PARTIAL,
                  furnished=False, broker=True, analysis_state=state) | kw  # fmt: skip
    p = make_prop(session, **fields)
    session.add(Listing(property=p, portal="otodom", portal_id=f"s{n}", url=f"https://s/{n}",
                        price=price, active=True))  # fmt: skip
    session.flush()
    return p


def current(session, p) -> Analysis:
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


def test_full_flow_reference_values(session, cfg):
    p = sale(session, 1, monthly_admin_fee=600)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent, admin_fee=700)
    session.commit()
    r = recalc(session, cfg, now=NOW)
    assert r.computed == 1 and r.links_added == 4
    a = current(session, p)
    # CALC-02: mediana najmu z czynszem 4150 − czynsz nieruchomości 600
    assert a.monthly_rent == 3550 and a.rent_sample_size == 4 and not a.low_data  # RENT-04
    assert a.total_investment == pytest.approx(737_070.00, abs=0.01)
    assert (a.renovation_cost, a.broker_cost, a.pcc_cost) == pytest.approx((60_000, 11_070, 12_000))
    assert a.annual_rent_net == pytest.approx(3550 * 12 * 51 / 52 * 0.915)
    assert a.price == 600_000 and a.price_m2 == 12_000 and not a.has_assumptions
    assert a.inputs["rent_sample"] == [3700, 4100, 4200, 9700]
    assert a.inputs["rent_median"] == 4150 and a.inputs["admin_fee"] == 600
    assert a.inputs["rent_sample_estimated"] == 0 and not a.inputs["admin_fee_estimated"]
    assert a.inputs["config"]["costs"]["pcc_pct"] == 2


def test_low_data_and_rent_override(session, cfg):
    p = sale(session, 1, monthly_admin_fee=500)
    make_rental(session, 1, rent=3000, admin_fee=500)
    make_rental(session, 2, rent=4000, admin_fee=500)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.low_data and a.rent_sample_size == 2 and a.monthly_rent == 3500  # nadal liczona
    set_override(session, p, "monthly_rent_estimate", 5000)  # najem z czynszem
    session.commit()
    recalc(session, cfg, [p.id], now=NOW)
    assert current(session, p).monthly_rent == 4500  # 5000 − czynsz 500


def test_no_location_no_rent(session, cfg):
    p = sale(session, 1, lat=None, lon=None)
    make_rental(session, 1)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.rent_sample_size == 0 and a.low_data and a.roi_pct is None
    assert {A_NO_LOCATION, A_NO_RENT} <= set(a.inputs["assumptions"]) and a.has_assumptions
    assert a.total_investment is not None


def test_discount_vs_offers_and_opportunity(session, cfg):
    # Mokotów (wtórny): 12 000 zł/m² × 5 i 10 000 zł/m² (okazja); próba bez samej siebie = 5
    props = [sale(session, i, lat=None, lon=None) for i in range(5)]
    cheap = sale(session, 9, price=500_000, lat=None, lon=None)
    sale(session, 10, price=100_000, market=Market.PRIMARY, lat=None, lon=None)  # inny rynek
    sale(session, 11, price=100_000, district="Wola", lat=None, lon=None)  # inna dzielnica
    session.commit()
    r = recalc(session, cfg, now=NOW)
    a = current(session, cheap)
    assert a.offers_sample_size == 5 and cheap.id not in a.inputs["offers_sample"]
    assert a.discount_vs_offers_pct == pytest.approx((1 - 10_000 / 12_000) * 100)
    assert a.is_opportunity and a.opportunity_source == "offers" and r.opportunities == 1
    assert not current(session, props[0]).is_opportunity
    # za mała próba (Wola: 1 oferta) → brak rabatu
    wola = session.scalar(select(Listing).where(Listing.portal_id == "s11")).property
    assert current(session, wola).discount_vs_offers_pct is None


def test_replaces_previous_analysis_and_skips_pending(session, cfg):
    p = sale(session, 1)
    pending = sale(session, 2, state=AnalysisState.PENDING)
    session.commit()
    recalc(session, cfg, now=NOW)
    recalc(session, cfg, now=NOW + timedelta(hours=1))
    assert session.scalar(select(func.count()).select_from(Analysis)) == 1
    assert current(session, p).computed_at == NOW + timedelta(hours=1)
    assert current(session, pending) is None
    recalc(session, cfg, [pending.id], now=NOW, any_state=True)  # jawne --property
    assert current(session, pending) is not None


def test_price_drop_gives_new_analysis(session, cfg):
    """DATA-03: niższa cena → nowa analiza z niższą ceną."""
    from realestate.services.scan import _set_price

    p = sale(session, 1)
    session.commit()
    recalc(session, cfg, now=NOW)
    before = current(session, p).total_investment
    lst = p.listings[0]
    assert _set_price(lst, 550_000, NOW)
    session.commit()
    recalc(session, cfg, [p.id], now=NOW + timedelta(days=1))
    a = current(session, p)
    assert a.price == 550_000 and a.total_investment < before


def test_missing_price_skipped(session, cfg):
    p = make_prop(session, analysis_state=AnalysisState.DONE)  # bez ogłoszenia
    session.commit()
    r = recalc(session, cfg, now=NOW)
    assert r.skipped == 1 and current(session, p) is None
