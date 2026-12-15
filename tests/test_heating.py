"""Ogrzewanie i stan wykończenia z portalu, LLM i migawek (DATA-07, SCAN-05, LLM-02)."""

from __future__ import annotations

import json
from pathlib import Path

from realestate.db.models import AnalysisState, Heating, Market, Renovation
from realestate.portals.otodom import OtodomPortal
from realestate.services.analyze import analyze
from realestate.services.edit import apply_edits
from realestate.services.listing_query import Criteria, query
from realestate.services.properties import effective_value
from realestate.services.scan import apply_portal_facts, refresh_from_snapshots

from .test_analyze import FACTS, NOW, add_property
from .test_llm_claude_cli import FakeProvider

FIX = Path(__file__).parent / "fixtures" / "otodom"
P = OtodomPortal()


def ad(**ch) -> dict:
    return {"id": 1, "characteristics": [{"key": k, "value": v} for k, v in ch.items()]}


def test_parse_heating_and_construction_status():
    d = P.parse_detail((FIX / "ad_4Epep.html").read_text(encoding="utf-8"))
    assert d.heating is Heating.URBAN and d.renovation is None
    d = P.parse_raw(ad(heating="electrical", construction_status="to_completion"))
    assert d.heating is Heating.ELECTRIC and d.renovation is Renovation.DEVELOPER
    assert P.parse_raw(ad(construction_status="ready_to_use")).renovation is Renovation.READY
    # „do remontu” — pełny czy częściowy rozstrzyga LLM
    assert P.parse_raw(ad(construction_status="to_renovation")).renovation is None
    assert P.parse_raw(ad(heating="nieznane")).heating is None


def test_portal_renovation_does_not_replace_llm(session):
    p = add_property(session, 1)
    apply_portal_facts(p, P.parse_raw(ad(construction_status="ready_to_use")))
    assert p.renovation is Renovation.READY  # przed analizą LLM
    p.analysis_state, p.renovation = AnalysisState.DONE, Renovation.FULL
    apply_portal_facts(p, P.parse_raw(ad(construction_status="ready_to_use")))
    assert p.renovation is Renovation.FULL  # wynik LLM zostaje


def test_llm_fills_heating_only_when_missing(session, cfg):
    p1 = add_property(session, 1, heating=Heating.URBAN)
    p2 = add_property(session, 2)
    session.commit()
    fp = FakeProvider({**FACTS, "heating": "gas"})
    analyze(session, cfg, [fp], now=NOW)
    assert p1.heating is Heating.URBAN and p2.heating is Heating.GAS
    assert any("- ogrzewanie: miejskie" in t for t in fp.calls)


def test_llm_null_renovation_keeps_portal_value(session, cfg):
    p = add_property(session, 1, renovation=Renovation.READY)
    session.commit()
    fp = FakeProvider({**FACTS, "renovation": None})
    analyze(session, cfg, [fp], now=NOW)
    assert p.renovation is Renovation.READY
    assert "- stan wykończenia (portal): do zamieszkania" in fp.calls[0]


def test_llm_partial_on_primary_market_becomes_developer(session, cfg):
    """CALC-01: w nowym budynku „do odświeżenia” to błąd interpretacji."""
    p = add_property(session, 1, market=Market.PRIMARY)
    q = add_property(session, 2, market=Market.PRIMARY)
    session.commit()
    analyze(session, cfg, [FakeProvider({**FACTS, "market": None})], now=NOW)
    assert p.renovation is Renovation.DEVELOPER and q.renovation is Renovation.DEVELOPER
    r = add_property(session, 3, market=Market.PRIMARY)
    session.commit()
    analyze(session, cfg, [FakeProvider({**FACTS, "renovation": "ready"})], now=NOW)
    assert r.renovation is Renovation.READY  # „pod klucz” zostaje


def test_heating_override_and_filter(session, cfg):
    p = add_property(session, 1, heating=Heating.URBAN)
    add_property(session, 2, heating=Heating.GAS)
    session.commit()
    apply_edits(session, cfg, p, {"heating": "heat_pump"}, now=NOW)
    assert effective_value(p, "heating") == "heat_pump"
    page = query(session, cfg, Criteria(heating=["heat_pump"], statuses=[]), now=NOW)
    assert [r.id for r in page.rows] == [p.id] and page.rows[0].heating == "heat_pump"


def test_refresh_from_snapshots(session, cfg):
    p1 = add_property(session, 1)
    p2 = add_property(session, 2, heating=Heating.GAS, renovation=Renovation.FULL)
    add_property(session, 3)  # bez migawki
    snaps = cfg.snapshot_dir / "otodom"
    snaps.mkdir(parents=True)
    raw = ad(heating="urban", construction_status="to_completion")
    for p in (p1, p2):
        (snaps / f"{p.listings[0].portal_id}.json").write_text(json.dumps(raw), encoding="utf-8")
        p.listings[0].raw_snapshot_ref = f"otodom/{p.listings[0].portal_id}.json"
    session.commit()
    res = refresh_from_snapshots(session, cfg)
    assert (res.listings, res.updated, res.missing, res.errors) == (2, 1, 0, [])
    assert (p1.heating, p1.renovation) == (Heating.URBAN, Renovation.DEVELOPER)
    assert (p2.heating, p2.renovation) == (Heating.GAS, Renovation.FULL)  # nie nadpisuje
