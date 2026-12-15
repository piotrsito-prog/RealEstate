"""Mapa ofert najmu i dodawanie ich do porównania (WEB-12, RENT-05)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from realestate.db.models import GeoPrecision
from realestate.services import rental_map as rmap
from realestate.services.recalc import recalc
from realestate.services.rentals_admin import RentalAdminError, link_rentals, set_excluded, unlink

from .test_matching import NOW, make_prop, make_rental
from .test_recalc import current, sale


@pytest.fixture
def scene(session, cfg):
    p = sale(session, 1)  # 50 m², 2 pokoje, lokalizacja z make_prop
    near = make_rental(session, 1, dist=500, rent=3000)  # dopasowana automatycznie
    far_fit = make_rental(session, 2, dist=2500, rent=4000)  # pasuje, poza 1 km
    far_big = make_rental(session, 3, dist=3000, area=90, rooms=4, rent=7000)  # nie pasuje
    make_rental(session, 4, dist=4500)  # poza promieniem mapy (4 km)
    make_rental(session, 5, dist=1500, precision=GeoPrecision.DISTRICT)  # tylko dzielnica
    make_rental(session, 6, dist=800, ignored=True)  # ignorowana globalnie
    make_rental(session, 7, dist=900, active=False, last_seen_at=NOW - timedelta(days=200))
    session.commit()
    recalc(session, cfg, now=NOW)
    return p, near, far_fit, far_big


def states(m) -> dict[str, str]:
    return {x["portal_id"]: x["state"] for x in m["rentals"]}


def test_map_data(session, cfg, scene):
    p, *_ = scene
    m = rmap.rental_map(session, cfg, p, now=NOW)
    assert states(m) == {"1": "compared", "2": "fits", "3": "other"}
    assert m["district_only"] == 1 and m["max_radius_m"] == 4000
    assert m["rings_m"] == [1000, 2000, 3000] and m["match_radius_m"] == 1000
    assert m["counts"] == {"compared": 1, "excluded": 0, "fits": 1, "other": 1}
    assert [x["portal_id"] for x in m["rentals"]] == ["1", "2", "3"]  # wg stanu i odległości
    assert m["rentals"][1]["distance_m"] == pytest.approx(2500, abs=2)
    assert m["analysis"]["monthly_rent"] == 3000


def test_link_from_map_changes_rent_and_roi(session, cfg, scene):
    p, _, far_fit, far_big = scene
    roi_before = current(session, p).roi_pct
    link_rentals(session, cfg, p, [far_fit.id, far_big.id, far_fit.id], now=NOW)
    a = current(session, p)
    assert a.monthly_rent == 4000 and a.rent_sample_size == 3  # mediana 3000/4000/7000
    assert a.roi_pct > roi_before
    m = rmap.rental_map(session, cfg, p, now=NOW)
    assert states(m) == {"1": "compared", "2": "compared", "3": "compared"}
    assert {x["portal_id"] for x in m["rentals"] if x["manual"]} == {"2", "3"}
    # ręczne przetrwają ponowne dopasowanie
    recalc(session, cfg, now=NOW)
    assert current(session, p).rent_sample_size == 3


def test_unlink_manual_removes_auto_excludes(session, cfg, scene):
    p, near, far_fit, _ = scene
    link_rentals(session, cfg, p, [far_fit.id], now=NOW)
    unlink(session, cfg, p, far_fit.id, now=NOW)
    assert far_fit.id not in {link.rental_id for link in p.rental_links}
    unlink(session, cfg, p, near.id, now=NOW)
    link = next(x for x in p.rental_links if x.rental_id == near.id)
    assert link.excluded  # dopasowana automatycznie — wykluczona, nie wróci
    recalc(session, cfg, now=NOW)
    assert states(rmap.rental_map(session, cfg, p, now=NOW))["1"] == "excluded"
    # ponowne dodanie z mapy przywraca
    link_rentals(session, cfg, p, [near.id], now=NOW)
    assert states(rmap.rental_map(session, cfg, p, now=NOW))["1"] == "compared"
    set_excluded(session, cfg, p, near.id, True, now=NOW)
    with pytest.raises(RentalAdminError):
        unlink(session, cfg, p, 99999, now=NOW)
    with pytest.raises(RentalAdminError):
        link_rentals(session, cfg, p, [99999], now=NOW)


def test_no_location(session, cfg):
    p = make_prop(session, lat=None, lon=None)
    with pytest.raises(rmap.NoLocation):
        rmap.rental_map(session, cfg, p, now=NOW)


def test_map_radius_from_config(session, cfg, scene):
    p, *_ = scene
    cfg.rental_match.map_radius_m = 2600
    m = rmap.rental_map(session, cfg, p, now=NOW)
    assert set(states(m)) == {"1", "2"} and m["rings_m"] == [1000, 2000]
