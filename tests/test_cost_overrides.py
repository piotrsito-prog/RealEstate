"""Koszt remontu i umeblowania wpisany ręcznie (CALC-10, WEB-18) — bez sieci."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from realestate.db.models import Analysis
from realestate.services.calc import A_FURNISHED, A_RENOVATION, compute
from realestate.services.explain import formulas
from realestate.services.properties import clear_override, set_override
from realestate.services.recalc import recalc

from .test_calc import reference
from .test_matching import NOW
from .test_recalc import sale
from .test_web_detail import client, launcher, prop  # noqa: F401 — fikstury


def test_calc_override_replaces_rates(cfg):
    base = compute(reference(), cfg)
    i = reference()
    i.renovation_cost_override = 10_000
    i.furnishing_cost_override = 0
    r = compute(i, cfg)
    assert r.renovation_cost == 10_000 and r.furnishing_cost == 0
    diff = (base.renovation_cost - 10_000) + base.furnishing_cost
    assert r.total_investment == pytest.approx(base.total_investment - diff)
    assert r.roi_pct > base.roi_pct


def test_calc_override_not_scaled_by_share_and_no_assumption(cfg):
    i = reference()
    i.renovation, i.furnished, i.share = None, None, 0.5
    i.renovation_cost_override = 20_000
    i.furnishing_cost_override = 8_000
    r = compute(i, cfg)
    assert (r.renovation_cost, r.furnishing_cost) == (20_000, 8_000)  # kwota faktyczna
    assert A_RENOVATION not in r.assumptions and A_FURNISHED not in r.assumptions


def _analysis(session, p):
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


def test_recalc_and_formula(session, cfg):
    p = sale(session, 1)
    session.commit()
    recalc(session, cfg, now=NOW)
    computed = _analysis(session, p).renovation_cost
    set_override(session, p, "renovation_cost", 12_345.0)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = _analysis(session, p)
    assert a.renovation_cost == 12_345 and a.inputs["calc"]["renovation_cost_override"] == 12_345
    assert formulas(a)["renovation_cost"] == "wpisano ręcznie"
    assert "wpisano" not in formulas(a)["furnishing_cost"]
    clear_override(session, p, "renovation_cost")
    session.commit()
    recalc(session, cfg, now=NOW)
    a = _analysis(session, p)
    assert a.renovation_cost == computed and formulas(a)["renovation_cost"] != "wpisano ręcznie"


def test_page_edit_and_restore(client, session, prop):  # noqa: F811
    page = client.get(f"/properties/{prop.id}").text
    computed = round(_analysis(session, prop).renovation_cost)
    assert f'name="renovation_cost" value="{computed}"' in page
    assert "Przywróć wyliczenie" not in page
    # formularz wysłany bez zmian — brak nadpisania
    r = client.post(f"/properties/{prop.id}/edit", data={"renovation_cost": str(computed)})
    assert r.status_code == 200 and "Bez zmian" in r.text
    r = client.post(f"/properties/{prop.id}/edit", data={"renovation_cost": "15 000"})
    assert "Zapisano: renovation_cost" in r.text and "wpisano ręcznie" in r.text
    assert "Przywróć wyliczenie" in r.text
    assert _analysis(session, prop).renovation_cost == 15_000
    r = client.post(f"/properties/{prop.id}/edit", data={"renovation_cost": ""})
    assert "Przywróć wyliczenie" not in r.text
    assert round(_analysis(session, prop).renovation_cost) == computed
    r = client.post(f"/properties/{prop.id}/edit", data={"furnishing_cost": "-1"})
    assert r.status_code == 422


def test_api_cost_override(client, session, prop):  # noqa: F811
    url = f"/api/v1/properties/{prop.id}/overrides/furnishing_cost"
    d = client.put(url, json={"value": 5000}).json()
    assert d["analysis"]["furnishing_cost"] == 5000
    assert d["analysis"]["formulas"]["furnishing_cost"] == "wpisano ręcznie"
    f = {x["name"]: x for x in d["fields"]}["furnishing_cost"]
    assert f["overridden"] and f["value"] == 5000
    d = client.delete(url).json()
    assert d["analysis"]["furnishing_cost"] != 5000
    d = client.patch(f"/api/v1/properties/{prop.id}/overrides",
                     json={"renovation_cost": 1000}).json()  # fmt: skip
    assert d["analysis"]["renovation_cost"] == 1000
