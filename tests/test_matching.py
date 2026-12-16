"""Dopasowanie ofert najmu (RENT-03, GEO-02)."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pytest

from realestate.db.models import AnalysisState, GeoPrecision, Property, PropertyRental, Rental
from realestate.services.matching import match_property, rent_sample
from realestate.services.properties import set_override

NOW = datetime(2026, 12, 14, 20, 0, 0)
LAT, LON = 52.2000, 21.0000
M_PER_DEG_LAT = 6_371_008.8 * math.pi / 180


def north(m: float) -> float:
    return LAT + m / M_PER_DEG_LAT


def make_prop(session, **kw) -> Property:
    fields = dict(title="P", lat=LAT, lon=LON, area_m2=50, rooms=2, first_seen_at=NOW,
                  last_seen_at=NOW, analysis_state=AnalysisState.DONE) | kw  # fmt: skip
    p = Property(**fields)
    session.add(p)
    session.flush()
    return p


def make_rental(session, pid: int, *, dist=500.0, area=50.0, rooms=2, rent=3500.0,
                precision=GeoPrecision.STREET, **kw) -> Rental:  # fmt: skip
    fields = dict(portal="otodom", portal_id=str(pid), url=f"https://x/{pid}", first_seen_at=NOW,
                  last_seen_at=NOW, active=True, rent=rent, area_m2=area, rooms=rooms,
                  lat=north(dist), lon=LON, geo_precision=precision) | kw  # fmt: skip
    r = Rental(**fields)
    session.add(r)
    session.flush()
    return r


def linked(p: Property) -> set[str]:
    return {link.rental.portal_id for link in p.rental_links}


def test_radius_900_vs_1100(session, cfg):
    p = make_prop(session)
    make_rental(session, 1, dist=900)
    make_rental(session, 2, dist=1100)
    s = match_property(session, cfg, p, NOW)
    assert linked(p) == {"1"} and s.added == 1
    assert p.rental_links[0].distance_m == pytest.approx(900, abs=1)
    assert p.rental_links[0].auto and not p.rental_links[0].excluded


def test_area_and_rooms_tolerance(session, cfg):
    p = make_prop(session)
    make_rental(session, 1, area=60)  # +20 % — na granicy
    make_rental(session, 2, area=61)  # za duże
    make_rental(session, 3, area=40)  # −20 %
    make_rental(session, 4, rooms=3)  # +1
    make_rental(session, 5, rooms=4)  # +2
    make_rental(session, 6, area=None)  # nieznany metraż — nie porównamy
    make_rental(session, 7, rooms=None)  # nieznane pokoje nie odrzucają
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "3", "4", "7"}


def test_precision_activity_and_ignored(session, cfg):
    p = make_prop(session)
    make_rental(session, 1, precision=GeoPrecision.DISTRICT)  # decyzja 0007
    make_rental(session, 2, precision=GeoPrecision.BUILDING)
    make_rental(session, 3, ignored=True)
    make_rental(session, 4, active=False, last_seen_at=NOW - timedelta(days=30))  # liczy się
    make_rental(session, 5, active=False, last_seen_at=NOW - timedelta(days=100))  # za stara
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"2", "4"}


def test_excluded_survives_rematch_and_stale_auto_removed(session, cfg):
    p = make_prop(session)
    make_rental(session, 1)
    r2 = make_rental(session, 2)
    match_property(session, cfg, p, NOW)
    excl = next(link for link in p.rental_links if link.rental_id == r2.id)
    excl.excluded = True
    session.flush()
    assert rent_sample(session, cfg, p, NOW) == [3500.0]
    # oferta 1 przestaje pasować (inny metraż) — powiązanie auto usunięte
    session.get(Rental, p.rental_links[0].rental_id).area_m2 = 100
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"2"} and p.rental_links[0].excluded
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"2"} and p.rental_links[0].excluded


def test_manual_link_kept(session, cfg):
    p = make_prop(session)
    far = make_rental(session, 9, dist=5000, rent=4000)
    p.rental_links.append(PropertyRental(rental_id=far.id, auto=False, manual=True))
    session.flush()
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"9"} and rent_sample(session, cfg, p, NOW) == [4000.0]


def test_no_location_no_matches(session, cfg):
    """GEO-02: nieruchomość bez współrzędnych nie jest dopasowywana."""
    p = make_prop(session, lat=None, lon=None)
    make_rental(session, 1)
    match_property(session, cfg, p, NOW)
    assert p.rental_links == []


def test_override_coordinates_used(session, cfg):
    p = make_prop(session, lat=None, lon=None)
    make_rental(session, 1)
    set_override(session, p, "lat", LAT)
    set_override(session, p, "lon", LON)
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"1"}


def test_radius_steps_stop_when_enough_close(session, cfg):
    """RENT-03: dość ofert w bliższym kroku — dalsze nie wchodzą do próby."""
    cfg.rental_match.radius_steps_m = [500]
    cfg.rental_match.step_min_samples = 3
    p = make_prop(session)
    for i in range(3):
        make_rental(session, i, dist=200 + i * 50)
    make_rental(session, 10, dist=900)
    s = match_property(session, cfg, p, NOW)
    assert linked(p) == {"0", "1", "2"} and s.radius_m == 500


def test_radius_steps_expand_when_too_few(session, cfg):
    cfg.rental_match.radius_steps_m = [500]
    cfg.rental_match.step_min_samples = 3
    p = make_prop(session)
    make_rental(session, 1, dist=300)
    make_rental(session, 2, dist=800)
    s = match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "2"} and s.radius_m == 1000


def test_radius_steps_excluded_do_not_count(session, cfg):
    """Wykluczona oferta nie liczy się do progu kroku; zostaje jako wykluczona."""
    cfg.rental_match.radius_steps_m = [500]
    cfg.rental_match.step_min_samples = 2
    p = make_prop(session)
    make_rental(session, 1, dist=200)
    make_rental(session, 2, dist=300)
    make_rental(session, 3, dist=800)
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "2"}
    next(x for x in p.rental_links if x.rental.portal_id == "2").excluded = True
    s = match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "2", "3"} and s.radius_m == 1000


def test_radius_steps_shrink_drops_far_auto(session, cfg):
    """Po zagęszczeniu bliskich ofert dalsze automatyczne powiązania znikają."""
    cfg.rental_match.radius_steps_m = [500]
    cfg.rental_match.step_min_samples = 2
    p = make_prop(session)
    make_rental(session, 1, dist=200)
    make_rental(session, 3, dist=800)
    match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "3"}
    make_rental(session, 2, dist=300)
    s = match_property(session, cfg, p, NOW)
    assert linked(p) == {"1", "2"} and s.removed == 1
