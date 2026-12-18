"""Wzory obliczeń przy opłacalności (WEB-13)."""

from __future__ import annotations

from realestate.db.models import Market
from realestate.numfmt import NBSP
from realestate.services.explain import formulas
from realestate.services.properties import set_override
from realestate.services.recalc import recalc

from .test_matching import NOW, make_rental
from .test_recalc import current, sale


def plain(fx: dict[str, str]) -> dict[str, str]:
    return {k: v.replace(NBSP, " ") for k, v in fx.items()}


def test_reference_formulas(session, cfg):
    """Przykład CALC-05: 50 m², 600 000 zł, częściowy, pośrednik bez prowizji, najem 3450."""
    p = sale(session, 1)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    fx = plain(formulas(current(session, p)))
    assert fx["renovation_cost"] == "50 m² × 1 200 zł/m² — do odświeżenia"
    assert fx["broker_cost"] == "cena × 1,845 % = 1,5 % + 23 % VAT"
    assert fx["pcc_cost"] == "cena × 2 %" and fx["notary_cost"] == "cena × 1,5 %"
    assert fx["furnishing_cost"] == "30 000 + 300 zł/m² × 50 m²"
    assert fx["monthly_rent"] == (
        "mediana najmu z czynszem 4 350 zł z 4 ofert w promieniu 1000 m, w tym 4 z czynszem "
        "szacowanym − czynsz 900 zł (brak w ofercie, szacowany: 50 m² × 18 zł/m²)"
    )
    assert fx["annual_rent_gross"] == "3 450 × 12 × (52 − 1) / 52 tyg."
    assert fx["annual_rent_net"] == "brutto − 8,5 % ryczałtu"
    assert fx["roi_pct"].startswith("netto 37 ") and "/ inwestycja 737 070" in fx["roi_pct"]
    assert fx["loan_amount"] == "cena × (100 − 20) %"
    assert fx["loan_monthly_payment"] == "rata równa: 7 % rocznie, 25 lat"
    assert "discount_vs_offers_pct" not in fx  # za mała próba


def test_primary_direct_furnished_override(session, cfg):
    p = sale(session, 1, market=Market.PRIMARY, renovation=None, broker=False, furnished=True)
    set_override(session, p, "monthly_rent_estimate", 4000)
    session.commit()
    recalc(session, cfg, now=NOW)
    fx = plain(formulas(current(session, p)))
    assert fx["renovation_cost"] == "50 m² × 2 500 zł/m² — stan deweloperski, przyjęty"
    assert fx["broker_cost"] == "sprzedaż bezpośrednia — bez prowizji"
    assert fx["pcc_cost"] == "rynek pierwotny — bez PCC"
    assert fx["furnishing_cost"] == "umeblowane — bez kosztu"
    assert fx["monthly_rent"].startswith("wpisany ręcznie najem z czynszem 4 000 zł − czynsz 900")


def test_discount_formula_and_detail_page(session, cfg):
    target = sale(session, 0, price=500_000, lat=None, lon=None)
    for i in range(1, 6):
        sale(session, i, lat=None, lon=None)
    session.commit()
    recalc(session, cfg, now=NOW)
    fx = plain(formulas(current(session, target)))
    assert fx["discount_vs_offers_pct"] == "1 − 10 000 / mediana 12 000 zł/m²"


def test_no_inputs_no_formulas():
    assert formulas(None) == {}
