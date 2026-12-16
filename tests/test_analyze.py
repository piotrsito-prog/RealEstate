"""Usługa analyze: kolejka, LLM, przełączanie, nadpisania, geokodowanie (LLM-02..05, GEO-01/02)."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from realestate.db.models import (
    AnalysisState,
    GeoPrecision,
    Listing,
    LlmResult,
    Market,
    Property,
    Renovation,
)
from realestate.geo import GeoResult
from realestate.llm import ProviderAuthError, ProviderUnavailable
from realestate.services.analyze import NotPending, UnknownProperty, analyze
from realestate.services.properties import effective_value, has_location, set_override

from .test_llm_claude_cli import FakeProvider
from .test_scan_rent import FakeGeocoder

NOW = datetime(2026, 12, 14, 20, 0, 0)

FACTS = {
    "renovation": "partial", "furnished": False, "street": "Okęcka", "building_no": "7",
    "district": "Mokotów", "broker": True, "broker_fee_pct": 2.5, "monthly_admin_fee": 800,
    "key_money": 20000, "utilities": "ok. 300 zł prąd i gaz", "floor": 3, "rooms": 2,
    "market": "secondary",
    "confidence": {"renovation": 0.8, "furnished": 0.7, "broker": 0.9, "building_no": 0.6},
}  # fmt: skip


def add_property(session, n: int = 1, *, description="Mieszkanie do odświeżenia.", seen=NOW,
                 **prop) -> Property:  # fmt: skip
    fields = dict(
        title=f"Mieszkanie {n}", street="Okęcka", district="Mokotów", city="Warszawa",
        area_m2=42, rooms=2, first_seen_at=seen - timedelta(minutes=n), last_seen_at=seen,
        analysis_state=AnalysisState.PENDING,
    ) | prop  # fmt: skip
    p = Property(**fields)
    lst = Listing(property=p, portal="otodom", portal_id=str(n), url=f"https://x/{n}",
                  price=700_000, description=description, is_business=True,
                  agency_name="Biuro")  # fmt: skip
    session.add(lst)
    session.flush()
    return p


def llm_count(session):
    return session.scalar(select(func.count()).select_from(LlmResult))


def test_queue_limit_newest_first(session, cfg):
    cfg.merge.auto = False  # identyczne oferty testowe — bez scalania automatycznego (DATA-12)
    props = [add_property(session, i) for i in range(1, 151)]
    session.commit()
    fp = FakeProvider(FACTS)
    r = analyze(session, cfg, [fp], now=NOW)
    assert (r.analyzed, r.pending) == (100, 50)
    done = {p.id for p in props if p.analysis_state is AnalysisState.DONE}
    # od najnowszych (LLM-03 od 2026-12-15): najmniejsze n — first_seen_at = NOW − n min
    assert done == {p.id for p in props[:100]}
    assert analyze(session, cfg, [fp], now=NOW).analyzed == 50


def test_without_description_waits(session, cfg):
    add_property(session, 1, description=None)
    session.commit()
    fp = FakeProvider(FACTS)
    r = analyze(session, cfg, [fp], now=NOW)
    assert r.analyzed == 0 and r.waiting_for_details == 1 and fp.calls == []


def test_facts_applied_and_result_saved(session, cfg):
    p = add_property(session, 1, floor=None, rooms=None, monthly_admin_fee=1100)
    session.commit()
    fp = FakeProvider(FACTS)
    r = analyze(session, cfg, [fp], now=NOW)
    assert r.analyzed == 1 and r.analyzed_ids == {p.id} and r.ok
    assert p.analysis_state is AnalysisState.DONE and p.analyzed_at == NOW
    assert (p.renovation, p.furnished, p.broker) == (Renovation.PARTIAL, False, True)
    assert (p.broker_fee_pct, p.key_money) == (2.5, 20000)
    assert p.utilities_desc.startswith("ok. 300")
    assert p.monthly_admin_fee == 1100  # z portalu — LLM nie zmienia
    assert (p.floor, p.rooms, p.market) == (3, 2, Market.SECONDARY)  # brakowało — z LLM
    assert (p.street, p.building_no) == ("Okęcka", "7")
    res = session.scalar(select(LlmResult))
    assert res.valid and res.provider == "fake" and res.model == "fake-1" and res.attempts == 1
    assert res.raw_json["renovation"] == "partial"
    text = fp.calls[0]
    assert "Mieszkanie do odświeżenia." in text and "- metraż [m²]: 42" in text
    assert "biuro/firma: Biuro" in text


def test_broker_null_falls_back_to_listing(session, cfg):
    p = add_property(session, 1)
    session.commit()
    analyze(session, cfg, [FakeProvider({**FACTS, "broker": None})], now=NOW)
    assert p.broker is True  # listing.is_business


def test_override_survives_analysis(session, cfg):
    """LLM-05 / DATA-02: nadpisanie renovation przetrwa analizę LLM."""
    p = add_property(session, 1)
    set_override(session, p, "renovation", "full")
    session.commit()
    analyze(session, cfg, [FakeProvider(FACTS)], now=NOW)
    assert p.renovation is Renovation.PARTIAL  # kolumna — wynik LLM
    assert effective_value(p, "renovation") == "full"  # wartość efektywna — ręczna


def test_invalid_twice_marks_failed(session, cfg):
    p = add_property(session, 1)
    session.commit()
    fp = FakeProvider({"renovation": "luxury"})
    r = analyze(session, cfg, [fp], now=NOW)
    assert (r.analyzed, r.failed) == (0, 1) and not r.ok
    assert p.analysis_state is AnalysisState.FAILED and len(fp.calls) == 2
    res = session.scalar(select(LlmResult))
    assert not res.valid and res.attempts == 2 and "schemat" in res.error


def test_auth_error_switches_to_fallback(session, cfg):
    """LLM-04: dostawca z błędem 401 → zapasowy, błąd w wyniku przebiegu."""
    for i in (1, 2):
        add_property(session, i)
    session.commit()
    main = FakeProvider(ProviderAuthError("401 Invalid bearer token"))
    main.name = "claude_cli"
    backup = FakeProvider(FACTS)
    r = analyze(session, cfg, [main, backup], now=NOW)
    assert r.analyzed == 2 and len(main.calls) == 1 and len(backup.calls) == 2
    assert r.provider_switches == ["claude_cli -> fake"]
    assert any("401" in e for e in r.errors)
    assert {x.provider for x in session.scalars(select(LlmResult))} == {"fake"}


def test_no_working_provider_stops_and_keeps_pending(session, cfg):
    p = add_property(session, 1)
    session.commit()
    r = analyze(session, cfg, [FakeProvider(ProviderUnavailable("brak programu"))], now=NOW)
    assert r.analyzed == 0 and p.analysis_state is AnalysisState.PENDING
    assert r.pending == 1 and not r.ok and llm_count(session) == 0


def test_single_property_and_force(session, cfg):
    p = add_property(session, 1)
    session.commit()
    analyze(session, cfg, [FakeProvider(FACTS)], property_id=p.id, now=NOW)
    with pytest.raises(NotPending):
        analyze(session, cfg, [FakeProvider(FACTS)], property_id=p.id, now=NOW)
    r = analyze(session, cfg, [FakeProvider({**FACTS, "renovation": "ready"})],
                property_id=p.id, force=True, now=NOW)  # fmt: skip
    assert r.analyzed == 1 and p.renovation is Renovation.READY and llm_count(session) == 2
    with pytest.raises(UnknownProperty):
        analyze(session, cfg, [FakeProvider(FACTS)], property_id=999, now=NOW)


# --- GEO-01 / GEO-02 ------------------------------------------------------------------


def run_geo(session, cfg, g, facts=FACTS, **prop):
    p = add_property(session, 1, **prop)
    session.commit()
    r = analyze(session, cfg, [FakeProvider(facts)], geocoder=g, now=NOW)
    return p, r


def test_building_from_nominatim_near_portal_pin(session, cfg):
    g = FakeGeocoder()
    g.streets["Okęcka"] = GeoResult(52.1880, 21.0150, GeoPrecision.BUILDING)
    p, r = run_geo(session, cfg, g, lat=52.18766, lon=21.01471)
    assert (p.lat, p.lon, p.geo_precision) == (52.1880, 21.0150, GeoPrecision.BUILDING)
    assert p.geocoded_at == NOW and r.geocoded == 1 and r.no_location == 0
    assert g.calls == [("Okęcka", "7", None)]


def test_building_far_from_portal_pin_keeps_portal(session, cfg):
    g = FakeGeocoder()
    g.streets["Okęcka"] = GeoResult(52.30, 21.20, GeoPrecision.BUILDING)  # ~20 km dalej
    p, _ = run_geo(session, cfg, g, lat=52.18766, lon=21.01471)
    assert (p.lat, p.geo_precision) == (52.18766, GeoPrecision.STREET)


def test_portal_pin_without_building_no_network(session, cfg):
    g = FakeGeocoder()
    p, _ = run_geo(session, cfg, g, facts={**FACTS, "building_no": None}, lat=52.1, lon=21.0)
    assert p.geo_precision is GeoPrecision.STREET and g.calls == []


def test_street_then_district_then_none(session, cfg):
    g = FakeGeocoder()
    g.streets["Okęcka"] = GeoResult(52.19, 21.01, GeoPrecision.STREET)
    p, _ = run_geo(session, cfg, g, facts={**FACTS, "building_no": None})
    assert (p.lat, p.geo_precision) == (52.19, GeoPrecision.STREET)


def test_district_fallback(session, cfg):
    g = FakeGeocoder()
    g.districts["Mokotów"] = GeoResult(52.19, 21.04, GeoPrecision.DISTRICT)
    p, _ = run_geo(session, cfg, g, facts={**FACTS, "building_no": None})
    assert p.geo_precision is GeoPrecision.DISTRICT


def test_no_location_flag(session, cfg):
    g = FakeGeocoder()
    p, r = run_geo(session, cfg, g, facts={**FACTS, "building_no": None, "district": None},
                   district=None)  # fmt: skip
    assert p.lat is None and not has_location(p) and r.no_location == 1
    assert p.geocoded_at == NOW  # bez ponawiania


def test_manual_coordinates_not_geocoded(session, cfg):
    g = FakeGeocoder()
    p = add_property(session, 1)
    set_override(session, p, "lat", 52.2)
    set_override(session, p, "lon", 21.0)
    session.commit()
    analyze(session, cfg, [FakeProvider(FACTS)], geocoder=g, now=NOW)
    assert g.calls == [] and has_location(p)


def test_geocoder_budget_leaves_queue(session, cfg):
    g = FakeGeocoder()
    g.budget = 0
    p, r = run_geo(session, cfg, g, facts={**FACTS, "building_no": None})
    assert p.geocoded_at is None and r.ok
    g.budget = None
    analyze(session, cfg, [FakeProvider(FACTS)], geocoder=g, now=NOW)  # kolejny przebieg
    assert p.geocoded_at == NOW
