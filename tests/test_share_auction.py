"""Udział i licytacja (DATA-10, DATA-11, LLM-02, CALC-01/02/06/07)."""

from __future__ import annotations

import pytest

from realestate.services.analyze import analyze
from realestate.services.calc import A_SHARE, CalcInputs, compute
from realestate.services.edit import EditError, apply_edits
from realestate.services.properties import effective_value
from realestate.services.recalc import recalc

from .test_analyze import FACTS, NOW, add_property
from .test_calc import reference
from .test_llm_claude_cli import FakeProvider
from .test_recalc import current, sale


def test_calc_share_half(cfg):
    full = compute(reference(), cfg)
    i = reference()
    i.share = 0.5
    r = compute(i, cfg)
    assert r.renovation_cost == pytest.approx(full.renovation_cost / 2)
    assert r.furnishing_cost == pytest.approx(full.furnishing_cost / 2)
    assert r.annual_rent_gross == pytest.approx(full.annual_rent_gross / 2)
    assert (r.broker_cost, r.pcc_cost, r.notary_cost) == pytest.approx(
        (full.broker_cost, full.pcc_cost, full.notary_cost)
    )  # od ceny udziału
    assert A_SHARE in r.assumptions and A_SHARE not in full.assumptions
    assert CalcInputs(price=1, area_m2=1).share == 1.0


def test_share_whole_price_m2_no_opportunity_not_in_samples(session, cfg):
    # Mokotów: 5 × 12 000 zł/m²; udział 1/2 za 300 000 (całość 600 000 = 12 000 zł/m²)
    others = [sale(session, i, lat=None, lon=None) for i in range(5)]
    share = sale(session, 9, price=150_000, share_pct=50, lat=None, lon=None)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, share)
    assert a.price_m2 == pytest.approx(150_000 / 25)  # 150 000 / (50 m² × 0,5)
    assert a.discount_vs_offers_pct == pytest.approx(50)  # 6 000 vs 12 000
    assert not a.is_opportunity and "share_partial" in a.inputs["assumptions"]
    assert share.id not in current(session, others[0]).inputs["offers_sample"]


def test_auction_does_not_change_calculation(session, cfg):
    p = sale(session, 1, lat=None, lon=None)
    q = sale(session, 2, auction=True, lat=None, lon=None)
    session.commit()
    recalc(session, cfg, now=NOW)
    assert current(session, q).total_investment == current(session, p).total_investment


def test_llm_share_and_auction(session, cfg):
    p1 = add_property(session, 1)
    p2 = add_property(session, 2)
    session.commit()
    analyze(session, cfg, [FakeProvider({**FACTS, "share_pct": 50, "auction": True})], now=NOW)
    assert (p1.share_pct, p1.auction) == (50, True) and (p2.share_pct, p2.auction) == (50, True)
    p3 = add_property(session, 3)
    session.commit()
    analyze(session, cfg, [FakeProvider({**FACTS, "share_pct": 100, "auction": False})], now=NOW)
    assert (p3.share_pct, p3.auction) == (None, False)  # całość = brak udziału


def test_edit_share_validation_and_override(session, cfg):
    p = sale(session, 1)
    session.commit()
    with pytest.raises(EditError):
        apply_edits(session, cfg, p, {"share_pct": "0"}, now=NOW)
    with pytest.raises(EditError):
        apply_edits(session, cfg, p, {"share_pct": "150"}, now=NOW)
    apply_edits(session, cfg, p, {"share_pct": "33,33", "auction": "tak"}, now=NOW)
    assert effective_value(p, "share_pct") == 33.33 and effective_value(p, "auction") is True
