"""Próba ofert sprzedaży do rabatu: bez samej siebie, usuwanie, dodawanie (CALC-06, CALC-09)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from realestate.db.models import Analysis, AnalysisState, Listing, Market
from realestate.services import comparables as comp
from realestate.services.recalc import recalc

from .test_matching import NOW
from .test_recalc import sale

FIX = Path(__file__).parent / "fixtures" / "otodom"


class SaleFetcher:
    def __init__(self):
        self.calls = []

    def get(self, url, *, portal, expect=None):
        self.calls.append(url)
        return (FIX / "ad_4Epep.html").read_text(encoding="utf-8")


def current(session, p) -> Analysis:
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


@pytest.fixture
def group(session, cfg):
    """Mokotów wtórny: badana 10 000 zł/m², 5 ofert 12 000 i 1 oferta 18 000 zł/m²."""
    target = sale(session, 0, price=500_000, lat=None, lon=None)
    others = [sale(session, i, lat=None, lon=None) for i in range(1, 6)]
    pricey = sale(session, 6, price=900_000, lat=None, lon=None)
    wola = sale(session, 7, price=400_000, district="Wola", lat=None, lon=None)
    session.commit()
    recalc(session, cfg, now=NOW)
    return target, others, pricey, wola


def test_sample_excludes_self_and_lists_rows(session, cfg, group):
    target, _, pricey, _ = group
    a = current(session, target)
    assert a.offers_sample_size == 6 and target.id not in a.inputs["offers_sample"]
    assert a.inputs["offers_median_m2"] == 12_000
    rows = comp.sample_rows(session, target, a)
    assert [r.property_id for r in rows][-1] == pricey.id  # wg ceny/m²
    assert {r.state for r in rows} == {"auto"} and rows[0].price_m2 == 12_000


def test_exclude_changes_median_and_restore(session, cfg, group):
    target, others, _, _ = group
    for o in others[:3]:
        comp.set_excluded(session, cfg, target, o.id, True, now=NOW)
    a = current(session, target)
    # zostały 2 × 12 000 i 18 000 — 3 oferty < min. 5 → brak rabatu
    assert a.offers_sample_size == 3 and a.discount_vs_offers_pct is None
    rows = comp.sample_rows(session, target, a)
    assert [r.state for r in rows].count("excluded") == 3
    comp.set_excluded(session, cfg, target, others[0].id, False, now=NOW)
    assert current(session, target).offers_sample_size == 4
    assert target.comparables and all(c.excluded for c in target.comparables)


def test_manual_from_other_district(session, cfg, group):
    target, _, _, wola = group
    other, _ = comp.add(session, cfg, target, str(wola.id), now=NOW)
    assert other is wola
    a = current(session, target)
    assert wola.id in a.inputs["offers_sample"] and a.offers_sample_size == 7
    rows = {r.property_id: r.state for r in comp.sample_rows(session, target, a)}
    assert rows[wola.id] == "manual"
    # usunięcie i przywrócenie zachowuje dodanie ręczne; „cofnij” usuwa wpis
    comp.set_excluded(session, cfg, target, wola.id, True, now=NOW)
    assert wola.id not in current(session, target).inputs["offers_sample"]
    comp.set_excluded(session, cfg, target, wola.id, False, now=NOW)
    assert wola.id in current(session, target).inputs["offers_sample"]
    comp.remove(session, cfg, target, wola.id, now=NOW)
    assert wola.id not in current(session, target).inputs["offers_sample"]
    assert target.comparables == []


def test_add_same_group_restores_without_manual_entry(session, cfg, group):
    target, others, _, _ = group
    comp.set_excluded(session, cfg, target, others[0].id, True, now=NOW)
    comp.add(session, cfg, target, str(others[0].id), now=NOW)
    assert target.comparables == [] and current(session, target).offers_sample_size == 6


def test_add_by_url_from_db_and_errors(session, cfg, group):
    target, _, _, wola = group
    url = wola.listings[0].url + "?utm_source=x"
    other, _ = comp.add(session, cfg, target, url, now=NOW)
    assert other is wola
    with pytest.raises(comp.ComparableError, match="swojej"):
        comp.add(session, cfg, target, str(target.id), now=NOW)
    with pytest.raises(comp.ComparableError, match="Brak"):
        comp.add(session, cfg, target, "99999", now=NOW)
    with pytest.raises(comp.ComparableError, match="link"):
        comp.add(session, cfg, target, "Mokotów", now=NOW)


def test_add_by_url_not_in_db_fetches_offer(session, cfg, group):
    target, *_ = group
    f = SaleFetcher()
    url = "https://www.otodom.pl/pl/oferta/2-pokoje-okecka-ID4Epep?utm=x"
    other, _ = comp.add(session, cfg, target, url, fetcher=f, now=NOW)
    assert f.calls == ["https://www.otodom.pl/pl/oferta/2-pokoje-okecka-ID4Epep"]
    lst = session.scalar(select(Listing).where(Listing.portal_id == "68735457"))
    assert lst.property is other and other.analysis_state is AnalysisState.PENDING
    assert other.market is Market.SECONDARY and lst.price == 799_000
    # ta sama grupa (Mokotów, wtórny) — w próbie automatycznie, bez wpisu ręcznego
    assert other.id in current(session, target).inputs["offers_sample"]


def test_inactive_offer_rejected(session, cfg, group):
    target, others, _, _ = group
    others[0].active = False
    session.commit()
    with pytest.raises(comp.ComparableError, match="nieaktywna"):
        comp.add(session, cfg, target, str(others[0].id), now=NOW)
