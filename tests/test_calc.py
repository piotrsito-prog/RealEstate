"""Obliczenia opłacalności (CALC-01..05, CALC-07, RENT-04)."""

from __future__ import annotations

import pytest

from realestate.services.calc import (
    A_BROKER,
    A_FURNISHED,
    A_MARKET,
    A_RENOVATION,
    A_RENOVATION_DEVELOPER,
    CalcInputs,
    compute,
    discount_pct,
    loan_payment,
    median,
    opportunity,
)

CENT = 0.01


def reference() -> CalcInputs:
    """CALC-05: 600 000 zł, 50 m², wtórny, remont częściowy, nieumeblowane, pośrednik bez
    prowizji, mediana najmu 3500 zł."""
    return CalcInputs(price=600_000, area_m2=50, market="secondary", renovation="partial",
                      furnished=False, broker=True, broker_fee_pct=None,
                      monthly_rent=3500)  # fmt: skip


def test_reference_example(cfg):
    r = compute(reference(), cfg)
    assert r.renovation_cost == pytest.approx(60_000.00, abs=CENT)
    assert r.broker_cost == pytest.approx(11_070.00, abs=CENT)
    assert r.pcc_cost == pytest.approx(12_000.00, abs=CENT)
    assert r.notary_cost == pytest.approx(9_000.00, abs=CENT)
    assert r.furnishing_cost == pytest.approx(45_000.00, abs=CENT)
    assert r.total_investment == pytest.approx(737_070.00, abs=CENT)
    assert r.annual_rent_gross == pytest.approx(41_192.31, abs=CENT)
    assert r.rental_tax == pytest.approx(3_501.35, abs=CENT)
    assert r.annual_rent_net == pytest.approx(37_690.96, abs=CENT)
    assert r.roi_pct == pytest.approx(5.11, abs=CENT)
    assert r.loan_amount == pytest.approx(480_000.00, abs=CENT)
    assert r.loan_monthly_payment == pytest.approx(3_392.54, abs=CENT)
    assert r.annual_cash_flow == pytest.approx(-3_019.52, abs=CENT)
    assert r.own_funds == pytest.approx(257_070.00, abs=CENT)
    assert r.cash_on_cash_pct == pytest.approx(-1.17, abs=CENT)
    assert r.assumptions == []


def test_primary_market_no_pcc(cfg):
    i = reference()
    i.market = "primary"
    assert compute(i, cfg).pcc_cost == 0


def test_furnished_no_furnishing_cost(cfg):
    i = reference()
    i.furnished = True
    r = compute(i, cfg)
    assert r.furnishing_cost == 0 and r.total_investment == pytest.approx(692_070.00)


def test_direct_sale_and_llm_fee(cfg):
    i = reference()
    i.broker = False
    assert compute(i, cfg).broker_cost == 0
    i.broker, i.broker_fee_pct = True, 2.5
    assert compute(i, cfg).broker_cost == pytest.approx(15_000)


def test_unknowns_become_assumptions(cfg):
    i = CalcInputs(price=600_000, area_m2=50, monthly_rent=3500)
    r = compute(i, cfg)
    assert set(r.assumptions) == {A_RENOVATION, A_FURNISHED, A_MARKET, A_BROKER}
    # założenia = przykład referencyjny
    assert r.total_investment == pytest.approx(737_070.00, abs=CENT)


def test_developer_and_full_rates(cfg):
    i = reference()
    i.renovation = "developer"
    assert compute(i, cfg).renovation_cost == 125_000
    i.renovation = "full"
    assert compute(i, cfg).renovation_cost == 150_000
    i.renovation = "ready"
    assert compute(i, cfg).renovation_cost == 0


def test_primary_market_unknown_state_is_developer(cfg):
    """CALC-01: rynek pierwotny bez stanu → deweloperski (założenie), jawny stan wygrywa."""
    i = reference()
    i.market, i.renovation = "primary", None
    r = compute(i, cfg)
    assert r.renovation_cost == 125_000 and A_RENOVATION_DEVELOPER in r.assumptions
    assert A_RENOVATION not in r.assumptions
    i.renovation = "ready"
    r = compute(i, cfg)
    assert r.renovation_cost == 0 and A_RENOVATION_DEVELOPER not in r.assumptions


def test_without_rent_no_income(cfg):
    i = reference()
    i.monthly_rent = None
    r = compute(i, cfg)
    assert r.roi_pct is None and r.annual_rent_net is None and r.cash_on_cash_pct is None
    assert r.total_investment == pytest.approx(737_070.00, abs=CENT)


def test_loan_payment_zero_interest():
    assert loan_payment(120_000, 0, 10) == pytest.approx(1000)
    assert loan_payment(0, 7, 25) == 0


def test_median_rent():
    """RENT-04: mediana z [3000, 3400, 3500, 9000] = 3450."""
    assert median([3000, 3400, 3500, 9000]) == 3450
    assert median([]) is None


def test_discount_pct():
    assert discount_pct(9000, 10000) == pytest.approx(10.0)
    assert discount_pct(None, 10000) is None and discount_pct(9000, None) is None


def test_opportunity_branches(cfg):
    """CALC-07: dwa niezależne wskaźniki (próg 10 %, RCN od 5 transakcji)."""
    o = opportunity(12.0, None, None, cfg)
    assert (o.offers, o.rcn, o.any, o.source) == (True, False, True, "offers")
    o = opportunity(2.0, 12.0, 5, cfg)
    assert (o.offers, o.rcn, o.source) == (False, True, "rcn")
    assert opportunity(15.0, 11.0, 5, cfg).source == "offers+rcn"
    assert opportunity(9.99, 30.0, 4, cfg).source is None  # za mała próba RCN
    assert not opportunity(None, None, None, cfg).any
    assert not opportunity(50.0, 50.0, 50, cfg, share=0.5).any  # udział — nigdy
