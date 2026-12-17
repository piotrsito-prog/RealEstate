"""Edycja z przeliczeniem, wykluczenia i dodawanie najmu, szczegóły (WEB-04/05, RENT-05, GEO-02)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from realestate.db.models import Analysis, GeoPrecision, Rental
from realestate.fetch import NotFound
from realestate.geo import GeoResult
from realestate.services.details import property_detail
from realestate.services.edit import EditError, apply_edits, parse_value
from realestate.services.properties import effective_value, has_override
from realestate.services.recalc import recalc
from realestate.services.rentals_admin import (
    RentalAdminError,
    add_by_url,
    portal_for_url,
    set_excluded,
    set_ignored,
)

from .test_matching import NOW, make_rental
from .test_recalc import sale
from .test_scan_rent import FakeGeocoder

FIX = Path(__file__).parent / "fixtures" / "otodom"


def analysis(session, p) -> Analysis:
    session.expire_all()
    return session.scalar(select(Analysis).where(Analysis.property_id == p.id))


@pytest.fixture
def prop(session, cfg):
    p = sale(session, 1)
    for i, rent in enumerate([3000, 3400, 3500, 9000]):
        make_rental(session, i, rent=rent)
    session.commit()
    recalc(session, cfg, now=NOW)
    return p


# --- parse_value -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "raw", "value"),
    [
        ("renovation", "full", "full"), ("market", " primary ", "primary"),
        ("furnished", "tak", True), ("broker", "false", False), ("area_m2", "47,5", 47.5),
        ("price", "600 000", 600_000.0), ("rooms", "3", 3), ("street", " Okęcka ", "Okęcka"),
        ("broker_fee_pct", "", None),
    ],
)  # fmt: skip
def test_parse_value(name, raw, value):
    assert parse_value(name, raw) == value


@pytest.mark.parametrize(
    ("name", "raw"),
    [("renovation", "luksus"), ("rooms", "2,5"), ("furnished", "może"), ("nieznane", "1"),
     ("area_m2", "abc")],
)  # fmt: skip
def test_parse_value_errors(name, raw):
    with pytest.raises(EditError):
        parse_value(name, raw)


# --- WEB-05 / DATA-02 / CALC-08 ----------------------------------------------------------


def test_renovation_change_changes_roi(session, cfg, prop):
    """Akceptacja WEB-05: zmiana stanu remontu na ekranie zmienia ROI po przeliczeniu."""
    before = analysis(session, prop).roi_pct
    res = apply_edits(session, cfg, prop, {"renovation": "full"}, now=NOW)
    assert res.changed == ["renovation"] and res.recalc.computed == 1
    after = analysis(session, prop)
    assert after.renovation_cost == 150_000 and after.roi_pct < before
    # usunięcie nadpisania → wraca wartość z LLM (partial)
    apply_edits(session, cfg, prop, {"renovation": ""}, now=NOW)
    assert not has_override(prop, "renovation")
    assert analysis(session, prop).roi_pct == pytest.approx(before)


def test_unchanged_value_not_saved_and_error_saves_nothing(session, cfg, prop):
    apply_edits(session, cfg, prop, {"rooms": "2"}, now=NOW)
    res = apply_edits(session, cfg, prop, {"rooms": "2"}, now=NOW)
    assert res.changed == []
    with pytest.raises(EditError):
        apply_edits(session, cfg, prop, {"price": "500000", "area_m2": "-5"}, now=NOW)
    assert not has_override(prop, "price")


def test_rent_override_and_price(session, cfg, prop):
    apply_edits(session, cfg, prop, {"monthly_rent_estimate": "5000", "price": "550000"}, now=NOW)
    a = analysis(session, prop)
    # CALC-02: najem z czynszem 5000 − czynsz szacowany 50 m² × 18 zł/m²
    assert a.monthly_rent == 4100 and a.price == 550_000 and a.inputs["admin_fee_estimated"]


def test_address_change_geocodes(session, cfg, prop):
    g = FakeGeocoder()
    g.streets["Puławska"] = GeoResult(52.19, 21.02, GeoPrecision.BUILDING)
    prop.lat = prop.lon = None
    session.commit()
    res = apply_edits(session, cfg, prop, {"street": "Puławska", "building_no": "10"},
                      geocoder=g, now=NOW)  # fmt: skip
    assert res.geocoded and (prop.lat, prop.geo_precision) == (52.19, GeoPrecision.BUILDING)
    assert g.calls[0][:2] == ("Puławska", "10")


def test_manual_coordinates(session, cfg, prop):
    """GEO-02: wpisanie współrzędnych = lokalizacja ręczna, bez geokodowania."""
    g = FakeGeocoder()
    apply_edits(session, cfg, prop, {"lat": "52,1", "lon": "21,05"}, geocoder=g, now=NOW)
    assert g.calls == [] and prop.geocoded_at == NOW
    assert effective_value(prop, "lat") == 52.1


# --- RENT-05 -------------------------------------------------------------------------------


def test_excluded_rental_stays_excluded(session, cfg, prop):
    """Akceptacja RENT-05: wykluczona nie wraca po dopasowaniu; mediana i ROI się zmieniają."""
    a = analysis(session, prop)
    assert a.monthly_rent == 3450
    big = session.scalar(select(Rental).where(Rental.rent == 9000))
    set_excluded(session, cfg, prop, big.id, True, now=NOW)
    a2 = analysis(session, prop)
    assert a2.monthly_rent == 3400 and a2.rent_sample_size == 3 and a2.roi_pct < a.roi_pct
    recalc(session, cfg, now=NOW)  # ponowne dopasowanie wszystkich
    assert analysis(session, prop).monthly_rent == 3400
    set_excluded(session, cfg, prop, big.id, False, now=NOW)
    assert analysis(session, prop).monthly_rent == 3450
    with pytest.raises(RentalAdminError):
        set_excluded(session, cfg, prop, 9999, True)


def test_ignored_globally(session, cfg, prop):
    other = sale(session, 2)
    session.commit()
    recalc(session, cfg, now=NOW)
    small = session.scalar(select(Rental).where(Rental.rent == 3000))
    res = set_ignored(session, cfg, small.id, True, now=NOW)
    assert res.computed == 2
    assert analysis(session, prop).rent_sample_size == 3
    assert analysis(session, other).rent_sample_size == 3


class AdFetcher:
    def __init__(self, exc=None):
        self.exc = exc
        self.calls = []

    def get(self, url, *, portal, expect=None):
        self.calls.append((url, portal))
        if self.exc:
            raise self.exc
        return (FIX / "rent_ad_4Eptf.html").read_text(encoding="utf-8")


def test_add_rental_by_url(session, cfg, prop):
    url = "https://www.otodom.pl/pl/oferta/miedzylesie-spokojna-okolica-ID4Eptf?utm=x"
    r, _ = add_by_url(session, cfg, prop, url, AdFetcher(), now=NOW)
    assert r.portal_id == "68736377" and r.rent == 3500 and r.area_m2 == 61
    assert r.geo_precision is GeoPrecision.STREET and r.url.endswith("ID4Eptf")
    link = next(x for x in prop.rental_links if x.rental_id == r.id)
    assert link.manual and not link.excluded and link.distance_m > 10_000
    a = analysis(session, prop)
    assert a.rent_sample_size == 5  # ręczna oferta liczona mimo odległości
    recalc(session, cfg, now=NOW)  # przetrwa ponowne dopasowanie
    assert analysis(session, prop).rent_sample_size == 5
    # drugi raz ta sama oferta — bez duplikatu
    add_by_url(session, cfg, prop, url, AdFetcher(), now=NOW)
    assert len(session.scalars(select(Rental).where(Rental.portal_id == "68736377")).all()) == 1


def test_add_rental_errors(session, cfg, prop):
    with pytest.raises(RentalAdminError, match="Nieobsługiwany"):
        add_by_url(session, cfg, prop, "https://example.com/x", AdFetcher())
    with pytest.raises(RentalAdminError, match="404"):
        add_by_url(session, cfg, prop, "https://www.otodom.pl/pl/oferta/x", AdFetcher(NotFound()))
    assert portal_for_url("https://otodom.pl/pl/oferta/x") == "otodom"


# --- WEB-04 -----------------------------------------------------------------------------------


def test_property_detail(session, cfg, prop):
    apply_edits(session, cfg, prop, {"renovation": "full"}, now=NOW)
    d = property_detail(session, cfg, prop.id, now=NOW)
    f = {x.name: x for x in d.fields}
    assert f["renovation"].overridden and f["renovation"].value == "full"
    assert f["renovation"].source_value == "partial" and f["price"].value == 600_000
    assert d.analysis.renovation_cost == 150_000 and len(d.rentals) == 4
    assert d.listings[0]["price"] == 600_000 and d.listings[0]["price_history"] == []
    data = d.as_dict()
    assert data["analysis"]["total_investment"] == d.analysis.total_investment
    assert data["property"]["id"] == prop.id and data["llm"] is None
    assert property_detail(session, cfg, 999) is None
