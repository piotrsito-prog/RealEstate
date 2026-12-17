"""Przychód z najmu po podziale (RENT-06, CALC-12, WEB-17) — bez sieci."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realestate.db.models import Analysis
from realestate.db.session import engine_for, session_factory
from realestate.services import listing_query as lq
from realestate.services import rentals_admin as ra
from realestate.services.calc import adaptation_cost, compute, compute_split
from realestate.services.explain import formulas
from realestate.services.matching import match_property
from realestate.services.properties import set_override
from realestate.services.recalc import recalc
from realestate.web import create_app

from .test_calc import reference
from .test_matching import NOW, make_prop, make_rental
from .test_recalc import sale


def split_ids(p) -> set[str]:
    return {link.rental.portal_id for link in p.split_rental_links}


def whole_ids(p) -> set[str]:
    return {link.rental.portal_id for link in p.rental_links}


def current(session, p) -> Analysis:
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


def test_split_matching_half_area(session, cfg):
    p = make_prop(session, area_m2=50, rooms=3)
    make_rental(session, 1, area=25, rooms=1)
    make_rental(session, 2, area=50, rooms=3)
    make_rental(session, 3, area=27, rooms=2)  # ±20 % od 25 m², pokoje dowolne
    match_property(session, cfg, p, NOW)
    match_property(session, cfg, p, NOW, "split")
    assert split_ids(p) == {"1", "3"} and whole_ids(p) == {"2"}


def test_split_not_for_small_flat(session, cfg):
    p = make_prop(session, area_m2=44)
    make_rental(session, 1, area=22)
    st = match_property(session, cfg, p, NOW, "split")
    assert split_ids(p) == set() and st.added == 0


def test_split_radius_steps(session, cfg):
    cfg.rental_match.step_min_samples = 2
    p = make_prop(session, area_m2=60)
    make_rental(session, 1, area=30, dist=300)
    make_rental(session, 2, area=30, dist=400)
    make_rental(session, 3, area=30, dist=900)
    st = match_property(session, cfg, p, NOW, "split")
    assert st.radius_m == 500 and split_ids(p) == {"1", "2"}


def test_exclusion_per_variant(session, cfg):
    p = sale(session, 1, area=50, rooms=2, monthly_admin_fee=500)
    r_whole = make_rental(session, 1, area=50, rent=3500, admin_fee=500)
    r_half = make_rental(session, 2, area=25, rent=2400, admin_fee=300)
    session.commit()
    recalc(session, cfg, now=NOW)
    ra.set_excluded(session, cfg, p, r_half.id, True, NOW, variant="split")
    a = current(session, p)
    assert a.monthly_rent == 3500 and a.split_sample_size == 0 and a.roi_split is None
    with pytest.raises(ra.RentalAdminError):
        ra.set_excluded(session, cfg, p, r_whole.id, True, NOW, variant="split")
    ra.set_excluded(session, cfg, p, r_half.id, False, NOW, variant="split")
    assert current(session, p).rent_split == 2700  # najem z czynszem (CALC-02)


def test_compute_split_and_override(cfg):
    i = reference()  # 50 m²
    base = compute(i, cfg)
    sp = compute_split(i, 2400, cfg)
    assert sp.monthly_rent == 4800 and sp.adaptation_cost == adaptation_cost(50, cfg) == 40_000
    assert sp.total_investment == pytest.approx(base.total_investment + 40_000)
    assert sp.roi_pct == pytest.approx(sp.annual_rent_net / sp.total_investment * 100)
    assert compute_split(i, 2400, cfg, adaptation_override=10_000).adaptation_cost == 10_000


def test_recalc_split_fields_formulas_and_opportunity(session, cfg):
    p = sale(session, 1, area=50, rooms=2, monthly_admin_fee=500)
    make_rental(session, 1, area=50, rent=3500, admin_fee=500)
    for n, rent in enumerate([2300, 2400, 2500], start=2):
        make_rental(session, n, area=25, rent=rent, admin_fee=300)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.rent_split == 2700 and a.split_sample_size == 3 and a.split_adaptation_cost == 40_000
    # CALC-12: 2 × 2700 − czynsz 500 = 4900 > 3500
    assert a.annual_rent_net / a.monthly_rent == pytest.approx(12 * 51 / 52 * 0.915)
    assert a.roi_split > a.roi_pct
    fx = formulas(a)
    assert "2" in fx["rent_split"] and "3 ofert" in fx["rent_split"]
    assert "40" in fx["split_adaptation_cost"] and "adaptacja" in fx["roi_split"]
    set_override(session, p, "split_adaptation_cost", 5000.0)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.split_adaptation_cost == 5000
    assert formulas(a)["split_adaptation_cost"] == "wpisano ręcznie"
    # okazja bez zmian — wariant podziału jej nie dotyczy
    assert a.is_opportunity is False


def test_small_flat_no_split_analysis(session, cfg):
    p = sale(session, 1, area=44)
    session.commit()
    recalc(session, cfg, now=NOW)
    a = current(session, p)
    assert a.inputs["split"] is None and a.roi_split is None and a.split_sample_size is None


# --- WWW / API ----------------------------------------------------------------------------


@pytest.fixture
def client(session, cfg):
    app = create_app(cfg, session_factory(engine_for(cfg)))
    with TestClient(app) as c:
        yield c


def test_pages_api_and_list(client, session, cfg):
    p = sale(session, 1, area=50, rooms=2)
    make_rental(session, 1, area=50, rent=3500)
    r2 = make_rental(session, 2, area=25, rent=2400)
    r3 = make_rental(session, 3, area=35, rent=3000)  # poza obiema próbami automatycznymi
    session.commit()
    recalc(session, cfg, now=NOW)
    html = client.get(f"/properties/{p.id}").text
    assert "Po podziale na dwa" in html and 'id="split-rentals"' in html
    assert "/rentals/map?variant=split" in html and 'name="split_adaptation_cost"' in html
    # mapa wariantu — strona i API
    page = client.get(f"/properties/{p.id}/rentals/map?variant=split").text
    assert "Najem po podziale" in page and "?variant=split" in page
    m = client.get(f"/api/v1/properties/{p.id}/rental-map?variant=split").json()
    assert m["variant"] == "split" and m["target_area_m2"] == 25
    assert {x["id"]: x["state"] for x in m["rentals"]}[r2.id] == "compared"
    # dodanie z mapy do próby podziału nie zmienia próby całego mieszkania
    m = client.post(f"/api/v1/properties/{p.id}/rentals/link?variant=split",
                    json={"rental_ids": [r3.id]}).json()  # fmt: skip
    assert m["analysis"]["rent_sample_size"] == 2
    a = current(session, p)
    assert a.rent_sample_size == 1 and a.split_sample_size == 2
    r = client.post(f"/properties/{p.id}/rentals/{r3.id}/unlink?variant=split",
                    follow_redirects=False)  # fmt: skip
    assert r.status_code == 303 and "variant=split" in r.headers["location"]
    r = client.patch(f"/api/v1/properties/{p.id}/rentals/{r2.id}?variant=split",
                     json={"excluded": True})  # fmt: skip
    assert r.json()["split_rentals"][0]["excluded"] is True
    r = client.post(f"/properties/{p.id}/rentals/{r2.id}/exclude?variant=split",
                    data={"excluded": "false"}, follow_redirects=False)  # fmt: skip
    assert r.headers["location"].endswith("#split-rentals")
    # lista: kolumna, sortowanie i filtr ROI podziału
    assert "ROI podział" in client.get("/properties").text
    a = current(session, p)
    rows = lq.query(session, cfg, lq.Criteria(roi_split_min=a.roi_split - 0.01), now=NOW).rows
    assert [x.id for x in rows] == [p.id]
    assert lq.query(session, cfg, lq.Criteria(roi_split_min=a.roi_split + 1), now=NOW).rows == []
    assert client.get("/api/v1/properties?sort=roi_split").status_code == 200
