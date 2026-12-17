"""Czynsz w przychodzie z najmu (CALC-02, CALC-12, RENT-04): najem z czynszem − czynsz."""

from __future__ import annotations

import pytest

from realestate.services.calc import (
    A_ADMIN_FEE,
    admin_fee_rate,
    compute_split,
    fee_or_estimate,
    known_fee,
    rental_fee_view,
)
from realestate.services.edit import EditError, apply_edits
from realestate.services.properties import set_override
from realestate.services.recalc import recalc

from .test_loan import reference
from .test_matching import NOW, make_rental
from .test_recalc import current, sale
from .test_web_detail import Launcher, client, launcher, prop  # noqa: F401 — fikstury


def test_known_fee_rejects_missing_zero_and_unrealistic(cfg):
    assert known_fee(600, 50, cfg) == 600
    assert known_fee(None, 50, cfg) is None
    assert known_fee(0, 50, cfg) is None
    assert known_fee(575_000, 36, cfg) is None  # > 60 zł/m² — błąd w ogłoszeniu
    assert known_fee(800, None, cfg) == 800  # bez metrażu nie da się sprawdzić


def test_fee_rate_from_sample_or_default(cfg):
    assert admin_fee_rate([(500, 50), (600, 50), (None, 40)], cfg) == 18  # za mało — domyślna
    assert admin_fee_rate([(500, 50), (600, 50), (1000, 50), (0, 50)], cfg) == 12
    assert fee_or_estimate(None, 40, 12.5, cfg) == (500, True)
    assert fee_or_estimate(700, 40, 12.5, cfg) == (700, False)
    assert fee_or_estimate(None, None, 12.5, cfg) == (0, True)
    v = rental_fee_view(3000, None, None, 30, 20, cfg)
    assert v == {"admin_fee_used": 600, "fee_estimated": True, "fee_rate_m2": 20,
                 "rent_total": 3600}  # fmt: skip


def test_split_income_subtracts_whole_fee(cfg):
    sp = compute_split(reference(), 2700, cfg, admin_fee=500)
    assert sp.monthly_rent == 2 * 2700 - 500


def test_recalc_estimates_fees_from_sample_rate(session, cfg):
    p = sale(session, 1)  # 50 m², bez czynszu w ofercie
    for i, (rent, fee) in enumerate([(3000, 500), (3200, 600), (3400, 700), (3600, None)]):
        make_rental(session, i, rent=rent, admin_fee=fee)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    i = a.inputs
    assert i["admin_fee_rate_m2"] == 12  # mediana 10/12/14 zł/m²
    assert i["rent_sample"] == [3500, 3800, 4100, 4200] and i["rent_sample_estimated"] == 1
    assert i["admin_fee"] == 600 and i["admin_fee_estimated"]
    assert a.monthly_rent == 3950 - 600 and A_ADMIN_FEE in i["assumptions"]
    # nadpisanie czynszu zdejmuje szacunek
    set_override(session, p, "monthly_admin_fee", 450)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.monthly_rent == 3950 - 450 and not a.inputs["admin_fee_estimated"]
    assert A_ADMIN_FEE not in a.inputs["assumptions"]


def test_unrealistic_property_fee_is_estimated(session, cfg):
    p = sale(session, 1, monthly_admin_fee=575_000)
    make_rental(session, 1, rent=3000, admin_fee=900)
    session.commit()
    recalc(session, cfg, now=NOW)
    i = current(session, p).inputs
    assert i["admin_fee_estimated"] and i["admin_fee"] == 50 * 18


def test_edit_rejects_unrealistic_fee(session, cfg, prop):  # noqa: F811
    with pytest.raises(EditError, match="60 zł/m²"):
        apply_edits(session, cfg, prop, {"monthly_admin_fee": "5000"}, now=NOW)
    apply_edits(session, cfg, prop, {"monthly_admin_fee": "650"}, now=NOW)
    assert current(session, prop).inputs["admin_fee"] == 650


def test_detail_marks_estimated_fees_and_saves_override(client, session, prop):  # noqa: F811
    html = client.get(f"/properties/{prop.id}").text
    assert "Z czynszem" in html and "szac.</small>" in html and "brak czynszu w ofercie" in html
    assert 'id="admin-fee"' in html and "brak w ofercie — szacowany" in html
    r = client.post(f"/properties/{prop.id}/edit", data={"monthly_admin_fee": "700"})
    assert r.status_code == 200
    html = client.get(f"/properties/{prop.id}").text
    assert "(wpisano ręcznie)" in html and "Przywróć z ogłoszenia" in html
    assert current(session, prop).inputs["admin_fee"] == 700


def test_rental_map_json_has_totals(client, prop):  # noqa: F811
    m = client.get(f"/api/v1/properties/{prop.id}/rental-map").json()
    x = m["rentals"][0]
    assert x["fee_estimated"] and x["rent_total"] == x["rent"] + x["admin_fee_used"]
